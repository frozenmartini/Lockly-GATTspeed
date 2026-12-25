"""The number platform: no number of its own.

It is here for the development overlay's numbers: on the lock's device (the
lead adjustment, owner 2026-10-24), asked for through the package's hook
`async_lock_numbers`, and on the Paddock's (the press numbers, Step AP),
through its session's `async_add_numbers`. On every install without the
overlay it adds nothing.
"""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import LOCK_SETTINGS, component_subentry_id
from .models import LocklyGattspeedConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LocklyGattspeedConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    link = getattr(entry.runtime_data, "link", None)
    if link is not None:
        # Found at the call: the package imports nothing of this platform.
        from . import _async_dev_lock_numbers  # noqa: PLC0415

        if extra := await _async_dev_lock_numbers(hass, entry, link):
            async_add_entities(extra, config_subentry_id=component_subentry_id(
                entry, LOCK_SETTINGS))
    else:
        # Found at the call, as the lock's hook is: a Paddock's numbers.
        from .paddock import add_dev_entities, is_paddock  # noqa: PLC0415

        if is_paddock(entry):
            # The development overlay's numbers, when its session read
            # `paddock_meters: on` at the Paddock's setup; nothing without it.
            add_dev_entities(entry, "async_add_numbers", "Development Paddock numbers not added",
                             async_add_entities)
