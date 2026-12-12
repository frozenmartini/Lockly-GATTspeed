"""The at-door phone tracker's test (rework #21, owner 2026-11-17): was this
phone at the door from time X to time Y?

One test, written once, for every caller: the phone's loudest reading at the
door's Sidecar from X to Y is at or above its own line, its learned door best
less D (`lout_door_best_db`). A phone with no learned door best never passes.

Pure: no Home Assistant, no clock, no store. The readings are the
recorder's own memory of what the door's Sidecar sent of the phone (its
`max3`, `CrossingRecorder.door_readings`, or a crossing's own board rows), as
`(time, value)` with a blank as None. **It knows nothing of where X and Y
came from**: the callers bring them. The door crossing gate asks from 10 s
before the opening to the close; the Logbook name from its own window
(`paddock_names`). Another caller later is a new caller, not a change here.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

PASSED = "passed"
NO_BEST = "no_best"
NOT_HEARD = "not_heard"
UNDER_LINE = "under_line"


def loudest(readings: Iterable[tuple[float, float | None]], x: float, y: float) -> float | None:
    """The loudest reading with `x <= t <= y`; None when there is none (no
    reading, or only blanks)."""
    top: float | None = None
    for t, value in readings:
        if value is None or t < x or t > y:
            continue
        if top is None or value > top:
            top = float(value)
    return top


def test(readings: Iterable[tuple[float, float | None]], x: float, y: float,
         best: float | None, d: float) -> dict[str, Any]:
    """The phone at the door from `x` to `y`: `passed`, `peak` (its loudest
    reading there, None when not heard), `line` (`best - d`, None with no
    best) and `why`: `passed`, `no_best` (never passes), `not_heard` or
    `under_line`."""
    peak = loudest(readings, x, y)
    line = None if best is None else float(best) - float(d)
    if line is None:
        why = NO_BEST
    elif peak is None:
        why = NOT_HEARD
    elif peak >= line:
        why = PASSED
    else:
        why = UNDER_LINE
    return {"passed": why == PASSED, "peak": peak, "line": line, "why": why}
