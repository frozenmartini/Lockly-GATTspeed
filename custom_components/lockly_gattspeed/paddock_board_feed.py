"""A GATTspeed Sidecar's hearing of the household's phones, kept for the Paddock.

`BoardFeed` is one board's feed: what it last heard of each phone (the max and
median signal, and the newest raw advert), when each value goes unknown, and
who is told of a change. `BOARD_FEEDS` holds the feed of every Sidecar set up
now; `_FEEDS_EVER` keeps each board's one feed object across its card's reloads
(`feed_for`, `feed_known`). The Sidecar's card writes the feeds; the Paddock's
`Listener`, its crossings and its arrival presses read them.

Moved here from `paddock.py` word for word (rework #89). Nothing here imports
the Paddock, so every Paddock module may import this one.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass
class BoardFeed:
    """A GATTspeed Sidecar's hearing of the household's phones (step 4,
    owner 2026-09-28), for the Paddock.

    The board matches each advert itself and sends back, per phone, its max
    and median signal (firmware 2026.10.23.1 on) -- no advert, no address. So it is one more radio to the
    Paddock without being one of Home Assistant's: not a Bluetooth proxy."""

    name: str
    """The board's name, shown in *Heard by* and in the logs files."""
    source: str = ""
    """The board's Bluetooth address, as `BOARD_FEEDS` keys it."""
    copies: dict[str, tuple[float, int | None]] = field(default_factory=dict)
    """phone_id -> (when heard, on the radios' monotonic clock; its signal)."""
    readings: dict[str, dict[str, Any]] = field(default_factory=dict)
    """phone_id -> the board's newest reading of it (firmware 2026.10.1.1 on):
    `at` (its stamp), `median1` (the median of the
    raw adverts of the board's last 2 s, or the latest advert when there are
    fewer than 3; firmware 2026.10.1.3 on, 2026.10.1.2 sent a 1 s median),
    and `max3` (the second-strongest raw advert under 3 s old; 2026.10.1.3
    on). What the per-phone sensors in the board's own YAML
    used to give, now from the board without a reflash per phone (owner,
    2026-10-01)."""
    listeners: list[Callable[[str, dict[str, Any]], None]] = field(default_factory=list)
    """Told of every new reading: (phone_id, reading). The Paddock's feed
    sensors. Also told when a value goes unknown: then the reading carries
    only `at` (the moment it did) and the keys that went None."""
    stage_listeners: list[Callable[[str, dict[str, Any]], None]] = field(default_factory=list)
    """Told of every tell as it arrives (`stage_listen`), before the median
    gate: the readings stage and the crossing recorder's board route (Step
    RS, RS-15)."""
    clock: Callable[[], float] | None = None
    """The radios' monotonic clock, which `at` is on; set by the card (a
    plain function: the feed outlives the card, and must not keep it)."""
    paddocks: set[str] = field(default_factory=set)
    """The Paddocks that have read this feed at their setup, by entry id: the
    card's setup reloads any other, which set up before the feed existed. A
    listener is no sign of it -- a Paddock with no phones adds none."""
    call_later: Callable[[float, Callable[[], None]], Callable[[], None]] | None = None
    """(delay, fn) -> cancel; set by the card. Without it nothing expires."""
    _expiry: dict[str, Callable[[], None]] = field(default_factory=dict)
    _median_at: dict[str, float] = field(default_factory=dict)
    _tot_at: dict[str, float] = field(default_factory=dict)
    """phone_id -> when its advert count was last told (`raw`)."""

    def listen(self, listener: Callable[[str, dict[str, Any]], None]) -> Callable[[], None]:
        """Add `listener`; returns its removal, which does nothing once it is
        gone (refactor sweep 2026-10-03: a second removal raised, and
        stopped an unload taking it off the remaining feeds)."""
        self.listeners.append(listener)

        def _remove() -> None:
            if listener in self.listeners:
                self.listeners.remove(listener)
        return _remove

    def stage_listen(self, listener: Callable[[str, dict[str, Any]], None]
                     ) -> Callable[[], None]:
        """Add a stage listener (RS-15); returns its removal, which does
        nothing once it is gone. Told `(phone_id, tell)` at every tell --
        every hearing (`heard`), every report with no hearing (`window`),
        every expiry -- before the median gate, so a `median1` the sensors'
        once-a-second gate drops still reaches it: the tell's `at`, those of
        `max3` and `median1` the tell carries (a blank as None),
        `hearing` (True on a hearing's tell only: a window or
        expiry tell is the board repeating what it heard), `source` and
        `board`. `readings`, the tells to `listeners` and the sensors are
        unchanged by it."""
        self.stage_listeners.append(listener)

        def _remove() -> None:
            if listener in self.stage_listeners:
                self.stage_listeners.remove(listener)
        return _remove

    def _stage_tell(self, phone_id: str, at: Any, values: dict[str, Any],
                    hearing: bool = False) -> None:
        if not self.stage_listeners:
            return
        tell = {"at": at, **{key: values[key] for key in ("max3", "median1")
                             if key in values},
                "hearing": bool(hearing),
                "source": self.source, "board": self.name}
        for listener in list(self.stage_listeners):
            try:
                listener(phone_id, dict(tell))
            except Exception:  # noqa: BLE001 - a listener never stops the feed
                continue

    def heard(self, phone_id: str, reading: dict[str, Any]) -> dict[str, Any]:
        """A new hearing of the phone; returns the reading told: with
        `hearing: True`, which only this method puts in a told reading (a
        window or expiry tell never has it, so the presses' 30 s silence
        counts real hearings by it). A blank is told as a blank, the board
        holding a lock's link or not (LO-63)."""
        reading = {**reading, "source": self.source, "board": self.name}
        at = reading.get("at")
        # Every tell reaches the stage before the median gate (RS-15), a
        # hearing's marked as one: the stage's `heard_at` (RS-45, RS-65).
        self._stage_tell(phone_id, at, reading, hearing=True)
        told = reading
        previous = self.readings.get(phone_id)
        if "median1" in reading and previous is not None and not self._median_due(phone_id):
            # Inside a second of the last: the median stands as it was.
            reading = {**reading, "median1": previous.get("median1")}
            told = {k: v for k, v in reading.items() if k != "median1"}
        elif "median1" in reading:
            self._median_taken(phone_id)
        told = {**told, "hearing": True}        # on the tell only, never stored
        if previous is not None:
            # The raw advert and the count are the board's reply's, not the
            # hearing's (`raw`): a hearing keeps them as they stand.
            reading = {**{k: previous[k] for k in RAW_KEYS if k in previous}, **reading}
        self.readings[phone_id] = reading
        self._tell(phone_id, told)
        self._arm_expiry(phone_id)
        return told

    def raw(self, phone_id: str, rssi: int | None, tot: int | None) -> dict[str, Any]:
        """The newest raw advert of the phone in a board's reply, and the
        board's running count of its adverts (`tot`), for the phone's Raw
        RSSI and Adverts sensors only (rework #26). Not a hearing: `at`,
        `copies`, the hearing keys and the stage are untouched, and neither
        key is in the stage's `BOARD_KEYS`, so no rule or gate reads them.
        `raw` is told at every reply that carries an advert and goes unknown
        `FEED_UNKNOWN_S["raw"]` after its own stamp (`raw_at`); `tot` is told
        at most once a second, when it moved, and never goes unknown.
        Returns what was told."""
        now = self.clock() if self.clock is not None else None
        reading = dict(self.readings.get(phone_id) or {})
        changed: dict[str, Any] = {}
        if isinstance(rssi, int) and not isinstance(rssi, bool) and now is not None:
            changed["raw"] = rssi
            reading["raw_at"] = now
        if (isinstance(tot, int) and not isinstance(tot, bool) and tot != reading.get("tot")
                and self._tot_due(phone_id, now)):
            changed["tot"] = tot
            if now is not None:
                self._tot_at[phone_id] = now
        if not changed:
            return {}
        self.readings[phone_id] = {**reading, **changed}
        self._tell(phone_id, {"at": now, **changed, "source": self.source, "board": self.name})
        if "raw" in changed:
            self._arm_expiry(phone_id)
        return changed

    def _tot_due(self, phone_id: str, now: float | None) -> bool:
        last = self._tot_at.get(phone_id)
        return now is None or last is None or now - last >= TOT_EVERY_S - 0.001

    def _median_due(self, phone_id: str) -> bool:
        last = self._median_at.get(phone_id)
        return (self.clock is None or last is None
                or self.clock() - last >= MEDIAN_EVERY_S - 0.001)

    def _median_taken(self, phone_id: str) -> None:
        if self.clock is not None:
            self._median_at[phone_id] = self.clock()

    def window(self, phone_id: str, values: dict[str, Any]) -> dict[str, Any]:
        """The board's 3 s window as it stands at a report with no new hearing
        (owner, 2026-10-01: the max is of readings under 3 s old, so a strong
        reading aging out lowers it between hearings, and the median is taken
        at every report). Not a hearing: only the window's keys that changed
        are kept and told, dated now. The window going empty (the board's
        null, nothing heard for 3 s) blanks the max too (owner, 2026-10-02:
        no longer held), and the median goes -- the board holding a lock's link or not (LO-63).
        Returns what changed."""
        reading = self.readings.get(phone_id)
        if reading is None or "at" not in reading or self.clock is None:
            # No hearing yet: none, or only `raw`'s keys (the board sends its
            # count for every listed phone, heard or not; review of Plan B).
            return {}
        now = self.clock()
        values = dict(values)
        # Every report reaches the stage before the median gate (RS-15).
        self._stage_tell(phone_id, now, values)
        changed = {key: values[key] for key in ("max3",)
                   if key in values and values[key] != reading.get(key)}
        # The median follows every report -- the board takes it over the last
        # 2 s at each one -- null included (nothing for 4 s), at most once a
        # second.
        if ("median1" in values and values["median1"] != reading.get("median1")
                and self._median_due(phone_id)):
            changed["median1"] = values["median1"]
            self._median_taken(phone_id)
        if changed:
            self.readings[phone_id] = {**reading, **changed}
            self._tell(phone_id, {"at": now, **changed,
                                  "source": self.source, "board": self.name})
        return changed

    def _tell(self, phone_id: str, reading: dict[str, Any]) -> None:
        for listener in list(self.listeners):
            try:
                listener(phone_id, reading)
            except Exception:  # noqa: BLE001 - a listener never stops the feed
                continue

    def _arm_expiry(self, phone_id: str) -> None:
        """The next of the phone's values to go unknown, timed from its
        hearing (review 2026-10-01 #5: the board's YAML sensors did this
        with `timeout:`, and nothing else ages a pushed state)."""
        if (cancel := self._expiry.pop(phone_id, None)) is not None:
            cancel()
        reading = self.readings.get(phone_id) or {}
        if self.clock is None or self.call_later is None:
            return
        due = [stamp + s for key, s in FEED_UNKNOWN_S.items()
               if reading.get(key) is not None
               and isinstance(stamp := reading.get(FEED_STAMPS.get(key, "at")), (int, float))]
        if due:
            self._expiry[phone_id] = self.call_later(
                max(0.0, min(due) - self.clock()), lambda: self._expire(phone_id))

    def _expire(self, phone_id: str) -> None:
        self._expiry.pop(phone_id, None)
        reading = self.readings.get(phone_id)
        if reading is None or self.clock is None:
            return
        now = self.clock()
        gone = [key for key, s in FEED_UNKNOWN_S.items()
                if reading.get(key) is not None
                and isinstance(stamp := reading.get(FEED_STAMPS.get(key, "at")), (int, float))
                and now >= stamp + s - 0.001]
        if gone:
            if any(key not in RAW_KEYS for key in gone):
                # The stage hears of the hearing's keys only.
                self._stage_tell(phone_id, now,
                                 {key: None for key in gone if key not in RAW_KEYS})
            self.readings[phone_id] = {**reading, **dict.fromkeys(gone)}
            self._tell(phone_id, {"at": now, **dict.fromkeys(gone),
                                  "source": self.source, "board": self.name})
        self._arm_expiry(phone_id)


