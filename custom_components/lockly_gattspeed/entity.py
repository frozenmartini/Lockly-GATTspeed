"""The base entity -- subscription, availability and device identity.

`_attr_should_poll = False` and an explicit subscription to the link, because
there is no coordinator to push updates. `LocklyLink.register_callback` is
what a `CoordinatorEntity` would give us, minus the advertisement clock that
makes a coordinator wrong for a device we hold a connection to.
"""

from __future__ import annotations

from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.core import callback

from .const import DOMAIN
from .link import LocklyLink


class LocklyEntity(Entity):
    """Anything that reads state from the held link."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, link: LocklyLink) -> None:
        self._link = link

    @property
    def device_info(self) -> DeviceInfo:
        """Built fresh each read so firmware and model fill in after the first
        status reply, rather than freezing whatever was known at construction."""
        status = self._link.status
        caps = self._link.caps
        return DeviceInfo(
            connections={(CONNECTION_BLUETOOTH, self._link.address)},
            identifiers={(DOMAIN, self._link.address)},
            manufacturer="Lockly",
            name=self._link.name,
            model=caps.model if caps else None,
            sw_version=status.firmware if status else None,
            hw_version=status.ble_version if status else None,
        )

    @property
    def available(self) -> bool:
        """Whether the lock can be commanded: `link.available`, true unless
        the link is being torn down. Disconnected is the resting state, and a
        press connects for itself, so a lock with no link up is not shown as
        unavailable. The choice is the link's to make, not each entity's.
        """
        return self._link.available

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._link.register_callback(self._handle_update))

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()
