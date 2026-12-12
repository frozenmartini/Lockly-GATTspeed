"""The crossing recorder (owner, 2026-09-28: the door-crossing plan, step 7a),
and since 7b the crossing gates running live on Sidecar doors
(`paddock_gates.py`). Runs on every install with a watched door (owner,
2026-10-04; development installs only until then). A verdict is written as
`crossing_verdict` (a development logs file only) and told to `on_verdict`,
where the Paddock applies it on a Sidecar door (step 7c, with the rule that
hearing alone changes no state there and the fallbacks that go with it).

**Why.** On 2026-09-28 the owner stepped out for four minutes and the
Paddock never marked them away: two radios kept hearing the phone faintly
from the corridor, so the 60 s silence rule could not fire. The owner's
replacement reads the door instead -- who was at the door when it opened,
and what every radio heard of them in the seconds after it shut. Nothing on
disk had per-second readings to check that rule against: the Paddock kept
one latest stamp per radio and wrote a minute summary. This keeps the
seconds.

**What it keeps.** For every phone, the last `RADIO_RING_S` of what each radio
heard, once a tick: the signal of a copy that was new that tick, else
nothing; and how old the radio's newest copy was. A GATTspeed Sidecar's feed
is one of the radios.

**What it writes.** One `crossing` record for every open -> close of a
watched door, whoever crossed or nobody: the door, its lock and the Sidecar
on it; the lock's own log record for that opening if one was read (who
unlocked and how, so which side they were on); and for every phone what
each radio heard from `BEFORE_S` before the open to `AFTER_S` after the
close, second by second, with the Sidecar's peak, its reading at the open
and the close, and when it lost the phone. Also what the Paddock decided
meanwhile, so the new rule can be replayed against the old on the same
crossing.

A door opened again before the record is done ends it (`cut_short:
reopened`) and starts the next; unloading ends every open one (`stopped`);
a door still open after `AFTER_S` is written as it stands (`still_open`).

**The gates, each judged on its own** (owner, 2026-10-01). On a Sidecar
door every phone gets **L out** (`paddock_latch.py`, built on
`paddock_gates.PhoneGates`) for crossing out, and the in score
(`paddock_inscore.py`) for crossing in. A *gate* is the whole; its parts
are *sub gates*. Every gate's verdict is logged as `crossing_verdict` with
its `gate`. L out's away verdicts are told (owner, 2026-10-02: it decides
away), its `undecided` ends only logged; the in score decides home. L out
is fed and judged on every 0.1 s tick of the readings stage (Step LO,
LO-10b) and logs each inside radio's let-go changes (`let_go`). The Q out
gate (quick) was taken out on 2026-10-02, the P in gate and P out's own
verdicts on 2026-10-03, the L out (max) trial in Step LO (owner).

**A crossing at another door ends a pending one (2026-10-05, from the two-door walk tests).**
On 2026-10-05 the owner went out the back door and in at the front 18 s
later; the back's L out gate went on judging and marked them away 23 s
after they were inside, and the presses then unlocked the front with the
owner behind it. Now a Sidecar door Y opening with a phone heard at its
board puts that phone's L out gates at every other door on hold
(`crossing_held`): no verdict while Y stands open. At Y's close, Y's own
crossing gate, decided there (rework #21), says whether the phone was at Y
when it shut: if so, the other doors' gates for that phone end
(`crossing_superseded`, no verdict, `superseded` on the gate); if not, they
go on (`crossing_hold_released`). The In score needs nothing of this:
Y's close already replaces its judging (`judge_from`). Someone else opening
Y, with this phone not at Y's board, holds nothing. Holds stack: a door Z
opened while Y holds the phone (a third door, or the first reopened) holds
it too; every held gate waits until no other door holds the phone, each
hold is settled at its own door's close, and a close ends only crossings
opened before its own door was, never the newer Z.

Names only -- phones by the name the person gave, radios by the name the
Paddock shows -- never a key or an address of a phone.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from . import paddock_at_door
from .paddock_gate_tuning import number_in_force
from .paddock_gates import GateSettings, door_best_db_in_force, gate_settings_record
from .paddock_inscore import GATE_IN_SCORE, InScore, InScoreSettings, settings_record
from .paddock_latch import LatchGates, latch_settings_record
from .paddock_latch import rounded as _r

GATE_L_OUT = "L out"
DECIDES_AWAY = GATE_L_OUT
"""The out gate whose verdicts are told: L out, always (owner, 2026-10-02)."""

RING_S = 130.0
"""How much of every radio's hearing is kept per phone, to look back from an
opening: the `BEFORE_S` a record reaches, and a little over. From the open
on, the ticks go straight into the record, so its length never depends on
the ring."""

RADIO_RING_S = RING_S
"""How much of the Home Assistant radios' hearing is kept: as long as the
Sidecar's (`RING_S`). The Logbook's names no longer read these radios
(rework item 8, 2026-11-13), so no look-back is added."""

BEFORE_S = 120.0
"""How far before the open the record reaches (owner: 2 min)."""

AFTER_S = 120.0
"""How far after the close it reaches (owner: 2 min). A door still open this
long after opening is written as it stands."""

HINT_BEFORE_S = 60.0
"""A lock record stamped this long before the open can still be its unlock."""

HINT_AFTER_CLOSE_S = 5.0
"""A lock record stamped this long after the close can still be this
opening's (the lock's clock is whole seconds and 1-2 s behind ours)."""

LOST_S = 5.0
"""The Sidecar has lost the phone when its newest copy is this old."""

PEAK_BEFORE_S = 10.0
PEAK_AFTER_CLOSE_S = 5.0
"""The window the Sidecar's peak is taken over: just before the open to just
after the close, when the phone is at the door."""

RECORDS_KEPT = 20
"""Lock records remembered per lock, to find the one for an opening."""

DOOR_NOTE_S = RING_S
"""How long after its close a door's opening is remembered for
`door_open_at` (rework #21): as long as the readings are kept, so the
Logbook name can place any moment it can still read."""

AWAY_RADIO_BEFORE_S = 10.0
"""At each away the Learned Away Radio's learner is handed every inside
radio's strongest `max3` over this long before it (Step A, RA-30, RA-31):
a constant beside the rule, not a number."""


@dataclass(frozen=True)
class SidecarDoor:
    """A watched door with a GATTspeed Sidecar on it, as the Paddock knows
    it now: the door (its contact), the Sidecar by the name its readings
    carry and by its source."""

    door: str
    name: str
    source: str | None = None


@dataclass
class Crossing:
    """One open -> close of a door, while it is being recorded."""

    door: str
    lock: str | None
    lock_id: str | None
    sidecar: str | None
    opened: float
    """On the radios' clock."""
    opened_at: datetime
    closed: float | None = None
    closed_at: datetime | None = None
    hint: dict[str, Any] | None = None
    rows: dict[str, list] = field(default_factory=dict)
    """phone_id -> [(t, radio -> (max3, med1, age_s)) …] (the pass rows,
    RS-17): the `BEFORE_S` before the open copied from the ring, then every
    pass until the record is written."""
    states_at_open: dict[str, bool | None] = field(default_factory=dict)
    board: dict[str, list] = field(default_factory=dict)
    """phone_id -> [(t, kind, value) …]: the phone's linked board readings
    (`signal`, the board's filtered signal; `median`, its 2 s median), the
    `BEFORE_S` before the open copied from their ring, then every one sent
    until the record is written."""
    transitions: dict[str, dict[str, float]] = field(default_factory=dict)
    """phone_id -> {"away_at_s": …, "home_at_s": …}: the Paddock's own
    decisions inside the record, seconds from the open."""
    latch: dict[str, LatchGates] = field(default_factory=dict)
    """phone_id -> the L out gate."""
    ended_open: bool = False
    """Written while the door still stood open (`AFTER_S` after the open):
    its gates never judge, and its later close is not applied to it."""

    sidecar_source: str | None = None
    """The door's Sidecar by its source, which a rename does not change: a
    board reading is matched to the crossing by it where both carry one."""

    def ends(self) -> float:
        return (self.opened if self.closed is None else self.closed) + AFTER_S


def _trials(crossing: Crossing) -> tuple[tuple[str, str, dict[str, LatchGates]], ...]:
    """The out gates on a crossing: the L out gate alone since Step LO (the
    L out (max) trial went, LO-61a): (where a failure is logged, the gate's
    name, its gates by phone)."""
    return (("latch", GATE_L_OUT, crossing.latch),)


def _same_board(crossing: Crossing, board: tuple[str | None, str | None]) -> bool:
    """A board reading, `(name, source)`, belongs to a crossing on that
    board's own door -- by source where both have one, as a card's title can
    be renamed under a running feed."""
    name, source = board
    if source is not None and crossing.sidecar_source is not None:
        return source == crossing.sidecar_source
    return name == crossing.sidecar


def _is_own_door(crossing: Crossing, door: SidecarDoor) -> bool:
    """A Sidecar door is the crossing's own: the same door, or the same
    board, matched as a reading is (`_same_board`)."""
    return door.door == crossing.door or _same_board(crossing, (door.name, door.source))


def _parse(stamp: str | None) -> datetime | None:
    if not stamp:
        return None
    try:
        when = datetime.fromisoformat(stamp)
    except ValueError:
        return None
    return when if when.tzinfo is not None else when.replace(tzinfo=timezone.utc)


class CrossingRecorder:
    """Keeps the seconds around every door movement and writes them out.
    Pure: the clock is the Listener's, the wall time and the door lookup are
    handed in."""

    def __init__(self, phones: dict[str, str], log: Callable[..., None],
                 door_info: Callable[[str], tuple[str | None, str | None, str | None]],
                 wall: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 settings: GateSettings | None = None,
                 on_verdict: Callable[[str, str, dict[str, Any], str], None] | None = None,
                 sidecar_doors: Callable[[], list[SidecarDoor]] = lambda: [],
                 tuning: Any = None) -> None:
        """`phones` is phone_id -> name. `door_info(door)` gives (the lock's
        title, its entry id, the Sidecar's name on that door, and optionally
        that Sidecar's source), each None when there is none. `settings` are the crossing gates' (step 7b), run on
        Sidecar doors; `on_verdict(phone_id, kind, verdict, door)` is told each
        verdict, `kind` "away" or "home", `door` the crossing's door.

        L out's away verdicts are told (`DECIDES_AWAY`).

        `sidecar_doors()` gives every watched door with a Sidecar on it
        (`SidecarDoor`), asked again each time, as a board's name can change
        under a running Paddock. Their per-pass readings are not one of Home
        Assistant's radios to the in score, which takes the board's Max RSSI
        (`board` kind "signal") as the door's instead.

        `tuning` is the Paddock's `GateTuning` (Step RS, RS-80): the In
        score's and L out's dev numbers are read from it."""
        self.tuning = tuning
        self._phones = dict(phones)
        self._ticks: dict[str, deque] = {pid: deque() for pid in phones}
        """phone_id -> [(t, radios, boards) …]: the readings stage's last
        `settings.before_s` of ticks (at least `AWAY_RADIO_BEFORE_S`) --
        every Home Assistant radio's `StageValue`, every board's `max3` -- so
        a gate built at an opening is fed the ticks from 10 s before it (Step
        LO: the crossing gate, the let-go rule's radios and peaks, LO-10,
        LO-14b), and an away's strongest radio is read from them (RA-31)."""
        self.sidecar_doors = sidecar_doors
        self.scores: dict[str, InScore] = {pid: InScore(tuning=tuning) for pid in phones}
        """phone_id -> its in score, kept across crossings (owner, 2026-10-02:
        for the whole stepping-in, until every radio is silent); fed by the
        readings stage on every tick (`fast`)."""
        self._score_crossing: dict[str, Crossing] = {}
        """phone_id -> the crossing the score is judging."""
        self._score_judged: dict[str, Crossing] = {}
        """phone_id -> the crossing the score was last set to judge, kept
        after its judging ends, so the end's record finds that crossing's
        door crossing gate (rework #22). Matched by the close's time."""
        self.on_in_gate_expired: Callable[[str, str], None] | None = None
        """Told `(phone_id, door)` when a phone's in gate expires (the
        ceiling, or every radio lost the phone) and its door crossing gate
        passed at that opening (rework #22): the Paddock resets that phone's
        connect press gate, as the 30 s silence does. None: nobody told."""
        self._door_notes: dict[str, deque] = {}
        """door -> [[opened, closed | None] …] on the radios' clock, each
        kept until `DOOR_NOTE_S` after its close (`door_open_at`)."""
        self.on_silent: Callable[[str], None] | None = None
        """Told (phone_id) when every radio has lost a phone. No production
        listener since Step AP: the arrival presses count their own 30 s
        silence (`ArrivalPresses.radios`) to arm again. The hook is kept,
        and tested."""
        self.door_best_of: Callable[[str, str | None], float | None] | None = None
        """`(phone_id, the crossing's raw Sidecar source)` -> the phone's
        learned door best in force there, or None (Step A, RA-13, RA-40):
        read once per phone at each opening and handed to its L out gate.
        Attached by the Paddock; None (not attached) is no best, and a phone
        with no best fails the crossing gate (RA-12)."""
        self.away_radio: Any = None
        """The Learned Away Radio's learner (RA-40): `radio_of(phone_id)` is
        read once per phone at each opening and handed to its L out gate;
        `note(phone_id, phone_name, strongest, at_utc)` is told every away
        (`state_changed`). Attached by the Paddock; None is no learner."""
        self._log = log
        self._door_info = door_info
        self._wall = wall
        self.settings = settings if settings is not None else GateSettings()
        self._on_verdict = on_verdict
        self._ring: dict[str, deque] = {pid: deque() for pid in phones}
        self._board: dict[str, deque] = {pid: deque() for pid in phones}
        self._open: dict[str, Crossing] = {}
        self._pending: dict[str, Crossing] = {}
        """door -> a crossing whose record is written but whose gates have
        not all decided: judged on until every phone has a verdict or an
        end, or L out's deadline passes (review 2026-09-28 #6 -- the record's
        two minutes are not the verdict's time)."""
        self._held: dict[str, list[Crossing]] = {}
        """phone_id -> the Sidecar door crossings whose openings put that
        phone's L out gates at the other doors on hold, oldest first; each
        until its own close settles it. Holds stack (2026-10-05): a door
        opened while the phone is already held holds it too, so a third door,
        or a reopen of the first, is never ended by an older door's close."""
        self._records: dict[str, deque] = {}
        self._states: dict[str, bool | None] = {pid: None for pid in phones}
        self._sidecar_names: set[str] = set()
        """The door Sidecars' names as the last pass found them (`_sidecars`),
        left out of the In score's radios on the tick."""
        self._now: float | None = None
        self._latest: dict[str, Crossing] = {}
        """phone_id -> the newest crossing with gates for it, kept after the
        crossing is done so `view` (the Stepping in page) shows its outcome
        until the next door opening."""

    @property
    def phone_names(self) -> list[str]:
        """The Paddock's phones by name, for initials."""
        return [n for n in self._phones.values() if n]

    def wall(self) -> datetime:
        """The recorder's wall clock (UTC)."""
        return self._wall()

    def door_for_lock(self, lock_id: str | None) -> SidecarDoor | None:
        """The door with a GATTspeed Sidecar that this lock is on, or None.
        Whoever asks also learns the Sidecar's name and source. A door the
        Paddock cannot look up is skipped. Read only: nothing is kept or changed."""
        if lock_id is None:
            return None
        for door in self.sidecar_doors():
            try:
                info = self._door_info(door.door)
            except Exception:  # noqa: BLE001 - an unknown door names no one
                continue
            if len(info) > 1 and info[1] == lock_id and info[2] is not None:
                return door
        return None

    def door_readings(self, phone_id: str, door: SidecarDoor) -> list[tuple[float, float | None]]:
        """What this door's Sidecar sent of the phone, oldest first, as
        `(time, value)` on the radios' clock: its signal readings only (not its
        rise or median), with a blank as None, for as long as the recorder
        keeps them (`RING_S`). A reading belongs to the door's Sidecar by its
        source where both have one (a card can be renamed under a running
        feed), else by name, the rule a crossing uses for its own board.
        Read only: a copy, nothing in the recorder changes."""
        out: list[tuple[float, float | None]] = []
        for t, kind, value, key in self._board.get(phone_id, ()):
            if kind != "signal":
                continue
            name, source = key
            if source is not None and door.source is not None:
                mine = source == door.source
            else:
                mine = name == door.name
            if mine:
                out.append((t, value))
        return out

    def door_open_at(self, door: str, t: float) -> float | None:
        """The opening's time if `door` stood open at `t` (the radios'
        clock), else None: open at or before `t` and not closed by then.
        Read from the recorder's own note of the door's openings and closes
        (`_door_notes`), kept `DOOR_NOTE_S` after each close. Read only."""
        for opened, closed in reversed(self._door_notes.get(door, ())):
            if opened <= t and (closed is None or t < closed):
                return opened
        return None

    def _note_door(self, door: str, is_open: bool, now: float) -> None:
        notes = self._door_notes.setdefault(door, deque())
        while notes and notes[0][1] is not None and now - notes[0][1] > DOOR_NOTE_S:
            notes.popleft()
        if is_open:
            if notes and notes[-1][1] is None:
                notes[-1][1] = now      # a second open with no close between: the first ends
            notes.append([now, None])
        elif notes and notes[-1][1] is None:
            notes[-1][1] = now

    def door_unknown(self, door: str, now: float) -> None:
        """The door's contact was lost (unavailable, unknown or removed)
        while the door stood open: its close may never be told, as only on
        to off is a close, so the opening noted for `door_open_at` ends here
        and the door is not called open from now. No crossing is touched: a
        crossing keeps its own end (`AFTER_S`)."""
        self._note_door(door, False, now)

    @property
    def phones(self) -> dict[str, str]:
        """The Paddock's tracked phones, phone id -> the name the owner gave
        it. A copy: changing it changes nothing in the recorder."""
        return dict(self._phones)

    def set_on_verdict(self, on_verdict: Callable[[str, str, dict[str, Any], str], None] | None) -> None:
        """Who is told each verdict (7c: the Listener). Set after the
        Listener exists, since the recorder is built first."""
        self._on_verdict = on_verdict

    def _sidecars(self) -> set[str]:
        """The door Sidecars' names, as their per-pass readings carry them."""
        return {d.name for d in self.sidecar_doors() if d.name is not None}

    # ── Fed every tick ────────────────────────────────────────────────────

    def tick(self, now: float, readings: dict[str, dict[str, tuple[Any, Any, Any]]],
             states: dict[str, bool | None]) -> None:
        """Once a pass. `readings` is phone_id -> radio or board -> the pass
        row `(max3, med1, age_s)` (RS-17, `ReadingsStage.pass_row`: a blank
        statistic is None; `age_s` the radio's newest copy's age, None with
        none). The records keep the rows whole; the hold check reads the
        `max3` (L out's let-go rule and the crossing gate are the tick's,
        `fast`). `states` is phone_id -> home / away / undecided."""
        self._now = now
        for pid, ring in self._ring.items():
            row = (now, dict(readings.get(pid) or {}))
            ring.append(row)
            while len(ring) > 1 and now - ring[1][0] > RADIO_RING_S:
                ring.popleft()
            for crossing in self._open.values():
                crossing.rows.setdefault(pid, []).append(row)
        self._states = {pid: states.get(pid) for pid in self._phones}
        try:
            self._sidecar_names = self._sidecars()
        except Exception as err:  # noqa: BLE001 - a lookup never stops the gates
            self._gate_failed("sidecars", err)
        for pid in self._phones:
            try:
                self._score_tick(pid, now)
            except Exception as err:  # noqa: BLE001 - the score never stops the gates
                self._gate_failed("in_score", err)
        try:
            self._settle_holds(now)
        except Exception as err:  # noqa: BLE001 - a hold never stops the gates
            self._held.clear()
            self._gate_failed("hold", err)
        for door, crossing in list(self._open.items()):
            if now >= crossing.ends():
                del self._open[door]
                crossing.ended_open = crossing.closed is None
                self._finish(crossing, now, still_open=crossing.closed is None)
                if crossing.closed is not None and self._undecided(crossing):
                    self._pending[door] = crossing
        for door, crossing in list(self._pending.items()):
            if now - crossing.closed > self._deadline_s() and self._undecided(crossing):
                # Past the deadline before a tick judged it (the pass can come
                # first): judged here, so its end is logged before it goes.
                for pid in self._phones:
                    for where, gate, trials in _trials(crossing):
                        self._run_trial(crossing, trials, pid, where, gate,
                                        lambda gates: None, judge_at=now)
            if (now - crossing.closed > self._deadline_s()
                    or not self._undecided(crossing)):
                del self._pending[door]

    def _deadline_s(self) -> float:
        """L out's deadline in force, `lout_deadline_s` (LO-14d)."""
        return number_in_force(self.tuning, "lout_deadline_s")

    @staticmethod
    def _undecided(crossing: Crossing) -> bool:
        """Some phone's L out gate could still reach an away verdict."""
        return any(g.judging() for g in crossing.latch.values())

    @staticmethod
    def _still_judging(crossing: Crossing, pid: str) -> bool:
        """This phone's L out gate on the crossing could still reach an away
        verdict."""
        g = crossing.latch.get(pid)
        return g is not None and g.judging()

    def _held_elsewhere(self, crossing: Crossing, pid: str) -> bool:
        """A door other than the crossing's own holds the phone: it stood
        open with the phone at it, and its close has not settled that yet."""
        return any(y.door != crossing.door for y in self._held.get(pid, ()))

    def _judge(self, crossing: Crossing, pid: str, gate: str, gates: LatchGates,
               now: float) -> None:
        past_deadline = (crossing.closed is not None
                         and now - crossing.closed > self._deadline_s())
        held = self._held_elsewhere(crossing, pid)
        if held and not past_deadline:
            # Another door stands open with the phone at it: no judging.
            return
        # Past the deadline a held gate is judged "end only" (RA-24): a failed
        # crossing gate could give its away there (`deadline_silent`,
        # RA-22), but a phone held at another door is settled by that door,
        # so the gate only ends -- never an away -- and is not left judging
        # when the pending crossing is let go.
        verdict = gates.judge(now, end_only=held)
        if verdict is None:
            return
        if verdict.get("kind") == "undecided":
            # An end with no away (LO-30a): logged, never told.
            self._tell(crossing, pid, gate, "undecided", verdict, tell=False)
            return
        self._tell(crossing, pid, gate, "away", verdict)

    # ── A crossing at another door ends a pending one (2026-10-05) ────────

    def _hold_for(self, door: str, crossing: Crossing, now: float) -> None:
        """A Sidecar door opening: each phone its board heard within
        `LOST_S`, with an L out gate still judging at another door, is put
        on hold until this door's close settles whether it crossed here. A
        phone already held by another door is held by this one too (holds
        stack): each is settled at its own door's close."""
        for pid, ring in self._ring.items():
            if any(y is crossing for y in self._held.get(pid, ())) or not ring:
                continue
            if not self._board_hears(ring, crossing.sidecar, now):
                continue
            doors = [c.door for c in [*self._open.values(), *self._pending.values()]
                     if c.door != door and self._still_judging(c, pid)]
            if doors:
                self._held.setdefault(pid, []).append(crossing)
                self._log("crossing_held", phone=self._phones.get(pid, pid), doors=doors,
                          by=door, by_sidecar=crossing.sidecar)

    @staticmethod
    def _board_hears(ring: deque, sidecar: str | None, now: float) -> bool:
        """The board heard the phone within `LOST_S`: a `max3` in one of the
        passes of that long, or its newest tell younger than that (the row's
        age)."""
        if sidecar is None:
            return False
        for t, by_radio in reversed(ring):
            if now - t >= LOST_S:
                break
            heard = by_radio.get(sidecar)
            if heard is not None and (heard[0] is not None
                                      or (heard[2] is not None and heard[2] < LOST_S)):
                return True
        return False

    def _settle_holds(self, now: float) -> None:
        """Each hold on its own: a door's close settles that door's hold
        and no other (holds stack)."""
        live = [*self._open.values(), *self._pending.values()]
        for pid, held in list(self._held.items()):
            for y in list(held):
                ours = any(c is y for c in live)
                gates = None if not ours or y.ended_open else y.latch.get(pid)
                if gates is None:
                    self._release(pid, y, "no_crossing")
                    continue
                if y.closed is None:
                    continue
                at_door = gates.at_door
                if at_door is None:
                    continue
                if at_door:
                    self._supersede(pid, y, now)
                else:
                    self._release(pid, y, "not_at_door")

    def _unhold(self, pid: str, y: Crossing) -> None:
        """Takes Y's hold of the phone away, and only Y's."""
        held = [h for h in self._held.get(pid, ()) if h is not y]
        if held:
            self._held[pid] = held
        else:
            self._held.pop(pid, None)

    def _release(self, pid: str, y: Crossing, reason: str) -> None:
        self._unhold(pid, y)
        self._log("crossing_hold_released", phone=self._phones.get(pid, pid), by=y.door,
                  reason=reason)

    def _supersede(self, pid: str, y: Crossing, now: float) -> None:
        """The phone crossed door Y: its L out gates still judging at every
        other door end without a verdict -- but only at doors opened before
        Y: a door opened after it (a third door, or the first reopened) is
        the phone's newer crossing, held on its own and settled by its own
        close."""
        self._unhold(pid, y)
        door = y.door
        for c in [*self._open.values(), *self._pending.values()]:
            if c is y or c.opened > y.opened or not self._still_judging(c, pid):
                continue
            for _where, _gate, trials in _trials(c):
                g = trials.get(pid)
                if g is not None and g.verdict is None and g.superseded is None:
                    g.superseded = door
            self._log("crossing_superseded", door=c.door, sidecar=c.sidecar,
                      phone=self._phones.get(pid, pid), by=door, by_sidecar=y.sidecar,
                      at_s=None if c.closed is None else _r(now - c.closed),
                      by_closed_s=_r(now - y.closed),
                      let_go_radios=c.latch[pid].let_go_radios(), gate_end="cancelled")

    def _tell(self, crossing: Crossing, pid: str, gate: str, kind: str,
              verdict: dict[str, Any], tell: bool = True) -> None:
        """Log a gate's verdict; tell it only from the deciding out gate, or
        the in score, and only when `tell` (an `undecided` end is logged, not
        told). The door goes to
        `on_verdict` as its own argument, so the Listener can ignore a
        verdict from a door whose contact is gone and keep the others."""
        chosen = tell and (gate == GATE_IN_SCORE or gate == DECIDES_AWAY)
        # The gate's ending in the owner's words (rework item 5): an away or
        # a home is the gate passed; an `undecided` end, at its deadline or
        # before it, is the gate expired. `kind` stays the phone's verdict.
        told = {**verdict, "gate": gate, "decides": chosen,
                "gate_end": "expired" if kind == "undecided" else "passed"}
        self._log("crossing_verdict", door=crossing.door, sidecar=crossing.sidecar,
                  phone=self._phones.get(pid, pid), **told)
        if chosen and self._on_verdict is not None:
            self._on_verdict(pid, kind, told, crossing.door)

    def _score_tick(self, pid: str, now: float) -> None:
        """The in score at the pass: a phone home ends its judging. The
        score is fed and judged on the tick (`fast`)."""
        score = self.scores[pid]
        if self._states.get(pid) is True:
            # Home: nothing to judge and nothing scored (review 2026-10-02
            # #4: a phone heard all day grew its scores without end). A
            # crossing still being judged was decided by another rule.
            score.end_judging(now, "home")
            self._log_score(pid)

    # ── Fed every 0.1 s tick (Step RS) ─────────────────────────────────────

    def fast(self, now: float, stage: Any,
             failed: Callable[[str, BaseException], None] | None = None) -> None:
        """The tick's fast entry (RS-20, RS-24): for every phone not home (as
        the pass last set it), the In score fed the readings stage -- every
        Home Assistant radio's `med3s` with its `age_s`, a blank as None (it
        tells the age and votes nothing; the door Sidecars left out by name);
        then every radio silent; then the flip. `stage` is the Listener's
        `ReadingsStage`, built for `now`. One phone's failure is its own,
        told to `failed(where, err)` (the Listener writes it at most once a
        minute) or else logged; then L out, fed and judged on the tick
        (`_lout_fast`, Step LO, LO-10b). The door
        Sidecars are known by name from the last pass (`_sidecars`): a board
        is never one of the stage's Home Assistant radios anyway."""
        sidecars = self._sidecar_names
        for pid in self._phones:
            if self._states.get(pid) is True:
                continue
            try:
                self._score_fast(pid, now, stage.radios(pid, now), sidecars)
            except Exception as err:  # noqa: BLE001 - the score never stops the tick
                if failed is not None:
                    failed("in_score", err)
                else:
                    self._gate_failed("in_score", err)
        self._lout_fast(now, stage, failed)

    def _lout_fast(self, now: float, stage: Any,
                   failed: Callable[[str, BaseException], None] | None) -> None:
        """L out on the tick (Step LO, LO-10b): every phone's stage values at
        `now` -- each Home Assistant radio's `StageValue`, each board's
        `max3` -- kept for `settings.before_s` (`_ticks`), and handed to the
        L out gate of each open or pending crossing (home phones too: L out
        judges phones that are home), which is then judged (`_run_trial`).
        Reading the stage failing is the phone's own, told as `gates`; a
        gate that fails is dropped, once."""
        crossings = [*self._open.values(), *self._pending.values()]
        # The gates' seed reads `before_s` back, the away radio's learner its
        # own 10 s (`_strongest_before`): kept for whichever is longer.
        keep = max(self.settings.before_s, AWAY_RADIO_BEFORE_S)
        for pid in self._phones:
            try:
                radios = dict(stage.radios(pid, now))
                boards = {board: v.max3 for board, v in stage.boards(pid, now).items()}
            except Exception as err:  # noqa: BLE001 - the feed never stops the tick
                if failed is not None:
                    failed("gates", err)
                else:
                    self._gate_failed("gates", err)
                continue
            ticks = self._ticks.setdefault(pid, deque())
            ticks.append((now, radios, boards))
            while ticks and now - ticks[0][0] > keep:
                ticks.popleft()
            for crossing in crossings:
                if pid not in crossing.latch:
                    continue

                def step(gates: LatchGates) -> None:
                    gates.stage_tick(now, radios, boards)

                for where, gate, trials in _trials(crossing):
                    self._run_trial(crossing, trials, pid, where, gate, step, judge_at=now)

    def _score_fast(self, pid: str, now: float, radios: dict[str, Any],
                    sidecars: set[str]) -> None:
        """The in score on one tick: the radios fed in RS-I's order, every
        radio gone silent, and the flip for a stepping-in phone."""
        score = self.scores[pid]
        gap = score.s.gap_s
        for radio, value in radios.items():
            # A radio past its gap is silent already: the stage keeps its
            # newest stamp while the phone is watched, and fed again it would
            # come back only to be cleared, every tick.
            if radio in sidecars or value.age_s is None or value.age_s > gap:
                continue
            score.heard(now, radio, value.med3s, value.age_s)
        if score.all_silent(now):
            # Ends a judging too: a phone every radio has lost has left --
            # on a walk test someone reached in from outside and walked
            # away, and judging on flipped them home 107 s later (review
            # 2026-10-02 #3, replayed and not taken). The end is recorded (`no_flip`).
            score.clear(now, "silent")
            if self.on_silent is not None:
                self.on_silent(pid)
        # Not home: away, or not yet known (review 2026-10-02 #3).
        verdict = score.judge(now)
        self._log_score(pid)
        if verdict is not None:
            crossing = self._score_crossing.get(pid)
            if crossing is not None:
                self._tell(crossing, pid, GATE_IN_SCORE, "home", dict(verdict))

    def _log_scores(self) -> None:
        for pid in self.scores:
            self._log_score(pid)

    def _log_score(self, pid: str) -> None:
        score = self.scores[pid]
        base = None if score.target is None else score.target["closed"]
        for new in score.take_events():
            fields = {k: v for k, v in new.items()
                      if k not in ("event", "at") and not k.startswith("_")}
            if "at" in new and base is not None:
                fields["at_s"] = _r(new["at"] - base)
            expired = None
            if new["event"] == "no_flip":
                crossing = self._judged_crossing(pid, new)
                gates = None if crossing is None else crossing.latch.get(pid)
                fields["door_crossing_gate"] = None if gates is None else gates.door_crossing_gate
                if (fields.get("gate_end") == "expired" and crossing is not None
                        and fields["door_crossing_gate"] == "passed"):
                    expired = crossing
            self._log("in_score_" + new["event"], phone=self._phones.get(pid, pid), **fields)
            if expired is not None and self.on_in_gate_expired is not None:
                try:
                    self.on_in_gate_expired(pid, expired.door)
                except Exception as err:  # noqa: BLE001 - the presses never stop the score
                    self._gate_failed("in_gate_expired", err)

    def _judged_crossing(self, pid: str, event: dict[str, Any]) -> Crossing | None:
        """The crossing an in gate's end was judging: the one the score was
        last set to judge, if its close is the end's own (`_closed`)."""
        crossing = self._score_judged.get(pid)
        if crossing is None or crossing.closed is None or event.get("_closed") != crossing.closed:
            return None
        return crossing

    def score_view(self, phone_id: str) -> dict[str, Any]:
        score = self.scores.get(phone_id)
        return {"state": "idle"} if score is None else score.view()

    def _run_trial(self, crossing: Crossing, trials: dict[str, LatchGates], pid: str,
                   where: str, gate: str, step: Callable[[LatchGates], None], *,
                   judge_at: float | None = None) -> None:
        """One step of one phone's L out gate: `step`, its let-go changes
        logged, judged at `judge_at` if given. One that fails is dropped --
        once, not every tick -- and never stops another."""
        gates = trials.get(pid)
        if gates is None:
            return
        try:
            step(gates)
            self._log_let_go(crossing, pid, gates, gate)
        except Exception as err:  # noqa: BLE001 - one gate never stops another
            trials.pop(pid, None)
            self._gate_failed(where, err)
            return
        if judge_at is None:
            return
        try:
            self._judge(crossing, pid, gate, gates, judge_at)
        except Exception as err:  # noqa: BLE001 - one gate never stops another
            trials.pop(pid, None)
            self._gate_failed(where, err)

    def _gate_failed(self, where: str, err: BaseException) -> None:
        self._log("crossing_recorder_failed", where=where, error=type(err).__name__)

    def _log_let_go(self, crossing: Crossing, pid: str, gates: LatchGates,
                    gate: str = GATE_L_OUT) -> None:
        """Each inside radio's let-go change, the moment it happens (Step LO,
        LO-18, LO-30): `state` `latched`, `silent` or `cleared`; the radio
        by its Paddock name, `at_s` from the close."""
        for new in gates.take_let_go():
            closed = crossing.closed
            self._log("let_go", gate=gate, door=crossing.door, sidecar=crossing.sidecar,
                      phone=self._phones.get(pid, pid), radio=new["radio"],
                      at_s=None if closed is None else _r(new["at"] - closed),
                      state=new["state"], value=new["value"], peak=new["peak"],
                      below_db=new["below_db"], silent_s=new["silent_s"],
                      source=new["source"], let_go_db=new["let_go_db"],
                      away_radio=new["away_radio"])

    def board(self, phone_id: str, kind: str, value: float | None, now: float,
              board: str | None = None, source: str | None = None) -> None:
        """A board reading of the phone was sent: `kind` is `signal` (the
        board's filtered signal) or `median` (the board's 2 s median, the In
        score's door radio). Sent values, not sampled: a repeat of the same
        value is a reading too, and unavailable is None. `board` is the Sidecar that heard it, from its
        feed; a crossing takes it only on that Sidecar's door (review
        2026-10-01 #6: with two Sidecar doors, the back board's reading latched
        the front door's gate). `source` is the board's own address, which
        decides where the crossing knows its door's."""
        ring = self._board.get(phone_id)
        if ring is None:
            return
        # The In score's door radio takes the board's `median1` at every tell
        # (RS-15, RS-41); its `max3` (`signal`) no longer reaches the score.
        if kind == "median" and phone_id in self.scores and self._states.get(phone_id) is not True:
            try:
                self.scores[phone_id].door(now, value, board, source)
                self._log_score(phone_id)
            except Exception as err:  # noqa: BLE001 - the score never stops a reading
                self._gate_failed("in_score", err)
        key = (board, source)
        ring.append((now, kind, value, key))
        while ring and now - ring[0][0] > RING_S:
            ring.popleft()
        row = (now, kind, value)
        for crossing in self._open.values():
            if not _same_board(crossing, key):
                continue
            crossing.board.setdefault(phone_id, []).append(row)

    # ── The doors ─────────────────────────────────────────────────────────

    def door_changed(self, door: str, is_open: bool, now: float) -> None:
        self._note_door(door, is_open, now)
        if is_open:
            # A reopen ends the crossing, decided or not.
            self._pending.pop(door, None)   # no gate or score judges it again
            if (earlier := self._open.pop(door, None)) is not None:
                self._finish(earlier, now, cut_short="reopened")
            info = self._door_info(door)
            lock, lock_id, sidecar = info[:3]
            # Only a re-open of the door being judged ends its judging
            # (review 2026-10-02 #1: an extra door's opening is no one's
            # crossing at this one).
            for pid, score in self.scores.items():
                score.door_opened(door, now)
                if (judged := self._score_crossing.get(pid)) is not None and judged.door == door:
                    del self._score_crossing[pid]
            self._log_scores()
            crossing = Crossing(door, lock, lock_id, sidecar, now, self._wall(),
                                rows={pid: [row for row in ring if row[0] >= now - BEFORE_S]
                                      for pid, ring in self._ring.items()},
                                states_at_open=dict(self._states),
                                sidecar_source=info[3] if len(info) > 3 else None)
            crossing.board = {pid: [(t, kind, value) for t, kind, value, key in ring
                                    if t >= now - BEFORE_S and _same_board(crossing, key)]
                              for pid, ring in self._board.items()}
            self._open[door] = crossing
            if sidecar is not None:
                for pid in self._phones:
                    # The phase at the open (owner, 2026-10-02): away is
                    # stepping in, judged by the in score only; home is
                    # stepping out, by the out gates only. Not yet known
                    # is judged by both, as before there were phases.
                    stepping_in = crossing.states_at_open.get(pid) is False
                    self._start_trials(crossing, pid, sidecar, now, stepping_in)
                    self._latest[pid] = crossing
                try:
                    self._hold_for(door, crossing, now)
                except Exception as err:  # noqa: BLE001 - a hold never stops a door
                    self._gate_failed("hold", err)
            for rec in self._records.get(lock_id or "", ()):
                self._consider(crossing, rec)
            return
        crossing = self._open.get(door)
        if crossing is not None and crossing.closed is None:
            crossing.closed = now
            crossing.closed_at = self._wall()
            for pid, score in self.scores.items():
                if crossing.sidecar is None:
                    continue        # an extra door's close starts no radio over (#1)
                score.door_closed(now)
                if self._states.get(pid) is not True:
                    # Every crossing of a phone not home is the in score's to
                    # judge from the close (owner, 2026-10-02), on its own
                    # door's board (#9).
                    score.judge_from(crossing.opened, now, crossing.door,
                                     board=(crossing.sidecar, crossing.sidecar_source))
                    # The end of the judging it replaces is logged against
                    # the crossing it was judging (rework #22).
                    self._log_score(pid)
                    self._score_crossing[pid] = crossing
                    self._score_judged[pid] = crossing
            self._log_scores()
            for where, _gate, trials in _trials(crossing):
                for pid, trial in trials.items():
                    try:
                        answer = self._door_answer(crossing, pid, trial, now)
                    except Exception as err:  # noqa: BLE001 - the gate still shuts
                        # No answer: the gate shuts undecided and ends at its
                        # deadline, never left open for good.
                        answer = None
                        self._gate_failed("door_answer", err)
                    try:
                        trial.door_closed(now, answer)
                    except Exception as err:  # noqa: BLE001 - one gate never stops another
                        self._gate_failed(where, err)
            for rec in self._records.get(crossing.lock_id or "", ()):
                self._consider(crossing, rec)

    def _door_answer(self, crossing: Crossing, pid: str, gates: LatchGates,
                     now: float) -> dict[str, Any] | None:
        """The door crossing gate's answer at the close (rework #21): the
        at-door tracker's test over the crossing's own board readings of the
        phone, from `before_s` before the opening to the close, against the
        best handed in at the opening less D in force. None for a door with
        no Sidecar."""
        if crossing.sidecar is None:
            return None
        return paddock_at_door.test(_signal_rows(crossing, pid),
                                    gates.opened - gates.s.before_s, now, gates.door_best,
                                    door_best_db_in_force(gates.tuning))

    def _start_trials(self, crossing: Crossing, pid: str, sidecar: str, now: float,
                      stepping_in: bool = False) -> None:
        """The L out gate for one phone, seeded with what came before the
        open: the stage's ticks of the last `settings.before_s` (`_ticks`:
        the crossing gate, the let-go rule's radios and peaks). The phone's
        learned door best and its Learned Away Radio are read here, once
        (RA-13, RA-34): either lookup failing is logged and that value is
        None. Never stops the others: a failure is logged and that phone has
        no such gate this crossing.

        The other Sidecar doors' board names are handed to each gate, fixed
        at the opening like its own Sidecar, so that a scanner carrying one
        is left out of the inside radios."""
        try:
            other_boards = [d.name for d in self.sidecar_doors()
                            if d.name is not None and not _is_own_door(crossing, d)]
        except Exception as err:  # noqa: BLE001 - one door lookup never stops a gate
            other_boards = []
            self._gate_failed("other_doors", err)
        best = away = None
        if self.door_best_of is not None:
            try:
                best = self.door_best_of(pid, crossing.sidecar_source)
            except Exception as err:  # noqa: BLE001 - no best: the crossing gate fails (RA-12)
                best = None
                self._gate_failed("door_best", err)
        if self.away_radio is not None:
            try:
                away = self.away_radio.radio_of(pid)
            except Exception as err:  # noqa: BLE001 - no learned radio: every radio keeps X
                away = None
                self._gate_failed("away_radio", err)
        try:
            gates = LatchGates(self.settings, sidecar, now,
                               stepping_in=stepping_in, other_boards=other_boards,
                               tuning=self.tuning, door_best=best, away_radio=away)
            for t, radios, boards in self._ticks.get(pid, ()):
                if t >= now - self.settings.before_s:
                    gates.stage_tick(t, radios, boards)
            gates.take_let_go()         # nothing is let go before a close
            crossing.latch[pid] = gates
        except Exception as err:  # noqa: BLE001 - one gate never stops another
            self._gate_failed("latch", err)

    # ── The gate as it stands ─────────────────────────────────────────────

    def view(self, phone_id: str, gate: str = GATE_L_OUT) -> dict[str, Any]:
        """The phone's newest crossing and one gate as it stands, for the
        development Stepping in page (owner, 2026-09-30; a gate each since
        2026-10-01).
        `gate` is `GATE_L_OUT` (P out's own view went on 2026-10-03).

        `crossing` is `none` (no Sidecar-door crossing since the start, or
        this gate failed to start), `door_open`, `judging` (shut, the gate
        being judged, a failed crossing gate's to its deadline too), `away`
        (the verdict), `sub_gate_failed` (the crossing gate failed and the
        deadline came with no away, RA-22), or `no_verdict` (an `undecided`
        end, its reason in `undecided`; or the door stood open until the
        record was written: `ended_open`). A finished crossing stays in view
        until the next door opening, its gate frozen where it stood."""
        crossing = self._latest.get(phone_id)
        if crossing is None:
            return {"crossing": "none"}
        gates = {GATE_L_OUT: crossing.latch}[gate].get(phone_id)
        if gates is None:
            return {"crossing": "none"}
        if gates.verdict is not None:
            state = "away"
        elif gates.stepping_in:
            state = "stepping_in"       # away at the open: the in score's
        elif gates.superseded is not None:
            state = "superseded"        # the phone crossed another door
        elif gates.failed is not None:
            state = "sub_gate_failed"   # the crossing gate failed: not at the door (RA-22)
        elif gates.undecided is not None or crossing.ended_open:
            # A door held open past the record is never judged, and its close
            # never reaches it (review 2026-09-30): not "door open" for good.
            state = "no_verdict"
        elif crossing.closed is None:
            state = "door_open"
        else:
            state = "judging"
        extra: dict[str, Any] = {}
        if gate == GATE_L_OUT:
            extra["latch_settings"] = latch_settings_record(self.tuning)
        now = gates.gates_now()
        if gates.at_door is None and crossing.sidecar is not None and crossing.closed is None:
            # The door still open: the crossing gate's peak so far (rework #21).
            now["door_peak"] = live_door_peak(
                crossing, gates, phone_id, self._now if self._now is not None else crossing.opened)
        return {**self._crossing_fields(crossing), "crossing": state,
                "decides": gate == DECIDES_AWAY,
                **extra, **now}

    def _crossing_fields(self, crossing: Crossing) -> dict[str, Any]:
        return {
            "door": crossing.door,
            "sidecar": crossing.sidecar,
            "opened_at": crossing.opened_at.isoformat(timespec="seconds"),
            "closed_at": None if crossing.closed_at is None
            else crossing.closed_at.isoformat(timespec="seconds"),
            "open_s": None if crossing.closed is None else _r(crossing.closed - crossing.opened),
            "ended_open": crossing.ended_open,
            "settings": gate_settings_record(self.settings, self.tuning),
        }

    # ── The lock's log ────────────────────────────────────────────────────

    def activity(self, lock_id: str, record: dict[str, Any]) -> None:
        """A record the lock's link decoded, already reduced to what may be
        written: `event_id`, `open_type`, `when_utc`, `pulled_at`, `user`,
        `method`, `ours`, `moves_bolt`, `unlocks`. Only a bolt-moving record
        can be an opening's hint."""
        if not record.get("moves_bolt"):
            return
        kept = self._records.setdefault(lock_id, deque(maxlen=RECORDS_KEPT))
        kept.append(dict(record))
        for crossing in self._open.values():
            if crossing.lock_id == lock_id:
                self._consider(crossing, record)

    def _consider(self, crossing: Crossing, rec: dict[str, Any]) -> None:
        """The newest bolt-moving record stamped from `HINT_BEFORE_S` before
        the open to `HINT_AFTER_CLOSE_S` after the close is the hint, except
        that an unlock always beats a lock: the lock right after the close is
        the newest record of most crossings, and it says nothing about who
        opened the door (the house, 2026-09-28: "locked by keypad" stood in
        for a thumbturn unlock). A record with no lock stamp counts if it was
        read inside the record."""
        when = _parse(rec.get("when_utc"))
        end = crossing.closed_at          # None while the door stands open
        if when is not None:
            if (crossing.opened_at - when).total_seconds() > HINT_BEFORE_S:
                return
            if end is not None and (when - end).total_seconds() > HINT_AFTER_CLOSE_S:
                return
        else:
            pulled = _parse(rec.get("pulled_at"))
            if pulled is None or pulled < crossing.opened_at:
                return
        current = crossing.hint
        if current is not None:
            if current.get("unlocks") and not rec.get("unlocks"):
                return
            was = _parse(current.get("when_utc"))
            if (was is not None and when is not None and when < was
                    and bool(current.get("unlocks")) == bool(rec.get("unlocks"))):
                return
        hint = dict(rec)
        hint.pop("moves_bolt", None)
        hint["before_open_s"] = (None if when is None
                                 else _r((crossing.opened_at - when).total_seconds()))
        crossing.hint = hint

    # ── The Paddock's own decisions ───────────────────────────────────────

    def state_changed(self, phone_id: str, home: bool | None, now: float) -> None:
        was = self._states.get(phone_id)
        self._states[phone_id] = home
        if home is False and was is not False and phone_id in self.scores:
            # A new stepping-in: a new score (owner, 2026-10-02).
            self.scores[phone_id].clear(now, "stepping_in")
            self._score_crossing.pop(phone_id, None)
            self._log_score(phone_id)
        key = "home_at_s" if home else "away_at_s"
        for crossing in self._open.values():
            crossing.transitions.setdefault(phone_id, {}).setdefault(
                key, _r(now - crossing.opened))
        if home is False and was is not False and self.away_radio is not None:
            try:
                self.away_radio.note(phone_id, self._phones.get(phone_id),
                                     self._strongest_before(phone_id, now), self._wall())
            except Exception as err:  # noqa: BLE001 - never stops the state change
                self._gate_failed("away_radio", err)

    def _strongest_before(self, phone_id: str, now: float) -> dict[str, float]:
        """Every Home Assistant radio's highest stage `max3` over the last
        `AWAY_RADIO_BEFORE_S` of the phone's ticks (`_ticks`), in the stage's
        radio order (RA-31). The Sidecars are boards there, never radios, so
        they are left out; so is a scanner that carries a board's name, as
        the out gate leaves it out of its inside radios (LO-10c), or the
        phone would learn a name the gate never looks for: the tick's boards
        and every door Sidecar's name (`_sidecar_names`, as the gate's own
        and other doors' boards are named), whether or not that board has
        heard this phone. Empty when nothing was read (the silence away)."""
        top: dict[str, float] = {}
        sidecars = self._sidecar_names
        for t, radios, boards in self._ticks.get(phone_id, ()):
            if t < now - AWAY_RADIO_BEFORE_S or t > now:
                continue
            for radio, v in radios.items():
                if radio in boards or radio in sidecars:
                    continue
                if v.max3 is not None and (radio not in top or v.max3 > top[radio]):
                    top[radio] = v.max3
        return top

    # ── Ending ────────────────────────────────────────────────────────────

    def stop(self, now: float | None = None) -> None:
        """Unloading: every open record is written as it stands."""
        now = self._now if now is None else now
        self._pending.clear()
        self._held.clear()
        for door in list(self._open):
            crossing = self._open.pop(door)
            self._finish(crossing, now if now is not None else crossing.opened,
                         cut_short="stopped", still_open=crossing.closed is None)

    def _finish(self, c: Crossing, now: float, *, still_open: bool = False,
                cut_short: str | None = None) -> None:
        start = c.opened - BEFORE_S
        end = min(now, c.ends())
        after_from = c.opened if c.closed is None else c.closed
        phones: dict[str, Any] = {}
        peaks: dict[str, int] = {}
        for pid, name in self._phones.items():
            rows = [(t, r) for t, r in c.rows.get(pid, ()) if start <= t <= end]
            radios = sorted(set().union(*[set(r) for _, r in rows]) if rows else set())
            if c.sidecar is not None and c.sidecar not in radios:
                radios.append(c.sidecar)
            series = {radio: [[_r(t - c.opened), r[radio][0] if radio in r else None]
                              for t, r in rows] for radio in radios}
            counts = {radio: [sum(1 for t, r in rows if r.get(radio, (None,))[0] is not None
                                  and c.opened - BEFORE_S <= t < c.opened),
                              sum(1 for t, r in rows if r.get(radio, (None,))[0] is not None
                                  and after_from <= t < after_from + AFTER_S)]
                      for radio in radios}
            sidecar = None
            if c.sidecar is not None:
                sidecar = self._sidecar(c, rows, after_from)
                if sidecar["peak"] is not None:
                    peaks[name] = sidecar["peak"]
            board = None
            if c.board.get(pid):
                board = {}
                for t, kind, value in c.board[pid]:
                    if start <= t <= end:
                        board.setdefault(kind, []).append([_r(t - c.opened), value])
            trials: dict[str, Any] = {}
            for key, found in (("latch", c.latch.get(pid)),):
                try:
                    trials[key] = None if found is None else found.summary()
                except Exception as err:  # noqa: BLE001 - the record is written regardless
                    trials[key] = None
                    self._gate_failed(key, err)
            phones[name] = {
                "state_at_open": _state(c.states_at_open.get(pid)),
                "state_at_end": _state(self._states.get(pid)),
                "today_rule": c.transitions.get(pid) or {},
                **trials,
                "sidecar": sidecar,
                "board": board,
                "counts": counts,
                "radios": series,
            }
        rank = [name for name, _ in sorted(peaks.items(), key=lambda kv: -kv[1])]
        # Every phone had the gates on a Sidecar door (P out's own were the
        # sign of that until 2026-10-03).
        on_sidecar = c.sidecar is not None and bool(self._phones)
        fields: dict[str, Any] = {
            "door": c.door, "lock": c.lock, "sidecar": c.sidecar,
            "opened_at": c.opened_at.isoformat(timespec="seconds"),
            "closed_at": None if c.closed_at is None else c.closed_at.isoformat(timespec="seconds"),
            "open_s": None if c.closed is None else _r(c.closed - c.opened),
            "log_hint": c.hint,
            "phones": phones, "rank": rank,
            "gate_settings": gate_settings_record(self.settings, self.tuning) if on_sidecar else None,
            "latch_settings": latch_settings_record(self.tuning) if c.latch else None,
            "crossing_gate": DECIDES_AWAY if on_sidecar else None,
            "score_settings": (settings_record(InScoreSettings(), self.tuning)
                               if on_sidecar else None),
            "before_s": BEFORE_S, "after_s": AFTER_S,
        }
        if cut_short:
            fields["cut_short"] = cut_short
        if still_open:
            fields["still_open"] = True
        self._log("crossing", **fields)

    def _sidecar(self, c: Crossing, rows: list, after_from: float) -> dict[str, Any]:
        name = c.sidecar
        series = [[_r(t - c.opened), r[name][0] if name in r else None,
                   _r(r[name][2]) if name in r else None] for t, r in rows]
        heard = [(t, r[name][0]) for t, r in rows if r.get(name, (None,))[0] is not None]
        peak_lo, peak_hi = c.opened - PEAK_BEFORE_S, after_from + PEAK_AFTER_CLOSE_S
        in_window = [(t, v) for t, v in heard if peak_lo <= t <= peak_hi]
        peak = max(in_window, key=lambda tv: tv[1]) if in_window else None
        at_open = _last_at(heard, c.opened)
        at_close = None if c.closed is None else _last_at(heard, c.closed)
        lost = None
        if c.closed is not None:
            for t, r in rows:
                if t < c.closed or name not in r:
                    continue
                age = r[name][2]
                if age is not None and age >= LOST_S:
                    lost = _r(t - c.closed)
                    break
        return {
            "peak": None if peak is None else peak[1],
            "peak_at_s": None if peak is None else _r(peak[0] - c.opened),
            "at_open": None if at_open is None else at_open[1],
            "at_open_age_s": None if at_open is None else _r(c.opened - at_open[0]),
            "at_close": None if at_close is None else at_close[1],
            "lost_after_s": lost,
            "series": series,
        }


def live_door_peak(crossing: Crossing, gates: LatchGates, pid: str, now: float) -> float | None:
    """The door crossing gate's peak so far while the door stands open: the
    loudest of the crossing's own board readings of the phone, from the
    gate's `before_s` before the opening to `now` -- the readings the close
    decides on (rework #21). For `view` and the Stepping out page.
    Read only."""
    return _r(paddock_at_door.loudest(_signal_rows(crossing, pid),
                                      gates.opened - gates.s.before_s, now))


def _signal_rows(crossing: Crossing, pid: str) -> list[tuple[float, float | None]]:
    """The crossing's own board's signal readings of the phone, as sent:
    `(time, value)`, a blank as None."""
    return [(t, value) for t, kind, value in crossing.board.get(pid, ()) if kind == "signal"]


def _last_at(heard: list[tuple[float, int]], when: float) -> tuple[float, int] | None:
    """The newest reading at or before `when`."""
    found = None
    for t, v in heard:
        if t > when:
            break
        found = (t, v)
    return found


def _state(home: bool | None) -> str | None:
    return None if home is None else ("home" if home else "not_home")
