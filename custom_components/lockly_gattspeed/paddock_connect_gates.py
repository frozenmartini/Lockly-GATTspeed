"""The connect press's two gates on the door Sidecar's `max3` (Step B,
RB-10...RB-20, RB-30; Step C, RC-40, RC-41). Pure: no Home Assistant, no
clock, no logs callable, and no import of the tuning. The presses hand in,
at every tick, the time, the board's `max3` as the stage gives it, whether
the phone is away, its learned door best at the board and the three numbers
in force, and write what comes back.

**The line.** Every level is the phone's own learned door best less a
number, read at each tick and never kept: `line = best - connect_best_db`,
`level = line + rise_db`. With no learned best nothing is judged, so there
is no connect press (RB-11).

**Gate v1** opens on a `max3` under the line (strictly) while the phone is
away. While it is open, the ticks at or above `level` form a run; a tick
under `level`, or a blank, ends it. The press fires at the first tick the
hold is met: the run has at least two ticks and its first is `rise_hold_s`
old. Nothing before the run is looked at (the owner, 2026-11-16, RC-40).

**Gate v2** opens while the phone is away when `max3` now, 1 s ago and 2 s
ago are above the line (strictly) and 3 s ago was a blank. It fires when
`max3` stays above its value at the opening (strictly) for a run held as
v1's is.

**The words** (the owner's gate words, rework item 5): a gate is ready, then
open, and ends passed, expired or cancelled until the reset. In the code and
the logs files the passed gate's state is `fired` and the expired gate's
`closed_unused`; a cancelled gate is `cancelled`.

**Both gates** stay open `CONNECT_GATE_S` and then expire (`closed_unused`)
until the reset. v1 is judged before v2; the first to pass (`fired`) is the
press, and the other gate is then cancelled, if it had not already expired
(`fired_gate` says which passed). The reset (the house's 30 s silence, or a
new away) gives both back as ready; it keeps the series.

**The series.** One point per tick, the phone home or away, oldest first:
the tick's time and its `max3` (None for the blank). v2's look-back reads
"the value s seconds ago" from it. It is trimmed at each tick to the hold,
v2's three steps and a margin. A gap between ticks never ends a run; only a
tick does.

**The cost.** Nothing takes a `max()` over the series at every tick (the
rule of Step RS, RS-22, kept in spirit): v2's look-back walks back at most
about 3.5 s of points, and only while v2 is ready and the reading is above
the line; v1 reads only the tick in hand.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping
from typing import Any

CONNECT_GATE_S = 300.0
"""How long a gate stays open before it closes unused (the owner's 5
minutes, RB-15). Checked strictly: open for more than this."""

V2_STEP_S = 1.0
"""v2's look-back step: its opening reads `max3` now, 1, 2 and 3 steps ago
(RB-13)."""

TICK_GAP_S = 0.5
"""For the look-back only (`value_at`): no point within this before the
moment reads as the blank (RB-14). It never ends a run."""

TRIM_MARGIN_S = 1.0
"""Kept past the longest look-back the numbers in force can ask for, so the
point `value_at` needs at the oldest moment is always still there (it lies
at most `TICK_GAP_S` before that moment)."""

NUMBER_KEYS = ("connect_best_db", "rise_db", "rise_hold_s")
"""The three numbers in force, the keys of the `numbers` mapping handed to
`tick` and `view`. Any other key is ignored."""

V1, V2 = "v1", "v2"
READY, OPEN, FIRED, CLOSED_UNUSED = "ready", "open", "fired", "closed_unused"
CANCELLED = "cancelled"
"""The gate that had not passed or expired when the other passed (rework
item 5, 2026-11-13); until then it went to `fired` with the other."""


def is_number(value: Any) -> bool:
    """A number the rules can read; a `bool` is not one."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class _Gate:
    """One gate's state: its word, its opening and its current run."""

    __slots__ = ("state", "opened_at", "opened_max3", "run_start",
                 "run_ticks", "run_last")

    def __init__(self) -> None:
        self.state = READY
        self.opened_at: float | None = None
        self.opened_max3: float | None = None
        self.end_run()

    def end_run(self) -> None:
        """The run is forgotten."""
        self.run_start: float | None = None
        self.run_ticks = 0
        self.run_last: float | None = None

    def open(self, now: float, max3: float) -> None:
        self.state = OPEN
        self.opened_at = now
        self.opened_max3 = max3
        self.end_run()

    def add_to_run(self, now: float) -> None:
        if self.run_start is None:
            self.run_start = now
        self.run_ticks += 1
        self.run_last = now

    def hold_met(self, now: float, hold_s: float) -> bool:
        """At least two ticks, the first `hold_s` old (RB-19)."""
        return (self.run_ticks >= 2 and self.run_start is not None
                and now - self.run_start >= hold_s)

    def held_s(self) -> float | None:
        if self.run_start is None or self.run_last is None:
            return None
        return self.run_last - self.run_start

    def view(self, now: float, hold_s: Any) -> dict[str, Any]:
        left = (max(0.0, self.opened_at + CONNECT_GATE_S - now)
                if self.state == OPEN and self.opened_at is not None else None)
        return {"state": self.state, "opened_at": self.opened_at,
                "opened_max3": self.opened_max3, "left_s": left,
                "held_s": self.held_s(), "hold_s": hold_s}


