"""The no-sensor window: a short run of log reads after an unlock of ours.

A lock with no door contact has nothing that says when its
own auto-lock locked the bolt again. So after an unlock **of ours** whose frame
left (Step R, Part B, N01-N06), this file reads the lock's log a few times,
30 s apart, up to just past the lock's own auto-lock delay: at 33/63/93/123/153
s for a delay of 120 s. A read that finds the bolt locked ends the run. It
only reads; nothing here sends a command. It is one part of `LocklyLink`,
which takes it in as a base class; the connection object is in `link.py`.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone

from homeassistant.core import callback

from .const import (
    NOSENSOR_DELAY_MAX_S,
    NOSENSOR_END_MARGIN_S,
    NOSENSOR_OFFSET_S,
    NOSENSOR_STEP_S,
)
from .link_errors import READ_FAILURES


def nosensor_plan(delay_s: float | None) -> list[float]:
    """The window's reads, in seconds from the frame leaving (N03).

    `30 * k + 3` for k = 1, 2, ... while it is no later than `delay_s + 33`:
    120 gives 33/63/93/123/153, 45 gives 33/63, and 0 (the lock's auto-lock
    off), a negative or an unknown delay none. A delay beyond the app's own
    limit (`NOSENSOR_DELAY_MAX_S`) is refused before this is asked."""
    if delay_s is None or delay_s <= 0 or NOSENSOR_STEP_S <= 0:
        return []
    end = delay_s + NOSENSOR_END_MARGIN_S + 1e-9   # the 153 of 120 is in
    slots: list[float] = []
    k = 1
    while (at := NOSENSOR_STEP_S * k + NOSENSOR_OFFSET_S) <= end:
        slots.append(at)
        k += 1
    return slots


def _offsets(slots) -> list[float]:
    """A window's reads as its records give them, in seconds from the send."""
    return [round(s, 2) for s in slots]


@dataclass
class NoSensorWindow:
    """One window: the unlock it watches and where its reads have got to."""

    gen: int
    command_id: str | None
    sent_at: float
    """Loop time the frame left: every slot is timed from here, never from
    the press, the ack or a later read (N05, Q1)."""
    sent_utc: datetime
    """The same instant on the wall clock, against `_bolt_read_utc`: only an
    observation at or after it can end the window (E5's ordering)."""
    delay_s: int
    slots: tuple[float, ...]
    next: int = 0


@dataclass
class NoSensorState:
    """The mixin's whole state, one object made by `_init_nosensor()`, one call in `LocklyLink.__init__`."""

    gen: int = 0
    window: NoSensorWindow | None = None
    task: asyncio.Task | None = None
    reading: bool = False
    finishing: bool = False    # the read's finish may own a disconnect now
    cancelled: asyncio.Task | None = None    # the last task an ending cancelled


