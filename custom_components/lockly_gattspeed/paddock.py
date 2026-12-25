"""The Paddock: the household's phones, and which are home.

The Paddock is a second kind of entry in this integration, one per house. It
never signs in to Lockly and holds no lock. It keeps the phones the household
wants tracked, one sub-entry each: a name, the phone's Identity Resolving Key
(IRK), and a random id for the phone's entities.

**Why a phone's IRK and not its address.** An iPhone changes its Bluetooth
address every few minutes. The IRK is the key that recognises each new
address as the same phone. It is also what lets anyone with it follow that
phone, so it is treated like a password:

- it is never written to a logs file, a diagnostics dump or a log line;
- it is never part of a `unique_id` or a name (Private BLE Device puts it in
  both, and nothing here copies that);
- a form never shows it back, not even to its owner.

**Phones belong to the house, not to a lock** (owner, 2026-09-25), so a house
with several locks, or several GATTspeed Sidecars, has one list for all of
them.

**How a phone is heard.** Home Assistant's Bluetooth manager drops most of an
iPhone's advertisements before any integration sees them (an Apple message
type filter; Handoff, 0x0c, is most of what an idle iPhone sends). That is why
Private BLE Device marks people away while they are home. Every radio keeps
its own copy of what it heard from *before* that filter, so `Listener` reads
those copies once a second, from every radio Home Assistant has, and matches
each address against the phones' IRKs. Bermuda reads the same copies.

**Home and away** -- the non-Sidecar Paddock home/away presence algorithm
(owner, 2026-10-04; it replaced the 2026-09-25 silence rule, its away delay,
its doors and its quiet limit):
- home once some radio has heard the phone anew in `HOME_HEARD_IN_A_ROW`
  passes in a row (5 s);
- away after `AWAY_SILENT_S` with no radio hearing it (5 minutes);
- after a restart, each phone keeps the state it had until one of those two
  happens. A restart never looks like someone leaving and coming back, so it
  can't set off an arrival automation.

On a door with a GATTspeed Sidecar, crossings decide both ways: away by a crossing out, home by a crossing in. Hearing does not
bring a phone home there; the `inside_without_crossing` fallback does, after
some steady minutes. The 5-minute silence still sends a phone away, as the
fallback for someone who left without a crossing seen. While that door's
contact is unavailable, its verdicts are not taken; the other Sidecar doors'
still are, and hearing still never brings a phone home. Only with every
Sidecar door's contact unavailable does the rule above decide both ways.

The watched doors are each Sidecar's door and no others: the door contact of
the lock it serves, or, on a board that serves no lock, the contact chosen in
its Lock select. They matter for the crossings, not for this rule.

**Where the rest lives.** The Sidecars' feeds are in `paddock_board_feed`, the
doors in `paddock_doors`, a press sent to the lock and the locks' log records
in `paddock_lock_follow`, and which entry is which in `paddock_kinds`.

**An arrival holds nothing.** Until 2026-09-28 an Option turned every lock's
GATTspeed on when a phone came home. The owner dropped it: it held the lock
from the moment someone was marked home, and what that does to Apple Home
(Bluetooth only) and a Secure Link hub (which reaches its lock over Bluetooth)
is unknown -- a lock reported offline, an alarm, a drained battery. A house
that wants the old behaviour cannot have it any more: the GATTspeed hold
switch was retired on 2026-10-13 and the integration now connects only for
work (kept a minute after use without Apple Home, released at once with it).
(A Sidecar's Auto Unlock and the
door-signal learner also listened for arrivals; both were taken out on
2026-10-01 as not viable, to be redone.)

**Meters, on development installs only** (owner, 2026-09-25: "I want to be
able to see and measure"). They are the development overlay's (Stage B step
12): its Paddock session reads `paddock_meters: on` from the install marker
at its prepare, adds the platforms they need (`extra_platforms`) and makes
the entities. A HACS install has neither the overlay nor the marker, so no
meters, and this module never reads that line.
"""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback

from .automation_feed import (
    AUTO_UNLOCK_CONNECT_PRESS,
    AUTO_UNLOCK_PRESS,
    press_record,
    send,
    tracker_entity_id,
)
from .const import DOMAIN, last_used_by_unique_id
from .homekit_adv import APPLE_MFR_ID
from .logs import Logs, async_logs_ready
from .paddock_board_feed import BOARD_FEEDS, BoardFeed, feed_known
from .paddock_board_feed import (  # noqa: F401 - the tests read these through `paddock`
    _FEEDS_EVER, FEED_UNKNOWN_S, feed_for)
from .paddock_copies import CopiesReader, FastReading, percentile
from .paddock_doors import (_boards_on_door, _door_boards, _door_sidecar_card,
                            _lock_door_sources, _lock_on_door, _lockless_door_sources,
                            async_check_paddock_doors, door_cards, sidecar_doors_of,
                            watched_doors)
from .paddock_doors import _sidecar_card_on  # noqa: F401 - a test reads it through `paddock`
from .paddock_kinds import is_paddock
from .paddock_kinds import (  # noqa: F401 - other modules and the tests read these from here
    CONF_KIND, PADDOCK_KIND, is_lock)
from .paddock_links import LinkWatch
from .paddock_lock_follow import _act_at_door, _follow_lock_records, door_lock
from .unload import discarding

_LOGGER = logging.getLogger(__name__)

PADDOCK_UNIQUE_ID = "paddock"
"""One Paddock per house, so its `unique_id` is fixed."""
PADDOCK_TITLE = "Paddock"

SUBENTRY_PHONE = "phone"
CONF_IRK = "irk"
"""The IRK as 32 lowercase hex characters, the form Private BLE Device stores."""
CONF_BEACON = "beacon"
"""An Android phone's iBeacon UUID, 32 lowercase hex characters, in place of an
IRK. The Home Assistant Companion app's *BLE Transmitter* sensor sends it
(owner, 2026-09-28): Android changes the phone's Bluetooth address like an
iPhone does, but this ID stays put. Kept like an IRK: never shown back, never
logged."""
CONF_BEACON_MAJOR = "beacon_major"
CONF_BEACON_MINOR = "beacon_minor"
"""Optional: an iBeacon's two 16-bit numbers. Left out, any value matches."""

IBEACON_PREFIX = b"\x02\x15"
"""iBeacon: Apple's company id, then type 0x02 and length 0x15, then the
16-byte UUID, major and minor big-endian, and the measured power."""

CONF_PHONE_ID = "phone_id"
"""A random id made when the phone is added; its entities' `unique_id`s
start from it. Never derived from the IRK."""

HOME_HEARD_IN_A_ROW = 5
"""Away -> home: some radio has a new copy of the phone in this many passes in
a row, 5 s at one pass a second (owner, 2026-10-04). Not while a Sidecar
door's crossings decide an away phone."""

AWAY_SILENT_S = 300.0
"""Home -> away: this long with no radio hearing the phone (owner, 2026-10-04:
5 minutes). On every Paddock; behind the crossings it is the fallback."""


@dataclass(frozen=True)
class Clock:
    """The non-Sidecar rule's clock, one value for the whole Paddock: heard
    anew this many passes in a row brings an away phone home
    (`home_in_a_row`), unheard this long sends a home phone away
    (`away_silent_s`), and how long after a crossing decides the rule waits
    before it may write the opposite (`hold_s`, none today). The defaults
    are today's rule."""

    home_in_a_row: int = HOME_HEARD_IN_A_ROW
    away_silent_s: float = AWAY_SILENT_S
    hold_s: float = 0.0

INSIDE_WITHOUT_CROSSING_MIN = 2
"""The fallback that heals a missed crossing in: a phone away by crossing
that some radio hears at its at-home rate for this many minutes in a row is
home again (`inside_without_crossing`). The safe direction only; nothing
sends a phone away by hearing alone. It is the house's value, kept fixed
(no Option) until the signal fingerprint replaces this timer (owner,
2026-10-09, plan § 3)."""
STEADY_HEARD_S = 45
"""A radio hearing the phone at least this many seconds of a minute is the
at-home rate (the house: 55-60 s a minute)."""

FOLLOWERS: dict[str, Callable[[], None]] = {}
"""The crossing recorder's lock follower, by Paddock entry id: called on every
pass so a lock that finished setting up after the Paddock is followed too."""


LISTEN_S = 1.0
"""How often every radio's copies are read. Bermuda uses 1.05 s."""

COPIES_S = 0.1
"""How often every radio's copies of the phones are read again for each
radio's `max3` (`paddock_copies`, Step B2-1). The pass above does not read it."""

SHOW_EVERY_S = 60.0
"""How often a home phone's radio and signal are refreshed on its entity.
Every change is written to Home Assistant's history, and a signal that moves
every second would fill it with nothing anyone reads."""

SUMMARY_S = 60.0

FRESH_S = 2 * LISTEN_S
"""A radio's first copy of a phone counts as a hearing only if it is this
recent: a radio keeps copies for minutes, and a copy from before the Paddock
started listening isn't a hearing in its first minute."""

STEPPING_IN = "stepping_in"
STEPPING_OUT = "stepping_out"


def phase_of(home: bool | None) -> str | None:
    """A phone's phase (owner, 2026-10-02): stepping in while the Paddock has
    it away, stepping out while home, by whichever route it got there; None
    while not yet known. The crossing gates take it at each door opening:
    stepping in is judged by the in gate, stepping out by the out gates. So
    it is the tracker's own state, and a restart restores it with the
    tracker -- nothing of its own to keep."""
    return None if home is None else (STEPPING_OUT if home else STEPPING_IN)


RESOLVED_CAP = 4096
"""Addresses whose match is remembered; cleared whole when exceeded."""

PLATFORMS: list[Platform] = [Platform.DEVICE_TRACKER]


def paddock_entry(hass: HomeAssistant) -> Any:
    """The house's Paddock entry, or None. An ignored one does not count."""
    return next((e for e in hass.config_entries.async_entries(DOMAIN)
                 if is_paddock(e) and getattr(e, "source", None) != "ignore"), None)


def phones(entry: Any) -> list[Any]:
    """The Paddock's phone sub-entries."""
    return [s for s in entry.subentries.values()
            if s.subentry_type == SUBENTRY_PHONE]


@dataclass(frozen=True)
class Beacon:
    """An Android phone's iBeacon, as it is matched."""

    uuid: bytes
    major: int | None = None
    minor: int | None = None

    def matches(self, seen: tuple[bytes, int, int] | None) -> bool:
        return (seen is not None and seen[0] == self.uuid
                and self.major in (None, seen[1]) and self.minor in (None, seen[2]))


def beacon_of(data: Any) -> Beacon | None:
    """A phone sub-entry's beacon, or None for a phone matched by its IRK."""
    if not data.get(CONF_BEACON):
        return None
    return Beacon(bytes.fromhex(data[CONF_BEACON]),
                  data.get(CONF_BEACON_MAJOR), data.get(CONF_BEACON_MINOR))


def parse_beacon_uuid(text: str) -> bytes | None:
    """A UUID as the Companion app shows it -- with or without dashes or
    braces, any case -- or None if it is not one."""
    text = text.strip().strip("{}")
    try:
        key = bytes.fromhex(text.replace("-", "").replace(" ", ""))
    except ValueError:
        return None
    return key if len(key) == 16 else None


def ibeacon_of(manufacturer_data: Any) -> tuple[bytes, int, int] | None:
    """The iBeacon in an advert's manufacturer data: (uuid, major, minor)."""
    data = (manufacturer_data or {}).get(APPLE_MFR_ID)
    if not data or len(data) < 22 or bytes(data[:2]) != IBEACON_PREFIX:
        return None
    data = bytes(data)
    return (data[2:18], int.from_bytes(data[18:20], "big"),
            int.from_bytes(data[20:22], "big"))


def tracked(sub: Any) -> bool:
    """Whether a phone sub-entry can be listened for: it has an IRK or a
    beacon. A phone with neither is on the list for its notifications only
    (`notify_phones.py`), and invisible to everything that listens. The same
    test as the Sidecar board's phone list (`sidecar_card_phones.phone_list`)."""
    data = getattr(sub, "data", None) or {}
    return bool(data.get(CONF_IRK)) or beacon_of(data) is not None


