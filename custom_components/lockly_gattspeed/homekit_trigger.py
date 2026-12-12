"""A read of the lock's log, asked for by its HomeKit advertisement.

**A feature since step 5** (owner, 2026-09-29): it runs for every model the
app lists as HomeKit (`caps.supports_homekit`), paired or not, with no option
to switch it off (rework #39, owner 2026-11-22): it follows the lock's word on its
pairing (`homekit_mode`), and its burst handling acts only while the lock
advertises itself paired. On every install, with or without the development
overlay, and whatever the install marker says. Only its own developer logs file (the
`hktrigger` journal) is development-only: the developer sink writes it where
the install marker carries `homekit_trigger: on`, a line only
`install_live_copy.sh` writes. That file is kept separate from the development
recorder's `homekit` file, so the two can be compared. Its allow-listed
records still reach a person's Report Log, masked (`report_events.py`).

**Why a trigger, and not the state itself.** A lock paired to Apple Home
changes its HomeKit advertisement at every bolt change: an encrypted notice
(type `0x11`) 1-2 s after the bolt moves, and the plain state counter (GSN, in
type `0x06`) up by 3 a few seconds later. Measured on 105, 2026-09-29: 12 of 12
changes, thumbturns with the door shut and the hardware auto-lock included,
and nothing in 5.5 idle hours (`homekit/homekit-hap-ble.md`). Neither says
*which way* the bolt went: the value is in the encrypted bytes, whose key is
Apple's, and the counter only counts. Toggling the last known position would
turn one missed change into a lock shown the wrong way round. So the
advertisement asks for a read, and the lock's own log says what happened.

**What fires the read: the counter, not the notice.** The counter rises only on
a real change and only ever rises, so a copy heard late or by a slow radio can
be told from a change, and a notice missed by every radio still ends in a
step. When the step is heard the lock is also advertising again -- after a
thumbturn it goes quiet for 6-10 s and a connection started inside that gap
waits it out (5.4 s on 2026-09-29) -- so the read does not queue behind it. The
notice is written down for timing: it comes earlier, and these logs files say
how much a read fired on it would have gained.

**Only while the lock says it is paired.** The regular advertisement's status
flag says so (bit 0 set while unpaired); an unpaired lock's steps are written
and not read, and nothing is handled before the first regular copy has said
(`unknown`, W3-13). Which models can be paired at all is `caps.supports_homekit`,
checked before this starts.

**One step of 3 just after our own command is ours** and is not read again:
the command's confirm already read the log. A larger step is read.

**Checking itself.** Every bolt record that reaches the lock entity, by any
read, is written with the nearest notice and step around its time, so a change
the advertisement never marked shows as `matched: false`. Every read fired is
followed to what it found, and a run of reads that found nothing stops the
trigger for a while rather than letting it connect for nothing.

Nothing it writes carries an identifier: the lock's HomeKit ids and the
encrypted bytes are only ever a short one-way tag, and only in memory.
"""

from __future__ import annotations

from collections import Counter, deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from . import homekit_adv
from .homekit_adv import (APPLE_MFR_ID, ENCRYPTED_KEEP, gsn_step, parse_homekit,
                          step_is_ahead, step_is_behind)

STEP_PER_CHANGE = 3
"""How far one bolt change moves the counter (12 of 12, 2026-09-29).
*Inferred:* HomeKit's three lock values -- current, target, last action."""

OWN_COMMAND_S = 60.0
LINK_RELEASE_S = 15.0
"""The first step of exactly `STEP_PER_CHANGE` after our own motor command is
taken as that command's -- whose confirm reads the log already -- when it comes
within `OWN_COMMAND_S` of the command, or within `LINK_RELEASE_S` of our link
letting go: the lock broadcasts a change made under our link only when the
link is released, which a held window can put minutes after the command."""

NOTICE_WAIT_S = 30.0
"""Notices with no step within this long are written as unconfirmed."""

RESULT_WINDOW_S = 45.0
"""How long after a fired read its result is waited for. A read that has to
connect takes seconds; a try after a failure comes 2 s, then 4 s, after the
one before (`read_policy.READ_RETRY_GAPS_S["access_log"]`)."""

MATCH_BEFORE_S = 10.0
MATCH_AFTER_S = 90.0
"""The window around a record's own time in which a notice or a step is
counted as its mark. The lock's clock and ours differ by a few seconds; a
change under our link is only broadcast when the link lets go."""

RESTART_MARGIN_S = 2.0
"""A lower counter counts toward a restart only when heard at least this long
after the current counter was first heard: above delivery jitter."""

PAIR_KEEP = 16
"""Bolt records and step changes waiting to be paired, each way, at most."""

EMPTY_LIMIT = 3
BACKOFF_S = 1800.0
"""After this many fired reads in a row that found nothing new, no read is
fired for `BACKOFF_S`. Steps are still written, with `suppressed: backoff`."""

ARRIVAL_WINDOW_S = 20.0
"""How long after a step later copies of the same change are still timed
against the first, per source, before `hkt_arrivals` is written."""

BURST_WINDOW_S = 2.5
"""One bolt change is announced as a burst of two or three *different*
notices, the last at most 1.8 s after the first (65 changes, recorder,
2026-09-29 to 10-01: 41 of two, 17 of three), and two changes' first notices
come no closer than 3.4 s (the owner's rapid test of 2026-09-30, eight
changes). A notice heard inside this long of a burst's first -- by the
copies' own heard stamps, which the heartbeat dates to their arrival --
belongs to that burst; the next one starts a new burst, a new change."""

STEP_FIRST_S = 1.0
"""A burst this soon after a counter step that fired a read is that step's
own change, already being read: no flip (the step came first, which the
recorder shows 0.1-0.4 s ahead of a notice at times)."""

SAMPLE_S = 1.0
"""How often time moves on for the trigger (`tick`)."""
COPY_HOOK_LOG_S = 60.0
"""A failing `copy_heard` is counted at every copy and written at most once
in this long (BN-20): the hook runs per copy, a few a second."""
SUMMARY_S = 3600.0
SIGNALS_KEEP = 64


def _secs(later: datetime | None, earlier: datetime | None) -> float | None:
    if later is None or earlier is None:
        return None
    return round((later - earlier).total_seconds(), 1)


