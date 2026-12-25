"""A jammed lock: the check that reads the bolt, and the lock entity's Jammed.

Step JAM (owner, 2026-10-27). The lock logs a lock it could not finish as an
ordinary lock record (43 for ours and the app's), so the log alone shows a
jammed bolt as locked. Only the status read (`0x1E`) reads the bolt, and only
the motor ack's `failure_0x01` says a lock of ours failed. Two triggers start
**the jam check** -- `0x1E`, then the log (`0x94`, or an older lock's own log
read):

- **`ack`** -- our lock answered `failure_0x01` (`link_motor.py`, the motor). The
  lock is not sent again by anything (*"we can't resend lock command if it
  risk jamming more"*): the press takes no lock-retry spot, a standing spot
  leaves (`jam`), an armed Home Assistant auto-lock is cancelled (`jam`).
  `0x1E` unlocked, or no `0x1E` answer: Jammed. Locked: no jam. An unlock
  record later in the log than the failed lock's own 43 is a new unlock --
  the person at the door fixing it -- and no jam (owner, 2026-10-27). A lock
  waiting behind the failed one is not sent (owner, "4 skip").
- **`door`** -- the door opened (the Aqara), the opening's log read answered,
  and the bolt is still held locked: nothing unlocked it (`link_door.py`).
  `0x1E` locked: nothing. Unlocked: the log is read again; an unlock record
  in it is a late record and the bolt is just unlocked, none is Jammed; no
  answer changes nothing.

A third, **`record`**, re-checks a standing jam: while Jammed, a log record
saying locked is not taken as locked (the failed lock's own 43 can come in a
later read); `0x1E` alone decides.

While a check runs, log records set no bolt (`_jam_holds_records`): its own
`0x1E` is the read, and the records any read brought meanwhile are kept for
its verdict, as is a bolt reading newer than its `0x1E`. **Jammed clears** at a reading that the bolt locked or a
new unlock was made (`_jam_bolt_read`); one that only says unlocked keeps it.
Nothing raises a persistent notification: the entity's Jammed state is the
alert, and anything louder is the person's own automation (owner).

Reads only; nothing here sends a motor frame.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

from homeassistant.core import callback

from .activity import APP_LOCKS, bolt_locked
from .link_errors import _LOGGER, READ_FAILURES
from .our_records import stamp_of
from .read_policy import next_gap

JAM_ACK_RESULT = 0x01
"""The motor ack's result for a lock the lock could not finish
(`failure_0x01`): seen on 2026-10-06 and 2026-10-27, each time with the bolt
held. Other failure results keep their own path."""

JAM_CHECK = "jam_check"
"""The `trigger` of the check's reads, and its piece of work."""

JAM_RECORD_WINDOW_S = 10.0
"""How long before the `failure_0x01` ack the failed lock's own record can
be stamped. 10-27 4:48 PM: stamped 5.8 s before the ack (the ack took
4.96 s), past most of `OUR_RECORD_WINDOW_S`'s 6 s, which accepted commands
fit (1.6-4.0 s, 196 matches)."""

_READ_KIND = "door_change"
"""The check's reads try again as the door's read does (`read_policy`)."""


