"""What the lock's heartbeat keeps and says: the kinds of a copy, a `Beat`, a
`Prediction`, and `HeartbeatTracker`, which feeds the beat clock and turns
what the clock said into the heartbeat's own events and records.

`lock_heartbeat.py` is the heartbeat itself: the subscription to Home
Assistant's radios, the timers and the listeners. This file is the part with
no radio and no timer in it:

* `advert_kind` and the kinds (`REGULAR_KIND`, `BURST_KIND`, `OTHER_KIND`):
  what a copy is, by its manufacturer data alone;
* `radio_name`: a radio's short name, never one that carries an address;
* `Beat`: one packet of the lock's, given at its first copy; `Prediction`:
  the clock's next beat for a reader;
* `HeartbeatTracker`: one lock's clock (`lock_beat.BeatClock`), the newest
  `Beat`, the silence, and the records `heartbeat_silence`, `heartbeat_heard`,
  `beat_anchor` and `beat_burst`. The clock's time comes in with every call;
  only a `Beat`'s UTC stamp reads the wall clock (`utc_ago`).

It imports nothing from Home Assistant. `lock_heartbeat.py` binds every public
name here again, so `lock_heartbeat.radio_name` and `lock_heartbeat.Beat` are
still the way to read them; the heartbeat's other parts
(`lock_heartbeat_sidecar.py`, `lock_heartbeat_guess.py`) import from here.

Never written: payload bytes, any address (see `lock_heartbeat.py`).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from .const import HEARTBEAT_SILENCE_BEATS
from .homekit_adv import APPLE_MFR_ID, HK_ENCRYPTED, HK_REGULAR
from .lock_beat import (
    Anchor,
    BeatClock,
    BeatSettings,
    BurstChange,
    Copy,
    Heard,
    Packet,
    Silence,
)
from .lock_beat import Beat as ClockBeat


BURST_KIND = f"homekit encrypted 0x{HK_ENCRYPTED:02x}"
"""The kind of the lock's HomeKit burst packet: set aside, never a beat."""

REGULAR_KIND = f"homekit regular 0x{HK_REGULAR:02x}"

OTHER_KIND = "other (no manufacturer data)"
"""A copy with no manufacturer data."""

_ADDRESS = re.compile(r"(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}")

_ADDRESS_SUFFIX = re.compile(r"\s*\(" + _ADDRESS.pattern + r"\)\s*$")


def utc_ago(seconds: float) -> datetime:
    """Now in UTC, less `seconds`: the moment of something that arrived that
    long ago on the radios' clock."""
    return datetime.now(timezone.utc) - timedelta(seconds=seconds)


def radio_name(name: Any) -> str:
    """A radio's short name, without the address Home Assistant appends to a
    scanner's. A name that still carries an address says `radio` instead."""
    if isinstance(name, str):
        name = _ADDRESS_SUFFIX.sub("", name).strip()
        if name and not _ADDRESS.search(name):
            return name
    return "radio"


def advert_kind(manufacturer_data: Mapping[int, bytes] | None) -> str:
    """What kind of packet this is, by its manufacturer data alone: HomeKit's
    regular (`0x06`) or encrypted (`0x11`) message, another Apple type, the
    lock's own format (company id and first byte only) or none."""
    data = manufacturer_data or {}
    apple = data.get(APPLE_MFR_ID)
    if apple:
        if apple[0] == HK_REGULAR:
            return REGULAR_KIND
        if apple[0] == HK_ENCRYPTED:
            return BURST_KIND
        return f"apple 0x{apple[0]:02x}"
    others = sorted(company for company in data if company != APPLE_MFR_ID)
    if others:
        payload = data[others[0]]
        first = f"0x{payload[0]:02x}" if payload else "none"
        return f"lockly company 0x{others[0]:04x} first {first}"
    return OTHER_KIND


@dataclass(frozen=True)
class Beat:
    """One packet of the lock's, given at its first copy (B1-31).

    `stamp` is the packet's time as the clock tells it: that copy's arrival
    less its radio's learned delay, on `bluetooth.MONOTONIC_TIME`'s clock, and
    never later than the copy arrived (B1-34); `utc` the same moment in UTC.
    `source` is the radio's source and `radio` its short name; `rssi` its
    signal; `kind` the packet's kind. `beat` is the lock's beat number on the
    clock; `radios` the radio's name and signal (the packet's other radios
    come with `Heartbeat.packet_listen`).
    `guessed` is True for a guessed beat (B1-56): no radio heard it, and
    only a connect run listening with `guess_listen` gets one. It is the
    clock's own guess: `stamp` the clock's guess, `source` and `radio` empty,
    `kind` `GUESS_KIND`."""

    stamp: float
    utc: datetime
    source: str
    radio: str
    rssi: int | None
    kind: str
    beat: int | None = None
    radios: Mapping[str, int] = field(default_factory=dict, hash=False)
    guessed: bool = False


