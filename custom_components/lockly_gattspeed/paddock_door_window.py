"""The door window on the door Sidecar's `max3` (owner, 2026-11-16, Rv-1):
was the phone at the door while it stood open?
Pure: no Home Assistant, no clock, no logs callable. One per door board,
per phone, beside its slow line (`paddock_slow_line`), which a home phone's
close starts only on a yes from here.

**The window** runs from `CLOSE_BEFORE_S` (3 s) before the bolt's unlock,
as we learned of it, to the door's close. With no unlock learned in the
`UNLOCK_KEEP_S` (120 s) before the opening, it runs from 3 s before the
opening. An unlock learned while the door stands open moves nothing: the
bolt was unlocked before the door could open, at a time not known. How long
the door stands open does not matter. An opening while a window runs (its
close was missed) starts a new window.

**The answer** at the close: the phone is home, it has a learned door best
at the board, and its loudest `max3` in the window is at or above that best
less the crossing gate's number (the line handed in). The same test and the
same number as the crossing gate's and the Logbook names'; only the window
is this one's.

**The cost.** It keeps the `max3` values of the last `DOOR_KEEP_S` that no
later value has reached, loudest first, so the loudest since any moment in
that span is the first value that late; and one running loudest while the
door is open. A tick adds one value and drops the ones it reaches or
outlives; the walk for a window's start is made once, at the opening.
"""

from __future__ import annotations

from collections import deque
from typing import Any

from .paddock_connect_gates import is_number

CLOSE_BEFORE_S = 3.0
"""The window starts this long before the bolt's unlock, or before the
opening (owner, 2026-11-16)."""
UNLOCK_KEEP_S = 120.0
"""An unlock starts the window of an opening at most this long after it; an
older one is not that opening's."""
DOOR_KEEP_S = UNLOCK_KEEP_S + 10.0
"""How far back the `max3` values are kept for a window's start."""
DOOR_LINE_DB = 5.0
"""The crossing gate's number (`lout_door_best_db`) when the Paddock hands
none (no crossing recorder). The same default as the gate's own."""

BY_UNLOCK = "unlock"
BY_OPENING = "door_opened"


class DoorWindow:
    """One door board's door window for one phone."""

    def __init__(self) -> None:
        self._recent: deque[tuple[float, float]] = deque()
        self._seen_t: float | None = None
        self._unlock_at: float | None = None
        self._from: float | None = None         # not None: the door is open
        self._opened_at: float | None = None
        self._by: str | None = None
        self._peak: float | None = None

    def _peak_since(self, start: float) -> float | None:
        for t, value in self._recent:
            if t >= start:
                return value
        return None

    def see(self, t: Any, max3: Any) -> None:
        """One tick's `max3` at `t`. Not kept unless both are numbers and
        `t` is later than the newest kept."""
        if not is_number(t) or not is_number(max3):
            return
        if self._seen_t is not None and t <= self._seen_t:
            return
        t, value = float(t), float(max3)
        self._seen_t = t
        recent = self._recent
        while recent and recent[-1][1] <= value:
            recent.pop()
        recent.append((t, value))
        while recent[0][0] < t - DOOR_KEEP_S:
            recent.popleft()
        if self._from is not None and t >= self._from:
            self._peak = value if self._peak is None else max(self._peak, value)

    def unlocked(self, t: Any) -> None:
        """We learned at `t` that the bolt unlocked."""
        if is_number(t) and (self._unlock_at is None or t > self._unlock_at):
            self._unlock_at = float(t)

    def opened(self, t: Any) -> None:
        """The door opened at `t`: the window runs from here to the close.
        An opening while a window runs means its close was missed (the
        contact was away): a new window starts here, and the unlock that
        began the old one is not this opening's. An opening stamped at or
        before the one running changes nothing."""
        if not is_number(t):
            return
        if self._from is not None:
            if self._opened_at is not None and t <= self._opened_at:
                return
            if (self._unlock_at is not None and self._opened_at is not None
                    and self._unlock_at <= self._opened_at):
                self._unlock_at = None
        self._opened_at = float(t)
        unlock = self._unlock_at
        if unlock is not None and unlock <= t and t - unlock <= UNLOCK_KEEP_S:
            start, by = unlock - CLOSE_BEFORE_S, BY_UNLOCK
        else:
            start, by = t - CLOSE_BEFORE_S, BY_OPENING
        self._from, self._by = start, by
        self._peak = self._peak_since(start)

    def closed(self, t: Any, *, home: bool, line: Any) -> dict[str, Any]:
        """The door closed at `t`; the window ends. `home` is the phone
        home now; `line` its learned door best less the crossing gate's
        number, or None with no learned best. Keys: `at_door` (the answer),
        `why` (`at_door`, or what the answer failed on: `not_home`,
        `no_window`, `no_best`, `not_heard`, `under_line`), `peak` (the
        loudest `max3` in the window), `window_by` (`unlock` or
        `door_opened`) and `window_s`."""
        start, by, peak = self._from, self._by, self._peak
        self._from = self._by = self._peak = self._opened_at = None
        self._unlock_at = None
        if not is_number(t) or not home:
            why = "not_home"
        elif start is None:
            why = "no_window"
        elif not is_number(line):
            why = "no_best"
        elif peak is None:
            why = "not_heard"
        elif peak < line:
            why = "under_line"
        else:
            why = "at_door"
        return {"at_door": why == "at_door", "why": why, "peak": peak, "window_by": by,
                "window_s": t - start if is_number(t) and start is not None else None}
