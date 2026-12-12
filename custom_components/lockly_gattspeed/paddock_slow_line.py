"""The slow line on the door Sidecar's `max3` (Step C, RC-30...RC-36; its
start and stop rules the owner's, 2026-11-16, Rv-1).
Pure: no Home Assistant, no clock, no logs callable, and no import of the
tuning. The presses hand in the time and the numbers in force at each call,
and write what comes back. One line per door board, per phone.

**What it is for.** The stepping-in unlock press fires only while the
phone's reading at the door board has been rising since the line's anchor.
After someone leaves, a bump far from the door can lift the press's 2 s
window for a moment, but a line that starts at the door, where the phone
was loudest, keeps falling; on an arrival the phone comes back from
silence and its line climbs. With no line the press does not fire.

**The line starts** (a new anchor, every point kept before it forgotten)
at one of two moments:

- **the door's close, for a phone that is home** ("door closed"), when the
  phone was at the door. Whether it was is the door window's answer
  (`paddock_door_window`), not the line's: the presses tell the line of a
  close only then. An away phone's line is not touched by a close.
- **a hearing of the phone by this board, while the phone is away**, that
  comes more than `silence_s` (15 s by default) after the hearing before
  it, or the board's first hearing ever ("heard again"). A board's hearing
  while it was another's, or before it lost its admission, is a hearing
  before (`seen`; owner, 2026-11-17).

**The line stops** (no anchor, no points, not rising) when:

- a hearing comes more than `silence_s` after the one before it. For an
  away phone that hearing starts the next line; for a phone not away
  nothing starts (`silence`);
- a line started at a close is older than the out gate's deadline and the
  phone is still not away (`deadline`, `expire`);
- the presses say so (`stop`): the phone was judged home (`home`), or the
  unlock press it gated is finished (`unlock_press`).

A hearing or a close stamped at or before the newest anchor ever set starts
nothing. A hearing at a time not later than the newest hearing changes
nothing. At a tick, tell the line of a hearing or a close before adding the
tick's point, so the point is the new anchor's.

**A point** is one tick's `max3` when it is a number: `(t, value)`. A point
before the anchor, with no line, or at a time not later than the
newest point, is not kept. A `bool` is not a number.

**The slope** is the least-squares slope of the points since the anchor,
in dB a second. It is None with fewer than 3 points, or when the newest
point is less than `min_s` (5 s by default) after the oldest. **Rising**
is a slope above 0, strictly: None is not rising, and flat is not rising.

**Off.** `silence_s` 0 turns the line off: `judge` says rising, whatever
the points, and says it is off; a hearing then starts and stops nothing.
A door close told to it still anchors.

**The cost.** The line keeps running sums (the count, the sums of t, v,
t*t and t*v) and the oldest and newest point's time; no list of points,
and no walk. t is taken from the anchor and v from the anchor's first
point, so the sums stay small over an hour of ticks and a flat line comes
out exactly flat. Every call does the same work whatever the span.
"""

from __future__ import annotations

from typing import Any

from .paddock_connect_gates import is_number

DOOR_CLOSED = "door_closed"
HEARD_AGAIN = "heard_again"
OFF = "off"

OUT_DEADLINE_S = 60.0
"""The out gate's deadline (`lout_deadline_s`) when the Paddock hands none."""

STOP_SILENCE = "silence"
STOP_DEADLINE = "deadline"
STOP_HOME = "home"
STOP_UNLOCK_PRESS = "unlock_press"


def _is_off(silence_s: Any) -> bool:
    """`silence_s` 0 is the line off. A `silence_s` that is not a number is
    not off: it anchors nothing, so the line is not rising."""
    return is_number(silence_s) and silence_s <= 0