def name_error(name: str, others: Iterable[str]) -> str | None:
    """Why a phone name can't be used, or None.

    Names must differ, ignoring case: two phones both called "iPhone" would
    get entities Home Assistant tells apart only by a `_2`."""
    if not name:
        return "name_required"
    if name.casefold() in {other.casefold() for other in others}:
        return "name_taken"
    return None


def is_resolvable(address: str) -> bool:
    """A resolvable private address: the kind an IRK can recognise. Its top
    two bits are 01; anything else can't be one of our phones."""
    try:
        return int(address[:2], 16) >> 6 == 0b01
    except ValueError:
        return False


class AddressCache:
    """Which phone an address belongs to, worked out once per address.

    `match` is tried only for resolvable addresses, and only the first time
    an address is seen: after that it is a dictionary lookup, looked up
    before anything else (code review 2026-09-25 #13). Cleared whole at
    `RESOLVED_CAP`. A `match` that raises is not remembered, so the address
    is tried again next time.
    """

    def __init__(self, match: Callable[[str], Any]) -> None:
        self._match = match
        self._seen: dict[str, Any] = {}

    def __call__(self, address: str) -> Any:
        try:
            return self._seen[address]
        except KeyError:
            pass
        if len(self._seen) >= RESOLVED_CAP:
            self._seen.clear()
        found = self._match(address) if is_resolvable(address) else None
        self._seen[address] = found
        return found


@dataclass
class Phone:
    """One tracked phone, as the listener sees it."""

    subentry_id: str
    name: str
    phone_id: str
    matches: Callable[[str], bool]
    """Whether an address belongs to this phone (its IRK, behind a cipher).
    Never true for an Android phone: its address says nothing; its beacon does."""
    beacon: Beacon | None = None
    """An Android phone's iBeacon, matched in the advert rather than the address."""
    last_heard: float | None = None
    """The newest stamp any radio holds for this phone, on the radios' clock."""
    radio: str | None = None
    rssi: int | None = None
    home: bool | None = None
    """The decided state; None until restored or first decided."""
    started: float = -math.inf
    """When this phone was first listened for: its silence counts from here
    until it is first heard. A phone added to a running Paddock gets its
    own."""
    shown: dict = field(default_factory=dict)
    """The entity's attributes as last written."""
    shown_at: float = -math.inf
    heard_in_a_row: int = 0
    """Passes in a row in which some radio heard it anew."""
    away_since: float | None = None
    """When it went away, this run; None if it didn't here."""
    steady_minutes: int = 0
    """Minutes in a row some radio heard an away phone at the at-home rate
    (the `inside_without_crossing` fallback)."""
    tallies: dict = field(default_factory=dict)
    """Every radio that has heard it: radio name -> `RadioTally`."""
    phase_change: dict = field(default_factory=dict)
    """The newest change of phase (`Listener._phase`): `since` (UTC), `was`,
    `reason`, and on a change to stepping out its sub gates."""
    home_set: set = field(default_factory=set)
    """The wide interior set (house with doors, logged only): the radios,
    door boards left out, that heard this phone at the at-home rate
    (`STEADY_HEARD_S` seconds in a minute) in the last full minute it was home.
    Kept as it stood while the phone is away. It is what a later step compares
    the current minute against, "not fewer radios than when last home", never
    a count and never a signal level. Nothing reads it to decide yet."""
    home_mark: tuple | None = None
    """The state and the `phase_change` record as they stood at the last
    minute's end. `_phase` makes a new `phase_change` dict on every change, so
    the same object at the next minute's end means no change in between, even
    a flip away and back, and the set is only taken over a whole minute spent
    home (`Listener._take_home_set`)."""


@dataclass
class RadioTally:
    """One radio's hearing of one phone."""

    last: float
    """The newest stamp this radio holds for the phone."""
    heard: int = 0
    """Passes this minute in which this radio heard it: about seconds."""
    this_pass: bool = False
    last_rssi: int | None = None
    """The signal of the newest copy, for the crossing recorder."""


@dataclass
class Memory:
    """What a Paddock remembers across its own reloads, but not across a
    Home Assistant restart (code review 2026-09-25 #4).

    Adding a phone or changing an Option reloads the Paddock. Without this,
    every phone's silence would be counted from the reload, although nothing
    restarted and the radios never stopped listening.
    """

    started: float | None = None
    phones_started: dict[str, float] = field(default_factory=dict)
    """Each phone's start, by `phone_id`. A phone added after the Paddock
    started has a start of its own: without it, a phone added a few minutes
    in went away a second after it was added, before it could be heard
    (live, 2026-09-25)."""
    door_best: dict[str, Any] | None = None
    """Each phone's learned best at each door board, its arrivals in order
    (`paddock_door_best.DoorBestLearner.to_dict`), as of the last arrival.
    Saved to storage too (`DoorBestStore`); this copy is for a reload."""
    door_best_read_only: bool = False
    """The door-best store's file would not read at the first setup, so it is
    never written over this session: carried here so a reload's new store
    stays read-only too (review Rv #5)."""
    away_radio: dict[str, Any] | None = None
    """Each phone's Learned Away Radio, its candidate and run
    (`paddock_away_radio.AwayRadioLearner.to_dict`), as of the last away.
    Saved to storage too (`AwayRadioStore`); this copy is for a reload."""
    away_radio_read_only: bool = False
    """The away-radio store's file would not read at the first setup: the
    same carry as `door_best_read_only`."""


MEMORY: dict[str, Memory] = {}
"""Keyed by the Paddock's entry id. Module state: this integration never
subscripts `hass.data`. Dropped when the Paddock is
removed."""


class LearnedStore:
    """Something the Paddock learned, kept in Home Assistant's storage so a
    restart does not start it over: one small dict, names only. Each kind
    has its own version and key (`VERSION`, `KEY`).

    The same pattern as a lock's radio record (`radio_record.RadioRecordStore`):
    a change is saved a little after it (`SAVE_DELAY_S`), and the unload
    writes at once. A file that will not read is left as it is and never
    written over this session; it is never a setup failure."""

    SAVE_DELAY_S = 30
    VERSION: int
    KEY: Callable[[str], str]
    """The storage version and key; each store below sets its own."""

    def __init__(self, hass: Any, entry_id: str, read_only: bool = False) -> None:
        from homeassistant.helpers.storage import Store

        self._store = Store(hass, self.VERSION, self.KEY(entry_id))
        self._read_only = read_only

    async def async_load(self) -> dict[str, Any] | None:
        try:
            data = await self._store.async_load()
        except Exception:  # noqa: BLE001 - never a setup failure
            self._read_only = True
            return None
        return data if isinstance(data, dict) else None

    def schedule(self, data: Callable[[], dict[str, Any]]) -> None:
        if not self._read_only:
            self._store.async_delay_save(data, self.SAVE_DELAY_S)

    async def async_save(self, data: dict[str, Any]) -> None:
        if not self._read_only:
            await self._store.async_save(data)

    async def async_remove(self) -> None:
        await self._store.async_remove()


DOOR_BEST_STORAGE_VERSION = 1


def door_best_storage_key(entry_id: str) -> str:
    return f"lockly_gattspeed.paddock_door_best.{entry_id}"


class DoorBestStore(LearnedStore):
    """Each phone's learned best at each door board (Step AP, AP-14) in
    Home Assistant's storage, so a restart does not start it over: phone_id
    -> board -> its arrivals in order."""

    VERSION = DOOR_BEST_STORAGE_VERSION
    KEY = staticmethod(door_best_storage_key)


AWAY_RADIO_STORAGE_VERSION = 1


def away_radio_storage_key(entry_id: str) -> str:
    return f"lockly_gattspeed.paddock_away_radio.{entry_id}"


class AwayRadioStore(LearnedStore):
    """Each phone's Learned Away Radio (Step A, RA-33) in Home Assistant's
    storage, so a restart does not start it over: phone_id -> the learned
    radio, the candidate and its run."""

    VERSION = AWAY_RADIO_STORAGE_VERSION
    KEY = staticmethod(away_radio_storage_key)


