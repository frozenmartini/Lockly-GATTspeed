"""How often a read the lock did not answer is tried again, and how far apart.

The owner's rule (2026-10-24, restated 2026-10-27): "if it's not success then
you can try". A read moves nothing, so it may be asked again; it backs off and
tries a few times with a growing gap. This is the one table of those tries,
per kind of read:

- **`access_log`** -- the background `0x94` read `link_activity` schedules
  (`_schedule_log_read`) for a push, an Apple Home change, a door that shut
  and a bolt that moved by itself: 3 tries, 2 s then 4 s apart. The second and
  third read the status first, for a fresh nonce.
- **`door_change`** -- the `0x94` read a door contact's change starts
  (`link_activity._async_log_until_answered`, from `link_door`): 4 tries,
  1 s, 2 s, then 4 s apart. The jam check's `0x1E` and log reads use the same
  gaps (`link_jam._jam_read`), so retuning these retunes it.
- **`attempt_read`** -- the status read an unlock press makes first after a
  frame with no answer (`link_retry._async_attempt_read`): 3 tries, 1 s then
  2 s apart, and only after a read the lock refused as busy or garbled
  (`TransportRefused`); any other failure ends the press's reads at once
  (owner, 2026-10-27).

A try follows only a read the lock answered badly or did not answer, on a link
that is up. A read whose connect failed is not tried again here: its connect
already went round the radio line.

Not here, because each has a rhythm of its own that is not a retry: the
confirm of our own command (its count of reads and its pause are the
confirm's), the hardware auto-lock watch, the confirm fallback, the no-sensor
window and the scheduled poll.

Pure: no Home Assistant import and no relative import. Nothing here sends.
"""

from __future__ import annotations

READ_RETRY_GAPS_S: dict[str, tuple[float, ...]] = {
    "access_log": (2.0, 4.0),
    "door_change": (1.0, 2.0, 4.0),
    "attempt_read": (1.0, 2.0),
}
"""Per kind, the wait before each try after the first. A kind's tries are one
more than its gaps."""


def next_gap(kind: str, n: int) -> float | None:
    """Read `n` of `kind` (1 for the first) did not succeed: the seconds to
    wait before read `n + 1`, or None when `n` was the last."""
    gaps = READ_RETRY_GAPS_S[kind]
    if n < 1 or n > len(gaps):
        return None
    return gaps[n - 1]
