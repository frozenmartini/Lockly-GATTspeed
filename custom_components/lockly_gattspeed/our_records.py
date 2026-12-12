"""Which log record our own command made: matched by kind and time, the ack
number a hint.

The motor ack carries a record number. On a lock that has never been reset it
is the number of the `0x94` record the command made, and the two can be joined
by equality. A factory reset restarts the ack's counter and not the log's
(seen 2026-10-14: acks 2, 8 … 94 against records 5558 … 5660, and the
difference between them moved by one with no record type to explain it), so
the number cannot be trusted as the record's own, and no fixed or learned
offset can stand in for it. The log record number stays the identity of every
record; our command is matched to one of them by what the lock wrote.

This module is pure: it sees decoded fields only and never touches the lock,
the radio or Home Assistant. `LocklyLink` makes a `PendingCommand` at each
accepted ack and calls `match` with every new record a log read brings in.

**The rules** (plan `logbook-rows.md` § 3; the owner, 2026-10-15: keep it
compatible with any lock's numbering):

0. Every accepted ack leaves the command pending; the ack number is the
   next record number and a command that moves nothing does not use it up,
   so an ack equal to the last one seen says nothing (Step W2, W2-16,
   2026-10-16; it was rule 0, "a repeat"). An ack *below* the last one is a
   counter restart (`classify_ack`), logged, and matched like any other. A
   command whose bolt was already where it asked to go, and for which an
   answered read found no record, is a repeat: judged by the bolt at the
   send (`PendingCommand.bolt_at_send`), by the caller's confirm.
1. Equal numbers: the ack number equals a record numbered above the cursor
   at the send, of an app lock/unlock type, moving the bolt the commanded
   way. That record, as before the resets.
2. By time: otherwise the app lock/unlock record moving the commanded way,
   numbered above the cursor at the send, not stamped `unverified`, not
   already taken, and stamped within `[ack - window, ack]`. Every record of
   ours is stamped *before* its ack (measured -1.97 … -5.01 s over 104
   commands; the lock stamps whole seconds on a clock ~1 s behind ours), so
   "not before the command was sent" is read as "numbered above the cursor
   at the send", which needs no clock.
   A command saved before a restart (`restored`, rework #50, LC-51) may
   take a record stamped `unverified`, its stamp still within the window
   before the saved ack; nothing else is relaxed for it.
3. One candidate or none: pending commands are matched oldest first; one
   candidate is credited; none or two credit nothing. A phone-app record at
   the same moment is the same type with `pwd_id` 0 and is never taken.

4. A jam by time (owner, 2026-10-15, N1-21): a command still pending after
   the match, whose ack's number names nothing on the page, is served the
   jam records (`door_jammed`, 37/38) numbered above its cursor at the send
   and stamped within `[ack - window, ack]`, oldest command first. Any
   number of them in one window are one jam. A jam names no one: it is
   never credited and never joins `ours` (`find_jams`; the caller decides
   the verdict).

Every consumer keys on the matched record's log number, never the ack number.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from .activity import OUR_COMMAND_TYPES, _OUR_UNLOCKS, bolt_locked, saved_waiting_command

HOW_ACK_NUMBER = "ack_number"
"""`MatchedRecord.how` when rule 1 made the match: the two numbers were equal."""
HOW_TIME = "time"
"""`MatchedRecord.how` when rule 2 made the match: kind and stamp, one candidate."""

ACK_NEW, ACK_RESTARTED = "new", "restarted"
"""What `classify_ack` says of an ack number against the last one seen."""

REASON_NONE, REASON_TWO = "none", "two"
"""Why a pending command was not matched on a read: no candidate, or more than one."""


@dataclass
class PendingCommand:
    """One accepted motor command of ours, waiting for the record it made."""

    seq: int
    """The link's command sequence number."""
    kind: str
    """`activity.OUR_LOCK`, `OUR_UNLOCK`, `OUR_AUTOLOCK`, `OUR_AUTO_UNLOCK` or
    `OUR_LOCK_BACK`: what the command was, and so which way it moved the bolt."""
    command_id: str | None
    pressed_by: str | None
    """The Home Assistant person who pressed, if one did."""
    ack_number: int
    """The record number the ack carried: rule 1's key, rule 2's hint."""
    ack_utc: datetime
    """When the ack arrived, on our clock. The Logbook row is stamped here."""
    sent_utc: datetime
    """When the frame left; kept as evidence, not used by the match."""
    cursor_at_send: int | None
    """The newest record number already read when the command was sent. A
    record of ours is numbered above it. None when the cursor was not loaded."""
    last_ack_number: int | None
    """The ack number seen before this one, for the difference log."""
    bolt_at_send: bool | None = None
    """Where the lock entity showed the bolt when the frame left (True
    locked), None when unknown: a command sent to a bolt already where it
    asks, with no record of its own on an answered read, is a repeat (W2-17)."""
    unmatched_reason: str | None = None
    """`REASON_NONE` or `REASON_TWO` from the latest read that left it pending
    and offered a candidate; a read that offered none keeps an earlier `two`."""
    unmatched_candidates: list[int] = field(default_factory=list)
    """The candidate record numbers of that read."""
    written: bool = False
    """Its fast automation event was fired from its push, before its record
    came (rework #62): the record, when it comes, writes the row and fires no
    second event. It stays pending until matched or superseded."""
    restored: bool = False
    """Loaded from the saved list at a start, not sent in this run (LC-51).
    Its `seq` is negative, from -2 down; rule 2 may take the stamp of an
    `unverified` record for it, and this run's commands are served first."""

    @property
    def locked(self) -> bool:
        """The commanded direction: True for a lock of any kind."""
        return self.kind not in _OUR_UNLOCKS


