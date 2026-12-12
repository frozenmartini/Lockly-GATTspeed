"""Events, for automations and notifications.

- **The Paddock's phone cards:** each phone's *Auto Unlock connect press* and
  *Auto Unlock press* (owner, 2026-10-03). Only with a Sidecar door to hear
  the phones at; see `paddock_arrival_presses`. Since Step G the Paddock's
  controller (`paddock_auto_unlock`) adds and removes them: one pair per
  phone while a door board is admitted for Auto Unlock, none otherwise; this
  platform only hands it the way to add them.
- **A lock's device:** "Lockly C events" (owner, 2026-12-10; the automation
  types, `automation_feed.py`), one event per lock or unlock handed to the
  automation types, read with Home Assistant's own "Event received"
  trigger: "Unlocked by PIN pad", "Locked by hand", ... Its
  attributes say who (`person`, `people`) and how (`method`, `action`).
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .automation_feed import DOOR_WHATS, event_type, event_types
from .const import AUTOMATION_STATE_SIGNAL
from .entity import LocklyEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: object,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    link = getattr(entry.runtime_data, "link", None)
    if link is not None:
        # A lock entry: its "Lockly C events".
        async_add_entities([LocklyLockEvents(link, entry.entry_id)])
        return
    controller = getattr(entry.runtime_data, "auto_unlock", None)
    if controller is not None:
        controller.attach_platform("event", async_add_entities)


class LocklyLockEvents(LocklyEntity, EventEntity):
    """One event per lock or unlock of this lock that fired its automation
    event and moved the bolt. Always available: it tells what happened, which
    a link that is down does not change."""

    _attr_translation_key = "lock_events"

    def __init__(self, link: Any, entry_id: str) -> None:
        super().__init__(link)
        self._entry_id = entry_id
        self._attr_unique_id = f"{link.address}_lock_events"
        self._attr_event_types = event_types()

    @property
    def available(self) -> bool:
        return True

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(
            self.hass, AUTOMATION_STATE_SIGNAL, self._on_record))

    @callback
    def _on_record(self, record: dict[str, Any]) -> None:
        if record.get("what") not in DOOR_WHATS or record.get("entry_id") != self._entry_id:
            return
        kind = event_type(record)
        if kind is None:
            # An action and a How that should not meet: left off, never raised.
            return
        self._trigger_event(kind, {"person": record.get("user"),
                                   "people": list(record.get("people") or ()),
                                   "method": record.get("method"),
                                   "action": record.get("action")})
        self.async_write_ha_state()
