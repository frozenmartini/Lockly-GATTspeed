"""The confirm: after an accepted command, read the lock's own log for it.

An ack says the lock accepted the command, never that the bolt arrived. So
the bolt's position after our command comes from the record the lock wrote
for it (owner's flow, 2026-09-22): ack, a first pause, a `0x94`; the record
not there yet, or the read dropped, a gap and a `0x94` again, up to
`CONFIRM_READ_TRIES` reads. A command its Wi-Fi push confirmed still waits
the pause and sends one `0x94`, for its Logbook row (rework #62).

**The confirm reads; it never sends a motor frame.** A read is safe to
repeat. A frame is sent again only by the press or the spot that sent it
(`link_retry.py`, `link_lockretry.py`), as a new command. When the reads
run out the command is published unconfirmed, a lock press takes the
lock-retry spot, and **the confirm fallback** reads the log again at each of
`CONFIRM_FALLBACK_AT_S`, connecting for itself. A jam read under the command
is not tried again by anything.

**A confirm is woken, never cancelled** (`_start_confirm`): a read cancelled
inside the exchange leaves a reply on its way into the next command's
buffer, and this protocol cannot recover from that.

It is one part of `LocklyLink`, which takes it in as a base class; the motor
that starts it is in `link_motor.py`.
"""

from __future__ import annotations

import asyncio
import time
from contextlib import suppress
from typing import Any

from homeassistant.core import callback

from .activity import bolt_locked
from .const import (
    CONFIRM_FALLBACK_AT_S,
    CONFIRM_FIRST_READ_DELAY_S,
    CONFIRM_POLL_GAP_S,
    CONFIRM_READ_TRIES,
    CONFIRM_TIMEOUT_S,
    JAM_OPEN_TYPES,
)
from .link_errors import CONNECT_FAILURES, READ_FAILURES
from .our_records import HOW_ACK_NUMBER, HOW_TIME, bolt_was_there


