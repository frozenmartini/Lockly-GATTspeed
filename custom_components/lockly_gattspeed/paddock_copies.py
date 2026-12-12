"""Every radio's copies of the phones, read ten times a second, and each
radio's `max3` for each phone from them (Step B2-1).

The Paddock's pass reads every radio once a second (`paddock.Listener.tick`).
This reads the same radios ten times a second, so a phone's signal at each
radio is known within a tenth of a second of the radio getting it, not within
a second. Every copy goes into the readings stage
(`paddock_readings.ReadingsStage`, Step RS), which the Paddock's gates read
on the same tick.

**What it reads.** Memory Home Assistant already holds, nothing else. Every
radio keeps the last packet it got from each address, a new object for each
packet, with when it got it and its signal. For every radio and every address
the Paddock has matched to a phone, one dictionary lookup: the radio's
per-packet store when it has one, else its public advertisement lookup. It
sends nothing, connects to nothing, reads nothing from the lock and never
matches an address itself: the addresses are the ones the pass has matched.

**What a copy is.** A packet the radio got since the last read: the object it
holds for the address is not the one seen last time. The same signal in a new
object is a new copy. A radio first seen holding a copy older than `PRIME_S`
is holding its past, and that copy is not counted. A copy's time is the
radio's own stamp, the clock the pass's readings are on. A new object with
the stamp of a packet already counted (or an older one) is that packet, not a
copy; a stamp more than one tick ahead of the clock is not a copy either, and
is counted as an error.

**What it cannot tell.** A radio keeps only its newest packet of an address,
so several packets between two reads are one copy. A Bluetooth proxy sends
its packets in batches, so its copies arrive together and carry the batch's
delay.

**`max3`** is the second-strongest signal of a radio's copies of a phone in
the last 3 s (`paddock_readings.second_strongest`, worked out by the stage):
the strongest alone when there is one copy, none when there are none. Never
the loudest packet.

**Names.** A radio is named as the pass names it, `scanner.name`: two radios
of one name are one radio to the stage and to `readings`, as the pass merges
their tallies (RS-16). Only the minute record tells them apart
(`<name> #2`), without an address.

**Who else wants the copies.** A listener added to `copy_listeners` is told
the tick's new copies after each read: exactly the copies the windows took,
the radio's name as the pass names it, its own stamp and its signal, and the
read's `now`. With no listener nothing is gathered. A listener that fails is
counted like a radio's failure and never stops the read or the other
listeners.

A radio's failure is its own: counted, and the other radios are still read.
A read never raises.
"""

from __future__ import annotations

import contextlib
import math
import time
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from .paddock_readings import FastReading, ReadingsStage

__all__ = ["CopiesReader", "FastReading", "percentile"]

PRIME_S = 0.25
"""A copy older than this when a radio is first read is the radio's past, not
a copy: two and a half reads at the Paddock's 0.1 s."""

REFRESH_S = 1.0
"""How often the matched addresses are taken again from the Paddock. The pass
matches new addresses once a second, so nothing new appears sooner."""


CopyListener = Callable[[float, list[tuple[str, str, float, float]]], None]
"""Told after each read: `(now, [(phone id, the radio's name as the pass names
it, the copy's stamp, its signal), ...])`, the copies that read added to the
windows, in the order it took them (empty when it took none)."""


def percentile(values: list[int], pct: float) -> int | None:
    """Nearest-rank percentile of `values`; None for none."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(pct / 100 * len(ordered)) - 1)]


def _us(ns: int | None) -> float | None:
    return None if ns is None else round(ns / 1000, 1)


class _Minute:
    """One minute's counters, for `paddock_copies_minute`."""

    def __init__(self) -> None:
        self.reads = 0
        self.copies = 0
        self.errors = 0
        self.read_ns: list[int] = []
        self.lag_max_s = 0.0
        self.radios: dict[str, dict[str, Any]] = {}

    def radio(self, label: str) -> dict[str, Any]:
        return self.radios.setdefault(label, {"copies": 0, "read_ns": []})


