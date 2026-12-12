"""The **in score** (owner, 2026-10-02): what brings a stepping-in phone home
on a GATTspeed Sidecar door. Pure, like
`paddock_gates.py`: no Home Assistant, no clock of its own.

**Why.** The P in gate, before it, asked only whether the phone was at the
door when it shut (taken out on 2026-10-03, owner). Someone who opens the door from outside, reaches in, shuts it and walks
away outside passes it as well as someone who walks in (a walk test,
2026-10-02). The score watches what happens after
the close instead: walking in, the phone moves away from the door's radio and
towards a radio inside it has not passed.

**Every crossing** of a phone not home is the score's to judge, from the close
for `ceiling_s`. (The P in gate ran beside it for comparison until
2026-10-03: a radio inside by the door, as loud as the Sidecar, failed it on
a real arrival, and on the walk test it never stopped a flip.)

**Each radio scores, on its own.** +1 when it sees the phone approaching (the
reverse of the L out gate's latch): its values of the last `window_s` (the
window rule, `paddock_readings.windowed_trend`: at least three spanning at
least three quarters of the window), rising at least `slope_db_s`, their
median `latch_db` above the lowest since its last latch. -1 when it sees it
moving away (the L out gate's latch): the same falling, the median `latch_db`
below the highest. A radio alternates: after a +1 its next can only be a -1,
and back. A silence longer than `gap_s` (the door's board: `door_gap_s`)
starts it over, counted from the radio's newest copy, never from its last
value (Step RS, RS-45); the door's board's blank starts it over at once; every
radio but the door's also starts over at a close. The scores stand for the whole
stepping-in, until every radio has gone silent, which ends a judging too: a
phone every radio has lost has left (review 2026-10-02 #3 asked to judge on
through it; replayed, that flipped the walk test's reach-in from outside
home). A phone home
is not scored: its score waits, as it stood, for its next stepping-in (review
2026-10-02 #4).

**Fed a statistic, voted as given (Step RS, RS-40/RS-42).** A Home
Assistant radio's value is the readings stage's strict 3 s median of its
copies (`med3s`), told every 0.1 s tick with the age of its newest copy; a
blank tick tells the age and votes nothing. The door's own radio is the
board's `median1`, at each tell. Nothing here filters a value again, and no
raw copy is kept: the one place the Paddock filters RSSI is
`paddock_readings.py`.

**The flip.** After the opening the door's board goes -1 (walking away from
the door: through the open door, or after it shut), and after the close a
radio goes +1 and holds it `hold_s` -- no -1, and a copy of the phone at or
after the hold's end with no silence over the radio's gap since the +1. The
door's last mark at the close decides (owner, 2026-11-07, RS-43): a -1
standing at the close counts, dated to the close; a +1 standing at the close
counts nothing, and a new -1 after the close is needed. Each door's board is a radio of its own, and a crossing
is judged on its own door's board alone (review 2026-10-02 #9). Only a +1
from `door_back_s` before the board's -1 on counts (owner, 2026-10-02:
someone taking their shoes off just inside the door made the radios there
score +1 and -1 for half a minute before they walked in). Not one
*passed*: a radio that had gone +1 then -1 before the door opened was passed
outside on the way in, and its +1 after is walking back out. One *ahead*
(+1 and no -1 since, at the opening) or never scored flips.

**A pair on the doorstep is not a pass-by (2026-10-05).** The radio just
inside the door sees the same +1 then -1 when someone stands outside it for
ten seconds -- keys, a parcel, an Auto Unlock that pressed early -- and on
the walk tests of 2026-10-05 that threw out the one radio that then saw
the walk in, twice. So the -1 counts as a pass-by only if the door's own board had not yet
heard the phone at the door: its newest reading at the -1 more than
`latch_db` below the loudest it read before the opening, or nothing read
yet. A pair with the board already hearing the phone at the door is
*at_door*, and that radio flips like any other. A difference on the board's
own readings, never a level.

**Only radios near the loudest score +1** (owner, 2026-10-02): the median of
the climb within `near_db` of the strongest standing value of any radio, the
same statistic like for like, at most `window_s` old (RS-42). A far radio
hears the phone near its floor, where one low reading makes the next look
like a climb, and a radio inside can sit
beside a path outside. They count once they are among the
loudest -- when the phone really is near them.

**Louder than the walk up, never only "rising" (owner, 2026-11-13).** A +1
says the radio hears the phone rising; it never said "compared with what".
On 2026-11-12 the phone was brought home twice with nobody walking in: the
door opened and shut with the phone standing outside (the close makes the
radios inside dip, and the recovery scored +1), and opened and shut with
the phone walking back out the way it came, along the wall of a radio
inside (that walk really does bring the phone nearer to it, back to what
the walk up gave it). Two rules, each on the radio's own fed values, each a
difference and never a level, reading no further back than `lookback_s`
before the opening:

- *Passed on the approach.* A radio whose loudest value in the look-back
  before the opening is at least `passed_db` above its loudest while the
  door was open is *passed* for that crossing: the phone was nearer to it on
  the walk up than at the open door, so it lies beside the path outside. No
  pair of marks is needed. With no value before the opening, or none at the
  open door, the pass-by pair alone decides.
- *Beyond the approach.* A +1 counts only at a tick where the radio's level
  (the median of the values fed in the last `window_s`) is at least
  `beyond_db` above the loudest it was fed from the look-back's start to the
  close: walking in has to take the phone nearer to a radio than the way to
  the door ever did. Read every tick, so a +1 whose hold is met waits, and
  home is told at the tick the level gets there. With no value in the last
  window it waits; with none before the close the rule says nothing.

A late home is fine as long as it is right (owner). The look-back is short
on purpose: a phone that stepped out a moment ago was inside before that,
and those values say nothing about this walk up. Replayed on every crossing
of 2026-11-09 to 11-12: both wrong homes gone, every real arrival still
home, no home added.

**No unreliable-radio rule** (retired by the owner, 2026-11-07, RS-44): it
counted repeated raw values, and a statistic holds its value by nature.

On the walk test of 2026-10-02, nine openings: the four walks
in flipped 4-11 s after the close, the reach-in from outside and the four walks out did
not. Chosen on those walks; the next ones are the test.
"""

