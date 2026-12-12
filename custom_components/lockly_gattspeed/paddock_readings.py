"""The one place the Paddock filters RSSI (Step RS, RS-96). Pure: no Home
Assistant, no clock of its own.

Two kinds of filter live here and nowhere else:

- **the statistics over a radio's copies** (`second_strongest`, and the
  readings stage's `max3`, `smax3`, `med3s` and `med1`, `ReadingsStage`),
  each over the one window `WINDOW_S` (`med1` over the board's 2 s);
- **the rules over the values those statistics give**: `windowed_trend` (the
  vote's window rule), `recent_points`, `slope`, `is_rising` and `rounded`.

A **vote** is read from one radio's values. On the window rule it takes the
values of the last W (the In score's gate number `inscore_window_s`) up to the
radio's newest value, and only when there are at least three of them spanning
at least three quarters of the window. It is a vote up when their
least-squares slope is at least `VOTE_SLOPE_DB_S` dB a second and their median
is the In score's `inscore_latch_db` above the reference (the lowest since the
radio started hearing the phone); a vote down is the same the other way,
against the highest. The reference is a difference from the radio's own
values, never a level.

L out (`paddock_latch.py`), the In score (`paddock_inscore.py`) and the
arrival presses (`paddock_arrival_presses.py`) all read these, so a change to
a filter or a vote is made here and nowhere else. Each of them keeps its own
field names for these numbers: they are logs vocabulary.
"""

from __future__ import annotations

import bisect
import math
import statistics
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from typing import Any, NamedTuple

VOTE_SPAN_S = 4.0
"""The In score's `span_s` (`InScoreSettings`, its settings record). It was
`trend3`'s span, the last three values of L out's old nodes, which went in
Step LO; the number stays for the In score's record (LO-18b)."""
VOTE_SLOPE_DB_S = 0.5
"""dB a second: a vote needs at least this much slope, in its direction."""

WINDOW_S = 3.0
"""W: the one window of every statistic over the copies (RS-13)."""

VOTE_MIN_POINTS = 3
"""The vote's window needs at least this many values (RS-41)."""
VOTE_MIN_SPAN_FRAC = 0.75
"""... spanning at least this share of the window (RS-41: ¾ W)."""


def slope(points: list[tuple[float, float]]) -> float | None:
    """Least-squares slope of (time, value) points, per second; None when
    every point has the same time. Shared by the Paddock's pure modules: the
    in score and the Auto Unlock press read None as flat."""
    n = len(points)
    mean_t = sum(t for t, _ in points) / n
    mean_v = sum(v for _, v in points) / n
    spread = sum((t - mean_t) ** 2 for t, _ in points)
    if spread == 0:
        return None
    return sum((t - mean_t) * (v - mean_v) for t, v in points) / spread


def recent_points(points: list[tuple[float, float]],
                  window_s: float) -> list[tuple[float, float]]:
    """The (time, value) points of the last `window_s` up to the newest
    point's own time (not "now"): those with `t > end - window_s`, so a point
    exactly `window_s` before the newest is out. Oldest first; [] for none.
    `points` is time-ordered; the walk goes back from its end, so the cost is
    the window's points, never the whole list."""
    if not points:
        return []
    low = points[-1][0] - window_s
    i = len(points)
    while i > 0 and points[i - 1][0] > low:
        i -= 1
    return points[i:]


def windowed_trend(points: list[tuple[float, float]], window_s: float,
                   min_points: int = VOTE_MIN_POINTS,
                   min_span_frac: float = VOTE_MIN_SPAN_FRAC,
                   ) -> tuple[float, float | None] | None:
    """The window rule (RS-30, RS-41): the median and `slope` of
    `recent_points(points, window_s)`, or None unless there are at least
    `min_points` of them spanning at least `min_span_frac` of the window.
    The median is the plain one (an even count: the unrounded mean of the
    two middles); the slope is None when every point has one time. The vote
    passes the defaults (¾ W); the presses pass their own share (½ W) after
    cutting their points themselves."""
    recent = recent_points(points, window_s)
    if (len(recent) < min_points
            or recent[-1][0] - recent[0][0] < min_span_frac * window_s):
        return None
    return statistics.median(v for _t, v in recent), slope(recent)


def is_rising(slope: float | None) -> bool:
    """Whether a trend's slope is a rise: at least `VOTE_SLOPE_DB_S` dB a
    second, None read as flat. The one rising test of the arrival presses,
    their candidate connect presses and the Stepping in page."""
    return (slope or 0.0) >= VOTE_SLOPE_DB_S