class SlowLine:
    """One door board's slow line for one phone (RC-34, RC-35)."""

    def __init__(self) -> None:
        self._heard_at: float | None = None
        self._anchor_at: float | None = None    # the newest anchor ever set
        self._anchor: str | None = None         # None: no line
        self._stopped: str | None = None        # why the last line stopped
        self._newest_t: float | None = None
        self._reset_points()

    def _reset_points(self) -> None:
        self._n = 0
        self._first_t: float | None = None
        self._v0 = 0.0
        self._su = 0.0
        self._sv = 0.0
        self._suu = 0.0
        self._suv = 0.0

    def _set_anchor(self, t: float, kind: str) -> bool:
        if self._anchor_at is not None and t <= self._anchor_at:
            return False
        self._anchor_at = float(t)
        self._anchor = kind
        self._stopped = None
        self._reset_points()
        return True

    @property
    def live(self) -> bool:
        """There is a line: an anchor set and not stopped since."""
        return self._anchor is not None

    @property
    def heard_at(self) -> float | None:
        """The newest hearing told (`heard`) or kept (`seen`); None before
        either. The presses keep it when they drop the line."""
        return self._heard_at

    # -- the surface ---------------------------------------------------------

    def heard(self, t: Any, *, silence_s: Any, away: bool) -> bool:
        """The board heard the phone at `t` (its slot's `heard_at` moving);
        `away` is the phone away now. True when this set a new anchor. A
        hearing more than `silence_s` after the one before it (or the first
        ever) stops the line; for an away phone it starts the next."""
        if not is_number(t):
            return False
        before = self._heard_at
        if before is not None and t <= before:
            return False
        self._heard_at = float(t)
        if _is_off(silence_s) or not is_number(silence_s):
            return False
        if before is not None and not t - before > silence_s:
            return False
        if away:
            return self._set_anchor(t, HEARD_AGAIN)
        self.stop(STOP_SILENCE)
        return False

    def seen(self, t: Any) -> None:
        """The board's last hearing before this line was made, kept by the
        presses (a hearing while the board was another's, or before it lost
        its admission): it is the hearing before the next, so the next
        starts a line only after more than `silence_s` with none. It starts
        and stops nothing. One not later than the newest is ignored."""
        if is_number(t) and (self._heard_at is None or t > self._heard_at):
            self._heard_at = float(t)

    def stop(self, why: str) -> bool:
        """The line ends for `why`. True when there was one."""
        if self._anchor is None:
            return False
        self._anchor = None
        self._stopped = why
        self._reset_points()
        return True

    def expire(self, t: Any, *, away: bool, deadline_s: Any) -> bool:
        """At a tick: a line started at a close, the phone still not away
        more than `deadline_s` after it, stops (`deadline`). True when it
        did."""
        if (self._anchor != DOOR_CLOSED or away or not is_number(t)
                or not is_number(deadline_s) or self._anchor_at is None
                or not t - self._anchor_at > deadline_s):
            return False
        return self.stop(STOP_DEADLINE)

    def door_closed(self, t: Any) -> bool:
        """The door closed at `t` with the phone home and at the door: the
        line starts there. True when it did."""
        return is_number(t) and self._set_anchor(t, DOOR_CLOSED)

    def add(self, t: Any, max3: Any) -> None:
        """One tick's `max3` at `t`. Not kept unless both are numbers, there
        is a line, `t` is not before its anchor and `t` is later than the
        newest point."""
        if not is_number(t) or not is_number(max3):
            return
        anchor_at = self._anchor_at
        if self._anchor is None or anchor_at is None or t < anchor_at:
            return
        if self._newest_t is not None and t <= self._newest_t:
            return
        self._newest_t = float(t)
        if self._n == 0:
            self._first_t = float(t)
            self._v0 = float(max3)
        u = t - anchor_at
        v = max3 - self._v0
        self._n += 1
        self._su += u
        self._sv += v
        self._suu += u * u
        self._suv += u * v

    def judge(self, *, min_s: Any, silence_s: Any) -> dict[str, Any]:
        """The line now; reads and changes nothing. Keys: `rising` (bool),
        `slope` (dB/s or None), `anchor` (`door_closed`, `heard_again`, None
        with no line, or `off`), `anchor_at` (None when off or with no line),
        `points` (kept since the anchor), `span_s` (newest less oldest point,
        None with none), `off` (bool), `heard_at` (the newest hearing, or
        None), `stopped` (why the last line stopped, None while there is a
        line or before the first)."""
        n = self._n
        span = None
        if n and self._first_t is not None and self._newest_t is not None:
            span = self._newest_t - self._first_t
        if _is_off(silence_s):
            return {"rising": True, "slope": None, "anchor": OFF,
                    "anchor_at": None, "points": n, "span_s": span,
                    "off": True, "heard_at": self._heard_at,
                    "stopped": self._stopped}
        slope = None
        if (n >= 3 and span is not None and is_number(min_s)
                and not span < min_s):
            denom = n * self._suu - self._su * self._su
            if denom > 0:
                slope = (n * self._suv - self._su * self._sv) / denom
        return {"rising": slope is not None and slope > 0, "slope": slope,
                "anchor": self._anchor,
                "anchor_at": self._anchor_at if self._anchor is not None else None,
                "points": n, "span_s": span, "off": False,
                "heard_at": self._heard_at, "stopped": self._stopped}
