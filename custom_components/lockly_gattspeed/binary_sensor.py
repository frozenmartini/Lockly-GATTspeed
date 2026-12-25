"""Link state.

The link sensor is the one entity here that must stay **available while the
link is down**, which is the opposite of every other entity in this
integration. Inheriting the base `available` would make it report
`unavailable` at exactly the moment its answer is `off` -- a connectivity
sensor that disappears when connectivity is lost says nothing at all.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import LOCK_SETTINGS, component_subentry_id
from .entity import LocklyEntity
from .link import LocklyLink
from .models import LocklyGattspeedConfigEntry


@dataclass(frozen=True, kw_only=True)
class LocklyBinaryDescription(BinarySensorEntityDescription):
    value: Callable[[LocklyLink], bool | None]
    available_when_down: bool = False


BINARY_SENSORS: tuple[LocklyBinaryDescription, ...] = (
    LocklyBinaryDescription(
        key="link",
        translation_key="link",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda link: link.connected,
        available_when_down=True,
    ),
)
# There is no `secured` entity (bolt thrown AND door closed) on purpose: it
# would claim more than the lock reliably says, and its every flip was a
# Logbook line. An automation can combine the lock and the contact itself.


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LocklyGattspeedConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    link = entry.runtime_data.link
    async_add_entities((LocklyBinarySensor(link, d) for d in BINARY_SENSORS),
                       config_subentry_id=component_subentry_id(entry, LOCK_SETTINGS))


class LocklyBinarySensor(LocklyEntity, BinarySensorEntity):
    entity_description: LocklyBinaryDescription

    def __init__(self, link: LocklyLink, description: LocklyBinaryDescription) -> None:
        super().__init__(link)
        self.entity_description = description
        self._attr_unique_id = f"{link.address}_{description.key}"

    @property
    def available(self) -> bool:
        if self.entity_description.available_when_down:
            return True
        return super().available

    @property
    def is_on(self) -> bool | None:
        return self.entity_description.value(self._link)