class Listener:
    """Reads every radio's own copies and decides who is home.

    Pure apart from the `scanners` it is handed: the clock and the IRK
    matching come in from outside, so it runs under test as it runs in Home
    Assistant.
    """

    def __init__(self, phones_: list[Phone],
                 log: Callable[..., None], now: Callable[[], float],
                 on_arrival: Callable[[Phone], None] | None = None,
                 memory: Memory | None = None,
                 recorder: Any = None,
                 crossing_doors: bool | Iterable[str] = False,
                 clock: Clock | None = None,
                 door_boards: Callable[[], Iterable[str]] | None = None) -> None:
        """`on_arrival` is called when a phone goes from away to home.
        `memory` carries the start times across a reload. `recorder` is the crossing recorder
        (`paddock_crossings.CrossingRecorder`), handed every pass's readings
        and every decision; None with no watched door. It can never stop a
        pass or a decision. `crossing_doors` are the watched doors, each
        with a GATTspeed Sidecar, whose crossings decide (7c), or just True when
        which doors they are does not matter: then a phone away is brought
        home only by `decided_by_crossing` or the `inside_without_crossing`
        fallback after `INSIDE_WITHOUT_CROSSING_MIN` steady minutes, never by a hearing.
        `clock` is the non-Sidecar rule's (`Clock`); today's by default.
        `door_boards` returns the names of the Sidecar boards on the doors,
        so the wide interior set (`Phone.home_set`) leaves them out; none by
        default. Every Sidecar's readings are heard."""
        self.phones = phones_
        if isinstance(crossing_doors, bool):
            doors: set[str] = set()
        else:
            doors = set(crossing_doors)
            crossing_doors = bool(doors)
        self.crossing_doors = crossing_doors
        self._crossing_door_ids = doors
        """The crossing doors by name, and every door since told of through
        `door_unavailable`, so a Listener given only True learns them."""
        self.clock = clock if clock is not None else Clock()
        self._door_board_names = door_boards if door_boards is not None else (lambda: ())
        self._unavailable_doors: set[str] = set()
        self._on_arrival = on_arrival
        self._recorder = recorder
        self._memory = memory if memory is not None else Memory()
        start = now()
        if self._memory.started is None:
            self._memory.started = start
        self._log = log
        self._now = now
        self.started = self._memory.started
        known = self._memory.phones_started
        for phone in phones_:
            phone.started = known.setdefault(phone.phone_id, start)
        for gone in set(known) - {p.phone_id for p in phones_}:
            del known[gone]
        self._resolve = AddressCache(
            lambda address: next((p for p in self.phones if p.matches(address)), None))
        self._beacons = [p for p in phones_ if p.beacon is not None]
        # No address -> phone memory for beacons: Android changes the address
        # and another device can take one over, so a copy is a phone's only
        # while its advert carries that phone's beacon (review 2026-09-28 #7).
        self._minute_start = now()
        self._listeners: dict[str, Callable[[], None]] = {}
        # Failures inside a pass (code review 2026-09-25 #3).
        self._errors = 0
        self._error: tuple[str, str] | None = None
        self._failing_passes = 0
        self.phase_hooks: list[Callable[[Phone, str | None], None]] = []
        """Told each phone's new phase, after it is logged."""
        self.pass_hooks: list[Callable[[float, dict[str, dict[str, tuple]]], None]] = []
        """Told after each pass's readings: `(now, phone_id -> radio or board
        name -> the pass row (max3, med1, age_s))` (RS-17, `ReadingsStage.
        pass_row`: a Home Assistant radio's statistics at the pass's `now`, a
        Sidecar's `max3` tell, `median1` and age; a blank is None), the same
        readings the crossing recorder is handed. A hook that
        fails is counted like any failure inside a pass and never stops it."""
        self._beacon_addresses: dict[str, str] = {}
        """Phone id -> the address the pass last matched the phone's beacon
        on: an Android phone's copies are read there (Step B2-1, B21-15)."""
        self.scanners: Callable[[], Iterable[Any]] = lambda: ()
        """Every radio Home Assistant has, for the 0.1 s read; the Paddock's
        setup sets it."""
        self._copies_error_at: float | None = None
        self.copies = CopiesReader(now, self._copies_resolved, lambda: self.scanners(),
                                   self._copies_failed, tick_s=COPIES_S)
        """Every radio's copies of the phones, ten times a second
        (`fast_tick`), into the readings stage."""
        self.stage = self.copies.stage
        """The readings stage (`paddock_readings.ReadingsStage`, Step RS):
        every radio's and every Sidecar's statistics of every phone, built
        once a tick (`fast_tick`) and read by every gate."""
        self.links = LinkWatch(self._log, self._link_radio_name)
        """Which radio is busy with a lock (`paddock_links.py`), sampled on
        the same tick; the Paddock's setup has it follow the lock links."""
        self.tick_hooks: list[Callable[[float, str, Mapping[str, Any]], None]] = []
        """Told after each tick's build and the recorder's fast entry, once
        per phone: `(now, phone_id, the phone's stage values)` -- the tick's
        `ReadingsStage.values`, by radio or board name, the same objects the
        gates read. A hook that fails is written at most once a minute
        (`paddock_tick_error`) and never stops the tick (RS-23)."""
        self._tick_error_at: dict[str, float] = {}
        self._judge_ns: list[int] = []
        self._judge_errors = 0
        self._stage_removals: list[Callable[[], None]] = []
        # Every Sidecar this Listener hears tells the stage at every tell
        # (RS-15); a board set up later reloads the Paddock (`feed.paddocks`).
        feeds = list(BOARD_FEEDS.items())
        self.feeds_read = frozenset(source for source, _feed in feeds)
        """The Sidecar feeds there were as this Listener was built, by source:
        the only ones it can have put a stage listener on. The Paddock's setup
        marks these read, and reloads itself for any other (house check A,
        2026-11-07)."""
        for _source, feed in feeds:
            try:
                self._stage_removals.append(feed.stage_listen(self._stage_board))
            except Exception as err:  # noqa: BLE001 - the other boards still tell
                self._tick_failed("stage_listen", err)

    def restore(self, phone: Phone, home: bool | None) -> None:
        """The state a phone had before the restart. Kept until the rule
        changes it: heard in a row, or silent `AWAY_SILENT_S`."""
        if phone.home is None:
            phone.home = home
            self._log("phone_restored", phone=phone.name,
                      state=None if home is None else ("home" if home else "not_home"))
            if home is not None:
                self._phase(phone, None, home, "restored", {})

    def _phase(self, phone: Phone, previous: bool | None, home: bool | None,
               reason: str | None, fields: dict[str, Any]) -> None:
        """Log a change of phase. A change to stepping out records its sub
        gates as evidence, none of them required: the in score brought the
        phone home, and the Paddock has it home (always, here). Stepping out
        starts on the second alone, so a home phone always has its exit
        judged. The Auto Unlock press's door-within-15 s and the P in gate's
        pass were sub gates too until 2026-10-02 (owner: taken out)."""
        was, now_phase = phase_of(previous), phase_of(home)
        if was == now_phase:
            return
        record: dict[str, Any] = {"phone": phone.name, "was": was, "now": now_phase,
                                  "reason": reason}
        if now_phase == STEPPING_OUT and reason != "restored":
            record["sub_gates"] = {
                "in_score": reason == "crossing" and fields.get("gate") == "In score",
                "paddock_home": True,
            }
        self._log("phase_changed", **record)
        phone.phase_change = {"since": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                              **{k: v for k, v in record.items() if k not in ("phone", "now")}}
        for hook in list(self.phase_hooks):
            try:
                hook(phone, now_phase)
            except Exception as err:  # noqa: BLE001 - never the decision's problem
                self.failed("phase", err)

    @property
    def crossings_active(self) -> bool:
        """Crossings decide right now: a Sidecar door is watched and at least
        one of them still has its contact. Door by door: a door whose contact
        is unavailable shows no crossing, so its own verdicts are ignored
        (`decided_by_crossing`), while the other doors go on deciding. Only
        with every one of them gone does the non-Sidecar rule decide for the
        whole house (proposal 2), as it does at every restart until the
        contacts first report."""
        if not self.crossing_doors:
            return False
        if not self._crossing_door_ids:
            return True
        return bool(self._crossing_door_ids - self._unavailable_doors)

    def door_unavailable(self, door: str, unavailable: bool) -> None:
        self._crossing_door_ids.add(door)
        if unavailable:
            self._unavailable_doors.add(door)
        else:
            self._unavailable_doors.discard(door)

    def door_is_unavailable(self, door: str) -> bool:
        return door in self._unavailable_doors

    def decided_by_crossing(self, phone_id: str, home: bool, now: float,
                            detail: dict[str, Any] | None = None,
                            door: str | None = None) -> None:
        """The crossing gates' verdict for a phone (7c): away on a crossing
        out, home on a crossing in. Applied only while crossings decide, and
        only when the verdict's own `door` has its contact: a contact gone
        at one door leaves the others deciding."""
        phone = next((p for p in self.phones if p.phone_id == phone_id), None)
        if phone is None:
            return
        at_s = None if detail is None else detail.get("at_s")
        gate = None if detail is None else detail.get("gate")
        if not self.crossings_active or (door is not None
                                         and self.door_is_unavailable(door)):
            self._log("crossing_verdict_ignored", phone=phone.name,
                      kind="home" if home else "away", gate=gate, door=door,
                      reason="door_unavailable")
            return
        if home == phone.home:
            self._log("crossing_verdict_agreed", phone=phone.name,
                      kind="home" if home else "away", at_s=at_s, gate=gate)
            return
        self._set_state(phone, home, now, "crossing", at_s=at_s, gate=gate)

    def _set_state(self, phone: Phone, home: bool, now: float, reason: str,
                   **fields: Any) -> None:
        """A state change decided outside the non-Sidecar rule: a crossing,
        or the inside-without-crossing fallback."""
        previous, phone.home = phone.home, home
        phone.steady_minutes = 0
        if self._recorder is not None:
            try:
                self._recorder.state_changed(phone.phone_id, home, now)
            except Exception as err:  # noqa: BLE001 - never the decision's problem
                self.failed("recorder", err)
        if home:
            away = None if phone.away_since is None else now - phone.away_since
            phone.away_since = None
            self._log("phone_home", phone=phone.name, radio=phone.radio, rssi=phone.rssi,
                      silent_s=None, away_s=None if away is None else round(away, 1),
                      was=previous, reason=reason, home_set=sorted(phone.home_set), **fields)
            if previous is False and self._on_arrival is not None:
                self._on_arrival(phone)
        else:
            phone.away_since = now
            silence = None if phone.last_heard is None else round(now - phone.last_heard, 1)
            self._log("phone_away", phone=phone.name, radio=phone.radio, rssi=phone.rssi,
                      silent_s=silence, was=previous, reason=reason,
                      home_set=sorted(phone.home_set), **fields)
        self._phase(phone, previous, home, reason, fields)
        self._show(phone, now)

    def subscribe(self, phone: Phone, write: Callable[[], None]) -> Callable[[], None]:
        """`write` is called when the phone's presence changes: the tracker."""
        key = phone.subentry_id
        self._listeners[key] = write
        return lambda: self._listeners.pop(key, None)

    def _write(self, phone: Phone) -> None:
        if (write := self._listeners.get(phone.subentry_id)) is not None:
            write()

    def failed(self, where: str, err: BaseException) -> None:
        """Count a failure inside a pass. The first of a run of failing
        passes is recorded, and so is the pass that ends it."""
        self._errors += 1
        if self._error is None:
            self._error = (where, type(err).__name__)

    def _collect(self, scanner: Any, now: float) -> None:
        """One radio's copies. A radio that can't list is skipped; an address
        that fails is skipped. Neither stops the other radios, or the
        decisions after them.

        The newest copy from any radio is the phone's hearing. Each radio's
        own tally counts its newer copies, for the steady-inside rule and
        the crossing recorder."""
        name = getattr(scanner, "name", "?")
        try:
            stamps = scanner.discovered_device_timestamps
        except Exception as err:  # noqa: BLE001
            self.failed(f"radio {name}", err)
            return
        # A lock is never a phone: its address is passed over, so the beacon
        # path never reads its advertisement. Its HomeKit trigger is fed by
        # the lock's own heartbeat, not by this pass (Step BD, BD-21).
        locks = self.links.lock_addresses()
        # A fresh dict from habluetooth on every read: iterate it as it is.
        for address, stamp in stamps.items():
            if locks and address.upper() in locks:
                continue
            try:
                found: Any = None
                read = False
                phone = self._resolve(address)
                if phone is None:
                    if not self._beacons:
                        continue
                    # Every copy: the advert must carry the beacon each time.
                    found = scanner.get_discovered_device_advertisement_data(address)
                    read = True
                    phone = self._beacon_phone(found)
                    if phone is None:
                        continue
                    self._beacon_addresses[phone.phone_id] = address
                def _rssi(found=found, read=read, address=address) -> int | None:
                    try:
                        if not read:
                            found = scanner.get_discovered_device_advertisement_data(address)
                        return found[1].rssi if found is not None else None
                    except Exception as err:  # noqa: BLE001 - heard, without its signal
                        self.failed(f"radio {name}", err)
                        return None

                self._hear(phone, name, stamp, now, _rssi)
            except Exception as err:  # noqa: BLE001
                self.failed(f"radio {name}", err)

    def _hear(self, phone: Phone, name: str, stamp: float, now: float,
              rssi_of: Callable[[], int | None]) -> None:
        """One radio's copy of a phone, heard at `stamp`: its own tally, and
        the phone's hearing if it is the newest. `rssi_of` is asked only when
        the copy counts. The same for Home Assistant's radios and a
        GATTspeed Sidecar's readings."""
        tally = phone.tallies.get(name)
        if tally is None:
            tally = phone.tallies[name] = RadioTally(
                last=-math.inf if now - stamp <= FRESH_S else stamp)
        fresh = stamp > tally.last
        newest = phone.last_heard is None or stamp > phone.last_heard
        if not (fresh or newest):
            return
        rssi = rssi_of()
        if fresh:
            tally.last = stamp
            tally.this_pass = True
            tally.last_rssi = rssi
        if newest:
            phone.last_heard = stamp
            phone.radio = name
            phone.rssi = rssi

    def _collect_board(self, feed: BoardFeed, now: float) -> None:
        """A GATTspeed Sidecar's readings: already matched on the board, by
        phone. Counted like any radio's copies, under the board's name."""
        by_id = {p.phone_id: p for p in self.phones}
        try:
            copies = list(feed.copies.items())
        except Exception as err:  # noqa: BLE001
            self.failed(f"board {feed.name}", err)
            return
        for phone_id, (stamp, rssi) in copies:
            if (phone := by_id.get(phone_id)) is None:
                continue
            try:
                self._hear(phone, feed.name, stamp, now, lambda rssi=rssi: rssi)
            except Exception as err:  # noqa: BLE001
                self.failed(f"board {feed.name}", err)

    def _beacon_phone(self, found: Any) -> Phone | None:
        """The Android phone whose beacon an advert carries, if any."""
        if found is None:
            return None
        seen = ibeacon_of(getattr(found[1], "manufacturer_data", None))
        return next((p for p in self._beacons if p.beacon.matches(seen)), None)

    def _close_pass(self) -> None:
        if self._errors:
            if self._failing_passes == 0:
                where, error = self._error
                self._log("paddock_listen_failed", where=where, error=error,
                          errors=self._errors)
            self._failing_passes += 1
        elif self._failing_passes:
            self._log("paddock_listen_recovered", failed_passes=self._failing_passes)
            self._failing_passes = 0
        self._errors, self._error = 0, None

    def tick(self, scanners: Iterable[Any]) -> None:
        """One pass over every radio, then a decision for every phone.

        Every phone is decided on every pass, whatever failed while reading
        (code review 2026-09-25 #3): a phone that leaves must still go away.
        """
        now = self._now()
        before = {p.subentry_id: p.last_heard for p in self.phones}
        for scanner in scanners:
            self._collect(scanner, now)
        for feed in list(BOARD_FEEDS.values()):
            self._collect_board(feed, now)
        readings: dict[str, Any] = {}
        for phone in self.phones:
            # A radio's copy new this pass: a copy kept from before a restart
            # can move `last_heard` but is no hearing.
            anew = any(t.this_pass for t in phone.tallies.values())
            phone.heard_in_a_row = phone.heard_in_a_row + 1 if anew else 0
            if self._recorder is not None or self.pass_hooks:
                try:
                    # The pass row (RS-17): the stage's values at the pass's
                    # own `now`, never the pass's newest copy.
                    readings[phone.phone_id] = self.stage.pass_row(phone.phone_id, now)
                except Exception as err:  # noqa: BLE001 - one phone must not stop the rest
                    readings[phone.phone_id] = {}
                    self.failed("stage", err)
            for tally in phone.tallies.values():
                if tally.this_pass:
                    tally.heard += 1
                    tally.this_pass = False
            try:
                self._decide(phone, now, before[phone.subentry_id])
            except Exception as err:  # noqa: BLE001 - one phone must not stop the rest
                self.failed(f"phone {phone.name}", err)
        if self._recorder is not None:
            try:
                self._recorder.tick(now, readings,
                                    {p.phone_id: p.home for p in self.phones})
            except Exception as err:  # noqa: BLE001 - a logs record never stops a pass
                self.failed("recorder", err)
        for hook in list(self.pass_hooks):
            try:
                hook(now, readings)
            except Exception as err:  # noqa: BLE001 - a hook never stops a pass
                self.failed("pass hook", err)
        self._close_pass()
        if now - self._minute_start >= SUMMARY_S:
            self._copies_minute()
            self._summarise(now)

    # -- the 0.1 s read (Step B2-1) and the tick (Step RS) -------------------------

    def fast_tick(self, now: float) -> None:
        """The tick (RS-20, RS-22): every radio's new copies of the phones,
        read from memory ten times a second; which radio holds a lock's
        link; then the readings stage built once (RS-10), the crossing
        recorder's fast entry (`CrossingRecorder.fast`: the In score), and
        every `tick_hooks` callable per phone. Each in its own `try`: a
        failure is written at most once a minute per place and counted in
        the minute record (`judge_errors`). Never raises (RS-23)."""
        self.copies.tick(now)
        self.links.sample(now)
        began = time.perf_counter_ns()
        try:
            try:
                self.stage.tick(now, self._holding)
            except Exception as err:  # noqa: BLE001 - a tick never raises
                self._tick_failed("stage", err)
                return
            recorder = self._recorder
            fast = getattr(recorder, "fast", None) if recorder is not None else None
            if fast is not None:
                try:
                    fast(now, self.stage, failed=self._tick_failed)
                except Exception as err:  # noqa: BLE001 - a gate never stops the tick
                    self._tick_failed("recorder", err)
            if self.tick_hooks:
                for phone in self.phones:
                    values = self.stage.values(phone.phone_id)
                    for hook in list(self.tick_hooks):
                        try:
                            hook(now, phone.phone_id, values)
                        except Exception as err:  # noqa: BLE001 - a hook never stops the tick
                            self._tick_failed("tick_hook", err)
        finally:
            self._judge_ns.append(time.perf_counter_ns() - began)

    def stage_values(self, phone: Phone | str, now: float | None = None
                     ) -> Mapping[str, Any]:
        """The overlay's read of the stage (RS-95): the phone's (or its id's)
        values at the last tick as built, by radio or board name -- a
        `StageValue` per Home Assistant radio, a `BoardValue` per Sidecar,
        the same objects the gates read. A read between ticks is the last
        tick's (`now` is not used to work anything out). Never raises."""
        try:
            return self.stage.values(getattr(phone, "phone_id", phone))
        except Exception as err:  # noqa: BLE001 - a reading never stops its reader
            self._tick_failed("stage_values", err)
            return {}

    def _holding(self, radio: str) -> bool:
        """Whether a radio, by its pass name, holds a lock's link: any of the
        sources of that name (`LinkWatch`, `holding`). Never raises."""
        try:
            return any(self.links.state(source)[0] == "holding"
                       for source, name in list(self.copies.names.items()) if name == radio)
        except Exception as err:  # noqa: BLE001 - a flag never stops the tick
            self._tick_failed("held", err)
            return False

    def _stage_board(self, phone_id: str, tell: dict[str, Any]) -> None:
        """A Sidecar's tell (`BoardFeed.stage_listen`) into the stage, under
        the board's name (its feed's, as the pass names the board radio)."""
        try:
            if any(p.phone_id == phone_id for p in self.phones):
                self.stage.tell(phone_id, tell.get("board"), tell.get("source"), tell)
        except Exception as err:  # noqa: BLE001 - a tell never stops the feed
            self._tick_failed("stage_tell", err)

    def _tick_failed(self, where: str, err: BaseException) -> None:
        """A failure on the tick: counted for the minute record, written at
        most once a minute per place (`paddock_tick_error`), its class only
        (RS-23: at 10 Hz a record a failure would be ~600 a minute)."""
        self._judge_errors += 1
        try:
            now = self._now()
            last = self._tick_error_at.get(where)
            if last is None or now - last >= SUMMARY_S:
                self._tick_error_at[where] = now
                self._log("paddock_tick_error", where=where, error=type(err).__name__)
        except Exception:  # noqa: BLE001 - a record never stops the tick
            pass

    def close(self) -> None:
        """The Sidecars' stage listeners off (at unload). Never raises."""
        removals, self._stage_removals = self._stage_removals, []
        for remove in removals:
            try:
                remove()
            except Exception:  # noqa: BLE001 - an unload goes on
                continue

    def fast_readings(self, phone: Phone | str, now: float) -> dict[str, FastReading]:
        """Each radio's `max3`, copies and age for a phone (or its id), by
        the radio's name as the pass names it. Never raises."""
        try:
            return self.copies.readings(getattr(phone, "phone_id", phone), now)
        except Exception as err:  # noqa: BLE001 - a reading never stops its reader
            self.copies.failed(err)
            return {}

    def link_state(self, radio: str, now: float | None = None) -> tuple[str, float | None]:
        """What a radio, by its name as the pass names it, is doing with a
        lock: `idle`, `connecting`, `holding` or `released`, and for how many
        seconds (`paddock_links.LinkWatch`). Two radios of one name are one
        slot (RS-16), so the name answers for all of them: the one holding
        when any is (as `_holding` and the stage's `held` see it), else the
        first (review 2026-11-08, finding 6). A name the Paddock does not
        know is `idle`, for an unknown time. Never raises; no verdict reads
        it in Step B2-1 (B21-25)."""
        from .lock_heartbeat import radio_name as _radio_label
        from .sidecar import SIDECAR_PREFIX

        try:
            names = dict(self.copies.names)
            sources = [s for s, n in names.items() if n == radio]
            if not sources:
                sources = [s for s, n in names.items() if _radio_label(n) == radio]
            if not sources:
                feed = next((f for f in list(BOARD_FEEDS.values()) if f.name == radio), None)
                if feed is not None:
                    sources = [feed.source if feed.source.startswith(SIDECAR_PREFIX)
                               else SIDECAR_PREFIX + feed.source]
            if not sources:
                return "idle", None
            states = [self.links.state(source, now) for source in sources]
            return next((state for state in states if state[0] == "holding"), states[0])
        except Exception:  # noqa: BLE001 - a reading never stops its reader
            return "idle", None

    def _link_radio_name(self, source: str) -> str | None:
        """A radio's name for `paddock_radio_link`, without an address: a
        Sidecar's feed name, else the scanner's name as the 0.1 s read keeps
        it, its address taken off."""
        from .lock_heartbeat import radio_name as _radio_label
        from .sidecar import SIDECAR_PREFIX

        if source.startswith(SIDECAR_PREFIX):
            feed = feed_known(source) or feed_known(source[len(SIDECAR_PREFIX):])
            return None if feed is None else feed.name
        name = self.copies.names.get(source)
        return None if name is None else _radio_label(name)

    def _copies_resolved(self) -> dict[str, str]:
        """The addresses the pass has matched, address -> phone id: each
        phone's resolved addresses, and the address its beacon was last on."""
        found = {address: phone.phone_id for address, phone in list(self._resolve._seen.items())
                 if isinstance(phone, Phone)}
        for phone_id, address in list(self._beacon_addresses.items()):
            found.setdefault(address, phone_id)
        return found

    def _copies_failed(self, err: BaseException) -> None:
        """A 0.1 s read failed: said at most once a minute, its class only."""
        now = self._now()
        if self._copies_error_at is None or now - self._copies_error_at >= SUMMARY_S:
            self._copies_error_at = now
            self._log("paddock_copies_error", error=type(err).__name__)

    def _copies_minute(self) -> None:
        """The 0.1 s read's minute: its cost and what it read, and the tick's
        judging (RS-90): from after the read to after the hooks, and the
        failures on the tick."""
        judge, self._judge_ns = self._judge_ns, []
        errors, self._judge_errors = self._judge_errors, 0

        def us(pct: float) -> float | None:
            ns = percentile(judge, pct)
            return None if ns is None else round(ns / 1000, 1)
        try:
            self._log("paddock_copies_minute", **self.copies.take_minute(),
                      judge_us_p50=us(50), judge_us_p99=us(99), judge_errors=errors)
        except Exception as err:  # noqa: BLE001 - a logs record never stops a pass
            self.copies.failed(err)

    def _decide(self, phone: Phone, now: float, heard_before: float | None) -> None:
        if self.crossings_active and phone.home is False:
            # 7c: on a Sidecar door hearing alone changes no state. Home is a
            # crossing in (`decided_by_crossing`) or, after `INSIDE_WITHOUT_CROSSING_MIN`
            # steady minutes, `inside_without_crossing` (`_summarise`).
            return
        step, home, reason = self._presence_step(phone, now)
        if home == phone.home:
            if home and now - phone.shown_at >= SHOW_EVERY_S:
                self._show(phone, now)
            return
        previous, phone.home = phone.home, home
        if self._recorder is not None:
            try:
                self._recorder.state_changed(phone.phone_id, home, now)
            except Exception as err:  # noqa: BLE001 - never the decision's problem
                self.failed("recorder", err)
        if home:
            gap = None if heard_before is None else phone.last_heard - heard_before
            # How long it was away: a short one right after leaving is
            # someone lingering at the edge of range, not a return.
            away = None if phone.away_since is None else now - phone.away_since
            phone.away_since = None
            self._log("phone_home", phone=phone.name, radio=phone.radio,
                      rssi=phone.rssi, silent_s=None if gap is None else round(gap, 1),
                      away_s=None if away is None else round(away, 1), was=previous,
                      reason=reason, in_a_row=phone.heard_in_a_row,
                      home_set=sorted(phone.home_set))
            if previous is False and self._on_arrival is not None:
                self._on_arrival(phone)
        else:
            phone.away_since = now
            self._log("phone_away", phone=phone.name, radio=phone.radio,
                      rssi=phone.rssi, silent_s=round(self._silent_s(phone, now), 1),
                      was=previous, reason=reason, home_set=sorted(phone.home_set))
        self._phase(phone, previous, home, reason, {})
        self._show(phone, now)

    @staticmethod
    def _silent_s(phone: Phone, t: float) -> float:
        """Seconds with no radio hearing the phone, counted from its own
        start if it has not been heard since."""
        since = phone.started if phone.last_heard is None else max(phone.started,
                                                                     phone.last_heard)
        return t - since

    def _presence_step(self, phone: Phone, t: float) -> tuple[str, bool | None, str | None]:
        """The non-Sidecar Paddock home/away presence algorithm (owner,
        2026-10-04), written once: `_decide` acts on it. Decides nothing.

        As `(step, home, reason)`: `silent` -- `AWAY_SILENT_S` with no radio
        hearing it: away; `heard` -- heard anew in `HOME_HEARD_IN_A_ROW`
        passes in a row: home, except a phone away while crossings decide;
        `holding` -- neither: kept as it is. Both numbers are the Listener's
        `clock`, today's constants by default."""
        if self._silent_s(phone, t) >= self.clock.away_silent_s:
            return "silent", False, "silence"
        if phone.heard_in_a_row >= self.clock.home_in_a_row and not (
                self.crossings_active and phone.home is False):
            return "heard", True, "heard"
        return "holding", phone.home, None

    def _show(self, phone: Phone, now: float) -> None:
        """Refresh the entity's attributes and write it."""
        seen = None
        if phone.last_heard is not None:
            seen = (datetime.now(timezone.utc)
                    - timedelta(seconds=max(0.0, now - phone.last_heard))
                    ).isoformat(timespec="seconds")
        phone.shown = {"radio": phone.radio, "rssi": phone.rssi, "last_seen": seen}
        phone.shown_at = now
        self._write(phone)

    def _take_home_set(self, phone: Phone, door_boards: set[str]) -> None:
        """Logged only: while the phone has been home the whole minute,
        the radios (door boards left out) that heard it at the at-home rate
        become its `home_set`; a change is logged, no change is not. Not
        touched while away, nor in the minute its state changed, nor by a
        minute with no radio at the rate. The set is
        what a later step compares "radios hearing it now" against, as
        "not fewer than when last home"; no level and no fixed count."""
        was = phone.home_mark
        whole_minute_home = (phone.home is True and was is not None and was[0] is True
                             and was[1] is phone.phase_change)
        phone.home_mark = (phone.home, phone.phase_change)
        if not whole_minute_home:
            return
        now_set = {name for name, t in phone.tallies.items()
                   if t.heard >= STEADY_HEARD_S and name not in door_boards}
        # A minute no radio heard it at the rate says nothing of where it
        # was: the set stays as it stood, so a phone that went quiet on its
        # way out still carries the radios that heard it when it was home.
        if not now_set or now_set == phone.home_set:
            return
        added, removed = sorted(now_set - phone.home_set), sorted(phone.home_set - now_set)
        phone.home_set = now_set
        self._log("home_set_changed", phone=phone.name, home_set=sorted(now_set),
                  added=added, removed=removed)

    def _summarise(self, now: float) -> None:
        """The minute's end: the steady-inside rule and the wide interior
        set. No logs record (owner, 2026-10-04: one record -- the crossing
        record carries every radio's second-by-second signal around the door;
        the minute summary, `paddock_minute`, is removed)."""
        try:
            door_boards = set(self._door_board_names())
        except Exception as err:  # noqa: BLE001 - a logs record never stops the summary
            self.failed("door boards", err)
            door_boards = set()
        for p in self.phones:
            if (self.crossings_active and p.home is False
                    and (p.away_since is None or self._minute_start >= p.away_since)):
                # Only a whole minute after the away verdict counts (Step AP,
                # AP-20): the minute running at the verdict leaves the count
                # at 0. A phone away since before this run counts as today.
                steady = [name for name, t in p.tallies.items() if t.heard >= STEADY_HEARD_S]
                p.steady_minutes = p.steady_minutes + 1 if steady else 0
                if p.steady_minutes >= INSIDE_WITHOUT_CROSSING_MIN:
                    self._set_state(p, True, now, "inside_without_crossing",
                                    steady_min=p.steady_minutes, radios=steady)
            else:
                p.steady_minutes = 0
            try:
                self._take_home_set(p, door_boards)
            except Exception as err:  # noqa: BLE001 - logged only; never stops the minute
                self.failed("home set", err)
            for tally in p.tallies.values():
                tally.heard = 0
        self._minute_start = now


