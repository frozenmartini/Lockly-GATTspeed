"""The lock's newest log record, as an older lock's advertisement carries it
(Step C, rework #48).

**What the record is.** A lock that speaks the older `0x22` command family
puts 17 bytes in its advertisement under Lockly's company id (`0x0059`): the
newest record of its own access log that has been advertised yet. Byte 0 is
`0x10`; byte 1 says whether the bolt is locked (`0x04`, `0x06`) or unlocked
(`0x05`, `0x07`) after the action the message reports (the lock's newest once
its queue has caught up); bytes 2-3 are the record's event number, low byte
first; byte 4 is the user's slot for the method (PIN, fingerprint or eBadge;
`0xFF` is nobody); byte 5 is how the lock was opened or locked (the log's open
type); bytes 6-15 are zero; byte 16 is not always the same (below). The
advertisement carries no clock time, so a record is dated by when its copy was
heard, or by its hand action's 1st message (the link's call).

**The door in byte 1.** `0x06` and `0x07` are `0x04` and `0x05` while the
lock's own door sensor reads open (seen on the lock below, its sensor switched
on without its magnet, 2027-01-01). With the sensor off it is `0x04` or
`0x05`; a closed door with the sensor on is taken to be the same, not seen
yet. The door is handed on as `door_open` for the logs; nothing acts on it.

**How the lock sends it** (live captures on the one lock below, rework
#53). A Bluetooth command (ours, the phone app's, a hub's) is one message:
its own record, with the matching byte 1. A hand action (key, PIN,
fingerprint, touch screen) is two messages a few seconds apart: the 1st
carries the previous record's number, slot and type with the new byte 1, and
the 2nd is the new record. So in a 1st message byte
1 is not that record's: it is the bolt after the action the 2nd will report.
Updates leave one at a time, so the advert trails the lock's own log: 3 to
14 s for a lone action, up to 51 s in a queue (measured).

**What is not known.** It was measured on one lock only (the Secure Plus
Deadbolt, type 22); every other model is let to try, untested. Byte 16 is
`0x16` on that lock and is `0x55` on a Secure Plus Latch of type 85 (GitHub
issue #3); what it means is not known. So any byte 16 is read, never checked,
and handed on as `last_byte` for the logs. The slot is one byte, so a slot
above 254 cannot be told from it. What the lock sends once its event number
passes 65,535 is not known, and nothing here is built for it.

**What this module does.** It reads the bytes (`parse`, `unreadable_reason`),
says what a record's number means against what is already known (`judge`),
and checks a record against the lock's own log (`agrees`). It sends nothing,
sets nothing and writes nothing: the link acts on the verdict.

Pure: no Home Assistant import and no relative import.
"""

from __future__ import annotations

from dataclasses import dataclass, field

COMPANY_ID = 0x0059
"""Lockly's company id in the advertisement's manufacturer data."""

RECORD_LEN = 17
"""The record's length in bytes."""

LIVE = "live"
"""The record is the next one: take it as it is."""

READ = "read"
"""Take nothing from the record: read the lock's log for it."""

OLD = "old"
"""The record is already known: nothing to do."""

BOLT = "bolt"
"""The copy says the bolt moved after the newest record known, and that
record is not out yet: show byte 1, take no record (rework #53)."""

_FIRST = 0x10
_BYTE1 = range(0x04, 0x08)
"""Byte 1's known values: `_UNLOCKED_BIT` and `_DOOR_OPEN_BIT` on `0x04`."""
_UNLOCKED_BIT = 0x01
_DOOR_OPEN_BIT = 0x02
_NOBODY = 0xFF
_PWD_ID_NONE = 0xFFFF


@dataclass(frozen=True)
class Record:
    """One record read from the advertisement."""

    event_id: int
    slot: int
    open_type: int
    flag_locked: bool
    door_open: bool = field(default=False, compare=False)
    """The lock's own door sensor reads open, for the logs only: False is a
    closed door or no sensor, and two copies that differ in it alone are the
    same record."""
    last_byte: int = field(default=0, compare=False)
    """Byte 16 as heard, for the logs only, compared no more than the door."""

    @property
    def pwd_id(self) -> int:
        """The slot as the log read gives it: `0xFF` (nobody) is widened to
        `0xFFFF`, as the `0x04` log's parser does."""
        return _PWD_ID_NONE if self.slot == _NOBODY else self.slot