class ConnectGates:
    """One door board's series and its two gates (RB-30)."""

    def __init__(self) -> None:
        self._points: deque[tuple[float, float | None]] = deque()
        self._gates = {V1: _Gate(), V2: _Gate()}
        self._fired_gate: str | None = None

    # -- the series (RB-14) --------------------------------------------------

    @property
    def points(self) -> tuple[tuple[float, float | None], ...]:
        """The series kept, oldest first: `(tick time, max3 or None)`. A
        copy."""
        return tuple(self._points)

    def value_at(self, moment: float) -> float | None:
        """The `max3` of the newest point at or before `moment`; None with
        none, when it is more than `TICK_GAP_S` before `moment`, or when it
        is the blank."""
        for t, value in reversed(self._points):
            if t <= moment:
                return value if moment - t <= TICK_GAP_S else None
        return None

    def _trim(self, now: float, numbers: Mapping[str, Any]) -> None:
        keep = numbers["rise_hold_s"] + 3 * V2_STEP_S + TRIM_MARGIN_S
        low = now - keep
        points = self._points
        while points and points[0][0] < low:
            points.popleft()

    # -- the surface (RB-30) -------------------------------------------------

    def tick(self, now: float, max3: Any, *, away: bool, best: Any,
             numbers: Mapping[str, Any]) -> list[dict[str, Any]]:
        """One tick: the point is kept, and with the phone away and a learned
        best the two gates are judged, v1 first. Returns what happened at
        this tick, in order, each a dict with `what`, `gate` and `at`. A
        `max3` that is not a number is the blank. A tick no later than the
        newest point (time repeating or going back) is dropped: nothing is
        kept, nothing judged, `[]`."""
        points = self._points
        if points and now <= points[-1][0]:
            return []
        value = max3 if is_number(max3) else None
        points.append((now, value))
        self._trim(now, numbers)
        if not away or not is_number(best):
            return []
        return self._judge(now, value, best, numbers)

    def _judge(self, now: float, value: float | None, best: float,
               numbers: Mapping[str, Any]) -> list[dict[str, Any]]:
        line = best - numbers["connect_best_db"]
        level = line + numbers["rise_db"]
        hold_s = numbers["rise_hold_s"]
        out: list[dict[str, Any]] = []
        # The 5 minutes, before anything else (RB-15).
        for name, gate in self._gates.items():
            if (gate.state == OPEN and gate.opened_at is not None
                    and now > gate.opened_at + CONNECT_GATE_S):
                open_s = now - gate.opened_at
                gate.state = CLOSED_UNUSED
                gate.end_run()
                out.append({"what": "closed_unused", "gate": name, "at": now,
                            "open_s": open_s})
        v1 = self._gates[V1]
        if v1.state == READY:
            if value is not None and value < line:
                v1.open(now, value)
                out.append({"what": "opened", "gate": V1, "at": now,
                            "max3": value, "best": best, "line": line})
        elif v1.state == OPEN:
            if value is not None and value >= level:
                v1.add_to_run(now)
                if v1.hold_met(now, hold_s):
                    out.extend(self._fire(V1, now, value, best, line, level))
                    return out
            else:
                v1.end_run()
        v2 = self._gates[V2]
        if v2.state == READY:
            if (value is not None and value > line
                    and self._v2_back_above(now, line)
                    and self.value_at(now - 3 * V2_STEP_S) is None):
                v2.open(now, value)
                out.append({"what": "opened", "gate": V2, "at": now,
                            "max3": value, "best": best, "line": line})
        elif v2.state == OPEN and v2.opened_max3 is not None:
            if value is not None and value > v2.opened_max3:
                v2.add_to_run(now)
                if v2.hold_met(now, hold_s):
                    out.extend(self._fire(V2, now, value, best, line,
                                          v2.opened_max3))
            else:
                v2.end_run()
        return out

    def _v2_back_above(self, now: float, line: float) -> bool:
        for steps in (1, 2):
            back = self.value_at(now - steps * V2_STEP_S)
            if back is None or not back > line:
                return False
        return True

    def _fire(self, name: str, now: float, value: float, best: float,
              line: float, level: float) -> list[dict[str, Any]]:
        """The press: this gate passed (`fired`), and both are done until the
        reset (RB-16). The other gate, ready or open, is cancelled, and says
        so after the press (`cancelled`; `open_s` None for one that never
        opened); one that had expired stays expired."""
        gate = self._gates[name]
        fired = {"what": "fired", "gate": name, "at": now, "signal": value,
                 "best": best, "line": line, "level": level,
                 "held_s": now - gate.run_start if gate.run_start is not None
                 else 0.0,
                 "open_s": now - gate.opened_at if gate.opened_at is not None
                 else 0.0}
        out = [fired]
        gate.state = FIRED
        for other_name, other in self._gates.items():
            if other is gate or other.state not in (READY, OPEN):
                continue
            out.append({"what": "cancelled", "gate": other_name, "at": now, "by": name,
                        "open_s": now - other.opened_at
                        if other.state == OPEN and other.opened_at is not None else None})
            other.end_run()
            other.state = CANCELLED
        self._fired_gate = name
        return out

    def reset(self) -> dict[str, str]:
        """Both gates back to `ready`, their runs forgotten; the series is
        kept. Returns their states before."""
        was = {name: gate.state for name, gate in self._gates.items()}
        self._gates = {V1: _Gate(), V2: _Gate()}
        self._fired_gate = None
        return was

    def all_ready(self) -> bool:
        """Both gates `ready`: a reset would give nothing back."""
        return all(gate.state == READY for gate in self._gates.values())

    def view(self, now: float, *, away: bool, best: Any,
             numbers: Mapping[str, Any]) -> dict[str, Any]:
        """What the gates hold at `now`, for the In tab (RB-41). Read only:
        it changes nothing, and a gate past its 5 minutes is closed only by
        the next tick (its `left_s` reads 0 until then)."""
        has_best = is_number(best)
        line = best - numbers["connect_best_db"] if has_best else None
        level = line + numbers["rise_db"] if line is not None else None
        hold_s = numbers["rise_hold_s"]
        v1, v2 = self._gates[V1], self._gates[V2]
        v1_view = v1.view(now, hold_s)
        v2_view = v2.view(now, hold_s)
        waiting = None
        if v2.state == READY:
            waiting = ("not_away" if not away
                       else "no_best" if not has_best else "ready")
        v2_view["waiting"] = waiting
        return {"best": best if has_best else None, "line": line,
                "level": level,
                "numbers": {key: numbers[key] for key in NUMBER_KEYS},
                V1: v1_view, V2: v2_view, "fired_gate": self._fired_gate}