def irk_for_address(irk_hex: str, address: str) -> bytes | None:
    """The key a pairing handed over, in the byte order that resolves the
    address the phone paired from -- the order the Paddock stores -- or None
    if neither order does: then it is not that phone's key.

    Bluedroid's bond list and Private BLE Device's form do not promise the same
    order, so both are tried rather than assumed."""
    from bluetooth_data_tools import get_cipher_for_irk, resolve_private_address

    try:
        raw = bytes.fromhex(irk_hex)
    except (TypeError, ValueError):
        return None
    if len(raw) != 16 or not address:
        return None
    for key in (raw, raw[::-1]):
        if resolve_private_address(get_cipher_for_irk(key), address):
            return key
    return None


def _never(_address: str) -> bool:
    """An Android phone's address matcher: its address never identifies it."""
    return False


def _matcher(irk: bytes) -> Callable[[str], bool]:
    """Whether an address was made from this IRK: `bluetooth_data_tools`, the
    library Home Assistant's own Bluetooth stack ships with."""
    from bluetooth_data_tools import get_cipher_for_irk, resolve_private_address

    cipher = get_cipher_for_irk(irk)
    return lambda address: resolve_private_address(cipher, address)


PHONE_DEVICE_PREFIX = "phone-"
PADDOCK_DEVICE_ID = "paddock"


