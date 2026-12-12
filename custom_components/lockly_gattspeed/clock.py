"""Home Assistant's own time, in one place (rework #65, 2026-12-04).

The lock's clock is whatever local time our `0x1E` last wrote into it, and we
write Home Assistant's. So the lock's stamps are read in Home Assistant's zone,
every `0x1E` carries Home Assistant's local time (not the process's), and at
each daylight saving change the lock is given the new hour.

Imports nothing from Home Assistant: `hass` is only read for
`hass.config.time_zone`, so the tests' stand-in works as it is.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_SEARCH_DAYS = 400
"""How far ahead a daylight saving change is looked for: a yearly cycle and
some. A zone with none in that time has none (or a rules change that needs a
restart anyway)."""


def home_zone(hass: Any) -> tzinfo:
    """Home Assistant's configured zone; the system's if it has none usable."""
    name = getattr(getattr(hass, "config", None), "time_zone", None)
    try:
        return ZoneInfo(name)
    except (AttributeError, TypeError, ValueError, ZoneInfoNotFoundError):
        local = datetime.now().astimezone().tzinfo
        return local if local is not None else timezone.utc


def home_now(hass: Any) -> datetime:
    """Now, aware, in Home Assistant's zone."""
    return datetime.now(home_zone(hass))


def _offset(zone: tzinfo, at: datetime) -> timedelta | None:
    return at.astimezone(zone).utcoffset()


def next_offset_change(zone: tzinfo, after: datetime) -> datetime | None:
    """The next instant after `after` at which `zone`'s UTC offset changes.

    Returned in UTC, **the first second of the new offset** (2:00 AM PST that
    becomes 3:00 AM PDT is 10:00:00Z, not 09:59:59Z): a timer at the last
    second of the old offset would send the old hour. None when the zone
    has no change within `_SEARCH_DAYS`. Daily steps, then halving to the
    second.
    """
    start = after.astimezone(timezone.utc).replace(microsecond=0)
    before = _offset(zone, start)
    low = start
    for _ in range(_SEARCH_DAYS):
        high = low + timedelta(days=1)
        if _offset(zone, high) != before:
            break
        low = high
    else:
        return None
    # `low` has the old offset and `high` the new one: halve to one second.
    while (high - low) > timedelta(seconds=1):
        mid = low + (high - low) // 2
        mid = mid.replace(microsecond=0)
        if _offset(zone, mid) == before:
            low = mid
        else:
            high = mid
    return high