def rounded(value: float | None, places: int = 1) -> float | None:
    """For the logs: None stays None. Shared by the Paddock's pure modules."""
    return None if value is None else round(value, places)


def second_strongest(readings: Iterable[tuple[float, float]], now: float,
                     window_s: float = WINDOW_S) -> float | None:
    """The second-strongest value among the (time, value) readings in the
    last `window_s` up to `now` (after `now - window_s`, up to and including
    `now`): the strongest alone when there is only one, None when there are
    none. One loud packet cannot lift it. The one implementation (RS-96)."""
    low = now - window_s
    recent = sorted((v for t, v in readings if low < t <= now), reverse=True)
    if not recent:
        return None
    return recent[1] if len(recent) > 1 else recent[0]


# ── The readings stage (Step RS, RS-10 to RS-16) ──────────────────────────
#
# Every statistic of every radio's copies of every phone, built once a 0.1 s
# tick and read by every gate (RS-10). The copies reader adds the copies; a
# Sidecar's every tell is written in by its feed's stage listener; the
# Listener builds the tick. Pure: no Home Assistant, no clock of its own --
# every value is "at `now`", the `now` it is asked at.

MED1_WINDOW_S = 2.0
"""`med1`'s window: the board's rule, the median of the copies of the last
2 s (RS-12)."""
MED1_MIN_COPIES = 3
"""`med1` is the median only with at least this many copies in its window;
with fewer it is the newest copy itself (RS-12)."""
MED1_HOLD_S = 4.0
"""`med1` is blank once the newest copy is more than this old (RS-12: the
board's 4 s)."""
TELL_STALE_S = 3.0
"""A Sidecar's tell more than this old reads blank; its age is kept (RS-11:
the replay's `TELL_STALE_S`)."""
KEEP_S = MED1_HOLD_S + 1.0
"""How far back a radio's copies are kept: `med1`'s hold, and a second more
for a value asked a little behind the newest copy's read."""

BOARD_KEYS = ("max3", "median1")
"""A Sidecar's values the stage keeps, as its feed tells them."""


def board_median(values: list[float]) -> float | None:
    """The median as the replay takes it (reader E § 1, the replay's
    `board_median`): the middle value of an odd count; of an even count the
    mean of the two middle values with a half rounded up (toward +inf),
    `floor((a + b) / 2 + 0.5)`. So with exactly two copies it is their mean,
    the half rounded up. A float; None for no values."""
    n = len(values)
    if n == 0:
        return None
    ordered = sorted(values)
    mid = n // 2
    if n % 2:
        return float(ordered[mid])
    return float(math.floor((ordered[mid - 1] + ordered[mid]) / 2 + 0.5))


class RunningSeries(list):
    """A (t, value) series, oldest first, with its lowest and highest kept
    as it goes -- a monotonic deque each -- so a reader never takes `min()`
    or `max()` over what is kept: the cost does not grow with the history
    kept (Step RS, RS-22; Rv R5). A list, so the pages and the learner read
    it as before; times are non-decreasing, and it is changed only through
    `add` and `trim`. The presses' climb (`_Climb`) and the In score's
    radio series (`_Vals`) are this (review 2026-11-08, finding 5)."""

    __slots__ = ("_low", "_high")

    def __init__(self, values: Any = ()) -> None:
        super().__init__(values)
        self._low: deque[tuple[float, float]] = deque()
        self._high: deque[tuple[float, float]] = deque()
        self._rebuild()

    def _rebuild(self) -> None:
        self._low.clear()
        self._high.clear()
        for point in self:
            self._push(point)

    def _push(self, point: tuple[float, float]) -> None:
        low, high = self._low, self._high
        while low and low[-1][1] >= point[1]:
            low.pop()
        low.append(point)
        while high and high[-1][1] <= point[1]:
            high.pop()
        high.append(point)

    def add(self, t: float, value: float) -> None:
        """The value at `t`; a second value at the same time replaces the
        first (the presses' one value per tick, RS-20)."""
        point = (t, value)
        if self and self[-1][0] == t:
            self[-1] = point
            self._rebuild()
            return
        self.append(point)
        self._push(point)

    def trim(self, low_t: float) -> None:
        """Keep only the values at or after `low_t`."""
        i = 0
        while i < len(self) and self[i][0] < low_t:
            i += 1
        if i:
            del self[:i]
            for kept in (self._low, self._high):
                while kept and kept[0][0] < low_t:
                    kept.popleft()

    @property
    def lowest(self) -> float | None:
        """The lowest value kept; None with none."""
        return self._low[0][1] if self._low else None

    @property
    def highest(self) -> float | None:
        """The highest value kept; None with none."""
        return self._high[0][1] if self._high else None


