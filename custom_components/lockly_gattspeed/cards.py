"""Which card -- Home Assistant device -- an entity sits on.

Each phone has a card of its own, and so has each GATTspeed Sidecar. Entity
ids never change when an entity moves to another card: Home Assistant keeps
an entity's id by its `unique_id`, whatever device it sits on, so automations
and dashboards that name entities keep working.
"""

from __future__ import annotations


def slug(text: str) -> str:
    """Home Assistant's object-id form of a name."""
    from homeassistant.util import slugify

    return slugify(text)
