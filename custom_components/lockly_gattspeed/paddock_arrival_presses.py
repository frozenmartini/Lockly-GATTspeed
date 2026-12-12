"""The arrival presses behind each phone's **Auto Unlock** switch (owner,
2026-10-02; real since 2026-10-03; both under Auto Unlock since 2026-10-09).
Worked out in every install with a Sidecar door.

They began on 2026-10-02 as test buttons on each phone's card that sent
nothing, to time an arrival against the door. They became real on 2026-10-03
and the buttons were taken out (owner); every "dummy" name went the same
evening (owner: "remove all dummy"). Their records in the logs file are
`arrival_connect_pressed`, `arrival_unlock_pressed`,
`arrival_unlock_door_opened` and `arrival_presses_rearmed`; logs files from
before 2026-10-03 evening carry them as `dummy_connect_pressed`,
`dummy_unlock_pressed`, `dummy_unlock_door_opened` and `dummy_unlock_rearmed`.

- **The connect press** (Step B, owner 2026-11-10) is decided by two gates
  on the door Sidecar's *Max RSSI* (`max3`), judged by the Sidecar alone at
  each tick, for a phone that is away and has a learned door best at that
  board: no best, no connect press (RB-11). The line is the best less
  `connect_best_db` (25 dB) and the level the line plus `rise_db` (6 dB).
  Gate v1 opens on a reading under the line and fires once the readings
  have stayed at or above the level for `rise_hold_s` (1 s); nothing read
  before the run is looked at (Step C, RC-40, owner 2026-11-16). Gate v2
  opens on three seconds above the line after the board's blank and fires
  once the readings stay above its opening reading as long. Each
  gate stays open 5 minutes; the first to fire is the press. The rule and
  its series are `paddock_connect_gates`; every number is the phone's own
  best less a number, never a level.
- **The unlock press** comes when the phone's *Max RSSI* there (the feed's
  `max3`, the second-strongest raw advert of the last 3 s) is still
  climbing and has reached the phone's **learned door best** at that board
  less 15 dB (Step AP, owner 2026-11-01): the best is how loud this phone
  read at this board as it came in through the door, the median of its
  last arrivals (`paddock_door_best`). A phone with no learned best at a
  board has no unlock press there: no best, no press, and no "would press"
  record either. It is a difference from the phone's own readings, never a
  fixed level. The board's blank starts the climb over.
  **Behind the connect press (Step C, owner 2026-11-16: "Unlock press
  should be gated directly to connect press").** On a stepping-in the
  unlock press is judged only once this arming's connect press has
  passed, at that tick or after; the rule met before then is dropped, not
  queued (`arrival_unlock_dropped`, once per run), and a board with no
  learned door best never presses (no best, no Auto Unlock, RC-14).
- **The door opening after the unlock press** is logged with the seconds
  from the press, so the press can be timed against the door. An arrival's
  opening -- the phone stepping in, its door's own board hearing it -- also
  teaches the door best: the strongest Max RSSI that board read within 5 s
  either side of it.

The connect press presses **once per stepping-in** (owner, 2026-10-02):
armed when the phone starts stepping in (the away verdict), spent by the
press, and armed again once no radio -- the door Sidecars and Home
Assistant's radios alike -- has heard the phone for 30 s, counted from the
away verdict (Step AP, owner 2026-11-01 and 2026-11-02: a connect press by
accident on the way out is harmless, the link lets go of it; a walk to the
door and back with the phone heard all the way arms nothing).

**One unlock per connect press (Step C, owner 2026-11-16: "Q1 yes per
connect press").** Once a stepping-in unlock press has ended with the
unlock done, or found the bolt already unlocked, the connect press's pass
is used: no more unlock press until the 30 s silence and a new connect
press. Any other ending leaves the pass, and the press may come again. An
unlock no longer spends a board (owner 2026-11-16: "It only spent when
door open from now"): a board's unlock is ended only by its door opening
while it hears the phone, or by its press with the switch off (written once,
nothing sent). That
silence gives back the connect press and every board's unlock, nothing
kept. Every number in these rules is adjustable in development
(`paddock_press_tuning`); without the overlay every install runs the
defaults named below.

**Per door board (owner, 2026-10-05).** The unlock arm is kept per door
board, not per phone: stepping in arms every board, and what ends one
board's leaves another door's to it. `armed` still reads "armed
everywhere", for the records; `armed_at(board)` is the board's own. The
connect arm and its pass stay one per phone: the connect press only holds
a link. Each press record says which way it came, `via`: always
`stepping_in`.

**The door opening ends the unlock arm (2026-10-05, the evening walk; since
Step C, 2026-11-16, the one thing at a door that does).**
A phone still away when its door opens -- someone else's press, a key, a
fingerprint -- came in without pressing, and its arm used to outlive the
opening until the In score marked it home: with the auto-lock at 0 the door
was locked at the close and the arm unlocked it with the phone inside. Now
an opening of a door whose Sidecar is hearing the phone (its newest Max RSSI
there not a blank) ends the phone's unlock arm at that door's boards,
written as `arrival_unlock_disarmed` (`reason: door_opened`). It arms again
at the next stepping-in, or at the 30 s silence with no radio hearing the
phone. A door whose board does not feed these presses -- a lockless door's
-- never ends the arm,
and nor does an opening while no board on that door hears the phone (a
housemate going out while the phone is far away). The cost: someone opening
the door for a phone that its board already hears ends that phone's Auto
Unlock for this stepping-in. The connect press is left as it is.

**Only through an admitted board (Step G, 2026-10-13).** A lock-door board's
readings reach these presses only while the Paddock's Auto Unlock controller
(`paddock_auto_unlock`) admits that board: the development overlay usable,
the board online with every action, a proper role and firmware said on the
connection it has now (`auto_unlock_guard.auto_unlock_reason`, the one
predicate). A board that loses its admission has its signal history here
forgotten (`forget_board`); its readings then count only as another board's
Max RSSI, which can hold a press back. The spent presses and the arms stay.
The dispatch of a press (`paddock_lock_follow._act_at_door`) is judged
again by the same predicate before the lock's link is asked, and names the
board to it.
The phone's switch and press events exist only while some board is
admitted; the switch's choice lives here (`auto_unlock`) and survives their
removal.

Both presses act with the phone's **Auto Unlock** switch on, off until turned
on: the connect press is Auto Unlock's first step and holds the door lock's
link (`link.async_auto_unlock_connect`), and the unlock press, which waits
for it whatever the switch says, sends one unlock (`link.async_auto_unlock`).
There is no Auto GATTspeed of its own (owner, 2026-10-09, plan § 4: "It is
part of Auto Unlock chain"); its switch is gone.

Each press also fires an **event entity** on the phone's card, *Auto Unlock
connect press* and *Auto Unlock press* (owner, 2026-10-03: "something I can
use as automation trigger ... as notifications"): event type `triggered`
with the switch on, `switch_off` with it off, and the press's details as
attributes. `triggered` means the action was handed to the lock; the link's
own checks (door shut, bolt locked) may still stop an unlock, and its result
is the lock's Logbook row, not this event.

**Each door judged alone (owner, 2026-11-09: "Remove the sidecar has been
loudest as the condition. Only judge on itself.").** The unlock press reads
only its own door Sidecar's Max RSSI: no other radio, Home Assistant's or
another door board's, holds it back. The loudest-radio hold that did
(2026-10-05 to 2026-11-09) is gone, and with it `arrival_unlock_withheld`.
Another board's reading still counts as a hearing of the phone for the 30 s
silence (`other_board`). The connect press was never gated.

A door Sidecar that serves no lock has no press: its readings reach the real
presses as another board's (Step RS, RS-68: the shadow presses that watched
such a door went, owner 2026-11-07).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable, Mapping

from homeassistant.components.event import EventEntity
from homeassistant.components.switch import SwitchEntity
from homeassistant.helpers.restore_state import RestoreEntity

from .paddock import STEPPING_IN, STEPPING_OUT, Phone, place
from .paddock_connect_gates import NUMBER_KEYS as _GATE_NUMBER_KEYS, ConnectGates, is_number
from .paddock_door_best import DOOR_BEST_WINDOW_S
from .paddock_press_tuning import number_in_force
from .paddock_readings import (VOTE_SLOPE_DB_S, RunningSeries, is_rising, recent_points,
                               rounded, windowed_trend)
from .paddock_door_window import DOOR_LINE_DB, DoorWindow
from .paddock_slow_line import (OUT_DEADLINE_S, STOP_DEADLINE, STOP_HOME, STOP_SILENCE,
                                STOP_UNLOCK_PRESS, SlowLine)

# Every number a rule below reads is read through `ArrivalPresses._t(key)`
# (Step AP, AP-36): the development tuning's value when one is set, else the
# default. The default is written once, in `paddock_press_tuning.KEYS`, with
# what each number does; the constants here are the fixed ones, with no
# tuning row.

CLIMB_KEEP_S = 120.0
"""The lowest the climb is measured from (written in the records) is of at
most this long."""
PRESS_SLOPE_DB_S = VOTE_SLOPE_DB_S
"""The Auto Unlock press (`press_best_db` over `press_window_s`) also needs
the board still rising at least this many dB a second (the least-squares
slope over the window)."""
SLOW_MIN_S = 5.0
"""The slow line (`slow_silence_s`) is rising only once its points span at
least this long from the anchor (RC-31), at least three of them. A fixed
number: it has no tuning row."""
PRESS_MIN_SPAN_FRAC = 0.5
"""The presses' window (Step RS, RS-62): its points must span at least this
share of `press_window_s` -- half, deliberately not the In score vote's three
quarters (`paddock_readings.VOTE_MIN_SPAN_FRAC`; planning reader E § 7: the
replay's presses took half)."""

REARM_SILENCE = "silence"
REARM_IN_GATE_EXPIRED = "in_gate_expired"
"""Why the presses were armed again (`rearm`, rework #22): the
`rearm_silence_s` silence, or an in gate expired after a door crossing gate
pass."""

TICK_FAILED_EVERY_S = 60.0
"""A part of the presses that fails on the tick (the connect press, the
climb) is written at most this often per part (Step RS, RS-23): the tick
runs ten times a second."""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _seconds(later: datetime, earlier: datetime | None) -> float | None:
    """Seconds from `earlier` to `later` to a tenth; None with no `earlier`."""
    return None if earlier is None else round((later - earlier).total_seconds(), 1)


class _Climb(RunningSeries):
    """A board's climb: (t, Max RSSI) per tick, oldest first, one value per
    tick time (Step RS, RS-20), with its lowest kept as it goes -- a running
    minimum over what is kept, never a `min()` over the climb at each tick
    (RS-22): `paddock_readings.RunningSeries`. A list, so the page and the
    learner read it as before."""

    __slots__ = ()


_NO_LINE = SlowLine()
"""A board with no slow line yet is judged as a line with no anchor: not
rising (RC-31), or off when the line is off. Only ever judged, never fed."""


def _slow_fields(slow: Mapping[str, Any] | None) -> dict[str, Any]:
    """For an unlock press record (Step C, RC-36): the slow line as the press
    was judged on it -- `slow_slope` (dB/s, 2 places), `slow_anchor`
    (`door_closed`, `heard_again`, null with no anchor yet, or `off`) and
    `slow_span_s`. All null when no slow line was handed in; slope and span
    null while the line is off."""
    if slow is None:
        return {"slow_slope": None, "slow_anchor": None, "slow_span_s": None}
    off = bool(slow.get("off"))
    return {"slow_slope": None if off else rounded(slow.get("slope"), 2),
            "slow_anchor": slow.get("anchor"),
            "slow_span_s": None if off else rounded(slow.get("span_s"))}


def _rule_fields(rule: dict[str, Any] | None) -> dict[str, Any]:
    """For an unlock press record (AP-30): the rule that met -- `door_best`,
    the only one -- the learned `best` it used and its `line`; and the window
    its median was taken over (Step RS, RS-90): `window_s` (W in force),
    `points` and `span_s` (null when the rule carries none)."""
    rule = rule or {}
    return {"rule": rule.get("rule", "door_best"), "best": rounded(rule.get("best")),
            "line": rounded(rule.get("line")),
            "window_s": rule.get("window_s"), "points": rule.get("points"),
            "span_s": rounded(rule.get("span_s"))}


MARGIN_KEYS = {"unlock": "press_best_db", "connect": "connect_best_db"}
"""The margins under a learned best, by the name the Stepping in page shows
them: the unlock press's, then the connect press's (Step LO, LO-50), as
tuning keys."""


def best_margins(tuning: Any) -> dict[str, Any]:
    """Each rule's margin under a learned best, as in force in `tuning` (a
    `PressTuning`, None for the defaults): `MARGIN_KEYS`' names, the numbers.
    Read only; for the page's lines."""
    return {name: number_in_force(tuning, key) for name, key in MARGIN_KEYS.items()}


class ArrivalPresses:
    """One phone's arrival presses: their state, behind its Auto Unlock
    switch."""

    act: Callable[[str, str], None] | None = None
    """`(action, board)`, action `connect` or `unlock`: the Paddock's way to
    the door's lock. Called only for a press by signal with its switch on.
    An unlock's result comes back through `unlock_done` (the Paddock wires
    it in `_act_at_door`): an unlock done, or a bolt found unlocked, uses
    the connect press's pass; no result spends a board (Step C, RC-21)."""
    door_best: Any = None
    """The Paddock's `DoorBestLearner` (Step AP, AP-14), set at setup: the
    phone's learned best at each door board, and where an arrival's best is
    noted. None (a bare test, no Sidecar door): no best, nothing learned."""
    tuning: Any = None
    """The Paddock's `PressTuning` (Step AP, AP-36), set at setup: every
    number the rules read, through `_t`. None: the defaults."""

    def __init__(self, phone: Phone, logs: Callable[..., None],
                 now: Callable[[], datetime] = _utcnow) -> None:
        self.phone = phone
        self._logs = logs
        self._now = now
        self._unlock_trip = False
        """The Auto Unlock may press by signal on this trip: set when
        stepping in starts. Each board's is its own (`unlock_spent`)."""
        self.unlock_spent: set[str] = set()
        """The boards whose unlock press is ended until the 30 s silence or
        the next stepping-in: by their door opening while they heard the
        phone, or by their press with the switch off. An unlock no longer ends it (Step C, RC-21,
        owner 2026-11-16: "It only spent when door open from now"); the
        connect press's pass does that (`pass_used`)."""
        self.spent_why: dict[str, str] = {}
        """Why each board in `unlock_spent` is spent (Step AP, AP-34; Step
        C, RC-25): `door_opened` or `pressed` (its press with the switch off:
        written once, nothing sent). The 30 s silence gives back every
        one."""
        self._heard_at: float | None = None
        """The newest time, on the radios' clock, any radio heard the phone:
        a door board's Max RSSI with a value, another board's, or a Home
        Assistant radio's copy new this pass (Step AP, AP-32)."""
        self._board_heard: dict[str, float] = {}
        """Per board slot at the tick (by source or name), its `heard_at` as
        last seen, so each hearing a Sidecar's stage slot carries is counted
        once (RS-65) -- a Sidecar on no door included, whose tells reach no
        `reading` and no `other_board`."""
        self._silence_armed = False
        """The current silence has armed the presses once already; the next
        hearing clears it."""
        self._learning: dict[str, dict[str, Any]] = {}
        """Per board: an arrival's door opening still being learned from
        (Step AP, AP-10) -- `opened` on the radios' clock and the strongest
        Max RSSI so far within `DOOR_BEST_WINDOW_S` of it, `best`."""
        self._pressing: dict[str, str] = {}
        """The boards whose unlock press is dispatched and whose attempts
        are still running, by the `via` it pressed on. Not pressed again until `unlock_done`; the
        result uses the pass then if the unlock happened or the bolt was
        found unlocked (RC-20)."""
        self.connect_armed = False
        """The same for GATTspeed connect."""
        self.connect_passed = False
        """This arming's connect press has passed (Step C, RC-10, RC-12; owner
        2026-11-16: "Unlock press should be gated directly to connect
        press"): set where a gate's `fired` is taken as the press, whatever
        the Auto Unlock switch says, and nowhere else (a hand call of
        `connected` sets nothing). Cleared at every change of phase and at
        the silence's re-arm, and when the pass is used. Passed means
        `connect_armed` is False. The stepping-in unlock press is judged
        only while it is set."""
        self.connect_passed_at: float | None = None
        """When the connect press passed, on the radios' clock (the tick)."""
        self.pass_used: str | None = None
        """The pass is used (Step C, RC-20; owner 2026-11-16: "Q1 yes per
        connect press"): `unlocked` (the unlock happened) or `not_locked`
        (the press found the bolt already unlocked), else None. While it is
        set the stepping-in unlock press presses nothing and writes
        nothing, until the silence's re-arm and a new connect press."""
        self._dropped: dict[str, str] = {}
        """Per board: the `why` of the dropped run being written (RC-15):
        the press's own rule met at each tick in a row and the press not
        made for that `why`. One `arrival_unlock_dropped` per run."""
        self.on = False
        """Pressed, and the door not opened since."""
        self.pressed_at: datetime | None = None
        self.press: dict[str, Any] = {}
        """The newest Auto Unlock press: `by`, and for a signal press `board`
        and `signal`."""
        self.cycle_connect_at: datetime | None = None
        """This stepping-in's connect press, to time the rest against."""
        self._climb: dict[str, list[tuple[float, float]]] = {}
        """Per board: (t, Max RSSI) at each tick (Step RS, RS-20; at each of
        the board's readings until then) since the board started hearing
        the phone, or since the phase last changed, the last `CLIMB_KEEP_S`;
        a blank starts it over. A `_Climb`: a list, oldest first, with its
        running `lowest`."""
        self._gates: dict[str, ConnectGates] = {}
        """Per board: the connect press's two gates and the board's series
        of Max RSSI they look back on (Step B, RB-31), made at the board's
        first tick here, kept across phases and re-arms (only their gates
        are reset) and dropped with the board (`forget_board`)."""
        self._slow: dict[str, SlowLine] = {}
        """Per board: the unlock press's slow line (Step C, RC-30 to RC-34;
        `paddock_slow_line`), made at the board's first tick as ours, before
        its first hearing is taken, so that hearing is an away phone's first
        anchor when it is the board's first ever (else it is told the board's
        last hearing, `_slow_heard`, `_board_heard`: RC-90); told each
        hearing, the bolt's unlock, the door's opening and its close
        (`door_unlocked`, `door_opened`, `door_closed`); fed the
        board's Max RSSI at each tick with a number, home or away. The
        object is kept across phases and re-arms and dropped only with the
        board (`forget_board`, RC-34); the line in it stops at the silence,
        at the out gate's deadline, at a home verdict and when its unlock
        press is finished (`_slow_stop`)."""
        self._slow_heard: dict[str, float] = {}
        """Per board forgotten (`forget_board`), its last hearing then: the
        hearing before the next for the line made after it, so a Sidecar
        that reconnects starts no line without more than `slow_silence_s`
        unheard (review 2026-11-17 #1; owner: "take your recommendations")."""
        self._door_window: dict[str, DoorWindow] = {}
        """Per board, made and dropped with its slow line: was the phone at
        the door while it stood open (`paddock_door_window`; owner,
        2026-11-16)? Fed the board's Max RSSI at each tick with a number,
        told the bolt's unlock and the door's opening, asked at the close."""
        self.crossing_numbers: Callable[[], Mapping[str, Any]] | None = None
        """The Paddock's: the crossing gate's two numbers in force,
        `door_best_db` (the line under the learned door best) and
        `deadline_s` (the out gate's deadline). None, or a number missing:
        the gate's defaults (`paddock_slow_line`)."""
        self._window: dict[str, tuple[Any, dict[str, Any]]] = {}
        """Per board: the climb it was judged on and the window as the
        unlock press judged it at the last tick (`window_view`)."""
        self._tick_at: float | None = None
        """The newest tick's time, on the radios' clock: `unlock_gate_view`'s
        `now` when none is given."""
        self._failed_at: dict[str, float] = {}
        """Per part of the tick: when its last failure was written."""
        self._auto_unlock = False
        self.auto_unlock_known = False
        """Whether `auto_unlock` has been set in this process: by the switch's
        first restore, by a turn of it, or by whoever builds these presses.
        The switch restores from Home Assistant only while this is False, so
        a switch removed and added again (Step G: its board lost and back)
        keeps the person's choice as it stands here, never resets it."""
        self.listeners: list[Callable[[str, bool, dict[str, Any]], None]] = []
        """`(action, switch_on, detail)` after each press by signal: the
        phone's event entities."""
        self.door_of: Callable[[str], str | None] | None = None
        """`board -> the Sidecar door it is on`, or None: which door a board
        hears the phone at, for teaching the door best. None here: no board
        has a door."""
        self._hearing: set[str] = set()
        """The boards feeding this object whose newest Max RSSI of the phone
        is a value, not a blank: the boards hearing it now. Kept across
        phases, as the boards' hearing is (`door_opened`)."""

    @property
    def auto_unlock(self) -> bool:
        """Auto Unlock's switch, the person's preference: a connect press by
        signal holds the door lock's link, and an unlock press sends one
        unlock. Kept here, not on the switch entity, so the switch can come
        and go with its board (Step G) and the choice stays."""
        return self._auto_unlock

    @auto_unlock.setter
    def auto_unlock(self, on: bool) -> None:
        self._auto_unlock = bool(on)
        self.auto_unlock_known = True

    def forget_board(self, board: str) -> None:
        """Forget one board's signal history (Step G): its climb, its connect
        gates with their series (Step B), its hearing, its
        Max RSSI as another board's, and its slow line with its door window.
        For a board that lost its admission, and for one admitted anew, so
        nothing read before counts after -- but its last hearing, which the
        line made after it starts from (`_slow_heard`, RC-90): no line
        without more than `slow_silence_s` unheard. The arms, the spent
        presses and every other board's evidence stay."""
        self._climb.pop(board, None)
        self._gates.pop(board, None)
        line = self._slow.pop(board, None)  # its slow line (RC-34: only here), not its last hearing
        self._door_window.pop(board, None)  # ...and its door window
        # The newest of the slot's hearing, one kept by an earlier forget, and
        # the line's own (one made from that kept hearing, its slot not heard
        # since, holds it alone).
        heard = [t for t in (self._board_heard.pop(board, None), self._slow_heard.get(board),
                             None if line is None else line.heard_at) if t is not None]
        if heard:
            self._slow_heard[board] = max(heard)   # the line made after it starts from it
        self._window.pop(board, None)
        self._hearing.discard(board)
        self._learning.pop(board, None)     # an arrival's window: nothing taught
        self._dropped.pop(board, None)      # its dropped run

    @property
    def armed(self) -> bool:
        """The unlock is armed at every board: stepping in armed it and no
        board's is ended (`unlock_spent`). One board's is `armed_at`. The
        connect press's pass is apart (`connect_passed`, `pass_used`)."""
        return self._unlock_trip and not self.unlock_spent

    @armed.setter
    def armed(self, on: bool) -> None:
        """True arms every board afresh; False disarms them all."""
        self._unlock_trip = bool(on)
        self.unlock_spent = set()
        self.spent_why = {}

    def armed_at(self, board: str) -> bool:
        """The unlock may still press at this board: armed, and the board's
        not ended (`unlock_spent`) since the stepping-in or the silence."""
        return self._unlock_trip and board not in self.unlock_spent

    def _spend(self, boards: Any, why: str) -> None:
        """End these boards' unlock press until the silence or the next
        stepping-in, for `why` (AP-34): `door_opened` or `pressed` (RC-25)."""
        for board in boards:
            self.unlock_spent.add(board)
            self.spent_why[board] = why

    def _pass_clear(self) -> None:
        """The connect press's pass and its use forgotten, and every dropped
        run with them (RC-12): at each change of phase and at the silence's
        re-arm."""
        self.connect_passed = False
        self.connect_passed_at = None
        self.pass_used = None
        self._dropped.clear()

    def _drop(self, board: str, why: str, *, signal: Any, median: Any, line: Any,
              best: Any, via: str, slow: Mapping[str, Any] | None = None) -> None:
        """The unlock press's own rule met at `board` and the press not made
        for `why` (RC-15): `arrival_unlock_dropped`, once per run -- again
        only after the rule stops being met, or for another `why`. Dropped
        for `slow_line` it also carries the line's figures (RC-36,
        `_slow_fields`)."""
        if self._dropped.get(board) == why:
            return
        self._dropped[board] = why
        extra = _slow_fields(slow) if why == "slow_line" else {}
        self._logs("arrival_unlock_dropped", phone=self.phone.name, board=board, why=why,
                   signal=rounded(signal), median=rounded(median), line=rounded(line),
                   best=rounded(best), connect_armed=self.connect_armed, via=via, **extra)

    def _crossing_number(self, key: str, default: float) -> float:
        """One of the crossing gate's numbers in force, asked of the Paddock
        at each use; its default when not handed, or not a number."""
        numbers = self.crossing_numbers
        if numbers is not None:
            try:
                value = numbers().get(key)
            except Exception:  # noqa: BLE001 - a number never stops the presses
                value = None
            if is_number(value):
                return float(value)
        return default

    def _slow_stop(self, board: str, why: str, stopped: bool | None = None) -> None:
        """The board's slow line ends for `why` (owner, 2026-11-16):
        `silence`, `deadline` (both the line's own, told here with `stopped`
        True), `home` or `unlock_press`. One record when a line ended."""
        line = self._slow.get(board)
        if line is None:
            return
        if stopped is None:
            stopped = line.stop(why)
        if stopped:
            self._logs("arrival_slow_line_stopped", phone=self.phone.name, board=board,
                       why=why, phone_home=self.phone.home)

    def _slow_judge(self, board: str) -> dict[str, Any]:
        """The board's slow line judged (Step C, RC-30, RC-31, RC-36):
        `SlowLine.judge`'s keys. No line yet is not rising (off when the line
        is off). Reads and changes nothing."""
        line = self._slow.get(board, _NO_LINE)
        return line.judge(min_s=SLOW_MIN_S, silence_s=self._t("slow_silence_s"))

    def _t(self, key: str) -> Any:
        """One of the presses' numbers (Step AP, AP-36): the development
        tuning's when set, else its default. Read at each use, never kept."""
        return number_in_force(self.tuning, key)

    def _door_best(self, board: str) -> float | None:
        """The phone's learned best at this board (Step AP, AP-12), or None:
        no learner, or fewer arrivals learned than the minimum."""
        learner = self.door_best
        if learner is None:
            return None
        best = learner.best(self.phone.phone_id, board)
        return None if best is None else float(best)

    def rule_at(self, board: str) -> dict[str, Any]:
        """The unlock press's rule in force at this board (Step AP, AP-30), as
        `_max` decides by it: `rule` (`door_best`, the only one), the learned
        `best`, the `margin_db` and the `line` the median must reach -- the
        best less `press_best_db`. With no learned best at the board `best`
        and `line` are None: there is no press. Read only; the page reads it
        instead of working the rule out again."""
        return self._rule(self._door_best(board))

    def _rule(self, best: float | None) -> dict[str, Any]:
        """`rule_at` for a learned best already read. A difference from the
        phone's own readings, never a level."""
        margin = self._t("press_best_db")
        return {"rule": "door_best", "best": best, "margin_db": margin,
                "line": None if best is None else best - margin}

    def window_view(self, board: str) -> dict[str, Any] | None:
        """The unlock press's window at the board as it was judged at the
        last tick (Step RS, RS-95), for the Stepping sidebar: `at` (the
        tick), `median`, `slope`, `points`, `span_s`, `window_s`, `rising`,
        `climb_db` (the median above `lowest`), `lowest`, the rule in force
        (`rule`, `best`, `margin_db`, `line`: `rule_at`'s). The connect
        press's gates are `connect_gates_view`. Stored by the tick, never
        worked out here; None
        for a board not heard since its blank, the phase or a re-arm. Read
        only."""
        stored = self._window.get(board)
        if stored is None or self._climb.get(board) is not stored[0]:
            return None
        return dict(stored[1])

    def unlock_gate_view(self, board: str, now: float | None = None) -> dict[str, Any] | None:
        """What stands between the board's stepping-in unlock press and a
        press, for the Stepping sidebar (Step C, RC-52), worked out here so
        the page works out nothing: `connect_passed`, `passed_s` (seconds
        since the connect press passed, None if it never did on this
        arming), `pass_used` (`unlocked`, `not_locked` or None), `has_best`
        (a learned door best at the board), `armed` (`armed_at`),
        `spent_why` (the board's, or None), `dropped` (the `why` of the
        dropped run being written, or None), `rearm_silence_s` (in force),
        and `slow`: the line's `judge` (`rising`, `slope`, `anchor`,
        `anchor_at`, `points`, `span_s`, `off`, `heard_at`) with
        `anchor_age_s`, `min_s` and `silence_s` in force. `now` is the
        radios' clock, the newest tick's when None. None for a board never
        ticked as ours (or forgotten since). Read only."""
        if board not in self._slow:
            return None
        if now is None:
            now = self._tick_at if self._tick_at is not None else 0.0
        passed_at = self.connect_passed_at
        slow = dict(self._slow_judge(board))
        anchor_at = slow.get("anchor_at")
        slow.update({
            "slope": rounded(slow.get("slope"), 2), "span_s": rounded(slow.get("span_s")),
            "anchor_age_s": None if anchor_at is None else rounded(now - anchor_at),
            "min_s": SLOW_MIN_S, "silence_s": self._t("slow_silence_s")})
        return {
            "connect_passed": self.connect_passed,
            "passed_s": None if passed_at is None else rounded(now - passed_at),
            "pass_used": self.pass_used, "has_best": self._door_best(board) is not None,
            "armed": self.armed_at(board), "spent_why": self.spent_why.get(board),
            "dropped": self._dropped.get(board),
            "rearm_silence_s": self._t("rearm_silence_s"), "slow": slow}

    def _judged(self, board: str, values: Any, t: float, trend: Any, best: float | None,
                lowest: float | None) -> None:
        """Keep the window as this tick judged it (`window_view`)."""
        window_s = self._t("press_window_s")
        recent = recent_points(values, window_s)
        median, slope = (None, None) if trend is None else trend
        rule = self._rule(best)
        self._window[board] = (values, {
            "at": t, "median": rounded(median), "slope": rounded(slope, 2),
            "points": len(recent),
            "span_s": rounded(recent[-1][0] - recent[0][0]) if recent else None,
            "window_s": window_s, "rising": is_rising(slope) if trend is not None else False,
            "climb_db": None if median is None or lowest is None else rounded(median - lowest),
            "lowest": rounded(lowest), "line": rounded(rule["line"]), "rule": rule["rule"],
            "best": rounded(rule["best"]), "margin_db": rule["margin_db"]})

    def _heard(self, t: float) -> None:
        """Some radio heard the phone at `t`, the radios' clock: the silence
        that arms the presses again starts over (AP-32). A board's window
        re-report is not a hearing: it never reaches
        here (`_is_hearing` at a tell; the stage slot's `heard_at` at the
        tick, which only a hearing moves)."""
        if self._heard_at is None or t > self._heard_at:
            self._heard_at = t
        self._silence_armed = False

    @staticmethod
    def _is_hearing(reading: dict[str, Any]) -> bool:
        """Whether a board's reading with a Max RSSI number is a new hearing
        of the phone. Only `BoardFeed.heard` marks a reading `hearing: True`;
        its window and expiry tells (the 3 s window aging, the blank) never
        carry the mark, and they are the board repeating what it heard, not
        hearing the phone again.
        The 30 s silence counts from the last real hearing. A reading's
        `rssi` is not the mark: it is a value, and a tell may carry one
        without being a hearing."""
        return reading.get("hearing") is True

    @property
    def _stepping_in(self) -> bool:
        return self.phone.home is False

    def reading(self, board: str, reading: dict[str, Any]) -> None:
        """A feed update from a door board: `max3` when sent; None is the
        board's blank. At the tell (Step RS, RS-67): the hearing marked.
        Nothing is judged here: the presses judge at the tick (`tick`)."""
        if "max3" in reading:
            at = reading.get("at")
            t = float(at if isinstance(at, (int, float)) else self._now().timestamp())
            value = reading["max3"]
            if isinstance(value, (int, float)):
                self._hearing.add(board)
                if self._is_hearing(reading):
                    self._heard(t)
            else:
                self._hearing.discard(board)

    def other_board(self, board: str, reading: dict[str, Any]) -> None:
        """A feed update from a door board whose presses are not this
        object's -- a lockless door's board, or a lock door's not admitted.
        Its Max RSSI is a hearing of the phone (the 30 s silence), nothing
        else; None is its blank. No other board's value is a press's
        business (owner, 2026-11-09)."""
        if "max3" not in reading:
            return
        value = reading["max3"]
        if not isinstance(value, (int, float)):
            return
        at = reading.get("at")
        t = float(at if isinstance(at, (int, float)) else self._now().timestamp())
        if self._is_hearing(reading):
            self._heard(t)

    def _trend(self, values: list[tuple[float, float]]) -> tuple[Any, float | None] | None:
        """The unlock press's window rule over a board's climb (Step RS,
        RS-62): `windowed_trend` over `press_window_s`, at least three
        points spanning `PRESS_MIN_SPAN_FRAC` of it. The climb starts over
        at the board's blank, so the window is cut there. The one call."""
        return windowed_trend(values, self._t("press_window_s"), min_points=3,
                              min_span_frac=PRESS_MIN_SPAN_FRAC)

    def _gate_numbers(self) -> dict[str, Any]:
        """The three numbers the connect gates read, as in force at this tick
        (`_t`; Step B, RB-30): handed in, never kept."""
        return {key: self._t(key) for key in _GATE_NUMBER_KEYS}

    def _gates_tick(self, board: str, signal: float | None, now: float,
                    make: bool = True) -> None:
        """The connect press at the tick `now` (Step B, RB-31): the board's
        gates are ticked with its Max RSSI `signal` or its blank (None), the
        phone's away and its learned best at the board as they are now.
        What they say is written (`arrival_connect_gate`, RB-40); a gate
        that fired is the press while the connect press is armed and the
        phone away, and writes nothing otherwise (another board fired first
        on this arming, RB-05). No Home Assistant radio is read: the Sidecar
        alone (LO-50). `make` False: a board with no gates yet gets none."""
        gates = self._gates.get(board)
        if gates is None:
            if not make:
                return
            gates = self._gates[board] = ConnectGates()
        happenings = gates.tick(now, signal, away=self._stepping_in,
                                best=self._door_best(board), numbers=self._gate_numbers())
        pressed = False
        for happening in happenings:
            what = happening["what"]
            if what == "fired":
                if self.connect_armed and self._stepping_in:
                    self.connect_armed = False
                    self.connect_passed = True          # RC-12: the pass, at the press
                    self.connect_passed_at = now
                    self._fire_connect(board, happening)
                    pressed = True
            elif what != "cancelled" or pressed:
                # The other gate's `cancelled` is written with the press it
                # follows; with no press (another board pressed first on
                # this arming) neither is written.
                self._gate_record(board, happening)

    def _gate_record(self, board: str, happening: Mapping[str, Any]) -> None:
        """One gate's happening as `arrival_connect_gate` (RB-40): `opened`,
        `closed_unused` or `cancelled` (the other gate when one passed; rework
        item 5). The two endings carry
        `gate_end`: `expired` and `cancelled`. The phone only in `phone`."""
        what = happening["what"]
        if what == "opened":
            figures = {"max3": rounded(happening["max3"]), "best": rounded(happening["best"]),
                       "line": rounded(happening["line"])}
        elif what == "cancelled":
            figures = {"by": happening["by"],
                       "open_s": rounded(happening.get("open_s")), "gate_end": "cancelled"}
        else:
            figures = {"open_s": rounded(happening.get("open_s")), "gate_end": "expired"}
        self._logs("arrival_connect_gate", phone=self.phone.name, what=what,
                   gate=happening["gate"], board=board, **figures)

    def _gates_reset(self, silent_s: float | None = None, write: bool = False,
                     why: str | None = None) -> None:
        """Every board's gates back to `ready`, runs forgotten, the series
        kept (RB-17). With `write` (a re-arm, `rearm`), each board whose
        gates were not both ready is written as `arrival_connect_gate`
        `reset`: `was`, the two states before, `silent_s` and `why`."""
        for board, gates in self._gates.items():
            was_ready = gates.all_ready()
            was = gates.reset()
            if write and not was_ready:
                self._logs("arrival_connect_gate", phone=self.phone.name, what="reset",
                           board=board, was=was, silent_s=silent_s, why=why)

    def connect_gates_view(self, board: str, now: float | None = None) -> dict[str, Any] | None:
        """The connect press's gates at the board (Step B, RB-41), for the
        Stepping in page: `paddock_connect_gates.ConnectGates.view` with the
        phone's away, its learned best there and the three numbers in force --
        `best`, `line`, `level`, `numbers`, `v1`, `v2`, `fired_gate`. `now`
        on the radios' clock; None reads it at the board's last tick. None
        for a board with no gates. Read only: it changes nothing, and closes
        no gate."""
        gates = self._gates.get(board)
        if gates is None:
            return None
        if now is None:
            points = gates.points
            now = points[-1][0] if points else 0.0
        return gates.view(now, away=self._stepping_in, best=self._door_best(board),
                          numbers=self._gate_numbers())

    def _fire_connect(self, board: str, fired: Mapping[str, Any]) -> None:
        """The connect press, from the gate that fired (RB-40, RB-42): its
        record, the link asked with the switch on, and the event."""
        signal = rounded(fired["signal"])
        self.connected("signal", board=board, gate=fired["gate"], signal=signal,
                       level=rounded(fired["level"]), held_s=rounded(fired["held_s"]),
                       open_s=rounded(fired["open_s"]),
                       best=rounded(fired["best"]), line=rounded(fired["line"]),
                       via="stepping_in", crossing=None,
                       gate_end="passed")
        if self.auto_unlock:
            self._act("connect", board)
        self._announce("connect", self.auto_unlock, board=board, signal=signal)

    def _fire_unlock(self, board: str, signal: float, lowest: float, climbed: float,
                     rule: dict[str, Any] | None = None,
                     slow: Mapping[str, Any] | None = None) -> None:
        self.pressed("signal", board=board, signal=signal, lowest=lowest,
                     climbed_db=climbed, via="stepping_in", crossing=None,
                     **_rule_fields(rule), **_slow_fields(slow))
        if self.auto_unlock:
            self._act("unlock", board)
        self._announce("unlock", self.auto_unlock, board=board, signal=signal,
                       lowest=lowest, climbed_db=climbed)

    # -- The tick (Step RS, RS-20, RS-60 to RS-65) -------------------------------

    def tick(self, now: float, own: Mapping[str, Any],
             others: Mapping[str, Any] | None = None,
             radios: Mapping[str, Any] | None = None) -> None:
        """One 0.1 s tick, `now` on the radios' clock: the presses judged on
        the stage's values (Step RS, RS-20). `own` is the boards this object
        presses for, by source -- each a board slot of the stage
        (`paddock_readings.BoardValue`: `max3`, `at`, `age_s`, ...),
        handed over by the Auto Unlock controller only while its admission
        holds (RS-67); `others` every other board slot, by source (or name);
        `radios` the Home Assistant radios' `StageValue`s by name. The phone
        is heard at this tick by a copy new at it, or by a board slot whose
        `heard_at` moved (RS-65: a Sidecar's hearing, wherever the board
        is). For each own board: the connect press's gates (its Max RSSI or
        its blank, Step B), then the climb and the unlock press; every other
        board with gates is their blank. Then the 30 s silence. What a press
        does is unchanged; only when its rule is met moves."""
        others = others or {}
        radios = radios or {}
        self._tick_at = now
        for value in radios.values():
            if getattr(value, "new", 0):
                self._heard(now)            # a copy new at this tick (RS-65)
                break
        boards = {**others, **own}
        for board, slot in boards.items():
            if board in own and board not in self._slow:
                # Made before the board's first hearing is taken below, so
                # that hearing anchors it (Step C, RC-32) -- when it is the
                # first ever. A hearing while the board was another's, or
                # before it was forgotten, is the hearing before it (review
                # 2026-11-17 #1, #3): no line without the silence.
                line = self._slow[board] = SlowLine()
                self._door_window[board] = DoorWindow()
                for before in (self._slow_heard.pop(board, None),
                               self._board_heard.get(board)):
                    line.seen(before)
            heard_at = getattr(slot, "heard_at", None)
            if (isinstance(heard_at, (int, float)) and not isinstance(heard_at, bool)
                    and heard_at > self._board_heard.get(board, float("-inf"))):
                self._board_heard[board] = float(heard_at)
                self._heard(float(heard_at))   # a Sidecar's hearing (RS-65)
                line = self._slow.get(board)
                if line is not None:
                    # Told before the tick's point is added (`_max`): a hearing
                    # after `slow_silence_s` unheard stops the line, and for an
                    # away phone starts the next.
                    live = line.live
                    started = line.heard(float(heard_at), silence_s=self._t("slow_silence_s"),
                                         away=self._stepping_in)
                    if live and not started and not line.live:
                        self._slow_stop(board, STOP_SILENCE, stopped=True)
        for board, line in self._slow.items():
            # A line started at a close, the phone still not away at the out
            # gate's deadline: it stayed.
            if line.expire(now, away=self._stepping_in,
                           deadline_s=self._crossing_number("deadline_s", OUT_DEADLINE_S)):
                self._slow_stop(board, STOP_DEADLINE, stopped=True)
        for board, slot in others.items():
            climb = self._climb.get(board)
            if board in own or not climb:
                continue
            max3_at = getattr(slot, "max3_at", None)
            if isinstance(max3_at, (int, float)) and max3_at < climb[-1][0]:
                # The slot repeats a tell older than the climb's newest value: a
                # hearing from before the admission reported late (RS-67 drops
                # it), not a tick the board was not heard at.
                continue
            # A board of ours routed as another's this tick (its controls
            # pending, its admission gone or renewed) is its blank here: the
            # climb is the board's value at every tick since its blank (RS-64),
            # and must not resume over the gap (review 2026-11-08, finding 8).
            try:
                self._max(board, None, now)
            except Exception as err:  # noqa: BLE001 - never stops a press
                self._failed("max", err, now)
        for board in [b for b in self._gates if b not in own]:
            # A board with gates not ours this tick (routed away, its
            # admission gone or renewed) is their blank, with none of the
            # climb's conditions: a run never spans the gap (RB-31).
            try:
                self._gates_tick(board, None, now, make=False)
            except Exception as err:  # noqa: BLE001 - never stops a press
                self._failed("connect", err, now)
        for board, slot in own.items():
            signal = getattr(slot, "max3", None)
            if not isinstance(signal, (int, float)) or isinstance(signal, bool):
                signal = None
            try:
                self._gates_tick(board, signal, now)
            except Exception as err:  # noqa: BLE001 - never stops a press
                self._failed("connect", err, now)
            try:
                self._max(board, signal, now)
            except Exception as err:  # noqa: BLE001 - never stops a press
                self._failed("max", err, now)
        try:
            self._silence(now)
        except Exception as err:  # noqa: BLE001 - never stops the re-arm
            self._failed("silence", err, now)

    def _silence(self, now: float) -> None:
        """At each tick: a stepping-in phone gone unheard by every radio for
        `rearm_silence_s` (Step AP, AP-32) arms the presses again (`rearm`),
        once per silence."""
        if (self._stepping_in and self._heard_at is not None and not self._silence_armed
                and now - self._heard_at >= self._t("rearm_silence_s")):
            self._silence_armed = True
            self.rearm(silent_s=rounded(now - self._heard_at))

    def _failed(self, where: str, err: BaseException, t: Any) -> None:
        """A part of the presses failed at a reading or a tick: written as
        `arrival_presses_failed`, at most once a `TICK_FAILED_EVERY_S` per
        part (RS-23)."""
        t = float(t) if isinstance(t, (int, float)) else 0.0
        last = self._failed_at.get(where)
        if last is not None and 0.0 <= t - last < TICK_FAILED_EVERY_S:
            return
        self._failed_at[where] = t
        self._logs("arrival_presses_failed", where=where, phone=self.phone.name,
                   error=type(err).__name__)

    def _max(self, board: str, signal: Any, t: float) -> None:
        """The board's Max RSSI at the tick `t` (Step RS, RS-60, RS-62): into
        the climb and the learner's window, then the unlock press on the
        window. The board's own value only: no other radio is read (owner,
        2026-11-09). None is the board's blank. Either press needs a learned
        best at the board (RC-14). The press also needs the phone stepping
        in, the board armed, this arming's connect press passed, its pass
        not used and the board's slow line rising (Step C, RC-10, RC-20,
        RC-30). The slow line takes the tick's number before any return,
        home or away (RC-34)."""
        if not isinstance(signal, (int, float)):
            self._dropped.pop(board, None)              # a dropped run ends at the blank
            if board in self._climb or board in self._learning or board in self._window:
                self._climb.pop(board, None)            # the board's blank
                self._window.pop(board, None)
                self._learn_close(board)                # ...an arrival's window with what it has
            return
        signal = float(signal)
        values = self._climb.get(board)
        if values is None:
            values = self._climb[board] = _Climb()
        values.add(t, signal)
        if values[0][0] < t - CLIMB_KEEP_S:
            # A phone heard steadily for hours climbs nothing (review
            # 2026-10-02 #1): the lowest is of the last two minutes.
            values.trim(t - CLIMB_KEEP_S)
        self._learn_feed(board, t, signal)
        slow_line = self._slow.get(board)
        if slow_line is not None:
            slow_line.add(t, signal)        # the slow line's point, home or away (RC-34)
        window = self._door_window.get(board)
        if window is not None:
            window.see(t, signal)           # ...and the door window's value
        # Worked out once for this tick.
        trend = self._trend(values)
        best = self._door_best(board)
        lowest = values.lowest
        self._judged(board, values, t, trend, best, lowest)
        if trend is None:
            self._dropped.pop(board, None)      # the rule not met: the run ends
            return
        if best is None:
            # No learned best at this board: no press (Step C, RC-14; owner
            # 2026-11-16: "no fallback"). Silent.
            self._dropped.pop(board, None)
            return
        median = trend[0]
        rising = is_rising(trend[1])
        # Armed while stepping in, the phone away (owner, 2026-10-02): one
        # at home near the board presses nothing.
        armed = self._stepping_in and self.armed_at(board)
        # With a learned door best (Step AP, AP-30): the median at or above
        # the best less `press_best_db`, the climb above the lowest not
        # asked. A difference from the phone's own readings, never a level.
        rule = self._rule(best)
        line = rule["line"]
        if not (rising and median >= line and armed):
            self._dropped.pop(board, None)      # the rule not met: the run ends
            return
        if board in self._pressing:
            return              # its press is dispatched and still being tried
        if self.pass_used is not None:
            return              # one unlock per connect press: used (RC-20, RC-26), silent
        if not self.connect_passed:
            # Behind the connect press (RC-10): dropped, not queued (RC-11).
            self._drop(board, "connect_not_passed", signal=signal, median=median,
                       line=line, best=best, via="stepping_in")
            return
        # The slow line (Step C, RC-30, RC-31; owner 2026-11-16): beside its
        # 2 s window, the stepping-in press needs the board's line rising
        # since its anchor. Off (`slow_silence_s` 0) it judges nothing.
        slow = self._slow_judge(board)
        if not slow["rising"]:
            self._drop(board, "slow_line", signal=signal, median=median,
                       line=line, best=best, via="stepping_in", slow=slow)
            return
        self._dropped.pop(board, None)
        # The window the median was taken over, for the records (RS-90).
        window_s = self._t("press_window_s")
        recent = recent_points(values, window_s)
        rule = {**rule, "window_s": window_s, "points": len(recent),
                "span_s": recent[-1][0] - recent[0][0]}
        climbed = round(median - lowest, 1)
        dispatched = self.auto_unlock and self.act is not None
        if dispatched:
            # Dispatched: the result (`unlock_done`) uses the pass (RC-20);
            # the press itself spends nothing.
            self._pressing[board] = "stepping_in"
        else:
            # Nothing can be sent (the switch off): the press is written once
            # for the trip, as before, and this board's arm with it.
            self._spend([board], "pressed")         # this board's one, no other's
        self._fire_unlock(board, signal, lowest, climbed, rule, slow)
        if not dispatched:
            # Nothing was dispatched, so no result will come: the press is
            # finished here, and its line with it. A dispatched press's line
            # is its result's to stop (`unlock_done`), however soon it comes.
            self._slow_stop(board, STOP_UNLOCK_PRESS)

    def unlock_done(self, board: str, outcome: str) -> None:
        """The link's word on a dispatched unlock press, passed on by the
        Paddock (`paddock_lock_follow._act_at_door`): `unlocked`, or
        `stop:<why>`.

        A press on record (`_pressing`) that ended
        `unlocked` -- the unlock happened -- or `stop:not_locked` -- it
        found the bolt already unlocked -- uses the connect press's pass
        (Step C, RC-20; owner 2026-11-16: "Q1 yes per connect press"): no
        more unlock press until the silence's re-arm and a new connect
        press. No board is spent by it (RC-21; owner 2026-11-16: "It only
        spent when door open from now"). Any other ending -- refused,
        unsent, another `stop:` -- changes nothing, and the next tick whose
        rule is met may press again (RC-28). A result with no press on
        record uses no pass."""
        via = self._pressing.pop(board, None)
        used = None
        if via is not None:
            used = ("unlocked" if outcome == "unlocked"
                    else "not_locked" if outcome == "stop:not_locked" else None)
        if used is not None:
            self.connect_passed = False         # one unlock per connect press (RC-20)
            self.pass_used = used
            # The unlock press is finished: its line stops (owner, 2026-11-16).
            # A press still being tried keeps it (RC-28).
            self._slow_stop(board, STOP_UNLOCK_PRESS)
        self._logs("arrival_unlock_done", phone=self.phone.name,
                   board=board, outcome=outcome, spent=False, pass_used=used is not None,
                   via=via)

    def _act(self, action: str, board: str) -> None:
        if self.act is None:
            return
        try:
            self.act(action, board)
        except Exception as err:  # noqa: BLE001 - never stops the feed
            self._pressing.pop(board, None)
            self._logs("auto_failed", phone=self.phone.name, action=action,
                       error=type(err).__name__)

    def _announce(self, action: str, switch_on: bool, **detail: Any) -> None:
        for listener in list(self.listeners):
            try:
                listener(action, switch_on, detail)
            except Exception as err:  # noqa: BLE001 - never stops the feed
                self._logs("arrival_presses_failed", where="event", phone=self.phone.name,
                           error=type(err).__name__)

    def connected(self, by: str, **detail: Any) -> None:
        """The connect press's record, `arrival_connect_pressed`; a press by
        signal carries its gate's figures (`_fire_connect`, RB-40)."""
        if self._stepping_in:
            self.cycle_connect_at = self._now()
        self._logs("arrival_connect_pressed", phone=self.phone.name, by=by,
                   phone_home=self.phone.home, **detail)

    def pressed(self, by: str, **detail: Any) -> None:
        now = self._now()
        self.on = True
        self.pressed_at = now
        self.press = {"by": by, **detail}
        self._logs("arrival_unlock_pressed", phone=self.phone.name, by=by,
                   phone_home=self.phone.home,
                   seconds_after_connect=_seconds(now, self.cycle_connect_at), **detail)

    def door_opened(self, door: str, boards: Any = (), at: float | None = None) -> None:
        """A watched Sidecar door opened; `boards` are the names its Sidecar's
        readings can carry, `at` the opening on the radios' clock (None: each
        board's newest reading's time). While stepping in, each of those
        boards feeding this object, hearing the phone and still armed has its
        unlock arm spent as its press would (2026-10-05): the phone came in,
        or is at the door as it opens, and a press after that would unlock it
        with the phone inside. Only that door's boards: another door keeps its
        own (2026-10-06). Then the first opening after a press is timed, as
        before.

        It is also an arrival (Step AP, AP-10/AP-11) at each of those boards
        hearing the phone that is on this door: the learned door best is
        taught the strongest reading within `DOOR_BEST_WINDOW_S` either side."""
        boards = set(boards)                    # read once: the window's look, then the spend
        opened_at = at if is_number(at) else self._tick_at
        for _board, _line, window in self._on_door(door, boards):
            window.opened(opened_at)            # the door window runs to the close
        heard_at = sorted(boards & self._hearing)
        if self._stepping_in:
            for board in heard_at:
                if self._board_door(board) not in (None, door):
                    continue            # another door's board: never taught here
                try:
                    self._learn_open(board, at)
                except Exception as err:  # noqa: BLE001 - never stops the door
                    self._logs("arrival_presses_failed", where="door_best",
                               phone=self.phone.name, error=type(err).__name__)
        spent = [b for b in heard_at if self.armed_at(b)] if self._stepping_in else []
        if spent:
            self._spend(spent, "door_opened")
            self._logs("arrival_unlock_disarmed", phone=self.phone.name,
                       door=door, boards=spent, reason="door_opened", via="stepping_in",
                       connect_armed=self.connect_armed,
                       seconds_after_connect=_seconds(self._now(), self.cycle_connect_at))
        if not self.on or self.pressed_at is None:
            return
        now = self._now()
        self.on = False
        self._logs("arrival_unlock_door_opened", phone=self.phone.name,
                   pressed_by=self.press.get("by"), phone_home=self.phone.home, door=door,
                   seconds_after_press=_seconds(now, self.pressed_at),
                   seconds_after_connect=_seconds(now, self.cycle_connect_at))

    def _on_door(self, door: str, boards: Any) -> list[tuple[str, SlowLine, DoorWindow]]:
        """`(board, slow line, door window)` of each of `boards` feeding this
        object that is on `door` (or on no door known). The two are made and
        dropped together (`tick`, `forget_board`)."""
        named = set(boards)
        return [(board, line, self._door_window[board]) for board, line in self._slow.items()
                if board in named and self._board_door(board) in (None, door)]

    def door_unlocked(self, door: str, boards: Any, *, at: float) -> None:
        """The lock on a watched Sidecar door unlocked, as the Paddock
        learned of it at `at` on the radios' clock, by whatever told it (a
        push, a read, our own command). Each of those boards' slow lines on
        this door is told: the door window of the next opening starts 3 s
        before it. Nothing else is touched, and nothing is written."""
        for _board, _line, window in self._on_door(door, boards):
            window.unlocked(at)

    def door_closed(self, door: str, boards: Any, *, at: float) -> None:
        """A watched Sidecar door closed (Step C, RC-33; owner 2026-11-16);
        `boards` are the names its Sidecar's readings can carry, `at` the
        close on the radios' clock. For a phone that is home, the slow line
        of each of those boards feeding this object, on this door (or on no
        door known), starts at the close when the phone was at the door: its
        loudest Max RSSI at the board, from 3 s before the unlock (or the
        opening) to the close, at or above its learned door best there less
        the crossing gate's number. Then a line that keeps falling is a
        leaving. Otherwise no line starts. A phone already away keeps its
        line: someone else's close never restarts an arriving phone's line.
        One record per board for a home phone (`arrival_slow_line_close`);
        nothing else is touched."""
        home = self.phone.home is True
        line_db = self._crossing_number("door_best_db", DOOR_LINE_DB)
        for board, line, window in self._on_door(door, boards):
            best = self._door_best(board)
            found = window.closed(at, home=home,
                                  line=None if best is None else best - line_db)
            started = found["at_door"] and line.door_closed(at)
            # At the door, but the close not later than the line's newest
            # start: refused (review 2026-11-17 #6).
            why = "stale" if found["at_door"] and not started else found["why"]
            if home:
                self._logs("arrival_slow_line_close", phone=self.phone.name, door=door,
                           board=board, started=started, why=why,
                           peak=found["peak"], best=best,
                           line=None if best is None else best - line_db,
                           door_best_db=line_db, window_by=found["window_by"],
                           window_s=rounded(found["window_s"]))

    def stepping(self, phase: str | None) -> None:
        """The phone's new phase. Stepping in starts a new cycle: both arm,
        and the last cycle's connect press is forgotten. Every phase clears
        the connect press's pass and its use (RC-12). Either way a press
        still waiting for the door is let go, so it never pairs with a later
        opening."""
        if phase is None:
            return
        if phase == STEPPING_OUT:
            # Judged home (owner, 2026-11-16): a home phone has no slow line
            # until a close at the door starts one.
            for board in list(self._slow):
                self._slow_stop(board, STOP_HOME)
        self.on = False
        self._learn_close_all()             # an arrival's window, with what it has
        self._climb.clear()
        self._gates_reset()                 # the gates ready, their series kept (RB-17)
        self._pass_clear()                  # the mark, its use, the dropped runs (RC-12)
        if phase == STEPPING_IN:
            # Armed at the away verdict (owner, P0 2026-11-01: a connect
            # press by accident on the way out is harmless).
            self.armed = self.connect_armed = True     # every board afresh
            self.cycle_connect_at = None
            # The 30 s silence counts from the verdict (owner, 2026-11-02:
            # "the rearm only count after verdict"): the first hearing after
            # it starts it.
            self._heard_at = None
            self._silence_armed = False

    def rearm(self, silent_s: float | None = None, why: str = REARM_SILENCE) -> None:
        """No radio has heard the phone for `rearm_silence_s` (Step AP,
        AP-32; the owner's "every radio has lost the phone", 2026-10-02),
        `why` `silence`; or its in gate expired after its door crossing gate
        passed at that opening (rework #22, owner 2026-11-17), `why`
        `in_gate_expired`, told by the recorder through the Paddock:
        while it is stepping in, both press again by signal, as a new cycle
        -- the connect press, and every board's unlock; nothing is kept
        (Step C, RC-22, owner 2026-11-16). The connect press's pass and its
        use are cleared, so the unlock press waits for a new connect press.
        Nothing to give back -- every board armed, the connect press armed,
        every gate ready, no pass passed or used -- writes nothing. A trip
        to the door and back that brought no one home spends them until
        then. A press still waiting for the door is let go: the
        phone has left, and the next opening is no answer to it (review
        2026-10-02 #6). Called by `_silence` at the silence, with how long it
        has been, and by the Paddock at an in gate's expiry (no `silent_s`);
        public, so the development overlay's guard can name it."""
        if not self._stepping_in:
            return
        self.on = False
        self._learn_close_all()
        self._dropped.clear()
        if (self._unlock_trip and self.connect_armed and not self.unlock_spent
                and all(gates.all_ready() for gates in self._gates.values())
                and self.pass_used is None and not self.connect_passed):
            # Nothing to give back. A late result can use a pass on a new
            # arming (`_pressing` outlives `stepping`), so a used pass is
            # always given back here.
            return
        self.armed = self.connect_armed = True
        self._pass_clear()                  # the connect press to pass again (RC-12)
        self.cycle_connect_at = None
        self._climb.clear()
        self._gates_reset(silent_s, write=True, why=why)   # each gate not ready: `reset` (RB-40)
        self._rearmed(silent_s, why)

    # -- The learned door best: an arrival's window (Step AP, AP-10) ----------

    def _learn_open(self, board: str, at: float | None) -> None:
        """An arrival's door opened at `board` (`at` on the radios' clock, or
        the board's newest reading's): its best so far is the strongest Max
        RSSI of the `DOOR_BEST_WINDOW_S` before. An opening while the window
        is still open is the same arrival. No learner: nothing to teach."""
        if self.door_best is None or board in self._learning:
            return
        values = self._climb.get(board) or []
        opened = float(at) if isinstance(at, (int, float)) else (
            values[-1][0] if values else None)
        if opened is None:
            return
        inside = [v for t, v in values if opened - DOOR_BEST_WINDOW_S <= t <= opened]
        self._learning[board] = {"opened": opened, "best": max(inside) if inside else None,
                                 "at_utc": self._now()}   # the arrival is dated at the opening

    def _learn_feed(self, board: str, t: float, value: float) -> None:
        """A reading at a board whose arrival is being learned: within the
        window it may raise the best; the first past it closes the window."""
        window = self._learning.get(board)
        if window is None:
            return
        if t <= window["opened"] + DOOR_BEST_WINDOW_S:
            if t >= window["opened"] - DOOR_BEST_WINDOW_S:
                window["best"] = value if window["best"] is None else max(window["best"], value)
            return
        self._learn_close(board)

    def _learn_close(self, board: str) -> None:
        """The arrival's window at `board` ends -- past its 5 s, at a blank,
        a change of phase or a re-arm -- and its best, if any, is taught."""
        window = self._learning.pop(board, None)
        if window is None or window["best"] is None or self.door_best is None:
            return
        try:
            self.door_best.note(self.phone.phone_id, self.phone.name, board,
                                window["best"], window["at_utc"])
        except Exception as err:  # noqa: BLE001 - never stops a press
            self._logs("arrival_presses_failed", where="door_best", phone=self.phone.name,
                       error=type(err).__name__)

    def _learn_close_all(self) -> None:
        for board in list(self._learning):
            self._learn_close(board)

    def drop_learning(self) -> None:
        """Every open arrival window ends with nothing taught: a reset of the
        learned door bests must not be refilled by an arrival that began
        before it."""
        self._learning.clear()

    def _rearmed(self, silent_s: float | None = None, why: str = REARM_SILENCE) -> None:
        self._logs("arrival_presses_rearmed", phone=self.phone.name, silent_s=silent_s, why=why)

    def _board_door(self, board: str) -> str | None:
        return self.door_of(board) if self.door_of is not None else None


class _Controlled:
    """What a phone's control shares with the Paddock's Auto Unlock
    controller (`paddock_auto_unlock`, Step G), which hands it to its
    platform while a door board is admitted and removes it when none is:
    the controller is told when the entity is added and when it is gone
    (the platform aborted its add, or it was removed), and a control that
    is gone does nothing it is asked. Without a controller (a test building
    the entity by hand) the control stands alone, as it did."""

    _controller: Any = None
    _gone = False

    def _controlled_by(self, controller: Any) -> None:
        self._controller = controller
        if controller is not None:
            self.async_on_remove(self.mark_gone)

    def mark_gone(self) -> None:
        """Inert from here: the platform's `async_on_remove`, or the
        controller before it removes the entity. Told once."""
        if self._gone:
            return
        self._gone = True
        if self._controller is not None:
            self._controller.entity_gone(self)

    def _added(self) -> None:
        if self._controller is not None and not self._gone:
            self._controller.entity_added(self)


class _AutoSwitch(_Controlled, RestoreEntity, SwitchEntity):
    """A phone's Auto Unlock (owner, 2026-10-03): off until turned on, and
    restored over a restart. Kept on the phone, not in the Options, so a
    toggle reloads nothing. (Its Auto GATTspeed sibling went on 2026-10-09:
    the connect press is Auto Unlock's.) Since Step G it exists only while
    a door board is admitted for Auto Unlock, and the choice it shows lives
    on the presses: restored from Home Assistant the first time the switch
    is added in a process, kept as it stands when it is added again."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    kind = ""
    attr = ""

    def __init__(self, presses: ArrivalPresses, logs: Callable[..., None],
                 controller: Any = None) -> None:
        self._presses = presses
        self._logs = logs
        self._attr_translation_key = self.kind
        self._attr_unique_id = f"{presses.phone.phone_id}-{self.kind.replace('_', '-')}"
        place(self, presses.phone)
        self._controlled_by(controller)

    @property
    def is_on(self) -> bool:
        return bool(getattr(self._presses, self.attr))

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if not getattr(self._presses, f"{self.attr}_known", False):
            last = await self.async_get_last_state()
            setattr(self._presses, self.attr, last is not None and last.state == "on")
        self._added()

    async def _set(self, on: bool) -> None:
        if self._gone:
            return              # a control that was removed decides nothing
        setattr(self._presses, self.attr, on)
        self._logs("auto_switch", phone=self._presses.phone.name, switch=self.kind, on=on)
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)


class AutoUnlockSwitch(_AutoSwitch):
    kind = "auto_unlock"
    attr = "auto_unlock"


class _PressEvent(_Controlled, EventEntity):
    """A phone's *Auto Unlock connect press* or *Auto Unlock press* (owner,
    2026-10-03): fired at each press by signal, for automations and
    notifications. `triggered` with the phone's Auto Unlock switch on,
    `switch_off` with it off; attributes `phone`, `board` and the press's own
    figures. Since Step G it exists only while a door board is admitted."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_event_types = ["triggered", "switch_off"]
    kind = ""
    action = ""

    def __init__(self, presses: ArrivalPresses, controller: Any = None) -> None:
        self._presses = presses
        self._attr_translation_key = self.kind
        self._attr_unique_id = f"{presses.phone.phone_id}-{self.kind.replace('_', '-')}"
        place(self, presses.phone)
        self._controlled_by(controller)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self._gone:
            return
        self._presses.listeners.append(self._pressed)
        self._added()

    async def async_will_remove_from_hass(self) -> None:
        if self._pressed in self._presses.listeners:
            self._presses.listeners.remove(self._pressed)

    def _pressed(self, action: str, switch_on: bool, detail: dict[str, Any]) -> None:
        if action != self.action or self._gone:
            return
        self._trigger_event("triggered" if switch_on else "switch_off",
                            {"phone": self._presses.phone.name, **detail})
        self.async_write_ha_state()


class AutoGattspeedPress(_PressEvent):
    """Auto Unlock's connect press (owner, 2026-10-09): its unique id and
    translation key kept from when it was Auto GATTspeed's, so automations on
    it keep working."""

    kind = "auto_gattspeed_press"
    action = "connect"


class AutoUnlockPress(_PressEvent):
    kind = "auto_unlock_press"
    action = "unlock"