class JamMixin:
    """The jam check and the Jammed state.

    State it owns: `jammed`, `_jam_check`, `_jam_task`, `_jam_ack_queued`,
    `_jam_held`, `_jam_anchor`, `_jam_ack_utc`, `_jam_reading_after`.
    `_init_jam()` (one call in `LocklyLink.__init__`) makes the last five;
    `jammed`, `_jam_check` and `_jam_task` are made in `LocklyLink.__init__`.

    State it reads and other parts write: `status`,
    `assumed_locked`, `locked_now`, `_stopping`.

    Host methods it calls: `_async_connect_to_read`, `_begin_work`,
    `_end_work` (the manager's), `async_poll`, `async_read_access_log`,
    `_autolock_leave`, `_cancel_autolock`, `_recently_commanded`, `_set_bolt`,
    `logs`, `_fire`.
    """

    def _init_jam(self) -> None:
        """The state this part owns (one call in `LocklyLink.__init__`)."""
        self._jam_ack_queued = False
        """Our lock failed while another check ran: an `ack` check follows it."""
        self._jam_held: list = []
        """Bolt-moving log records held while a check runs, for its verdict."""
        self._jam_anchor: int | None = None
        """A `record` check's own record: an unlock later than it is new."""
        self._jam_ack_utc: datetime | None = None
        """When our last lock answered `failure_0x01`."""
        self._jam_reading_after: bool | None = None
        """The newest bolt reading since the check's own `0x1E`, if any."""

    # ── The triggers ───────────────────────────────────────────────────────

    @callback
    def _lock_jammed_ack(self, seq: int, command_id: str | None,
                         ack_fields: dict[str, Any]) -> None:
        """Our lock (`seq`) answered `failure_0x01`: end every lock try and
        read the bolt. Called by the motor before it raises `LockJammed`."""
        self.logs("jam_suspected", trigger="ack", command_id=command_id,
                  result_name=ack_fields.get("result_name"),
                  door_flags=ack_fields.get("door_flags"))
        _LOGGER.warning("%s: the lock answered the lock command with %s (the bolt "
                        "did not lock); it is not sent again, and the bolt is read",
                        self.name, ack_fields.get("result_name"))
        self._jam_ack_utc = datetime.now(timezone.utc)
        # No lock press is registered for `seq`: one registers only at an
        # accepted ack (`register_lock_press`).
        if self._autolock_spot is not None:
            self._autolock_leave("jam", by=command_id)
        self._cancel_autolock("jam")
        self._start_jam_check("ack")

    @callback
    def _jam_door_opened(self) -> None:
        """The door's opening was read (`link_door.py`) and the bolt is still
        held locked: nothing unlocked it, so read the bolt (trigger B). It
        acts on the opening, whether or not the door has shut again by the
        time its read answered (a person walking out shuts it in seconds)."""
        if (self._stopping or self.jammed or self._jam_check is not None
                or self.locked_now is not True
                or self.assumed_locked is False or self._recently_commanded()):
            return
        self.logs("jam_suspected", trigger="door",
                  note="the door opened with the bolt held locked and no unlock "
                       "seen; 0x1E reads the bolt")
        self._start_jam_check("door")

    @callback
    def _jam_holds_records(self, moving: list[Any]) -> bool:
        """New log records that move the bolt (`moving`, oldest first) are
        about to set it (`_position_from_records`): True when they must not.
        While a check runs, none does; while Jammed, one saying locked does
        not, and starts a check of its own. Held records are kept for the
        check's verdict, whichever read brought them (`_jam_held`)."""
        newest = moving[-1]
        if self._jam_check is not None:
            reason = "checking"
        elif self.jammed and bolt_locked(newest.open_type):
            reason = "jammed"
        else:
            return False
        self.logs("jam_record_held", event_id=newest.event_id,
                  open_type=newest.open_type, reason=reason)
        if reason == "jammed":
            self._start_jam_check("record")
            if self._jam_check == "record":
                # The record it re-checks: an unlock later than it is new.
                self._jam_anchor = newest.event_id
        if self._jam_check is not None:
            self._jam_held.extend(moving)
        return True

    # ── The check ──────────────────────────────────────────────────────────

    @callback
    def _start_jam_check(self, trigger: str) -> None:
        if self._stopping:
            return
        if self._jam_check is not None:
            if trigger == "ack":
                # Our lock failed while another check runs: it gets its own
                # check, `0x1E` read after the failure, when that one ends.
                self._jam_ack_queued = True
            return
        self._jam_check = trigger
        self._jam_held = []
        self._jam_anchor = None
        self._jam_reading_after = None
        self._jam_task = self.hass.async_create_background_task(
            self._async_jam_check(trigger), f"lockly_gattspeed jam check {self.address}")

    async def _async_jam_check(self, trigger: str) -> None:
        """`0x1E`, then (not for `record`, nor after `door`'s locked) the
        log; then the verdict. A maintenance read: it neither starts nor
        resets the idle window."""
        self._begin_work(JAM_CHECK, tail="no_tail")
        status_locked: bool | None = None
        records: list[Any] | None = None
        log = "not_read"
        try:
            status_locked = await self._jam_read(status=True)
            if status_locked is not None:
                # Readings from here on are newer than the check's own `0x1E`.
                self._jam_reading_after = None
            if trigger == "ack" or (trigger == "door" and status_locked is False):
                records = await self._jam_read(status=False)
                log = "failed" if records is None else "answered"
            if self._stopping:
                return
            self._jam_verdict(trigger, status_locked, records, log)
        finally:
            self._jam_check = None
            self._jam_held = []
            self._jam_anchor = None
            self._jam_reading_after = None
            await self._end_work(JAM_CHECK, tail="no_tail")
            if self._jam_ack_queued:
                self._jam_ack_queued = False
                self._start_jam_check("ack")

    async def _jam_read(self, *, status: bool) -> Any:
        """One read of the check, tried again on the door read's gaps: the
        bolt's `locked` (`0x1E`), or the new log records (`0x94`). None when
        no read answered."""
        what = "status" if status else "log"
        attempt = 0
        while True:
            attempt += 1
            if self._stopping or not await self._async_connect_to_read(JAM_CHECK):
                self.logs("jam_check_read", read=what, attempt=attempt, result="not_connected")
                return None
            gap = next_gap(_READ_KIND, attempt)
            try:
                if status:
                    return (await self.async_poll(trigger=JAM_CHECK, quick=True)).locked
                return await self.async_read_access_log(trigger=JAM_CHECK, quick=True)
            except Exception as err:  # noqa: BLE001 - the check must reach its verdict
                # Beyond `READ_FAILURES`, an error in the page's processing
                # would kill the task and leave a failed lock not Jammed.
                if not isinstance(err, (TimeoutError, *READ_FAILURES)):
                    _LOGGER.debug("%s: jam check read failed", self.name, exc_info=True)
                self.logs("jam_check_read", read=what, attempt=attempt, result="failed",
                          error=type(err).__name__, next_in_s=gap)
            if gap is None:
                return None
            await asyncio.sleep(gap)

    @callback
    def _jam_verdict(self, trigger: str, status_locked: bool | None,
                     records: list[Any] | None, log: str) -> None:
        """What the check found. The entity already follows its `0x1E`.

        The records are every bolt-moving record held while it ran, its own
        log read's and any other read's (`_jam_held`), in log order. A
        locked reading that landed after its `0x1E` (a push, a status read,
        a confirm) is newer than that `0x1E` and wins (`_jam_reading_after`).
        """
        held = {r.event_id: r for r in self._jam_held}
        held.update((r.event_id, r) for r in records or []
                    if bolt_locked(r.open_type) is not None)
        moving = [held[k] for k in sorted(held)]
        unlock_found = any(bolt_locked(r.open_type) is False for r in moving)
        if status_locked is True or self._jam_reading_after is True:
            result = "locked"                   # `_jam_bolt_read` cleared any jam
        elif trigger in ("ack", "record") and self._jam_unlock_after(trigger, moving):
            # An unlock record later than the failed lock's own record is a
            # new unlock: the lock worked (owner, 2026-10-27: people are at a
            # jammed door and unlock it to fix it). One with no such record
            # before it may be older than the failed lock, and keeps the jam.
            result = "unlocked_after"
            if status_locked is None:
                self._set_bolt(False, source="log")
            self._set_jammed(False, source="log", locked=False)
        elif trigger == "ack":
            # The lock's own failure stands; a log 43 never overrules it.
            result = "jammed" if status_locked is False else "no_status"
            self._set_jammed(True, source="ack", status_locked=status_locked)
        elif trigger == "door":
            if status_locked is None:
                result = "no_status"
            elif unlock_found:
                result = "unlocked"             # a late unlock record: no jam
            elif log != "answered":
                result = "no_log"               # no answer is no evidence: nothing changes
            else:
                result = "jammed"
                self._set_jammed(True, source="door", status_locked=status_locked)
        else:
            # `record`: the jam stands unless the bolt read locked.
            result = "no_status" if status_locked is None else "jammed"
        self.logs("jam_check", trigger=trigger, status_locked=status_locked, log=log,
                  unlock_found=unlock_found if log == "answered" or moving else None,
                  held=len(self._jam_held), result=result, jammed=self.jammed)

    def _jam_unlock_after(self, trigger: str, moving: list[Any]) -> bool:
        """An unlock record later in the log than the failed lock's own
        record: for `record`, the record that started the check; for `ack`,
        the newest Bluetooth lock record held (`APP_LOCKS`: the failed lock
        writes 43 like any) stamped within `JAM_RECORD_WINDOW_S` before the
        ack. No such record, or no
        usable stamp: no anchor, and the jam stands."""
        if trigger == "record":
            anchor = self._jam_anchor
        else:
            anchor = max((r.event_id for r in moving if self.jam_own_record(r)),
                         default=None)
        return anchor is not None and any(
            bolt_locked(r.open_type) is False and r.event_id > anchor for r in moving)

    def jam_own_record(self, record: Any) -> bool:
        """Whether `record` is the failed lock's own record: a Bluetooth lock
        record (`APP_LOCKS`) stamped within `JAM_RECORD_WINDOW_S` before our
        last lock's `failure_0x01` ack. Dispatch does not hand such a record
        to the automations (owner, 2026-12-10); its event and Logbook entry are
        unchanged. No ack yet, or no usable stamp: False."""
        ack = self._jam_ack_utc
        if ack is None or getattr(record, "open_type", None) not in APP_LOCKS:
            return False
        at = stamp_of(record)
        return at is not None and ack - timedelta(seconds=JAM_RECORD_WINDOW_S) <= at <= ack

    # ── The state ──────────────────────────────────────────────────────────

    @callback
    def _set_jammed(self, on: bool, *, source: str, **detail: Any) -> None:
        """The lock entity's Jammed, set or cleared, said once per change."""
        if self.jammed is on:
            return
        self.jammed = on
        self.logs("jammed", state="set" if on else "cleared", source=source, **detail)
        if on:
            _LOGGER.warning("%s is jammed: the last lock did not lock the bolt (%s)",
                            self.name, source)
        self._fire()

    @callback
    def _jam_bolt_read(self, locked: bool, source: str) -> None:
        """A reading of the bolt has landed (`_set_bolt`, the status read).
        Locked clears a jam, from any source; unlocked clears it only from a
        log record or our own command (an unlock was made). A status read or
        a push saying unlocked keeps it (`apply_push` clears for a push whose
        code is an unlock). While a check runs, the reading is kept for its
        verdict (`_jam_reading_after`)."""
        if self._jam_check is not None:
            self._jam_reading_after = locked
        if self.jammed and (locked or source in ("log", "command")):
            self._set_jammed(False, source=source, locked=locked)