from __future__ import annotations

import statistics
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from .paddock_gate_tuning import number_in_force
from .paddock_readings import (VOTE_SLOPE_DB_S, VOTE_SPAN_S, RunningSeries,
                               recent_points, windowed_trend)
from .paddock_readings import rounded as _r

GATE_IN_SCORE = "In score"
DOOR = "door"
"""The door board's key among the radios: `door`, or `door <board>` for a
board that names itself."""
EVENTS_KEEP = 64
"""A radio's newest scores kept, past those a crossing being judged needs and
the two that decide its class (review 2026-10-02 #4)."""

STAT_MED3S, STAT_MEDIAN1 = "med3s", "median1"
"""The `score` record's `statistic`: a Home Assistant radio's strict 3 s
median, or the door board's `median1`."""

WHY_PASSED, WHY_NOT_BEYOND = "passed_on_approach", "not_beyond_approach"
"""Why a radio's +1 is not counted (`in_score_not_counted`, `not_counted`)."""


@dataclass(frozen=True)
class InScoreSettings:
    """The score's settings. Its seven other numbers are gate numbers
    (`paddock_gate_tuning`, `inscore_*`), read through `InScore._n`: the
    +-1's dB (`latch_db`); W, the vote's window and how long a standing value
    stands (`window_s`); the +1's hold (`hold_s`); the near test, a +1's
    median within this of the loudest standing value (`near_db`); passed on
    the approach, louder before the opening than at the open door by this
    (`passed_db`); beyond the approach, the level this far above the loudest
    before the close (`beyond_db`); and how far before the opening the two
    approach rules read (`lookback_s`; a radio's fed values are kept this
    long plus `keep_s`)."""

    slope_db_s: float = VOTE_SLOPE_DB_S
    span_s: float = VOTE_SPAN_S
    """Read by nothing since the pass's feed went (Step RS, wave 2); still in
    the settings record."""
    gap_s: float = 6.0
    """No copy for this long starts a radio over."""
    door_gap_s: float = 3.0
    """... the door's board: no tell for this long."""
    close_keep_s: float = 5.0
    """At the close a radio keeps this much before it to measure from."""
    door_back_s: float = 3.0
    """A +1 counts from this long before the door board's -1."""
    ceiling_s: float = 180.0
    keep_s: float = 120.0
    """A radio measures its lowest and highest over at most this long: a
    phone heard steadily for hours latches nothing, and must not grow its
    list without end (review 2026-10-02 #1)."""


