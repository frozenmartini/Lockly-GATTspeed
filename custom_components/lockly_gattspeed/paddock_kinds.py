"""Which kind of config entry an entry is: the Paddock, a lock, or neither.

This integration makes three kinds of config entry: a lock, the house's one
Paddock, and a GATTspeed Sidecar's card. The Paddock and the cards carry a
`kind` in their data; a lock's entry carries none.

Moved here from `paddock.py` word for word (rework #89), so that the Paddock's
own smaller modules can ask without importing `paddock.py`, which imports them.
`paddock.py` still offers every name here, and the modules outside the Paddock
keep reading them from there.
"""

from __future__ import annotations

from typing import Any


CONF_KIND = "kind"
PADDOCK_KIND = "paddock"


def is_paddock(entry: Any) -> bool:
    """Whether a config entry is the Paddock rather than a lock."""
    return entry.data.get(CONF_KIND) == PADDOCK_KIND


def is_lock(entry: Any) -> bool:
    """Whether a config entry is a lock. Only the Paddock and the Sidecars'
    cards carry a kind; a lock's entry never has. A lock the person chose to
    ignore at discovery has an entry too, with nothing in it: not a lock."""
    return (entry.data.get(CONF_KIND) is None
            and getattr(entry, "source", None) != "ignore")
