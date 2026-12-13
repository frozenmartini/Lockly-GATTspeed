"""The gates' numbers, adjustable in development (Step RS, RS-80, RS-81;
owner on the plan page: "The 7 dB (`latch_db`) adjustable, dev only
(overlay), like the press tuning numbers."). Pure: no Home Assistant, no
clock.

One `GateTuning` per Paddock, built whenever the Paddock runs (the In score
and L out run in installs with no presses), the gates' own instance beside
the presses' `PressTuning`: the same class (`paddock_press_tuning.Tuning`),
its own keys and its own records (`gate_tuning_changed` /
`gate_tuning_refused`). Each number has its default -- the one the
assessments chose and the product ships, in `GATE_KEYS` below
-- and may be set in its place by a development setter (`set_dev`). The In
score and L out read every number through `number_in_force` at the reading,
never keeping one. Nothing in the published integration calls `set_dev`:
without the development overlay every install runs the defaults.

A number the owner tunes while developing is not a rule read off one house
(`gates-must-not-fit-one-house`): the defaults are what ships.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import partial

from .paddock_press_tuning import _DB, _HOLD, _WINDOW, DB, SECONDS, Tuning
from .paddock_press_tuning import number_in_force as _number_in_force

_LET_GO_DB = (3.0, 30.0, 1.0, DB)
_SILENT = (1.0, 10.0, 0.5, SECONDS)
_DEADLINE = (20.0, 180.0, 5.0, SECONDS)
_LOOKBACK = (5.0, 120.0, 5.0, SECONDS)

GATE_KEYS: tuple[tuple[str, float, float, float, float, str], ...] = (
    # (key, default, lo, hi, step, unit) -- the one place a default is
    # written. In brackets, the field each one is in the settings records.
    ("inscore_latch_db", 7.0, *_DB),       # the +-1's dB (`latch_db`)
    ("inscore_window_s", 3.0, *_WINDOW),   # W of the vote (RS-I; `window_s`)
    ("inscore_hold_s", 3.0, *_HOLD),       # the +1's hold (`hold_s`); 3 since 2026-12-12
    ("inscore_near_db", 15.0, *_DB),       # the near test (`near_db`)
    ("inscore_passed_db", 7.0, *_DB),      # passed on the approach (`passed_db`)
    ("inscore_beyond_db", 7.0, *_DB),      # beyond the approach (`beyond_db`)
    # How far before the opening both rules read (`lookback_s`).
    ("inscore_lookback_s", 30.0, *_LOOKBACK),
    # D, the crossing gate's line under the learned door best (RA-11;
    # `door_best_db`).
    ("lout_door_best_db", 5.0, *_DB),
    ("lout_let_go_db", 15.0, *_LET_GO_DB),  # X, let go below the radio's peak (`let_go_db`)
    # The Learned Away Radio lets go this much sooner (RA-34; `away_radio_db`).
    ("lout_away_radio_db", 5.0, *_DB),
    ("lout_silent_s", 3.0, *_SILENT),      # S, a radio silent this long (`silent_s`)
    ("lout_hold_s", 2.0, *_HOLD),          # H, the let-go rule held (`hold_s`)
    ("lout_deadline_s", 60.0, *_DEADLINE), # no L out away after this (`deadline_s`)
)
"""Every adjustable gate number: the In score's dB keys 0-40 step 0.5,
`inscore_window_s` 1-6 s, `inscore_hold_s` and `lout_hold_s` 0-10 s (step
0.5), `inscore_lookback_s` 5-120 s step 5; the crossing gate's D and the Learned Away Radio's margin 0-40 dB
step 0.5 (Step A, RA-11, RA-34); L out's
let-go rule (Step LO, LO-12): `lout_let_go_db` 3-30 step 1 dB,
`lout_silent_s` 1-10 s step 0.5, `lout_deadline_s` 20-180 s step 5."""

GATE_ROWS: dict[str, tuple[float, float, float, float, str]] = {
    key: (default, lo, hi, step, unit) for key, default, lo, hi, step, unit in GATE_KEYS}


number_in_force = partial(_number_in_force, rows=GATE_ROWS)
"""`number_in_force(tuning, key)`: the gate number in force for `key`, read
from `tuning` (a `GateTuning`), or its default in `GATE_KEYS` when there is
none (a bare test, a gate built and read before the Paddock hands it one). The
one reader of the gates' numbers. An unknown key raises `KeyError`."""


class GateTuning(Tuning):
    """The Paddock's gate numbers (`GATE_KEYS`; records `gate_tuning_changed`
    / `gate_tuning_refused`)."""

    def __init__(self, logs: Callable[..., None]) -> None:
        super().__init__(logs, GATE_KEYS, "gate")