FEED_UNKNOWN_S = {"median1": 4.0, "max3": 4.0, "raw": 4.0}
"""How long after its hearing a feed value stands (owner, 2026-10-01). The
median keeps no last value: the board sends null 4 s after the last hearing,
and this is the backstop should the board stop answering. The max keeps
none either since 2026-10-02 (owner): the board sends null 3 s
after the last hearing, and this is their backstop. The newest raw advert
(`raw`, rework #26) goes 4 s after its own stamp, like the max."""

FEED_STAMPS = {"raw": "raw_at"}
"""A feed key timed from its own stamp rather than the hearing's `at`."""

RAW_KEYS = ("raw", "raw_at", "tot")
"""The keys `BoardFeed.raw` keeps: the reply's newest raw advert, its stamp
and the board's running count. Never a hearing, never the stage's."""

TOT_EVERY_S = 1.0
"""At most one tell of a phone's advert count a second (`BoardFeed.raw`)."""

MEDIAN_EVERY_S = 1.0
"""The median is written at most this often (owner, 2026-10-01: "about once
per second"); the board reports on every hearing, and at least this often."""


BOARD_FEEDS: dict[str, BoardFeed] = {}
"""Every set-up Sidecar's feed, by board source. The Sidecar's card writes it;
the Paddock reads it on every pass. Module state, like `paddock.MEMORY`."""