class ConfirmMixin:
    """The confirm, its verdict, and the fallback's reads.

    State it writes: `_confirm_task`, `_confirm_wake`, `_last_confirm_seq`,
    `_confirmed_seq`, `_confirm_fallback_task`, `_confirm_fallback_seq`,
    `unconfirmed`, and the deferred log read's three (`_log_read_deferred`,
    `_log_read_deferred_skipped`, `_log_read_deferred_n`: `link_activity.py`
    sets them while a confirm runs, and the confirm's end takes them).
    `_init_confirm()` (one call in `LocklyLink.__init__`) makes
    `_confirm_wake`; the rest are made in `LocklyLink.__init__`.

    State it reads and other parts write: the motor's `_command_seq`,
    `_last_command_at`, `_ack_event` and `_command_by_seq` (`link_motor.py`); the
    record matching's `_our_matched` and `_our_jammed` (`link_ours.py`);
    `_last_page_types`, `activity` and `last_log_read` (`link_activity.py`);
    the push's `_settled_seq` (`link_push.py`); `status`, `connected`,
    `_stopping`, and `hass`, `address`, `_loop` and `logs`, which every part
    uses.

    Host methods it calls: `_set_bolt`, `_logbook_write` and `_fire`
    (`link.py`); `async_read_access_log` and `_reschedule_log_read`
    (`link_activity.py`); `_give_up_our_record` (`link_ours.py`);
    `_pending_for` (`link_push.py`); `_async_connect` (`link_connect.py`);
    `_begin_work`, `_end_work` and `_async_connect_to_read` (the manager's,
    `link_manager.py`); `_lock_press_unconfirmed` and
    `_round_confirm_jammed` (`link_lockretry.py`); and `_burst_cut_since`
    (`link_burst.py`).
    """

    def _init_confirm(self) -> None:
        """The state this part owns (one call in `LocklyLink.__init__`)."""
        self._confirm_wake = asyncio.Event()
        """Set by `_start_confirm` so a superseded confirm leaves its gap at
        once. It is woken, never cancelled -- see `_start_confirm`."""

    @property
    def _confirming(self) -> bool:
        """A command's confirm is still running."""
        return self._confirm_task is not None and not self._confirm_task.done()

    def _recently_commanded(self) -> bool:
        """Within the confirm budget of one of our own motor commands."""
        if self._last_command_at is None:
            return False
        if self._confirmed_seq == self._command_seq:
            # Once our command is seen to have arrived, the bolt is not ours
            # any more: a change after that is someone else's. Without this a
            # face unlock 25 s after our auto-lock was taken for the auto-lock
            # and never read (2026-09-22 22:06Z, event 4652).
            return False
        return self._loop.time() - self._last_command_at[0] < CONFIRM_TIMEOUT_S

    @callback
    def _start_confirm(self, seq: int, lock: bool) -> None:
        """Start watching the bolt for `seq`. **The previous watcher is woken,
        never cancelled.**

        A confirm cancelled inside `_exchange` leaves a written status read
        whose reply is still on its way, and with no correlation id in this
        protocol that reply lands in the next command's buffer or is counted
        as unsolicited. That is the one condition the framing cannot recover
        from, and cancelling here was the only place the code manufactured
        it. The loop already stops on a newer sequence number; all a new
        command needs is to cut the old loop's gap short.
        """
        self._last_confirm_seq = seq
        self._confirm_wake.set()
        self._begin_work("confirm")
        self._confirm_task = self.hass.async_create_background_task(
            self._async_confirm(seq, lock),
            f"lockly_gattspeed confirm {self.address}",
        )

    async def _async_confirm(self, seq: int, lock: bool) -> None:
        """Watch the bolt, then end the work: the manager's finish rule.

        This is the last thing that needs the link -- the command has been
        acknowledged and only the bolt's arrival is outstanding -- so the
        finish belongs here rather than to the command that started it.
        """
        try:
            await self._async_confirm_loop(seq, lock, CONFIRM_FIRST_READ_DELAY_S)
        finally:
            # Drop our own handle *first*. The manager holds off while a
            # confirm is outstanding, and without this the confirm would see
            # its own still-running task and decline to finish -- leaving
            # the link up for good. A superseded watcher ends its work too:
            # the newer one's is still counted, so nothing finishes twice.
            if self._confirm_task is asyncio.current_task():
                self._confirm_task = None
                if (trigger := self._log_read_deferred) is not None:
                    skipped = self._log_read_deferred_skipped
                    n, self._log_read_deferred_n = self._log_read_deferred_n, None
                    self._log_read_deferred = self._log_read_deferred_skipped = None
                    # The deferral promised the trigger a read (a `push`
                    # read here is someone else's push's, asked for while
                    # this confirm ran). A try after the first keeps its
                    # number (2026-10-27).
                    self._reschedule_log_read(trigger, skipped, n=n)
            await self._end_work("confirm")

    async def _confirm_pause(self, seq: int, seconds: float) -> None:
        """Sleep `seconds`, or not at all if superseded already.

        The wake event is shared, so it is checked against the sequence number
        rather than trusted: a newer watcher clears it on its own first pause,
        and the older one may not have looked yet. The number is the truth and
        the event is only a way to stop sleeping on it.
        """
        if seq != self._command_seq:
            return
        self._confirm_wake.clear()
        if seconds <= 0:
            return
        with suppress(TimeoutError):
            async with asyncio.timeout(seconds):
                await self._confirm_wake.wait()

    async def _confirm_gap(self, seq: int) -> None:
        """The pause between confirm reads: `CONFIRM_POLL_GAP_S`."""
        await self._confirm_pause(seq, CONFIRM_POLL_GAP_S)

    def _log_verdict(self, seq: int) -> tuple[str, int | None]:
        """Has a read matched command `seq` to the record it made?

        `confirmed` -- `_match_our_records` credited it a record (by the
        ack's number when the two are equal, else by kind and time,
        `our_records`); `event_id` is that record's log number. `jam` --
        `door_jammed` or its sensor variant on the page under the number the
        ack carried (`how: ack_number`), or, when that number names nothing
        on the page, found by time for this command (`how: time`, rule 4,
        N1-21; `_our_jammed`). A jam record is never matched or credited.
        `repeat` -- nothing matched, and either the ack's number names
        another record on the page (M1: the bolt was already where it was
        sent, or the number names a stranger's newest record; it settles as
        before Step N, from that record), or (Step W2, W2-17) this answered
        read left the command pending with no candidate record at all and
        the bolt was already where it was sent (`bolt_at_send`): the lock
        wrote no record for it (`event_id` null; it settles with no record).
        Either way it credits nothing (`_settle_confirmed`). A match by time
        wins over both, being checked first, and a jam found by time wins
        over the second: the lock wrote a record for the command.
        `absent` -- not (yet) matched, and with `bolt_at_send` unknown or
        the other way, a command with no record stays `absent`.
        Every verdict is logged; the absent rows are the measurement.
        """
        ack = self._ack_event[1] if self._ack_event and self._ack_event[0] == seq else None
        wanted = self._our_matched.get(seq)
        extra: dict[str, Any] = {}
        jam = self._our_jammed.get(seq)
        if wanted is not None:
            verdict, open_type = "confirmed", self._matched_open_type(wanted)
        elif ack is not None and ack in self._last_page_types:
            open_type, wanted = self._last_page_types[ack], ack
            verdict = "jam" if open_type in JAM_OPEN_TYPES else "repeat"
            if verdict == "jam":
                extra["how"] = HOW_ACK_NUMBER
        elif jam is not None:
            verdict, open_type, wanted = "jam", jam.record.open_type, jam.record.event_id
            extra.update(how=HOW_TIME, stamp_minus_ack_s=jam.stamp_minus_ack_s,
                         candidates=jam.records)
        elif bolt_was_there(self._pending_for(seq)):
            verdict, open_type = "repeat", None
        else:
            verdict, open_type = "absent", None
        self.logs("confirm_log_record", event_id=wanted, open_type=open_type,
                  verdict=verdict, ack_number=ack, **extra)
        return verdict, open_type

    def _matched_open_type(self, event_id: int) -> int | None:
        """The type of a matched record: from the last page, else from the
        activity it joined when it was read (a page may have moved on since
        a door read matched it)."""
        open_type = self._last_page_types.get(event_id)
        if open_type is None:
            open_type = next((a.open_type for a in self.activity if a.event_id == event_id),
                             None)
        return open_type

    def _settle_confirmed(self, seq: int, lock: bool, open_type: int | None, *,
                          via: str, attempts: int, seconds: float,
                          repeat: bool = False) -> None:
        """The command's record has been matched: set the bolt from it and
        say so. `wanted` is the matched record's log number (`_our_matched`),
        never the ack's number -- except for a `repeat` verdict
        (`_log_verdict`): the bolt was already where it was sent, and the
        record the ack's number names sets it as before Step N, credited to
        nobody. That record is not ours, so it keys no Logbook row, arms no
        relock watch as ours, and the command still pending is retired once
        (`our_record_unmatched`, `ended: repeat`); no fallback reads follow.
        A repeat by the bolt (W2-17: no record, the bolt already there at
        the send) settles with no record: the commanded direction, unless a
        bolt-moving record numbered above the cursor at the send has set the
        position; it is retired once the same way.

        One place for the confirm and its fallback (review, 2026-10-07: the
        fallback cleared the flag but left the bolt to the read, which on a
        first-ever page sets nothing and so armed no hardware auto-lock watch).
        """
        if seq in self._settled_seq:
            return  # its push confirmed it, and said so once (`link_push`)
        self._confirmed_seq = seq
        wanted: int | None
        if repeat:
            ours = None
            ack = self._ack_event[1]  # type: ignore[index] - the verdict needs it
            entry = self._pending_for(seq)
            if ack in self._last_page_types:
                # The ack's number names a page record (M1): as before.
                wanted = ack
            else:
                # A repeat by the bolt (W2-17): no record at all. On a lock
                # whose counters have split the ack's number is no log
                # number, so "later" is what was written after the send:
                # above the cursor then. With no cursor then, nothing is
                # known to be later and the commanded direction stands.
                wanted = entry.cursor_at_send if entry is not None else None
            self._give_up_our_record(seq, "repeat", "repeat")
        else:
            wanted = ours = self._our_matched[seq]   # confirmed implies matched
        later = [] if wanted is None else [
            i for i, t in self._last_page_types.items()
            if i > wanted and bolt_locked(t) is not None]
        if later and self.status is not None:
            # Someone moved the bolt after our command and before this
            # read (a face unlock seconds after our lock). The newest
            # record has already set the position; ours is history.
            locked = self.status.locked
        else:
            locked = bolt_locked(open_type)
            if locked is None:
                # The record moves no bolt (a repeat's ack named a door
                # event), or a matched record has left the page: the
                # commanded direction stands, as it did when the ack arrived.
                locked = lock
            self._set_bolt(locked, source="command", record=ours)
        self.unconfirmed = False
        self.logs("confirmed", attempts=attempts, via=via, seconds=seconds,
                  locked=locked, open_type=open_type)
        extra = {} if via == "log" else {"via": via}
        self._logbook_write("command_confirmed",
                            command_id=self._command_by_seq.get(seq),
                            locked=locked, event_id=ours, seconds=seconds, **extra)
        self._fire()

    async def _async_confirm_loop(self, seq: int, lock: bool,
                                  first_delay: float) -> None:
        """Confirm by the lock's own log: the record the motor ack named.

        Owner's flow, 2026-09-22: ack -> `first_delay` -> `0x94`; dropped, or
        the record not there yet -> `CONFIRM_POLL_GAP_S` -> `0x94` again, up to
        `CONFIRM_READ_TRIES` reads. The pause exists because a read landing in
        the ~0.2 s after the motor stops is dropped about half the time.

        The bolt's position is then taken from the **record** (its type says
        locked or unlocked), never from the ack, and never assumed from the
        command. A read is safe to repeat; a motor frame is sent again only by
        the press or the spot that sent it, never by this loop. Running out of
        reads publishes `command_unconfirmed`, and a lock press that was
        accepted takes the lock-retry spot there (RT-27).

        **A command its push confirmed** (before the ack, in the pause, or
        between reads) still waits the pause, and then sends one `0x94` for
        its Logbook row (rework #62): `_async_row_read`.
        """
        started = time.monotonic()
        attempts = 0
        jammed = False
        await self._confirm_pause(seq, first_delay)
        while attempts < CONFIRM_READ_TRIES:
            if seq != self._command_seq or self._stopping:
                return  # a newer command owns the bolt now, or teardown does
            if self._confirmed_seq == seq:
                if seq in self._settled_seq:
                    await self._async_row_read(seq)
                return
            if not self.connected:
                # Waiting for the link is not a read, so it spends none of the
                # tries (review, 2026-09-23: it used to). It is bounded by
                # time instead, the same budget `_recently_commanded` uses.
                if time.monotonic() - started > CONFIRM_TIMEOUT_S:
                    break
                # Nothing reconnects on its own. A read is safe to repeat, and
                # so is the connection that carries it.
                try:
                    await self._async_connect()
                except CONNECT_FAILURES as err:
                    self.logs("confirm_reconnect_failed", attempt=attempts,
                              error=type(err).__name__)
                    await self._confirm_gap(seq)
                    continue
                self.logs("confirm_reconnected", attempt=attempts,
                          note="the link dropped mid-confirm; a read is safe "
                               "to repeat, so the connection was retaken")
                continue
            attempts += 1
            read_began = self._loop.time()
            try:
                await self.async_read_access_log(trigger="command", quick=True)
            except TimeoutError:
                self.logs("confirm_read_timeout", attempt=attempts,
                          note="ask again; a read is safe to repeat")
                await self._confirm_gap(seq)
                continue
            except READ_FAILURES as err:
                self.logs("confirm_read_failed", attempt=attempts,
                          error=type(err).__name__, burst_cut=self._burst_cut_since(read_began))
                await self._confirm_gap(seq)
                continue
            if seq != self._command_seq:
                return  # the read finished after a newer command took over
            verdict, open_type = self._log_verdict(seq)
            if verdict in ("confirmed", "repeat"):
                self._settle_confirmed(seq, lock, open_type, via="log", attempts=attempts,
                                       seconds=round(time.monotonic() - started, 2),
                                       repeat=verdict == "repeat")
                return
            if verdict == "jam":
                jammed = True
                self.logs("confirm_jammed", attempts=attempts, open_type=open_type,
                          note="the lock logged a jam for this command (under the "
                               "ack's number, or by time); not retried")
                # The lock answered with a jam: no record of ours is coming,
                # and no fallback reads for one (N1-15).
                self._give_up_our_record(seq, "jam")
                self._round_confirm_jammed(seq, open_type)
                break
            await self._confirm_gap(seq)

        if self._confirmed_seq == seq:
            return  # its push confirmed it during the last read or gap (W2)
        self.unconfirmed = True
        self.logs("command_unconfirmed", attempts=attempts,
                  commanded="locked" if lock else "unlocked",
                  note="this confirm retries nothing; a lock press takes the "
                       "lock-retry spot (`_lock_press_unconfirmed`)")
        self._logbook_write("command_unconfirmed", command_id=self._command_by_seq.get(seq),
                     commanded="locked" if lock else "unlocked", attempts=attempts)
        self._fire()
        self._lock_press_unconfirmed(seq, lock)
        if not jammed and not self._stopping:
            # A jam was read: the lock answered. Anything else gave up without
            # the record, so the log is read again a little later.
            self._start_confirm_fallback(seq, lock, "gave_up")

    async def _async_row_read(self, seq: int) -> None:
        """Command `seq` was confirmed by its push (`link_push`): one `0x94`
        (trigger `command`) on the link that is up, for the record that
        writes its Logbook row "by Home Assistant" at the ack (rework #62). Never
        tried again, and its verdict is not acted on: no jam, no
        unconfirmed, no fallback; the command is settled already. With the
        link down it is not sent: nothing connects only to read for a row.
        The record it misses comes with a later page."""
        if not self.connected or self._stopping or seq != self._command_seq:
            self.logs("access_log_skipped", trigger="command",
                      reason=("not connected" if not self.connected
                              else "stopping" if self._stopping else "superseded"))
            return
        read_began = self._loop.time()
        try:
            await self.async_read_access_log(trigger="command", quick=True)
        except TimeoutError:
            self.logs("confirm_read_timeout", attempt=1,
                      note="the push confirmed the command; not asked again")
        except READ_FAILURES as err:
            self.logs("confirm_read_failed", attempt=1, error=type(err).__name__,
                      burst_cut=self._burst_cut_since(read_began))

    @callback
    def _start_confirm_fallback(self, seq: int, lock: bool, after: str) -> None:
        """The confirm fallback's reads for `seq`, as a background task. An
        older one is left to stop by itself (it does at its next wake, on the
        newer command): cancelled inside a read it would leave a reply on its
        way into the next exchange's buffer."""
        if self._stopping:
            return
        self._confirm_fallback_seq = seq
        self._confirm_fallback_task = self.hass.async_create_background_task(
            self._async_confirm_fallback(seq, lock, after),
            f"lockly_gattspeed confirm fallback {self.address}",
        )

    async def _async_confirm_fallback(self, seq: int, lock: bool,
                                      after: str = "gave_up") -> None:
        """The confirm gave up: read the log again (owner, 2026-10-07).

        One read at each of `CONFIRM_FALLBACK_AT_S` after the give-up, stopping
        at the first that answers, or as soon as a newer command, another read
        that answered, or teardown makes it moot. Each try connects for itself
        when the link is released and lets go after, so a lock Apple's home hub
        is reading is left free for it between tries. A read only: this
        sends no motor frame (a frame sent again is a new call of
        `_async_motor_once` by the press or the spot).

        `after` says why it started (2026-10-08): `gave_up` -- the confirm
        ran out of reads -- or, for a frame that went out and started no
        confirm of its own, `no_ack`, `unreadable`, `mismatch`, `rejected`,
        `not_accepted` or `error`. With no ack there is no record id to find:
        its verdict is `absent`, and the read's worth is the records it
        brings in, which set the bolt as any read does.
        """
        started = self._loop.time()
        answered_before = self.last_log_read
        # The command stays pending for its record until this fallback ends
        # (N1-15): a read elsewhere, an answer without it, or the last try
        # retires it (`our_record_unmatched`, once). A newer command does
        # not: its reads still match the older command's record, oldest
        # first. Teardown (`async_stop`) retires it as `restart`.
        for attempt, at in enumerate(CONFIRM_FALLBACK_AT_S, 1):
            await asyncio.sleep(max(0.0, started + at - self._loop.time()))
            if self._stopping:
                return
            if seq != self._command_seq:
                self.logs("confirm_fallback_stopped", reason="newer_command",
                          attempt=attempt, after=after)
                return
            if self.last_log_read is not answered_before:
                self.logs("confirm_fallback_stopped", reason="log_read_elsewhere",
                          attempt=attempt, after=after)
                self._give_up_our_record(seq, "log_read_elsewhere")
                return
            self._begin_work("confirm_fallback")
            try:
                if not await self._async_connect_to_read("confirm_fallback"):
                    self.logs("confirm_fallback_read", attempt=attempt, after=after,
                              result="not_connected")
                    continue
                try:
                    await self.async_read_access_log(trigger="confirm_fallback",
                                                     quick=True)
                except TimeoutError:
                    self.logs("confirm_fallback_read", attempt=attempt, after=after,
                              result="timeout")
                    continue
                except READ_FAILURES as err:
                    self.logs("confirm_fallback_read", attempt=attempt, after=after,
                              result="failed", error=type(err).__name__)
                    continue
                verdict, open_type = self._log_verdict(seq)
                seconds = round(self._loop.time() - started, 2)
                self.logs("confirm_fallback_read", attempt=attempt, after=after,
                          result="answered", verdict=verdict, open_type=open_type,
                          seconds=seconds)
                if verdict in ("confirmed", "repeat") and seq == self._command_seq:
                    # The record is there after all: settled as the confirm
                    # would have, the bolt set from it.
                    self._settle_confirmed(seq, lock, open_type, via="fallback",
                                           attempts=attempt, seconds=seconds,
                                           repeat=verdict == "repeat")
                elif verdict == "jam" and seq == self._command_seq:
                    # The lock answered with a jam after all: no record of
                    # ours is coming (N1-21; as the confirm's own jam).
                    self.logs("confirm_jammed", attempts=attempt, open_type=open_type,
                              via="fallback",
                              note="the lock logged a jam for this command (under "
                                   "the ack's number, or by time); not retried")
                    self._give_up_our_record(seq, "jam")
                    self._round_confirm_jammed(seq, open_type)
                    self._fire()
                else:
                    self._give_up_our_record(seq, "fallback_read")
                    self._fire()
                return
            finally:
                await self._end_work("confirm_fallback")
        self.logs("confirm_fallback_gave_up", attempts=len(CONFIRM_FALLBACK_AT_S), after=after,
                  note="no answer; the next door change or command reads again")
        self._give_up_our_record(seq, "fallback_gave_up")
