"""One round of the radio race, timed to the lock's beat (Step MS-3).

**What it is.** The radio line asks for a link in rounds. In a round the
lock's own door Sidecar has the first adverts to itself, then Home Assistant's
best radios race on the next ones, then one advert is left quiet (the owner's
direction, 2026-10-23: "the rounds on the lock's beat"). This module works
out, for one round, when each tier's connect requests leave and when whatever
is still trying is cut. It is arithmetic only: the clock's prediction
(`lock_heartbeat.Prediction`) and the constants in, a `RoundPlan` out. Nothing here reads a clock, imports Home
Assistant, connects, sends or waits; the line does all of that from the plan.

**With a prediction** (beat `N` the first whose request can still leave in
time, 0.55 s beats):

- the Sidecar's request leaves `lead_sidecar` (plus the guard, `2σ`) before
  `N`; it has adverts `N` and `N+1` and is cut `BEAT_CUT_MARGIN_S` before
  `N+2` (MS3-02, MS3-11, MS3-12);
- the race's requests leave their own kind's lead before `N+2`; adverts `N+2`
  to `N+6` (`race_adverts`, 5), cut just before `N+7` (MS3-02);
- a fill (fewer than three qualified, MS3-09) leaves its lead before `N+3`
  and is cut with the race;
- `N+7` is the quiet advert (MS3-38): nobody is asked for it; the next round
  targets `N+8`.

Without a Sidecar the race starts on `N`, is cut before `N+5`, `N+5` is
quiet and the next race targets `N+6` (MS3-03).

A race request whose lead is longer than a beat less the margin would leave
before the Sidecar's last advert has passed (by the margin); its target
slides one beat on (MS3-13). The leads are the owner's provisional values
(MS3-20), tuned later from `landed_beat` in the logs files (MS3-04).

**With no prediction** -- none, the guard tripped (`σ` above half a lead,
MS3-05), or the GSN burst flag on (`fast`; Step BF, which replaced MS3-07's
fast stretch) -- the round is W4's
shape on the time bounds (MS3-06): the Sidecar asked at once and cut
`SIDECAR_TRY_MS` later, the race from `SIDECAR_GRACE_S` on (at once with no
Sidecar) and cut `RACE_CUT_S` after its start, then `ROUND_WAIT_S`. The times
given are the earliest a request may leave; the line asks at the first heard
beat from then, as W4 did.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

SIDECAR = "sidecar"
RACE = "race"
FILL = "fill"

BEAT = "beat"
"""`RoundPlan.reason`: timed to the predicted beat."""
FAST = "fast"
"""The GSN burst flag is on (Step BF; MS3-07's fast stretch before it):
every request at once."""
NONE = "none"
"""No prediction: no grid, the lock silent past the hold, or stopped."""
SIGMA = "sigma"
"""A prediction, but too uncertain for one of the round's leads (MS3-05)."""


@dataclass(frozen=True)
class RaceConsts:
    """The race's numbers. The defaults are DECISIONS' values; the link
    builds this from `const.py` (the names in brackets) so a test can patch
    them there."""

    lead_sidecar_s: float = 0.48
    """[`LEAD_SIDECAR_S`] MS3-20, owner 2026-10-23: "Take the proposed leads"."""
    lead_proxy_s: float = 0.40
    """[`LEAD_PROXY_S`] MS3-20."""
    lead_local_s: float = 0.40
    """[`LEAD_LOCAL_S`] MS3-20 (`hci0`, no Wi-Fi in between)."""
    sidecar_adverts: int = 2
    """[`SIDECAR_ADVERTS`] MS3-02: the Sidecar has `N` and `N+1`."""
    race_adverts: int = 5
    """[`RACE_ADVERTS`] MS3-02: 3 at first ("giving proxies just 3 adverts
    instead of 5"); 5 since 2026-12-12, the value tuned in testing."""
    quiet_adverts: int = 1
    """[`QUIET_ADVERTS`] MS3-38, owner: "One quiet beat, both houses"."""
    beat_cut_margin_s: float = 0.10
    """[`BEAT_CUT_MARGIN_S`] MS3-23: a cut lands this long before an advert."""
    sigma_guard: float = 2.0
    """[`SIGMA_GUARD`] MS3-21: a request leaves `2σ` earlier."""
    sigma_lead_share: float = 0.5
    """[`SIGMA_LEAD_SHARE`] MS3-21: `σ` above half a lead is no prediction."""
    sidecar_grace_s: float = 0.7
    """[`SIDECAR_GRACE_S`] MS3-06: the Sidecar alone, with no prediction."""
    race_cut_s: float = 5.0
    """[`RACE_CUT_S`] MS3-06: the race's cut, with no prediction."""
    round_wait_s: float = 0.5
    """[`ROUND_WAIT_S`] MS3-06: the wait after a round, with no prediction."""
    sidecar_try_s: float = 1.5
    """[`SIDECAR_TRY_MS`/1000] MS3-06, MS3-11: the Sidecar's cut, with no
    prediction ("sidecar cut is 1.5s still")."""
    beat_s_default: float = 0.55
    """[`lock_beat.BEAT_S_DEFAULT`] the beat a fill waits with no prediction."""
    link_landing_s: float = 0.07
    """[`LINK_LANDING_S`] MS3-35: a link comes up this long after the advert
    it was made on (the research doc's assumed delay)."""

    def lead_for(self, kind: str) -> float:
        """The lead of a radio kind: `sidecar`, `local`, anything else a proxy's."""
        if kind == SIDECAR:
            return self.lead_sidecar_s
        if kind == "local":
            return self.lead_local_s
        return self.lead_proxy_s


@dataclass(frozen=True)
class Tier:
    """One tier's timing inside a round.

    `send_at` is when its earliest request leaves and `cut_at` when
    everything in it still trying is cut, on `bluetooth.MONOTONIC_TIME`'s
    clock. With a prediction, `target_beat` is the advert the tier's first
    request is meant for and `advert_at` its predicted time; `lead_s` the
    longest lead among its kinds; `guard_s` the `2σ` every request leaves
    earlier by; `leads` each kind's lead. With none, those are None (and
    `leads` empty): every request may leave from `send_at`."""

    kind: str
    target_beat: int | None
    send_at: float
    cut_at: float
    lead_s: float | None
    advert_at: float | None = None
    guard_s: float = 0.0
    leads: tuple[tuple[str, float], ...] = ()

    def send_at_for(self, kind: str) -> float:
        """When a request to a radio of `kind` leaves: its own lead (and the
        guard) before the target advert, so never before `send_at` (the
        longest lead's); a kind the tier was not planned with leaves at
        `send_at`. With no prediction, `send_at`."""
        if self.advert_at is None:
            return self.send_at
        lead = dict(self.leads).get(kind, self.lead_s or 0.0)
        return self.advert_at - lead - self.guard_s


@dataclass(frozen=True)
class RoundPlan:
    """One round. `sidecar` None with no Sidecar tier; `fill` None when the
    race has its three. `quiet_beat` / `quiet_until`: the quiet advert's
    number and time (with no prediction `quiet_beat` is None and
    `quiet_until` the end of the wait); the next round is planned from
    `quiet_until` with `first_beat=next_beat`."""

    predicted: bool
    reason: str
    sidecar: Tier | None
    race: Tier
    fill: Tier | None
    quiet_until: float
    quiet_beat: int | None
    next_beat: int | None
    interval_s: float | None
    sigma_s: float | None
    prediction: Any = None
    """The prediction the round was timed to (None when not predicted)."""


def beat_time(prediction: Any, beat: int) -> float:
    """Beat `beat`'s predicted time on the prediction's grid."""
    return prediction.at + (beat - prediction.beat) * prediction.interval_s


def plan_round(now: float, prediction: Any, *, has_sidecar: bool,
               race_kinds: Iterable[str] = ("proxy",), fill_kinds: Iterable[str] = (),
               fast: bool = False, first_beat: int | None = None,
               consts: RaceConsts = RaceConsts()) -> RoundPlan:
    """The round's schedule from `now`.

    `prediction` is `Heartbeat.predict(now)` (or None); `race_kinds` the
    kinds of the radios that race, `fill_kinds` those of the fill (empty: no
    fill); `fast` what `Heartbeat.gsn_burst()` says; `first_beat` the
    earliest beat number the round may target (the last round's
    `next_beat`, so the quiet advert stays quiet)."""
    c = consts
    race_kinds = tuple(race_kinds) or ("proxy",)
    fill_kinds = tuple(fill_kinds)
    race_leads = tuple((k, c.lead_for(k)) for k in dict.fromkeys(race_kinds))
    fill_leads = tuple((k, c.lead_for(k)) for k in dict.fromkeys(fill_kinds))
    used = [lead for _k, lead in race_leads + fill_leads]
    if has_sidecar:
        used.append(c.lead_sidecar_s)

    if fast:
        reason = FAST
    elif (prediction is None or prediction.interval_s is None
          or prediction.interval_s <= 0 or prediction.sigma_s is None):
        reason = NONE
    elif any(prediction.sigma_s > c.sigma_lead_share * lead for lead in used):
        reason = SIGMA
    else:
        reason = BEAT
    if reason != BEAT:
        return _on_the_time_bounds(now, prediction, reason, has_sidecar=has_sidecar,
                                   fill_leads=fill_leads, consts=c)

    p = prediction.interval_s
    sigma = prediction.sigma_s
    guard = c.sigma_guard * sigma
    margin = c.beat_cut_margin_s

    def first_target(lead: float, earliest: int) -> int:
        """The first beat from `earliest` whose request (lead and guard
        before it) leaves at or after `now`."""
        n = max(earliest, prediction.beat + math.ceil((now + lead + guard - prediction.at) / p))
        while n > earliest and beat_time(prediction, n - 1) - lead - guard >= now:
            n -= 1  # float rounding put it one late
        while beat_time(prediction, n) - lead - guard < now:
            n += 1
        return n

    floor = prediction.beat if first_beat is None else max(prediction.beat, first_beat)
    race_lead = max(lead for _k, lead in race_leads)
    sidecar = None
    if has_sidecar:
        n = first_target(c.lead_sidecar_s, floor)
        at = beat_time(prediction, n)
        sidecar = Tier(kind=SIDECAR, target_beat=n, send_at=at - c.lead_sidecar_s - guard,
                       cut_at=beat_time(prediction, n + c.sidecar_adverts) - margin,
                       lead_s=c.lead_sidecar_s, advert_at=at, guard_s=guard,
                       leads=((SIDECAR, c.lead_sidecar_s),))
        target = n + c.sidecar_adverts
        # MS3-13: the race's request never leaves before the Sidecar's last
        # advert has passed by the margin, so a lead longer than a beat less
        # the margin slides the race's target one beat on (or more, for a
        # lead of more than a beat).
        floor_send = beat_time(prediction, target - 1) + margin
        while beat_time(prediction, target) - race_lead - guard < floor_send:
            target += 1
    else:
        target = first_target(race_lead, floor)
    race = _tier(RACE, prediction, target, race_leads, guard,
                 beat_time(prediction, target + c.race_adverts) - margin)
    fill = None
    if fill_kinds:
        fill_target = target + 1
        fill = _tier(FILL, prediction, fill_target, fill_leads, guard, race.cut_at)
    quiet_beat = target + c.race_adverts + c.quiet_adverts - 1
    return RoundPlan(predicted=True, reason=BEAT, sidecar=sidecar, race=race, fill=fill,
                     quiet_until=beat_time(prediction, quiet_beat),
                     quiet_beat=quiet_beat if c.quiet_adverts > 0 else None,
                     next_beat=target + c.race_adverts + c.quiet_adverts,
                     interval_s=p, sigma_s=sigma, prediction=prediction)


def _tier(kind: str, prediction: Any, target: int, leads: tuple[tuple[str, float], ...],
          guard: float, cut_at: float) -> Tier:
    at = beat_time(prediction, target)
    lead = max(lead for _k, lead in leads)
    return Tier(kind=kind, target_beat=target, send_at=at - lead - guard, cut_at=cut_at,
                lead_s=lead, advert_at=at, guard_s=guard, leads=leads)


def _on_the_time_bounds(now: float, prediction: Any, reason: str, *, has_sidecar: bool,
                        fill_leads: tuple, consts: RaceConsts) -> RoundPlan:
    """W4's shape (MS3-06; `fast` is the GSN burst flag, Step BF, after
    MS3-07 and MS3-36's fast stretch)."""
    c = consts
    interval = None
    if prediction is not None and prediction.interval_s and prediction.interval_s > 0:
        interval = prediction.interval_s
    sigma = None if prediction is None else prediction.sigma_s
    sidecar = None
    if has_sidecar:
        sidecar = Tier(kind=SIDECAR, target_beat=None, send_at=now,
                       cut_at=now + c.sidecar_try_s, lead_s=None)
    race_send = now + c.sidecar_grace_s if has_sidecar else now
    race = Tier(kind=RACE, target_beat=None, send_at=race_send,
                cut_at=race_send + c.race_cut_s, lead_s=None)
    fill = None
    if fill_leads:
        fill = Tier(kind=FILL, target_beat=None,
                    send_at=race_send + (interval or c.beat_s_default),
                    cut_at=race.cut_at, lead_s=None)
    return RoundPlan(predicted=False, reason=reason, sidecar=sidecar, race=race, fill=fill,
                     quiet_until=race.cut_at + c.round_wait_s, quiet_beat=None, next_beat=None,
                     interval_s=interval, sigma_s=sigma, prediction=None)


def landed_beat(prediction: Any, link_at: float, target_beat: int | None,
                landing_s: float = RaceConsts.link_landing_s) -> int | None:
    """The beat a link landed on, counted from the target (MS3-35): the link
    time less `landing_s` against the grid, `k = round((link_at − landing_s −
    t(target)) / interval)`, as the offline lead-versus-beat count does. None
    with no grid or no target."""
    if (prediction is None or target_beat is None or not prediction.interval_s
            or prediction.interval_s <= 0):
        return None
    return round((link_at - landing_s - beat_time(prediction, target_beat)) / prediction.interval_s)
