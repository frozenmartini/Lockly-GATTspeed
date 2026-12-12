"""How fast each radio connects to this lock -- the radio race's record.

**Owner, 2026-09-29:** the best radio *for GATTspeed* goes first, not the
one Home Assistant would: Home Assistant ranks radios by how loud they hear the
lock, and on the door this was written for the loudest radio (a sensor board,
median 2.56 s, one connect in ten over 22 s) was the slowest to connect through,
while a quieter proxy took 0.74 s and the GATTspeed Sidecar 0.47 s.

So every connect is written down here, per radio -- a Home Assistant scanner by
its source, a Sidecar as `sidecar:<MAC>` -- and the radio race
(`link_radio_line.py`, Step MS-3) ranks the radios that hear the lock over its
floor by this record, those with none after. With no radio known, or no way to
pin one, it is Home Assistant's choice, as before.

A radio is learned by being used: every try the race makes through it, and
Home Assistant's own choice.

Kept in Home Assistant's storage per lock, so a restart does not start from
nothing (owner). Plain numbers only: sources, seconds, when.
"""

from __future__ import annotations

import logging
import statistics
import time
from collections import deque
from typing import Any

KEEP = 20
"""Connects remembered per radio; the oldest drops off."""

MIN_CONNECTS = 3
"""A radio with fewer connects on record is not ranked."""

FAILED_S = 15.0
"""What a failed connect counts as, in seconds, when ranking: a radio that
fails one attempt in three is worse than one a few seconds slower."""

MAX_AGE_S = 30 * 86400.0
"""Connects older than this are forgotten: a board moved, a proxy replaced."""

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1


def storage_key(entry_id: str) -> str:
    return f"lockly_gattspeed.radio_record.{entry_id}"


class RadioRecord:
    """Per radio, the last `KEEP` connects: seconds, or None for a failure.
    Imports nothing from Home Assistant; `RadioRecordStore` saves it."""

    def __init__(self, on_change: Any = None) -> None:
        self._by: dict[str, deque[tuple[float, float | None]]] = {}
        self._on_change = on_change

    def add(self, source: str, seconds: float | None,
            now: float | None = None) -> None:
        """One connect through `source`: how long it took, or None if failed."""
        if not source:
            return
        stamp = time.time() if now is None else now
        rows = self._by.setdefault(source, deque(maxlen=KEEP))
        rows.append((stamp, None if seconds is None else round(float(seconds), 2)))
        if self._on_change is not None:
            self._on_change()

    def _fresh(self, source: str, now: float) -> list[float | None]:
        return [s for t, s in self._by.get(source, ()) if now - t <= MAX_AGE_S]

    def score(self, source: str, now: float | None = None) -> float | None:
        """Mean seconds, a failure counted as `FAILED_S`; None until known.

        The mean, not the median (owner, 2026-09-29): a median hides any
        failure rate under one half."""
        stamp = time.time() if now is None else now
        rows = self._fresh(source, stamp)
        if len(rows) < MIN_CONNECTS or all(s is None for s in rows):
            return None
        return round(statistics.fmean(FAILED_S if s is None else s for s in rows), 2)

    def summary(self, now: float | None = None) -> dict[str, dict[str, Any]]:
        """Per radio: connects kept, failures, score -- for logs."""
        stamp = time.time() if now is None else now
        out = {}
        for source in sorted(self._by):
            rows = self._fresh(source, stamp)
            if rows:
                out[source] = {"connects": len(rows),
                               "failed": sum(1 for s in rows if s is None),
                               "score_s": self.score(source, stamp)}
        return out

    def to_dict(self) -> dict[str, Any]:
        # `tested` was the retired Options radio page's; the key stays in the
        # file, empty, and a stored one is not read back.
        return {"radios": {source: [[t, s] for t, s in rows]
                           for source, rows in self._by.items()},
                "tested": {}}

    @classmethod
    def from_dict(cls, data: Any, on_change: Any = None) -> RadioRecord:
        record = cls(on_change)
        radios = data.get("radios") if isinstance(data, dict) else None
        if isinstance(radios, dict):
            for source, rows in radios.items():
                if not isinstance(source, str) or not isinstance(rows, list):
                    continue
                kept: deque[tuple[float, float | None]] = deque(maxlen=KEEP)
                for row in rows:
                    if (isinstance(row, list) and len(row) == 2
                            and isinstance(row[0], (int, float))
                            and (row[1] is None or isinstance(row[1], (int, float)))):
                        try:
                            kept.append((float(row[0]), row[1]))
                        except OverflowError:
                            # An int no float can hold. Home Assistant's Store
                            # never hands one over (orjson makes it a float or
                            # refuses the file); this is for any other caller.
                            continue
                if kept:
                    record._by[source] = kept
        return record


class RadioRecordStore:
    """One lock's record in Home Assistant's storage.

    A connect is saved a little after it rather than at once
    (`SAVE_DELAY_S`). `async_save` writes now, for the moment a delayed write
    would miss: an unload. Home Assistant flushes a delayed save at its own
    shutdown, never at an entry reload.
    """

    SAVE_DELAY_S = 30

    def __init__(self, hass: Any, entry_id: str) -> None:
        from homeassistant.helpers.storage import Store

        self._store = Store(hass, STORAGE_VERSION, storage_key(entry_id))
        self.record = RadioRecord(self._schedule)
        self._read_only = False
        """The file is there but would not read: never written this session."""

    @classmethod
    async def async_load(cls, hass: Any, entry_id: str) -> RadioRecordStore:
        """The lock's record from storage; a missing or unreadable file is an
        empty record, never a setup failure.

        Two kinds of unreadable. A file whose contents make no sense is
        replaced by a fresh record. A file Home Assistant's Store would not
        read at all -- an OS read error, a newer version's file, a failed
        migration, or valid JSON without its `version` and `data`; corrupt
        JSON it quarantines itself -- is left as it is: the fresh record works
        for this session but is never saved over it.
        """
        store = cls(hass, entry_id)
        try:
            data = await store._store.async_load()
        except Exception as err:  # noqa: BLE001 - never a setup failure
            store._read_only = True
            _LOGGER.warning("Radio record %s would not read (%s); it is kept "
                            "as it is and not written this session",
                            storage_key(entry_id), type(err).__name__)
            return store
        try:
            store.record = RadioRecord.from_dict(data or {}, store._schedule)
        except Exception:  # noqa: BLE001 - contents that make no sense: start fresh
            pass
        return store

    def _schedule(self) -> None:
        if self._read_only:
            return
        self._store.async_delay_save(self.record.to_dict, self.SAVE_DELAY_S)

    async def async_save(self) -> None:
        """Write the record now, and drop any delayed write still waiting."""
        if self._read_only:
            return
        await self._store.async_save(self.record.to_dict())

    async def async_remove(self) -> None:
        await self._store.async_remove()