def phone_device(phone: Phone) -> Any:
    """The card a phone's entities sit on: its own, named after the phone
    (owner, 2026-11-17, rework #32: each phone always has its own card)."""
    from homeassistant.helpers.device_registry import DeviceInfo

    return DeviceInfo(identifiers={(DOMAIN, f"{PHONE_DEVICE_PREFIX}{phone.phone_id}")},
                      name=phone.name, model="Phone")


def place(entity: Any, phone: Phone) -> None:
    """Put a phone's entity on its card. The name comes from the translation
    ("Paddock", "Auto Unlock") after the phone's name on the card."""
    entity._attr_device_info = phone_device(phone)


async def _async_dev_session(hass: HomeAssistant, entry: Any) -> Any:
    """The development overlay's Paddock session (its `async_paddock_prepare`
    hook, through the package's one dispatcher), or None: every published
    install, an overlay without the hook, or a hook that failed, which the
    dispatcher says in one line. What the session carries and does is the
    overlay's: the public code reads its meters switch, asks it for its
    extra platforms and lets the platforms ask it for its entities
    (`add_dev_entities`), nothing more."""
    # The package imports this module, so its dispatcher is found at the
    # call, never bound at import.
    from . import DEV_PADDOCK_HOOK, _async_dev_hook  # noqa: PLC0415

    return await _async_dev_hook(DEV_PADDOCK_HOOK, "Development Paddock facilities not started",
                                 hass, entry)


async def _async_dev_close(dev: Any, *, outcome: str) -> None:
    """The session's close (`async_close`), contained: an ordinary failure is
    one warning naming the class only, and the Paddock's own unload or
    failure record goes on whatever it did."""
    try:
        await dev.async_close(outcome=outcome)
    except Exception as err:  # noqa: BLE001 - the unload goes on
        _LOGGER.warning("Development Paddock facilities stop failed: %s", type(err).__name__)


def add_dev_entities(entry: Any, hook: str, warning: str, async_add_entities: Any) -> None:
    """A platform's optional development entities: the overlay session's
    `hook` (`async_add_sensors`, `async_add_buttons`), a plain function, given
    the entry and the platform's `async_add_entities`. Nothing without a
    session (every install without the overlay) or without that hook.

    Contained only until the hook hands Home Assistant its first entities:
    an ordinary failure before that (the private module's import, say) is one
    warning, `<warning>: <ExceptionClass>`, naming the class only, and the
    platform's own entities stand. Once entities have been handed over, a
    failure goes on to Home Assistant's platform setup, which owns what it
    accepted; it is never turned into a success over a partial registration.
    A cancellation always goes on."""
    dev = getattr(getattr(entry, "runtime_data", None), "dev", None)
    method = None if dev is None else getattr(dev, hook, None)
    if method is None:
        return
    handed = False

    def add(*args: Any, **kwargs: Any) -> Any:
        nonlocal handed
        handed = True
        return async_add_entities(*args, **kwargs)

    try:
        method(entry, add)
    except Exception as err:  # noqa: BLE001 - optional, until entities were handed over
        if handed:
            raise
        _LOGGER.warning("%s: %s", warning, type(err).__name__)


@dataclass
class PaddockData:
    """What a set-up Paddock carries at runtime."""

    logs: Logs
    listener: Listener
    platforms: list[Platform] = field(default_factory=lambda: list(PLATFORMS))
    """The platforms set up, so unload takes down the same ones."""
    meters: bool = False
    """The overlay session's meters switch as it read the install marker at
    its prepare (`dev.meters_enabled`); False on every install without the
    overlay, whatever the marker says."""
    crossings: Any = None
    """`paddock_crossings.CrossingRecorder`, wherever a door is watched;
    None otherwise."""
    sidecar_doors: list = field(default_factory=list)
    """The watched doors, each with a GATTspeed Sidecar: the gates run
    there."""
    loaded: tuple = ()
    """`_entry_shape` at setup: what this setup was built from, so an update
    that changes nothing it was built from is not a reload."""
    arrival_presses: dict = field(default_factory=dict)
    """phone_id -> `paddock_arrival_presses.ArrivalPresses`, with a Sidecar door
    whose board serves a lock (owner, 2026-10-02; every install since
    2026-10-03, for Auto Unlock and its connect press); empty otherwise.
    Built from the configuration: whether such a board may press right now
    is the controller's (`auto_unlock`), reading by reading."""
    auto_unlock: Any = None
    """`paddock_auto_unlock.AutoUnlockController` (Step G): which lock-door
    boards are admitted for Auto Unlock now, the gate every feed reading and
    every dispatch goes through, and the phones' controls that come and go
    with the admissions. None with no door board at all."""
    door_cards: tuple = ()
    """`door_cards(hass)` at setup: each Sidecar card's door, whether it
    serves a lock, and its chosen locks; each lock's contact; and the house's
    only lock where a card follows it unchosen. Any of them changing reloads
    the Paddock (`async_check_paddock_doors`)."""
    door_best: Any = None
    """`paddock_door_best.DoorBestLearner`: each phone's learned best at
    each door board, wherever there are presses; None
    otherwise. Handed to each of them as `presses.door_best`."""
    door_best_store: Any = None
    """`DoorBestStore`, beside it."""
    away_radio: Any = None
    """`paddock_away_radio.AwayRadioLearner`: each phone's Learned Away
    Radio, wherever the recorder runs crossings, presses or not; handed to
    the recorder as `crossings.away_radio`. None otherwise."""
    away_radio_store: Any = None
    """`AwayRadioStore`, beside it."""
    press_tuning: Any = None
    """`paddock_press_tuning.PressTuning`: the presses' numbers, each its
    default unless set in development; wherever there are presses,
    handed to each as `presses.tuning`. None otherwise."""
    gate_tuning: Any = None
    """`paddock_gate_tuning.GateTuning` (Step RS, RS-80): the In score's and
    L out's numbers, each its default unless set in development; built
    whenever the Paddock runs, presses or not. Read at the reading, never
    kept; None only in a bare test."""
    dev: Any = None
    """The development overlay's session for this entry (`_async_dev_session`):
    what it holds is its own; None on every install without the overlay."""
    reload_scheduled: bool = False
    """This setup has scheduled its own reload (a Sidecar feed that came while
    it ran, `paddock_feed_late_reload`): a card's setup or a door check before
    that reload runs schedules none. Gone with the reload's unload."""


@dataclass
class PaddockList:
    """A Paddock set up without the development overlay: only the list of
    the home's phones, for their notifications (`notify_phones.py`). Nothing
    listens, nothing is forwarded, nothing is timed; the phone sub-entries are
    read where they are needed."""


async def async_setup_paddock_list(hass: HomeAssistant, entry: Any) -> bool:
    """Set up the Paddock as its list only: no logs file, no timer, no
    platform, no update listener, no feed."""
    entry.runtime_data = PaddockList()
    return True


