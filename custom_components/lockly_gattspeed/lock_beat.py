"""The lock's beat clock: which radios' copies are one packet, and when it fell.

The lock sends the same advertisement about every 0.55 seconds. Each of Home
Assistant's radios hears some of them and reports its newest copy, each a
little late, and each by its own amount. This module turns that stream of
copies into the lock's own rhythm: one numbered beat per advertisement the
lock sent, the time it was sent, and which radios heard it.

It is a plain object with no clock of its own. Every time it knows comes in
with a copy (`BeatClock.copy`) or with `BeatClock.tick` when time passes and
nothing arrives, so the same code runs live in the heartbeat and offline over
the logs files, with the same answers. It imports nothing from Home Assistant,
reads no radio, touches no link and sends nothing to the lock.

The clock is in three files. This one holds the grid, the matching, each
radio's delay and the events. `lock_beat_interval.py` holds how the beat's
length is measured (the candidates' chains and the first estimate, the
clock's `IntervalMixin`), and `lock_beat_burst.py` holds the two burst flags
(`BurstFlags`, `BurstChange`) the clock keeps. Every public name in them,
and the private ones the clock or its tests read, is bound here again, so
`lock_beat.X` reads as it always did.

Where each rule comes from (the plan `lock-realtime-reading-20261018.md` and
Step B1's `DECISIONS.md`; the beat grid, `beat-grid-filter.md` and Step BG's
`DECISIONS.md`):

- a radio's own repeats are one packet (plan section 2; B1-03),
- the clock runs in Home Assistant's monotonic time (section 3; B1-04),
- the beat's length is measured, never assumed (section 3; B1-05), and a
  first estimate taken inside a fast stretch does not stand once the lock
  settles (B1-57),
- the beat's place is a grid the copies pull, never re-taken from one
  packet: each timed copy, less its radio's delay, moves it by its share,
  the steadier the radio the more (BG-01, BG-04, BG-05; these replace B1-06,
  B1-07's timing rule and B1-39); each radio's delay is sampled against the
  grid before that copy moves it (BG-02),
- the matching window widens with the grid's doubt (BG-08), and after the
  lock's fast stretch the grid starts afresh at the first slow copy (BG-09),
- the clock holds its place through missed beats for up to `GUESS_HOLD_S`
  and no less, guessing each next beat (B1-36, B1-55); a fresh anchor after
  that, after a released link (B1-08), or when the lock's rhythm moved
  (B1-37),
- the guess never sets the clock back: it stops at the first real copy, and
  a good copy off it after a silence is a fresh start at once (B1-51,
  B1-54),
- HomeKit bursts are set aside and the anchor checked after one (section 3;
  B1-09),
- a copy is a new signal whatever its value (BG-29), so no radio is ever left
  out for repeating one signal value,
- each radio's delay is learned, and a copy far outside it is not forced onto
  a beat (section 4; B1-11); until it is learned, the radio's copy is placed
  at its arrival and times no packet and moves no grid (B1-50),
- a copy goes to the nearest beat within half a beat (section 5; B1-12),
- what a packet gives: its beat, its time, its radios (section 8; B1-13),
- silence is counted in beats (section 8; B1-14),
- a beat's and a packet's time is never later than its first copy came
  (B1-34, B1-47),
- the beat's length is re-measured from chains of copies kept copy by copy,
  so a re-measure costs the same whatever the window holds (B1-46),
- the first good copy with no anchor (the first, after a released link or
  past the hold) is a beat at once (B1-16); within the hold a copy must
  fit the guess, or start a re-phase inside a shorter miss (B1-36, B1-37),
  or after a silence anchors afresh (B1-54).

A copy carries a radio's name, a time, a signal strength and whether it was a
HomeKit burst. It carries no address and no advertisement bytes, and nothing
here records any.
"""

from __future__ import annotations

import math
from bisect import bisect_left, insort
from collections import deque
from dataclasses import dataclass, field
from typing import Union

# Every public name of the two part files is bound here again, and the private
# ones the clock or its tests read: `lock_beat.X` reads as it did before the
# files were split, so no reader has to know which part holds a name.
from .lock_beat_burst import (  # noqa: F401
    BURST_GAP_OFF,
    BURST_GAP_ON,
    BURST_RUN_GAPS,
    ENCRYPTED,
    GSN,
    BurstChange,
    BurstFlags,
)
from .lock_beat_interval import (  # noqa: F401
    FIRST_ESTIMATE_AGREE,
    FIRST_ESTIMATE_FIT,
    FIRST_ESTIMATE_SPACINGS,
    FIRST_ESTIMATE_SPAN_S,
    FIRST_ESTIMATE_TOLERANCE,
    REPHASE_COPIES,
    IntervalMixin,
    _Chains,
    _line,
    _median,
    _median_sorted,
    _PerBeat,
)

# ---------------------------------------------------------------- settings

BEAT_S_DEFAULT = 0.55
"""The first guess at the lock's beat, in seconds; replaced once measured."""
REPEAT_FOLD_S = 0.10
"""Two copies from one radio this close together are one packet."""
INTERVAL_WINDOW_S = 600.0
"""How much history the beat's length and each radio's delay are measured over
(B1-40, from the ground truth; was 120)."""
GUESS_HOLD_S = 60.0
"""How long the clock keeps its place with no timed packet, guessing each next
beat from the measured interval (B1-36). It replaces `RESYNC_BEATS`, which
dropped the anchor after two missed beats."""
SPREAD_MULT = 4.0
"""A copy further than this many spreads from its beat is not matched (B1-40,
from the ground truth; was 3)."""
SPREAD_FLOOR_S = 0.05
"""The smallest spread a radio is given, in seconds. It is for matching only:
how far from its beat a copy may land. How much a copy pulls the grid has
its own floor, `WEIGHT_FLOOR_S` (BG-04)."""
SILENCE_BEATS = 6
"""Beats with no packet after which the lock is silent."""