def _parse_utc(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


@dataclass
class _Episode:
    """One change, from its first notice (if any) to its step, and on for
    `ARRIVAL_WINDOW_S` while later copies of it are timed.

    A copy has a *source*, the radio that heard it, and a *via*, the path
    that brought it from the lock's heartbeat: `push`, Home Assistant's
    per-copy callback (`feed`, BD-20), or `sidecar`, a GATTspeed Sidecar's
    line (`feed_counter`, `feed_burst_flag`). Lags are kept per radio -- one physical radio is
    one row, with the via that brought its first copy beside it -- because
    the source order is decided between radios. The first copy of a change is the one acted
    on; every other radio's first copy of it is written as a lag behind that
    one (owner, 2026-09-29: first copy wins)."""

    started: float
    first_notice_utc: datetime | None = None
    notices: int = 0
    flag_counted: bool = False   # `notices` is only a Sidecar's flag so far
    first_source: str | None = None
    first_via: str | None = None
    tags: set[str] = field(default_factory=set)
    radio_tags: dict[str, set[str]] = field(default_factory=dict)
    """Per radio, the distinct notices of this change it heard (Step BD,
    BD-22, MS-1 check 4): a radio's copy of a notice another radio brought
    first still counts for it, once per notice."""
    notice_lags: dict[str, float] = field(default_factory=dict)
    notice_vias: dict[str, str] = field(default_factory=dict)
    gsn: int | None = None
    step_utc: datetime | None = None
    step_first: str | None = None
    step_first_via: str | None = None
    step_lags: dict[str, float] = field(default_factory=dict)
    step_vias: dict[str, str] = field(default_factory=dict)
    closes_at: float | None = None

    @staticmethod
    def lag(lags: dict[str, float], vias: dict[str, str], source: str,
            via: str, seconds: float | None) -> None:
        """A radio's first copy of this part of the change; later ones and
        another path's copies of the same radio's hearing are not timed."""
        if source not in lags and seconds is not None:
            lags[source] = seconds
            vias[source] = via

    def heard(self, source: str, payload_tag: str) -> None:
        """`source` heard this change's notice `payload_tag`."""
        self.radio_tags.setdefault(source, set()).add(payload_tag)


@dataclass
class _Fire:
    fire_id: int
    fired: float
    fired_utc: datetime
    gsn: int
    first_notice_utc: datetime | None
    found: list[dict[str, Any]] = field(default_factory=list)


class Trigger:
    """Decides when to read, and writes down how it went. Imports nothing
    from Home Assistant; `read`, `link_connected` and `command_age_s` are
    the link's, handed in. `read` takes the fire's own give-up, which the
    link calls if the read it started cannot run after all."""

    def __init__(self, log: Callable[..., None], lock_address: str, *,
                 read: Callable[[Callable[[], None]], bool | None],
                 link_connected: Callable[[], bool | None],
                 command_age_s: Callable[[], float | None],
                 paired_changed: Callable[..., None] | None = None,
                 broadcast_change: Callable[..., bool | None] | None = None,
                 count_change: Callable[..., bool] | None = None,
                 burst_heard: Callable[..., str | None] | None = None,
                 copy_heard: Callable[..., Any] | None = None) -> None:
        self.log = log
        self.lock = lock_address.upper()
        self._read = read
        self._connected = link_connected
        self._command_age = command_age_s
        self._paired_changed = paired_changed
        """Told each time the lock's own word on its pairing changes: the
        link's `set_homekit_paired`, which decides what a HomeKit lock does
        at the door (owner, 2026-09-30). With the word goes the device id
        the last regular copy carried (`device_id=`, BN-21), so it is called as
        `paired_changed(paired, device_id=...)`: which hub holds the pairing
        is the link's to decide from it."""
        self._broadcast_change = broadcast_change
        """The link's `broadcast_change` (owner, 2026-09-30, Step 2 of
        `plans/sidecar-hearing.md`): a burst that is not our own command's
        flips the lock's state at once, from the state held; the link's own
        read after the burst confirms it (the hold's, BD-31). Returns the new
        state, or None when the link did not flip (no known state, not in
        Apple Home mode, the push the state)."""
        self._burst_heard = burst_heard
        """The link's `burst_heard` (Step BD, BD-24; rulebook § 3 item 1,
        *"Any burst! From any place. Especially from ours."*): told of every
        new burst first, whatever the trigger then makes of it, and whatever
        the lock says of its pairing -- the link decides from its own
        `homekit_mode`. Returns a word for the record (`hkt_burst`'s
        `hold`), or None. None here: no link to tell (a trigger under test,
        or a link without the hook)."""
        self._copy_heard = copy_heard
        """The link's `copy_heard` (Step BN, BN-20): told of every copy of
        the lock's advertisement the trigger reads -- a notice with
        `gsn=None`, a regular copy with its counter -- after the trigger's own
        handling of it, with the copy's `now` (the radios' clock, as the
        heartbeat hands it) and `utc`. Its answer is not used. None: no link
        to tell, or a link without the hook."""
        self._hook_logged: dict[str, float] = {}
        """When a failing hook's record was last written, by its count name,
        on the copies' clock; only a hook with a `log_gap_s` is looked up."""
        self._device_id: str | None = None
        """The HomeKit device id the last regular copy carried, for the link
        only (BN-21): kept here, never in a record, and told with the word on
        the pairing."""
        self._count_change = count_change
        """The link's `counted_change` (owner, 2026-10-01): at a counter step,
        the position the step's size says -- the one before the burst, turned
        once per change. Returns whether it changed the position shown."""
        self._count_from: tuple[bool, float, datetime] | None = None
        """The position before the first flip since the last counter step,
        with that flip's loop time and heard stamp: what the next step counts
        its changes from."""
        self._burst_started_utc: datetime | None = None
        """When the current burst's first notice was heard, by its stamp."""
        self._flips: deque[tuple[float, datetime]] = deque(maxlen=PAIR_KEEP)
        """Flips whose counter step has not been heard yet, as (loop time,
        heard stamp): each step of `STEP_PER_CHANGE` claims one heard before
        it, and is then not a read of its own (the confirm covers it); a
        larger step is a change nothing announced, and reads."""
        self._own_claim: float | None = None
        """Loop time of the command whose own burst has been taken as ours:
        one burst per command, as one step is (review 2026-10-01)."""
        self._own_step: tuple[float, float] | None = None
        """(the command's loop time, when its step was heard) for a command
        whose step came with no burst taken as ours yet: its notice was
        missed, or is still to come (review 2026-10-01 #2)."""
        self._link_came_up: float | None = None
        self._last_link_s: float | None = None
        """How long the link was up before it last let go: a short read's
        release announces nothing the read did not see (`stale_burst`), a
        hold's release announces every change made under it."""
        self.gsn: int | None = None
        self._paired: bool | None = None
        self._unpaired_records: deque[datetime] = deque(maxlen=PAIR_KEEP)
        """Bolt records (their own time) no counter step has claimed yet."""
        self._last_bolt: bool | None = None
        """The bolt position the newest bolt record left, None until one."""
        self._unpaired_steps: deque[datetime] = deque(maxlen=PAIR_KEEP)
        """Changes a counter step announced (when heard) that no bolt record
        has claimed yet. One change to one record, whichever comes first."""
        self._gsn_heard: datetime | None = None
        """When the current counter was first heard, by its radio's stamp."""
        self._lower: tuple[int, set[str]] | None = None
        """A counter below `gsn` that may be a restart: the value, and the
        radios that sent it. Cleared by any copy at or above `gsn`."""
        self._seen: deque[str] = deque(maxlen=ENCRYPTED_KEEP)
        self._episode: _Episode | None = None
        self._closing: list[_Episode] = []
        self._pending: list[_Fire] = []
        self._fires = 0
        self._empty_run = 0
        self._backoff_until: float | None = None
        self._step_at: float | None = None
        self._link_up_at: float | None = None
        self._was_linked = False
        self._held_since: datetime | None = None
        """When the link was last seen coming up (UTC)."""
        self._notices: deque[datetime] = deque(maxlen=SIGNALS_KEEP)
        self._steps: deque[datetime] = deque(maxlen=SIGNALS_KEEP)
        self.counts: Counter[str] = Counter()

    @property
    def paired(self) -> bool | None:
        """The lock's own word on whether it is paired to Apple Home, from
        its regular advertisement; None until one has been heard."""
        return self._paired

    @paired.setter
    def paired(self, value: bool | None) -> None:
        self._set_paired(value)

    def _set_paired(self, value: bool | None) -> None:
        """The lock's word on its pairing, from a regular copy, with the
        device id the last one carried; the link is told when the word
        changes."""
        changed = value is not None and value != self._paired
        self._paired = value
        if changed and self._paired_changed is not None:
            self._paired_changed(value, device_id=self._device_id)

    # -- what the link tells us, guarded: a trigger must never raise -------

    def _link(self) -> bool | None:
        try:
            return self._connected()
        except Exception:  # noqa: BLE001
            return None

    def _age(self) -> float | None:
        try:
            age = self._command_age()
        except Exception:  # noqa: BLE001
            return None
        return None if age is None else round(age, 1)

    # -- advertisements ----------------------------------------------------

    def observe(self, *, address: str, source: str, rssi: int | None,
                manufacturer_data: Mapping[int, bytes], now: float,
                utc: datetime, via: str = "ha") -> None:
        """One copy of the lock's advertisement, from any source: `via` says
        which path (`push`), `source` which radio."""
        if address.upper() != self.lock:
            return
        apple = manufacturer_data.get(APPLE_MFR_ID)
        parsed = parse_homekit(apple)
        if not parsed:
            return
        if parsed["kind"] == "encrypted" and "payload_tag" in parsed:
            gsn = None
            self._notice(parsed["payload_tag"], source, via, rssi, now, utc)
        elif parsed["kind"] == "regular" and "gsn" in parsed:
            gsn = parsed["gsn"]
            # The lock's identity, for the link only (BN-21): kept in an
            # attribute and handed on with the word on the pairing, never in
            # a record.
            self._device_id = homekit_adv.device_id(apple)
            self._counter(gsn, source, via, rssi, now, utc,
                          paired=parsed.get("paired"))
        else:
            return                  # a short or odd copy: nothing to tell
        # After the trigger's own handling: its state is this copy's first.
        self._tell_copy(parsed["kind"], gsn, now, utc, source, via)

    def observe_counter(self, *, gsn: int, source: str, rssi: int | None, now: float,
                        utc: datetime, via: str = "sidecar") -> None:
        """One regular advert's counter as a Sidecar read it (Step SF, SF-34):
        the board's copy of the lock's advertisement, handled as a radio's
        regular copy is -- the step, the restart check, then `copy_heard`
        (BN-20) -- with no word on the pairing (the board reads no flags
        byte) and no device id (it sends none). The address is the
        trigger's own; `gsn` is a number, never bytes."""
        self._counter(gsn, source, via, rssi, now, utc, paired=None)
        self._tell_copy("regular", gsn, now, utc, source, via)

    def _tell_copy(self, kind: str, gsn: int | None, now: float, utc: datetime,
                   source: str, via: str) -> None:
        """The link's `copy_heard` for one copy, never raising (BN-20)."""
        self._tell(self._copy_heard, counted="copy_hook_failed", log_gap_s=COPY_HOOK_LOG_S,
                   write=lambda error: self.log("hkt_copy_hook_failed", error=error),
                   kind=kind, gsn=gsn, now=now, utc=utc, source=source, via=via)

    def observe_burst_flag(self, *, source: str, now: float, utc: datetime,
                           via: str = "sidecar", rssi: int | None = None) -> None:
        """A Sidecar's encrypted burst flag turning on (Step SF, SF-27,
        SF-36): the first notice of a burst from one more radio, which sends
        no notice copies inside its flag. Inside `BURST_WINDOW_S` of a burst
        already started it is the same change: its lag is counted on the
        open episode, if any, and nothing else. Otherwise the episode starts
        as a radio's notice starts it (`_notice_heard`, with no payload tag:
        nothing in `_seen`, no tag on the episode)."""
        if self._in_burst_window(utc):
            self._late_notice(self._episode, source, via, utc)
            return
        self._notice_heard(None, source, via, rssi, now, utc)

    def _tell(self, hook: Callable[..., Any] | None, *, counted: str,
              log_gap_s: float | None, write: Callable[[str], None],
              **kwargs: Any) -> Any:
        """One of the link's hooks (`burst_heard`, `copy_heard`), called with
        `kwargs` (`now` among them); never raises into the trigger. Its
        answer, or None when there is no hook or it raised. A failure is
        counted every time (`counted`) and `write`n (with the exception's type
        name; the caller spells its own event) every time when `log_gap_s` is
        None, else at most once per `log_gap_s` on the copies' clock."""
        if hook is None:
            return None
        try:
            return hook(**kwargs)
        except Exception as err:  # noqa: BLE001 - a trigger must never raise
            self.counts[counted] += 1
            now = kwargs["now"]
            last = self._hook_logged.get(counted)
            if log_gap_s is None or last is None or now - last >= log_gap_s:
                self._hook_logged[counted] = now
                write(type(err).__name__)
            return None

    def _episode_with(self, payload_tag: str) -> _Episode | None:
        for ep in (self._episode, *self._closing):
            if ep is not None and payload_tag in ep.tags:
                return ep
        return None

    def _notice(self, payload_tag: str, source: str, via: str, rssi: int | None,
                now: float, utc: datetime) -> None:
        if payload_tag in self._seen:
            # Another radio's copy of a notice already acted on: timed only.
            ep = self._episode_with(payload_tag)
            if ep is not None:
                ep.heard(source, payload_tag)
            self._late_notice(ep, source, via, utc)
            return
        self._seen.append(payload_tag)
        self.counts["notices"] += 1
        self._notices.append(utc)
        self._notice_heard(payload_tag, source, via, rssi, now, utc)

    @staticmethod
    def _late_notice(ep: _Episode | None, source: str, via: str, utc: datetime) -> None:
        """A late notice of the open change: count its lag on the episode."""
        if ep is not None and ep.first_notice_utc is not None:
            ep.lag(ep.notice_lags, ep.notice_vias, source, via,
                   _secs(utc, ep.first_notice_utc))

    def _in_burst_window(self, utc: datetime) -> bool:
        """Whether `utc` is inside `BURST_WINDOW_S` of the burst last
        started: the same change's other notices."""
        return (self._burst_started_utc is not None
                and (utc - self._burst_started_utc).total_seconds() <= BURST_WINDOW_S)

    def _notice_heard(self, payload_tag: str | None, source: str, via: str,
                      rssi: int | None, now: float, utc: datetime) -> None:
        """A new notice on the episode, and a new burst outside the window:
        a radio's notice copy (`payload_tag`) or a Sidecar's burst flag
        (None, SF-36: no tag is kept)."""
        ep = self._episode
        if ep is None:
            ep = self._episode = _Episode(started=now)
        if payload_tag is None:
            if ep.notices == 0:     # a flag counts only if no radio's notice did
                ep.notices, ep.flag_counted = 1, True
        elif ep.flag_counted:
            ep.flag_counted = False  # the flag's notice, now heard
        else:
            ep.notices += 1
        if payload_tag is not None:
            ep.tags.add(payload_tag)
            ep.heard(source, payload_tag)
        if ep.first_notice_utc is None:
            ep.first_notice_utc, ep.first_source, ep.first_via = utc, source, via
            self.log("hkt_notice", source=source, via=via, rssi=rssi, gsn=self.gsn,
                     link_connected=self._link(),
                     command_age_s=self._age())
        ep.lag(ep.notice_lags, ep.notice_vias, source, via,
               _secs(utc, ep.first_notice_utc))
        if self._in_burst_window(utc):
            return                  # the same change's other notices
        self._burst_started_utc = utc
        self._burst(source, via, rssi, now, utc)

    def _burst(self, source: str, via: str, rssi: int | None, now: float,
               utc: datetime) -> None:
        """A new burst: one change the lock has just made. The link is told
        first (`burst_heard`, BD-24), whatever follows. Then flip the state
        at once (owner, 2026-09-30), unless the change is our own command's
        -- its confirm reads the log. The read that confirms a flip is the
        link's, after the burst (BD-23, BD-31): the trigger fires none. A
        burst just after our link let go flips like any other (Step BN,
        BN-22, owner 2026-11-03: *"Every burst we let go. No release
        suppressed."*): the lock's notices go out while we hold the link
        too, so a burst at the release is a change of its own."""
        # The link's `burst_heard`, once per new burst, with the trigger's own
        # counter: the link closes the gate at it (x), forward only and
        # re-anchored after a reset, so a slow radio's late older copy never
        # pulls x back (owner, 2026-11-03). Every failure is written
        # (`hkt_burst_hook_failed`): a burst is rare. Its word, or None.
        hold = self._tell(self._burst_heard, counted="burst_hook_failed", log_gap_s=None,
                          write=lambda error: self.log("hkt_burst_hook_failed", error=error),
                          now=now, utc=utc, source=source, via=via, gsn=self.gsn)
        if not isinstance(hold, str):
            hold = None
        if self._broadcast_change is None:
            return
        link = self._note_link(now, utc)
        age = self._age()
        command_at = None if age is None else now - age
        if self.paired is not True:
            # Handled only with the mode on (W3-13): the lock said unpaired,
            # or has not yet said (no regular copy heard to set the baseline).
            reason = "unpaired" if self.paired is False else "unknown"
        elif (command_at is not None and age < OWN_COMMAND_S
                and (self._own_claim is None or abs(self._own_claim - command_at) > 1.0)
                and not self._step_took_burst(command_at, now)):
            # One burst per command is the command's own (review 2026-10-01):
            # a thumbturn 20 s after our unlock is not ours.
            self._own_claim = command_at
            reason = "own_command"
        elif (self._step_at is not None and now - self._step_at <= STEP_FIRST_S
                and self._pending):
            # The step came first and fired a read: this is its burst.
            reason = "step_read"
        else:
            reason = None
        flipped = None
        if reason is None:
            try:
                flipped = self._broadcast_change(source=source, via=via, gsn=self.gsn,
                                                 heard=utc)
            except Exception as err:  # noqa: BLE001 - a trigger must never raise
                self.log("hkt_burst_failed", error=type(err).__name__)
                return
            if flipped is None:
                # The link's `optimistic_skipped` says why: no known state,
                # a burst heard late for a change already read, or the lock
                # not in Apple Home mode.
                reason = "link_refused"
        self.log("hkt_burst", source=source, via=via, rssi=rssi, gsn=self.gsn,
                 link_connected=link, command_age_s=age, hold=hold,
                 flipped=None if flipped is None else ("locked" if flipped else "unlocked"),
                 suppressed=reason)
        if flipped is None:
            self.counts[f"bursts_{reason}"] += 1
            return
        self.counts["bursts_flipped"] += 1
        self._flips.append((now, utc))
        if self._count_from is None:
            self._count_from = (not flipped, now, utc)

    def _counter(self, gsn: int, source: str, via: str, rssi: int | None,
                 now: float, utc: datetime, *, paired: bool | None = None) -> None:
        if self.gsn is None:
            self.gsn, self._gsn_heard = gsn, utc
            self._set_paired(paired)
            self.log("hkt_baseline", gsn=gsn, source=source, via=via, rssi=rssi,
                     paired=paired)
            return
        if (gsn != self.gsn and self._gsn_heard is not None
                and utc < self._gsn_heard):
            # Heard before the current counter was: older news whatever it
            # says, up or down -- a slow radio's cached copy, re-fed each
            # second with its own stamp.
            return
        step = gsn_step(self.gsn, gsn)
        if step is None or step_is_behind(step):
            # A copy from behind -- its pairing old news too -- or the lock's
            # counter restarting lower (a factory reset or a re-pair).
            self._maybe_restart(gsn, source, via, rssi, now, utc, paired)
            return
        self._lower = None      # the current counter, or newer: no restart
        if paired is not None and paired != self.paired:
            # Unpaired, the lock sends no notices and nothing here is a change
            # anyone made; paired again, it is Apple Home's once more.
            self._set_paired(paired)
            self.log("hkt_paired", paired=paired, gsn=gsn, source=source, via=via)
        if not step:
            # The same counter: another radio's copy of a step already
            # acted on, timed only.
            for ep in self._closing:
                if ep.gsn == gsn and ep.step_utc is not None:
                    ep.lag(ep.step_lags, ep.step_vias, source, via,
                           _secs(utc, ep.step_utc))
            return
        before, self.gsn, self._gsn_heard = self.gsn, gsn, utc
        previous_step, self._step_at = self._step_at, now
        self.counts["steps"] += 1
        self._steps.append(utc)
        ep, self._episode = self._episode, None
        first_notice = ep.first_notice_utc if ep else None
        closing = ep or _Episode(started=now)
        closing.gsn, closing.step_utc = gsn, utc
        closing.step_first, closing.step_first_via = source, via
        closing.lag(closing.step_lags, closing.step_vias, source, via, 0.0)
        closing.closes_at = now + ARRIVAL_WINDOW_S
        self._closing.append(closing)
        # One change to one bolt record, by the record's own time. A change
        # whose record another read already delivered -- the door, a push, the
        # hardware auto-lock watch, a confirm -- is read; reading it again
        # finds nothing and counts toward the back-off. Every
        # step claims, our own command's included, so its record is never left
        # over for a later step to take.
        link = self._note_link(now, utc)
        link_recent = (self._link_up_at is not None
                       and now - self._link_up_at <= LINK_RELEASE_S)
        # A step heard just after a held link was let go announces changes
        # made while it was held -- the lock does not advertise meanwhile --
        # however long ago: it may claim any record from that time.
        held_from = self._held_since if link_recent else None
        changes = max(1, step // STEP_PER_CHANGE)
        claimed = 0
        for _ in range(changes):
            record_at = self._claimable_record(utc, held_from)
            if record_at is None:
                self._unpaired_steps.append(utc)
            else:
                self._unpaired_records.remove(record_at)
                claimed += 1
        age = self._age()
        # After a hold's release the changes were read under it; a short
        # read's connection just before the step (the race read's, until
        # 2026-10-23) is not a hold (12:41 PM on hardware).
        held = link_recent and self._held_long(now)
        counted = (self._count(changes, gsn, now, utc, age)
                   if claimed < changes and not held else None)
        if claimed == changes or held:
            self._count_from = None
        first_since_command = age is not None and (
            previous_step is None or age < now - previous_step)
        reason = None
        if self.paired is not True:
            reason = "unpaired" if self.paired is False else "unknown"
        elif (step == STEP_PER_CHANGE and first_since_command
                and (age < OWN_COMMAND_S or link_recent)):
            reason = "own_command"
            command_at = now - age
            if self._own_claim is None or abs(self._own_claim - command_at) > 1.0:
                # No burst taken as this command's yet: its notice was missed
                # or is still to come. The step stands for it, so a later
                # burst is not ours (review 2026-10-01 #2).
                self._own_step = (command_at, now)
        elif self._claim_flips(step, now, utc):
            # This step's changes were announced and flipped already; their
            # confirm read is the link's, after the burst (BD-23, BD-31),
            # not here. A step larger than the flips waiting is a change
            # nothing announced, and reads.
            reason = "optimistic_confirm"
        elif claimed == changes:
            reason = "already_read"
        elif self._backoff_until is not None:
            if now < self._backoff_until:
                reason = "backoff"
            else:
                self._backoff_until, self._empty_run = None, 0
        if counted is not None and counted[1] and reason in ("optimistic_confirm", "backoff"):
            # The count turned the position shown: the confirm read goes now,
            # with the lock advertising again.
            reason = None
        self.log("hkt_step", gsn_from=before, gsn_to=gsn, step=step,
                 source=source, via=via, rssi=rssi,
                 notice_before_s=_secs(utc, first_notice),
                 notices=ep.notices if ep else 0,
                 link_connected=link, command_age_s=age,
                 counted=None if counted is None else ("locked" if counted[0] else "unlocked"),
                 fire=reason is None, suppressed=reason)
        if reason is not None:
            self.counts[f"suppressed_{reason}"] += 1
            return
        self._fire(gsn, first_notice, now, utc)

    def _held_long(self, now: float) -> bool:
        """Whether the link last up was a hold: up `LINK_RELEASE_S` or more,
        still up or let go. A counter step's test only: a burst is never
        suppressed at a release (BN-22)."""
        if self._was_linked:
            return self._link_came_up is not None and now - self._link_came_up >= LINK_RELEASE_S
        return self._last_link_s is not None and self._last_link_s >= LINK_RELEASE_S

    def _count(self, changes: int, gsn: int, now: float, utc: datetime,
               age: float | None) -> tuple[bool, bool] | None:
        """The position this step's size says (owner, 2026-10-01): the one
        before the first flip since the last step, turned once per change --
        two thumbturns a second apart are one burst and one flip, and the step
        of 6-7 puts the position back. Handed to the link, right before the
        confirm read, which still has the last word. (position, changed), or
        None when there is nothing to count from: no flip since the last step,
        one heard after this step, older than `NOTICE_WAIT_S`, or our own
        command sent since -- its confirm reads the bolt."""
        start = self._count_from
        if start is None or self._count_change is None or self.paired is not True:
            self._count_from = None
            return None
        before, flipped_at, heard = start
        if heard > utc:
            return None             # a later change's burst: the next step's
        self._count_from = None
        if now - flipped_at > NOTICE_WAIT_S or (age is not None and now - age > flipped_at):
            return None
        position = before if changes % 2 == 0 else not before
        try:
            changed = bool(self._count_change(position, changes=changes, gsn=gsn))
        except Exception as err:  # noqa: BLE001 - a trigger must never raise
            self.log("hkt_count_failed", error=type(err).__name__)
            return None
        self.counts["counted_changed" if changed else "counted_agreed"] += 1
        return position, changed

    def _maybe_restart(self, gsn: int, source: str, via: str, rssi: int | None,
                       now: float, utc: datetime, paired: bool | None) -> None:
        """A lower counter is a restart when it repeats from a second radio, or
        rises by a change from itself -- with no copy at or above the current
        counter meanwhile. The size of a drop alone cannot tell a restart
        from a slow radio's copy; a radio behind the others hands on older
        values in order, but the others keep sending the current one, and a
        restarted lock never sends its old counter again. One radio repeating
        a lower value proves nothing: its cached copy is read every second.
        And a copy its radio heard before the current counter was first heard
        is old whoever sends it: slow radios' cached copies are re-fed each
        second with their own stamps. And only once heard well after the
        current counter was: a slow radio's old copy can reach Home Assistant
        a few hundred ms late (a proxy batching its reports, Wi-Fi), and a
        reset takes far longer than that."""
        if (self._gsn_heard is not None
                and (utc - self._gsn_heard).total_seconds() < RESTART_MARGIN_S):
            return
        low = self._lower
        if low is None:
            self._lower = (gsn, {source})
            return
        value, radios = low
        if gsn == value:
            radios.add(source)
            if len(radios) >= 2:
                self._rebaseline(value, "repeated", paired, utc)
            return
        rise = gsn_step(value, gsn)
        if step_is_ahead(rise):
            # The restarted counter has moved on by a change: take the lower
            # value as the baseline and let this copy be the step it is.
            self._rebaseline(value, "rose", paired, utc)
            self._counter(gsn, source, via, rssi, now, utc, paired=paired)
            return
        self._lower = (gsn, {source})

    def _step_took_burst(self, command_at: float, now: float) -> bool:
        """Whether this command's step already stands for its burst: heard
        more than `STEP_FIRST_S` ago, with no notice taken as ours. A notice
        inside that second is still the command's own -- the step can be
        heard 0.1-0.4 s before it."""
        own = self._own_step
        return (own is not None and abs(own[0] - command_at) <= 1.0
                and now - own[1] > STEP_FIRST_S)

    def _claim_flips(self, step: int, now: float, utc: datetime) -> bool:
        """Whether this step is wholly changes already flipped: one flip per
        `STEP_PER_CHANGE`, only flips heard before the step (by stamp), flips
        older than `NOTICE_WAIT_S` no longer counting. Claims them when so."""
        while self._flips and now - self._flips[0][0] > NOTICE_WAIT_S:
            self._flips.popleft()
        before = [f for f in self._flips if f[1] <= utc]
        changes = max(1, step // STEP_PER_CHANGE)
        if changes > len(before):
            # More changes than were announced before it: the read this step
            # fires covers the announced ones too.
            for flip in before:
                self._flips.remove(flip)
            return False
        for flip in before[:changes]:
            self._flips.remove(flip)
        return True

    def _rebaseline(self, gsn: int, reason: str, paired: bool | None,
                    utc: datetime) -> None:
        radios = len(self._lower[1]) if self._lower else 0
        self.log("hkt_rebaseline", gsn_from=self.gsn, gsn_to=gsn, reason=reason,
                 radios=radios, paired=paired)
        self.gsn, self._lower, self._gsn_heard = gsn, None, utc
        self._flips.clear()
        if paired is not None:
            self._set_paired(paired)

    def _fire(self, gsn: int, first_notice: datetime | None, now: float,
              utc: datetime) -> None:
        fire = _Fire(fire_id=self._fires + 1, fired=now, fired_utc=utc, gsn=gsn,
                     first_notice_utc=first_notice)
        try:
            started = self._read(lambda: self._skipped(fire))
        except Exception as err:  # noqa: BLE001 - a trigger must never raise
            self.log("hkt_fire_failed", gsn=gsn, error=type(err).__name__)
            return
        if started is False:
            # The link did not start a read: one is pending already, or it is
            # not connected under a hold. Nothing to wait on, and not an empty
            # read either -- counted as one, three skips backed the trigger
            # off for 30 min on real changes.
            self.counts["fires_skipped"] += 1
            self.log("hkt_fire_skipped", gsn=gsn, link_connected=self._link(),
                     note="the link started no read; see access_log_skipped")
            return
        self._fires += 1
        self.counts["fires"] += 1
        self._pending.append(fire)
        self.log("hkt_fire", fire_id=fire.fire_id, gsn=gsn,
                 link_connected=self._link())

    def seed_bolt(self, locked: bool | None) -> None:
        """The bolt position known at start -- the link's last status read --
        so the first record after a start or reload is judged like any other."""
        if self._last_bolt is None:
            self._last_bolt = locked

    def _skipped(self, fire: _Fire) -> None:
        """The read this fire started will not run after all -- deferred
        behind a command's confirm and then skipped, or failed and its retry
        could not run: the fire is closed as skipped, not as an empty read.
        Its own fire, whichever others are waiting: the newest waiting one
        could be a later change whose own read ran. One another read already
        answered, or one already closed, is left as it is."""
        if fire not in self._pending or fire.found:
            return
        self._pending.remove(fire)
        self.counts["fires_skipped"] += 1
        self.log("hkt_fire_skipped", gsn=fire.gsn, fire_id=fire.fire_id,
                 link_connected=self._link(),
                 note="its read did not run; see access_log_skipped or access_log_failed")

    # -- what the reads found ----------------------------------------------

    def record(self, *, event_id: int | None, open_type: int, event_name: str,
               when_utc: str | None, read_trigger: str, bolt: bool | None,
               ours: str | None, utc: datetime, shown: bool = False) -> None:
        """One new change of the lock: a record from the lock's log,
        whichever read found it, or a fast change from the lock's Wi-Fi push
        (`event_id` None, stamped at the push or at our command's ack; the
        link's fast listener, rework #62).

        **A push's fast change counts as the step's record**, so the step
        asks no `0x94` for it (`already_read`): if the push arrives, the
        counter step is ignored as a source of state, and the push's change
        is the one shown (owner, 2026-11-24, LC-97ac; the connection at the
        step is unchanged). A change no push brought still waits for its
        step's `0x94`, as before.

        **`shown`: a record whose change a push already showed** (it fires no
        automation event, `link.record_fires_event`; review 2026-11-27,
        finding 3). It is still what its read found (no empty read toward the
        back-off) and still sets the bolt position, but it marks no change:
        it is never queued for a step and claims none. Without it, two or
        more pushes between pages would be marked twice, and a later step
        could take a stale record and ask no `0x94` for a real change."""
        row = {"event_id": event_id, "open_type": open_type,
               "event_name": event_name, "when_utc": when_utc,
               "bolt": None if bolt is None else ("locked" if bolt else "unlocked"),
               "ours": ours, "read_trigger": read_trigger, "shown": shown}
        # One fire per record: the oldest still without a bolt record, else
        # the newest. Handed to every pending fire, two changes in one window
        # timed the second fire from the first record.
        target = next((f for f in self._pending
                       if not any(r["bolt"] is not None for r in f.found)), None)
        if target is None and self._pending:
            target = self._pending[-1]
        if target is not None:
            target.found.append(row)
        if bolt is None:
            return
        at = _parse_utc(when_utc)
        if self._last_bolt is None and ours:
            # Nothing known to compare with: our own command's record may be a
            # lock sent to a locked bolt, and its step -- when it could move the
            # bolt -- is the own-command window's anyway. Not queued.
            moved = False
        else:
            moved = self._last_bolt != bolt
        self._last_bolt = bolt
        if at is not None and moved and not shown:
            # A step already heard for this change claims it; otherwise the
            # record waits for its step. A record that leaves the bolt where
            # the one before left it -- a lock sent to a locked bolt -- marks
            # no change, and no step may claim it.
            step_heard = self._near(self._unpaired_steps, at)
            if step_heard is not None:
                self._unpaired_steps.remove(step_heard)
            else:
                self._unpaired_records.append(at)
        notice = self._near(self._notices, at)
        step = self._near(self._steps, at)
        matched = notice is not None or step is not None
        self.counts["records_matched" if matched else "records_missed"] += 1
        self.log("hkt_record", **row, matched=matched,
                 notice_after_s=_secs(notice, at), step_after_s=_secs(step, at),
                 read_after_s=_secs(utc, at))

    def _claimable_record(self, step_utc: datetime,
                          held_from: datetime | None = None) -> datetime | None:
        """The oldest unclaimed bolt record this step can be the mark of: one
        whose own time puts the step inside `_near`'s window -- or, for a step
        broadcast at a release, one dated from when the link came up."""
        before = timedelta(seconds=MATCH_BEFORE_S)
        inside = [at for at in self._unpaired_records
                  if at - before <= step_utc <= at + timedelta(seconds=MATCH_AFTER_S)
                  or (held_from is not None and held_from - before <= at
                      <= step_utc + before)]
        return min(inside) if inside else None

    def _note_link(self, now: float, utc: datetime) -> bool:
        """Whether the link is up now; keeps when it was last up, and when it
        came up."""
        link = self._link()
        if link:
            if not self._was_linked:
                self._held_since = utc
                self._link_came_up = now
            self._link_up_at = now
        elif self._was_linked and self._link_came_up is not None:
            self._last_link_s = now - self._link_came_up
        self._was_linked = link
        return link

    @staticmethod
    def _near(signals: deque[datetime], at: datetime | None) -> datetime | None:
        if at is None:
            return None
        lo, hi = at - timedelta(seconds=MATCH_BEFORE_S), at + timedelta(seconds=MATCH_AFTER_S)
        inside = [s for s in signals if lo <= s <= hi]
        return min(inside) if inside else None

    # -- time passing --------------------------------------------------------

    def tick(self, now: float, utc: datetime) -> None:
        self._note_link(now, utc)
        ep = self._episode
        if ep is not None and now - ep.started >= NOTICE_WAIT_S:
            self._episode = None
            self.counts["unconfirmed"] += 1
            self.log("hkt_notice_unconfirmed", notices=ep.notices,
                     first_source=ep.first_source, first_via=ep.first_via,
                     gsn=self.gsn, link_connected=self._link(),
                     notice_lags=dict(sorted(ep.notice_lags.items(),
                                             key=lambda kv: kv[1])),
                     notice_vias=ep.notice_vias)
        for done in [e for e in self._closing
                     if e.closes_at is not None and now >= e.closes_at]:
            self._closing.remove(done)
            self._arrivals(done)
        for fire in [f for f in self._pending if now - f.fired >= RESULT_WINDOW_S]:
            self._pending.remove(fire)
            self._result(fire, utc)

    def _arrivals(self, ep: _Episode) -> None:
        """Which radio brought each part of a change first, and how far
        behind it every other radio was -- the measure the source order is
        judged by (owner, 2026-09-29). `*_vias` says which path brought
        each radio's first copy; `notices_by_radio` how many distinct
        notices of the change each radio heard (BD-22)."""
        def order(lags: dict[str, float]) -> dict[str, float]:
            return dict(sorted(lags.items(), key=lambda kv: kv[1]))

        self.log("hkt_arrivals", gsn=ep.gsn,
                 step_first=ep.step_first, step_first_via=ep.step_first_via,
                 step_lags=order(ep.step_lags), step_vias=ep.step_vias,
                 notice_first=ep.first_source, notice_first_via=ep.first_via,
                 notice_lags=order(ep.notice_lags), notice_vias=ep.notice_vias,
                 notices=ep.notices,
                 notices_by_radio={radio: len(tags) for radio, tags
                                   in sorted(ep.radio_tags.items())},
                 notice_to_step_s=_secs(ep.step_utc, ep.first_notice_utc))

    def _result(self, fire: _Fire, utc: datetime) -> None:
        moved = [r for r in fire.found if r["bolt"] is not None]
        if fire.found:
            self._empty_run = 0
            self.counts["results_found"] += 1
        else:
            self._empty_run += 1
            self.counts["results_empty"] += 1
        first = _parse_utc(moved[0]["when_utc"]) if moved else None
        self.log("hkt_result", fire_id=fire.fire_id, gsn=fire.gsn,
                 outcome=("bolt" if moved else "other" if fire.found else "nothing_new"),
                 records=fire.found,
                 notice_after_record_s=_secs(fire.first_notice_utc, first),
                 fire_after_record_s=_secs(fire.fired_utc, first))
        if self._empty_run >= EMPTY_LIMIT and self._backoff_until is None:
            self._backoff_until = fire.fired + RESULT_WINDOW_S + BACKOFF_S
            self.log("hkt_backoff", empty_reads=self._empty_run, seconds=BACKOFF_S)

    def summarise(self) -> None:
        self.log("hkt_summary", gsn=self.gsn, **dict(sorted(self.counts.items())))
        self.counts.clear()


TRIGGERS: dict[str, Trigger] = {}
"""The running trigger per lock address. The lock's heartbeat hands every
radio's copy of the lock's advertisement in through `feed` (`via` `push`;
Step BD, BD-20), and a Sidecar's regular
counter and encrypted burst flag through `feed_counter` and `feed_burst_flag`
(`via` `sidecar`; Step SF, SF-34, SF-36); nothing else feeds it."""


def _feed_to(address: str, method_name: str, /, **kw: Any) -> bool:
    """Hand `kw` to `method_name` of the running trigger for `address`.
    Returns whether a trigger took it. Never raises into the feeder."""
    trigger = TRIGGERS.get(address.upper())
    if trigger is None:
        return False
    try:
        getattr(trigger, method_name)(**kw)
    except Exception:  # noqa: BLE001 - a feeder is not ours to break
        return False
    return True


def feed(address: str, *, via: str, source: str, rssi: int | None,
         manufacturer_data: Mapping[int, bytes], now: float,
         utc: datetime) -> bool:
    """One copy of `address`'s advertisement from the heartbeat. Returns
    whether a trigger took it. Never raises into the feeder."""
    return _feed_to(address, "observe", address=address, source=source, rssi=rssi,
                    manufacturer_data=manufacturer_data, now=now, utc=utc, via=via)


def feed_counter(address: str, *, gsn: int, source: str, rssi: int | None, now: float,
                 utc: datetime, via: str = "sidecar") -> bool:
    """One regular advert's counter for `address`, as a Sidecar read it
    (Step SF, SF-34), from the heartbeat. Returns whether a trigger took it.
    Never raises into the feeder."""
    return _feed_to(address, "observe_counter", gsn=gsn, source=source, rssi=rssi,
                    now=now, utc=utc, via=via)


def feed_burst_flag(address: str, *, source: str, now: float, utc: datetime,
                    via: str = "sidecar", rssi: int | None = None) -> bool:
    """A Sidecar's encrypted burst flag turning on for `address` (Step SF,
    SF-27, SF-36), from the heartbeat. Returns whether a trigger took it.
    Never raises into the feeder."""
    return _feed_to(address, "observe_burst_flag", source=source, now=now, utc=utc,
                    via=via, rssi=rssi)


async def async_start(hass: Any, log: Callable[..., None], lock_address: str,
                      link: Any) -> Callable[[], None]:
    """Wire the trigger to Home Assistant and the link; returns the stop
    callable. A failure part of the way cancels what was registered."""
    cancels: list[Callable[[], None]] = []
    try:
        return _wire(hass, log, lock_address, link, cancels)
    except BaseException:
        for cancel in cancels:
            cancel()
        raise


def _wire(hass: Any, log: Callable[..., None], lock_address: str, link: Any,
          cancels: list[Callable[[], None]]) -> Callable[[], None]:
    from datetime import timezone

    from homeassistant.components import bluetooth
    from homeassistant.core import callback
    from homeassistant.helpers.event import async_track_time_interval

    from .activity import bolt_locked
    from .proto.access_log import event_name

    trigger = Trigger(log, lock_address, read=link.read_on_broadcast,
                      link_connected=lambda: link.connected,
                      command_age_s=lambda: link.last_command_age_s,
                      paired_changed=link.set_homekit_paired,
                      broadcast_change=link.broadcast_change,
                      count_change=link.counted_change,
                      # The hold's two hooks (BD-24, BN-20), as every other:
                      # a link without them fails here, never silently.
                      burst_heard=link.burst_heard,
                      copy_heard=link.copy_heard)

    def _utc() -> datetime:
        return datetime.now(timezone.utc)

    @callback
    def _sample(_now: Any) -> None:
        # Time moves on for the trigger: its waits, its fires' results and
        # the arrivals it times. Its copies come from the heartbeat (`feed`).
        trigger.tick(bluetooth.MONOTONIC_TIME(), _utc())

    @callback
    def _activity(act: Any) -> None:
        try:
            ours = link.sent_by_us(act)
        except Exception:  # noqa: BLE001
            ours = None
        # Read now, while the page is being taken: a record of a change a
        # push already showed marks no change here (review 2026-11-27,
        # finding 3).
        try:
            shown = not link.record_fires_event(act)
        except Exception:  # noqa: BLE001
            shown = False
        trigger.record(event_id=act.event_id, open_type=act.open_type,
                       event_name=act.event_name, when_utc=act.when_utc,
                       read_trigger=act.trigger, bolt=bolt_locked(act.open_type),
                       ours=ours, utc=_utc(), shown=shown)

    @callback
    def _fast(change: Any) -> None:
        # A push's change, at its arrival or our command's ack (rework #62):
        # the records come later, through `_activity`.
        trigger.record(event_id=None, open_type=change.open_type,
                       event_name=event_name(change.open_type),
                       when_utc=change.at.isoformat(), read_trigger="push",
                       bolt=bolt_locked(change.open_type), ours=change.kind,
                       utc=_utc())

    @callback
    def _summary(_now: Any) -> None:
        trigger.summarise()

    TRIGGERS[trigger.lock] = trigger

    def _unregister() -> None:
        if TRIGGERS.get(trigger.lock) is trigger:
            del TRIGGERS[trigger.lock]

    cancels.append(_unregister)
    cancels.append(link.add_activity_listener(_activity))
    cancels.append(link.add_fast_listener(_fast))
    status = getattr(link, "status", None)
    trigger.seed_bolt(getattr(status, "locked", None))
    cancels.append(async_track_time_interval(
        hass, _sample, timedelta(seconds=SAMPLE_S)))
    cancels.append(async_track_time_interval(
        hass, _summary, timedelta(seconds=SUMMARY_S)))
    log("hkt_started", step_per_change=STEP_PER_CHANGE,
        own_command_s=OWN_COMMAND_S, result_window_s=RESULT_WINDOW_S,
        empty_limit=EMPTY_LIMIT, backoff_s=BACKOFF_S)

    def _stop() -> None:
        """The last summary, then every registration and timer cancelled --
        each tried even if the summary or another cancel raised; the first
        such error is raised once they all have been."""
        failed: Exception | None = None
        try:
            trigger.summarise()
        except Exception as err:  # noqa: BLE001 - the cancels still go
            failed = err
        for cancel in cancels:
            try:
                cancel()
            except Exception as err:  # noqa: BLE001 - the rest still go
                if failed is None:
                    failed = err
        if failed is not None:
            raise failed

    return _stop