class FastReading(NamedTuple):
    """One radio's hearing of one phone at a moment (Step B2-1's shape)."""

    max3: float | None
    """The second-strongest signal of the last 3 s; None with no copy in them."""
    copies: int
    """The copies in those 3 s."""
    age_s: float | None
    """Seconds since the newest copy; None if the radio never had one."""


class StageValue(NamedTuple):
    """One Home Assistant radio's hearing of one phone at a tick (RS-11): the
    statistics over its copies in `(now - WINDOW_S, now]`, and `med1` over
    the board's rule. A blank statistic is None, never zero and never
    silence: silence is `age_s` (RS-12, RS-45)."""

    max3: float | None
    """The second strongest; the one copy alone; None with none
    (`second_strongest`)."""
    smax3: float | None
    """The strict second strongest: None with fewer than 2 copies; with
    exactly 2 the weaker."""
    med3s: float | None
    """The strict median (`board_median`): None with fewer than 2 copies."""
    med1: float | None
    """The newest copy at or before `now`, None once it is over `MED1_HOLD_S`
    old; else the median of the copies of the last `MED1_WINDOW_S` when there
    are at least `MED1_MIN_COPIES`, else that newest copy."""
    copies: int
    """The copies in the 3 s window."""
    age_s: float | None
    """`now` less the newest copy's stamp, never negative; None with no copy
    ever."""
    new: int
    """The copies the tick added (0 for a value asked off the tick)."""
    held: bool
    """The radio holds a lock's link now (`LinkWatch`'s `holding`)."""


class BoardValue(NamedTuple):
    """A GATTspeed Sidecar's newest tell of one phone at a tick, under the
    board's name (RS-11, RS-15): its values as the feed told them, each blank
    once its tell is over `TELL_STALE_S` old."""

    max3: float | None
    median1: float | None
    at: float | None
    """The newest tell's stamp."""
    age_s: float | None
    """`now` less `heard_at`, never negative; kept past the 3 s. None before
    the board's first hearing of the phone. The board's silence (RS-45): a
    window report or an expiry is the board repeating what it heard, not
    hearing the phone again, so neither ends it."""
    source: str | None
    """The board's source, which the presses and the Auto Unlock controller
    key boards by."""
    heard_at: float | None = None
    """The newest hearing's stamp: the `at` of the newest tell marked
    `hearing: True` (`BoardFeed.heard` marks only its own); None before the
    first. The presses' 30 s silence counts a board's hearings by it
    (RS-65)."""
    max3_at: float | None = None
    """The stamp of the tell `max3` came from, None while `max3` is blank: a
    window report carries only the keys that changed, so `at` can be newer
    than the tell that told the Max RSSI. The Auto Unlock controller admits
    the value as the presses' own by this stamp (RS-67; review 2026-11-08,
    finding 1)."""


