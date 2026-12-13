"""The arrival presses' numbers, adjustable in development (Step AP, AP-36;
owner at P0, 2026-11-01: "I would prefer if these numbers are adjustable.
Dev only."). Pure: no Home Assistant, no clock.

One `PressTuning` per Paddock, handed to every `ArrivalPresses` as
`presses.tuning`. Each number has its default -- the
one the assessments chose and the product ships, written once, in `KEYS`
below -- and may be set in its place by a development
setter (`set_dev`), the way the lead adjustment is (`link_radio_line.
set_leads_dev`). The presses read every number through `get` at the reading,
never keeping one. Nothing in the published integration calls `set_dev`:
without the development overlay every install runs the defaults.

A number the owner tunes while developing is not a rule read off one house
(`gates-must-not-fit-one-house`): the defaults are what ships.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .paddock_door_best import DOOR_BEST_KEEP, DOOR_BEST_MIN

DB, SECONDS, COUNT = "dB", "s", "count"

_INFINITY = (float("inf"), float("-inf"))

_DB = (0.0, 40.0, 0.5, DB)
_S = (0.0, 120.0, 0.5, SECONDS)
_HOLD = (0.0, 10.0, 0.5, SECONDS)
_WINDOW = (1.0, 6.0, 0.5, SECONDS)

KEYS: tuple[tuple[str, float | int, float | int, float | int, float | int, str], ...] = (
    # (key, default, lo, hi, step, unit) -- the one place a default is written
    # (`door_best_min`'s is `paddock_door_best.DOOR_BEST_MIN`, imported). The
    # presses read each through `ArrivalPresses._t(key)` (Step AP, AP-36).
    #
    # The Auto Unlock press with a learned door best (Step AP, AP-30): the
    # median of the window's Max RSSI values (`press_window_s`; the last three
    # until Step RS) at or above the phone's learned best at this board less
    # this much, still rising. The owner chose 15 (assessment 2026-11-01 § 2);
    # 20 since 2026-12-12, the value tuned in testing.
    ("press_best_db", 20.0, *_DB),        # line under the best (AP-30)
    # Both presses arm again once no radio -- the door Sidecars and Home
    # Assistant's alike -- has heard a stepping-in phone for this long (Step
    # AP, AP-32). 10 s since 2026-12-12, tuned in testing.
    ("rearm_silence_s", 10.0, *_S),       # arms again (AP-32)
    # Up to DOOR_BEST_KEEP only: more arrivals than are kept never happen, so a
    # higher minimum would never use the learned best (review Rv #6).
    ("door_best_min", DOOR_BEST_MIN, 1, DOOR_BEST_KEEP, 1, COUNT),  # (AP-12)
    # The connect press's level (6 since Step LO, LO-50; Step B, RB-10): it
    # fires at a Max RSSI this far above its line, at or above...
    ("rise_db", 6.0, *_DB),               # the connect press's level above its line (RB-35)
    # ...where the line is the phone's learned door best at the board less
    # this much (Step LO, LO-50, owner 2026-11-08: "start only when learn door
    # best -25dB"). A Max RSSI under the line opens gate v1; three seconds
    # above it after the board's blank open gate v2 (RB-12, RB-13). No best
    # learned there: no connect press (RB-11). 20 since 2026-12-12, tuned in
    # testing.
    ("connect_best_db", 20.0, *_DB),      # its line under the best (LO-50)
    # Step RS (RS-81): the numbers the new press rules add (the loudest-radio
    # margin went with its hold, owner 2026-11-09).
    #
    # The connect press's level is held, every tick, at least two ticks, the
    # first this many seconds old (Step RS, RS-61; both gates, RB-19: 0 is two
    # ticks in a row). Gate v1 fires at the first tick its hold is met (Step C,
    # RC-40, owner 2026-11-16). The gates themselves are
    # `paddock_connect_gates`.
    ("rise_hold_s", 1.0, *_HOLD),         # the connect press's hold (RS-61; both gates, RB-19)
    # The unlock press reads the board's Max RSSI values of the last this many
    # seconds (Step RS, RS-62), cut at the board's last blank (the climb
    # starts over at it), at least three of them spanning
    # `paddock_arrival_presses.PRESS_MIN_SPAN_FRAC` of the window.
    ("press_window_s", 2.0, *_WINDOW),    # the unlock press's W (RS-62)
    # Step C (RC-36): the unlock press's slow line. 0 turns the line off.
    #
    # The stepping-in unlock press also needs the board's slow line rising
    # (Step C, RC-30; `paddock_slow_line`; its start and stop rules the
    # owner's, 2026-11-16): for an away phone the line starts at the board's
    # first hearing of it after this long unheard by it (RC-32); for a home
    # phone at the door's close, when the phone was at the door (RC-33). A
    # hearing after this long unheard stops the line. 0 turns the line off:
    # nothing judged (RC-36). Off since 2026-12-12, as tuned in testing.
    ("slow_silence_s", 0.0, *_S),        # unheard this long: the line starts again (RC-32)
)
"""Every adjustable number, as the AP-36 table: dB keys 0-40 step 0.5,
seconds 0-120 step 0.5 -- except the one count, `door_best_min`, 1 up to
`DOOR_BEST_KEEP` step 1, the number of arrivals kept, and Step RS's
two (`rise_hold_s` 0-10 s, `press_window_s` 1-6 s), each row carrying its
own range. Step C's `slow_silence_s` takes the seconds' range; 0 turns the
slow line off (RC-36). The slow line's least span is not a row: it is the
fixed 5 s of `paddock_arrival_presses.SLOW_MIN_S`."""

ROWS: dict[str, tuple[float | int, float | int, float | int, float | int, str]] = {
    key: (default, lo, hi, step, unit) for key, default, lo, hi, step, unit in KEYS}


def number_in_force(tuning: Any, key: str,
                    rows: dict[str, tuple[Any, ...]] = ROWS) -> float | int:
    """The number in force for `key`, read from `tuning` (a `PressTuning`, or
    the gates' `GateTuning`), or its default in `rows` -- the presses' `ROWS`
    unless given -- when there is none (a bare test, a press or gate built and
    read before the Paddock hands it one). The one reader: the presses, the
    door-best learner, the gates and the Stepping in page all read through it
    (the gates through `paddock_gate_tuning.number_in_force`). An unknown key
    raises `KeyError`."""
    return rows[key][0] if tuning is None else tuning.get(key)


def _refusal(row: tuple[Any, ...], value: Any) -> tuple[str | None, float | int | None]:
    """Why `value` cannot be the number of `row` (a `(default, lo, hi, step,
    unit)` row; None when it can), and the value as the number keeps it.
    Only `count` is whole; `dB` and `s` are floats."""
    _default, lo, hi, _step, unit = row
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "not_a_number", None
    if value != value:  # NaN
        return "not_a_number", None
    if value in _INFINITY:  # before the count's int(), which raises on it
        return "out_of_range", None
    if unit == COUNT:
        if value != int(value):
            return "not_whole", None
        value = int(value)
    if not lo <= value <= hi:
        return "out_of_range", None
    return None, (value if unit == COUNT else float(value))


class Tuning:
    """A set of development numbers, each the default unless set in
    development. `keys` are `(key, default, lo, hi, step, unit)` rows;
    `kind` ("press" or "gate") names the records. `logs(event, **fields)`
    writes them. The press and gate instances are separate: a key of the
    other is unknown here."""

    def __init__(self, logs: Callable[..., None], keys: tuple[tuple[Any, ...], ...],
                 kind: str) -> None:
        self._logs = logs
        self.kind = kind
        self._keys = keys
        self.rows = {key: (default, lo, hi, step, unit)
                     for key, default, lo, hi, step, unit in keys}
        self._override: dict[str, float | int] = {}

    def get(self, key: str) -> float | int:
        """The number in force: the override, else the default. An unknown
        key raises `KeyError`."""
        default = self.rows[key][0]
        return self._override.get(key, default)

    def overrides(self) -> dict[str, float | int]:
        """Only the numbers set in place of their default."""
        return dict(self._override)

    def as_record(self) -> dict[str, dict[str, float | int]]:
        """Every key with the `value` in force and its `default`."""
        return {key: {"value": self.get(key), "default": default}
                for key, default, *_rest in self._keys}

    def set_dev(self, by: str = "dev", **values: Any) -> None:
        """Development only: set numbers in place of their defaults; None
        goes back to the default. A value outside the key's range (infinity
        too), or not a number, or a count not whole, is refused and written as
        `press_tuning_refused` (`gate_tuning_refused` on the gates' instance);
        the rest are taken. Each change of a number in force is written as
        `press_tuning_changed` (`gate_tuning_changed`). An unknown key raises
        `KeyError` before anything changes."""
        gate = self.kind == "gate"
        for key in values:
            self.rows[key]  # noqa: B018 - the unknown key raises first
        for key, value in values.items():
            was = self.get(key)
            if value is None:
                self._override.pop(key, None)
            else:
                why, taken = _refusal(self.rows[key], value)
                if why is not None:
                    _default, lo, hi, _step, unit = self.rows[key]
                    # The names stay literals: the logs-reference scan reads them.
                    self._logs("gate_tuning_refused" if gate else "press_tuning_refused",
                               number=key,
                               value=(value if isinstance(value, (int, float))
                                      and value == value and value not in _INFINITY
                                      else str(value)),
                               why=why, lo=lo, hi=hi, unit=unit, by=by)
                    continue
                self._override[key] = taken
            now = self.get(key)
            if now != was:
                self._logs("gate_tuning_changed" if gate else "press_tuning_changed",
                           number=key, value=now, was=was, by=by)


class PressTuning(Tuning):
    """The Paddock's press numbers (`KEYS`; records `press_tuning_changed` /
    `press_tuning_refused`)."""

    def __init__(self, logs: Callable[..., None]) -> None:
        super().__init__(logs, KEYS, "press")
