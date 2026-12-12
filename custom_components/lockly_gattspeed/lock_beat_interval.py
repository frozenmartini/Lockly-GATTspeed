"""The beat clock's measure of the beat's length: the candidates, their chains
and the first estimate (rule 2 of `BeatClock`; B1-41, B1-44, B1-46, B1-57).

`lock_beat.py` holds the clock: the grid, the matching, each radio's delay and
the events. This file holds how the clock finds out how long one beat is:

* the numbers a first estimate is judged by (`FIRST_ESTIMATE_*`), the row of
  copies that means a new rhythm (`REPHASE_COPIES`) and the candidates whose
  chains are kept (`_SLOTS`);
* `_Chain` and `_Chains`, one radio's copies cut into chains that fit one
  rhythm, kept and grown copy by copy, and `_line`, the slope the chains of
  all radios share;
* `_PerBeat`, the spacing candidate, and `_Single`, `_median` and
  `_median_sorted`, the medians the measure reads;
* `IntervalMixin`, the clock's own methods that measure: `_measure_interval`
  at every closed packet, `_first_estimate` on a radio's kept copy, and the
  bookkeeping that keeps each radio's chains in step with the window.

Like the clock it is pure: it imports nothing from Home Assistant and nothing
from `lock_beat.py` (which imports this file), reads no clock and no radio,
and records nothing. `lock_beat.py` binds every public name here again, so
`lock_beat.FIRST_ESTIMATE_TOLERANCE` is still the way to read one.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right, insort
from collections import deque
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # an annotation's name only: `lock_beat.py` imports this file
    from .lock_beat import _Radio


REPHASE_COPIES = 3
"""Copies in a row, at as many beats, that fit no guessed beat but fit one new
rhythm together, after which the clock takes the new rhythm (B1-37)."""

FIRST_ESTIMATE_SPACINGS = 8
"""How many of one radio's latest copy spacings the first
estimate of the beat looks at."""

FIRST_ESTIMATE_AGREE = 3
"""Spacings that must agree (within a quarter) for a first estimate."""

FIRST_ESTIMATE_TOLERANCE = 0.25
"""Spacings within a quarter of one another fall near one beat apart (the
brief's plus or minus 25 percent). The same quarter judges a packet spacing
as one beat (within a quarter of the interval), and a copy as fast (sooner
than three quarters of a beat after its radio's last)."""

FIRST_ESTIMATE_FIT = 0.10
"""Every spacing of a first estimate's radio must sit within
a tenth of a beat of a whole number of beats. With a quarter, a proxy that
hears every 2-3 beats passed a multiple (1.44 s) as one beat. B1-44 also uses
it as how far a short chain's own slope may stray from the candidate it is
refining (`_refine`)."""

FIRST_ESTIMATE_SPAN_S = 20.0
"""A first estimate's spacings must cover at least this
long. The lock advertises fast for about 12 s after a connection (11.5-15.8 s
on 2026-10-20), and a proxy's copies then come at its own scan rhythm,
regular enough to pass for a 0.2 s beat; no shorter window tells the two
apart."""

_SLOTS = ("cur", "first", "median", "per_beat", "guess")
"""The candidates whose chains are kept (B1-46): the interval, the first
estimate, the median packet spacing, the spacing candidate, the guess."""


def _whole(d: float, e: float) -> int:
    """The whole number of beats `e` a spacing `d` is, within a quarter of a
    beat (`FIRST_ESTIMATE_TOLERANCE`), or 0 when it is none."""
    k = round(d / e)
    return k if k >= 1 and abs(d - k * e) <= FIRST_ESTIMATE_TOLERANCE * e else 0


class _Chain:
    """One chain of one radio's copies at one candidate beat (B1-44), kept
    from copy to copy (B1-46). `pts` are its members, oldest first, as (whole
    beats since the copy at `t0`, seconds since `t0`, the copy's time); the
    least-squares sums are over them, so a member leaving the window is taken
    off the sums rather than the chain built again."""

    __slots__ = ("t0", "pts", "m", "sn", "st", "snn", "snt", "stt", "misses")

    def __init__(self, t: float) -> None:
        self.t0 = t
        self.pts: deque[tuple[int, float, float]] = deque([(0, 0.0, t)])
        self.m = 1
        self.sn = self.st = self.snn = self.snt = self.stt = 0.0
        self.misses = 0

    def add(self, n: int, x: float, t: float) -> None:
        self.pts.append((n, x, t))
        self.m += 1
        self.sn += n
        self.st += x
        self.snn += n * n
        self.snt += n * x
        self.stt += x * x

    def drop_before(self, horizon: float) -> None:
        """Take off the members older than `horizon`. Once what was taken off
        is longer than what is left, the sums are counted again from the
        first member left, as a chain beginning there counts them; so the
        cost stays one step a member and the numbers stay small."""
        pts = self.pts
        if not pts or pts[0][2] >= horizon:
            return
        while pts and pts[0][2] < horizon:
            n, x, _t = pts.popleft()
            self.m -= 1
            self.sn -= n
            self.st -= x
            self.snn -= n * n
            self.snt -= n * x
            self.stt -= x * x
        if pts and (self.m <= 3 or pts[0][1] > pts[-1][1] - pts[0][1]):
            self._recount()

    def _recount(self) -> None:
        n0, _x, t0 = self.pts[0]
        self.t0 = t0
        old, self.pts = self.pts, deque()
        self.m = 0
        self.sn = self.st = self.snn = self.snt = self.stt = 0.0
        for n, _x, t in old:
            self.add(n - n0, t - t0, t)
        self.m = len(self.pts)

    def counts(self) -> bool:
        """Whether the chain counts: two members or more, covering
        `FIRST_ESTIMATE_SPAN_S` (the lock's fast stretch lasts about 12 s,
        and a proxy's own scan rhythm inside it is regular enough to
        chain)."""
        pts = self.pts
        return self.m >= 2 and pts[-1][1] - pts[0][1] >= FIRST_ESTIMATE_SPAN_S

    def sums(self) -> tuple[float, float, float]:
        """The sums of squares and products about the chain's means: beat
        number squared, beat number times time, time squared."""
        m = self.m
        return (self.snn - self.sn * self.sn / m, self.snt - self.sn * self.st / m,
                self.stt - self.st * self.st / m)

    def copy(self) -> _Chain:
        other = _Chain.__new__(_Chain)
        other.t0, other.pts, other.m = self.t0, deque(self.pts), self.m
        other.sn, other.st, other.snn = self.sn, self.st, self.snn
        other.snt, other.stt, other.misses = self.snt, self.stt, self.misses
        return other


class _Chains:
    """One radio's chains at one candidate beat (B1-44, B1-46).

    B1-44 refines a candidate beat by least squares over each radio's own
    copies: one radio's delay is the same from copy to copy, and its copies
    are not chosen by the clock's grid, so a wrong interval cannot pick the
    copies that confirm it (the clock's packets can: at 2026-10-20 10:20 AM
    PDT they held 650 ms for minutes). A radio's copies are cut into chains of
    copies that fit one rhythm, each copy numbered by the whole beats since
    the chain began (`step`). The chains of all radios then share one slope,
    each with its own start (`BeatClock._refined`): a spread of a minute or
    more pins the beat to well under a millisecond with a proxy's jitter,
    where one beat's spacing cannot.

    The chains are kept and grown copy by copy, and a re-measure only adds up
    their sums (B1-46). `open` is the chain still growing; `closed` the ended
    chains that count, oldest first; `tot` the sums of all of those but the
    oldest, which alone loses members to the window."""

    __slots__ = ("open", "closed", "tot")

    def __init__(self) -> None:
        self.open: _Chain | None = None
        self.closed: deque[_Chain] = deque()
        self.tot = (0.0, 0.0, 0.0, 0, 0)

    def step(self, t: float, c: float, fast_last: float | None) -> None:
        """The radio's next kept copy at `t`, at candidate beat `c`;
        `fast_last` is the newest fast copy (any radio's) at or before `t`.

        - The copy joins the open chain when it lands within a quarter of `c`
          (`FIRST_ESTIMATE_TOLERANCE`) of the chain's predicted beat. The
          prediction is the chain's own least-squares line once it has three
          copies, while that line's slope is within `FIRST_ESTIMATE_FIT` of
          `c` or the chain covers `FIRST_ESTIMATE_SPAN_S`; otherwise the grid
          of `c` through the chain's mean phase. So a chain follows a beat a
          few percent from `c` (a grid of `c` alone would break it within
          seconds), but a short chain cannot take a fast stretch's rhythm
          15-25 percent off. The quarter is wider than a proxy's jitter on
          purpose: a gate narrower than the jitter keeps only the copies that
          agree with the slope it was given, and a wrong slope then confirms
          itself.
        - `REPHASE_COPIES` copies in a row that do not join, a spacing of
          `FIRST_ESTIMATE_SPAN_S` or more (a gap: it fits some whole number
          of almost any beat), or a fast copy since the chain's last member
          end the chain, and the copy that ended it begins the next. A chain
          of one copy is replaced by the next copy that does not join it.
        - An ended chain is kept only if it counts (`_Chain.counts`). No more
          copies than two are asked of it: asking the first estimate's eight
          left the sparse hours with nothing refined for 20 minutes
          (2026-10-20 11:54 AM PDT [18:54Z]), and a chance chain still has to
          fit more spacings than the current to win."""
        ch = self.open
        if ch is None:
            self.open = _Chain(t)
            return
        span = FIRST_ESTIMATE_SPAN_S
        n_last, t_last, _abs = ch.pts[-1]
        x = t - ch.t0
        if x - t_last < span and not (fast_last is not None and fast_last > ch.t0 + t_last):
            m = ch.m
            own = None
            if m >= 3:
                own = (m * ch.snt - ch.sn * ch.st) / (m * ch.snn - ch.sn * ch.sn)
            if own is not None and (t_last - ch.pts[0][1] >= span
                                    or abs(own - c) <= FIRST_ESTIMATE_FIT * c):
                slope, icpt = own, (ch.st - own * ch.sn) / m
            else:
                slope, icpt = c, (ch.st - c * ch.sn) / m
            n = round((x - icpt) / slope)
            if n > n_last and abs(x - icpt - n * slope) <= FIRST_ESTIMATE_TOLERANCE * c:
                ch.add(n, x, t)
                ch.misses = 0
                return
            ch.misses += 1
            if m >= 2 and ch.misses < REPHASE_COPIES:
                return
        if ch.counts():
            if self.closed:
                self.tot = _plus(self.tot, ch)
            self.closed.append(ch)
        self.open = _Chain(t)

    def trim(self, horizon: float) -> float | None:
        """Take the copies older than `horizon` off the chains. Returns the
        time of the open chain's last member when that chain lost every
        member (the caller steps the radio's copies after it again, as a
        chain beginning at the window's first copy would), else None."""
        moved = False
        while self.closed:
            front = self.closed[0]
            front.drop_before(horizon)
            if front.pts and front.counts():
                break
            self.closed.popleft()
            moved = True
        if moved:
            tot = (0.0, 0.0, 0.0, 0, 0)
            for i, ch in enumerate(self.closed):
                if i:
                    tot = _plus(tot, ch)
            self.tot = tot
        ch = self.open
        if ch is not None and ch.pts and ch.pts[0][2] < horizon:
            last = ch.pts[-1][2]
            ch.drop_before(horizon)
            if not ch.pts:
                self.open = None
                return last
        return None

    def add_to(self, acc: list) -> None:
        """Add the counted chains' sums to `acc` ([sxx, sxy, syy, points,
        chains])."""
        tot = self.tot
        for i in range(5):
            acc[i] += tot[i]
        if self.closed:
            _add(acc, self.closed[0])
        ch = self.open
        if ch is not None and ch.pts and ch.counts():
            _add(acc, ch)

    def clone(self) -> _Chains:
        other = _Chains()
        other.open = self.open.copy() if self.open is not None else None
        other.closed = deque(ch.copy() for ch in self.closed)
        other.tot = self.tot
        return other


def _plus(tot: tuple, ch: _Chain) -> tuple:
    a, b, c = ch.sums()
    return (tot[0] + a, tot[1] + b, tot[2] + c, tot[3] + ch.m, tot[4] + 1)


def _add(acc: list, ch: _Chain) -> None:
    a, b, c = ch.sums()
    acc[0] += a
    acc[1] += b
    acc[2] += c
    acc[3] += ch.m
    acc[4] += 1


def _line(acc: list) -> tuple[float, float | None, int] | None:
    """The shared slope of the counted chains (the sum over chains of the
    products about each chain's means over the sum of the squares of its
    beat numbers), its standard error (None with too few copies to say) and
    the spacings fitted (the chains' copies less one per chain); None when no
    chain counts."""
    sxx, sxy, syy, points, chains = acc
    if sxx <= 0:
        return None
    slope = sxy / sxx
    if slope <= 0:
        return None
    dof = points - chains - 1
    if dof <= 0:
        return slope, None, points - chains
    rss = max(0.0, syy - sxy * sxy / sxx)
    return slope, (rss / dof / sxx) ** 0.5, points - chains


class _PerBeat:
    """B1-44's spacing candidate, kept from copy to copy (B1-46).

    `d` is every usable spacing of the radios' own copies, sorted: shorter
    than `FIRST_ESTIMATE_SPAN_S`, with no fast copy between. `v` is, for the
    spacings within a quarter of a whole number of beats `e`, each spacing
    over its number of beats, sorted. A change of `e` moves only the spacings
    near the edges of those ranges (`move`)."""

    __slots__ = ("d", "v", "e")

    def __init__(self) -> None:
        self.d: list[float] = []
        self.v: list[float] = []
        self.e: float | None = None

    def add(self, d: float) -> None:
        insort(self.d, d)
        if self.e is not None:
            k = _whole(d, self.e)
            if k:
                insort(self.v, d / k)

    def remove(self, d: float) -> None:
        del self.d[bisect_left(self.d, d)]
        if self.e is not None:
            k = _whole(d, self.e)
            if k:
                del self.v[bisect_left(self.v, d / k)]

    def move(self, e: float) -> int:
        """Count the spacings at beat `e`; the number whose whole number of
        beats changed."""
        old, d = self.e, self.d
        if old == e:
            return 0
        self.e = e
        if old is None:
            self.v = sorted(x / k for x in d for k in (_whole(x, e),) if k)
            return len(d) + 1
        if not d:
            return 0
        tol = FIRST_ESTIMATE_TOLERANCE
        lo, hi = min(old, e), max(old, e)
        near: set[int] = set()
        k, top, n = 1, d[-1], len(d)
        while (k - tol) * lo <= top * (1 + 1e-9):
            for edge in (k - tol, k + tol):
                i, end = bisect_left(d, edge * lo * (1 - 1e-9)), edge * hi * (1 + 1e-9)
                while i < n and d[i] <= end:
                    near.add(i)
                    i += 1
            k += 1
        moved = 0
        for i in near:
            x = d[i]
            was, now = _whole(x, old), _whole(x, e)
            if was != now:
                moved += 1
                if was:
                    del self.v[bisect_left(self.v, x / was)]
                if now:
                    insort(self.v, x / now)
        return moved

    def value(self, p: float) -> float | None:
        """The median of each spacing over its whole number of beats, over
        the spacings within a quarter of a whole number (so the number is not
        in doubt). A spacing of several beats says as much as one beat's
        spacing with a fraction of the jitter. Counted from `p` first, then
        again from the result until the spacings taken stop changing, so the
        quarter is centred on the beat the spacings show rather than on `p`.
        None with fewer than `FIRST_ESTIMATE_SPACINGS` of them."""
        e, moved = p, None
        self.move(p)
        for _ in range(len(self.d)):
            if len(self.v) < FIRST_ESTIMATE_SPACINGS:
                return None
            if moved == 0:
                break
            e = _median_sorted(self.v)
            moved = self.move(e)
        return e


def _median_sorted(ordered: list[float]) -> float:
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


class _Single:
    """Sorted values `sorted_[lo:hi]` less the positions `out` (sorted)."""

    __slots__ = ("sorted_", "lo", "hi", "out")

    def __init__(self, sorted_: list[float], lo: int, hi: int, out: list[int]) -> None:
        self.sorted_, self.lo, self.hi, self.out = sorted_, lo, hi, out

    def __len__(self) -> int:
        return self.hi - self.lo - len(self.out)

    def _at(self, rank: int) -> float:
        k = self.lo + rank
        for q in self.out:
            if q <= k:
                k += 1
            else:
                break
        return self.sorted_[k]

    def median(self) -> float:
        n = len(self)
        if n % 2:
            return self._at(n // 2)
        return (self._at(n // 2 - 1) + self._at(n // 2)) / 2

    def values(self) -> list[float]:
        gone = set(self.out)
        return [self.sorted_[k] for k in range(self.lo, self.hi) if k not in gone]


def _median(values: list[float]) -> float:
    return _median_sorted(sorted(values))


class IntervalMixin:
    """The part of `BeatClock` that measures the beat's length.

    `BeatClock` takes it in as a base class; every method here is a method of
    the clock, and all of the clock's state is made in `BeatClock.__init__`.

    State it sets: `_p` (the beat's length), `_measured`, `_first_p`, and
    the history's window marks `_h_head` and `_h_back`.

    State it changes in place: `_radios` (each radio's kept copies, pairs and
    chains, and its delay, learned again when a first estimate moves the beat
    by more than 5 %), `_seed` (`_seed_slot`), `_spacings`, `_fast_times`,
    and the history `_history`, `_h_ts` and `_sp` (cleared at that same
    move).

    State it only reads: `settings`, `_now` and `_h_off`.

    Who calls in: `BeatClock.copy` (`_keep`, `_fast_between`,
    `_first_estimate`) and `BeatClock._close` (`_measure_interval`). It calls
    no method of the clock outside this class."""

    def _measure_interval(self) -> None:
        """Rule 2: the beat's length, chosen by the fit and refined over long
        spans (B1-44), from chains kept copy by copy (B1-46).

        The guard: spacings between consecutive packets of one anchor's run,
        both timed by a copy that was not fast. Nothing moves while those
        shorter than three quarters of a beat outnumber those of one beat
        (within a quarter): the interval would be a multiple of the beat.

        The candidates are the current interval, the first estimate's value,
        the median of those single-beat packet spacings with no fast copy
        between (once there are `FIRST_ESTIMATE_SPACINGS` of them: inside a
        fast stretch a packet is timed only after a quiet of three quarters
        of a beat, so its spacings run long; with them one radio alone took
        614.9 ms at 2026-10-20 12:36 AM PDT [07:36Z]), the beat the radios'
        own copy spacings of several beats show (`_PerBeat`), and the first
        guess, as a starting point only: what is taken is always a refined
        value, never the guess (B1-05), and without it a clock that a proxy's
        own scan rhythm had taken to about 440 ms had no candidate near the
        beat to come back by (one proxy alone, 2026-10-20 1:25 AM PDT
        [08:25Z], with the lock beating again). Each is refined by a
        least-squares line of copy time against whole-beat number over each
        radio's chains of copies covering `FIRST_ESTIMATE_SPAN_S` or more
        (`_Chains`), so a value is measured over minutes, not from one beat's
        spacing (the hold multiplies the interval's error by the beats
        guessed: 10 ms off is half a beat out after about 27). No beat number
        of the clock's goes into it: the clock's own numbers would carry its
        error into the next measure. The candidate whose refined line fits
        the most spacings wins; a tie keeps the current (B1-41), and a
        candidate failing the guard is not taken. The interval's standard
        error comes with it. The first guess, `beat_s_default`, was
        never accepted, so the first measure replaces it with no tie to keep
        (B1-05): the best refined candidate, the guess only a starting point,
        or the median itself, with its standard error, when nothing refines.

        Each candidate's chains are grown at every kept copy at the
        candidate's value then (`_keep`), so a re-measure only adds up their
        sums: its cost does not grow with the window (B1-46). A candidate's
        chains are built from the window's copies when it first has a value,
        and the winner's chains become the current's."""
        p, tol = self._p, FIRST_ESTIMATE_TOLERANCE
        horizon = (self._now or 0.0) - self.settings.interval_window_s
        while self._fast_times and self._fast_times[0] < horizon:
            self._fast_times.popleft()
        # The guard: spacings between consecutive timed packets of one run.
        if not self._not_a_multiple(p):
            return  # the interval may be a multiple of the beat: wait
        single = self._single(list(self._fast_times), (1 - tol) * p, (1 + tol) * p)
        # The measure: each radio's own copies that were not fast.
        for r in self._radios.values():
            while r.kept and r.kept[0] < horizon:
                r.kept.popleft()
        median = single.median() if len(single) >= FIRST_ESTIMATE_SPACINGS else None
        if median is not None:
            self._seed_slot("median", median)
        if not self._measured:
            # The first measure replaces the first guess (B1-05): the
            # candidates' refined values, the guess only as a starting point.
            if median is None:
                return
            per_beat = self._per_beat(p, horizon)
            best, best_fit, win = median, 0, "median"
            for name, cand in (("median", median), ("cur", p), ("per_beat", per_beat)):
                refined = self._refined(name, horizon) if cand is not None else None
                if refined is None or refined[2] <= best_fit:
                    continue
                if self._not_a_multiple(refined[0]):
                    (best, _, best_fit), win = refined, name
            self._p, self._measured = best, True
            self._take(win)
            return
        current = self._refined("cur", horizon)
        best, _, best_fit = current or (p, None, 0)
        win = "cur"
        per_beat = self._per_beat(p, horizon)
        for name, cand in (("first", self._first_p), ("median", median),
                           ("per_beat", per_beat), ("guess", self.settings.beat_s_default)):
            if cand is None or abs(cand - p) <= 1e-9:
                continue
            refined = self._refined(name, horizon)
            if refined is None or refined[2] <= best_fit:
                continue  # a tie keeps the current
            if not self._not_a_multiple(refined[0]):
                continue
            (best, _, best_fit), win = refined, name
        self._p = best
        self._take(win)

    def _not_a_multiple(self, e: float) -> bool:
        """Rule 2's guard over the window's packet spacings, for a value:
        more of them are one beat of it (within a quarter) than are shorter
        than three quarters of a beat, counted in the sorted spacings."""
        tol, sp = FIRST_ESTIMATE_TOLERANCE, self._sp
        short = bisect_left(sp, (1 - tol) * e)
        return bisect_right(sp, (1 + tol) * e) - short > short

    def _single(self, fast: list[float], lo_v: float, hi_v: float) -> _Single:
        """The window's single-beat packet spacings (from `lo_v` to `hi_v`)
        with no fast copy between their two packets: a range of the sorted
        spacings, less those a fast copy falls inside."""
        sp, hist, off = self._sp, self._history, self._h_off
        lo, hi = bisect_left(sp, lo_v), bisect_right(sp, hi_v)
        if not fast:
            return _Single(sp, lo, hi, [])
        if self._h_back:
            # packets out of time order: look at each spacing in turn
            values, prev = [], None
            for e in hist:
                t = e[1] + off
                if prev is not None and e[5] is not None and lo_v <= e[5] <= hi_v and \
                        bisect_right(fast, t) == bisect_right(fast, prev):
                    values.append(e[5])
                prev = t
            values.sort()
            return _Single(values, 0, len(values), [])
        out: set[int] = set()
        ts, head, j = self._h_ts, self._h_head, 0
        while j < len(fast):
            i = bisect_left(ts, fast[j] - off, head)
            if i == len(ts):
                break
            if i > head:
                d = hist[i - head][5]
                if d is not None and lo_v <= d <= hi_v:
                    out.add(i - head)
            # every fast copy up to this packet falls in the same spacing
            j = bisect_right(fast, ts[i] + off, j + 1)
        pos: list[int] = []
        last_d, last_j = None, -1
        for d in sorted(hist[i][5] for i in out):
            last_j = last_j + 1 if d == last_d else bisect_left(sp, d, lo, hi)
            last_d = d
            pos.append(last_j)
        return _Single(sp, lo, hi, pos)

    # ------------------------------------------- the candidates' chains

    def _slot_value(self, name: str) -> float | None:
        """The beat a candidate's chains are grown at: the interval, the
        first estimate, the last median and spacing candidates, the guess."""
        if name == "cur":
            return self._p
        if name == "first":
            return self._first_p
        if name == "guess":
            return self.settings.beat_s_default
        return self._seed[name]

    def _keep(self, r: _Radio, t: float) -> None:
        """A copy kept for the measure: each candidate's chains for the radio
        take it, and so do the radio's spacings (B1-46)."""
        fast_last = self._fast_last(t)
        horizon = t - self.settings.interval_window_s
        for name in _SLOTS:
            c = self._slot_value(name)
            if c is None:
                continue
            st = r.chains.get(name)
            if st is None:
                st = r.chains[name] = _Chains()
            gone = st.trim(horizon)
            if gone is not None:
                self._restep(r, st, c, gone)
            st.step(t, c, fast_last)
        self._trim_pairs(r, horizon)
        if r.kept:
            a = r.kept[-1]
            d = t - a
            usable = d < FIRST_ESTIMATE_SPAN_S and (fast_last is None or fast_last <= a)
            r.pairs.append([a, t, d, usable])
            if usable and r.in_spacings:
                self._spacings.add(d)
        r.kept.append(t)
        while r.kept and r.kept[0] < horizon:
            r.kept.popleft()

    def _trim_pairs(self, r: _Radio, horizon: float) -> None:
        """A radio's spacings whose first copy left the window go."""
        pairs = r.pairs
        while pairs and pairs[0][0] < horizon:
            _a, _b, d, usable = pairs.popleft()
            if usable and r.in_spacings:
                self._spacings.remove(d)

    def _fast_last(self, t: float) -> float | None:
        """The newest fast copy at or before `t`."""
        for f in reversed(self._fast_times):
            if f <= t:
                return f
        return None

    def _fast_between(self, f: float) -> None:
        """A fast copy at `f`: a radio's newest spacing it falls inside is
        no longer usable (one seen after its spacing, at the same time)."""
        for r in self._radios.values():
            if r.pairs:
                pair = r.pairs[-1]
                if pair[3] and pair[0] < f <= pair[1]:
                    pair[3] = False
                    if r.in_spacings:
                        self._spacings.remove(pair[2])

    def _restep(self, r: _Radio, st: _Chains, c: float, after: float) -> None:
        """Step a radio's chains again over its kept copies after `after`:
        its open chain lost every member to the window, and a chain begins
        at the window's first copy."""
        fast = list(self._fast_times)
        for t in r.kept:
            if t > after:
                k = bisect_right(fast, t)
                st.step(t, c, fast[k - 1] if k else None)

    def _reslot(self, name: str) -> None:
        """Build a candidate's chains from the window's copies, at its value
        now: when it first has one, and for the first estimate."""
        c = self._slot_value(name)
        if c is None:
            return
        fast = list(self._fast_times)
        for r in self._radios.values():
            st = r.chains[name] = _Chains()
            for t in r.kept:
                k = bisect_right(fast, t)
                st.step(t, c, fast[k - 1] if k else None)

    def _seed_slot(self, name: str, value: float) -> None:
        first = self._seed[name] is None
        self._seed[name] = value
        if first:
            self._reslot(name)

    def _take(self, name: str) -> None:
        """The winning candidate's chains become the current interval's."""
        if name == "cur":
            return
        for r in self._radios.values():
            st = r.chains.get(name)
            if st is None:
                r.chains.pop("cur", None)
            else:
                r.chains["cur"] = st.clone()

    def _refined(self, name: str, horizon: float) -> tuple[float, float | None, int] | None:
        """A candidate refined: the shared least-squares slope of the radios'
        counted chains at it, its standard error, and the spacings fitted
        (`_line`). Radios with fewer than two copies in the window are left
        out."""
        c = self._slot_value(name)
        acc: list = [0.0, 0.0, 0.0, 0, 0]
        for r in self._radios.values():
            if len(r.kept) < 2:
                continue
            st = r.chains.get(name)
            if st is None or c is None:
                continue
            gone = st.trim(horizon)
            if gone is not None:
                self._restep(r, st, c, gone)
            st.add_to(acc)
        return _line(acc)

    def _per_beat(self, p: float, horizon: float) -> float | None:
        """B1-44's spacing candidate over the window (`_PerBeat.value`), from
        the radios that have two copies or more; its
        value seeds its chains."""
        sp = self._spacings
        for r in self._radios.values():
            want = len(r.kept) >= 2
            self._trim_pairs(r, horizon)
            if want != r.in_spacings:
                for _a, _b, d, usable in r.pairs:
                    if usable:
                        if want:
                            sp.add(d)
                        else:
                            sp.remove(d)
                r.in_spacings = want
        if not sp.d:
            return p
        value = sp.value(p)
        if value is not None:
            self._seed_slot("per_beat", value)
        return value

    def _first_estimate(self, r: _Radio, now: float) -> None:
        """Rule 2's estimate from one radio's own copy spacings, for a beat the
        packets cannot find from the guess (a first measure from the packets
        alone locks onto a fast stretch or a multiple of the beat).

        Its spacings over the last `FIRST_ESTIMATE_SPAN_S` (at least
        `FIRST_ESTIMATE_SPACINGS` of them) must all be whole numbers of the
        candidate within `FIRST_ESTIMATE_FIT`, and no radio's spacing in that
        time may be shorter than three quarters of it: a radio hearing every
        second beat beside one that hears every beat, or the lock's fast
        stretch, then gives no estimate."""
        sp = r.spacings
        span = FIRST_ESTIMATE_SPAN_S
        while any(v >= span for _t, v in sp):
            # A spacing as long as the span is a gap, not a run of copies; it
            # fits some whole number of almost any beat, so the estimate's
            # copies start after the last one (a 76 s gap and 12 s of
            # the fast stretch passed as a 205 ms beat).
            sp.popleft()
        while len(sp) > FIRST_ESTIMATE_SPACINGS and sp[1][0] - sp[1][1] <= now - span:
            sp.popleft()
        if len(sp) < FIRST_ESTIMATE_SPACINGS:
            return  # a few spacings can all be double beats by chance
        start = sp[0][0] - sp[0][1]
        if now - start < span:
            return
        spacings = [v for _t, v in sp]
        tol = FIRST_ESTIMATE_TOLERANCE
        for s in sorted(spacings):
            if s < self.settings.repeat_fold_s:
                continue
            near = [v for v in spacings if abs(v - s) <= tol * s]
            if len(near) < FIRST_ESTIMATE_AGREE:
                continue
            e = _median(near)
            for v in spacings:
                k = round(v / e)
                if k < 1 or abs(v - k * e) > FIRST_ESTIMATE_FIT * e:
                    return  # not one steady beat yet; wait for more copies
            for other in self._radios.values():
                if any(t_end >= start and v < (1 - tol) * e for t_end, v in other.spacings):
                    return  # copies closer than the beat: fast, or a multiple
            if self._measured:
                if not self._from_a_fast_stretch(e, spacings):
                    return  # the interval stands; the fit (B1-44) refines it
                # B1-57: the copies before this steady run were the fast
                # stretch, only not known as fast; the measure forgets them.
                self._forget_before(start)
            guess = self._p
            self._p = self._first_p = e
            self._reslot("cur")
            self._reslot("first")
            self._measured = True
            if abs(e - guess) > 0.05 * guess:
                # Delays learned on the wrong beat mean nothing: learn again.
                for radio in self._radios.values():
                    radio.samp.clear()
                    radio.sorted_u.clear()
                    radio.off = 0.0
                    radio.delay = radio.spread = None
                self._history.clear()
                self._h_ts.clear()
                self._h_head = 0
                self._sp.clear()
                self._h_back = 0
            return

    def _forget_before(self, start: float) -> None:
        """Every radio's kept copies and spacings before `start` leave the
        measure, and each candidate's chains are built again from the rest."""
        for r in self._radios.values():
            while r.kept and r.kept[0] < start:
                r.kept.popleft()
            self._trim_pairs(r, start)
        for name in _SLOTS:
            self._reslot(name)

    def _from_a_fast_stretch(self, e: float, spacings: list[float]) -> bool:
        """Whether the measured interval came from a fast stretch, against a
        steady beat `e` the first estimate's test found (B1-57): the interval
        is shorter than three quarters of `e`, so at `e` it would be a fast
        spacing, and some spacing of that steady run is not a whole number of
        it within `FIRST_ESTIMATE_FIT`. A steady rhythm shorter than the
        interval is what a fast stretch looks like, and is never taken here."""
        p = self._p
        if p >= (1 - FIRST_ESTIMATE_TOLERANCE) * e:
            return False
        return any(abs(v - max(1, round(v / p)) * p) > FIRST_ESTIMATE_FIT * p for v in spacings)