@dataclass(frozen=True)
class MatchedRecord:
    """One credit: this pending command made that record."""

    entry: PendingCommand
    record: Any
    """The `ActivityRecord` (`event_id`, `open_type`, `pwd_id`, `when_utc`, `frame`)."""
    how: str
    """`HOW_ACK_NUMBER` or `HOW_TIME`."""
    difference: int
    """Record number minus ack number: 0 on a never-reset lock; evidence, not an error."""
    stamp_minus_ack_s: float | None
    """The record's stamp minus the ack's arrival, seconds; None with no stamp."""
    candidates: int
    """How many records rule 2 would have taken (1 for a rule 1 match with no rival)."""


def classify_ack(ack_number: int, last_ack_number: int | None) -> str:
    """`ACK_RESTARTED` when below the last ack number seen (the counter
    restarted at a factory reset), else `ACK_NEW` -- an equal number
    included (W2-16). With no last number, every ack is new."""
    if last_ack_number is not None and ack_number < last_ack_number:
        return ACK_RESTARTED
    return ACK_NEW


def bolt_sent_there(entry: PendingCommand | None) -> bool:
    """The command was sent to a bolt known to be where it asks already
    (`bolt_at_send` known and equal to the commanded direction). Such a
    command moves nothing, writes no record and pushes no bolt change
    (W2-17)."""
    return (entry is not None and entry.bolt_at_send is not None
            and entry.bolt_at_send == entry.locked)


def bolt_was_there(entry: PendingCommand | None) -> bool:
    """The repeat by the bolt (W2-17): the command is still pending after an
    answered read that offered no candidate record (`REASON_NONE`), and the
    bolt was known to be where it was sent when the frame left. The lock
    writes no record for a command that moves nothing; with the bolt unknown
    or the other way at the send, no record is only "not yet"."""
    return (entry is not None and bolt_sent_there(entry)
            and entry.unmatched_reason == REASON_NONE)


def stamp_of(record: Any, *, unverified_ok: bool = False) -> datetime | None:
    """The record's UTC stamp as an aware datetime, or None when there is
    none or the conversion is `unverified` (never time-matched).

    `unverified_ok` is for a restored command only (LC-51): its record was
    written before this run began, which is all `unverified` says there, so
    the stamp is taken, and must still fall in the window before the saved
    ack."""
    if getattr(record, "frame", None) == "unverified" and not unverified_ok:
        return None
    text = getattr(record, "when_utc", None)
    if not isinstance(text, str):
        return None
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        return None
    return when if when.tzinfo is not None else when.replace(tzinfo=timezone.utc)


def _eligible(entry: PendingCommand, record: Any) -> bool:
    """Rules 1 and 2 share this: an app lock/unlock record (never the
    Portal's, `OUR_COMMAND_TYPES`), moving the bolt the commanded way,
    numbered above the cursor at the send."""
    if (record.open_type not in OUR_COMMAND_TYPES
            or bolt_locked(record.open_type) is not entry.locked):
        return False
    return entry.cursor_at_send is None or record.event_id > entry.cursor_at_send


