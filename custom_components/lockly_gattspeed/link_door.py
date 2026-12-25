"""The door contact and the door-close read.

A door contact is a Home Assistant entity that says whether the door is open.
When it opens, this file reads the lock once, rate-capped; when it closes and
the Home Assistant auto-lock does not take the close, it reads the lock's log
at once (rework #67, owner 2026-12-04; #74), unless the opening's read is still
running. The same on every lock, Apple Home in use or not (Step BD,
2026-11-03), except an older-command (`0x22`) lock: there a door move reads
nothing and connects for nothing, and only arms or cancels the Home Assistant
auto-lock (rework #118). It is one part of `LocklyLink`, which takes it in as a base
class; the connection object is in `link.py`.
"""

from __future__ import annotations

from datetime import datetime, timezone

from homeassistant.core import callback

from .const import CONTACT_READ_MIN_GAP_S


class DoorMixin:
    """The door contact: which entity it is, its state, and what a change does.

    A door movement is the one moment someone has certainly operated the lock,
    so a change reads the lock once (rate-capped) instead of waiting for a
    timer. A close the Home Assistant auto-lock does not take (it is off, or
    at 0 s has nothing to send) reads the lock's log at once, with no gap, but
    not while the opening's read runs (rework #67, #74); a close it takes is
    read by its confirm. On an older-command (`0x22`) lock no door move is
    read, at either end (rework #118). An opening cancels the auto-lock, and
    so do a contact going unavailable or replaced. A
    `closed` with nothing known before it is not a door move and does none of
    this (owner, 2026-10-21): the contact's first state after setup or an
    Options swap, or its return from an outage with the door shut or never
    known. This file reads and arms; it sends no command of its own.

    State it owns: `_door_contact`, `_last_contact_read`, `door_open`,
    `_last_door_event`, `_door_before_outage`. `_init_door()` (one call in
    `LocklyLink.__init__`) makes `_last_contact_read` and
    `_door_before_outage`; the rest are made in `LocklyLink.__init__`.

    State it reads and other parts write: `_autolock_task` and
    `_autolock_delay` (the Home Assistant auto-lock's), `_work` (the work
    running, `link_manager.py`), `connected`, `_operation_lock`, `_stopping`
    and `_loop`; and
    `hass`, `address` and `logs`, which every part uses.

    Host methods it calls: `_arm_autolock` and `_cancel_autolock` (the Home
    Assistant auto-lock's, `link_autolock.py`); `_arm_poll` and `_disarm_poll`
    (`link_status.py`, a contact changed in Options); `_auto_unlock_door` (Auto
    Unlock's flow, `link_hold.py`); `_may_connect_to_read` and the
    `older_command` property (the manager's, `link_manager.py`: an
    older-command lock reads nothing on a door move, rework #118); `_async_log_until_answered` and
    `_schedule_log_read` (the access log's, `link_activity.py`) and `_fire`, in
    `link.py`.
    """

    def _init_door(self) -> None:
        """The state this part owns (one call in `LocklyLink.__init__`)."""
        self._last_contact_read = 0.0
        self._door_before_outage: bool | None = None
        """The door's last known state while its contact is unavailable, so
        `unavailable -> closed` is a close only if the door was open before
        the outage; shut or never known, it is not (`link_door.py`)."""

    # ── The door contact ───────────────────────────────────────────────────

    @property
    def door_contact(self) -> str | None:
        """Entity id of the door contact driving reads, or None."""
        return self._door_contact

    def set_door_contact(self, entity_id: str | None) -> None:
        """Name the contact before `async_start`: it decides whether the
        scheduled poll is armed at all."""
        self._door_contact = entity_id or None

    @callback
    def change_door_contact(self, entity_id: str | None, is_open: bool | None) -> None:
        """A contact set, swapped or removed in Options while the link runs
        (K2). `is_open` is the new contact's state now, from the state
        machine; the caller swaps the state subscription.

        Added: the contact drives the reads, so the scheduled poll stops.
        Removed: the poll is armed again, and an armed auto-lock and its spot
        go as they do when a contact becomes unavailable -- nothing can say
        the door is shut any more. Swapped: the door is the new contact's;
        an auto-lock armed on the old one's close stands only while the new
        one says shut (it goes as at a door opening, or as an unavailable
        contact when the new one says nothing)."""
        before, self._door_contact = self._door_contact, entity_id or None
        self._door_before_outage = None     # the new contact's state is the door's
        self._nosensor_recheck()            # a contact configured: a no-sensor window ends
        self.eligibility.changed()          # and the Logbook follows the contact
        if self._door_contact is None:
            self.door_open = None
            if before is not None:
                self._cancel_autolock("contact_unavailable")
                self._arm_poll()
            return
        self.door_open = is_open
        if before is None:
            self._disarm_poll()
        if is_open is None:
            self._cancel_autolock("contact_unavailable")
        elif is_open:
            self._cancel_autolock("door_opened")

    @callback
    def set_door_state(self, is_open: bool | None) -> None:
        """Seed the contact's state at setup, without a read."""
        self.door_open = is_open
        self._door_before_outage = None

    @callback
    def async_contact_changed(self, is_open: bool | None) -> None:
        """The door moved. Read the lock now -- once, rate-capped -- unless
        the opening's read or the auto-lock has the close.

        A door movement is the one moment someone has certainly operated the
        lock, so this read replaces the timer. `None` means the contact went
        unknown or unavailable: recorded, no read. A `closed` with nothing
        known before it is not a move: recorded, no read, nothing armed.
        `door_open` follows the contact immediately; the bolt's position
        follows the read. On an older-command (`0x22`) lock nothing is read
        after the auto-lock is armed or cancelled (rework #118).
        """
        before, self.door_open = self.door_open, is_open
        held, self._door_before_outage = self._door_before_outage, None
        try:
            if is_open is None:
                # Kept across the outage: the state the door was last known in.
                self._door_before_outage = before if before is not None else held
                # A contact that has gone unknown cannot say the door is shut,
                # and a pending auto-lock is a bolt about to be thrown on that
                # assumption. Drop it rather than act on a sensor that stopped
                # answering.
                self._cancel_autolock("contact_unavailable")
                # A flow running keeps its own; its E5 then skips, the door
                # not known shut.
                self.logs("door_contact", state="unavailable", read="skipped")
                return
            state = "open" if is_open else "closed"
            if not is_open and before is None and held is not True:
                # A `closed` with nothing known before it is not a door move
                # (owner, 2026-10-21). `first_state`: the door never known --
                # the contact's first state after setup or an Options swap (it
                # loads ~40 s after the lock at a Core start), or its return
                # from an outage that began with nothing known. `not_a_close`:
                # its return from an outage in which the door was already
                # shut. Nothing is read, no window, no Home Assistant
                # auto-lock: a door nobody moved. Open before the outage, it
                # closed during it: a close.
                self.logs("door_contact", state=state, read="skipped",
                          reason="not_a_close" if held is False else "first_state")
                return
            self._auto_unlock_door(is_open)
            now = self._loop.time()
            self._last_door_event = (now, datetime.now(timezone.utc))
            self._arm_door_close_read(is_open)
            if self._arm_autolock(is_open):
                # The Home Assistant auto-lock armed, at any delay (owner,
                # 2026-10-13, policy § 2; at 0 since 2026-10-03): its confirm
                # is the read after the close, so the close is not read here
                # -- a read of our own only put the command behind it. An
                # auto-lock that never confirms reads the close instead
                # (`_read_close_left_to_autolock`).
                self.logs("door_contact", state=state, read="autolock")
                return
            if self.older_command:
                # An older-command (`0x22`) lock: a door move reads nothing
                # and connects for nothing (owner, 2026-12-18, rework #118:
                # "the holding idea would be dropped. No early connection.").
                # Its broadcast is the state; the door sensor serves the Home
                # Assistant auto-lock, armed above.
                self.logs("door_contact", state=state, read="skipped",
                          reason="older_lock")
                return
            if not is_open:
                # A close the Home Assistant auto-lock did not take: it is off,
                # or at 0 s it had nothing to send (the bolt already locked) --
                # or the link is stopping. Read at once, connecting for itself
                # if released (rework #67, owner 2026-12-04; #74), on every
                # lock (Step BD). Not the opening's path: its 2 s gap would
                # refuse a close soon after the opening's read.
                # While the opening's read still runs, it stands for the
                # close too (owner, 2026-12-05: "No second read"); it is not
                # a `_schedule_log_read` read, so `read pending` does not
                # cover it.
                if self._work.get("door_read"):
                    self.logs("door_contact", state=state, read="skipped",
                              reason="door_read")
                    return
                started = self._schedule_log_read("door_closed")
                if started:
                    # A door read: a reopening is read no sooner than 2 s
                    # after it, as after the opening's (rulebook § Door reads).
                    self._last_contact_read = now
                self.logs("door_contact", state=state, read="at_once", started=started)
                return
            if not self.connected and not self._may_connect_to_read():
                # Stopping: no connect of the read's own. Otherwise the read
                # connects for itself (owner, 2026-09-24).
                self.logs("door_contact", state=state, read="not_connected")
                return
            if now - self._last_contact_read < CONTACT_READ_MIN_GAP_S:
                self.logs("door_contact", state=state, read="rate_capped")
                return
            if self._operation_lock.locked():
                self.logs("door_contact", state=state, read="busy")
                return
            self._last_contact_read = now
            self.logs("door_contact", state=state,
                      read="scheduled" if self.connected else "connecting")
            self.hass.async_create_background_task(
                self._async_contact_read(),
                f"lockly_gattspeed contact read {self.address}",
            )
        finally:
            self._fire()

    async def _async_contact_read(self) -> None:
        """The door's own read, after an opening. An opening whose read answered and left the
        bolt held locked -- nothing unlocked it -- has the bolt read
        (`link_jam._jam_door_opened`, Step JAM, trigger B). Only a read
        that had a cursor before it: a first-ever read sets the cursor and
        brings no record, so it cannot say that nothing unlocked the bolt."""
        before = self.last_log_read
        cursor = self._cursor
        had_cursor = cursor is not None and cursor.loaded
        await self._async_log_until_answered(trigger="contact")
        if had_cursor and self.last_log_read is not before:
            self._jam_door_opened()

    @callback
    def _arm_door_close_read(self, is_open: bool) -> None:
        """A door move: say whether the close's read is left to our
        auto-lock's confirm (`_close_read_to_autolock`). A close the auto-lock
        does not take (it is off, or at 0 s it declines) is read at once in
        `async_contact_changed` (rework #67, #74); nothing is armed here."""
        self._close_read_to_autolock = False
        if is_open or self._stopping or self.older_command:
            # An older-command lock: no read of the close, the auto-lock's
            # stand-in included (rework #118). Its own confirm is unchanged.
            return
        if self._autolock_delay is not None:
            # Our auto-lock's confirm reads the log after the close, at any
            # delay and on any lock: the close is read there (owner,
            # 2026-10-05: close -> lock -> 0x94 -> let go; read again only
            # when that first 0x94 gets no answer, which the confirm does).
            # An auto-lock that never confirms reads the close instead
            # (`_read_close_left_to_autolock`) -- at 0 too, the flag is set
            # in `_arm_autolock` once the command really starts; a command
            # that skips inside it leaves the close's own read to stand in.
            # Since 2026-10-13 (K1, item 13) the contact's own close read is
            # left to the auto-lock at every armed delay as well, so this
            # flag is the one read of the close while it is armed.
            self._close_read_to_autolock = self._autolock_delay > 0
            self.logs("door_close_read", state="skipped", reason="autolock")
