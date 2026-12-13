"""The radio line: which radios connect to the lock, and when (owner,
2026-10-08 evening; the rounds on the lock's beat, owner 2026-10-23, Step MS-3).

Every connect -- a command's, a read's, the hold's reconnect, setup -- goes
round this line until a radio connects or the run's bound passes. Since Step
MS-3 a round is timed to the lock's own advert, the beat the heartbeat
predicts (`lock_heartbeat.Heartbeat.predict`), and has three tiers
(`race_plan.py` works out the times; this file sends and cuts on them):

* **The Sidecar tier.** The lock's own door board (`sidecars_serving`, Auto
  Unlock's board first) is asked `LEAD_SIDECAR_S` before advert `N` and has
  `N` and `N+1` to itself; the board's own bound (`timeout_ms`) ends its
  attempt just before `N+2`, and the line cuts it there too (`sidecar_cut`,
  not charged). Its link at any moment inside wins. No Sidecar from another
  door is ever asked (MS3-10).
* **The race tier.** `LEAD_PROXY_S` / `LEAD_LOCAL_S` before `N+2` the best
  `RACE_SIZE` of Home Assistant's radios are asked **at once**, each pinned to
  its own radio with every other left out (`routing.routed_client_class`),
  unless the Sidecar's link is already up. Who may race: a radio whose median
  signal of the lock over the last `RACE_SIGNAL_BEATS` beats clears
  `RACE_FLOOR_DBM` (`radio_signals.py`); ranked by the connect record's score
  (`radio_record.py`, fastest first), a radio with no score after those, by
  beats heard (MS3-08). They have `N+2` to `N+6` (`RACE_ADVERTS`); everything
  still trying is cut just before `N+7` (`race_cut`, not charged; an older
  ESPHome proxy is left to run out and is `busy` next round).
* **The fill tier.** Fewer than three qualified: the empty places are filled
  on the second race advert (`N+3`) from the radios below the floor, by beats
  heard then median (MS3-09); with nothing qualifying and no Sidecar the
  best-heard races alone from the first advert.
* **One quiet advert**, then the next round from a fresh prediction (MS3-38).
  Without a Sidecar the race starts on `N`, is cut before `N+3`, `N+3` is
  quiet (MS3-03).

**No prediction** -- no grid, the lock silent past the clock's hold, the
σ guard tripped for the round (MS3-05/46), or a heartbeat stand-in without
one -- is W4's shape on the time bounds (MS3-06): the Sidecar at once (the
run's first ask) or at the next heard beat, cut `SIDECAR_TRY_MS` later; the
race at the first heard beat after `SIDECAR_GRACE_S`, cut `RACE_CUT_S` after;
`ROUND_WAIT_S`, then the next round at a heard beat. Such a round is timed
from the request that actually left, not from its planning (`_shift_round`): when its first request leaves every tier's send and cut and the
quiet end move by how late it left, and no member is sent once its tier's cut
has passed. **The GSN burst flag** (`gsn_burst`, Step BF; it replaced MS3-07's
fast stretch): every tier at once on those bounds.

Kept from W4 (MS3-14): the bound (`RADIO_LINE_S`, or a waiting command's own
end, read at every wake); a Sidecar's answer bound (`TURN_ANSWER_S` past its
cut, `unanswered`, charged to a board still trying then; the cut at its slot's
end is not charged, MS3-61); a failure inside a declared silence charged to
nobody (`uncharged: silent`); a late link parked or dropped; `busy` skips;
whichever try connects first is the link and every other is left (`won`);
carrying on after a drop (`LinePlace`, § 12.3: the radio that carried a link
that dropped before the command's frame is left out of the next connect's
first round). No retry, no hearing check before a connect (W4-01).

Nothing here builds or sends a frame, retries a command or reads the lock:
it hands `_async_connect` a connected client, or raises. It is one part of
`LocklyLink`, which takes it in as a base class; the tries' records and their
ends are `link_connect.py`, the Sidecar's turn `link_sidecar.py`, the round's
arithmetic `race_plan.py`.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from dataclasses import replace as dataclass_replace
from typing import Any

from homeassistant.components import bluetooth
from homeassistant.core import callback

from . import race_plan
from .const import (
    BEAT_CUT_MARGIN_S,
    LEAD_LOCAL_S,
    LEAD_PROXY_S,
    LEAD_SIDECAR_S,
    LINE_LOOK_S,
    LINK_LANDING_S,
    QUIET_ADVERTS,
    RACE_ADVERTS,
    RACE_CUT_S,
    RACE_FLOOR_DBM,
    RACE_SIZE,
    RADIO_LINE_S,
    ROUND_WAIT_S,
    SIDECAR_ADVERTS,
    SIDECAR_GRACE_S,
    SIDECAR_TRY_MS,
    SIGMA_GUARD,
    SIGMA_LEAD_SHARE,
)
from .link_connect import PRESS_RACE, ConnectRun, TryRecord
from .link_errors import NotConnected
from .lock_beat import BEAT_S_DEFAULT
from .routing import Route, pin_supported, proxy_cuts, radio_kind, routed_client_class
from .sidecar import is_sidecar, sidecar_for


PASSED_OVER = "passed_over"
"""`_due`'s answer for a member whose tier's cut has already passed."""

TEST_SIDECAR = "test_sidecar"
"""Development only (owner, 2026-10-24, the lead test): a connect `purpose`
whose rounds ask the Sidecar tier alone. Nothing in the published
integration connects for it; the overlay's lead test does."""
TEST_RACE = "test_race"
"""Development only, as `TEST_SIDECAR`: rounds with no Sidecar, the race and
fill tiers alone, timed as a house without a Sidecar."""
PRESS_RACE_ROUNDS = 3
"""The rounds of a `PRESS_RACE` run (`link_connect.py`) while no command
waits on it. Owner, 2026-11-08 (DO-23, question 1: "Attempt = one round"):
three rounds of the race, then the run ends at the bound's exit."""
NO_SIDECAR = frozenset({TEST_RACE, PRESS_RACE})
"""The purposes whose rounds have no Sidecar tier while no command waits."""
LEADS = ("lead_sidecar_s", "lead_proxy_s", "lead_local_s")
"""The leads the development overlay may set (`set_leads_dev`)."""


