"""The **L out** gate (owner, 2026-09-30; back on 2026-10-01: "we may have
dismissed latch gate and quick gate too soon"), on a door with a GATTspeed
Sidecar. Pure, like `paddock_gates.py`: no Home Assistant, no clock of its
own. It is a `PhoneGates`: the crossing gate (at the door), the door shut
and the frame's end are that class's; the away is decided here.

**The inside has let go** (Step LO, LO-10, LO-10a, LO-10d; owner,
2026-11-06/09). Judged on every 0.1 s tick of the readings stage, from each
inside radio's `smax3` (the strict second strongest of 3 s) and `age_s` --
every Home Assistant radio of the stage; the Sidecar and the other doors'
boards are no inside radio (LO-10c). Each inside radio on its own:

- **its peak** is its strongest `smax3` in the 5 s before the close, valid
  with at least two values there; with no valid peak, its strongest since
  10 s before the opening (causal, LO-14b); and any stronger value after the
  close raises it, before the tick is judged;
- **latched** on a tick whose `smax3` is more than X (`lout_let_go_db`) below
  the peak, **cleared** on a tick within X of it: a phone that stepped back
  in clears its radios (LO-10: the old latch's never-undo went);
- **silent** while its newest copy is more than S (`lout_silent_s`) old, the
  stage's `age_s` (LO-11); a radio missing from the tick is silent too.

A blank tick (no `smax3`) changes neither the latch nor the near test. The
radios that count are those heard (a `max3`) since 10 s before the opening,
and a radio first heard after the close joins from then. The rule holds on a
tick when every one of them is latched or silent and none is near and not
silent; held H (`lout_hold_s`) of consecutive ticks it is a hit. The away
lands at the first hit after the close (LO-15; the door window ends at the
close since rework #21), and only with the crossing gate passed. No fixed level, no radio
name and no radio count (LO-20): each radio against its own peak.

**The Learned Away Radio** (Step A, RA-34): the phone's own radio, learned
from its aways (`paddock_away_radio`) and handed in at the opening
(`away_radio`), lets go at `max(0, X - lout_away_radio_db)` below its peak;
every other inside radio keeps X. A learned name that is not among the
crossing's inside radios changes nothing.

**Past a failed crossing gate** (Step A, RA-20, RA-22; owner, 2026-11-10):
the gate is judged on to the deadline, and nothing is decided before it. At
the first judge past the deadline it is the away, `settled_by`
`deadline_silent`, when at least one inside radio counts and every one of
them is silent on the last tick that fed the gate; else the end
`not_at_door`, with `failed` `at_door` and `deadline_hit`. A Sidecar-only
home (no inside radio) with a failed gate ends `not_at_door`, never an away.

**The ends.** Nobody heard the phone by the close -- no inside radio and the
Sidecar silent in the door window -- is `undecided` `not_at_door` at the
close (LO-64); with the crossing gate passed, past the deadline
(`lout_deadline_s`, LO-14) it is `undecided` `deadline`, or
`no_inside_radio` when no inside radio ever heard the phone (a Sidecar-only
home gives no L out verdict, LO-16, LO-60); with it failed, the end at the
deadline is `not_at_door` (above). The let-go numbers are dev numbers
(`paddock_gate_tuning`), read at each reading.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Collection, Mapping
from typing import Any

from .paddock_gate_tuning import number_in_force
from .paddock_gates import GateSettings, PhoneGates, door_best_db_in_force
from .paddock_readings import rounded

PEAK_WINDOW_S = 5.0
"""A radio's peak is taken over this long before the door shut (LO-10)."""

PEAK_MIN_VALUES = 2
"""Values the peak needs in that window, or the fallback peak is used
(LO-14b)."""

LET_GO_SOURCE = "stage_smax3"
"""What a radio's let-go state reads: the readings stage's `smax3` and
`age_s` (LO-11)."""


_LET_GO_KEYS = {"lout_let_go_db": "let_go_db", "lout_silent_s": "silent_s",
                "lout_hold_s": "hold_s", "lout_deadline_s": "deadline_s",
                "lout_away_radio_db": "away_radio_db"}
"""The L out gate's five gate numbers (`paddock_gate_tuning`, LO-12, RA-34)
and the name each one's default has in the `latch_settings` record: X
(`let_go_db`, a radio let go more than this many dB below its own peak),
S (`silent_s`, a radio whose newest copy is older than this is silent), H
(`hold_s`, the rule held this long on consecutive ticks), the deadline
(`deadline_s`, no away this long after the close) and the Learned Away
Radio's margin (`away_radio_db`, it lets go at `max(0, X - this)` below its
peak; 0 turns the rule off)."""