class CopiesReader:
    """Reads every radio's copies of the matched phones on each `tick`.

    `resolved()` gives the addresses to read, address -> phone id (the
    Paddock's matches); `scanners()` every radio Home Assistant has;
    `failed(err)` is told of each failure and never stops a read. Radios are
    kept by their `source` and named as the pass names them (`name`); every
    copy goes into `stage` (a new `ReadingsStage`) under that name.
    """

    def __init__(self, now: Callable[[], float],
                 resolved: Callable[[], Mapping[str, str]],
                 scanners: Callable[[], Iterable[Any]],
                 failed: Callable[[BaseException], None], *,
                 tick_s: float = 0.1) -> None:
        self.stage = ReadingsStage()
        self.tick_s = tick_s
        self._now = now
        self._resolved = resolved
        self._scanners = scanners
        self._failed = failed
        self._watched: dict[str, str] = {}
        self._held: dict[tuple[str, str], Any] = {}
        self._stamps: dict[tuple[str, str], float] = {}
        """(radio, address) -> the newest stamp counted, so a new object for the
        same packet is not counted twice."""
        self.names: dict[str, str] = {}
        """Radio key -> its name as the pass names it (`scanner.name`)."""
        self._labels: dict[str, str] = {}
        """Radio key -> its name in the minute record, without an address,
        a second radio of one name `<name> #2`."""
        self._last_refresh: float | None = None
        self._last_tick: float | None = None
        self._minute = _Minute()
        self.copy_listeners: list[CopyListener] = []
        """Told each read's new copies (`CopyListener`); add and remove by
        identity. Empty: the read gathers nothing for them."""
        self._fresh: list[tuple[str, str, float, float]] | None = None
        """The read's new copies while it runs, only with a listener."""

    # -- the tick -----------------------------------------------------------

    def tick(self, now: float | None = None) -> None:
        """One read of every radio. Never raises."""
        try:
            if now is None:
                now = self._now()
            minute = self._minute
            if self._last_tick is not None:
                minute.lag_max_s = max(minute.lag_max_s, now - self._last_tick - self.tick_s)
            self._last_tick = now
            if self._last_refresh is None or now - self._last_refresh >= REFRESH_S:
                self._refresh(now)
            self._fresh = [] if self.copy_listeners else None
            began = time.perf_counter_ns()
            self._read(now)
            minute.read_ns.append(time.perf_counter_ns() - began)
            minute.reads += 1
            fresh, self._fresh = self._fresh, None
            if fresh is not None:
                self._tell(now, fresh)
        except Exception as err:  # noqa: BLE001 - a read never stops the Paddock
            self.failed(err)
        finally:
            self._fresh = None

    def _tell(self, now: float, fresh: list[tuple[str, str, float, float]]) -> None:
        """Each listener the read's new copies, one failure never the others'."""
        for listener in list(self.copy_listeners):
            try:
                listener(now, list(fresh))
            except Exception as err:  # noqa: BLE001 - a listener never stops the read
                self.failed(err)

    def failed(self, err: BaseException) -> None:
        """Count a failure and say it; never raises."""
        self._minute.errors += 1
        with contextlib.suppress(Exception):
            self._failed(err)

    def _refresh(self, now: float) -> None:
        self._last_refresh = now
        watched = {address: phone for address, phone in dict(self._resolved()).items()
                   if isinstance(phone, str) and phone}
        for slot in [s for s in self._held if s[1] not in watched]:
            del self._held[slot]
        # A radio that dropped an address (nothing held for it) leaves a stamp
        # behind with no held copy, so the stamps are swept on their own.
        for slot in [s for s in self._stamps if s[1] not in watched]:
            del self._stamps[slot]
        # An address that left the watch leaves its phone's windows only when
        # no other address of that phone is still watched.
        for phone in set(self._watched.values()) - set(watched.values()):
            self.stage.forget(phone)
        self._watched = watched

    def _read(self, now: float) -> None:
        watched = self._watched
        done: set[str] = set()
        for scanner in list(self._scanners()):
            try:
                key = str(scanner.source)
            except Exception:  # noqa: BLE001 - a radio with no source is not read
                continue
            if key in done:
                continue
            done.add(key)
            if key not in self.names:
                self._name(key, getattr(scanner, "name", None))
            stats = self._minute.radio(self._labels[key])
            began = time.perf_counter_ns()
            stats["copies"] += self._read_radio(scanner, key, watched, now)
            stats["read_ns"].append(time.perf_counter_ns() - began)

    def _read_radio(self, scanner: Any, key: str, watched: dict[str, str], now: float) -> int:
        """One radio's new copies of the watched addresses; how many."""
        found = 0
        per_packet = getattr(scanner, "_previous_service_info", None)
        if not isinstance(per_packet, dict):
            per_packet = None
        held = self._held
        for address, phone in watched.items():
            try:
                if per_packet is not None:
                    adv = per_packet.get(address)
                else:
                    got = scanner.get_discovered_device_advertisement_data(address)
                    adv = got[1] if got else None
                slot = (key, address)
                if adv is None:
                    held.pop(slot, None)
                    continue
                before = held.get(slot)
                if before is adv:
                    continue
                held[slot] = adv
                stamp = (getattr(adv, "time", None) if per_packet is not None
                         else scanner.discovered_device_timestamps.get(address))
                rssi = getattr(adv, "rssi", None)
            except Exception as err:  # noqa: BLE001 - one radio's failure is its own
                self.failed(err)
                continue
            if not isinstance(stamp, (int, float)) or not isinstance(rssi, (int, float)):
                continue
            if stamp - now > self.tick_s:
                self.failed(ValueError("a copy's stamp is ahead of the clock"))
                continue
            last = self._stamps.get(slot)
            if last is not None and stamp <= last:
                continue
            self._stamps[slot] = stamp
            if before is None and now - stamp > PRIME_S:
                continue
            name = self.names.get(key, key)
            self.stage.add(name, phone, stamp, rssi, now)
            if self._fresh is not None:
                self._fresh.append((phone, name, stamp, rssi))
            found += 1
        self._minute.copies += found
        return found

    def _name(self, key: str, name: Any) -> None:
        name = name if isinstance(name, str) and name else "?"
        self.names[key] = name
        self._labels[key] = _unique(_short_name(name), set(self._labels.values()))

    # -- what it gives ------------------------------------------------------

    def readings(self, phone: str, now: float) -> dict[str, FastReading]:
        """Every radio's reading of the phone, by the radio's name: the
        stage's values (the tick's own at the tick's `now`), in Step B2-1's
        shape."""
        return {name: FastReading(v.max3, v.copies, v.age_s)
                for name, v in self.stage.radios(phone, now).items()}

    def phones_watched(self) -> int:
        return len(set(self._watched.values()))

    def take_minute(self) -> dict[str, Any]:
        """The minute's fields for `paddock_copies_minute`; a new minute starts."""
        minute, self._minute = self._minute, _Minute()
        for label in self._labels.values():
            minute.radio(label)
        per_radio = {label: {"copies": stats["copies"],
                             "read_us_p50": _us(percentile(stats["read_ns"], 50)),
                             "read_us_p99": _us(percentile(stats["read_ns"], 99))}
                     for label, stats in sorted(minute.radios.items())}
        return {"reads": minute.reads, "copies": minute.copies, "per_radio": per_radio,
                "read_us_p50": _us(percentile(minute.read_ns, 50)),
                "read_us_p99": _us(percentile(minute.read_ns, 99)),
                "loop_lag_ms_max": round(max(0.0, minute.lag_max_s) * 1000, 1),
                "errors": minute.errors, "phones_watched": self.phones_watched()}


def _short_name(name: Any) -> str:
    """A radio's name without the address Home Assistant appends to it."""
    from .lock_heartbeat import radio_name

    return radio_name(name)


def _unique(name: str, taken: set[str]) -> str:
    if name not in taken:
        return name
    n = 2
    while f"{name} #{n}" in taken:
        n += 1
    return f"{name} #{n}"