@dataclass
class Member:
    """One radio in a round."""

    source: str | None
    """The radio; None for Home Assistant's own choice (`why` `ha`)."""
    name: str | None
    kind: str | None
    """`local`, `proxy`, `sidecar`, or None (Home Assistant's choice)."""
    why: str
    """`sidecar`, `unlock` (Auto Unlock's board), `race`, `fill`, `ha`."""
    rank: int = 0
    """Its place in the race's order (1 first); 0 for a Sidecar or `ha`."""
    score_s: float | None = None
    """The connect record's score (`radio_record.score`), None with none."""
    median_dbm: float | None = None
    """Its median signal of the lock over the window, None below three signals."""
    beats_heard: int = 0
    below_floor: bool = False
    """Asked from below `RACE_FLOOR_DBM` (a fill, or the lone racer)."""

    @property
    def key(self) -> str:
        return self.source or "ha#0"


@dataclass(frozen=True)
class LinePlace:
    """Where a link stood in its radio line, for a command whose link drops
    before its frame (owner, 2026-10-09, § 12.3). Taken when the link comes
    up, kept by each command that sees that link up (`QueuedCommand
    .link_place`), and used once, by the next connect: its first round leaves
    the radio that carried the link out (MS3-18)."""

    connect_id: str
    """The run that brought that link up."""
    round: int
    radios: frozenset[str]
    """The radios asked in that round, the carrier's included."""
    source: str | None
    """The radio that carried the link."""


@dataclass
class Round:
    """One round of the line as it runs: its plan and its members, which were
    sent, what was cut."""

    n: int
    plan: race_plan.RoundPlan
    sidecars: list[Member]
    race: list[Member]
    fill: list[Member]
    started: float
    """`time.monotonic()` when it was planned."""
    sent: set[str] = field(default_factory=set)
    """Members asked, or passed over (busy, nothing to ask)."""
    tries: list[TryRecord] = field(default_factory=list)
    sidecar_cut: bool = False
    race_cut: bool = False
    written: bool = False
    """The outcome record is written."""
    shift_s: float | None = None
    """A round on the time bounds is timed from the beat that let its first
    request go, not from its planning (MS3-06): set when its first request
    leaves, to the seconds every tier's times moved by (0.0: not moved). The
    move is to that beat's stamp, so the tier's other members go on the same
    beat, and the Sidecar's cut lands 1.5 s after that beat -- about 0.15 s
    sooner after the request itself, by the radio's learned delay (code
    review of Step MS-3, finding 7, owner 2026-10-24: the docs say so, the
    timing stays). None until then; a predicted round is never shifted."""
    busy: set[str | None] = field(default_factory=set)
    """The radios skipped as `busy` in this round, at its planning or at
    their turn (`radio_skipped`)."""
    view: frozenset[str] | None = None
    """The radios the line could ask when the round was planned: the
    Sidecars serving the lock and Home Assistant's radios holding it, busy or
    not. A round every member of which was busy is not followed by another
    until this or a busy radio changes (code review of Step MS-3, finding 6)."""

    @property
    def committed(self) -> bool:
        """The round's times are fixed: a predicted or `fast` round (the GSN
        burst flag) from its planning, a round on the time bounds from its first request.
        Until then no member is late, because the times are still to move."""
        return (self.plan.predicted or self.plan.reason == race_plan.FAST
                or self.shift_s is not None)

    @property
    def members(self) -> list[Member]:
        return self.sidecars + self.race + self.fill

    @property
    def cancels_sent(self) -> int:
        """Tries of this round cut from Home Assistant's side (at the
        Sidecar's or the race's cut, or at a win)."""
        return sum(1 for t in self.tries if t.outcome == "cut")

    @property
    def left_running(self) -> int:
        """Tries of this round that could not be cut (an older proxy's)."""
        return sum(1 for t in self.tries if t.outcome == "left_running")

    def tier_of(self, member: Member) -> race_plan.Tier:
        if member in self.sidecars and self.plan.sidecar is not None:
            return self.plan.sidecar
        if member in self.fill and self.plan.fill is not None:
            return self.plan.fill
        return self.plan.race