class CopyWindows:
    """Per radio, per phone: the copies as (stamp, signal) in stamp order, the
    last `KEEP_S` of them; every statistic but `med1` reads `window_s`."""

    def __init__(self) -> None:
        self.window_s = WINDOW_S
        self._windows: dict[tuple[str, str], list[tuple[float, float]]] = {}
        self._newest: dict[tuple[str, str], float] = {}

    def add(self, key: str, phone: str, stamp: float, rssi: float, now: float) -> None:
        """One copy; the copies older than `KEEP_S` behind `now` go."""
        slot = (key, phone)
        window = self._windows.get(slot)
        if window is None:
            window = self._windows[slot] = []
        if not window or stamp >= window[-1][0]:
            window.append((stamp, rssi))
        else:
            # Two addresses of a phone, or two radios of one name, can hand
            # their copies in out of stamp order.
            bisect.insort(window, (stamp, rssi))
        newest = self._newest.get(slot)
        if newest is None or stamp > newest:
            self._newest[slot] = stamp
        low = now - max(self.window_s, KEEP_S)
        if window[0][0] < low:
            del window[:bisect.bisect_left(window, (low, -math.inf))]

    def _cut(self, slot: tuple[str, str], now: float) -> tuple[list, int, int]:
        """The slot's copies, and the bounds of `(now - window_s, now]`."""
        window = self._windows.get(slot) or []
        end = bisect.bisect_right(window, (now, math.inf))
        start = bisect.bisect_right(window, (now - self.window_s, math.inf), 0, end)
        return window, start, end

    def _age(self, slot: tuple[str, str], now: float) -> float | None:
        newest = self._newest.get(slot)
        # A radio's stamp can run a little ahead of the clock the reader is
        # on; an age is never negative.
        return None if newest is None else max(0.0, now - newest)

    def reading(self, key: str, phone: str, now: float) -> FastReading:
        """The radio's reading of the phone at `now` (Step B2-1's shape)."""
        value = self.value(key, phone, now)
        return FastReading(value.max3, value.copies, value.age_s)

    def value(self, key: str, phone: str, now: float, new: int = 0,
              held: bool = False) -> StageValue:
        """Every statistic of the radio's copies of the phone at `now`."""
        slot = (key, phone)
        window, start, end = self._cut(slot, now)
        inside = window[start:end]
        values = [v for _t, v in inside]
        max3 = second_strongest(inside, now, self.window_s)
        if len(values) >= 2:
            smax3: float | None = sorted(values, reverse=True)[1]
            med3s = board_median(values)
        else:
            smax3 = med3s = None
        med1 = None
        if end:
            stamp, rssi = window[end - 1]
            if now - stamp <= MED1_HOLD_S:
                two = bisect.bisect_right(window, (now - MED1_WINDOW_S, math.inf), 0, end)
                recent = [v for _t, v in window[two:end]]
                med1 = board_median(recent) if len(recent) >= MED1_MIN_COPIES else rssi
        return StageValue(max3, smax3, med3s, med1, len(values), self._age(slot, now),
                          new, held)

    def slots(self) -> list[tuple[str, str]]:
        """Every (radio, phone) that has had a copy."""
        return list(self._newest)

    def keys(self, phone: str) -> list[str]:
        """The radios that have had a copy of the phone."""
        return [key for key, pid in self._newest if pid == phone]

    def forget(self, phone: str) -> None:
        """Every radio's copies of the phone."""
        for slot in [s for s in self._newest if s[1] == phone]:
            self._newest.pop(slot, None)
            self._windows.pop(slot, None)


class _Tell:
    """A board's newest tell of one phone: each key's value with its tell's
    stamp (a window report carries only some keys)."""

    __slots__ = ("source", "at", "heard_at", "values")

    def __init__(self, source: str | None) -> None:
        self.source = source
        self.at: float | None = None
        self.heard_at: float | None = None
        self.values: dict[str, tuple[Any, float]] = {}


