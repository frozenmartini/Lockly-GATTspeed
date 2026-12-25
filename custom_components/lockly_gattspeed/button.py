"""Buttons: a GATTspeed Sidecar's Reboot, on the Sidecar's own card. Locks
have no buttons. A development install's Paddock may add its own (the
*Forget* buttons, the development overlay's) through the overlay's session;
this module only asks it."""

from __future__ import annotations

from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .paddock import add_dev_entities, is_paddock
from .sidecar import SidecarError
from .sidecar_card import SidecarCard, SidecarEntity, is_sidecar_entry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: object,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    if is_sidecar_entry(entry):
        # Each board's under its own row on the Sidecar card.
        for subentry_id, card in entry.runtime_data.cards.items():  # type: ignore[attr-defined]
            async_add_entities([SidecarReboot(card)], config_subentry_id=subentry_id)
    elif is_paddock(entry):
        # The development overlay's button, when its session read
        # `paddock_meters: on` at the Paddock's setup; nothing without it.
        add_dev_entities(entry, "async_add_buttons", "Development Paddock button not added",
                         async_add_entities)


class SidecarReboot(SidecarEntity, ButtonEntity):
    """Restart the board. The board refuses while it holds a lock, so a
    reboot never cuts a command or its confirm short; press again after."""

    _attr_device_class = ButtonDeviceClass.RESTART
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, card: SidecarCard) -> None:
        super().__init__(card, "reboot")

    @property
    def available(self) -> bool:
        return self._card.can("lockly_reboot")

    async def async_press(self) -> None:
        try:
            await self._card.async_reboot()
        except SidecarError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="sidecar_reboot_refused",
                translation_placeholders={"error": str(err)},
            ) from err
