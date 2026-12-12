"""The two burst flags (Step BF, BF-10 to BF-18; a Sidecar's held runs, Step
SF, SF-20 to SF-24): per radio and per advert kind, whether its copies are
coming in a burst.

`BurstFlags` is kept by the beat clock (`BeatClock.bursts`, `lock_beat.py`),
which gives it every copy and reads nothing back but the changes: the flags
decide no beat and move no grid. Each change is a `BurstChange`, one of the
clock's events. The rule's numbers are here with it (`BURST_RUN_GAPS`,
`BURST_GAP_ON`, `BURST_GAP_OFF`) and the two kinds (`GSN`, `ENCRYPTED`).

Pure, like the clock: no clock of its own, no timer, nothing from Home
Assistant and nothing from `lock_beat.py` (which imports this file).
`lock_beat.py` binds every public name here again, so `lock_beat.BurstFlags`
and `lock_beat.GSN` are still the way to read them.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .lock_beat_interval import FIRST_ESTIMATE_TOLERANCE


BURST_RUN_GAPS = 3
"""Step BF (BF-10, BF-11): how many short gaps back to back, from one radio
and of one advert kind, turn a burst run on. The owner's rule: *"Flagged when
GSN adverts coming from the same radio has a gap of less than 1/2 of regular
beat 3 times back to back"*; three gaps are four copies. The other reading
(three copies, two gaps) is this one number."""

BURST_GAP_ON = 0.5
"""Step BF (BF-10): a gap shorter than this much of a beat between two copies
of one kind from one radio counts toward the run (*"a gap of less than 1/2
of regular beat"*)."""

GSN = "gsn"
"""The burst flag's kind for the lock's regular adverts (`Copy.burst`
False; HomeKit's `0x06`, or a GATTspeed Sidecar's answer)."""

ENCRYPTED = "encrypted"
"""The burst flag's kind for the lock's encrypted notices (`Copy.burst`
True; HomeKit's `0x11`), which the clock sets aside and never beats on."""

BURST_GAP_OFF = 1 - FIRST_ESTIMATE_TOLERANCE
"""Step BF (BF-12): a gap longer than this much of a beat ends a run that is
on, whether a copy came that late (*"Flag lifted whenever the GSN adverts
gap from the same radio is longer than 3/4 of regular beat"*) or none came at
all (*"if beat stop coming it also lift flag"*). It is `1 -
FIRST_ESTIMATE_TOLERANCE`, the same three quarters that judge a copy as
fast. A gap between `BURST_GAP_ON` and this neither counts nor lifts: the
count restarts at zero and a run that is on stays on."""


@dataclass(frozen=True)
class BurstChange:
    """One radio's burst run of one advert kind turned on or ended (Step BF,
    BF-10, BF-12, BF-17). `flag_kind` is `GSN` or `ENCRYPTED`; `on` whether
    the run turned on (True) or ended (False); `radio` the radio's label;
    `copies` the copies in the run so far; `seconds` from the run's first
    copy to this change; `lift` why it ended: `"gap"` (a copy came after
    more than `BURST_GAP_OFF` of a beat), `"time"` (that long passed with
    no copy, `BurstFlags.expire`; or the board's own timer on a held run),
    `"connected"` (our link came up, `BurstFlags.lift`), `"stopped"` (the
    heartbeat stopped, `BurstFlags.lift`), `"advert"` (the board answered an
    advert, so its flags are off, `BurstFlags.line_clear`, Step SF, SF-24),
    `"flags"` (the board's record said the other kind is
    off, SF-24), None on an `on`; `flag` the kind's flag after this change:
    on while any radio's run of that kind is on. `by` is who judged the run
    (SF-25): `"clock"` when Home Assistant counted it from the radio's
    copies, `"board"` when a GATTspeed Sidecar's record set or ended it (a
    held run, `BurstFlags.set_run`)."""

    kind: str = field(default="burst", init=False)
    flag_kind: str = ""
    on: bool = False
    radio: str = ""
    copies: int = 0
    seconds: float = 0.0
    lift: str | None = None
    flag: bool = False
    by: str = "clock"


@dataclass
class _BurstRun:
    """One radio's run of one advert kind, as `BurstFlags` keeps it: its
    first and last copy's time, its copies, the short gaps back to back so
    far, and whether it is on. `held` marks a run a GATTspeed Sidecar's
    record set (Step SF, SF-20): the board counted it and the board ends it;
    a held run is always on."""

    first_t: float
    last_t: float
    copies: int = 1
    gaps: int = 0
    on: bool = False
    held: bool = False


class BurstFlags:
    """The two burst flags (Step BF, BF-10 to BF-12, BF-16): per radio and
    per advert kind, one rule.

    Pure, like the clock: no clock of its own and no timer. Time comes in
    with `copy` and `expire`, and every change comes back as a
    `BurstChange`, so a replay over a logs file gives the same flags.

    - A run turns **on** when one radio's copies of one kind come
      `BURST_RUN_GAPS` times back to back less than `BURST_GAP_ON` of a beat
      apart (the owner: *"a gap of less than 1/2 of regular beat 3 times
      back to back"*).
    - A run **ends** when more than `BURST_GAP_OFF` of a beat passes after
      its last copy: a copy that late ends it (`lift="gap"`) and starts a
      new record at itself; `expire` ends it by time (`lift="time"`) when
      no copy came; `lift` ends every run at once (`lift="connected"` when
      our link comes up, BF-12).
    - A gap between the two neither counts nor lifts: the count of short
      gaps restarts at zero, and a run that is on stays on.
    - The **flag** of a kind is on while any radio's run of that kind is on.
      `on` reads it exact by time: a run older than `BURST_GAP_OFF` of a beat
      is off before `expire` writes it.
    - A GATTspeed Sidecar's run is **held** (Step SF, SF-20, SF-21): set from
      the board's own record by `set_run`, never counted from its lines, and
      judged by the board, not by Home Assistant's timer. `expire` and
      `next_expiry` leave held runs out and `on` reads one as on whatever its
      age; it ends by the board's off (`set_run`), the board's advert answer
      (`line_clear`, `lift="advert"`), the board's record saying the kind is
      off (`lift="flags"`), or `lift` as every run.

    `beat` is the clock's beat in seconds on every call (`BeatClock.beat_s`);
    the flags keep none."""

    def __init__(self) -> None:
        self._runs: dict[tuple[str, str], _BurstRun] = {}

    def set_run(self, radio: str, kind: str, on: bool, t: float, *, copies: int,
                seconds: float, lift: str | None, beat: float,
                flags: dict | None = None) -> list[BurstChange]:
        """A board's record of its own run of `kind` (SF-20: *"a board's run
        is set from its record, never counted from its lines"*). `on` → a
        held run on at `t`, its first copy `seconds` earlier and `copies` as
        the board counted (a run already on of that kind and radio is the
        same change again: nothing); off → the held run ends with the board's
        `lift`, no held run → nothing (the caller counts it). `flags`, the
        board's state of both kinds (`{"gsn": bool, "encrypted": bool}`),
        ends a held run of the other kind the board says is off
        (`lift="flags"`, SF-24), after the record's own change. Every change
        is `by="board"`."""
        key = (radio, kind)
        run = self._runs.get(key)
        changes: list[BurstChange] = []
        if on:
            if run is None or not run.on:
                run = self._runs[key] = _BurstRun(first_t=t - seconds, last_t=t, copies=copies,
                                                  on=True, held=True)
                changes.append(self._change(key, run, on=True, at=t, lift=None, beat=beat,
                                            by="board"))
            elif not run.held:
                # SF-20: the board owns its run from here; the record it
                # already made stands, so no second `on`.
                run.held, run.first_t, run.last_t, run.copies = True, t - seconds, t, copies
        elif run is not None and run.held:
            run.first_t, run.last_t, run.copies = t - seconds, t, copies
            changes.append(self._end(key, run, at=t, lift=lift, beat=beat, by="board"))
        if isinstance(flags, dict):
            for other in (GSN, ENCRYPTED):
                held = self._runs.get((radio, other))
                if other != kind and flags.get(other) is False and held is not None and held.held:
                    changes.append(self._end((radio, other), held, at=t, lift="flags",
                                             beat=beat, by="board"))
        return changes

    def line_clear(self, radio: str, t: float, beat: float) -> list[BurstChange]:
        """`radio` answered an advert at `t` (SF-24: *"a board's `by: advert`
        answer ends its held runs"*): the board answers an advert only outside
        every flag, so its held runs of both kinds end, `lift="advert"`,
        `by="board"`. Nothing with no held run."""
        return [self._end(key, run, at=t, lift="advert", beat=beat, by="board")
                for key, run in self._on_runs(lambda run: run.held, radio)]

    def copy(self, radio: str, kind: str, t: float, beat: float) -> list[BurstChange]:
        """One copy of `kind` from `radio` at `t`; the changes it causes."""
        key = (radio, kind)
        run = self._runs.get(key)
        if run is None:
            self._runs[key] = _BurstRun(first_t=t, last_t=t)
            return []
        gap = t - run.last_t
        if gap > BURST_GAP_OFF * beat:
            changes = []
            if run.on:
                run.on = False
                changes.append(self._change(key, run, on=False, at=t, lift="gap", beat=beat))
            self._runs[key] = _BurstRun(first_t=t, last_t=t)
            return changes
        run.copies += 1
        run.last_t = t
        if gap < BURST_GAP_ON * beat:
            run.gaps += 1
            if run.gaps >= BURST_RUN_GAPS and not run.on:
                run.on = True
                return [self._change(key, run, on=True, at=t, lift=None, beat=beat)]
        else:
            run.gaps = 0
        return []

    def expire(self, now: float, beat: float) -> list[BurstChange]:
        """Time passed with no copy: every run that is on and whose last copy
        is `BURST_GAP_OFF` of a beat old or more ends (`lift="time"`), and
        its record is dropped. A held run never (SF-21: *"judged by the
        board, not by Home Assistant's timer"*)."""
        ending = self._on_runs(lambda run: not run.held
                               and now - run.last_t >= BURST_GAP_OFF * beat)
        for key, _run in ending:
            del self._runs[key]     # all dropped first: each flag reads after them all
        return [self._end(key, run, at=now, lift="time", beat=beat) for key, run in ending]

    def next_expiry(self, beat: float) -> float | None:
        """When the earliest run that is on ends by time if no copy comes:
        its last copy plus `BURST_GAP_OFF` of a beat; None with no run on.
        Held runs are left out (SF-21: no timer of ours ends one)."""
        ends = [run.last_t + BURST_GAP_OFF * beat
                for run in self._runs.values() if run.on and not run.held]
        return min(ends) if ends else None

    def lift(self, reason: str, now: float | None = None) -> list[BurstChange]:
        """Every run that is on ends with `lift=reason` (`"connected"`: our
        link came up, BF-12; held runs too, SF-21), and every record is
        dropped. `now` is the change's time for `seconds`; the run's last copy
        when not given. A held run's change is `by="board"`: it is the
        board's run that ends."""
        ending = self._on_runs(lambda run: True)
        self._runs.clear()          # all dropped first: each flag reads after them all
        return [self._end(key, run, at=run.last_t if now is None else now, lift=reason,
                          by="board" if run.held else "clock")
                for key, run in ending]

    def on(self, kind: str, now: float, beat: float) -> bool:
        """Whether the kind's flag is on at `now`: any radio's run of that
        kind on, with its last copy less than `BURST_GAP_OFF` of a beat ago.
        Exact by time (BF-12): a run `expire` has not yet ended reads as off
        once it is that old. A held run is on whatever its age (SF-21: the
        board sends no copies inside its flag). Reads only."""
        return any(run.on and (run.held or now - run.last_t < BURST_GAP_OFF * beat)
                   for (_radio, k), run in self._runs.items() if k == kind)

    def _on_runs(self, ends, radio: str | None = None) -> list[tuple[tuple[str, str], _BurstRun]]:
        """The runs that are on and that `ends(run)` ends (of `radio` alone
        when given), earliest last copy first (the order their records are
        written in)."""
        return [(key, run) for key, run in sorted(self._runs.items(), key=lambda kv: kv[1].last_t)
                if run.on and (radio is None or key[0] == radio) and ends(run)]

    def _end(self, key: tuple[str, str], run: _BurstRun, *, at: float, lift: str | None,
             beat: float | None = None, by: str = "clock") -> BurstChange:
        """Drop `key`'s run and return its `on=False` change. A key already
        dropped is left alone: `expire` and `lift` drop their whole batch
        first, so every change's flag reads after all of them ended."""
        self._runs.pop(key, None)
        return self._change(key, run, on=False, at=at, lift=lift, beat=beat, by=by)

    def _change(self, key: tuple[str, str], run: _BurstRun, *, on: bool, at: float,
                lift: str | None, beat: float | None = None, by: str = "clock") -> BurstChange:
        """One change of `key`'s run. `flag` is the kind's flag after it, read
        as `on` reads it at `at` (a run older than `BURST_GAP_OFF` of a beat
        that `expire` has not yet ended is off; a held run is on, SF-21); with
        no `beat` (`lift`, which has cleared every run) it is any run still
        on."""
        radio, kind = key
        flag = any(r.on and (r.held or beat is None or at - r.last_t < BURST_GAP_OFF * beat)
                   for (_radio, k), r in self._runs.items() if k == kind)
        return BurstChange(flag_kind=kind, on=on, radio=radio, copies=run.copies,
                           seconds=at - run.first_t, lift=lift, flag=flag, by=by)