async def async_setup_paddock(hass: HomeAssistant, entry: Any) -> bool:
    """Set up the Paddock: its phones, their entities, and the listening.

    A phone added, renamed or removed changes the entry, and the update
    listener reloads it; the setup after it records the change.
    """
    await async_logs_ready(hass)
    logs = Logs(hass, kind="paddock", journal="paddock", address=None)
    dev = None
    try:
        # The switch first, before any phone is built: the overlay's
        # session reads it (the meters); none without it.
        dev = await _async_dev_session(hass, entry)
        meters = dev is not None and bool(dev.meters_enabled)
        return await _async_setup(hass, entry, logs, meters, dev)
    except BaseException as err:
        # Closed with an outcome, as a lock's file is (code review
        # 2026-09-25 #10). Home Assistant runs the entry's unload callbacks
        # after a failed setup, so the timer and door listener go too. The
        # overlay's session is closed here first, explicitly: `runtime_data`
        # may not exist yet for anything else to find it. A cancellation that lands
        # while that close is awaited still leaves the failure record and
        # the closed file, then goes on; the close itself carries on.
        try:
            if dev is not None:
                await _async_dev_close(dev, outcome="setup_failed")
        finally:
            logs("paddock_setup_failed", error=type(err).__name__)
            await logs.async_close(outcome="setup_failed")
        raise


@callback
def _remove_dev_feed_meters(hass: HomeAssistant, entry: Any, logs: Logs, *,
                            meters: bool = False) -> None:
    """With the meters off, take out at setup the registry rows of the feed
    sensors that became development meters (Max RSSI, RSSI and Adverts,
    rework #26; `paddock_feed.DEV_FEED_ENDINGS`), phone by phone, so none is
    left "no longer provided"; with them on, the overlay provides them under
    the same unique ids, and nothing is taken out."""
    if meters:
        return
    from homeassistant.helpers import entity_registry as er

    from .paddock_feed import DEV_FEED_ENDINGS

    registry = er.async_get(hass)
    for row in er.async_entries_for_config_entry(registry, entry.entry_id):
        unique_id = str(row.unique_id or "")
        if unique_id.endswith(DEV_FEED_ENDINGS):
            kind = next(end for end in DEV_FEED_ENDINGS if unique_id.endswith(end))
            registry.async_remove(row.entity_id)
            logs("paddock_meter_retired", entity_id=row.entity_id, kind=kind.lstrip("-"))


async def _async_setup(hass: HomeAssistant, entry: Any, logs: Logs, meters: bool,
                       dev: Any) -> bool:
    from homeassistant.components import bluetooth
    from homeassistant.helpers.event import async_track_time_interval

    listened = [
        Phone(s.subentry_id, s.title, s.data[CONF_PHONE_ID],
              (_matcher(bytes.fromhex(s.data[CONF_IRK])) if beacon_of(s.data) is None
               else _never),
              beacon=beacon_of(s.data))
        for s in phones(entry) if tracked(s)
    ]
    # The doors this Paddock uses: each Sidecar's door, every one with its
    # Sidecar on it. What they are built from is taken at the same moment,
    # before any await: a card that changes its door, role or locks while
    # this setup awaits finds no `runtime_data` to check, so the doors are
    # checked again once it is set (below; review 2026-11-17 of Plan C).
    doors = sidecar_doors_of(hass, watched_doors(hass))
    built_from = door_cards(hass)
    # The sensor platform always (owner, 2026-10-01: the feed's per-phone
    # signals replace the board's YAML sensors); the overlay's meters add to
    # it from inside the platform.
    platforms = [*PLATFORMS, Platform.SENSOR]
    # The watched doors, each with its GATTspeed Sidecar.
    sidecar_doors = doors
    # The non-Sidecar rule's clock: today's, whatever the doors. Phase D
    # chooses it from the house's doors.
    clock = Clock()
    # The gates' numbers (Step RS, RS-80): wherever the Paddock runs, since the
    # In score and L out run in installs with no presses; the recorder reads
    # them at the reading. Built before the setup record, which carries their
    # defaults (RS-90).
    from .paddock_gate_tuning import GateTuning

    gate_tuning = GateTuning(logs)
    logs("paddock_setup", phone_count=len(listened),
         beacon_phones=sum(p.beacon is not None for p in listened),
         phones=sorted(p.name for p in listened),
         home_after_in_a_row=clock.home_in_a_row, away_after_silent_s=clock.away_silent_s,
         hold_s=clock.hold_s,
         doors=doors,
         meters=meters,
         inside_without_crossing_min=INSIDE_WITHOUT_CROSSING_MIN,
         gate_tuning=gate_tuning.as_record())

    memory = MEMORY.setdefault(entry.entry_id, Memory())
    if doors and dev is not None:
        # Development only: the overlay's buttons (the learned door bests and
        # Learned Away Radios forgotten) need the button platform, and the
        # tuning numbers the number platform, with the meters on and a
        # Sidecar door. Asked before the presses exist: the number platform
        # is asked for whenever there are tracked phones
        # (`presses=bool(listened)`), and loads empty if none of the doors
        # ends up with presses.
        platforms.extend(dev.extra_platforms(sidecar_doors=sidecar_doors,
                                             presses=bool(listened)))
    # The recorder runs wherever a Sidecar's door is watched, on every
    # install (owner, 2026-10-04: the Sidecar and the Paddock are for public
    # release). Only its sensors (the meters) and its logs file are
    # development-only, each behind its own switch. The gates'
    # numbers are built above, before the setup record.
    crossings = _crossings(hass, listened, logs, doors, tuning=gate_tuning) if doors else None
    # Each phone's Learned Away Radio (Step A, RA-33, RA-40): wherever the
    # recorder runs crossings, presses or not, from the last reload if there
    # was one, else from storage. The recorder notes each away to it and
    # reads the learned radio at each opening; None with no door watched.
    away_radio, away_radio_store = None, None
    if crossings is not None:
        away_radio, away_radio_store = await _async_away_radio(
            hass, entry, logs, memory, names={p.phone_id: p.name for p in listened})
        crossings.away_radio = away_radio
    # 7c: the doors whose crossings decide: every watched door, each with
    # its Sidecar, wherever the recorder (the gates) is running.
    crossing_doors = sidecar_doors if crossings is not None else []

    listener = Listener(listened, logs, bluetooth.MONOTONIC_TIME,
                        memory=memory,
                        recorder=crossings,
                        crossing_doors=crossing_doors,
                        clock=clock,
                        door_boards=lambda: _door_boards(hass, sidecar_doors))
    if crossings is not None:
        crossings.set_on_verdict(
            lambda pid, kind, verdict, door: listener.decided_by_crossing(
                pid, kind == "home", bluetooth.MONOTONIC_TIME(), verdict, door=door))
    gone = {"unavailable", "unknown"}
    for door in crossing_doors:
        # A contact already gone when the Paddock loads can show no crossing
        # either (review 2026-09-28 #8): that door's verdicts are ignored from
        # the start, not from the contact's next change, and with every
        # contact gone (each restart, until they first report) the
        # non-Sidecar rule decides for the whole house.
        state = hass.states.get(door)
        if state is None or state.state in gone:
            listener.door_unavailable(door, True)
            logs("paddock_door_unavailable", door=door, at="setup",
                 crossings_active=listener.crossings_active)
    # The arrival presses (owner, 2026-10-02), where a Sidecar on a watched
    # door gives each phone's signal at the door. Real behind each phone's
    # two switches since 2026-10-03, when the test buttons that showed them
    # were taken out (owner).
    all_presses: dict[str, Any] = {}
    controller = None
    # Only a door board that serves a lock can press one: a lockless
    # Sidecar's door has crossings and no presses (lockless Sidecar,
    # 2026-10-04). Built for every such board configured, whether it may
    # press right now or not (Step G): the controller below admits each
    # board reading by reading, and hands the phones their switches and
    # press events only while some board is admitted.
    lock_sources = _lock_door_sources(hass, sidecar_doors)
    if lock_sources:
        from .paddock_arrival_presses import ArrivalPresses

        all_presses = {p.phone_id: ArrivalPresses(p, logs) for p in listened}
        for presses in all_presses.values():
            # Each press with the switch on, to the automation trigger.
            presses.listeners.append(_press_handover(hass, presses.phone))
        platforms += [Platform.SWITCH, Platform.EVENT]
    # A door Sidecar that serves no lock still hears phones and judges its
    # door: its readings reach the presses as another board's value.
    lockless_sources = _lockless_door_sources(hass, sidecar_doors)
    # The presses' learned door best and their numbers (Step AP, AP-14,
    # AP-36), wherever there are presses: from the last reload if there was
    # one, else from storage. The presses read both as they go; None
    # elsewhere, with no store and no record.
    door_best, door_best_store, press_tuning = None, None, None
    if all_presses:
        from .paddock_auto_unlock import AutoUnlockController
        from .paddock_press_tuning import PressTuning

        press_tuning = PressTuning(logs)
        door_best, door_best_store = await _async_door_best(
            hass, entry, logs, memory, names={p.phone_id: p.name for p in listened})
        door_best.tuning = press_tuning
        for presses in all_presses.values():
            presses.door_best = door_best
            presses.tuning = press_tuning
        if crossings is not None:
            # The crossing gate's line (Step A, RA-13, RA-40): the best in
            # force for the crossing's board, read by the recorder at the
            # opening. With no presses there is no learner and no callable.
            crossings.door_best_of = _door_best_of(door_best)

        controller = AutoUnlockController(
            hass, entry, logs, all_presses,
            lock_sources=lock_sources, lockless_sources=lockless_sources,
            now=bluetooth.MONOTONIC_TIME)
        for phone in listened:
            if phone.phone_id in all_presses:
                all_presses[phone.phone_id].act = (
                    lambda action, board, phone=phone, presses=all_presses[phone.phone_id]:
                    _act_at_door(hass, logs, phone, action, board, controller,
                                 presses=presses))
        door_of = _board_door_of(crossings)
        for presses in all_presses.values():
            presses.door_of = door_of
            # The slow line's close rule reads the crossing gate's two
            # numbers in force (owner, 2026-11-16).
            presses.crossing_numbers = _crossing_numbers(crossings)
        listener.phase_hooks.append(_presses_phase_hook(all_presses))
        if controller is not None:
            listener.tick_hooks.append(controller.tick)
        # The In score's silence no longer arms the presses again (Step AP,
        # AP-32): they count a 30 s silence of every radio themselves. Its
        # expiry after a door crossing gate pass does (rework #22).
        if crossings is not None:
            crossings.on_in_gate_expired = _in_gate_expired_hook(all_presses)
    entry.runtime_data = PaddockData(logs=logs, listener=listener, platforms=platforms,
                                     meters=meters, crossings=crossings,
                                     sidecar_doors=sidecar_doors,
                                     arrival_presses=all_presses,
                                     auto_unlock=controller,
                                     loaded=_entry_shape(entry),
                                     door_cards=built_from,
                                     door_best=door_best,
                                     door_best_store=door_best_store,
                                     away_radio=away_radio,
                                     away_radio_store=away_radio_store,
                                     press_tuning=press_tuning,
                                     gate_tuning=gate_tuning,
                                     dev=dev)
    late = []
    for source, feed in list(BOARD_FEEDS.items()):
        if source not in listener.feeds_read:
            # Its card set up while this setup ran, after the Listener took
            # the feeds and before `runtime_data` was set, so the card saw no
            # Paddock to reload: the stage has no listener on it (house
            # check A, 2026-11-07). Judged by what the Listener read, not by
            # the key at the setup's start: a card that landed before the
            # Listener is in the stage, and one whose reload popped its feed
            # before the Listener and put it back after is not. Not marked
            # read; reloaded below.
            late.append(feed.name)
            continue
        # This Paddock has read the feed: a card reload need not reload it.
        feed.paddocks.add(entry.entry_id)
        entry.async_on_unload(discarding(feed.paddocks.discard, entry.entry_id))
    if late:
        logs("paddock_feed_late_reload", boards=sorted(late))
        # Its reload's setup reads every feed and door afresh: a card or a
        # door check before it runs need not schedule another.
        entry.runtime_data.reload_scheduled = True
        hass.config_entries.async_schedule_reload(entry.entry_id)
    # A card's door, role or locks changed while this setup awaited: its own
    # check found no `runtime_data` and did nothing, so the doors are checked
    # here against what they were built from (`built_from`). Nothing changed
    # is no reload; a reload already scheduled above is left alone.
    async_check_paddock_doors(hass, logs)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    _remove_dev_feed_meters(hass, entry, logs, meters=meters)
    if controller is not None:
        # Judged before the platforms, so a platform attaching while a board
        # is admitted hands the phones their controls inside its own setup;
        # closed by `async_unload_paddock`, the hook for a setup that fails.
        controller.start()
        entry.async_on_unload(controller.close)
    # The entities first: each restores its phone's state before the first
    # pass can decide anything.
    await hass.config_entries.async_forward_entry_setups(entry, platforms)

    @callback
    def _listen(_now: Any) -> None:
        try:
            scanners = list(bluetooth.async_current_scanners(hass))
        except Exception as err:  # noqa: BLE001 - still decide, with what is known
            listener.failed("scanners", err)
            scanners = []
        listener.tick(scanners)
        if (follow := FOLLOWERS.get(entry.entry_id)) is not None:
            follow()
        listener.links.follow(hass)

    # Every radio's copies again ten times a second, for each radio's `max3`
    # (Step B2-1): read from memory; the pass and its verdicts do not read
    # it. Before the pass's timer, which stays the last one asked for.
    listener.scanners = lambda: bluetooth.async_current_scanners(hass)
    # Which radio holds or tries a lock's link, sampled on the same tick
    # (B21-20); let go of at unload.
    listener.links.follow(hass)
    entry.async_on_unload(listener.links.close)
    entry.async_on_unload(listener.close)

    @callback
    def _copies(_now: Any) -> None:
        now = bluetooth.MONOTONIC_TIME()
        listener.fast_tick(now)

    entry.async_on_unload(async_track_time_interval(
        hass, _copies, timedelta(seconds=COPIES_S), name="lockly_gattspeed paddock copies"))
    entry.async_on_unload(async_track_time_interval(
        hass, _listen, timedelta(seconds=LISTEN_S), name="lockly_gattspeed paddock"))
    if crossings is not None:
        entry.async_on_unload(_follow_signals(hass, listened, crossings, logs,
                                              sidecar_doors=sidecar_doors))
    if controller is not None:
        # The door boards' readings to the presses, through the controller's
        # gate: after the platforms, so a phone's switch is restored before
        # its first reading (Step G).
        controller.attach_feeds()

    def _tell_presses(method: str, door: str, where: str) -> None:
        """Every phone's presses told of `door`'s opening, close or bolt
        unlock (`method`), with its boards and the radios' clock now. A
        failure is written (`arrival_presses_failed`, `where`) and never
        stops the door, nor another phone's presses. Here, not under the
        doors' listener: the bolt's follower below calls it too."""
        try:
            boards = _boards_on_door(hass, door)
        except Exception as err:  # noqa: BLE001 - never stops the door
            boards = set()
            logs("arrival_presses_failed", where="door_boards",
                 error=type(err).__name__)
        at = bluetooth.MONOTONIC_TIME()
        for presses in all_presses.values():
            try:
                getattr(presses, method)(door, boards, at=at)
            except Exception as err:  # noqa: BLE001 - never stops the door
                logs("arrival_presses_failed", where=where, error=type(err).__name__)

    if doors:
        from homeassistant.helpers.event import async_track_state_change_event

        @callback
        def _door(event: Any) -> None:
            new, old = event.data.get("new_state"), event.data.get("old_state")
            door = event.data.get("entity_id")
            # `on` is open for every door-class binary sensor.
            # Only off -> on. A sensor coming back from `unavailable`, or
            # reporting for the first time, while the door stands open is not
            # someone opening it (code review 2026-09-25 #6).
            if door in crossing_doors:
                # 7c: with the contact gone -- unavailable, unknown, or the
                # entity removed -- no crossing can be seen at this door, so
                # its verdicts are ignored until it is back; with every such
                # door gone, the non-Sidecar rule decides. Judged against what the
                # listener knows, not against `old_state`, so a contact gone
                # since setup is not told twice (review 2026-09-28 #8).
                gone_now = new is None or new.state in gone
                if gone_now != listener.door_is_unavailable(door):
                    listener.door_unavailable(door, gone_now)
                    logs("paddock_door_unavailable" if gone_now else "paddock_door_back",
                         door=door, crossings_active=listener.crossings_active)
            if (new is not None and new.state == "on"
                    and old is not None and old.state == "off"):
                logs("paddock_door_opened", door=door,
                     crossings_decide=(door in crossing_doors
                                       and not listener.door_is_unavailable(door)))
                _crossing_door(door, True)
                if door in sidecar_doors:
                    # Both kinds of presses (2026-10-05): an opening of a
                    # door whose board hears the phone spends its unlock
                    # arm; each kind is fed only by its own doors' boards.
                    _tell_presses("door_opened", door, "door")
            elif (new is not None and new.state == "off"
                    and old is not None and old.state == "on"):
                # The close, for the crossing recorder: the seconds
                # after it are what the record is for.
                _crossing_door(event.data.get("entity_id"), False)
                if door in sidecar_doors:
                    # And for the presses (Step C, RC-33; owner 2026-11-16):
                    # the close starts the slow line of a home phone that
                    # was at the door.
                    _tell_presses("door_closed", door, "door")
            elif (old is not None and old.state == "on"
                    and (new is None or new.state in gone)):
                # The contact lost while the door stood open: its close may
                # never come as on -> off, so the recorder stops calling the
                # door open (the Logbook name reads it, rework #21). No
                # crossing changes.
                _crossing_door_unknown(door)

        @callback
        def _crossing_door(door: str, is_open: bool) -> None:
            if crossings is None:
                return
            try:
                crossings.door_changed(door, is_open, bluetooth.MONOTONIC_TIME())
            except Exception as err:  # noqa: BLE001 - a logs record never stops the door
                logs("crossing_recorder_failed", where="door", error=type(err).__name__)

        @callback
        def _crossing_door_unknown(door: str) -> None:
            if crossings is None:
                return
            try:
                crossings.door_unknown(door, bluetooth.MONOTONIC_TIME())
            except Exception as err:  # noqa: BLE001 - a logs record never stops the door
                logs("crossing_recorder_failed", where="door_unknown", error=type(err).__name__)

        entry.async_on_unload(async_track_state_change_event(hass, doors, _door))
        if crossings is not None:
            @callback
            def _lock_unlocked(lock_id: str) -> None:
                # For the presses' slow line (owner, 2026-11-16): the door
                # window of the next opening starts 3 s before this.
                try:
                    found = crossings.door_for_lock(lock_id)
                except Exception as err:  # noqa: BLE001 - never the link's problem
                    logs("arrival_presses_failed", where="door_unlocked",
                         error=type(err).__name__)
                    return
                door = getattr(found, "door", None)
                if door is not None and door in sidecar_doors:
                    _tell_presses("door_unlocked", door, "door_unlocked")

            follow, unfollow = _follow_lock_records(
                hass, crossings, logs, on_unlock=_lock_unlocked if all_presses else None)
            entry.async_on_unload(unfollow)
            FOLLOWERS[entry.entry_id] = follow
            entry.async_on_unload(discarding(FOLLOWERS.pop, entry.entry_id, None))
            follow()
    return True