def _bytes(data: bytes | bytearray | memoryview | None) -> bytes:
    return b"" if data is None else bytes(data)


def unreadable_reason(data: bytes | bytearray | memoryview | None) -> str:
    """Why `data` is not a record: `"empty"` (no bytes), `"length"` (not 17
    bytes) or `"layout"` (a fixed byte is wrong; byte 16 is not one). An empty
    string when it is one."""
    raw = _bytes(data)
    if not raw:
        return "empty"
    if len(raw) != RECORD_LEN:
        return "length"
    if raw[0] != _FIRST or raw[1] not in _BYTE1 or any(raw[6:16]):
        return "layout"
    return ""


def parse(data: bytes | bytearray | memoryview | None) -> Record | None:
    """The record in `data`, or None when it is not readable."""
    if unreadable_reason(data):
        return None
    raw = _bytes(data)
    return Record(
        event_id=int.from_bytes(raw[2:4], "little"),
        slot=raw[4],
        open_type=raw[5],
        flag_locked=not raw[1] & _UNLOCKED_BIT,
        door_open=bool(raw[1] & _DOOR_OPEN_BIT),
        last_byte=raw[16],
    )


def judge(event_id: int, *, bookmark: int | None, last_ack: int | None,
          heard_max: int | None, heard_before: bool, autolock_waiting: bool,
          known_type: bool, flag_locked: bool | None = None,
          record_locked: bool | None = None,
          first_flag: bool | None = None) -> tuple[str, str]:
    """What a readable record's number means: `(verdict, reason)`.

    A copy's byte 1 (`flag_locked`) is a *flip* when it disagrees with the
    direction of the copy's own type (`record_locked`: True, False, or None
    for a type that moves nothing) or with the byte 1 of the first copy of
    the same number heard this run (`first_flag`, given only when byte 1 is
    all that differs): the 1st message of a hand action. The newest number
    known is the highest of `bookmark`, `last_ack` and `heard_max`.

    The checks, in this order: no last event known (`bookmark`) is a read
    (`no_bookmark`); the first record heard since the start that is not the
    last event known is a read (`first_heard`), since it may be hours old; a
    flip on the newest number known, heard before, is a read while a Home
    Assistant auto-lock waits (`pending_autolock`), else the bolt from byte
    1 (`BOLT`, `pending`); a number at or below the last event known is old
    (`old`); a type the log does not know is a read (`unknown_type`); a
    number below our own command's acknowledged number (`last_ack`) or below
    the highest heard this run (`heard_max`) is a read (`older_than_known`);
    while a Home Assistant auto-lock waits, every record is a read
    (`autolock_waiting`); a flip above the newest number known is a read
    (`mismatch`: a 1st message whose own record was never heard is never a
    live record); the number right after the last event known is live
    (`next`); any other number skipped one or more, and is a read
    (`skipped`). The defaults leave byte 1 out, as before rework #53."""
    flip = flag_locked is not None and (
        (record_locked is not None and record_locked != flag_locked)
        or (first_flag is not None and first_flag != flag_locked))
    known = [n for n in (bookmark, last_ack, heard_max) if n is not None]
    newest = max(known) if known else None
    if bookmark is None:
        return READ, "no_bookmark"
    if not heard_before and event_id != bookmark:
        return READ, "first_heard"
    if flip and heard_before and event_id == newest:
        if autolock_waiting:
            return READ, "pending_autolock"
        return BOLT, "pending"
    if event_id <= bookmark:
        return OLD, "old"
    if not known_type:
        return READ, "unknown_type"
    if ((last_ack is not None and event_id < last_ack)
            or (heard_max is not None and event_id < heard_max)):
        return READ, "older_than_known"
    if autolock_waiting:
        return READ, "autolock_waiting"
    if flip and newest is not None and event_id > newest:
        return READ, "mismatch"
    if event_id == bookmark + 1:
        return LIVE, "next"
    return READ, "skipped"


def agrees(record: Record, page_open_type: int, page_pwd_id: int) -> bool:
    """Whether the lock's own log record of the same number says the same:
    the same type, and the same slot (by the log's low byte)."""
    return record.open_type == page_open_type and record.slot == page_pwd_id & 0xFF