def settings_record(settings: InScoreSettings, tuning: Any = None) -> dict[str, Any]:
    """The `score_settings` record: `settings` and the seven gate numbers in
    force (RS-80), the tuning's, else their defaults."""
    s = settings

    def n(key: str) -> float:
        return number_in_force(tuning, key)

    return {"latch_db": n("inscore_latch_db"), "slope_db_s": s.slope_db_s,
            "span_s": s.span_s, "window_s": n("inscore_window_s"), "gap_s": s.gap_s,
            "door_gap_s": s.door_gap_s, "hold_s": n("inscore_hold_s"),
            "door_back_s": s.door_back_s, "near_db": n("inscore_near_db"),
            "ceiling_s": s.ceiling_s, "close_keep_s": s.close_keep_s,
            "keep_s": s.keep_s, "passed_db": n("inscore_passed_db"),
            "beyond_db": n("inscore_beyond_db"), "lookback_s": n("inscore_lookback_s")}


class _Vals(RunningSeries):
    """A radio's (t, value) series, oldest first, with its lowest and highest
    kept as it goes (`paddock_readings.RunningSeries`, the presses' climb's
    class too), so a tick never takes `min()` or `max()` over what is kept:
    the cost does not grow with `keep_s` of history (Rv R5). A list, so the
    vote and the pages read it as before; times are non-decreasing, and it
    is changed only through `add` and `trim`."""

    __slots__ = ()


@dataclass
class _Radio:
    door: bool = False
    copy_at: float | None = None
    """The stamp of the newest copy of the phone this radio had (a door
    board: its newest tell); None before the first. Silence is counted from
    it (RS-45)."""
    vals: _Vals = field(default_factory=_Vals)
    """(t, value) since the radio last started over or latched: the values
    fed, the series the vote reads."""
    sign: int | None = None
    events: list = field(default_factory=list)
    """(t, +1 / -1) since the score was last cleared."""
    close_at: float | None = None
    """A close it has still to start over at (not the door's board)."""
    board: tuple[str | None, str | None] | None = None
    """A door board's (name, source); None on a Home Assistant radio."""
    standing: tuple[float, float] | None = None
    """(t, value) of the newest value fed; None after a blank, a start-over
    or the board's blank. The near test's loudest reads it (RS-42)."""
    holds: dict = field(default_factory=dict)
    """A +1's time -> [last copy, the hold's end, result]: result True once
    a copy at or after the end came with no silence over the gap since the
    +1, False on such a silence, None not yet (RS-45)."""
    tells: deque = field(default_factory=deque)
    """A door board's (t, value) tells as fed, for `_at_door` (RS-47)."""
    fed: deque = field(default_factory=deque)
    """A Home Assistant radio's (t, value) as fed, for the two approach
    rules: kept through a mark, a close and a gap (unlike `vals`), for the
    look-back plus `keep_s`."""


def _same_board(a: tuple[str | None, str | None], b: tuple[str | None, str | None]) -> bool:
    """By source where both have one (it survives a rename), else by name."""
    if a[1] is not None and b[1] is not None:
        return a[1] == b[1]
    return a[0] == b[0]