PHASE_WANDER_S = 0.0029
"""BG-03: how far the lock's own beat wanders, per beat, in
seconds. The grid's uncertainty grows by this much squared for every beat
that passes; measured as a random walk of 2.6-3.4 ms a beat on 11,815 of the
listener's adverts."""
WEIGHT_FLOOR_S = 0.010
"""BG-04: the smallest spread a radio is weighed by, in seconds.
A radio steadier than this pulls the grid as one this steady would, so one
lucky run of samples cannot make it the only voice. Lower than
`SPREAD_FLOOR_S`, which is for matching and would weigh the steadiest
radios all the same."""
WEIGHT_SAMPLES_FULL = 20
"""BG-04: delay samples a radio needs before its spread is taken
at its word. Below this its variance is made larger by 20 over its samples:
five samples weigh a quarter of twenty."""
UNKNOWN_SPREAD_S = 0.1
"""BG-04: the spread a radio with no learned delay would be
weighed by, in seconds. Such a radio still times nothing (B1-50): its copy is
placed at its arrival and is a delay sample only, so today this is the
weight's value for it, never used to move the grid."""
FRESH_SPREAD_S = 0.05
"""BG-09: how uncertain the grid is at a fresh start, in seconds.
Every fresh start (the first copy, a released link, a gap, a silence, a
re-phase, a burst, a fast stretch) begins the grid at that copy with this
much doubt, and the next copies settle it within a few beats."""
FAST_STRETCH_MIN_S = 2.0
"""BG-09: how long fast copies must run, first to last, before
they mean the lock restarted its rhythm (a connection). A shorter run, such
as one proxy splitting one packet in two, restarts nothing."""

DELAY_SAMPLES_MIN = 5
"""Copies a radio needs before its spread is trusted (a spread
of one or two samples means nothing; until then its copies are not
held to it)."""


@dataclass
class BeatSettings:
    """The clock's numbers. The defaults are Step B1's starting values;
    the ground-truth run may change them."""

    beat_s_default: float = BEAT_S_DEFAULT
    repeat_fold_s: float = REPEAT_FOLD_S
    interval_window_s: float = INTERVAL_WINDOW_S
    guess_hold_s: float = GUESS_HOLD_S
    spread_mult: float = SPREAD_MULT
    spread_floor_s: float = SPREAD_FLOOR_S
    silence_beats: int = SILENCE_BEATS
    delay_samples_min: int = DELAY_SAMPLES_MIN
    phase_wander_s: float = PHASE_WANDER_S
    weight_floor_s: float = WEIGHT_FLOOR_S
    weight_samples_full: int = WEIGHT_SAMPLES_FULL
    unknown_spread_s: float = UNKNOWN_SPREAD_S
    fresh_spread_s: float = FRESH_SPREAD_S
    fast_stretch_min_s: float = FAST_STRETCH_MIN_S


# ------------------------------------------------------------------ input

@dataclass(frozen=True)
class Copy:
    """One radio's copy of the lock's advertisement, as the reader saw it.

    `radio` is the radio's name as the heartbeat names it; `t` is when the
    reader saw the copy, in Home Assistant's monotonic seconds; `burst` is set
    by the reader for a HomeKit burst advertisement, which is never a beat.
    `sidecar` is set by the reader for a GATTspeed Sidecar's answer that
    carries a lock advertisement it heard (`by: advert`, never `by: phone`).
    The clock weighs it by its spread like any radio's (BG-05); the mark only
    tells the burst rule that the board judged its own adverts (`copy()` hands
    it `line_clear`, never a burst count)."""

    radio: str
    t: float
    rssi: int
    burst: bool = False
    sidecar: bool = False


# ----------------------------------------------------------------- events

@dataclass(frozen=True)
class Beat:
    """A new beat of the lock, given at its first matched copy, at once.

    `t` is the grid's time at that beat after the copy has pulled it (BG-07):
    the moment the lock sent the advertisement, as near as the clock can tell,
    and never later than the copy came (B1-47: a radio whose delay is below the
    earliest radio's, or whose first delay sample after a gap is negative,
    would otherwise put it after). A copy that does not move the grid gives
    its own time less its radio's delay instead: a fast copy (BG-09), or its
    arrival while the radio has no learned delay (B1-50). `radio` and `rssi`
    are that first copy's."""

    kind: str = field(default="beat", init=False)
    beat: int = 0
    t: float = 0.0
    radio: str = ""
    rssi: int = 0


@dataclass(frozen=True)
class Packet:
    """A beat's packet, closed: every radio that heard it, with its signal.

    Given when the next beat begins, or once no radio could still bring a copy
    of this one, whichever is first. `t` is the grid's time at its beat as it
    stands at the close, after every copy of it has pulled it (BG-07), never
    later than its first copy came (B1-47); a packet only fast copies had
    keeps its own first copy's time. `radios` is every radio that heard it,
    with its signal. `earliest` is the radio whose copy came first."""

    kind: str = field(default="packet", init=False)
    beat: int = 0
    t: float = 0.0
    radios: dict[str, int] = field(default_factory=dict)
    earliest: str = ""


@dataclass(frozen=True)
class Anchor:
    """The clock took a fresh anchor: `"first"` (the first copy it was given),
    `"gap"` (no timed packet for `guess_hold_s`), `"release"` (the reader said
    a held link ended), `"burst"` (after a HomeKit burst the next copy did not
    fit the old beat), `"rephase"` (copies in a row fitted a new rhythm and
    no guessed beat, B1-37), `"silence"` (a good copy off the guess after a
    silence, B1-54) or `"fast"` (the first slow copy after the lock's fast
    stretch, BG-09). Each starts the grid afresh at `t`."""

    kind: str = field(default="anchor", init=False)
    t: float = 0.0
    radio: str = ""
    reason: str = ""


@dataclass(frozen=True)
class Silence:
    """The lock went silent: no packet for `silence_beats` beats.

    `since_beat` is the last beat heard (None if none ever was), `t` the time
    the silence was seen, `silence_s` how long since the last packet (its time
    as `Packet.t` gives it, B1-47)."""

    kind: str = field(default="silence", init=False)
    since_beat: int | None = None
    t: float = 0.0
    silence_s: float = 0.0


@dataclass(frozen=True)
class Heard:
    """The lock was heard again after a silence: `t` and `radio` are the new
    beat's, `silence_s` how long the silence lasted."""

    kind: str = field(default="heard", init=False)
    t: float = 0.0
    radio: str = ""
    silence_s: float = 0.0


Event = Union[Beat, Packet, Anchor, Silence, Heard, BurstChange]


@dataclass(frozen=True)
class RadioState:
    """What the clock knows of one radio, over the last window.

    `delay_s` is how far behind the lock's beat its copies typically come
    (None until it has one), measured from the earliest radio, which is 0;
    `spread_s` how much they vary (the median distance from that, never less
    than the floor); `heard_share`
    the part of the window's beats it heard, beats no radio heard included
    (silences left out; `BeatClock._heard_share`)."""

    name: str
    delay_s: float | None = None
    spread_s: float | None = None
    samples: int = 0
    heard_share: float = 0.0


