"""The Paddock's press events, for automations and notifications.

Each phone's card has *Auto Unlock connect press* and *Auto Unlock press*
(owner, 2026-10-03). Only with a Sidecar door to hear the phones at; see
`paddock_arrival_presses`. Since Step G the Paddock's controller
(`paddock_auto_unlock`) adds and removes them: one pair per phone while a door
board is admitted for Auto Unlock, none otherwise; this platform only hands it
the way to add them.
"""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback


async def async_setup_entry(
    hass: HomeAssistant,
    entry: object,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    controller = getattr(entry.runtime_data, "auto_unlock", None)
    if controller is not None:
        controller.attach_platform("event", async_add_entities)