class RadioLineMixin:
    """The radio line, as rounds on the lock's beat.

    `_link_place` is where the link up now stood in its line (`LinePlace`),
    written by the connect when the link is published.

    **It never sends a frame.** It writes the run's tries (through
    `_start_try` and `_start_sidecar_turn`), `run.winner`, `run.place` and
    `run.fail_reason`.

    State it reads and other parts write: `_queued` and `_autolock_waiting`
    (their `expires`), `_lingering`, `_unlock_waiting`, `_unlock_sidecar`,
    `radio_record`, `heartbeat` (`predict`, `gsn_burst`, `beat_s`, `source`,
    `source_of`),
    `_radio_signals` (made by `_init_radio_line`; `link_connect.py` feeds
    it), the run's `last_beat` /
    `silent` (written by the heartbeat listeners `_new_run` holds), and
    `hass`, `address`, `logs`. It reads no Apple Home setting (Step W4,
    W4-04); `homekit_mode` is written into the round's record only.

    Host methods it calls: `_start_try`, `_leave_try`, `_log_try`,
    `_charge_failed_try`, `_heard_stamps`, `_cuttable`,
    `_unsubscribe_radio_signals` (`link_connect.py`), `_start_sidecar_turn`,
    `_sidecar_member_problem`, `_sidecar_turn_over` (`link_sidecar.py`),
    `_client_class`, `_proxy_slot_freed` (`link_radios.py`).

    Called from the connect (`_async_radio_line`, `_line_route`) and from
    `async_stop` (`_line_stopping`).
    """

    def _init_radio_line(self) -> None:
        """The state this part owns (one call in `LocklyLink.__init__`)."""
        self._lead_override: dict[str, float] = {}
        """Leads and the race's length set by the development overlay
        (`link_radio_line.set_leads_dev`, `set_race_adverts_dev`); empty is
        every one at its constant."""
        self._radio_signals: Any = None
        """The lock's recent signal per radio for the race's floor and its
        ranking (`radio_signals.RadioSignals`, Step MS-3), made at the first
        run's subscription and fed by the heartbeat's packets
        (`link_connect._subscribe_radio_signals`); None before."""
        self._radio_signals_unsub: Any = None
        """That subscription's undo; None while there is none
        (`link_connect._unsubscribe_radio_signals`)."""

    # ── The bound ──────────────────────────────────────────────────────────

    def _line_bound(self, run: ConnectRun) -> float:
        """The run's end on the loop clock: its start + `RADIO_LINE_S`, or a
        waiting command's own end, whichever is later. Read at every wake."""
        bound = run.loop_started + RADIO_LINE_S
        for waiting in (self._queued, self._autolock_waiting):
            if waiting is not None:
                bound = max(bound, waiting.expires)
        return bound

    # ── The round's numbers ────────────────────────────────────────────────

    @staticmethod
    def _race_consts() -> race_plan.RaceConsts:
        """`race_plan`'s numbers from this module's names, built per round
        so a test can patch them here (`patch_link`)."""
        return race_plan.RaceConsts(
            lead_sidecar_s=LEAD_SIDECAR_S, lead_proxy_s=LEAD_PROXY_S, lead_local_s=LEAD_LOCAL_S,
            sidecar_adverts=SIDECAR_ADVERTS, race_adverts=RACE_ADVERTS,
            quiet_adverts=QUIET_ADVERTS, beat_cut_margin_s=BEAT_CUT_MARGIN_S,
            sigma_guard=SIGMA_GUARD, sigma_lead_share=SIGMA_LEAD_SHARE,
            sidecar_grace_s=SIDECAR_GRACE_S, race_cut_s=RACE_CUT_S, round_wait_s=ROUND_WAIT_S,
            sidecar_try_s=SIDECAR_TRY_MS / 1000, beat_s_default=BEAT_S_DEFAULT,
            link_landing_s=LINK_LANDING_S)

    def _round_consts(self) -> race_plan.RaceConsts:
        """The round's numbers: `_race_consts`, with any lead or race length
        the development overlay set (`set_leads_dev`, `set_race_adverts_dev`)
        in place of its constant."""
        consts = self._race_consts()
        leads = self._lead_override
        return dataclass_replace(consts, **leads) if leads else consts

    @callback
    def set_leads_dev(self, by: str = "dev", **leads: float | None) -> None:
        """Development only (owner, 2026-10-24, the lead adjustment, route A
        of `plans/beat-page-race-view-20261024.md` Part 2): set a round's lead
        in place of its constant -- `lead_sidecar_s`, `lead_proxy_s`,
        `lead_local_s`, in seconds; None goes back to the constant. Taken at
        the next round planned; a round already planned keeps its own. Each
        change is written (`lead_changed`). Nothing in the published
        integration calls it."""
        current = dict(self._lead_override)
        defaults = self._race_consts()
        for name, value in leads.items():
            if name not in LEADS:
                raise ValueError(f"not a lead: {name}")
            old = current.get(name, getattr(defaults, name))
            if value is None:
                current.pop(name, None)
            else:
                current[name] = float(value)
            new = current.get(name, getattr(defaults, name))
            if new != old:
                self.logs("lead_changed", lead=name, old_s=old, new_s=new, by=by,
                          constant=value is None)
        self._lead_override = current

    @callback
    def set_race_adverts_dev(self, adverts: int | None, by: str = "dev") -> None:
        """Development only (owner, 2026-10-25: "race for 3 adverts might be
        too short [...] Maybe up to 4 or 5";
        `plans/race-length-and-devices-20261026.md` Part 1): how many adverts
        the race has, in place of `RACE_ADVERTS`; None goes back to it. The
        race's cut, the quiet beat and the next round follow from it
        (`race_plan`); a round with no prediction keeps its time bound. Taken
        at the next round planned, as a lead is; a change is written
        (`race_adverts_changed`). Nothing in the published integration calls
        it."""
        if adverts is not None and int(adverts) < 1:
            raise ValueError(f"the race needs at least one advert: {adverts}")
        current = dict(self._lead_override)
        default = self._race_consts().race_adverts
        old = current.get("race_adverts", default)
        if adverts is None:
            current.pop("race_adverts", None)
        else:
            current["race_adverts"] = int(adverts)
        new = current.get("race_adverts", default)
        if new != old:
            self.logs("race_adverts_changed", old=old, new=new, by=by,
                      constant=adverts is None)
        self._lead_override = current

    # ── Who is in the round ────────────────────────────────────────────────

    def _unlock_board(self, purpose: str) -> str | None:
        """Auto Unlock's door board, first in its own connect (owner,
        2026-10-03)."""
        if (purpose == "command" and self._unlock_waiting
                and is_sidecar(self._unlock_sidecar)):
            return self._unlock_sidecar
        return None

    def _line_sidecars(self, purpose: str, leave_out: set[str]) -> list[Member]:
        """The Sidecar tier: the boards online, serving this lock and not said
        by their card to serve no lock (`sidecars_serving`), Auto Unlock's
        door board first (MS3-10). `leave_out`: the board that carried the
        link that dropped (MS3-18)."""
        from .sidecar_card import sidecars_serving

        wanted: list[str] = []
        unlock = self._unlock_board(purpose)
        if unlock:
            wanted.append(unlock)
        try:
            for source in sidecars_serving(self.hass, self.address):
                if source not in wanted:
                    wanted.append(source)
        except Exception:  # noqa: BLE001 - a card is not ours to break
            pass
        found: list[Member] = []
        for source in wanted:
            if source in leave_out or self._sidecar_member_problem(source) is not None:
                continue
            board = sidecar_for(self.hass, source)
            found.append(Member(source, board.name if board is not None else None,  # type: ignore[union-attr]
                                "sidecar", "unlock" if source == unlock else "sidecar"))
        return found

    def _ha_radios(self) -> dict[str, Any]:
        """Home Assistant's connectable radios holding a record of the lock,
        by source: each radio's `BluetoothScannerDevice` (`scanner`,
        `advertisement`). Its own staleness rule decides; no hearing check of
        ours (W4-01)."""
        ha: dict[str, Any] = {}
        try:
            for device in bluetooth.async_scanner_devices_by_address(
                    self.hass, self.address, connectable=True):
                ha.setdefault(device.scanner.source, device)
        except Exception:  # noqa: BLE001 - nothing known is Home Assistant's choice
            ha = {}
        return ha

    def _line_view(self, purpose: str) -> frozenset[str]:
        """The radios the line could ask now, busy or not: the Sidecars
        serving the lock and Home Assistant's radios holding it (`Round.view`).
        Writes nothing."""
        sidecars = {m.source for m in self._line_sidecars(purpose, set()) if m.source}
        return frozenset(sidecars | set(self._ha_radios()))

    def _race_group(self, run: ConnectRun, rnd: int, leave_out: set[str],
                    has_sidecar: bool, busy: set[str | None]
                    ) -> tuple[list[Member], list[Member]]:
        """The race tier and the fill tier for one round (MS3-08, MS3-09).

        A radio qualifies with a median signal over the window at or above
        the floor (at least three signals); the three are ranked by the
        connect record's score, those with none after, by beats heard. The
        empty places are filled from the rest, best heard first. A radio still
        out on a try (`busy`) is skipped and said so; the one that carried the
        link that dropped is left out (MS3-18). With no routing seam, or no
        radio known, one try of Home Assistant's own choice (MS3-25). `busy`
        collects the radios skipped as busy."""
        ha = self._ha_radios()
        try:
            pinning = bool(ha) and pin_supported()
        except ImportError:
            pinning = False  # `_client_class` says so, once
        if not pinning:
            return [Member(None, None, None, "ha")], []
        signals = self._radio_signals
        heartbeat = self.heartbeat
        labels: dict[str, str] = {}
        if signals is not None and heartbeat is not None:
            for label in signals.labels():
                source = heartbeat.source_of(label)
                if source:
                    labels.setdefault(source, label)

        def median(source: str) -> float | None:
            label = labels.get(source)
            return signals.median_dbm(label) if signals is not None and label else None

        def beats(source: str) -> int:
            label = labels.get(source)
            return signals.beats_heard(label) if signals is not None and label else 0

        def heard_rssi(source: str) -> float:
            # The radio's own current reading of the lock, as Home Assistant
            # holds it: the stand-in for a median when the window has none
            # for this radio (right after a start), so ties break on signal
            # rather than on name.
            rssi = getattr(ha[source].advertisement, "rssi", None)
            return float(rssi) if isinstance(rssi, (int, float)) else float("-inf")

        candidates: list[str] = []
        for source in ha:
            if source in leave_out:
                continue
            if self._busy(run, source):
                self.logs("radio_skipped", connect_id=run.connect_id, source=source,
                          radio=ha[source].scanner.name, reason="busy", round=rnd)
                busy.add(source)
                continue
            candidates.append(source)
        now = time.time()
        scores = {s: self.radio_record.score(s, now) for s in candidates}
        qualified = [s for s in candidates
                     if (m := median(s)) is not None and m >= RACE_FLOOR_DBM]
        qualified.sort(key=lambda s: (scores[s] is None, scores[s] or 0.0, -beats(s),
                                      -heard_rssi(s), s))
        rest = [s for s in candidates if s not in qualified]
        rest.sort(key=lambda s: (-beats(s), median(s) is None, -(median(s) or 0.0),
                                 -heard_rssi(s), s))

        def member(source: str, why: str, rank: int) -> Member:
            scanner = ha[source].scanner
            return Member(source, scanner.name, radio_kind(scanner), why, rank=rank,
                          score_s=scores[source], median_dbm=median(source),
                          beats_heard=beats(source), below_floor=source in rest)

        race = [member(s, "race", i + 1) for i, s in enumerate(qualified[:RACE_SIZE])]
        empty = RACE_SIZE - len(race)
        fill_from = rest[:max(0, empty)]
        if not race and fill_from and not has_sidecar:
            # Nothing qualifies and no Sidecar: the best-heard races alone
            # from the first advert (MS3-09).
            race = [member(fill_from[0], "race", 1)]
            fill_from = fill_from[1:]
        fill = [member(s, "fill", len(race) + i + 1) for i, s in enumerate(fill_from)]
        return race, fill

    # ── Carrying on after a drop (owner, 2026-10-09, § 12.3) ───────────────

    def _take_line_place(self) -> LinePlace | None:
        """For a new run: where the link a waiting command saw up stood, if
        that link has dropped with its frame not built -- spot 1's, else the
        auto-lock's in spot 2. Taken once: a run that goes on to fail does
        not hand it to the next, which starts from the front."""
        place = None
        for q in (self._queued, self._autolock_waiting):
            if q is not None:
                place = place or q.link_place
                q.link_place = None
        return place

    @staticmethod
    def _line_place(run: ConnectRun, tr: TryRecord, rd: Round | None) -> LinePlace:
        """Where `tr`, the winner, stands: the round and the radios it asked,
        the carrier's included."""
        radios = {t.source for t in (rd.tries if rd is not None else []) if t.source}
        if tr.source:
            radios.add(tr.source)
        return LinePlace(run.connect_id, rd.n if rd is not None else tr.round,
                         frozenset(radios), tr.source)

    # ── The tries ──────────────────────────────────────────────────────────

    def _busy(self, run: ConnectRun, source: str | None) -> bool:
        """Is this radio still out on a try -- one of this run's still
        running (a left one runs out on an older proxy), or an earlier run's
        (`_lingering`)? `None` asks for Home Assistant's choice with no radio
        known: busy while a try whose radio was never known is still out,
        which could be any radio -- a proxy among them, never to be asked
        twice (the 2026.9.1 rule)."""
        # By where each try runs now, not the key it lingered under: the
        # library can route a try again on a transient error (verification
        # of step 2, finding 2).
        lingering = list(self._lingering.values())
        if source is None:
            return (any(t.source is None for t in lingering)
                    or any(t.running and t.source is None for t in run.tries))
        if any(t.source == source for t in lingering):
            return True
        return any(t.running and t.source == source for t in run.tries)

    def _turn_class(self, member: Member, every: set[str]) -> tuple[type, str | None, bool]:
        """The client class for a try over Home Assistant's radios, the
        radio it is meant for, and whether it records its route. A radio is
        pinned with every other radio left out, so the wrapper cannot route
        its try elsewhere (MS3-25); Home Assistant's choice is routed as it
        always was (`_client_class`)."""
        if member.source is not None:
            cls = routed_client_class(member.source,
                                      exclude=frozenset(every - {member.source}))
            return cls, member.source, True
        cls = self._client_class()
        return cls, None, hasattr(cls, "lockly_preferred_source")

    def _ask(self, run: ConnectRun, rd: Round, member: Member, trigger: str,
             every: set[str], now: float, waited: float | None) -> TryRecord | None:
        """Send `member`'s request in its tier. None when there is nothing to
        ask (no radio holding a record of the lock at all), which ends the run
        at once when the member is alone in the round (`no_radio`, as a
        connect with no radio always has).

        `connect_try_started` says what let the request go: `trigger` `beat`
        (the predicted advert less the lead), `fast` (the GSN burst flag,
        at once), `heard` (no prediction: a beat stamped from the tier's
        earliest moment, `waited_s` after it), `start` (the run's first ask)
        or `bound` (the run's bound, with no beat heard)."""
        tier = rd.tier_of(member)
        plan = rd.plan
        if member.kind == "sidecar":
            timeout_ms = None
            if plan.predicted:
                # The board ends its own attempt at the tier's cut (MS3-24).
                timeout_ms = max(1, round((tier.cut_at - now) * 1000))
            tr = self._start_sidecar_turn(run, member.source, member.name,  # type: ignore[arg-type]
                                          member.why, timeout_ms=timeout_ms)
        else:
            cls, source, recorded = self._turn_class(member, every)
            try:
                tr = self._start_try(run, cls, member.why, source, recorded)
            except NotConnected:
                if len(rd.members) == 1:
                    run.fail_reason = "no_radio"
                    # The round is over with nothing sent: its pair ends.
                    self._log_round_outcome(run, rd, "failed")
                    raise
                return None
            if member.source is not None:
                tr.kind = member.kind
                tr.name = member.name
        tr.round = rd.n
        tr.key = member.key
        tr.tier = tier.kind
        tr.target_beat = tier.target_beat
        tr.cut_at = tier.cut_at
        if tier.advert_at is not None:
            tr.lead_s = round(tier.advert_at - now, 3)
        rd.tries.append(tr)
        self.logs("connect_try_started", connect_id=run.connect_id,
                  **{"try": tr.n}, round=tr.round, tier=tr.tier, source=tr.source,
                  kind=tr.kind, trigger=trigger, target_beat=tr.target_beat,
                  lead_s=tr.lead_s, device=tr.device,
                  sigma_ms=(None if plan.sigma_s is None else round(plan.sigma_s * 1000, 1)),
                  cut_at_s=round(tier.cut_at - run.started, 3),
                  waited_s=None if waited is None else round(waited, 3))
        return tr

    @callback
    def _line_stopping(self) -> None:
        """`async_stop`: the run going round looks at once, and stops; a late
        link kept for a waiting command is let go; the race's signal window
        stops hearing the heartbeat."""
        run = self._connect_run
        if run is not None:
            run.wake.set()
        self._drop_parked_late()
        self._unsubscribe_radio_signals()

    # ── The rounds ─────────────────────────────────────────────────────────

    def _plan_round(self, run: ConnectRun, purpose: str, n: int, leave_out: set[str],
                    first_beat: int | None, resume_after: str | None) -> Round:
        """Plan round `n` from a fresh prediction and write its `race_round`
        record. The lone round after a drop leaves the carrier out; a round
        that would then have nobody runs from the front instead."""
        heartbeat = self.heartbeat
        now = time.monotonic()
        prediction = None
        fast = False
        if heartbeat is not None:
            try:
                prediction = heartbeat.predict(now)
            except Exception:  # noqa: BLE001 - the heartbeat must never stop a connect
                prediction = None
            fast = self._gsn_burst_on()
        busy: set[str | None] = set()
        # The lead test's tier alone, or the connect press's race with no
        # Sidecar (`PRESS_RACE`), until a command is waiting on the run.
        only = (purpose if purpose in (TEST_SIDECAR, *NO_SIDECAR)
                and not run.command_waiting.is_set() else None)
        sidecars = [] if only in NO_SIDECAR else self._line_sidecars(purpose, leave_out)
        race, fill = self._race_group(run, n, leave_out, bool(sidecars), busy)
        if leave_out and not (sidecars or race or fill):
            sidecars = [] if only in NO_SIDECAR else self._line_sidecars(purpose, set())
            race, fill = self._race_group(run, n, set(), bool(sidecars), busy)
        if only == TEST_SIDECAR:
            race, fill = [], []
        plan = race_plan.plan_round(
            now, prediction, has_sidecar=bool(sidecars),
            race_kinds=[m.kind or "proxy" for m in race],
            fill_kinds=[m.kind or "proxy" for m in fill],
            fast=fast, first_beat=first_beat, consts=self._round_consts())
        rd = Round(n, plan, sidecars, race, fill, now, busy=busy,
                   view=self._line_view(purpose))
        self._log_round(run, rd, resume_after)
        return rd

    @staticmethod
    def _press_race_capped(run: ConnectRun, purpose: str, n: int, rd: Round | None) -> bool:
        """The connect press's race has run its `PRESS_RACE_ROUNDS` rounds,
        the last one over, with no command waiting on the run (plan B
        DO-2). One that joins lifts the cap: its own end bounds the run."""
        return (purpose == PRESS_RACE and rd is None and n >= PRESS_RACE_ROUNDS
                and not run.command_waiting.is_set())

    def _gsn_burst_on(self) -> bool:
        """The heartbeat's GSN burst flag (`gsn_burst`, Step BF), False with
        no heartbeat or one that cannot say. Reads only; never raises."""
        heartbeat = self.heartbeat
        if heartbeat is None:
            return False
        try:
            return bool(heartbeat.gsn_burst())
        except Exception:  # noqa: BLE001 - the heartbeat must never stop a connect
            return False

    def _open_wait_until(self, run: ConnectRun, loop_now: float, past_bound: bool, *,
                         first: bool) -> float | None:
        """Round 1 of a run whose connect waited out a burst hold that ended
        `open` (`run.open_at`, BF-21): planned on the GSN burst flag. With
        the flag on it is planned now (`_plan_round` reads it: `fast`); else
        the line waits for it -- the run's burst listener wakes it -- until
        one beat after the open (`run.open_at` + the heartbeat's `beat_s()`),
        and then plans as today. Never past the run's bound (the wait is
        inside it). Only with a heartbeat on the callback, where Home
        Assistant's radios can raise the flag: with no heartbeat, one that
        never started, or one that cannot give its beat, round 1 is planned
        now (owner, 2026-11-04). Returns the loop time to wait until, or None: plan
        round 1 now. Writes `run.open_wait_s` when it returns None (0.0 when
        the flag was on at the first look, or there was nothing to wait
        for); None at once for every other run. Never raises."""
        if run.open_at is None or run.open_wait_s is not None:
            return None
        heartbeat = self.heartbeat
        try:
            heard = heartbeat is not None and heartbeat.source == "callback"
            beat = float(heartbeat.beat_s()) if heard else None
        except Exception:  # noqa: BLE001 - the heartbeat must never stop a connect
            beat = None
        if beat is None:
            run.open_wait_s = 0.0
            return None
        flag = self._gsn_burst_on()
        until = run.open_at + beat
        if not flag and not past_bound and loop_now < until:
            return until
        run.open_wait_s = 0.0 if flag and first else round(max(0.0, loop_now - run.open_at), 2)
        return None

    def _log_round(self, run: ConnectRun, rd: Round, resume_after: str | None) -> None:
        """The round as planned (`race_round`): its tiers' times from the
        run's start, the Sidecar, the race in rank order (the fill marked)."""
        plan = rd.plan
        t0 = run.started

        def at(t: float | None) -> float | None:
            return None if t is None else round(t - t0, 3)

        sidecar = None
        if plan.sidecar is not None and rd.sidecars:
            sidecar = {"source": rd.sidecars[0].source, "name": rd.sidecars[0].name,
                       "target_beat": plan.sidecar.target_beat,
                       "send_at_s": at(plan.sidecar.send_at), "cut_at_s": at(plan.sidecar.cut_at)}
        self.logs("race_round", connect_id=run.connect_id, round=rd.n,
                  homekit_mode=self.homekit_mode, resume_after=resume_after,
                  race_adverts=self._round_consts().race_adverts,
                  bound_s=round(self._line_bound(run) - run.loop_started, 2),
                  predicted=plan.predicted, reason=plan.reason,
                  fast_by="gsn_burst" if plan.reason == race_plan.FAST else None,
                  open_wait_s=run.open_wait_s if rd.n == 1 else None,
                  interval_ms=None if plan.interval_s is None else round(plan.interval_s * 1000, 1),
                  sigma_ms=None if plan.sigma_s is None else round(plan.sigma_s * 1000, 1),
                  sidecar=sidecar,
                  race=[{"source": m.source, "name": m.name, "kind": m.kind, "rank": m.rank,
                         "tier": "fill" if m in rd.fill else "race",
                         "score_s": m.score_s, "median_dbm": m.median_dbm,
                         "beats_heard": m.beats_heard, "fill": m.below_floor,
                         "cut": (None if m.kind is None else m.kind == "local"
                                 or proxy_cuts(self.hass, m.source))}
                        for m in rd.race + rd.fill],
                  target_beat=plan.race.target_beat, send_at_s=at(plan.race.send_at),
                  cut_at_s=at(plan.race.cut_at),
                  fill_target_beat=None if plan.fill is None else plan.fill.target_beat,
                  fill_send_at_s=None if plan.fill is None else at(plan.fill.send_at),
                  quiet_beat=plan.quiet_beat, quiet_until_s=at(plan.quiet_until))

    def _log_round_outcome(self, run: ConnectRun, rd: Round | None, outcome: str,
                           winner: TryRecord | None = None, *, late: bool = False,
                           link_at: float | None = None) -> None:
        """The round's end (`race_round` with `outcome`): `connected` (the
        winner, its tier, `link_s` from its request, `landed_beat` from the
        target on the round's grid, MS3-35), `cut` (the race's cut passed
        with tries still out), `failed` (every try ended by itself before
        it), `bound` or `stopping`. `cancels_sent` counts the cuts this round
        issued, `left_running` the tries it could not cut."""
        if rd is None or rd.written:
            return
        rd.written = True
        landed = None
        link_s = None
        if winner is not None:
            link_s = round((link_at or time.monotonic()) - winner.started, 3)
            if winner in rd.tries and rd.plan.predicted:
                landed = race_plan.landed_beat(rd.plan.prediction, link_at or time.monotonic(),
                                               winner.target_beat, LINK_LANDING_S)
        self.logs("race_round", connect_id=run.connect_id, round=rd.n, outcome=outcome,
                  winner=None if winner is None else {
                      "source": winner.source, "tier": winner.tier, "try": winner.n,
                      "round": winner.round},
                  late=late, link_s=link_s, landed_beat=landed,
                  shifted_s=None if rd.plan.predicted else (rd.shift_s or 0.0),
                  cancels_sent=rd.cancels_sent, left_running=rd.left_running,
                  seconds=round(time.monotonic() - rd.started, 3))

    def _cut_try(self, tr: TryRecord, why: str) -> None:
        """Cut one of the round's tries (`sidecar_cut` / `race_cut`), never
        charged: a cut is not a failure. An older proxy's is left to run out
        (`left_running`) and may still win inside the run."""
        if tr.running:
            self._leave_try(tr, why)

    def _due(self, run: ConnectRun, rd: Round, member: Member, now: float,
             past_bound: bool) -> tuple[str, float | None] | None:
        """May `member`'s request leave now? The trigger and, for a heard
        beat, how long after the tier's earliest moment it came; None: not
        yet. With a prediction (or the GSN burst flag) the time alone decides;
        without one the first beat stamped from that moment does, the run's
        first ask going at once -- and, with no Sidecar, every request of
        round 1's race tier with it (MS3-06, MS3-52) -- and the bound sending
        round 1's rest with no beat (W4's offered first round)."""
        tier = rd.tier_of(member)
        send_at = tier.send_at_for(member.kind or "proxy")
        reason = rd.plan.reason
        # No member is sent once its tier's cut has passed: it would be
        # cut in the same wake. Counted as passed over.
        late = rd.committed and now >= tier.cut_at
        if reason in (race_plan.BEAT, race_plan.FAST):
            if now < send_at:
                return None
            if late:
                return PASSED_OVER, None
            return ("beat" if reason == race_plan.BEAT else "fast"), None
        if not run.tries or (rd.n == 1 and rd.plan.sidecar is None
                             and tier is rd.plan.race):
            return ("start", None) if now >= send_at else None
        if past_bound and rd.n == 1 and not any(t.running for t in rd.tries):
            # Past the bound the first round is still offered, as it always
            # was: its rest is asked with no beat wait, each as the one
            # before it ends; then the bound ends the run.
            return "bound", None
        if now < send_at:
            return None
        if late:
            return PASSED_OVER, None
        beat = run.last_beat
        if beat is not None and beat.stamp >= send_at:
            return "heard", beat.stamp - send_at
        return None

    def _waiting_on_busy(self, run: ConnectRun, purpose: str, rd: Round) -> bool:
        """Does the line stay in `rd` past its end rather than plan another?
        Yes while the round asked nobody because every member it had was
        busy (at least one radio skipped `busy`), every radio it skipped is
        still busy, and the radios the line could ask are the ones it could
        when the round was planned (code review of Step MS-3, finding 6,
        owner 2026-10-24: "no new round"). A new round would be the same
        round, records and all. A freed radio, or one come into or gone out
        of hearing, ends the wait at the next wake, and the next round asks
        it. Writes nothing."""
        if rd.tries or not rd.busy or rd.view is None:
            return False
        if any(m.source not in rd.busy for m in rd.members):
            return False
        if not all(self._busy(run, source) for source in rd.busy):
            return False
        return self._line_view(purpose) == rd.view

    def _shift_round(self, rd: Round, delta: float) -> None:
        """Time a round on the time bounds from the beat that let its first
        request go (MS3-06): every tier's `send_at` and `cut_at` and the quiet
        end move by `delta`, so the Sidecar has its grace alone and each tier
        its own length after the beat that let it go. `delta` runs to that
        beat's stamp (the copy's arrival less its radio's learned delay), so
        the tier's other members go on the same beat; the Sidecar's cut is
        1.5 s after that beat, about 0.15 s less after the request itself
        (code review of Step MS-3, finding 7: kept, the docs say so). Cuts not
        yet made are set again, since nothing was out to cut. The planned
        `race_round` record is not rewritten; the outcome record says
        `shifted_s`."""
        rd.shift_s = round(delta, 3)
        if delta <= 0:
            return
        plan = rd.plan

        def moved(tier: race_plan.Tier | None) -> race_plan.Tier | None:
            if tier is None:
                return None
            return dataclass_replace(tier, send_at=tier.send_at + delta,
                                     cut_at=tier.cut_at + delta)

        rd.plan = dataclass_replace(
            plan, sidecar=moved(plan.sidecar), race=moved(plan.race),  # type: ignore[arg-type]
            fill=moved(plan.fill), quiet_until=plan.quiet_until + delta)
        rd.sidecar_cut = False
        rd.race_cut = False

    async def _async_radio_line(self, run: ConnectRun, purpose: str) -> Any:
        """Go round in rounds until a radio connects or the bound passes.

        Each round is planned from a fresh prediction (`_plan_round`); its
        tiers' requests leave at their times (`_due`), the Sidecar's and the
        race's cuts land at theirs, the quiet advert passes, and the next
        round is planned. Whichever try connects first is the link; the
        others are left then (`_line_won`). Every wake does bounded work and
        recomputes its next wait; nothing spins."""
        run.phase = "line"
        place = run.resume
        leave_out = {place.source} if place is not None and place.source else set()
        resume_after = place.source if place is not None else None
        rd: Round | None = None
        n = 0
        first_beat: int | None = None
        last: BaseException | None = None
        open_looked = False
        """Round 1 after an open has had its first look at the flag (BF-24)."""
        try:
            while True:
                # Tries that ended: a winner, or a failure. A try the round
                # left running is still one of them.
                for tr in [t for t in run.tries if t.task is not None and t.task.done()
                           and t.outcome in (None, "left_running")]:
                    task = tr.task
                    if task.cancelled():  # type: ignore[union-attr]
                        # Not cut by us (a cut try's outcome is `cut`): the
                        # connect itself is being torn down.
                        raise asyncio.CancelledError()
                    err = task.exception()  # type: ignore[union-attr]
                    if err is None:
                        link_at = time.monotonic()
                        run.place = self._line_place(run, tr, rd)
                        landed = None
                        if rd is not None and tr in rd.tries and rd.plan.predicted:
                            landed = race_plan.landed_beat(rd.plan.prediction, link_at,
                                                           tr.target_beat, LINK_LANDING_S)
                        client = self._line_won(run, tr, task.result(), landed_beat=landed)  # type: ignore[union-attr]
                        self._log_round_outcome(run, rd, "connected", tr, link_at=link_at)
                        return client
                    self._write_failed_try(run, tr, err)
                    last = err
                if run.late:
                    tr, client = run.late.pop(0)
                    run.place = self._line_place(run, tr, rd)
                    client = self._line_won(run, tr, client, late=True)
                    self._log_round_outcome(run, rd, "connected", tr, late=True)
                    return client
                if self._stopping:
                    # The link is unloading: a connect it does not own (a
                    # read's) asks no more radios (radio review, finding 5).
                    self._log_round_outcome(run, rd, "stopping")
                    run.fail_reason = "stopping"
                    raise NotConnected(f"{self.name} is stopping; no radio asked")
                now = time.monotonic()
                loop_now = self._loop.time()
                # A Sidecar's board that has not answered by its own bound
                # plus the answer's slack: cut and told to let go, as an
                # unanswered call always was (W4-03), charged to it.
                for tr in [t for t in run.tries if t.running and t.kind == "sidecar"
                           and t.outcome is None and t.answer_by is not None and loop_now >= t.answer_by]:
                    self._leave_try(tr, "unanswered", charged=True)
                    self._sidecar_turn_over(tr)
                bound = self._line_bound(run)
                # The connect press's race ends after its rounds (plan B
                # DO-2), at the bound's exit below; a command waiting on the
                # run lifts the cap.
                capped = self._press_race_capped(run, purpose, n, rd)
                past_bound = loop_now >= bound or capped
                # Round 1 is offered once planned and every member asked or
                # skipped (or the round over); a bound already past when the
                # run starts still offers it, W4's offered first round
                # (MS3-54), and only then ends the run.
                offered = n > 1 or (n == 1 and (
                    rd is None or all(m.key in rd.sent for m in rd.members)))
                if past_bound and offered and not any(
                        t.running and not t.left for t in run.tries):
                    # The bound (or the waiting command's own end) ends the
                    # run, W4's rule (MS3-14, MS3-51): a try `left_running`
                    # (a pre-2026.10.0 proxy left at `race_cut`) does not
                    # hold it; `_end_run` lets it linger, its late link
                    # parked or dropped. A try the round has not yet cut is
                    # still waited for (at most to its cut).
                    # The last try's own error, as a connect has always
                    # raised (setup and the reconnect read it); none tried
                    # at all is "not connected".
                    self._log_round_outcome(run, rd, "bound")
                    run.fail_reason = "bound"
                    raise last or NotConnected(
                        f"{self.name}: no radio connected in {n} rounds" if capped else
                        f"{self.name}: no radio connected within "
                        f"{bound - run.loop_started:.0f} s")
                # Round 1 after an open waits for the GSN burst flag, at most
                # one beat after the open and never past the bound (BF-21).
                open_until: float | None = None
                if rd is None and n == 0:
                    open_until = self._open_wait_until(run, loop_now, past_bound,
                                                       first=not open_looked)
                    open_looked = True
                if rd is None and (not past_bound or n == 0) and open_until is None:
                    n += 1
                    run.rounds = n
                    rd = self._plan_round(run, purpose, n, leave_out, first_beat, resume_after)
                    leave_out, resume_after = set(), None
                if rd is not None:
                    plan = rd.plan
                    # The tiers' requests, each at its own moment. The race's
                    # are not sent once the Sidecar's link is up: a win is
                    # taken at the top of the loop before anything is sent.
                    every: set[str] | None = None
                    for member in rd.members:
                        if member.key in rd.sent or (past_bound and rd.n > 1):
                            continue
                        due = self._due(run, rd, member, now, past_bound)
                        if due is None:
                            continue
                        rd.sent.add(member.key)
                        if due[0] == PASSED_OVER:
                            # Its tier's cut had passed: asking it would cut
                            # it in the same wake (MS3-06). Said, so a
                            # round that asked nobody for this reason does
                            # not read as one whose tries all failed (code
                            # review of Step MS-3, finding 10).
                            self.logs("radio_skipped", connect_id=run.connect_id,
                                      source=member.source, radio=member.name,
                                      reason=PASSED_OVER, round=rd.n)
                            continue
                        if self._busy(run, member.source):
                            self.logs("radio_skipped", connect_id=run.connect_id,
                                      source=member.source, radio=member.name,
                                      reason="busy", round=rd.n)
                            rd.busy.add(member.source)
                            continue
                        if every is None:
                            every = set(self._heard_stamps())
                        trigger, waited = due
                        if rd.shift_s is None and not rd.plan.predicted \
                                and rd.plan.reason != race_plan.FAST:
                            # The first request of a round on the time
                            # bounds leaves: the round is timed from it. The
                            # beat that let it go is the moment (its stamp,
                            # so the tier's other members see it too).
                            self._shift_round(rd, waited if trigger == "heard" and waited else 0.0)
                        self._ask(run, rd, member, trigger, every, now, waited)
                    plan = rd.plan
                    # The cuts, just before the advert the next tier wants
                    # (MS3-12), never charged.
                    if plan.sidecar is not None and not rd.sidecar_cut and now >= plan.sidecar.cut_at:
                        rd.sidecar_cut = True
                        for tr in [t for t in rd.tries if t.tier == race_plan.SIDECAR]:
                            self._cut_try(tr, "sidecar_cut")
                    if not rd.race_cut and now >= plan.race.cut_at:
                        rd.race_cut = True
                        for tr in list(rd.tries):
                            self._cut_try(tr, "race_cut")
                    # The quiet advert passed: the round is over (`cut` with
                    # tries cut or left, else `failed`: every try ended by
                    # itself) and the next is planned from a fresh
                    # prediction, never targeting the quiet beat (MS3-38) --
                    # unless every member was busy and nothing has changed:
                    # then the line stays in this round, looking round
                    # (`_waiting_on_busy`).
                    if (rd.race_cut and now >= plan.quiet_until
                            and not self._waiting_on_busy(run, purpose, rd)):
                        self._log_round_outcome(
                            run, rd, "cut" if rd.cancels_sent or rd.left_running else "failed")
                        first_beat = plan.next_beat
                        rd = None
                        continue
                running = [t.task for t in run.tries if t.running]
                waiter = asyncio.ensure_future(run.wake.wait())
                # Wake at the bound, at the next request's moment, at a cut,
                # at the quiet advert's end, at a Sidecar's answer bound, at
                # a try's end, at a beat or a silence (`run.wake`), and every
                # look round. Past the bound a try still out is waited for at
                # the look round's pace, never spun on.
                timeout = LINE_LOOK_S
                if bound > loop_now:
                    timeout = min(timeout, bound - loop_now)
                if open_until is not None:
                    timeout = min(timeout, open_until - loop_now)
                if rd is not None:
                    plan = rd.plan
                    for member in rd.members:
                        if member.key not in rd.sent:
                            at = rd.tier_of(member).send_at_for(member.kind or "proxy")
                            if at > now:
                                timeout = min(timeout, at - now)
                    if plan.sidecar is not None and not rd.sidecar_cut and plan.sidecar.cut_at > now:
                        timeout = min(timeout, plan.sidecar.cut_at - now)
                    if not rd.race_cut and plan.race.cut_at > now:
                        timeout = min(timeout, plan.race.cut_at - now)
                    if rd.race_cut and plan.quiet_until > now:
                        timeout = min(timeout, plan.quiet_until - now)
                for tr in run.tries:
                    if tr.running and tr.answer_by is not None and tr.answer_by > loop_now:
                        timeout = min(timeout, tr.answer_by - loop_now)
                try:
                    await asyncio.wait({*running, waiter}, timeout=max(0.0, timeout),  # type: ignore[arg-type]
                                       return_when=asyncio.FIRST_COMPLETED)
                finally:
                    waiter.cancel()
                    run.wake.clear()
        except asyncio.CancelledError:
            self._log_round_outcome(run, rd, "stopping")
            for tr in run.tries:
                if tr.running:
                    self._leave_try(tr, "connect_over")
            raise

    def _line_won(self, run: ConnectRun, tr: TryRecord, client: Any, *,
                  late: bool = False, landed_beat: int | None = None) -> Any:
        """`tr` brought the link up: every other try is left (`won`)."""
        tr.won = True
        run.winner = tr
        if late:
            waiting = self._queued or self._autolock_waiting
            self.logs("connect_try_late", connect_id=tr.run.connect_id, **{"try": tr.n},
                      source=tr.source, radio=tr.name,
                      seconds=round(time.monotonic() - tr.started, 2),
                      outcome="used", used_by=getattr(waiting, "command_id", None),
                      used_in=run.connect_id,
                      slot_freed=self._proxy_slot_freed(tr.source, tr.kind))
        else:
            self._log_try(tr, "connected", landed_beat=landed_beat)
        for other in run.tries:
            if other is tr:
                continue
            if other.running:
                self._leave_try(other, "won")
            elif (other.task is not None and other.task.done()
                    and not other.task.cancelled()
                    and other.outcome in (None, "left_running")
                    and other.task.exception() is not None):
                # Failed in the same wake as the winner: written up and
                # charged as the top of the line's loop would have.
                self._write_failed_try(run, other, other.task.exception())  # type: ignore[arg-type]
            else:
                # Came up in the same wake as the winner (overlapping tries):
                # a client nobody owns, let go here.
                self._release_finished_try(other)
        return client

    def _write_failed_try(self, run: ConnectRun, tr: TryRecord, err: BaseException) -> None:
        """A try that ended with an error: written `failed` and charged. A
        try we left is not charged: it ran on past the point we stopped
        waiting for it. One that failed inside a declared silence of the
        heartbeat is charged to nobody: a silent lock says nothing about the
        radio (W4-06)."""
        if tr.left:
            charged = False
        elif run.silent:
            charged, tr.uncharged = False, "silent"
        else:
            charged = self._charge_failed_try(tr, err)
        self._log_try(tr, "failed", err, charged=charged)

    def _line_route(self, run: ConnectRun, client: Any) -> Route | None:
        """The winner's route: a Sidecar's, or the routed client's."""
        tr = run.winner
        sidecar = getattr(client, "sidecar", None)
        if tr is not None and tr.kind == "sidecar" and sidecar is not None:
            return Route(source=sidecar.source, name=sidecar.name)
        return getattr(client, "lockly_route", None)


__all__ = ["LinePlace", "Member", "RadioLineMixin", "Round"]