class InScore:
    """One phone's score: radios scoring as it moves, and the flip after a
    crossing.

    `tuning` is the gates' `GateTuning`: the `inscore_*` numbers are read
    from it when given, else their defaults. It is fed the readings stage's
    statistics every 0.1 s tick (the window rule)."""

    def __init__(self, settings: InScoreSettings | None = None, tuning: Any = None) -> None:
        self.s = settings or InScoreSettings()
        self.tuning = tuning
        self.radios: dict[str, _Radio] = {}
        self.target: dict[str, Any] | None = None
        """The crossing being judged: `opened`, `closed`."""
        self.verdict: dict[str, Any] | None = None
        self.unreliable: dict[str, dict[str, Any]] = {}
        """Always empty: the rule is retired (RS-44). Kept so the snapshot
        and older readers of it keep their shape; nothing fills it."""
        self._new: list[dict[str, Any]] = []

    def _n(self, key: str) -> float:
        """The gate number in force for one of the `inscore_*` keys."""
        return number_in_force(self.tuning, key)

    def settings_record(self) -> dict[str, Any]:
        return settings_record(self.s, self.tuning)

    # ── Readings ──────────────────────────────────────────────────────────

    def heard(self, t: float, radio: str, value: float | None,
              age_s: float | None = None) -> None:
        """A Home Assistant radio's statistic at `t`, voted as given; `age_s`
        is how old its newest copy is (None: a copy new at `t`, the pass's
        call). A None value is the blank tick: it tells the copy's age and
        votes nothing (RS-12, RS-45)."""
        radio = self._slot(radio, door=False)
        r = self.radios.setdefault(radio, _Radio())
        self._copy(r, t if age_s is None else t - age_s)
        if value is None:
            r.standing = None
            return
        value = float(value)
        r.standing = (t, value)
        fed = r.fed
        if not fed or fed[-1][0] < t:
            fed.append((t, value))
            low = t - (self._n("inscore_lookback_s") + self.s.keep_s)
            while fed[0][0] < low:
                fed.popleft()
        self._value(radio, r, t, value, STAT_MED3S)

    def door(self, t: float, value: float | None, board: str | None,
             source: str | None = None) -> None:
        """A door board's tell (its `median1`, RS-40) at its own time; None is
        its blank. Each board is a radio of its own."""
        key = self._slot(f"{DOOR} {board or source}", door=True)
        r = self.radios.setdefault(key, _Radio(door=True, board=(board, source)))
        if value is None:
            self._silent(r)
            r.standing = None
            return
        value = float(value)
        self._copy(r, t)
        r.standing = (t, value)
        r.tells.append((t, value))
        low = t - (self.s.ceiling_s + self.s.keep_s)
        while r.tells[0][0] < low:
            r.tells.popleft()
        self._value(key, r, t, value, STAT_MEDIAN1)

    def _slot(self, key: str, door: bool) -> str:
        """`key`, unless a radio of the other kind has it (a scanner named
        `door`): never one radio's readings in another's list."""
        while (r := self.radios.get(key)) is not None and r.door != door:
            key += " (board)" if door else " (radio)"
        return key

    def _copy(self, r: _Radio, c: float) -> None:
        """A copy stamped `c`. A new one past the radio's gap since the last
        starts it over at once, whether its tick is blank or fed (RS-45); every
        +1 still holding hears it (`holds`)."""
        last = r.copy_at
        if last is not None and c <= last:
            return
        gap = self.s.door_gap_s if r.door else self.s.gap_s
        if last is not None and c - last > gap:
            r.vals, r.sign, r.standing = _Vals(), None, None
        for start, hold in r.holds.items():
            if hold[2] is not None or c < start:
                continue
            if c - hold[0] > gap:
                hold[2] = False
            elif c >= hold[1]:
                hold[2] = True
            hold[0] = c
        r.copy_at = c

    def _silent(self, r: _Radio) -> None:
        r.vals, r.sign = _Vals(), None

    def _value(self, name: str, r: _Radio, t: float, value: float, stat: str) -> None:
        if r.close_at is not None and t > r.close_at:
            keep = r.close_at - self.s.close_keep_s
            r.vals = _Vals((tt, v) for tt, v in r.vals if tt >= keep)
            r.sign, r.close_at = None, None
        vals = r.vals
        vals.add(t, value)
        if vals[0][0] < t - self.s.keep_s:
            vals.trim(t - self.s.keep_s)
        trend = windowed_trend(vals, self._n("inscore_window_s"))
        if trend is None:
            return
        median, slope = trend[0], trend[1] or 0.0
        latch = self._n("inscore_latch_db")
        # The extremes only when the slope can mark: the same rule, cheaper
        # on a list fed every tick.
        if r.sign != 1 and slope >= self.s.slope_db_s:
            low_v = vals.lowest
            if median >= low_v + latch:
                loudest = self._loudest(t)
                if loudest is None or median >= loudest - self._n("inscore_near_db"):
                    self._score(name, r, t, 1, low_v, median, slope, stat)
                return
        if r.sign != -1 and slope <= -self.s.slope_db_s:
            high = vals.highest
            if median <= high - latch:
                self._score(name, r, t, -1, high, median, slope, stat)

    def _loudest(self, t: float) -> float | None:
        """The strongest standing value of any radio, this one included: the
        same statistic the score reads, at most W old (RS-42). A blank is not
        loudest."""
        low = t - self._n("inscore_window_s")
        values = [r.standing[1] for r in self.radios.values()
                  if r.standing is not None and r.standing[0] >= low]
        return max(values) if values else None

    def _score(self, name: str, r: _Radio, t: float, sign: int, ref: float, median: float,
               slope: float, stat: str) -> None:
        window = self._n("inscore_window_s")
        points = recent_points(r.vals, window)
        r.sign = sign
        r.events.append((t, sign))
        if sign == 1 and not r.door:
            end = t + self._n("inscore_hold_s")
            done = True if r.copy_at is not None and r.copy_at >= end else None
            r.holds[t] = [t, end, done]
        self._trim(r)
        r.vals = _Vals(r.vals[-3:])
        self._new.append({"event": "score", "radio": name, "score": sign, "at": t,
                          "from_dbm": ref, "median3": median, "slope": round(slope, 2),
                          "statistic": stat, "window_s": window, "points": len(points),
                          "span_s": _r(points[-1][0] - points[0][0], 2)})

    def _trim(self, r: _Radio) -> None:
        """Past `EVENTS_KEEP` a radio keeps its newest, every one from the
        opening being judged, and the first +1 with the first -1 after it --
        all its class (`classes`) is decided by, at any moment. A +1's hold
        goes with it."""
        events = r.events
        if len(events) <= EVENTS_KEEP:
            return
        cut = len(events) - EVENTS_KEEP
        if self.target is not None:
            cut = min(cut, next((i for i, (t, _e) in enumerate(events)
                                 if t >= self.target["opened"]), cut))
        first = next((i for i, (_t, e) in enumerate(events) if e == 1), None)
        second = None if first is None else next(
            (i for i in range(first + 1, len(events)) if events[i][1] == -1), None)
        head = [events[i] for i in (first, second) if i is not None and i < cut]
        r.events = head + events[cut:]
        kept = {t for t, e in r.events if e == 1}
        r.holds = {t: h for t, h in r.holds.items() if t in kept}

    # ── The flow ──────────────────────────────────────────────────────────

    def clear(self, t: float, why: str) -> None:
        """A new stepping-in, or every radio silent: the scores start again."""
        self.end_judging(t, why)
        had = any(r.events for r in self.radios.values())
        self.radios.clear()
        self.target = None
        self.verdict = None
        self.unreliable.clear()
        if had or why == "silent":
            self._new.append({"event": "cleared", "why": why, "at": t})

    def all_silent(self, t: float) -> bool:
        """Every radio that heard the phone has lost it: past its gap since
        its newest copy (RS-45; a blank statistic is never silence)."""
        heard = [r for r in self.radios.values() if r.copy_at is not None]
        return bool(heard) and all(
            t - r.copy_at > (self.s.door_gap_s if r.door else self.s.gap_s) for r in heard)

    def end_judging(self, t: float | None, why: str) -> None:
        """The crossing being judged ends without a flip: recorded, so a
        missed arrival can be told from one never judged (review 2026-10-02
        #8). `why`: `ceiling`, `reopened`, `replaced`, `home` (another rule
        brought the phone home), `stepping_in` or `silent` (every radio lost
        the phone)."""
        target = self.target
        if target is None:
            return
        self.target = None
        if self.verdict is not None:
            return
        down = self._door_down(target)
        closed = target["closed"]
        if t is not None and t - closed > self.s.ceiling_s:
            why = "ceiling"         # it had run out, whatever ended it
        self._new.append({
            "event": "no_flip", "why": why,
            # The owner's gate words (rework item 5): run out of time (the
            # ceiling, or every radio losing the phone) is the gate expired;
            # ended from outside (the door reopened, another crossing, another
            # rule's home, a phone stepping in) is the gate cancelled.
            "gate_end": "expired" if why in ("ceiling", "silent") else "cancelled",
            "door": target.get("door"),
            # The judged close on the radios' clock, for the recorder to find
            # the crossing it judged (rework #22); never logged ("_").
            "_closed": closed,
            "after_close_s": None if t is None else _r(t - closed),
            "door_minus_s": None if down is None else _r(down - closed),
            "classes": self.classes(target["opened"], strict=True, target=target),
            "not_counted": dict(target.get("not_counted") or {})})

    def door_opened(self, door: str | None = None, t: float | None = None) -> None:
        """A new opening of the door being judged ends its judging; another
        door's says nothing about it (review 2026-10-02 #1)."""
        target = self.target
        if target is not None and (door is None or target.get("door") in (None, door)):
            self.end_judging(t, "reopened")

    def door_closed(self, t: float) -> None:
        for r in self.radios.values():
            if not r.door:
                r.close_at = t

    def judge_from(self, opened: float, closed: float, door: str | None = None, *,
                   board: tuple[str | None, str | None]) -> None:
        """A crossing closed: judge the flip from here, on `board`'s door
        radio."""
        self.end_judging(closed, "replaced")
        self.target = {"opened": opened, "closed": closed, "door": door, "board": board}
        self.verdict = None

    # ── The flip ──────────────────────────────────────────────────────────

    def _door_down(self, target: dict[str, Any] | None = None) -> float | None:
        """The judged door's board's -1, as of the close: the door's last
        mark at the close decides (owner, 2026-11-07, RS-43). Its last mark
        from the opening to the close a -1: the close. Otherwise (a +1
        standing at the close, or no mark yet) its first -1 after the close;
        None with none. The board's own `score` record keeps the -1's time."""
        target = target or self.target
        if target is None:
            return None
        board = target.get("board")
        opened, closed = target["opened"], target["closed"]
        marks = sorted((t, e) for r in self.radios.values()
                       if r.door and _same_board(board, r.board)
                       for t, e in r.events if t > opened)
        before = [e for t, e in marks if t <= closed]
        if before and before[-1] == -1:
            return closed
        return next((t for t, e in marks if e == -1 and t > closed), None)

    def classes(self, at: float | None, strict: bool = False,
                target: dict[str, Any] | None = None) -> dict[str, str]:
        """Each radio but the door's, from its scores up to `at` (before it,
        with `strict`): `passed` (+1 then -1 while the phone was not yet at
        the door, or passed on the approach by its levels, once the judged
        crossing has closed), `at_door` (+1 then -1 with the door's board
        already hearing it at the door: the doorstep, so it still flips),
        `ahead` (+1, no -1 since) or `unscored`. The doorstep is told from a
        pass-by by the judged door's board (`target`); with no crossing being
        judged every pair is `passed`, as before 2026-10-05."""
        target = self.target if target is None else target
        out = self._pair_classes(at, strict, target)
        if target is not None and target.get("refs") is not None:
            for name in out:
                if self._passed_on_approach(name, target) is not None:
                    out[name] = "passed"
        return out

    def _pair_classes(self, at: float | None, strict: bool,
                      target: dict[str, Any] | None) -> dict[str, str]:
        """`classes` by the marks alone: the pass-by pair and the doorstep."""
        out = {}
        door = None if target is None else self._door_readings(target)
        for name, r in self.radios.items():
            if r.door:
                continue
            events = [(t, e) for t, e in r.events
                      if at is None or (t < at if strict else t <= at)]
            plus = next((i for i, (_t, e) in enumerate(events) if e == 1), None)
            if plus is None:
                out[name] = "unscored"
                continue
            minus = next((t for t, e in events[plus + 1:] if e == -1), None)
            if minus is None:
                out[name] = "ahead"
            elif door and self._at_door(minus, door):
                out[name] = "at_door"
            else:
                out[name] = "passed"
        return out

    def _door_readings(self, target: dict[str, Any]) -> list[tuple[float, float]]:
        """The judged door's board's tells up to the opening, oldest first:
        what `_at_door` reads, sorted once per `classes` call rather than
        once per radio (review 2026-11-08)."""
        board = target.get("board")
        opened = target["opened"]
        return sorted((tt, v) for r in self.radios.values()
                      if r.door and _same_board(board, r.board)
                      for tt, v in r.tells if tt <= opened)

    def _at_door(self, t: float, readings: list[tuple[float, float]]) -> bool:
        """Was the phone at the judged door at `t`, by that door's board
        (`readings`, `_door_readings`): its newest tell at or before `t`
        within `latch_db` of the loudest it told up to the opening. False
        with nothing told by then (the phone had not reached the door), or
        with no board tell before the opening at all. The newest tell stands
        however old it is: a board goes blank while it connects to its lock,
        and that is not the phone leaving the door."""
        if not readings:
            return False
        before = [v for tt, v in readings if tt <= t]
        if not before:
            return False
        peak = max(v for _tt, v in readings)
        return before[-1] >= peak - self._n("inscore_latch_db")

    # ── The two approach rules ────────────────────────────────────────────

    def _refs(self, target: dict[str, Any]) -> dict[str, tuple[float | None, float | None]]:
        """Each radio's loudest fed value in the look-back before the opening
        and its loudest while the door was open, worked out once, at the
        first judge after the close, and kept on the crossing."""
        refs = target.get("refs")
        if refs is None:
            opened, closed = target["opened"], target["closed"]
            lookback = self._n("inscore_lookback_s")
            low = opened - lookback
            refs = {}
            for name, r in self.radios.items():
                if r.door:
                    continue
                before = [v for t, v in r.fed if low < t <= opened]
                at_open = [v for t, v in r.fed if opened < t <= closed]
                refs[name] = (max(before) if before else None,
                              max(at_open) if at_open else None)
            target["refs"], target["lookback_s"] = refs, lookback
        return refs

    def _passed_on_approach(self, name: str, target: dict[str, Any]) -> dict[str, Any] | None:
        """The radio's entry when it is passed on the approach; else None."""
        before, at_open = (target.get("refs") or {}).get(name, (None, None))
        if before is None or at_open is None:
            return None
        bar = self._n("inscore_passed_db")
        if before - at_open < bar:
            return None
        return {"why": WHY_PASSED, "ref_dbm": _r(before), "level_dbm": _r(at_open),
                "db": _r(before - at_open), "bar_db": bar}

    def _level(self, r: _Radio, now: float) -> float | None:
        """The median of the radio's values fed in the last W up to `now`."""
        low = now - self._n("inscore_window_s")
        values = []
        for t, v in reversed(r.fed):
            if t <= low:
                break
            if t <= now:
                values.append(v)
        return statistics.median(values) if values else None

    @staticmethod
    def _approach_ref(name: str, target: dict[str, Any]) -> float | None:
        """Rule B's reference: the loudest the radio was fed from the
        look-back's start to the close; None when it was not heard then."""
        heard = [v for v in (target.get("refs") or {}).get(name, ()) if v is not None]
        return max(heard) if heard else None

    def _not_beyond(self, name: str, r: _Radio, now: float,
                    target: dict[str, Any]) -> dict[str, Any] | None:
        """The radio's entry while its level is less than the bar above the
        loudest it was fed before the close (or it has no value in the last
        W); None when it is beyond, or was not heard before the close in the
        look-back."""
        ref = self._approach_ref(name, target)
        if ref is None:
            return None
        bar = self._n("inscore_beyond_db")
        level = self._level(r, now)
        if level is not None and level - ref >= bar:
            return None
        return {"why": WHY_NOT_BEYOND, "ref_dbm": _r(ref), "level_dbm": _r(level),
                "db": None if level is None else _r(level - ref), "bar_db": bar}

    def _note(self, target: dict[str, Any], name: str, entry: dict[str, Any],
              now: float) -> None:
        """A radio's +1 that would have brought the phone home is not
        counted: kept on the crossing with its newest numbers, and recorded
        the first time for each reason."""
        target.setdefault("not_counted", {})[name] = entry
        told = target.setdefault("told", set())
        if (name, entry["why"]) not in told:
            told.add((name, entry["why"]))
            self._new.append({"event": "not_counted", "radio": name, **entry,
                              "lookback_s": target.get("lookback_s"), "at": now})

    def judge(self, now: float) -> dict[str, Any] | None:
        """The flip, the once it happens; None otherwise."""
        target = self.target
        if target is None or self.verdict is not None:
            return None
        closed = target["closed"]
        if now - closed > self.s.ceiling_s:
            self.end_judging(now, "ceiling")
            return None
        self._refs(target)
        target["judged_at"] = now           # the tick `view()` reads the rules at
        down = self._door_down()
        if down is None:
            return None
        classes = self._pair_classes(target["opened"], True, target)
        # Radios a rule has skipped in this crossing: one that then counts is
        # told at that tick, never at its hold's end.
        waited = target.setdefault("waited", set())
        best = None
        for name, r in self.radios.items():
            if r.door or classes.get(name) == "passed":
                continue
            for t, e in r.events:
                if e != 1 or t <= closed or t < down - self.s.door_back_s:
                    continue
                hold = r.holds.get(t)
                if hold is None:
                    continue
                end = hold[1]
                if now < end or any(t < t2 <= end and e2 == -1 for t2, e2 in r.events):
                    continue
                if hold[2] is not True:
                    # Still hearing: a copy at or after the end, no silence
                    # over the gap since the +1 (RS-45). None is "not yet".
                    continue
                built = when = max(end, down)
                if now >= when:
                    # It would bring the phone home now: the approach rules.
                    entry = (self._passed_on_approach(name, target)
                             or self._not_beyond(name, r, now, target))
                    if entry is not None:
                        waited.add(name)
                        self._note(target, name, entry, now)
                        break
                    if name in waited:
                        when = now      # told at the tick it first counts
                if best is None or when < best[0]:
                    best = (when, name, t, classes.get(name, "unscored"), built)
                break
        if best is None or now < best[0]:
            return None
        when, name, plus_at, cls, built = best
        ref, level = self._approach_ref(name, target), self._level(self.radios[name], now)
        others = {k: v for k, v in (target.get("not_counted") or {}).items() if k != name}
        self.verdict = {"kind": "home", "at_s": _r(when - target["opened"]),
                        "after_close_s": _r(when - closed), "radio": name, "radio_class": cls,
                        "radio_plus_s": _r(plus_at - closed), "door_minus_s": _r(down - closed),
                        "radio_ref_dbm": _r(ref), "radio_level_dbm": _r(level),
                        "radio_gain_db": None if ref is None or level is None else _r(level - ref),
                        "held_from_s": _r(built - closed) if when > built else None,
                        "not_counted": others}
        return self.verdict

    # ── For the logs and the sensor ───────────────────────────────────────

    def take_events(self) -> list[dict[str, Any]]:
        new, self._new = self._new, []
        return new

    def view(self) -> dict[str, Any]:
        target = self.target
        closed = None if target is None else target["closed"]
        down = self._door_down()
        if self.verdict is not None:
            state = "home"
        elif target is None:
            state = "idle"
        elif down is None:
            state = "waiting_door"
        else:
            state = "waiting_radio"

        def rel(t: float) -> float | None:
            return None if closed is None else _r(t - closed)

        return {"state": state,
                "door_minus_s": None if down is None else rel(down),
                "classes": self.classes(None if target is None else target["opened"], strict=True),
                "scores": {name: [[rel(t), e] for t, e in r.events[-6:]]
                           for name, r in self.radios.items()},
                "unreliable": dict(self.unreliable),
                "not_counted": self._not_counted_now(),
                "verdict": self.verdict}

    def _not_counted_now(self) -> dict[str, dict[str, Any]]:
        """For the page: every radio the approach rules would not count at
        the judge's newest tick, whether or not it has a +1 standing: the
        level the judge read, so a radio with no value in the last W shows
        no number, as the judge has it. Empty before the first judge after a
        close, and once home."""
        target = self.target
        if target is None or target.get("refs") is None or self.verdict is not None:
            return {}
        at = target.get("judged_at")
        out = {}
        for name, r in self.radios.items():
            if r.door or not r.fed:
                continue
            entry = (self._passed_on_approach(name, target)
                     or self._not_beyond(name, r, r.fed[-1][0] if at is None else at, target))
            if entry is not None:
                out[name] = entry
        return out
