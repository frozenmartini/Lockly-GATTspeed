"""The one-shot activity log -- the `0x04` and `0x78` replies.

The older-command models (the Secure Plus family first, 2026-09-27) have no
paged log. `SyncUnlockRecordCmd` asks once and the lock answers with every
record it holds, in one reply, oldest first as the lock stores them. There is
no header with counts and no cursor: the record count is simply the payload
length divided by the record width, and the app throws away whatever is left
over at the end (`SyncUnlockRecordCmd.getAllLockRecord`, 3.3.4 `:141-150`).

Two record widths, chosen by the model and its firmware, never by content:

    0x04, 10 bytes:  yy mm dd HH MM SS | open_type | pwd_id      | event_id LE16
    0x78, 11 bytes:  yy mm dd HH MM SS | open_type | pwd_id LE16 | event_id LE16

The first byte of the payload is skipped by the app without being read
(`strSubstring.substring(2)`); its meaning is not known and it is kept out of
the records here too. The timestamp bytes are plain binary, as in the paged
log (the app's `DataUtils.y` renders each byte's decimal value). `event_id` is
the app's `lockId`, `DataUtils.v`: the two bytes swapped, so little-endian.

**Feeding the 11-byte layout to the 10-byte parser (or the reverse) does not
fail.** Every record after the first reads as a shifted, plausible record.
That is why the width is a property of the capability row and why
`build_sync_log` refuses to build the other opcode.

**How many, and in what order.** The app's own embedded sample reply holds
50 records with contiguous record numbers, delivered in ring order (starting
mid-ring, wrapping round), so these locks appear to keep a 50-entry ring like
type 105 and send it as stored, not by time. One sample, not a spec. There is
no way to ask for older entries. Callers must order by `event_id`, as the
link does, never by position or timestamp.

The result is the same `AccessLogPage` the paged parser returns, with the
counts filled in from the record count, so the rest of the integration reads
both logs the same way. `relation_user_id` does not exist in these records
and is reported as 0.
"""

from __future__ import annotations

from .access_log import (
    PWD_ID_NONE,
    AccessLogError,
    AccessLogPage,
    AccessLogRecord,
    decode_when,
)

HEADER_LEN = 1
"""One leading byte the app skips unread."""

RECORD_LEN = 10
RECORD_LEN_WIDE = 11


def parse_sync_log(plain: bytes, *, wide: bool) -> AccessLogPage:
    """Decode a decrypted, padding-stripped `0x04` (`wide=False`) or `0x78`
    (`wide=True`) body into a page holding every record.

    Trailing bytes that do not make a whole record are dropped, as the app
    drops them. A record that is entirely zero is dropped too: the lock pads
    its reply and a pad that survives the strip would otherwise read as an
    event at midnight on the first of January 2000 by nobody. So is a record
    that is entirely `0xFF`, what an erased, never-written ring slot would read
    as: kept, it would carry record number 65535, sort newest, and pin the
    cursor there so that no real record was ever new again (review, 2026-09-27).
    Whether a new lock's empty slots read that way is not known; the guard is
    cheap either way.
    """
    if len(plain) < HEADER_LEN:
        raise AccessLogError("the one-shot log reply has no payload at all")
    width = RECORD_LEN_WIDE if wide else RECORD_LEN
    body = plain[HEADER_LEN:]
    records: list[AccessLogRecord] = []
    for i in range(len(body) // width):
        raw = body[i * width:(i + 1) * width]
        if not any(raw) or all(b == 0xFF for b in raw):
            continue
        records.append(_record(raw, wide))
    n = len(records)
    return AccessLogPage(total=n, delivered=n, count=n, records=tuple(records))


NO_CREDENTIAL = PWD_ID_NONE
"""The paged log's "nobody" slot, which the rest of the integration keys on
(`activity._PWD_ID_NONE`). The 10-byte record has one byte for the slot, so
its "nobody" is `0xFF`, and it is widened here so the wording layer never
prints "user 255" (review, 2026-09-27; the app's own sample carries such
records, and the `dev/lockly` fork treats `0xFF` the same way)."""


def _record(raw: bytes, wide: bool) -> AccessLogRecord:
    when, raw_when = decode_when(raw)
    if wide:
        pwd_id = int.from_bytes(raw[7:9], "little")
        event_id = int.from_bytes(raw[9:11], "little")
    else:
        pwd_id = NO_CREDENTIAL if raw[7] == 0xFF else raw[7]
        event_id = int.from_bytes(raw[8:10], "little")
    return AccessLogRecord(
        open_type=raw[6],
        pwd_id=pwd_id,
        relation_user_id=0,
        event_id=event_id,
        when=when,
        raw_when=raw_when,
    )
