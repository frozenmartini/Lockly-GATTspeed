"""The hardware auto-lock watch.

The lock has its own auto-lock timer, counted from the unlock, and it locks the
bolt without telling us. This file is the watch that notices: after an unlock it
waits for the timer to run out, then reads the lock's log to see the relock. It
only reads; nothing here sends a command. It is one part of `LocklyLink`, which
takes it in as a base class; the connection object is in `link.py`.
"""

from __future__ import annotations

import asyncio
import time

from homeassistant.core import callback

from .const import (
    RELOCK_MARGIN_S,
    RELOCK_WATCH_GAP_S,
    RELOCK_WATCH_MAX,
)
from .link_errors import READ_FAILURES
from .proto import Status


class RelockWatchMixin:
    """The watch for the lock's own (hardware) auto-lock.

    A bolt that moves with no command of ours, or an unlock of ours, arms the
    watch for the lock's auto-lock delay plus a margin; one background task
    then reads the log just after the relock should have happened, with a
    fixed number of tries a gap apart. **It only reads: nothing here sends a
    command**, and the safety rule stands.

    State it owns: `_relock_task`, `_relock_due`, `_relock_gen`.
    `_init_relock()` (one call in `LocklyLink.__init__`) makes `_relock_due`
    and `_relock_gen`; `_relock_task` is made in `LocklyLink.__init__`.
    (`_relock_armed_record` -- the log number
    of the last unlock record of ours it was armed for -- is also this
    watch's state, but only `_set_bolt`, in `link.py`, writes it.)

    State it reads and other parts write: `status`, `connected`,
    `_operation_lock`, `_stopping`, `_door_contact` (the door's) and
    `jammed` (`link_jam.py`), which decide whether a watch is armed at all; and `hass`, `address` and `logs`,
    which every part uses.

    Host methods it calls: `_may_connect_to_read`, `_async_connect_to_read`
    (the manager's, `link_manager.py`), `_begin_work` and `_end_work` with
    `tail="no_tail"` (K DECISIONS, call 8: the watch's read neither starts
    nor resets the idle window); `_schedule_log_read`
    and `async_read_access_log` (the access log's, `link_activity.py`).
    """

    def _init_relock(self) -> None:
        """The state this part owns (one call in `LocklyLink.__init__`)."""
        self._relock_due = 0.0
        """Loop-monotonic time of the relock watch's next read."""
        self._relock_gen = 0
        """Bumped by every arming, so a running watch sees a newer unlock."""

    @callback
    def _bolt_moved_uncommanded(self, status: Status) -> None:
        """A read showed the bolt in a new position and we did not command it.

        Someone used the keypad, the app, a thumb-turn, or the hardware
        auto-lock fired. The record is on the lock: read it. If the door is
        now unlocked and auto-lock is set, watch for the relock.
        """
        self.logs("bolt_changed", locked=status.locked,
                  autolock_delay_s=status.autolock_delay_s)
        self._schedule_log_read("bolt_changed")
        if not status.locked:
            self._arm_relock_watch(status.autolock_delay_s, "status")

    @callback
    def _arm_relock_watch(self, delay_s: int, source: str) -> None:
        """Watch for the lock's own auto-lock, `delay_s` from now.

        One watch at a time, and **a later unlock re-arms it** rather than
        being dropped: the lock restarts its timer on every unlock, so a watch
        timed from the first one would read before the relock it is waiting
        for. The running task picks up the new time; nothing is cancelled, so
        a read already in flight is never cut off mid-reply.

        Every caller gets the same policy (`_relock_watch_skip_reason`): with
        no door contact, with the lock's auto-lock on "auto", or with the
        lock Jammed, nothing is armed and the skip is written once, as
        `autolock_watch` `skipped`. Apple Home use is no reason (Step BD,
        BD-12). A watch running when the lock turns Jammed ends at its next
        read (`no_relock_on_jam`).
        """
        if delay_s <= 0 or self._stopping:
            return
        skip = self._relock_watch_skip_reason()
        if skip is not None:
            self.logs("autolock_watch", state="skipped", reason=skip, source=source)
            return
        # Armed with the link released too (step 4, owner 2026-09-24): the
        # watch connects for its read. It used to need the hold, so with
        # GATTspeed off -- or the door hold that let go first -- the lock's
        # own relock went unseen and the entity stayed unlocked.
        wait = delay_s + RELOCK_MARGIN_S
        self._relock_due = time.monotonic() + wait
        self._relock_gen += 1
        running = self._relock_task is not None and not self._relock_task.done()
        self.logs("autolock_watch", state="rearmed" if running else "armed",
                  seconds=wait, source=source)
        if not running:
            self._relock_task = self.hass.async_create_background_task(
                self._async_relock_watch(),
                f"lockly_gattspeed relock watch {self.address}",
            )

    def _relock_watch_skip_reason(self) -> str | None:
        """Why no watch is armed on this lock, or None to arm it (Step R,
        R-call 1, 2026-10-13).

        Apple Home use is not a reason (Step BD, BD-12; owner, 2026-11-02:
        "if mqtt on lock arm it, then we arm it too"): the watch is armed on
        an Apple Home lock as on the lock with the push on. When the relock's
        burst was heard, the entity is already locked and the watch reads
        nothing; when it was missed, the watch's read finds the relock.
        `no_contact`: no door contact is configured. Our own unlock is watched
        by the no-sensor window instead, and an unlock that is not ours starts
        nothing. A contact-equipped lock keeps the watch.
        `auto_mode` (owner, 2026-10-16): the lock's own auto-lock reads as
        "auto". Under "auto" the lock locks only when its door sensor sees the
        door close; there is no timer, so a timed read has nothing to find.
        Checked after `no_contact`, so their order is unchanged.
        `jammed` (owner, 2026-10-27, after Step JAM's house check): the lock
        turns its own auto-lock off after a jam until a lock clears it, so
        there is no relock to find. Checked last, the same way.
        """
        if self._door_contact is None:
            return "no_contact"
        if self._status_reads_auto():
            return "auto_mode"
        if self.jammed:
            return "jammed"
        return None

    def _status_reads_auto(self) -> bool:
        """The last status reads as the lock's "auto" auto-lock: a delay of 1
        with the door-sensor box on. A custom 1 s with the box ticked reads
        the same, and is treated the same. One place, so the arming skip and
        the watch's end cannot drift apart."""
        status = self.status
        return (status is not None and status.autolock_delay_s == 1
                and bool(status.autolock_checks_door_sensor))

    async def _async_relock_watch(self) -> None:
        """Read the log just after the hardware auto-lock should have fired.

        `0x94`, not `0x1E` (owner, 2026-09-22): the relock is a record like any
        other, and its type is what moves the bolt here. If something else has
        already shown the bolt locked by then -- our own lock command, a push,
        a door-close read -- there is nothing left to learn and no read goes out.

        **Observes only.** Nothing here sends a lock command; the safety rule
        stands. A user who wants a real auto-lock uses the contact and an
        automation calling `lock.lock` -- that one makes its own log line.
        """
        gen = -1
        attempt = 0
        while True:
            if gen != self._relock_gen:
                gen, attempt = self._relock_gen, 0  # armed, or re-armed by an unlock
            wait = self._relock_due - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
                continue
            if self._stopping:
                return
            if self.status is not None and self.status.locked:
                self.logs("autolock_watch", state="already_locked", attempt=attempt,
                          note="seen locked by other means; no read needed")
                return
            if self.jammed:
                # Armed before the jam was known (the jam check's own `0x1E`
                # reads unlocked first): the lock's auto-lock is off now.
                self.logs("autolock_watch", state="no_relock_on_jam", attempts=attempt,
                          note="the lock's own auto-lock is off until a lock "
                               "clears the jam; nothing is sent")
                return
            if not self.connected and not self._may_connect_to_read():
                # Teardown: not ours to reconnect.
                self.logs("autolock_watch", state="abandoned", attempt=attempt + 1)
                return
            if self._operation_lock.locked():
                await asyncio.sleep(1.0)
            attempt += 1
            relocked = newer_unlock = False
            # One attempt is one piece of maintenance work: protected while
            # it runs, let go on its way out, and never a window of its own.
            self._begin_work("relock_watch", tail="no_tail")
            try:
                if not await self._async_connect_to_read("relock_watch"):
                    pass  # recorded as `read_connect_failed`; it spends the attempt
                else:
                    try:
                        await self.async_read_access_log(trigger="relock_watch", quick=True)
                    except TimeoutError:
                        self.logs("autolock_watch", state="read_timeout", attempt=attempt)
                    except READ_FAILURES as err:
                        self.logs("autolock_watch", state="read_failed", attempt=attempt,
                                  error=type(err).__name__)
                    else:
                        if self.status is not None and self.status.locked:
                            self.logs("autolock_watch", state="relocked", attempt=attempt)
                            relocked = True
                        elif gen != self._relock_gen:
                            newer_unlock = True  # the read itself found a newer unlock
                        else:
                            self.logs("autolock_watch", state="still_unlocked",
                                      attempt=attempt)
            finally:
                # Let go across the gap: the lock drops an idle link inside
                # `RELOCK_WATCH_GAP_S` anyway, and cleanly is better.
                await self._end_work("relock_watch", tail="no_tail")
            if relocked:
                return
            if newer_unlock:
                continue
            if attempt >= RELOCK_WATCH_MAX:
                if self._status_reads_auto():
                    # The setting turned to "auto" under a running watch: the
                    # lock never promised a timer, so this is not a fault.
                    self.logs("autolock_watch", state="no_relock_on_auto",
                              attempts=attempt,
                              note="under auto the lock locks only at a door "
                                   "close; nothing is sent")
                    return
                self.logs("autolock_watch", state="gave_up", attempts=attempt,
                          note="the door is unlocked and stays so; nothing is sent")
                return
            self._relock_due = time.monotonic() + RELOCK_WATCH_GAP_S