_FEEDS_EVER: dict[str, BoardFeed] = {}
"""One `BoardFeed` per board source for as long as Home Assistant runs: a
Sidecar's reload -- every phone added or removed reloads it -- sets up a new
card, but the Paddock's feed sensors and its feed listener are bound to the
object (review 2026-10-01), so the object outlives the card. `BOARD_FEEDS`
holds it only while the card is set up."""


def feed_for(source: str, name: str) -> BoardFeed:
    """The board's feed, the same object across the card's reloads, with its
    hearings cleared and its listeners kept. Its readings stay, each going
    unknown on its own time, as the sensors showing them have no other way
    to hear that one went (review 2026-10-01 #5)."""
    feed = _FEEDS_EVER.get(source)
    if feed is None:
        feed = _FEEDS_EVER[source] = BoardFeed(name=name, source=source)
    feed.name = name
    feed.source = source
    feed.copies.clear()
    return feed


def feed_known(source: str) -> BoardFeed | None:
    """The board's feed object, set up now or not: the one its card uses and
    will use again (`feed_for`). For a listener that must be on the feed
    before the card's setup finishes (the Auto Unlock controller, told of a
    card at its first evidence, which comes before the card puts its feed in
    `BOARD_FEEDS`). None for a board no card has ever had."""
    return BOARD_FEEDS.get(source) or _FEEDS_EVER.get(source)