def latch_settings_record(tuning: Any = None) -> dict[str, Any]:
    """The `latch_settings` record (RS-81, RS-90, LO-30): the five numbers'
    defaults under their own names, then the numbers in force -- the let-go
    rule's four, the Learned Away Radio's margin and the crossing gate's D,
    `lout_door_best_db` -- the tuning's, else the defaults."""
    return {**{name: number_in_force(None, key) for key, name in _LET_GO_KEYS.items()},
            **{key: number_in_force(tuning, key) for key in _LET_GO_KEYS},
            "lout_door_best_db": door_best_db_in_force(tuning)}


class LetGo:
    """One inside radio's let-go state for one phone on one crossing (Step
    LO, LO-10, LO-11, LO-14b): its peak, the latch and its clear, and its
    silence. Fed once a tick; a change of its standing is a record."""

    def __init__(self, radio: str, away_radio: bool = False) -> None:
        self.radio = radio
        self.away_radio = bool(away_radio)
        """This radio is the phone's Learned Away Radio (RA-34)."""
        self.let_go_db: float | None = None
        """The let-go number it was last judged with: X, or the Learned Away
        Radio's own; None before the close."""
        self.first_heard: float | None = None
        """The first tick since 10 s before the opening with a `max3`."""
        self._before: deque = deque()
        """(t, smax3) of the last `PEAK_WINDOW_S` before the close."""
        self._best: float | None = None
        """The strongest `smax3` since 10 s before the opening, before the
        close: the fallback peak."""
        self._settled = False
        self.peak: float | None = None
        self.peak_from: str | None = None
        """`close` (the 5 s before the close), `fallback` (no valid peak:
        the strongest since 10 s before the opening) or `first` (nothing
        before the close: its first value after it)."""
        self.value: float | None = None
        """Its newest `smax3` after the close."""
        self.near = False
        self.latched = False
        self.silent = False
        self.age_s: float | None = None
        self.standing: str | None = None
        """`latched` or `silent` while let go, else None."""

    def before_close(self, t: float, smax3: float | None) -> None:
        """A tick before the close (from 10 s before the opening)."""
        if smax3 is None:
            return
        smax3 = float(smax3)
        self._best = smax3 if self._best is None else max(self._best, smax3)
        self._before.append((t, smax3))
        while self._before and self._before[0][0] < t - PEAK_WINDOW_S - 1.0:
            self._before.popleft()

    def _settle(self, closed: float) -> None:
        """The peak at the first tick after the close."""
        self._settled = True
        window = [v for at, v in self._before if closed - PEAK_WINDOW_S <= at <= closed]
        if len(window) >= PEAK_MIN_VALUES:
            self.peak, self.peak_from = max(window), "close"
        elif self._best is not None:
            self.peak, self.peak_from = self._best, "fallback"
        self._before.clear()

    def after_close(self, closed: float, smax3: float | None, age_s: float | None,
                    let_go_db: float, silent_s: float) -> str | None:
        """A tick after the close. Returns the new standing's record word
        when it changed -- `latched`, `silent`, or `cleared` (no longer let
        go) -- else None."""
        if not self._settled:
            self._settle(closed)
        self.let_go_db = let_go_db
        if smax3 is not None:
            smax3 = float(smax3)
            if self.peak is None:
                self.peak, self.peak_from = smax3, "first"
            elif smax3 > self.peak:
                self.peak = smax3               # raised first, then judged
            self.value = smax3
            self.near = smax3 >= self.peak - let_go_db
            self.latched = not self.near
        self.age_s = age_s
        self.silent = age_s is None or age_s > silent_s
        standing = "silent" if self.silent else "latched" if self.latched else None
        if standing == self.standing:
            return None
        was, self.standing = self.standing, standing
        if standing is None:
            return "cleared" if was is not None else None
        return standing

    def below_db(self) -> float | None:
        if self.peak is None or self.value is None:
            return None
        return rounded(self.peak - self.value)

    def state(self) -> str:
        """The view's word (a current state, not a change): `silent`,
        `latched`, `near`, or `unknown` (nothing read since the close)."""
        if self.silent:
            return "silent"
        if self.latched:
            return "latched"
        return "near" if self.near else "unknown"

    def view(self) -> dict[str, Any]:
        return {"peak": rounded(self.peak), "value": rounded(self.value),
                "below_db": self.below_db(),
                "silent_s": None if self.age_s is None else rounded(self.age_s),
                "state": self.state(), "source": LET_GO_SOURCE,
                "let_go_db": self.let_go_db, "away_radio": self.away_radio}


