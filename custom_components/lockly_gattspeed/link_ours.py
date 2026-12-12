"""Our own commands and the records they make: from the ack to the record,
and what is kept of a command still waiting through a restart.

The lock writes a record for a command it ran, and a later read brings it
in. Which record is ours is decided by `our_records.py` (the ack's number
when the two agree, else kind and time), never by the ack alone. What is
here is the link's side of that:

* `_our_command_acked`: an accepted ack leaves the command pending;
* `_match_our_records`, `_credit_record`: a read's new records are matched
  to the pending commands, and each credit is kept under the record's log
  number (the ack time, who pressed, the command id);
* `_our_record_unmatched`, `_give_up_our_record`: a command that gets no
  record is retired once, and credited to nobody;
* `sent_by_us`, `command_for`, `pressed_by`, `ack_time_for`: what the
  Logbook row and the entities ask about a record;
* **saved through a restart** (rework #50, #62): the commands still waiting
  are saved beside the activity bookmark, with the console's two times, so
  after a restart the next page still names them "by Home
  Assistant"
  (`_save_waiting`, `restore_waiting`).

Safety-adjacent: `_our_command_acked`, `_match_our_records` and
`_give_up_our_record` are entangled with the motor and its confirm, which
write and read the same state. Change them only with that in mind.

**Nothing here sends, reads or schedules anything on the lock.** It is one
part of `LocklyLink`, which takes it in as a base class; the motor is in
`link_motor.py`, the confirm in `link_confirm.py`, and the log reads in
`link_activity.py`.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .activity import ActivityRecord, our_command_kind
from .const import ACK_TIMES_KEEP, JAM_OPEN_TYPES, OUR_RECORD_WINDOW_S
from .link_errors import _LOGGER
from .our_records import (
    ACK_RESTARTED,
    MatchedRecord,
    PendingCommand,
    bolt_sent_there,
    classify_ack,
    command_from_saved,
    command_to_saved,
    find_jams,
    keep_last,
    match as match_our_records,
)


class OursMixin:
    """The pending commands, their credits, and the saved waiting list.

    State it writes: `_our_pending` (the motor's accepted commands not yet
    matched; the restored ones join it here), `_our_matched`, `_our_jammed`,
    `_ack_times`, `_pressed_by`, `_command_by_event` (all keyed by the
    matched record's log number, never the ack number, but `_our_matched`
    and `_our_jammed`, which are keyed by command sequence), and, at a
    restore only, the console's `_bolt_push_utc` and `_page_asked_utc`.
    `_init_ours()` (one call in `LocklyLink.__init__`) makes `_pressed_by` and
    `_command_by_event`; the rest are made in `LocklyLink.__init__`.

    State it reads and other parts write: `_cursor` (the activity bookmark,
    `link_activity.py`: its `ours`, `waiting`, `last_ack_number` and the
    console's two times are written through it), the push's `_settled_seq`
    (`link_push.py`), `_stopping`, and `hass`, `address`, `name` and `logs`,
    which every part uses.

    Host methods it calls: none. The motor, the confirm, the log reads and
    the console call it.
    """

    def _init_ours(self) -> None:
        """The state this part owns (one call in `LocklyLink.__init__`)."""
        self._pressed_by: dict[int, str] = {}
        """log record number -> the Home Assistant person who pressed (`pressed_by`)."""
        self._command_by_event: dict[int, str] = {}
        """log record number -> the `command_id` of our command matched to it."""

    def _our_command_acked(self, ack: Any, *, seq: int, kind: str,
                           command_id: str | None, pressed_by: str | None,
                           sent_utc: datetime, cursor_at_send: int | None,
                           bolt_at_send: bool | None = None) -> None:
        """An accepted motor ack: leave the command pending for the record it
        made, which a read will bring in (`_match_our_records`).

        Nothing is credited here, and every accepted ack leaves a pending
        entry (Step W2, W2-16): the ack's number is the next record number
        and a command that moves nothing does not use it up, so an ack equal
        to the last one says nothing. `bolt_at_send` is where the entity
        showed the bolt at the send; a command sent to a bolt already there
        that an answered read finds no record for is a repeat
        (`_log_verdict`, W2-17). An ack below the last is a counter restart
        (a factory reset), logged and matched like any other. A refused
        command makes no record and is left out, as before.
        """
        if ack.rejected:
            return
        # With no cursor (none set yet) there is no last ack number: no
        # restart can be seen, and the command is still left pending.
        cursor = self._cursor
        last = cursor.last_ack_number if cursor is not None else None
        verdict = classify_ack(ack.event_id, last)
        entry = PendingCommand(
            seq=seq, kind=kind, command_id=command_id, pressed_by=pressed_by,
            ack_number=ack.event_id, ack_utc=datetime.now(timezone.utc),
            sent_utc=sent_utc, cursor_at_send=cursor_at_send, last_ack_number=last,
            bolt_at_send=bolt_at_send)
        if verdict == ACK_RESTARTED:
            self.logs("ack_counter_restarted", ack_number=ack.event_id, last_ack_number=last,
                      cursor=cursor_at_send,
                      note="the ack's counter restarted (a factory reset); the record "
                           "is matched by kind and time")
        if cursor is not None:
            cursor.last_ack_number = ack.event_id
        self._our_pending.append(entry)
        while len(self._our_pending) > ACK_TIMES_KEEP:
            dropped = self._our_pending.pop(0)
            self._our_record_unmatched(dropped, "superseded")
        if cursor is not None:
            # The command has joined the pending list first, so the write
            # holds it: saved through a restart, its record is still credited
            # to it then (rework #50; `_note_waiting`).
            self._note_waiting()
            # Written now, saved in the background: the next ack must see it.
            self.hass.async_create_background_task(
                cursor.async_write(), f"lockly_gattspeed ours {self.address}",
            )

    def _match_our_records(self, new: list[ActivityRecord],
                           trigger: str) -> dict[int, PendingCommand]:
        """Credit our pending commands with the records a read brought in
        (`our_records.match`): the cursor's `ours`, the ack time, the presser
        and the command id are all keyed by the record's log number from here.
        Returns the credits of this call, record number -> its command.

        Runs after the page's records are built and before any listener sees
        them, so `sent_by_us`, `pressed_by`, `ack_time_for` and `command_for`
        answer for a record the moment it is fired. Reads only; nothing here
        sends, reads or schedules anything on the lock.

        A command whose automation event was fired at its push (`written`)
        says `filled` in its `our_record_matched`: its record writes the row
        and fires no second event (`link_console._take_records`, rework #62).
        """
        if not self._our_pending:
            return {}
        # Runs on a read that brought nothing new too: that is a read that
        # matched none, and the reason a give-up writes says so.
        credited, pending = match_our_records(self._our_pending, new, OUR_RECORD_WINDOW_S)
        for m in credited:
            self._credit_record(m, trigger, filled=m.entry.written)
        self._our_pending = pending
        # Rule 4 (N1-21): a jam record by time for a command still pending.
        # Kept by sequence for the confirm's verdict (`_log_verdict`), which
        # takes it only when the ack's number names nothing on the page. A
        # command that has one keeps it; nothing is credited.
        for jam in find_jams(pending, new, OUR_RECORD_WINDOW_S, JAM_OPEN_TYPES):
            if jam.entry.seq not in self._our_jammed:
                keep_last(self._our_jammed, jam.entry.seq, jam, ACK_TIMES_KEEP)
        return {m.record.event_id: m.entry for m in credited}

    def _credit_record(self, m: MatchedRecord, trigger: str, *, filled: bool) -> None:
        """Command `m.entry` made record `m.record`: the cursor's `ours`, the
        ack time, the presser and the command id are kept under the record's
        log number, and `our_record_matched` is written (`filled: true` when
        the command's event was fired at its push, so its record fires no
        second event). Reads and writes memory only."""
        entry, act = m.entry, m.record
        cursor = self._cursor
        if cursor is not None:
            cursor.note_ours(act.event_id, entry.kind)
        keep_last(self._our_matched, entry.seq, act.event_id, ACK_TIMES_KEEP)
        keep_last(self._ack_times, act.event_id, entry.ack_utc, ACK_TIMES_KEEP)
        if entry.pressed_by:
            keep_last(self._pressed_by, act.event_id, entry.pressed_by, ACK_TIMES_KEEP)
        if entry.command_id:
            keep_last(self._command_by_event, act.event_id, entry.command_id, ACK_TIMES_KEEP)
        self.logs("our_record_matched", command_id=entry.command_id, seq=entry.seq,
                  kind=entry.kind, ack_number=entry.ack_number, event_id=act.event_id,
                  open_type=act.open_type, how=m.how, difference=m.difference,
                  stamp_minus_ack_s=m.stamp_minus_ack_s, candidates=m.candidates,
                  trigger=trigger, **({"filled": True} if filled else {}))

    def _our_record_unmatched(self, entry: PendingCommand, ended: str,
                              reason: str | None = None) -> None:
        """A pending command is given up: written once, nothing credited.
        `ended` says what retired it; `reason` why no record was its (the
        last read's `none` or `two`, unless the caller knows better)."""
        # A command its push confirmed was not left wanting: its record was
        # only never read (W2-14). Said so, and not an alarm.
        after = {"after": "push"} if entry.seq in self._settled_seq else {}
        self.logs("our_record_unmatched", command_id=entry.command_id, seq=entry.seq,
                  kind=entry.kind, ack_number=entry.ack_number,
                  reason=reason or entry.unmatched_reason or ended,
                  ended=ended, candidates=entry.unmatched_candidates, **after)

    def _give_up_our_record(self, seq: int, ended: str, reason: str | None = None) -> None:
        """The confirm's last chance for command `seq` is over -- its fallback
        ended, a jam was read under it, or the link is stopping: a command
        still pending is retired, written once as `our_record_unmatched`, and
        no later read matches it. A command already matched, or already
        retired, is left alone. Nothing here sends, reads or schedules."""
        still = [e for e in self._our_pending if e.seq == seq]
        if not still:
            return
        self._our_pending = [e for e in self._our_pending if e.seq != seq]
        for entry in still:
            self._our_record_unmatched(entry, ended, reason)
        self._save_waiting()    # it waits no more

    def sent_by_us(self, act: ActivityRecord) -> str | None:
        """Which of our own commands made this record (`OUR_LOCK`,
        `OUR_UNLOCK`, `OUR_AUTOLOCK`), or None; see
        `activity.our_command_kind`. Keyed by the record's log number."""
        ours = self._cursor.ours if self._cursor is not None else {}
        return our_command_kind(act.open_type, act.event_id, ours)

    def command_for(self, event_id: int | None) -> str | None:
        """The `command_id` of our command matched to this log record number."""
        return self._command_by_event.get(event_id)

    def pressed_by(self, event_id: int | None) -> str | None:
        """The Home Assistant person whose press made this record, if one did.

        Owner, 2026-09-23: "Mary unlocked by H.A." (now "by Home Assistant", 2026-12-11)
        for a dashboard tap, and
        no user for an automation. Kept in memory with the ack times, so a
        record first read after a restart names nobody -- the one case where
        the Logbook under-reports rather than guesses.
        """
        return self._pressed_by.get(event_id)

    def ack_time_for(self, event_id: int | None) -> datetime | None:
        """When our own command's ack named this record, else None.

        Trial (owner, 2026-09-23): a Home Assistant command's Logbook line is
        stamped at its ack. The lock's own stamp is whole seconds on a clock
        ~1-1.5 s behind ours, so it put the line *before* the state change
        the command made. Everyone else's records keep the lock's time, which
        is what the vendor app shows.
        """
        return self._ack_times.get(event_id)

    # ── Saved through a restart (rework #50, LC-50 to LC-52) ─────────────────

    def _keep_console_times(self) -> None:
        """Put `_bolt_push_utc` and `_page_asked_utc` on the bookmark, in
        memory: the bookmark's next write saves them. `restore_waiting` takes
        them back, so a record read after a restart is judged as it would
        have been before it (review 2026-11-27, finding 2). Each change is
        written when it is made (`_save_console_times`, and an answered
        page's own write): a Core restart does not unload the entry, so the
        stop's write (`_async_save_waiting`) runs only at an unload."""
        cursor = self._cursor
        if cursor is None:
            return
        cursor.bolt_push_utc = self._bolt_push_utc
        cursor.page_asked_utc = self._page_asked_utc

    def _save_console_times(self) -> None:
        """A push moved the bolt: the two times on the bookmark and written
        now, when a bookmark has been read (`loaded`), so a restart before the
        next page still knows the push is unread (house check 2026-12-05).
        A stopping link writes nothing here: the stop's own write is the last
        (review r50 #1)."""
        self._keep_console_times()
        cursor = self._cursor
        if cursor is not None and cursor.loaded and not self._stopping:
            self._write_waiting_soon()

    def _waiting_now(self) -> dict[str, list[dict[str, Any]]]:
        """Our accepted commands not yet matched to a record, in their saved
        form (but one sent to a bolt already there, which makes no record).
        Decoded fields only."""
        return {"commands": [command_to_saved(entry) for entry in self._our_pending
                             if not bolt_sent_there(entry)]}

    def _note_waiting(self) -> bool:
        """Put the waiting commands on the bookmark (`ActivityCursor.waiting`)
        as they stand now. Whether anything changed. Nothing is written to
        disk here. A link that is stopping leaves the bookmark as
        `async_stop` saved it: the commands it gives up there stay saved."""
        cursor = self._cursor
        if cursor is None or self._stopping:
            return False
        waiting = self._waiting_now()
        if waiting == cursor.waiting:
            return False
        cursor.waiting = waiting
        return True

    def _write_waiting_soon(self) -> None:
        self.hass.async_create_background_task(
            self._cursor.async_write(), f"lockly_gattspeed waiting {self.address}")

    def _save_waiting(self) -> None:
        """A command's event was fired, or it was matched or given up: the
        waiting list is saved with the bookmark, in the background, when it
        changed. A link that is stopping saves nothing here: `async_stop`
        saves once itself and waits for it (`_async_save_waiting`), before it
        gives the pending commands up, so they are kept for the next start."""
        if self._note_waiting():
            self._write_waiting_soon()

    async def _async_save_waiting(self) -> None:
        """`async_stop`: the waiting list (and the console's two times,
        `_keep_console_times`) saved now, and waited for, so the
        next start's load cannot read the store before it lands. Never
        raises into the stop."""
        cursor = self._cursor
        if cursor is None:
            return
        cursor.waiting = self._waiting_now()
        self._keep_console_times()
        try:
            await cursor.async_write()
        except Exception:  # noqa: BLE001 - the teardown goes on whatever the store does
            _LOGGER.debug("%s: the waiting changes were not saved", self.name, exc_info=True)

    def restore_waiting(self) -> None:
        """Setup, after the bookmark is loaded: our commands that were
        waiting for a record before the restart are taken back (rework #62).

        They join `_our_pending` marked `restored`, with a negative `seq`
        from -2 down, the newest highest, so they sort before this run's
        commands and collide with none (-1 is where `_confirmed_seq`
        starts). The next answered page gives each its record, so its row
        says "by Home Assistant", and ends every restored wait it did not serve
        (`_take_records`). The console's two times come back first
        (`_keep_console_times`)."""
        cursor = self._cursor
        if cursor is None:
            return
        # The console's two times, as the last run left them: a record of a
        # change a push showed before the restart fires no second event.
        if self._bolt_push_utc is None:
            self._bolt_push_utc = cursor.bolt_push_utc
        if self._page_asked_utc is None:
            self._page_asked_utc = cursor.page_asked_utc
        commands: list[PendingCommand] = []
        seq = -2
        for item in reversed(cursor.waiting.get("commands") or []):
            entry = command_from_saved(item, seq)
            if entry is None:
                continue
            commands.append(entry)
            seq -= 1
        commands.reverse()
        if not commands:
            return
        self._our_pending = commands + self._our_pending
        self.logs("waiting_restored", commands=len(commands))