async def _async_learned(hass: HomeAssistant, entry: Any, logs: Logs, memory: Memory,
                         attr: str, store_cls: type[LearnedStore], learner_cls: Any,
                         **learner_args: Any) -> tuple[Any, Any, str]:
    """A learner (the door bests, the away radios) with what it had
    learned: the Paddock's `Memory` after a reload, else storage after a
    restart. `attr` is the learner's name in `Memory` (`door_best`,
    `away_radio`; `<attr>_read_only` is its flag). Every change is kept in
    `Memory` at once and saved to storage a little later. A store whose
    file would not read at the first setup is never written over, the
    reloads after it included. Returns the learner, its store and where
    what it learned came from; the caller writes its own `*_loaded` record,
    so each event's name is written literally."""
    store = store_cls(hass, entry.entry_id)
    if getattr(memory, attr) is not None:
        saved, source = getattr(memory, attr), "reload"
        store._read_only = getattr(memory, f"{attr}_read_only")
    else:
        saved = await store.async_load()
        source = "storage" if saved is not None else "none"
        setattr(memory, f"{attr}_read_only", store._read_only)
    learner = learner_cls(logs, saved, **learner_args)

    def changed() -> None:
        setattr(memory, attr, learner.to_dict())
        store.schedule(learner.to_dict)

    learner.on_change = changed
    setattr(memory, attr, learner.to_dict())
    return learner, store, source


async def _async_door_best(hass: HomeAssistant, entry: Any, logs: Logs, memory: Memory,
                           names: dict[str, str] | None = None) -> tuple[Any, DoorBestStore]:
    """The door-best learner (Step AP, AP-14) and its store
    (`_async_learned`)."""
    from .paddock_door_best import DoorBestLearner

    learner, store, source = await _async_learned(hass, entry, logs, memory, "door_best",
                                                  DoorBestStore, DoorBestLearner, names=names)
    logs("door_best_loaded", source=source, phones=learner.as_record())
    return learner, store


async def _async_away_radio(hass: HomeAssistant, entry: Any, logs: Logs, memory: Memory,
                            names: dict[str, str] | None = None) -> tuple[Any, AwayRadioStore]:
    """The Learned Away Radio's learner (Step A, RA-33) and its store
    (`_async_learned`)."""
    from .paddock_away_radio import AwayRadioLearner

    learner, store, source = await _async_learned(hass, entry, logs, memory, "away_radio",
                                                  AwayRadioStore, AwayRadioLearner, names=names)
    logs("away_radio_loaded", source=source, phones=learner.as_record())
    return learner, store


def _in_gate_expired_hook(all_presses: dict[str, Any]) -> Callable[[str, str], None]:
    """The recorder's `on_in_gate_expired` (rework #22, owner 2026-11-17): a
    phone whose in gate expired after its door crossing gate passed at that
    opening has its presses armed again, as the 30 s silence does
    (`ArrivalPresses.rearm`, `why` `in_gate_expired`). A phone with no
    presses is nobody's."""
    from .paddock_arrival_presses import REARM_IN_GATE_EXPIRED

    def hook(phone_id: str, _door: str) -> None:
        presses = all_presses.get(phone_id)
        if presses is not None:
            presses.rearm(why=REARM_IN_GATE_EXPIRED)

    return hook


def _door_best_of(door_best: Any) -> Callable[[str, str | None], float | None]:
    """The recorder's `door_best_of` (Step A, RA-40): the phone's learned
    best at the crossing's board, from the card's raw source as the
    recorder holds it, translated to the learner's canonical key here so
    the recorder imports nothing new. A source that is no board's: None."""
    from .auto_unlock_guard import canonical_source

    def best_of(phone_id: str, source: str | None) -> float | None:
        board = canonical_source(source)
        return None if board is None else door_best.best(phone_id, board)

    return best_of