# ------------------------------------------------------------------ clock


def _median_distance(ordered: list[float], mid: float) -> float:
    """The median of the distances of sorted values from `mid`, without
    sorting them: the distances below `mid` and those above are each in
    order, and the k-th smallest of two ordered runs is found by halving."""
    n = len(ordered)
    split = bisect_left(ordered, mid)
    below, above = split, n - split

    def kth(k: int) -> float:
        lo, hi = max(0, k + 1 - above), min(k + 1, below)
        while lo < hi:
            i = (lo + hi) // 2
            if mid - ordered[split - 1 - i] < ordered[split + k - i] - mid:
                lo = i + 1
            else:
                hi = i
        j = k + 1 - lo
        best = mid - ordered[split - lo] if lo else -math.inf
        if j:
            best = max(best, ordered[split + j - 1] - mid)
        return best

    if n % 2:
        return kth(n // 2)
    return (kth(n // 2 - 1) + kth(n // 2)) / 2


class _Radio:
    """One radio's working state (private)."""

    __slots__ = ("name", "last_kept", "samp", "off", "sorted_u", "delay", "spread",
                 "spacings", "kept",
                 "chains", "pairs", "in_spacings", "mad")

    def __init__(self, name: str) -> None:
        self.name = name
        self.last_kept: float | None = None
        # its delay samples as (time, value less `off`), and those values
        # sorted: a re-measure from the earliest radio moves `off`, not
        # every sample (B1-46)
        self.samp: deque[tuple[float, float]] = deque()
        self.off = 0.0
        self.sorted_u: list[float] = []
        self.delay: float | None = None
        self.spread: float | None = None
        # its samples' median distance from the delay, with no floor: what
        # its weight is read from (BG-04); `spread` is floored for matching
        self.mad: float | None = None
        # (time, spacing) of the radio's kept copies, for the first estimate
        self.spacings: deque[tuple[float, float]] = deque()
        # its kept copies that were not fast, over the window (B1-44)
        self.kept: deque[float] = deque()
        # its chains at each candidate beat, kept copy by copy (B1-46)
        self.chains: dict[str, _Chains] = {}
        # [from, to, spacing, usable] of its kept copies, and whether its
        # usable spacings are in the clock's `_PerBeat` (B1-46)
        self.pairs: deque[list] = deque()
        self.in_spacings = False


class _Open:
    """The packet being gathered (private)."""

    __slots__ = ("beat", "t", "radios", "earliest", "timer", "timed",
                 "arrived", "first_at")

    def __init__(self, beat: int, t: float, radio: str, rssi: int,
                 timed: bool = True, arrived: float = 0.0) -> None:
        self.beat = beat
        self.t = t
        self.arrived = arrived  # when its first copy came
        self.radios = {radio: rssi}
        # each radio's first copy's arrival, for the `order` check (BG-16)
        self.first_at = {radio: arrived}
        self.earliest = radio
        self.timer = radio
        self.timed = timed  # False while only fast copies are in it


class BeatClock(IntervalMixin):
    """The clock. Feed it copies in the order they were seen; read events.

    Nothing inside reads a clock: time comes in through `copy`, `tick` and
    `gap` only, so a replay over the logs files gives the same events.

    How it works, in plain words:

    - **Folding (rule 1).** A radio's second copy within `repeat_fold_s` of
      its last one is the same advertisement heard again; it is counted and
      otherwise ignored.
    - **The beat's length (rule 2).** It starts at `beat_s_default` and is
      measured by `_measure_interval`: candidates (the current value, the
      first estimate, the median single-beat packet spacing, the beat the
      radios' multi-beat spacings show, and the first guess as a starting
      point) are each refined by a
      least-squares line over each radio's own copies, in chains of at
      least `FIRST_ESTIMATE_SPAN_S`, and the one fitting the most spacings
      wins; a tie keeps the current, so it cannot ratchet (B1-41, B1-44).
      A beat far from the guess (more than a quarter) is found from one
      radio's own copies instead: the shortest spacing several of its
      spacings agree on, accepted only if every spacing of the radio over
      `FIRST_ESTIMATE_SPAN_S` is a whole number of it within a tenth, and
      no radio's spacing in that time is shorter than three quarters of it.
      The same test runs on every copy once measured: a steady beat it finds
      that the interval is shorter than three quarters of, and does not
      divide, means the interval came from a fast stretch longer than the
      span (a clock started inside one); the steady beat is taken and the
      copies before its run leave the measure (B1-57). A steady rhythm
      shorter than the interval is never taken this way. The packet
      spacings it reads are the copies' own times, never the grid's: on the
      grid every spacing is a whole number of beats, and the guard against
      "the interval is a multiple of the beat" would see nothing (BG-06).
    - **Fast copies.** A copy sooner than three quarters of a beat after its
      radio's last kept copy (the lock advertising fast after a connection,
      or a proxy's split batch), and any radio's copy within three quarters
      of a beat after such a copy, teaches nothing: no delay sample, and it
      never moves the grid or times a packet; a packet holding only such
      copies gives no spacing. It is matched, folded or unmatched as any
      copy, and a beat it begins is at its own time less its radio's delay.
    - **Each radio's delay (rule 3).** Every matched copy says how far behind
      the grid that radio was, measured against the grid as it stood before
      that copy moved it (BG-02: measured after, the distance would come out
      shrunk by the copy's own pull). The clock keeps the median and the
      spread of those over the window, and keeps them across fresh starts.
      How late the earliest radio is behind the lock itself cannot be seen
      from the copies, so the earliest radio counts as 0 and the others are
      measured from it (BG-10); a packet's time is then never later than its
      first copy arrived. Until a radio's delay is learned
      (`delay_samples_min` samples), its copy is placed at its arrival and
      times nothing: its distance from the grid is a sample, never the
      delay its own beat is stamped with, and it does not move the grid
      (B1-50). The earliest radio is found as the one after the widest empty
      stretch of the beat cycle, which works while the radios' delays span
      less than about half a beat.
    - **The grid (rule 3a).** The clock holds the grid's time at a beat and
      how uncertain that time is. The doubt grows by `phase_wander_s`
      squared for every beat that passes, the lock's own wander. Every timed
      copy, less its radio's delay, pulls the grid by gain = the grid's doubt
      over the grid's doubt and the copy's together, and the doubt shrinks by
      the same share (BG-01). A copy's doubt is its radio's spread, never
      under `weight_floor_s`, made larger while the radio has fewer than
      `weight_samples_full` samples (BG-04): a radio that lands within a few
      milliseconds moves the grid almost all the way, a proxy that wanders
      by tens moves it a few percent. A late copy, of a beat already closed,
      pulls it too (BG-05). A beat's and a packet's time is the grid's at
      that beat, never later than its first copy came (BG-07).
    - **Matching (rule 4).** A copy less its radio's delay goes to the nearest
      beat. Once a radio has enough copies to know its spread, a copy further
      than `spread_mult` times its spread and the grid's doubt together from
      its beat is not matched: it is counted and makes no beat (a proxy that
      sends one packet in two batches far apart gives such a copy). The
      grid's doubt is grown to that copy's beat first, so after a quiet
      stretch the window is wider and a beat that wandered is still found
      (BG-08). Never more than half a beat.
    - **The guess hold (rule 6).** Through missed beats the clock keeps its
      grid and guesses each next beat from the measured interval, for up
      to `guess_hold_s` since the last timed packet and no less (B1-36,
      B1-55). The guess stops at the first real copy (B1-51, B1-54): a copy
      within its reach of a guessed beat is that beat and pulls the grid by
      its share; a good copy outside the reach `silence_beats` or more after
      the last timed beat is a fresh start at once (reason `"silence"`: a
      connection restarted the lock's rhythm, and the guess never puts it
      back); inside a shorter miss it is unmatched. `next_guess` gives the
      next guessed beat to a reader. Past the hold, or when the reader says
      a held link ended (`gap`), the clock lets go of its grid; the next
      good copy is a beat at once and starts it afresh. The beat's length
      and the radios' delays are kept. Every fresh start begins the grid at
      that copy, less its radio's delay, with `fresh_spread_s` of doubt.
    - **The fast stretch (rule 6c).** After a connection the lock advertises
      every 20-100 ms for about 10 s, and its slow beat afterwards sits at
      neither old phase. Fast copies spanning `fast_stretch_min_s` or more,
      first to last, mean that: the first slow copy after them is a fresh
      start (reason `"fast"`), the delays kept, and while the stretch runs
      `next_guess` gives nothing. A shorter run (a proxy's split batch)
      restarts nothing (BG-09).
    - **The re-phase (rule 6a).** `REPHASE_COPIES` copies in a row, at as many
      beats, from radios not fast, that fit no guessed beat
      but fit one new rhythm at the measured interval (each within its own
      radio's reach of their common phase) mean the lock restarted its
      rhythm: the clock starts the grid afresh on the last of them, which is
      the beat (B1-37). A matched copy breaks the row.
    - **The Sidecar (rule 6b).** A Sidecar's copies count as much as its
      spread says, like any radio's (BG-05; B1-39's preference is retired):
      a Sidecar near the lock is steady and pulls the grid hard, but the
      steadiest radio of all still pulls it hardest. Its learned delay stays
      in `RadioState.delay_s` for any reader that wants its own moment.
    - **HomeKit bursts (rule 7).** A burst copy is set aside. The first good
      copy after a burst checks the grid: kept (and pulled) if it fits,
      otherwise the grid starts afresh on it.
    - **Silence (rule 8).** `silence_beats` beats with no packet is a silence,
      said once; the next packet ends it.
    """

    def __init__(self, settings: BeatSettings | None = None) -> None:
        self.settings = settings or BeatSettings()
        self._p = self.settings.beat_s_default
        self._measured = False
        self._first_p: float | None = None  # the first estimate's value (B1-44)
        self._radios: dict[str, _Radio] = {}
        # the grid (BG-01): its time at a beat number, (t, n), moved only by
        # the filter's update and by a re-measure from the earliest radio;
        # `_var` is how uncertain that time is (seconds squared), as of beat
        # `_var_at`
        self._anchor: tuple[float, int] | None = None
        self._var = 0.0
        self._var_at = 0
        self._episode = 0
        self._next_reason = "first"
        self._open: _Open | None = None
        self._last: tuple[int, float] | None = None  # (beat, t) of the last packet
        self._last_arrived = 0.0  # when the last packet's first copy came
        # the window's packets: (beat, time less `_h_off`, radios, episode,
        # timed, spacing from the packet before or None, earlier than it)
        self._history: deque[tuple] = deque()
        self._h_off = 0.0  # what re-measuring from the earliest radio added
        self._sp: list[float] = []  # the packet spacings of `_history`, sorted
        self._h_back = 0  # packets in `_history` earlier than the one before
        # `_history`'s times as a list from `_h_head` on, to search in
        self._h_ts: list[float] = []
        self._h_head = 0
        self._silent = False
        self._start: float | None = None
        self._now: float | None = None
        self._burst_seen = False
        self._fast_seen: float | None = None  # the last copy sooner than its radio's beat
        self._fast_times: deque[float] = deque()  # every such copy, over the window
        # the first and last fast copy since the last slow copy (BG-09)
        self._stretch_from: float | None = None
        self._stretch_to: float | None = None
        # consecutive copies that fitted no guessed beat: (time less delay, reach)
        self._row: list[tuple[float, float]] = []
        # the seeds of the median and spacing candidates' chains (B1-46)
        self._seed: dict[str, float | None] = {"median": None, "per_beat": None}
        self._spacings = _PerBeat()
        # per pair of radios, "A<B": [rounds A's copy came first, rounds both
        # heard], since the clock began (BG-16)
        self._order: dict[str, list[int]] = {}
        self._counts = {"matched": 0, "unmatched": 0, "folded": 0,
                        "packets": 0, "beats_skipped": 0,
                        "bursts": 0}
        self.bursts = BurstFlags()
        """The two burst flags (Step BF, BF-16): fed every copy, before an
        encrypted one is set aside; their changes go out with the events."""

    # ------------------------------------------------------------ feeding

    def copy(self, c: Copy) -> list[Event]:
        """Feed one copy; the events it causes, in order."""
        events = self._advance(c.t)
        if c.sidecar:
            # SF-20: the board judges its own adverts; its answer says both
            # its flags are off (SF-24), never counts toward one.
            events += self.bursts.line_clear(c.radio, c.t, self._p)
        else:
            events += self.bursts.copy(c.radio, ENCRYPTED if c.burst else GSN, c.t, self._p)
        if c.burst:
            self._counts["bursts"] += 1
            self._burst_seen = True
            return events
        r = self._radios.get(c.radio)
        if r is None:
            r = self._radios[c.radio] = _Radio(c.radio)
        if r.last_kept is not None and c.t - r.last_kept < self.settings.repeat_fold_s:
            self._counts["folded"] += 1
            return events
        quarter = (1 - FIRST_ESTIMATE_TOLERANCE) * self._p
        fast = r.last_kept is not None and c.t - r.last_kept < quarter
        if fast:
            self._fast_seen = c.t
            self._fast_times.append(c.t)
            self._fast_between(c.t)
        elif self._fast_seen is not None and c.t - self._fast_seen < quarter:
            fast = True  # inside the lock's fast stretch, every radio's copy is
        if fast:
            if self._stretch_from is None:
                self._stretch_from = c.t
            self._stretch_to = c.t
        if r.last_kept is not None:
            r.spacings.append((c.t, c.t - r.last_kept))
            self._first_estimate(r, c.t)
        r.last_kept = c.t
        if not fast:
            self._keep(r, c.t)

        if self._anchor is None:
            self._fresh_anchor(c, r, events, fast)
            return events

        if not fast and self._stretch_from is not None:
            # BG-09: the first slow copy after fast copies. A run of them over
            # `fast_stretch_min_s` means the lock restarted its rhythm (a
            # connection): the grid starts afresh here, the delays kept. A
            # shorter run (a proxy's split batch) restarts nothing.
            span = self._stretch_to - self._stretch_from  # type: ignore[operator]
            self._stretch_from = self._stretch_to = None
            if span >= self.settings.fast_stretch_min_s:
                self._close(events)
                self._anchor = None
                self._next_reason = "fast"
                self._fresh_anchor(c, r, events, fast)
                return events

        n, g, matched = self._match(c, r)
        if self._burst_seen:
            self._burst_seen = False
            if not matched:
                self._close(events)
                self._anchor = None
                self._next_reason = "burst"
                self._fresh_anchor(c, r, events, fast)
                return events
        if not matched and not fast and self._after_silence(c, r):
            # B1-51, B1-54: after a silence, a first good copy that fits no
            # guessed beat is a fresh start at once; the guess never sets the
            # clock back, and B1-37's three copies are not waited for.
            self._close(events)
            self._anchor = None
            self._next_reason = "silence"
            self._fresh_anchor(c, r, events, fast)
            return events
        if not matched:
            self._miss(c, r, fast, events)
            return events

        if self._open is not None and n > self._open.beat:
            # The next beat begins: close the last one first, then place the
            # copy again (closing may have re-measured the delays).
            self._close(events)
            n, g, matched = self._match(c, r)
            if not matched:
                self._miss(c, r, fast, events)
                return events

        if self._open is not None and n == self._open.beat and (
                c.radio in self._open.radios):
            self._counts["folded"] += 1  # the same radio twice in one beat
            return events

        self._counts["matched"] += 1
        # A radio with no learned delay yet (B1-11) does not know where the
        # beat is: its copy is placed at its arrival, as the earliest radio's
        # (delay 0), and times no packet and moves no grid (B1-50). Its own
        # distance from the guess is a delay sample only, never the delay its
        # beat is stamped with, so a beat is never given before the copy came
        # by a guess the copy itself supplied (B1-34).
        known = self._known(r)
        x = c.t - (r.delay or 0.0) if known else c.t  # its delay before this copy
        if not fast:
            self._row.clear()  # the guess held: no re-phase under way
            # BG-02: the sample is against the grid before this copy moves it
            self._sample(r, c.t, c.t - g)
        timed = not fast and known
        if timed:
            self._update(n, x, r)  # BG-01, BG-05: every timed copy, late ones too

        if self._open is not None and n == self._open.beat:
            self._join(c, r, not timed)
            self._refresh_last()
        elif self._last is None or n > self._last[0]:
            # BG-07: a timed beat's time is the grid's after this copy's pull
            self._begin(n, self._grid(n) if timed else x, c, events, timed=timed, raw=x)
        else:
            # a late copy of a packet already closed: counted, sampled, and
            # (timed) it moved the grid; the open packet's time follows it
            self._refresh_last()
        return events

    def tick(self, now: float) -> list[Event]:
        """Time passes with no copy: a packet may close, a gap or a silence
        may begin."""
        return self._advance(now)

    def gap(self, now: float) -> list[Event]:
        """The reader says a held link just ended: drop the anchor at once;
        the next good copy anchors fresh with reason `"release"`."""
        events = self._advance(now)
        self._close(events)
        self._anchor = None
        self._row.clear()
        self._next_reason = "release"
        return events

    # ----------------------------------------------------------- reading

    def interval_s(self) -> float | None:
        """The measured beat length, None until measured."""
        return self._p if self._measured else None

    def phase_sigma_at(self, t: float) -> float | None:
        """How uncertain the grid's time is at the beat nearest `t`, in
        seconds: its doubt grown by `phase_wander_s` squared per beat from
        the beat it is held at to that one, `_reach`'s own growth (code
        review of Step MS-3, finding 5, owner 2026-10-24). After a quiet
        stretch the lock's beat may have wandered, so a request timed to a
        predicted beat leaves with the doubt at that beat, not the doubt as
        of the last timed one. None with no grid. Reads only: no state
        changes and no event."""
        if self._anchor is None:
            return None
        at, an = self._anchor
        n = an + round((t - at) / self._p)
        var = self._var + max(0, n - self._var_at) * self.settings.phase_wander_s ** 2
        return math.sqrt(var)

    def beat_s(self) -> float:
        """The beat the burst flags are judged by (Step BF, BF-11): the
        measured interval, or `beat_s_default` until one is measured. The
        same number `copy` hands `bursts`, so the heartbeat's `expire` and
        the clock's copies judge a gap alike. Reads only."""
        return self._p

    def next_guess(self, after: float) -> float | None:
        """The first guessed beat strictly after `after`, on the clock's own
        time base: the grid's time at its last timed beat plus whole
        intervals, never that beat itself. None with no grid (before the
        first copy, after `gap` or past the hold until a fresh start), or when that beat would fall
        past the hold (`guess_hold_s` since the last timed packet), or while
        the lock's fast stretch runs (BG-09: a guess from the old grid would
        be wrong). Reads only: no state changes and no event (B1-56)."""
        if self._anchor is None or self._fast_running(after):
            return None
        at, _an = self._anchor
        p = self._p
        k = max(1, math.floor((after - at) / p) + 1)
        b = at + k * p
        if b <= after:  # rounding at a whole interval
            b += p
        if self._hold_over(b - at):
            return None
        return b

    def radio(self, name: str) -> RadioState:
        """One radio's delay, spread and hearing."""
        r = self._radios.get(name)
        if r is None:
            return RadioState(name=name)
        return RadioState(name=name, delay_s=r.delay, spread_s=r.spread,
                          samples=len(r.samp),
                          heard_share=self._heard_share(name))

    def stats(self) -> dict:
        """The `beat_clock` record's clock fields (B1-17), totals since the
        clock began: `matched`, `unmatched`, `folded`,
        `packets`, `beats_skipped`, `bursts`, `interval_ms`, and `radios`:
        per radio `delay_ms`, `spread_ms`, `heard_share`.
        BG-16 adds `phase_sigma_ms`, how uncertain the grid's time is (the
        square root of its variance, as of the last beat that moved it; None
        with no grid), and `order`: per pair of radios that knew their delay,
        `"A<B": [rounds A's copy came first, rounds both heard]` (names in
        sorted order; a tie counts for A). `bursts` is the count of
        encrypted copies set aside; the burst flags are not here (their
        `beat_burst` records carry every run)."""
        out: dict = dict(self._counts)
        out["interval_ms"] = round(self._p * 1000, 1) if self._measured else None
        out["phase_sigma_ms"] = (None if self._anchor is None
                                 else round(math.sqrt(self._var) * 1000, 1))
        out["order"] = {k: list(v) for k, v in sorted(self._order.items())}
        radios = {}
        for name in sorted(self._radios):
            st = self.radio(name)
            radios[name] = {
                "delay_ms": None if st.delay_s is None else round(st.delay_s * 1000, 1),
                "spread_ms": None if st.spread_s is None else round(st.spread_s * 1000, 1),
                "heard_share": round(st.heard_share, 3),
            }
        out["radios"] = radios
        return out

    # ---------------------------------------------------------- the rules

    def _advance(self, now: float) -> list[Event]:
        """Move the clock's time on to `now`: close a packet no radio can
        still add to, let go of the anchor once the guess hold is over, start
        a silence."""
        events: list[Event] = []
        if self._start is None:
            self._start = now
        if self._now is not None and now < self._now:
            return events  # a copy seen out of order moves no time back
        self._now = now
        s, p = self.settings, self._p
        if self._open is not None and now > self._open.t + self._max_delay() + p / 2:
            self._close(events)
        if self._anchor is not None and self._hold_over(now - self._anchor[0]):
            # The grid is held at the last timed packet's beat (B1-36).
            self._close(events)
            self._anchor = None
            self._row.clear()
            if self._next_reason != "release":
                self._next_reason = "gap"
        since = self._since()
        if not self._silent and now - since >= s.silence_beats * p:
            self._silent = True
            events.append(Silence(since_beat=self._last[0] if self._last else None,
                                  t=now, silence_s=round(now - since, 3)))
        return events

    def guess_paused_until(self) -> float | None:
        """When `next_guess` can be asked again, if it is holding a guess back
        only for a short run of fast copies (a proxy's split batch, BG-09: the
        run restarts nothing): three quarters of a beat after the run's last
        copy, on the clock's own time base. None when it is not: no grid, no
        fast copies, or a run that has reached `fast_stretch_min_s` (the lock
        restarted its rhythm: the guess waits for the first slow copy, which
        starts the grid afresh and gives a beat). Reads only: no state
        changes and no event. A reader whose timer found no guess asks again
        then (code review of Step BG, 2026-10-22)."""
        if self._anchor is None or self._stretch_from is None:
            return None
        if self._stretch_to - self._stretch_from >= self.settings.fast_stretch_min_s:  # type: ignore[operator]
            return None
        return self._stretch_to + (1 - FIRST_ESTIMATE_TOLERANCE) * self._p  # type: ignore[operator]

    def _fast_running(self, after: float) -> bool:
        """Whether the lock's fast stretch is running (BG-09), so no guess is
        given: a fast copy within the last three quarters of a beat, or fast
        copies already spanning `fast_stretch_min_s` with no slow copy since
        (the lock restarted its rhythm, and the old grid is not its beat)."""
        if self._stretch_from is None:
            return False
        if self._stretch_to - self._stretch_from >= self.settings.fast_stretch_min_s:  # type: ignore[operator]
            return True
        now = after if self._now is None else max(after, self._now)
        return now - self._stretch_to < (1 - FIRST_ESTIMATE_TOLERANCE) * self._p  # type: ignore[operator]

    def _hold_over(self, held: float) -> bool:
        """Whether the guess hold is over, `held` seconds after the last timed
        packet: past `guess_hold_s` and nothing else (B1-36, B1-55)."""
        return held > self.settings.guess_hold_s

    def _known(self, r: _Radio) -> bool:
        """Whether a radio's delay is learned: enough samples for its spread."""
        return len(r.samp) >= self.settings.delay_samples_min and r.spread is not None

    def _match(self, c: Copy, r: _Radio) -> tuple[int, float, bool]:
        """The nearest beat to the copy less its radio's delay, that beat's
        time, and whether the copy is close enough to count."""
        at, an = self._anchor  # type: ignore[misc]
        known = self._known(r)
        x = c.t - (r.delay or 0.0)
        n = an + round((x - at) / self._p)
        g = at + (n - an) * self._p
        if not known:
            return n, g, True
        return n, g, abs(x - g) <= self._reach(r, n)

    def _after_silence(self, c: Copy, r: _Radio) -> bool:
        """Whether this copy comes `silence_beats` or more after the last
        timed packet (the anchor): a silence for B1-54."""
        at, _an = self._anchor  # type: ignore[misc]
        return c.t - (r.delay or 0.0) - at >= self.settings.silence_beats * self._p

    def _reach(self, r: _Radio, n: int | None = None) -> float:
        """How far from a beat a radio's copy may land and still be matched
        (BG-08): `spread_mult` times the radio's spread (the floor's while its
        spread is unknown) and the grid's own doubt at beat `n` together,
        never more than half a beat. The grid's doubt is grown to that beat
        for the test only, not stored: after a quiet stretch the lock's beat
        may have wandered, and a real beat must still be matched. With no
        beat (`n` None, the re-phase, which compares copies with one another)
        it is the radio's own reach."""
        s = self.settings
        known = self._known(r)
        spread = r.spread if known else s.spread_floor_s
        var = 0.0
        if n is not None and self._anchor is not None:
            var = self._var + max(0, n - self._var_at) * s.phase_wander_s ** 2
        return min(s.spread_mult * math.sqrt(spread * spread + var), self._p / 2)  # type: ignore[operator]

    def _miss(self, c: Copy, r: _Radio, fast: bool, events: list[Event]) -> None:
        """A copy that fits no guessed beat. It is unmatched and may be one
        of a re-phase's copies, which it completes at the last (B1-37)."""
        if not fast and self._rephase(c, r):
            self._close(events)
            self._anchor = None
            self._next_reason = "rephase"
            self._fresh_anchor(c, r, events, fast)
            return
        self._counts["unmatched"] += 1

    def _rephase(self, c: Copy, r: _Radio) -> bool:
        """Add this miss to the row; True once `REPHASE_COPIES` beats of it fit
        one rhythm at the measured interval. The row keeps only the copies
        that fit with the newest: the oldest go first until the rest agree,
        each within its own radio's reach of the row's common phase."""
        p = self._p
        self._row.append((c.t - (r.delay or 0.0), self._reach(r)))
        while True:
            ref = self._row[-1][0]
            placed = []
            for x, reach in self._row:
                k = round((x - ref) / p)
                placed.append((k, x - ref - k * p, reach))
            phase = sum(e for _k, e, _r in placed) / len(placed)
            if all(abs(e - phase) <= reach for _k, e, reach in placed):
                break
            self._row.pop(0)
        return len({k for k, _e, _r in placed}) >= REPHASE_COPIES

    def _fresh_anchor(self, c: Copy, r: _Radio, events: list[Event],
                      fast: bool = False) -> None:
        """Start the grid afresh on this copy (B1-08, B1-16): it is a beat at
        once, and the grid begins at it with `fresh_spread_s` of doubt
        (BG-09). The radios' delays are kept."""
        x = c.t - (r.delay or 0.0)
        if not fast:
            self._stretch_from = self._stretch_to = None
        if self._last is None:
            n = 0
        else:
            n = self._last[0] + max(1, round((x - self._last[1]) / self._p))
        reason = self._next_reason
        if reason == "gap" and self._burst_seen:
            reason = "burst"
        self._burst_seen = False
        self._row.clear()
        self._next_reason = "gap"
        self._episode += 1
        events.append(Anchor(t=x, radio=c.radio, reason=reason))
        self._anchor = None
        self._begin(n, x, c, events, timed=not fast)

    def _begin(self, n: int, x: float, c: Copy, events: list[Event],
               timed: bool = True,
               raw: float | None = None) -> None:
        """A new beat begins with this copy: the Beat, at once, at `x` (the
        grid's time for a timed copy, BG-07), never later than the copy came.
        `raw` is the copy's own time less its delay, which the packet keeps for
        the interval's history (BG-06); `x` when not given. The grid is set
        here only when there is none: a fresh start (BG-01)."""
        self._close(events)
        at = min(x, c.t)  # never later than the copy came (B1-47)
        if self._silent:
            since = self._since()
            self._silent = False
            events.append(Heard(t=at, radio=c.radio,
                                silence_s=round(max(0.0, at - (at if since is None else since)), 3)))
        if self._last is not None:
            self._counts["beats_skipped"] += max(0, n - self._last[0] - 1)
        self._open = _Open(n, x if raw is None else raw, c.radio, c.rssi, timed,
                           c.t)
        if self._anchor is None:
            self._anchor = (x, n)
            self._var = self.settings.fresh_spread_s ** 2
            self._var_at = n
        self._last = (n, x)
        self._last_arrived = c.t
        self._counts["packets"] += 1
        events.append(Beat(beat=n, t=at, radio=c.radio, rssi=c.rssi))

    def _since(self) -> float | None:
        """When the last packet fell, as given out: its time, never later than
        its first copy came (B1-47); the clock's start before any packet."""
        if self._last is None:
            return self._start
        return min(self._last[1], self._last_arrived)

    def _join(self, c: Copy, r: _Radio, fast: bool = False) -> None:
        """Another radio's copy of the open packet. The grid has already
        taken its pull (BG-05); here the best-timed radio's copy gives the
        packet's own raw time, which only the interval's history reads
        (BG-06). A fast copy never does, nor one from a radio with no learned
        delay (`fast` True for both), and the first other copy gives it for a
        packet only such copies had."""
        op = self._open
        assert op is not None
        op.radios[c.radio] = c.rssi
        op.first_at.setdefault(c.radio, c.t)
        if fast:
            return
        if not op.timed or self._better_timed(r, self._radios[op.timer]):
            op.t = c.t - (r.delay or 0.0)
            op.timer = c.radio
            op.timed = True

    def _better_timed(self, a: _Radio, b: _Radio) -> bool:
        """Whether `a` gives a packet's raw time better than `b` (BG-06): a
        known delay first, then the smaller spread and the smaller delay. A
        Sidecar no longer outranks the others here: its trust is its weight
        on the grid (BG-05)."""
        a_ok = self._known(a)
        b_ok = self._known(b)
        if a_ok != b_ok:
            return a_ok
        if not a_ok:
            return False
        if a.spread != b.spread:
            return a.spread < b.spread  # type: ignore[operator]
        return (a.delay or 0.0) < (b.delay or 0.0)

    # ------------------------------------------------------------ the grid

    def _grid(self, n: int) -> float:
        """The grid's time at beat `n`, as it stands."""
        at, an = self._anchor  # type: ignore[misc]
        return at + (n - an) * self._p

    def _weight(self, r: _Radio) -> float:
        """A radio's variance, how much its copy's time is doubted (seconds
        squared, BG-04): its spread (never under `weight_floor_s`) as a
        standard deviation, squared, and made larger until it has
        `weight_samples_full` samples. A radio with no learned delay gets
        `unknown_spread_s`."""
        s = self.settings
        if not self._known(r) or r.mad is None:
            return s.unknown_spread_s ** 2
        sd = 1.4826 * max(r.mad, s.weight_floor_s)
        var = sd * sd
        k = len(r.samp)
        if k < s.weight_samples_full:
            var *= s.weight_samples_full / k
        return var

    def _update(self, n: int, x: float, r: _Radio) -> None:
        """The filter (BG-01): a timed copy at beat `n`, its time less its
        radio's delay `x`, pulls the grid by gain = the grid's doubt over its
        own and the copy's. The doubt grows by `phase_wander_s` squared per
        beat up to this one first; a late copy (a beat before the last the
        doubt is at) adds no growth (BG-05). The grid is then held at the
        newer of the two beats, so its time is the last timed beat's, which
        the guess hold counts from."""
        at, an = self._anchor  # type: ignore[misc]
        s = self.settings
        if n > self._var_at:
            self._var += (n - self._var_at) * s.phase_wander_s ** 2
            self._var_at = n
        residual = x - (at + (n - an) * self._p)
        gain = self._var / (self._var + self._weight(r))
        self._var *= 1 - gain
        m = max(n, an)
        self._anchor = (at + (m - an) * self._p + gain * residual, m)

    def _refresh_last(self) -> None:
        """The open packet's time follows the grid while a timed copy is in
        it (BG-07); a closed packet's stays as it was given."""
        op = self._open
        if (op is not None and op.timed and self._anchor is not None
                and self._last is not None and self._last[0] == op.beat):
            self._last = (op.beat, self._grid(op.beat))

    def _close(self, events: list[Event]) -> None:
        """Close the open packet: the Packet, then re-measure the beat and the
        radios' delays from it."""
        op = self._open
        if op is None:
            return
        self._open = None
        # BG-07: a timed packet's time is the grid's at its beat as it stands
        # now; `op.t` (its best-timed copy's own) goes to the history (BG-06)
        given = self._grid(op.beat) if op.timed and self._anchor is not None else op.t
        events.append(Packet(beat=op.beat, t=min(given, op.arrived), radios=dict(op.radios),
                             earliest=op.earliest))
        self._count_order(op)
        hist, off, t = self._history, self._h_off, op.t
        d, back = None, False
        if hist:
            prev = hist[-1]
            prev_t = prev[1] + off
            if prev[3] == self._episode and prev[4] and op.timed:
                d = t - prev_t
                insort(self._sp, d)
            if t < prev_t:
                back = True
                self._h_back += 1
        self._h_ts.append(t - off)
        hist.append((op.beat, t - off, frozenset(op.radios),
                     self._episode, op.timed, d, back))
        horizon = (self._now if self._now is not None else op.t) - self.settings.interval_window_s
        while hist and hist[0][1] + off < horizon:
            hist.popleft()
            self._h_head += 1
            if hist and (hist[0][5] is not None or hist[0][6]):
                first = hist[0]
                if first[5] is not None:
                    del self._sp[bisect_left(self._sp, first[5])]
                if first[6]:
                    self._h_back -= 1
                hist[0] = first[:5] + (None, False)
        if self._h_head > 64 and self._h_head * 2 > len(self._h_ts):
            del self._h_ts[:self._h_head]
            self._h_head = 0
        self._measure_interval()
        self._renormalise()

    def _count_order(self, op: _Open) -> None:
        """The running check of who comes first (BG-16, plan item 8): for
        every pair of radios in the packet that both know their delay, one
        more round both heard, and one more for the one whose copy came
        first."""
        names = sorted(n for n in op.first_at
                       if (r := self._radios.get(n)) is not None and self._known(r))
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                row = self._order.setdefault(f"{a}<{b}", [0, 0])
                row[1] += 1
                if op.first_at[a] <= op.first_at[b]:
                    row[0] += 1

    def _sample(self, r: _Radio, t: float, value: float) -> None:
        """Rule 3: one more delay sample for a radio; its median and spread."""
        u = value - r.off
        r.samp.append((t, u))
        insort(r.sorted_u, u)
        horizon = t - self.settings.interval_window_s
        while r.samp and r.samp[0][0] < horizon:
            _t, old = r.samp.popleft()
            del r.sorted_u[bisect_left(r.sorted_u, old)]
        self._settle(r)

    def _settle(self, r: _Radio) -> None:
        """A radio's delay (the median of its samples) and spread (their
        median distance from it, never less than the floor), read from the
        sorted samples."""
        ordered = r.sorted_u
        if not ordered:
            r.delay = r.spread = r.mad = None
            return
        mid = _median_sorted(ordered)
        r.delay = mid + r.off
        r.mad = _median_distance(ordered, mid)
        r.spread = max(r.mad, self.settings.spread_floor_s)

    def _renormalise(self) -> None:
        """Measure every delay from the earliest radio, which is 0.

        The radios' delays sit on a circle one beat round. The earliest radio
        is the one just after the widest empty stretch of that circle; each
        delay is re-measured from it, so the radios' delays are as compact as
        they can be and none is below 0. Only radios that know their spread
        decide which is earliest."""
        p, need = self._p, self.settings.delay_samples_min
        judges = sorted(
            (r.delay % p, r.name) for r in self._radios.values()
            if r.delay is not None and len(r.samp) >= need)
        if not judges:
            return
        widest, ref_name = -1.0, judges[0][1]
        for i, (phase, name) in enumerate(judges):
            before = judges[i - 1][0] if i else judges[-1][0] - p
            if phase - before > widest:
                widest, ref_name = phase - before, name
        d_ref = self._radios[ref_name].delay
        assert d_ref is not None
        if d_ref == 0.0:
            return
        margin = widest / 2  # a delay this far before the earliest still counts as early
        for r in self._radios.values():
            if r.delay is None:
                continue
            new = ((r.delay - d_ref + margin) % p) - margin
            shift = new - r.delay
            if shift:
                r.off += shift
                self._settle(r)
        if self._anchor is not None:
            self._anchor = (self._anchor[0] + d_ref, self._anchor[1])
        if self._last is not None:
            self._last = (self._last[0], self._last[1] + d_ref)
        self._h_off += d_ref

    def _max_delay(self) -> float:
        need = self.settings.delay_samples_min
        delays = [r.delay for r in self._radios.values()
                  if r.delay is not None and len(r.samp) >= need]
        return max([0.0, *delays])

    def _heard_share(self, name: str) -> float:
        """This radio's share of every beat of the clock over the window
        (owner, 2026-10-28): the beats it heard, over every beat from the
        window's first heard beat to its last, beats no radio heard included.
        A gap of `silence_beats` or more is a silence (the lock not
        advertising, as while a link holds it), and counts only the beat that
        ends it. Was: the packets it heard over the packets any radio heard."""
        if not self._history:
            return 0.0
        beats = sorted({e[0] for e in self._history})
        heard = len({e[0] for e in self._history if name in e[2]})
        due = 1
        for a, b in zip(beats, beats[1:]):
            due += b - a if b - a < self.settings.silence_beats else 1
        return heard / due
