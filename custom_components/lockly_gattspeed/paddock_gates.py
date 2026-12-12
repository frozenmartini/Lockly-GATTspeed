"""The crossing gates (step 7b, owner 2026-09-28): did this phone go out
through this door, judged tick by tick after the door shut.

Pure: no Home Assistant, no clock of its own. The recorder
(`paddock_crossings.py`) feeds one gate per phone per crossing with what
every radio heard on each 0.1 s tick of the readings stage, and asks for the
verdict.

`PhoneGates` is the frame every out gate shares (owner, 2026-10-01: "cross
in and cross out will be individual gates from now on"; a *gate* is the
whole, its numbered parts *sub gates*):

1. **The crossing gate: at the door** (Step A, RA-10…15; owner,
   2026-11-10; rework #21, 2026-11-17). The door's Sidecar alone: its
   loudest `max3` as sent from 10 s before the open to the close, the gate's
   `door_peak`, is at or above the phone's learned door best less D
   (`lout_door_best_db`, a dev number). The best is the
   phone's own, learned at its arrivals and handed in at the opening
   (`door_best`); **a phone with no best fails the crossing gate** (RA-12:
   the owner chose no fallback). No fixed level: each phone against its own
   best (LO-20). The Sidecar-loudest share it replaces is gone (RA-12a).
   **Decided at the close** by the at-door phone tracker's test
   (`paddock_at_door.test`), which the recorder runs over the crossing's
   own board readings and hands to `door_closed`; **at every opening**, a
   phone away at the opening too (rework #20): its answer is recorded, and
   it still gives no away.
2. **The door shut and not reopened.** Judging starts at the close; a reopen
   ends the crossing (the recorder starts a new one).

One end is the frame's (Step LO): a phone nobody heard by the close is not
at this door, and its judging ends there (LO-64), an `undecided` end with
its `reason`, never an away. A failed crossing gate does not end the
judging at the close (RA-20): the gate's own rule decides it at
its deadline (`paddock_latch.LatchGates._rule`).

The away itself is the **L out** gate's (`paddock_latch.py`, a `PhoneGates`):
"the inside has let go". P out's own verdicts, its timer and its sub gates
3 and 4 went (2026-10-03; the last of them in Step LO, LO-14a). Crossing in
is the in score's (`paddock_inscore.py`).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .paddock_gate_tuning import number_in_force


def door_best_db_in_force(tuning: Any = None) -> float:
    """The crossing gate's D in force (RA-11): the gates' dev number
    `lout_door_best_db` of `tuning`, its default with none. Read at the
    decision, never kept."""
    return number_in_force(tuning, "lout_door_best_db")


def _r1(value: float | None) -> float | None:
    return None if value is None else round(value, 1)


@dataclass(frozen=True)
class GateSettings:
    """The frame's knobs. D, the crossing gate's line under the learned door
    best, is a gate number (`lout_door_best_db`, `door_best_db_in_force`)."""

    before_s: float = 10.0
    """The door window: `before_s` before the open to the close (rework
    #21: the 5 s after the close went)."""


def gate_settings_record(gate: GateSettings, tuning: Any = None) -> dict[str, Any]:
    """The `gate_settings` record and the view's `settings`: D's default
    (`door_best_db`), the frame's settings and D in force,
    `lout_door_best_db`."""
    return {"door_best_db": door_best_db_in_force(None), "before_s": gate.before_s,
            "lout_door_best_db": door_best_db_in_force(tuning)}


class PhoneGates:
    """One phone on one crossing: the crossing gate, the door shut, and the
    frame's end. Times are the radios' clock, seconds; `opened` is the open.
    Gives no away of its own (`_rule`)."""

    def __init__(self, settings: GateSettings, sidecar: str | None, opened: float,
                 stepping_in: bool = False, tuning: Any = None,
                 door_best: float | None = None) -> None:
        """`stepping_in`: the phone was away at the open -- in its stepping-in
        phase (owner, 2026-10-02) -- so this out gate gives no away: its
        crossing gate is still decided at the close (rework #20), and
        nothing else is judged. Its stepping-out phase starts when the
        Paddock has it home. `tuning`:
        the Paddock's `GateTuning`, read for the crossing gate's D at the
        decision (`door_best_db_in_force`); None reads D's default.
        `door_best`: the phone's learned door best at this door's Sidecar,
        read once at the opening (RA-13); None (no best) fails the crossing
        gate (RA-12)."""
        self.s = settings
        self.tuning = tuning
        self.stepping_in = bool(stepping_in)
        self.sidecar = sidecar
        self.opened = opened
        self.closed: float | None = None
        self.door_best: float | None = None if door_best is None else float(door_best)
        self.door_peak: float | None = None
        """The crossing gate's statistic: the Sidecar's loudest `max3` as
        sent in the door window, set at the close from the tracker's answer
        (rework #21)."""
        self.door_target: float | None = None
        """The best less D in force at the decision; None before it and with
        no best."""
        self._door_heard = False
        """Some radio heard the phone on a tick of the door window."""
        self._sidecar_heard = False
        """The door's Sidecar had a value on a tick of the door window."""
        self._nobody_at_close = False
        """Nobody heard the phone by the close (LO-64), set at the close."""
        self.at_door: bool | None = None
        self.verdict: dict[str, Any] | None = None
        """The away verdict, once."""
        self.undecided: dict[str, Any] | None = None
        """The end with no away (Step LO, LO-30a): `reason` `not_at_door`,
        `no_inside_radio` or `deadline`, once. Judging ends with it."""
        self.deadline_hit = False
        self.failed: str | None = None
        """`at_door` once the crossing gate failed and the gate's deadline
        came with no away (RA-22): the end `not_at_door`. No verdict after
        it. Not set at the close (RA-20)."""
        self.superseded: str | None = None
        """The other Sidecar door the phone crossed while this gate was still
        judging (2026-10-05): no verdict after it. Set by the recorder."""

    # ── Fed ───────────────────────────────────────────────────────────────

    def door_closed(self, t: float, answer: dict[str, Any] | None = None) -> None:
        """The door shut at `t`, and the crossing gate is decided here
        (rework #21) from `answer`, the tracker's test over the door window
        (`paddock_at_door.test`: `passed`, `peak`, `line`). No answer -- a
        door with no Sidecar -- leaves `at_door` None, as before. A reading
        the answer heard counts as the Sidecar's hearing too."""
        if self.closed is not None:
            return
        self.closed = t
        if answer is not None and self.sidecar is not None:
            if answer.get("peak") is not None:
                self._sidecar_heard = self._door_heard = True
            self._decide_at_door(answer)
        self._nobody_at_close = self._nobody_heard()

    def _nobody_heard(self) -> bool:
        """Nobody heard the phone in the door window so far. The L out gate
        reads its own inside radios and the Sidecar (LO-64)."""
        return not self._door_heard

    def _in_door_window(self, t: float) -> bool:
        return t >= self.opened - self.s.before_s and (self.closed is None or t <= self.closed)

    def door_values(self, t: float, values: dict[str, float | None]) -> None:
        """Who heard the phone, once a tick (Step LO, LO-10b): radio or
        board -> its `max3` on the tick, None for a blank. Inside the door
        window (10 s before the open to the close) any value at all is
        "heard" (LO-64). The crossing gate's peak is not taken here any
        more: the tracker reads the Sidecar's readings as sent (rework
        #21)."""
        if not self._in_door_window(t):
            return
        own = None
        other = False
        for radio, value in values.items():
            if value is None:
                continue
            if self.sidecar is not None and radio == self.sidecar:
                own = float(value)
            else:
                other = True
        if own is None and not other:
            return
        self._door_heard = True
        if own is not None:
            self._sidecar_heard = True

    # ── Judged ────────────────────────────────────────────────────────────

    def target_now(self) -> float | None:
        """The crossing gate's line: as decided once decided, else the best
        less D in force now; None with no best."""
        if self.at_door is not None or self.door_best is None:
            return self.door_target
        return self.door_best - door_best_db_in_force(self.tuning)

    def _decide_at_door(self, answer: dict[str, Any]) -> None:
        """The tracker's answer taken as the crossing gate: its peak, its
        line (None with no learned best, which never passes: RA-12) and
        whether it passed."""
        self.door_peak = answer.get("peak")
        self.door_target = None if self.door_best is None else answer.get("line")
        self.at_door = bool(answer.get("passed")) and self.door_best is not None

    @property
    def door_crossing_gate(self) -> str | None:
        """The crossing gate in the owner's words (rework item 5): `passed`,
        `expired` (under the line, or not heard, at the close) or
        `never_opens` (no learned door best, so it can never pass); None
        while it is judging, and for a door with no Sidecar."""
        if self.at_door is None:
            return None
        if self.at_door:
            return "passed"
        return "never_opens" if self.door_best is None else "expired"

    def judging(self) -> bool:
        """The gate could still reach an away verdict: shut, stepping out,
        and neither decided, ended, failed nor superseded. A failed
        crossing gate is still judging, to the deadline (RA-20)."""
        return (self.closed is not None and self.verdict is None and self.undecided is None
                and not self.stepping_in and self.failed is None and self.superseded is None)

    def judge(self, t: float, end_only: bool = False) -> dict[str, Any] | None:
        """Once a tick after the close. The frame's end first -- nobody
        heard by the close (LO-64) -- then the gate's own rule (`_rule`),
        whichever way the crossing gate went at the close (RA-20). `end_only`: the recorder's judge of a
        gate held at another door past its deadline (RA-24): the rule may
        end the gate, never give an away. Returns the away verdict or the
        `undecided` end, once; None otherwise."""
        if not self.judging():
            return None
        if self._nobody_at_close:
            return self._end(self.closed, "not_at_door")
        return self._rule(t, end_only)

    def _rule(self, t: float, end_only: bool = False) -> dict[str, Any] | None:
        """The gate's own deciding rule: none here (P out's verdicts went on
        2026-10-03). The L out gate's is "the inside has let go"."""
        return None

    def _door_fields(self) -> dict[str, Any]:
        """The crossing gate as it stands (RA-15): the learned best (None:
        none, which is why `at_door` is false), the Sidecar's peak, the line
        (the best less D) and how it ended (`door_crossing_gate`)."""
        return {"door_best": _r1(self.door_best), "door_peak": _r1(self.door_peak),
                "door_target": _r1(self.target_now()), "door_crossing_gate": self.door_crossing_gate}

    def _give_verdict(self, t: float, settled_by: str) -> dict[str, Any]:
        self.verdict = {
            "kind": "away",
            "at_s": round(t - self.closed, 1),
            **self._door_fields(),
            # How the verdict came: `let_go`, the L out gate's rule, or
            # `deadline_silent`, its rule past a failed crossing gate (RA-22).
            "settled_by": settled_by,
        }
        return self.verdict

    def _end(self, t: float, reason: str) -> dict[str, Any]:
        """The `undecided` end at `t` (LO-30a): judging stops, no away."""
        self.undecided = {
            "kind": "undecided",
            "reason": reason,
            "at_s": round(t - self.closed, 1),
            **self._door_fields(),
        }
        return self.undecided

    def gates_now(self) -> dict[str, Any]:
        """The gate as it stands, for the recorder's `view` and the Stepping
        out page (owner, 2026-09-30). No side effects: `judge` decides, this only reads."""
        return {
            "stepping_in": self.stepping_in,
            "door_shut": self.closed is not None,
            "at_door": self.at_door,
            **self._door_fields(),
            "verdict": None if self.verdict is None else self.verdict["kind"],
            "verdict_at_s": None if self.verdict is None else self.verdict["at_s"],
            "settled_by": None if self.verdict is None else self.verdict.get("settled_by"),
            "undecided": None if self.undecided is None else self.undecided["reason"],
            "undecided_at_s": None if self.undecided is None else self.undecided["at_s"],
            "deadline_hit": self.deadline_hit,
            "superseded": self.superseded,
        }

    def summary(self) -> dict[str, Any]:
        """What the gate saw, verdict or not: for the crossing record."""
        return {
            "stepping_in": self.stepping_in,
            "at_door": self.at_door,
            **self._door_fields(),
            "deadline_hit": self.deadline_hit,
            "failed": self.failed,
            "superseded": self.superseded,
            "settled_by": None if self.verdict is None else self.verdict.get("settled_by"),
            "verdict": self.verdict,
            "undecided": self.undecided,
        }