def _crossings(hass: HomeAssistant, tracked: list[Phone], logs: Logs,
               doors: list | None = None, tuning: Any = None) -> Any:
    """The crossing recorder (step 7a), told which lock and which Sidecar a
    door belongs to. A lockless Sidecar's door has a Sidecar and no lock.
    L out decides away (`paddock_crossings.DECIDES_AWAY`). A phone is covered
    by the Sidecar's feed, whose medians the L out gate takes
    (`_follow_signals`).
    `tuning` is the Paddock's `GateTuning`, which the In score and L out
    read."""
    from .paddock_crossings import CrossingRecorder, SidecarDoor

    def door_info(door: str) -> tuple[str | None, str | None, str | None, str | None]:
        """(lock title, lock entry id, the Sidecar's name, its source). A
        lockless Sidecar's door has a Sidecar and no lock."""
        from .sidecar_card import CONF_SIDECAR_SOURCE

        lock = _lock_on_door(hass, door)
        card = _door_sidecar_card(hass, door)
        title, lock_id = (None, None) if lock is None else (lock.title, lock.entry_id)
        if card is None:
            return title, lock_id, None, None
        source = card.data.get(CONF_SIDECAR_SOURCE)
        # The name the board's readings carry -- its feed's, the card's title
        # at the card's last setup -- so gate 1 finds the radio it ranks
        # (Opus review 2026-10-01: a rename since left them apart).
        feed = BOARD_FEEDS.get(source)
        return title, lock_id, feed.name if feed else card.title, source

    def sidecar_doors() -> list[SidecarDoor]:
        """Every watched door with its Sidecar, looked up again each time (a
        board's name follows its feed)."""
        found = []
        for door in doors or ():
            _title, _lock_id, name, source = door_info(door)
            if name is not None:
                found.append(SidecarDoor(door, name, source))
        return found

    return CrossingRecorder({p.phone_id: p.name for p in tracked}, logs, door_info,
                            # The door Sidecars -- every card with a door contact,
                            # lock or no lock -- vote in the In score through
                            # `door()`, never as Home Assistant radios. A card
                            # with no door contact is on no door and votes
                            # nowhere (owner, 2026-11-08): it still hears phones,
                            # for the presses' silence and the pass row, but the
                            # In score learns from no Sidecar it cannot place.
                            # Review 2026-10-02 #9c's "any other Sidecar's are"
                            # came from the pass's plumbing, not a decision.
                            sidecar_doors=sidecar_doors, tuning=tuning)


def _crossing_numbers(crossings: Any) -> Callable[[], dict[str, Any]]:
    """For the presses' slow line: the crossing gate's line under the learned
    door best and the out gate's deadline, as in force when asked. With no
    recorder, nothing: the presses use the gate's defaults."""
    def numbers() -> dict[str, Any]:
        if crossings is None:
            return {}
        from .paddock_gate_tuning import number_in_force

        tuning = getattr(crossings, "tuning", None)
        return {"door_best_db": number_in_force(tuning, "lout_door_best_db"),
                "deadline_s": number_in_force(tuning, "lout_deadline_s")}
    return numbers


def _board_door_of(crossings: Any) -> Callable[[str], str | None]:
    """`board -> door` for the presses (the door-best teaching), from the
    crossing recorder's Sidecar doors, looked up again each time (a board's
    name follows its feed). A board on no watched door, or no recorder:
    None."""
    def door_of(board: str) -> str | None:
        if crossings is None:
            return None
        for door in crossings.sidecar_doors():
            if board in (door.source, door.name):
                return door.door
        return None
    return door_of


_PRESS_WHATS = {"connect": AUTO_UNLOCK_CONNECT_PRESS, "unlock": AUTO_UNLOCK_PRESS}


def _press_handover(hass: HomeAssistant, phone: Phone
                    ) -> Callable[[str, bool, dict[str, Any]], None]:
    """A listener of a phone's presses (`ArrivalPresses.listeners`) that hands
    each press by signal to the automation trigger (`automation_feed.py`,
    owner 2026-12-10), with the phone's Auto Unlock switch on only: with it
    off nothing is sent to the lock, and nothing is handed over. Kept here,
    not in the press entities, so a disabled entity does not stop the
    trigger. The press is the ask, not the unlock: the unlock itself is a
    record of its own, by Auto Unlock. A failure is the presses' own
    (`arrival_presses_failed`) and stops nothing.

    The record carries the lock the press would act on, found from its board
    as `_act_at_door` finds it (`door_lock`; plan 2026-12-11, 2.3): its lock
    entity and "Last operator" sensor, None when no lock is found."""
    def handed(action: str, switch_on: bool, detail: dict[str, Any]) -> None:
        what = _PRESS_WHATS.get(action)
        if not switch_on or what is None:
            return
        lock_entity_id = sensor_entity_id = None
        _source, lock = door_lock(hass, detail.get("board"))
        if lock is not None:
            from homeassistant.helpers import entity_registry as er

            registry = er.async_get(hass)
            lock_entity_id = registry.async_get_entity_id("lock", DOMAIN, lock.address)
            sensor_entity_id = registry.async_get_entity_id(
                "sensor", DOMAIN, last_used_by_unique_id(lock.address))
        send(hass, press_record(what=what, phone=phone.name,
                                tracker_entity_id=tracker_entity_id(hass, phone.phone_id),
                                lock_entity_id=lock_entity_id,
                                sensor_entity_id=sensor_entity_id))
    return handed


def _presses_phase_hook(group: dict[str, Any]) -> Callable[[Phone, str | None], None]:
    """The Listener's phase hook for one group of presses: each phone's new
    phase."""
    def hook(phone: Phone, phase: str | None) -> None:
        group[phone.phone_id].stepping(phase)
    return hook


def _follow_signals(hass: HomeAssistant, tracked: list[Phone], crossings: Any,
                    logs: Logs | None = None,
                    sidecar_doors: list | None = None) -> Callable[[], None]:
    """Feed the door Sidecars' readings of each phone to the crossing
    recorder, from now on (owner, 2026-10-01): the board's 3 s max as the
    signal and its median -- what the board's YAML sensors used to give,
    with no reflash per phone -- at every tell, through the feeds' stage
    listeners (RS-15), not the sensors' once-a-second median."""

    def _board(kind: str, board: str | None = None, source: str | None = None
               ) -> Callable[[str, float | None, float], None]:
        def take(phone_id: str, value: float | None, when: float) -> None:
            try:
                crossings.board(phone_id, kind, value, when, board=board, source=source)
            except Exception as err:  # noqa: BLE001 - a logs record never stops a reading
                if logs is not None:
                    logs("crossing_recorder_failed", where="board", error=type(err).__name__)
        return take

    known = {p.phone_id for p in tracked}
    # The crossing recorder judges watched doors: only a watched Sidecar
    # door's board reaches it, and each reading carries its board's name, so
    # a crossing takes only its own door's (with two Sidecars, another door's
    # board says nothing about this crossing; review 2026-10-01 #6).
    # A board is named by its card's title and its source; a feed carries
    # both, and the source survives a rename.
    door_boards = _door_boards(hass, sidecar_doors)

    @callback
    def _from_feed(phone_id: str, reading: dict[str, Any]) -> None:
        if phone_id not in known:
            return
        when = reading.get("at")
        if not isinstance(when, (int, float)):
            return
        # A key absent is a value not sent: a window update or an expiry
        # carries only what changed, and the others were not heard again.
        if reading.get("board") in door_boards or reading.get("source") in door_boards:
            # The median goes to the In score's door radio, the `max3` to the
            # ring (L out's own Sidecar value comes through the stage).
            for key, kind in (("max3", "signal"), ("median1", "median")):
                if key in reading:
                    # Named by the board, so only its own door's crossing
                    # takes it (review 2026-10-01 #6).
                    _board(kind, reading.get("board"), reading.get("source"))(
                        phone_id, reading[key], when)

    # Every tell, before the sensors' median gate (RS-15, RS-41): the
    # `median1` reaches the In score's door at each tell, the `max3`
    # (`signal`) the ring (~0.55 s; L out's own let-go rule reads the stage,
    # not this).
    removals = [feed.stage_listen(_from_feed) for feed in list(BOARD_FEEDS.values())]

    def _cancel() -> None:
        for remove in removals:
            remove()

    return _cancel


async def _async_reload(hass: HomeAssistant, entry: Any) -> None:
    if _unchanged(entry):
        return
    await hass.config_entries.async_reload(entry.entry_id)


def _entry_shape(entry: Any) -> tuple:
    """The entry's data, options and tracked phones, as something to
    compare. A phone's `notify` rules are left out, and so is a phone with no
    key: neither changes what is listened for, so neither reloads."""
    from .notify_phones import CONF_NOTIFY  # noqa: PLC0415

    options = dict(entry.options or {})
    phones_ = sorted((sid, getattr(sub, "title", None),
                      repr(sorted((k, v) for k, v in dict(sub.data).items() if k != CONF_NOTIFY)))
                     for sid, sub in (getattr(entry, "subentries", None) or {}).items()
                     if tracked(sub))
    return (repr(sorted(dict(entry.data or {}).items())), repr(sorted(options.items())),
            tuple(phones_))


def _unchanged(entry: Any) -> bool:
    """An update that changes nothing the running recorder was built from is
    no reload (owner, 2026-10-02: a reload takes every phone's entities
    unavailable until they restore). Anything else changed: False, and the
    entry reloads."""
    data = getattr(entry, "runtime_data", None)
    crossings = getattr(data, "crossings", None)
    return crossings is not None and bool(data.loaded) and _entry_shape(entry) == data.loaded


def forget_paddock(entry: Any) -> None:
    """The Paddock was removed: drop what it remembered."""
    MEMORY.pop(entry.entry_id, None)


async def async_forget_paddock(hass: HomeAssistant, entry: Any) -> None:
    """The Paddock was removed: drop what it remembered, and its learned
    door bests and Learned Away Radios from storage. Each store is removed on
    its own: one that fails (a disk error) does not leave the others behind."""
    forget_paddock(entry)
    for store in (DoorBestStore(hass, entry.entry_id), AwayRadioStore(hass, entry.entry_id)):
        try:
            await store.async_remove()
        except OSError as err:
            _LOGGER.warning("Paddock store removal failed: %s", type(err).__name__)


async def _async_save_learned(data: Any, attr: str) -> Exception | None:
    """Save one learned store (`door_best` or `away_radio`) at an unload; the
    error if the save failed, which never stops the unload."""
    learner = getattr(data, attr, None)
    store = getattr(data, f"{attr}_store", None)
    if learner is None or store is None:
        return None
    try:
        await store.async_save(learner.to_dict())
    except Exception as err:  # noqa: BLE001 - never stops an unload
        return err
    return None


async def async_unload_paddock(hass: HomeAssistant, entry: Any) -> bool:
    if isinstance(entry.runtime_data, PaddockList):
        # The list only: nothing was set up, so nothing is taken down.
        return True
    # The platforms first. If they refuse, the entry goes on running -- its
    # listener still decides -- so nothing is taken down before the unload is known to succeed (review
    # 2026-09-28 #2).
    unloaded = await hass.config_entries.async_unload_platforms(
        entry, entry.runtime_data.platforms)
    if not unloaded:
        return False
    # The Auto Unlock controller right after the platforms (Step G): the
    # platforms' unload removed its entities; now nothing is admitted, the
    # feeds and the cards' notifications are let go, before the logs close.
    if (controller := getattr(entry.runtime_data, "auto_unlock", None)) is not None:
        controller.close()
    # The overlay's session first, and awaited: its meters serve nothing from
    # here on. Its own unload callback, run later by Home Assistant, then
    # finds nothing left to do.
    if (dev := getattr(entry.runtime_data, "dev", None)) is not None:
        await _async_dev_close(dev, outcome="unloaded")
    if (crossings := getattr(entry.runtime_data, "crossings", None)) is not None:
        try:
            crossings.stop()
        except Exception as err:  # noqa: BLE001 - never stops an unload
            entry.runtime_data.logs("crossing_recorder_failed", where="stop",
                                    error=type(err).__name__)
    # Written now: a delayed save is flushed at Home Assistant's own
    # shutdown, never at an entry reload. The learned door best (Step AP,
    # AP-14), then the Learned Away Radio (Step A). Each failure is named
    # where it is written: the alarm list's check finds a written event by
    # its literal name at the call.
    if (err := await _async_save_learned(entry.runtime_data, "door_best")) is not None:
        entry.runtime_data.logs("door_best_save_failed", error=type(err).__name__)
    if (err := await _async_save_learned(entry.runtime_data, "away_radio")) is not None:
        entry.runtime_data.logs("away_radio_save_failed", error=type(err).__name__)
    await entry.runtime_data.logs.async_close(outcome="unloaded")
    return True