def match(pending: list[PendingCommand], records: list[Any], window_s: float,
          ) -> tuple[list[MatchedRecord], list[PendingCommand]]:
    """Match pending commands, oldest first, to the new records of one read.

    Returns the credits and the commands still pending. A record is credited
    once; a command with two candidates or none is left pending with its
    reason and candidates written on it. Nothing here sends, reads or
    schedules anything.

    This run's commands are served before the restored ones (LC-51), so a
    command saved before a restart never takes the record a command of this
    run fits; there is no rule by order for any command.
    """
    taken: set[int] = set()
    credited: list[MatchedRecord] = []
    unmatched: list[PendingCommand] = []
    by_number = {r.event_id: r for r in records}
    in_order = sorted(records, key=lambda r: r.event_id)
    for entry in sorted(pending, key=lambda e: (e.restored, e.seq)):
        low = entry.ack_utc - timedelta(seconds=window_s)
        candidates = []
        for rec in in_order:
            if rec.event_id in taken or not _eligible(entry, rec):
                continue
            at = stamp_of(rec, unverified_ok=entry.restored)
            if at is not None and low <= at <= entry.ack_utc:
                candidates.append(rec)
        exact = by_number.get(entry.ack_number)
        if exact is not None and exact.event_id not in taken and _eligible(entry, exact):
            chosen, how = exact, HOW_ACK_NUMBER
        elif len(candidates) == 1:
            chosen, how = candidates[0], HOW_TIME
        else:
            # A read that offered nothing keeps an earlier read's `two`: the
            # confirm reads again after the page that held both, and the
            # give-up should say what was seen, not that the last page was bare.
            if candidates or entry.unmatched_reason is None:
                entry.unmatched_reason = REASON_NONE if not candidates else REASON_TWO
                entry.unmatched_candidates = [r.event_id for r in candidates]
            unmatched.append(entry)
            continue
        taken.add(chosen.event_id)
        at = stamp_of(chosen, unverified_ok=entry.restored)
        credited.append(MatchedRecord(
            entry=entry, record=chosen, how=how,
            difference=chosen.event_id - entry.ack_number,
            stamp_minus_ack_s=(round((at - entry.ack_utc).total_seconds(), 2)
                               if at is not None else None),
            candidates=max(len(candidates), 1),
        ))
    return credited, unmatched


@dataclass(frozen=True)
class JamFound:
    """Rule 4: a jam record found for a pending command by time. Not a credit."""

    entry: PendingCommand
    record: Any
    """The lowest-numbered jam record in the command's window."""
    records: int
    """How many jam records the window held: any number are one jam."""
    stamp_minus_ack_s: float | None
    """`record`'s stamp minus the ack's arrival, seconds."""


def find_jams(pending: list[PendingCommand], records: list[Any], window_s: float,
              jam_types: frozenset[int] | set[int]) -> list[JamFound]:
    """Rule 4. For each pending command, oldest first, the jam records of one
    read numbered above its cursor at the send and stamped within
    `[ack - window_s, ack]`; a jam record serves one command only. Pure:
    nothing here sends, reads, schedules or credits anything."""
    taken: set[int] = set()
    found: list[JamFound] = []
    in_order = sorted(records, key=lambda r: r.event_id)
    for entry in sorted(pending, key=lambda e: e.seq):
        low = entry.ack_utc - timedelta(seconds=window_s)
        hits = []
        for rec in in_order:
            if rec.event_id in taken or rec.open_type not in jam_types:
                continue
            if entry.cursor_at_send is not None and rec.event_id <= entry.cursor_at_send:
                continue
            at = stamp_of(rec)
            if at is not None and low <= at <= entry.ack_utc:
                hits.append(rec)
        if not hits:
            continue
        taken.update(r.event_id for r in hits)
        at = stamp_of(hits[0])
        found.append(JamFound(
            entry=entry, record=hits[0], records=len(hits),
            stamp_minus_ack_s=(round((at - entry.ack_utc).total_seconds(), 2)
                               if at is not None else None),
        ))
    return found


def keep_last(d: dict, key: Any, value: Any, keep: int) -> None:
    """Put `key` in `d` and keep it to `keep` entries, oldest out first."""
    d[key] = value
    while len(d) > keep:
        del d[next(iter(d))]


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def command_to_saved(entry: PendingCommand) -> dict[str, Any]:
    """One of our commands waiting for its record in its saved form (LC-50):
    `kind`, `ack_number`, `ack_utc`, `cursor_at_send`, `command_id`,
    `pressed_by`, `written`; times ISO in UTC."""
    return {
        "kind": str(entry.kind),
        "ack_number": entry.ack_number,
        "ack_utc": _utc(entry.ack_utc).astimezone(timezone.utc).isoformat(),
        "cursor_at_send": entry.cursor_at_send,
        "command_id": entry.command_id,
        "pressed_by": entry.pressed_by,
        "written": bool(entry.written),
    }


def command_from_saved(item: Any, seq: int) -> PendingCommand | None:
    """A saved command back as a `restored` `PendingCommand` with this `seq`
    (negative, from -2 down: LC-51), or None when the item is malformed.

    The saved form holds no send time, last ack number or bolt at the send:
    `sent_utc` is the saved ack's time (evidence only; the match never reads
    it), the other two None."""
    saved = saved_waiting_command(item)
    if saved is None:
        return None
    ack_utc = _utc(datetime.fromisoformat(saved["ack_utc"]))
    return PendingCommand(
        seq=seq, kind=saved["kind"], command_id=saved["command_id"],
        pressed_by=saved["pressed_by"], ack_number=saved["ack_number"],
        ack_utc=ack_utc, sent_utc=ack_utc, cursor_at_send=saved["cursor_at_send"],
        last_ack_number=None, written=saved["written"], restored=True)