@dataclass(frozen=True)
class Prediction:
    """The clock's next beat, for a connect that times its requests to the
    lock's adverts (Step MS-3, MS3-32): `at` its time on
    `bluetooth.MONOTONIC_TIME`'s clock (the base of `Beat.stamp`,
    `TryRecord.started` and the loop's `time()`), `beat` its number, `sigma_s`
    how uncertain the grid's time is at that beat (`BeatClock.phase_sigma_at`:
    grown from the last timed beat, code review of Step MS-3), `interval_s`
    the beat's length (the measured one, or the default before it is
    measured)."""

    at: float
    beat: int
    sigma_s: float
    interval_s: float


SILENCE = "silence"

BEAT = "beat"

PACKET = "packet"

BURST = "burst"
"""A burst flag's change (`lock_beat.BurstChange`, Step BF, BF-18): one
radio's run of one advert kind turned on or ended."""


class HeartbeatTracker:
    """Hands copies to the lock's beat clock and turns what it says into
    beats, silences and records. Pure: it is handed the copies and the time,
    and writes through `log`.

    `packets`, `duplicates_discarded`, `bursts_ignored` and `silent` are what
    other code reads; they come from the clock (packets begun, copies folded,
    bursts set aside)."""

    def __init__(self, *, log: Callable[..., None],
                 connected: Callable[[], bool | None],
                 overdue: Callable[[], float | None] | None = None) -> None:
        self._log = log
        self._connected = connected
        self._overdue = overdue
        """How late the heartbeat's pending timer is now (`tick_late_s`)."""
        self._late: float | None = None
        """The timer's largest lateness since the last beat (`note_late`)."""
        self.clock = BeatClock(BeatSettings(silence_beats=HEARTBEAT_SILENCE_BEATS))
        self._labels: dict[str, str] = {}
        """A radio's source to the name the clock and the records know it by."""
        self._sources: dict[str, str] = {}
        self.last: Beat | None = None
        self.silent = False
        """A silence of `HEARTBEAT_SILENCE_BEATS` beats or more is running."""
        self._connected_at_last: bool | None = None
        """Our link's state when the last beat was counted."""
        self._copy_before: float | None = None
        self._copy_last: float | None = None
        """The last two copies' times (`poll_gap_s`, W4-20 Q1)."""
        self._last_heard_by: list[str] = []
        """The radios of the last packet closed (`matched_radios`)."""
        self._link_was: bool | None = None
        """Our link's state at the last look (`release_check`)."""

    # -- what other code reads -------------------------------------------------

    @property
    def packets(self) -> int:
        return self.clock._counts["packets"]

    @property
    def duplicates_discarded(self) -> int:
        return self.clock._counts["folded"]

    @property
    def bursts_ignored(self) -> int:
        return self.clock._counts["bursts"]

    def silent_for(self, now: float) -> float | None:
        """Seconds since the last beat; None before any."""
        return None if self.last is None else max(0.0, now - self.last.stamp)

    def label(self, key: str, name: Any) -> str:
        """The radio's name for the clock and the records: its short name,
        made unique if two radios share it. Fixed at the first copy."""
        label = self._labels.get(key)
        if label is None:
            base = label = radio_name(name)
            n = 2
            while label in self._sources:
                label = f"{base} {n}"
                n += 1
            self._labels[key] = label
            self._sources[label] = key
        return label

    def known(self, key: str) -> str | None:
        return self._labels.get(key)

    # -- feeding ---------------------------------------------------------------

    def start(self, now: float) -> None:
        """The heartbeat starts: a lock with no beat `HEARTBEAT_SILENCE_BEATS`
        beats after this is a silence from the start (W4-20 Q3)."""
        self._link_was = self._link()
        self._happen(self.clock.tick(now), None, now)

    def copy(self, key: str, name: Any, t: float, rssi: int | None, kind: str, *,
             sidecar: bool = False) -> list[tuple[str, Any]]:
        """One copy from one radio, at `t` (its arrival); its beat's UTC is
        taken now."""
        released = self.release_check(t)
        label = self.label(key, name)
        self._copy_before, self._copy_last = self._copy_last, t
        events = self.clock.copy(Copy(radio=label, t=t,
                                      rssi=rssi if isinstance(rssi, int) else 0,
                                      burst=kind == BURST_KIND, sidecar=sidecar))
        return released + self._happen(events, (key, label, kind, t), t)

    def note_late(self, late_s: float) -> None:
        """The heartbeat's timer ran `late_s` late (`tick_late_s`)."""
        self._late = late_s if self._late is None else max(self._late, late_s)

    def forget_late(self) -> None:
        """The heartbeat stopped: no lateness carries over to a restart."""
        self._late = None

    def tick(self, now: float) -> list[tuple[str, Any]]:
        """Time passes with no copy: a packet may close, a silence begin."""
        released = self.release_check(now)
        return released + self._happen(self.clock.tick(now), None, now)

    def release(self, now: float) -> list[tuple[str, Any]]:
        """A link of ours to the lock just ended: the clock lets go of its
        anchor at once (`gap`, B1-50 i); the next good copy anchors afresh
        with reason `release`, and there is no guess until then."""
        return self._happen(self.clock.gap(now), None, now)

    def link_up(self, now: float) -> list[tuple[str, Any]]:
        """Our link to the lock came up (Step BF, BF-12: *"If lock connect
        during that burst, flag lifted too"*): every burst run of both kinds
        ends at once (`lift="connected"`), each written as `beat_burst`."""
        return self._happen(self.clock.bursts.lift("connected", now), None, now)

    def stopped(self, now: float) -> list[tuple[str, Any]]:
        """The heartbeat is stopping (the entry unloads): every burst run of
        both kinds ends at once (`lift="stopped"`),
        each written as `beat_burst`, so no run is left on in the logs files
        or in the clock."""
        return self._happen(self.clock.bursts.lift("stopped", now), None, now)

    def expire_bursts(self, now: float) -> list[tuple[str, Any]]:
        """Time passed with no copy (the heartbeat's burst timer, BF-12):
        every burst run whose last copy is three quarters of a beat old ends
        (`lift="time"`), each written as `beat_burst`. A Sidecar's held run
        never (SF-21)."""
        return self._happen(self.clock.bursts.expire(now, self.clock.beat_s()), None, now)

    def sidecar_flag(self, key: str, name: Any, now: float, record: Mapping[str, Any]
                     ) -> list[tuple[str, Any]]:
        """A GATTspeed Sidecar's record of its own burst run (Step SF, SF-20,
        SF-23: *"Home Assistant sets that radio's run from the line"*), already
        judged not stale: `kind` (`gsn` / `encrypted`), `on`, `copies` as the
        board counted, `run_ms` the run's length, `lift` why it ended, and
        `flags` the board's state of both kinds. The board's run in the clock's
        `BurstFlags` is set or ended (`set_run`), labelled as the board's
        copies are, each change written as `beat_burst by=board`."""
        label = self.label(key, name)
        copies = record.get("copies")
        run_ms = record.get("run_ms")
        events = self.clock.bursts.set_run(
            label, record["kind"], record["on"], now,
            copies=copies if isinstance(copies, int) and not isinstance(copies, bool) else 0,
            seconds=(run_ms / 1000 if isinstance(run_ms, (int, float))
                     and not isinstance(run_ms, bool) else 0.0),
            lift=record.get("lift"), beat=self.clock.beat_s(),
            flags=record.get("flags") if isinstance(record.get("flags"), Mapping) else None)
        return self._happen(events, None, now)

    def release_check(self, now: float) -> list[tuple[str, Any]]:
        """Our link's own end, seen where the tracker reads the link's state:
        `connected` true at the last look and false now is one release.
        Unknown (None) is neither."""
        state = self._link()
        was, self._link_was = self._link_was, state
        if was is True and state is False:
            return self.release(now)
        return []

    def guess(self, after: float) -> tuple[float, int] | None:
        """The clock's next guessed beat strictly after `after`: its time
        (the clock's, `bluetooth.MONOTONIC_TIME`) and its beat number, counted
        from the last beat; None with no guess (no anchor, after `gap`, past
        the hold). Reads only; the clock is not told anything (B1-56)."""
        at = self.clock.next_guess(after)
        if at is None:
            return None
        last = self.last
        if last is None or last.beat is None:
            return at, 0
        p = self.clock.interval_s() or self.clock.settings.beat_s_default
        return at, last.beat + round((at - last.stamp) / p)

    # -- what the clock said ---------------------------------------------------

    def _happen(self, events: list, copy: tuple[str, str, str, float] | None,
                now: float) -> list[tuple[str, Any]]:
        happened: list[tuple[str, Any]] = []
        heard: Heard | None = None
        for event in events:
            if isinstance(event, ClockBeat):
                beat = self._beat(event, copy)
                if heard is not None:
                    happened += self._silence_ended(heard, beat)
                    heard = None
                self._late = None
                self.last = beat
                self._connected_at_last = self._link()
                happened.append((BEAT, beat))
            elif isinstance(event, Packet):
                self._last_heard_by = sorted(event.radios)
                happened.append((PACKET, event))
            elif isinstance(event, Silence):
                happened += self._silence_started(event)
            elif isinstance(event, Heard):
                heard = event   # written with the beat that ends it, next
            elif isinstance(event, Anchor):
                if event.reason != "first":   # a re-anchor only (B1-27)
                    self._log("beat_anchor", reason=event.reason, radio=event.radio,
                              interval_ms=self._interval_ms())
            elif isinstance(event, BurstChange):
                # BF-17: one record per change of a burst flag's run
                self._log("beat_burst", kind=event.flag_kind, on=event.on, radio=event.radio,
                          copies=event.copies, seconds=round(event.seconds, 3),
                          lift=event.lift, flag=event.flag, by=event.by)
                happened.append((BURST, event))
        if heard is not None:   # never without its beat; kept for safety
            happened += self._silence_ended(heard, None)
        return happened

    def _beat(self, event: ClockBeat, copy: tuple[str, str, str, float] | None) -> Beat:
        key, label, kind, t = copy if copy is not None else (
            self._sources.get(event.radio, event.radio), event.radio, OTHER_KIND, event.t)
        utc = datetime.now(timezone.utc)
        # Never later than the copy arrived (B1-34): the hand-on compares this
        # with its grace, so a packet must not seem newer than it was.
        stamp = min(event.t, t)
        return Beat(stamp=stamp, utc=utc - timedelta(seconds=t - stamp),
                    source=key, radio=label, rssi=event.rssi, kind=kind,
                    beat=event.beat, radios={label: event.rssi})

    def _interval_ms(self) -> float | None:
        p = self.clock.interval_s()
        return None if p is None else round(p * 1000, 1)

    def _poll_gap(self) -> float | None:
        if self._copy_before is None or self._copy_last is None:
            return None
        return round(self._copy_last - self._copy_before, 3)

    def _tick_late(self) -> float | None:
        late = self._late
        try:
            overdue = self._overdue() if self._overdue is not None else None
        except Exception:  # noqa: BLE001 - a timer that cannot be read is unknown
            overdue = None
        if isinstance(overdue, (int, float)):
            late = overdue if late is None else max(late, overdue)
        return None if late is None else round(late, 3)

    def _link(self) -> bool | None:
        try:
            state = self._connected()
        except Exception:  # noqa: BLE001 - a link that cannot be read is unknown
            return None
        return state if isinstance(state, bool) else None

    def _silence_started(self, event: Silence) -> list[tuple[str, Any]]:
        self.silent = True
        self._log("heartbeat_silence", last_radio=self.last.radio if self.last else None,
                  link_connected=self._link(), poll_gap_s=self._poll_gap(),
                  tick_late_s=self._tick_late(), beat=event.since_beat,
                  matched_radios=list(self._last_heard_by), interval_ms=self._interval_ms())
        return [(SILENCE, (True, round(event.silence_s, 3)))]

    def _silence_ended(self, event: Heard, beat: Beat | None) -> list[tuple[str, Any]]:
        self.silent = False
        self._log("heartbeat_heard", silence_s=round(event.silence_s, 3), radio=event.radio,
                  link_connected_at_start=self._connected_at_last,
                  link_connected_at_end=self._link(), poll_gap_s=self._poll_gap(),
                  tick_late_s=self._tick_late(), beat=None if beat is None else beat.beat,
                  matched_radios=[event.radio], interval_ms=self._interval_ms())
        return [(SILENCE, (False, round(event.silence_s, 3)))]