class LatchGates(PhoneGates):
    """One phone on one crossing, judged by the L out gate: the frame's
    crossing gate and end (`PhoneGates`), the let-go rule and the rule past a
    failed crossing gate."""

    def __init__(self, settings: GateSettings, sidecar: str | None, opened: float,
                 stepping_in: bool = False,
                 other_boards: Collection[str] = (), tuning: Any = None,
                 door_best: float | None = None, away_radio: str | None = None) -> None:
        """`other_boards` are the Sidecar names of the other doors at the
        opening: a scanner that carries one of them is no inside radio.
        `tuning` is the Paddock's `GateTuning`: the crossing gate's D and the let-go
        rule's numbers are its (RA-11, LO-12, RA-34); None reads their
        defaults. `door_best` is the phone's learned door best at this door
        (None: none, the crossing gate fails; RA-12, RA-13) and
        `away_radio` its Learned Away Radio by the radio's Paddock name
        (None: none; RA-34), both read once at the opening."""
        super().__init__(settings, sidecar, opened, stepping_in, tuning=tuning,
                         door_best=door_best)
        self.away_radio = away_radio
        self.radios: dict[str, LetGo] = {}
        """Every inside radio's let-go state, by the radio's Paddock name."""
        self._boards = set(other_boards)
        self._ok_since: float | None = None
        """The first tick of the rule's current run of holding ticks."""
        self._last_t: float | None = None
        self._new: list[dict[str, Any]] = []

    def in_force(self, key: str) -> float:
        """A let-go number in force (`number_in_force`)."""
        return number_in_force(self.tuning, key)

    def _nobody_heard(self) -> bool:
        """No inside radio heard the phone and the Sidecar had no value in
        the door window (LO-64)."""
        return not self._sidecar_heard and not any(
            lg.first_heard is not None for lg in self.radios.values())

    # ── Fed every tick: the crossing gate and the let-go rule (LO-10b) ────

    def stage_tick(self, t: float, radios: Mapping[str, Any],
                   boards: Mapping[str, float | None] | None = None) -> None:
        """One tick of the readings stage. `radios` is every Home Assistant
        radio's `StageValue` (`ReadingsStage.radios`): the inside radios;
        `boards` is each Sidecar's `max3` tell on the tick. The crossing gate
        takes every `max3`; the let-go rule each inside radio's `smax3` and
        `age_s`, while the gate is judging, each against its own number: X,
        or the Learned Away Radio's (`let_go_db_for`)."""
        values: dict[str, float | None] = {radio: v.max3 for radio, v in radios.items()}
        values.update(boards or {})
        self.door_values(t, values)
        if self.stepping_in or (self.closed is not None and not self.judging()):
            return
        if t < self.opened - self.s.before_s:
            return
        # Every radio but the judged door's Sidecar (LO-10), and no other
        # door's board, by name, should a scanner carry one (LO-10c).
        radios = {radio: v for radio, v in radios.items()
                  if radio != self.sidecar and radio not in self._boards}
        for radio, v in radios.items():
            lg = self.radios.get(radio)
            if lg is None:
                lg = self.radios[radio] = LetGo(
                    radio, away_radio=self.away_radio is not None and radio == self.away_radio)
            if lg.first_heard is None and v.max3 is not None:
                lg.first_heard = t
        self._last_t = t
        if self.closed is None or t <= self.closed:
            for radio, v in radios.items():
                self.radios[radio].before_close(t, v.smax3)
            return
        x = self.in_force("lout_let_go_db")
        x_away = self._away_let_go_db(x)
        s = self.in_force("lout_silent_s")
        heard = self._heard(t)
        for lg in heard:
            # A radio not yet heard has no value to judge: it joins, with
            # its peak from then, at its first `max3` (LO-10).
            v = radios.get(lg.radio)
            change = lg.after_close(self.closed, None if v is None else v.smax3,
                                    None if v is None else v.age_s,
                                    x_away if lg.away_radio else x, s)
            if change is not None:
                self._new.append({**lg.view(), "radio": lg.radio, "at": t, "state": change})
        ok = bool(heard) and all(lg.standing is not None for lg in heard) and not any(
            lg.near and not lg.silent for lg in heard)
        if not ok:
            self._ok_since = None
        elif self._ok_since is None:
            self._ok_since = t

    def _away_let_go_db(self, x: float) -> float:
        """The Learned Away Radio's let-go number in force: X less the margin
        in force (`lout_away_radio_db`), floored at 0 (RA-34)."""
        return max(0.0, x - self.in_force("lout_away_radio_db"))

    def let_go_db_for(self, radio: str) -> float:
        """The let-go number in force for `radio` now: the Learned Away
        Radio's own, X for every other."""
        x = self.in_force("lout_let_go_db")
        return self._away_let_go_db(x) if radio == self.away_radio else x

    def still_hearing(self) -> list[str]:
        """The counted inside radios not silent as of the last tick that fed
        the gate, by name: what keeps a failed crossing gate from the away at
        its deadline (RA-22)."""
        return sorted(lg.radio for lg in self.radios.values()
                      if lg.first_heard is not None and not lg.silent)

    def _heard(self, t: float) -> list[LetGo]:
        """The inside radios that count at `t`: heard since 10 s before the
        opening, by `t`."""
        return [lg for lg in self.radios.values()
                if lg.first_heard is not None and lg.first_heard <= t]

    def held_s(self, t: float | None = None) -> float:
        """How long the rule has held, to `t` (else the last tick)."""
        t = self._last_t if t is None else t
        if self._ok_since is None or t is None:
            return 0.0
        return round(t - self._ok_since, 6)

    def let_go_radios(self) -> list[str]:
        """The inside radios let go now (latched or silent), heard ones only."""
        return sorted(lg.radio for lg in self.radios.values()
                      if lg.first_heard is not None and lg.standing is not None)

    def take_let_go(self) -> list[dict[str, Any]]:
        """The radios' let-go changes since the last call, for the logs file
        (`at` on the radios' clock)."""
        new, self._new = self._new, []
        return new

    def settings_record(self) -> dict[str, Any]:
        """This gate's `latch_settings` record (`latch_settings_record`)."""
        return latch_settings_record(self.tuning)

    # ── Judged every tick ─────────────────────────────────────────────────

    def judge(self, t: float, end_only: bool = False) -> dict[str, Any] | None:
        """The frame's end, then the let-go rule (`_rule`). `end_only`
        (RA-24): the recorder's judge of a gate held at another door past its
        deadline: no away of any kind, only the end."""
        verdict = super().judge(t, end_only)
        return None if verdict is None else self._dressed(verdict)

    def _rule(self, t: float, end_only: bool = False) -> dict[str, Any] | None:
        """The crossing gate failed (RA-20, RA-22): nothing before the
        deadline; at the first judge past it the away `deadline_silent` when
        at least one inside radio counts and every one is silent on the last
        tick that fed the gate (never with `end_only`, RA-24), else the end
        `not_at_door`, `failed` `at_door`.

        Otherwise: past the deadline the end `deadline`, or `no_inside_radio`
        with no inside radio heard (LO-14, LO-16), tested first so no away
        comes after it; else the away at the first hit after the close
        (LO-15), the crossing gate passed. The hold is measured
        to the last tick that fed the gate, never to a judge's later `t`: a
        judge with no tick (the recorder's pending branch, a release from
        another door's hold) cannot make up hold time from no data."""
        past_deadline = t - self.closed > self.in_force("lout_deadline_s")
        if self.at_door is False:
            if not past_deadline:
                return None
            heard = self._heard(t)
            if not end_only and heard and all(lg.silent for lg in heard):
                return self._give_verdict(t, "deadline_silent")
            self.deadline_hit = True
            self.failed = "at_door"
            return self._end(t, "not_at_door")
        if past_deadline:
            self.deadline_hit = True
            return self._end(t, "deadline" if self._heard(t) else "no_inside_radio")
        if (not end_only and self.at_door is True
                and self._ok_since is not None
                and self.held_s() >= self.in_force("lout_hold_s")):
            return self._give_verdict(t, "let_go")
        return None

    def _dressed(self, verdict: dict[str, Any]) -> dict[str, Any]:
        verdict["let_go_radios"] = self.let_go_radios()
        verdict["held_s"] = rounded(self.held_s())
        return verdict

    def gates_now(self) -> dict[str, Any]:
        now = super().gates_now()
        now.update({"radios": {radio: lg.view() for radio, lg in self.radios.items()
                               if lg.first_heard is not None},
                    "let_go_radios": self.let_go_radios(),
                    "held_s": rounded(self.held_s()),
                    "hold_s": self.in_force("lout_hold_s"),
                    "let_go_db": self.in_force("lout_let_go_db"),
                    "silent_s": self.in_force("lout_silent_s"),
                    "deadline_s": self.in_force("lout_deadline_s"),
                    "away_radio": self.away_radio,
                    "away_radio_let_go_db": (None if self.away_radio is None
                                             else self.let_go_db_for(self.away_radio)),
                    "still_hearing": self.still_hearing()})
        return now

    def summary(self) -> dict[str, Any]:
        out = super().summary()
        closed = self.closed
        out["radios"] = {
            radio: {**lg.view(), "peak_from": lg.peak_from,
                    "first_heard_s": (None if lg.first_heard is None or closed is None
                                      else rounded(lg.first_heard - closed))}
            for radio, lg in self.radios.items() if lg.first_heard is not None}
        out["let_go_radios"] = self.let_go_radios()
        return out