class NoSensorMixin:
    """The finite window of log reads after an unlock of ours (Part B).

    **Armed only** from `on_written` (`link_motor.py`), the one place a frame is
    known to have left: an unlock of ours, on a lock with no configured door
    contact (Apple Home in use or not, Step BD), with the lock's auto-lock delay known
    and above 0 at that moment (snapshotted; a later status read does not
    re-plan it). An unlock that is not ours, seen by a read or a push, never
    starts or extends one (N02). A sent unlock with no ack arms it too (Q1:
    "observe the unknown outcome with reads only").

    **Each slot** is one access-log read through the existing capability
    routing (`async_read_access_log`: group 1 `0x94`, group 2 its one-shot log,
    after a status read only on a connection that has read none), reusing a
    link that is up or connecting cold, as
    maintenance work that finishes with no tail (K's call 8). A slot due while
    a command, its confirm or another read has the lock is skipped and
    recorded -- no catch-up burst -- except the final one, which waits for the
    lock to be free until the next slot would have been due, then expires. A
    read that fails spends its slot; nothing is retried.

    **It ends** at a post-send observation finding the bolt locked (its own
    read, or anyone's: a poll, a confirm, a push), at its last slot (the state
    is left as last read; nothing is inferred from time), at a newer unlock of
    ours (a new generation replaces it), at stop, or when a contact is
    configured. An ending never cuts a read off: a read
    in flight finishes, and its result no longer counts. Nothing persists
    across a restart. **It only reads: nothing here sends a command.**

    State it owns, created by `_init_nosensor()` (one call in
    `LocklyLink.__init__`): `_nosensor`.

    State it reads and other parts write: `status`, `_bolt_read_utc`,
    `_door_contact`, `_confirming`,
    `_motor_pending`, `_operation_lock`, `connected`, `_stopping`, `_loop`,
    `hass`, `address`, `logs`.

    Host methods it calls: `_begin_work` / `_end_work` with `tail="no_tail"`,
    `_may_connect_to_read`, `_async_connect_to_read` (`link_manager.py`) and
    `async_read_access_log` (`link_activity.py`).
    """

    def _init_nosensor(self) -> None:
        """The state this part owns (one call in `LocklyLink.__init__`)."""
        self._nosensor = NoSensorState()   # the no-sensor window's (`link_nosensor.py`)

    @callback
    def _nosensor_unlock_written(self, command_id: str | None) -> None:
        """An unlock of ours left (called from `on_written`): arm the window,
        or replace the running one with a new generation (N04, N11)."""
        if self._stopping or self._door_contact is not None:
            return
        state = self._nosensor
        running = state.window is not None
        if self.status is None:
            # Nothing has said the lock's delay yet: no window, said once per
            # unlock. A window still running watches an older unlock
            # the lock has restarted its timer on: it ends too.
            if running:
                self._nosensor_end("delay_unknown")
            self.logs("nosensor_window", state="skipped", reason="delay_unknown",
                      command_id=command_id)
            return
        delay_s = self.status.autolock_delay_s
        if delay_s > NOSENSOR_DELAY_MAX_S:
            # Longer than the app lets anyone set (1080 minutes): not a delay
            # to plan reads from (owner, 2026-10-14).
            if running:
                self._nosensor_end("delay_out_of_range")
            self.logs("nosensor_window", state="skipped", reason="delay_out_of_range",
                      delay_s=delay_s, command_id=command_id)
            return
        slots = nosensor_plan(delay_s)
        if not slots:
            # The lock's own auto-lock is off: it will not relock by itself.
            if running:
                self._nosensor_end("delay_off")
            return
        state.gen += 1
        state.window = NoSensorWindow(
            gen=state.gen, command_id=command_id, sent_at=self._loop.time(),
            sent_utc=datetime.now(timezone.utc), delay_s=delay_s, slots=tuple(slots),
        )
        self.logs("nosensor_window", state="rearmed" if running else "armed",
                  delay_s=delay_s, slots=_offsets(slots),
                  command_id=command_id)
        if state.task is None or state.task.done():
            state.task = self.hass.async_create_background_task(
                self._async_nosensor_window(),
                f"lockly_gattspeed no-sensor window {self.address}",
            )

    @callback
    def _nosensor_recheck(self) -> None:
        """The door contact may have changed (K2's applier): a window on a
        lock that now has one ends (N12). Apple Home use ends nothing (Step
        BD, BD-13: "No door sensor window arm it. No skip.")."""
        if self._nosensor.window is None:
            return
        if self._door_contact is not None:
            self._nosensor_end("contact")

    @callback
    def _nosensor_halt(self) -> None:
        """Teardown: the window ends and its task is cancelled, a read in
        flight included. A finish already releasing its client is awaited:
        teardown no longer holds that client to disconnect it itself."""
        if self._nosensor.window is not None:
            self._nosensor_end("stop")
        task = self._nosensor.task
        if task is not None and not task.done() and not self._nosensor.finishing:
            task.cancel()

    async def _async_nosensor_reaped(self) -> None:
        """Teardown, after the transport drop: wait for the cancelled task to
        finish, so nothing of the window outlives the link."""
        state = self._nosensor
        tasks = [t for t in (state.task, state.cancelled)
                 if t is not None and t is not asyncio.current_task()]
        state.task = state.cancelled = None
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    @callback
    def _nosensor_end(self, reason: str) -> None:
        """End the window without cutting a read off: a sleeping task is
        cancelled, a reading one finds the window gone when its read ends."""
        state = self._nosensor
        window, state.window = state.window, None
        if window is None:
            return
        self.logs("nosensor_window", state="ended", reason=reason,
                  delay_s=window.delay_s, slots=_offsets(window.slots),
                  done=window.next, command_id=window.command_id)
        if state.task is not None and not state.task.done() and not state.reading:
            state.task.cancel()
            state.cancelled, state.task = state.task, None

    def _nosensor_busy(self) -> str | None:
        """What has the lock now, if anything: a slot never comes between a
        command and its confirm, nor queues behind another read."""
        if self._confirming:
            return "confirm"
        if self._motor_pending:
            return "command"
        if self._operation_lock.locked():
            return "read"
        return None

    def _nosensor_seen_locked(self, window: NoSensorWindow) -> bool:
        """A post-send observation found the bolt locked: anyone's read
        completed at or after the frame left (E5's `_bolt_read_utc` ordering).
        A locked status from before the send does not count."""
        return (self.status is not None and self.status.locked
                and self._bolt_read_utc is not None
                and self._bolt_read_utc >= window.sent_utc)

    async def _async_nosensor_window(self) -> None:
        """Run the window's slots, generation by generation. Observes only."""
        state = self._nosensor
        while True:
            window = state.window
            if window is None or self._stopping:
                return
            loop = self._loop
            if window.next >= len(window.slots):
                state.window = None
                self.logs("nosensor_window", state="exhausted", delay_s=window.delay_s,
                          slots=_offsets(window.slots), command_id=window.command_id,
                          note="the bolt is left as last read; nothing is inferred")
                return
            wait = window.sent_at + window.slots[window.next] - loop.time()
            if wait > 0:
                await asyncio.sleep(wait)
                continue    # re-read: the window may be newer, or gone
            now = loop.time()
            while (window.next + 1 < len(window.slots)
                   and window.sent_at + window.slots[window.next + 1] <= now):
                # Elapsed and superseded: no catch-up burst (N11).
                self.logs("nosensor_read", slot_s=round(window.slots[window.next], 2),
                          outcome="skipped", reason="superseded")
                window.next += 1
            slot_s = window.slots[window.next]
            final = window.next == len(window.slots) - 1
            if self._nosensor_seen_locked(window):
                state.window = None
                self.logs("nosensor_window", state="relocked", delay_s=window.delay_s,
                          slots=_offsets(window.slots), slot_s=round(slot_s, 2),
                          seen="observation", command_id=window.command_id)
                return
            busy = self._nosensor_busy()
            deadline = window.sent_at + slot_s + NOSENSOR_STEP_S
            if final and now >= deadline:
                # A previous read or its release may have lasted past this
                # deadline even though nothing else has the lock now.
                self.logs("nosensor_read", slot_s=round(slot_s, 2), outcome="expired",
                          reason=busy or "deadline")
                window.next += 1
                continue
            if busy is not None:
                if not final:
                    self.logs("nosensor_read", slot_s=round(slot_s, 2), outcome="skipped",
                              reason=busy)
                    window.next += 1
                    continue
                # The final slot must run once the lock is free -- until the
                # moment the next slot would have been due, then it expires.
                # 1 s at the production step, as the relock watch waits.
                await asyncio.sleep(min(NOSENSOR_STEP_S / 30, deadline - now))
                continue
            if not self.connected and not self._may_connect_to_read():
                # Teardown: not ours to connect through.
                self.logs("nosensor_read", slot_s=round(slot_s, 2), outcome="abandoned")
                window.next += 1
                continue
            window.next += 1
            outcome = await self._async_nosensor_read(slot_s)
            if state.window is not window:
                continue    # ended or replaced during the read: it does not count
            if outcome == "locked":
                state.window = None
                self.logs("nosensor_window", state="relocked", delay_s=window.delay_s,
                          slots=_offsets(window.slots), slot_s=round(slot_s, 2),
                          seen="read", command_id=window.command_id)
                return

    async def _async_nosensor_read(self, slot_s: float) -> str:
        """One slot's read, as the relock watch reads: protected while it
        runs, let go on its way out, never a window of its own (no tail).
        Each outcome is written where it happens, so every value is spelled
        out for the logs' alarm rules."""
        state = self._nosensor
        state.reading = True
        slot = round(slot_s, 2)
        self._begin_work("nosensor_read", tail="no_tail")
        try:
            if not await self._async_connect_to_read("nosensor_read"):
                # Also `read_connect_failed`; it spends the slot.
                self.logs("nosensor_read", slot_s=slot, outcome="connect_failed")
                return "connect_failed"
            try:
                await self.async_read_access_log(trigger="nosensor_read", quick=True)
            except TimeoutError:
                self.logs("nosensor_read", slot_s=slot, outcome="read_timeout")
                return "read_timeout"
            except READ_FAILURES as err:
                self.logs("nosensor_read", slot_s=slot, outcome="read_failed",
                          error=type(err).__name__)
                return "read_failed"
            if self.status is not None and self.status.locked:
                self.logs("nosensor_read", slot_s=slot, outcome="locked")
                return "locked"
            self.logs("nosensor_read", slot_s=slot, outcome="unlocked")
            return "unlocked"
        finally:
            # Still reading until the release is done: an ending meanwhile
            # must not cancel the task inside the disconnect.
            state.finishing = True
            try:
                await self._end_work("nosensor_read", tail="no_tail")
            finally:
                state.finishing = False
                state.reading = False