class ReadingsStage:
    """The readings stage (RS-10, RS-16): per phone, per radio by the name
    the pass keys its tallies by (`scanner.name`; two radios of one name are
    one slot, their copies one window), and per GATTspeed Sidecar under its
    feed's name.

    `add` takes each copy (the copies reader); `tell` each Sidecar tell (its
    feed's stage listener, before the median gate); `tick(now)` builds every
    phone's values at the tick, once, cached on `now`; `values(phone)` is the
    tick's values as built -- the same objects every gate reads; `pass_row`
    the pass's `(max3, med1, age_s)` at its own `now`."""

    def __init__(self) -> None:
        self.windows = CopyWindows()
        self._added: dict[tuple[str, str], int] = {}
        self._boards: dict[str, dict[str, _Tell]] = {}
        self._values: dict[str, dict[str, StageValue | BoardValue]] = {}
        self.at: float | None = None
        """The `now` of the last tick built; None before the first."""

    # -- what goes in --------------------------------------------------------

    def add(self, radio: str, phone: str, stamp: float, rssi: float, now: float) -> None:
        """One copy of the phone by the radio, read at `now`."""
        self.windows.add(radio, phone, stamp, rssi, now)
        slot = (radio, phone)
        self._added[slot] = self._added.get(slot, 0) + 1

    def tell(self, phone: str, board: str, source: str | None,
             tell: Mapping[str, Any]) -> None:
        """A Sidecar's tell of the phone (`BoardFeed.stage_listen`): its `at`
        and those of `BOARD_KEYS` it carries (None a blank), and `hearing`
        (True on a hearing's tell only), which moves the slot's `heard_at`
        forward and nothing else does. Any other key is not read (an old logs
        file's hold-over flag included, LO-63). A tell with no time is not one."""
        at = tell.get("at")
        if not isinstance(at, (int, float)) or isinstance(at, bool):
            return
        slot = self._boards.setdefault(phone, {}).get(board)
        if slot is None:
            slot = self._boards[phone][board] = _Tell(source)
        if source is not None:
            slot.source = source
        slot.at = float(at)
        if tell.get("hearing") is True and (slot.heard_at is None or at > slot.heard_at):
            slot.heard_at = float(at)
        for key in BOARD_KEYS:
            if key in tell:
                slot.values[key] = (tell[key], float(at))

    def forget(self, phone: str) -> None:
        """Every radio's copies of the phone (its addresses left the watch);
        its boards' tells stay, each going blank on its own time."""
        self.windows.forget(phone)
        for slot in [s for s in self._added if s[1] == phone]:
            del self._added[slot]
        values = self._values.get(phone)
        if values is not None:
            self._values[phone] = {name: v for name, v in values.items()
                                   if isinstance(v, BoardValue)}

    # -- the tick ---------------------------------------------------------------

    def tick(self, now: float, held: Callable[[str], bool] | None = None) -> None:
        """Build every phone's values at `now`: each radio's statistics once,
        with the copies added since the last tick (`new`) and `held(radio)`,
        asked once per radio; each board's newest tell."""
        added, self._added = self._added, {}
        holding: dict[str, bool] = {}
        values: dict[str, dict[str, StageValue | BoardValue]] = {}
        for radio, phone in self.windows.slots():
            if held is None:
                hold = False
            elif (hold := holding.get(radio)) is None:
                hold = holding[radio] = bool(held(radio))
            values.setdefault(phone, {})[radio] = self.windows.value(
                radio, phone, now, added.get((radio, phone), 0), hold)
        for phone, boards in self._boards.items():
            row = values.setdefault(phone, {})
            for board, slot in boards.items():
                row[board] = self._board_value(slot, now)
        self._values = values
        self.at = now

    @staticmethod
    def _board_value(slot: _Tell, now: float) -> BoardValue:
        def fresh(key: str) -> Any:
            got = slot.values.get(key)
            if got is None:
                return None
            value, at = got
            if not isinstance(value, (int, float)) or now - at > TELL_STALE_S:
                return None
            return value

        age = None if slot.heard_at is None else max(0.0, now - slot.heard_at)
        max3 = fresh("max3")
        max3_at = slot.values["max3"][1] if max3 is not None else None
        return BoardValue(max3, fresh("median1"), slot.at, age,
                          slot.source, slot.heard_at, max3_at)

    # -- what it gives ------------------------------------------------------------

    def values(self, phone: str) -> dict[str, StageValue | BoardValue]:
        """The last tick's values of the phone as built, by radio or board
        name (a `BoardValue` for a board); {} for a phone with none. The
        same objects every gate read at that tick."""
        return self._values.get(phone, {})

    def slot(self, phone: str, name: str) -> StageValue | BoardValue | None:
        """One radio's or board's value at the last tick; None if none."""
        return self._values.get(phone, {}).get(name)

    def radios(self, phone: str, now: float) -> dict[str, StageValue]:
        """The Home Assistant radios' values of the phone at `now`: the tick's
        own when `now` is the last tick's, else worked out at `now` (with
        `new` 0 and `held` False)."""
        if now == self.at:
            return {name: v for name, v in self.values(phone).items()
                    if isinstance(v, StageValue)}
        return {radio: self.windows.value(radio, phone, now)
                for radio in self.windows.keys(phone)}

    def boards(self, phone: str, now: float) -> dict[str, BoardValue]:
        """The Sidecars' values of the phone at `now`, by board name."""
        return {board: self._board_value(slot, now)
                for board, slot in (self._boards.get(phone) or {}).items()}

    def pass_row(self, phone: str, now: float) -> dict[str, tuple[Any, Any, Any]]:
        """The pass's row at its `now` (RS-17): per Home Assistant radio
        `(max3, med1, age_s)`; per Sidecar `(its max3 tell, its median1,
        age_s)`. A blank is None."""
        row: dict[str, tuple[Any, Any, Any]] = {
            radio: (v.max3, v.med1, v.age_s) for radio, v in self.radios(phone, now).items()}
        for board, v in self.boards(phone, now).items():
            row[board] = (v.max3, v.median1, v.age_s)
        return row
