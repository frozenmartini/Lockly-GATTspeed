"""The lock's name from the Lockly app: which name is shown, and how a new one is applied.

The name the app gives a lock ("Front Door") is saved in the entry as
`CONF_APP_NAME` at setup, at reauth and at every names sync (the Logbook page). It
feeds three places: the card's title, the lock's device and the Logbook device
(both through the link's name, which every entity's `DeviceInfo` reads).

Two rules keep a person's own naming:

- **The card.** Its title is ours while it is still one we set: empty, the
  Bluetooth name or model the setup wrote (`CONF_LOCK_NAME`), or the previous
  app name. Anything else is a rename by hand and is kept.
- **The devices.** Only `name` is written, never `name_by_user`, so a device
  the person renamed keeps the name they gave it.

Entity ids never change: Home Assistant fixes them at first registration.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo

from .const import (
    CONF_APP_NAME,
    CONF_LOCK_NAME,
    DOMAIN,
    dispatch_device_key,
    logbook_device_key,
)


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def shown_name(data: Mapping[str, Any], title: str) -> str:
    """The name the link and so both devices carry: the app's, else the
    Bluetooth name or model the setup saved, else the card's title."""
    return (_text(data.get(CONF_APP_NAME)) or _text(data.get(CONF_LOCK_NAME))
            or title)


def automatic_title(entry: Any) -> bool:
    """True while the card's title is one we set, so a new app name may replace it.

    The older reauth fixtures carry no title at all, hence `getattr`."""
    title = _text(getattr(entry, "title", ""))
    if not title:
        return True
    data = entry.data
    return title in (_text(data.get(CONF_LOCK_NAME)), _text(data.get(CONF_APP_NAME)))


async def async_apply_app_name(
    hass: HomeAssistant, entry: Any, app_name: str, *, source: str,
    logs: Callable[..., None],
) -> None:
    """Save a name the Lockly app gave the lock and show it, live.

    Nothing happens for an empty name (the app requires one; a saved name is
    kept) or when the name, the title, the link and the devices already match.
    The record says what happened and never carries the name.
    """
    app_name = _text(app_name)
    if not app_name:
        return
    stored = _text(entry.data.get(CONF_APP_NAME))
    ours = automatic_title(entry)  # against the old data: the old app name is ours
    title = app_name if ours else getattr(entry, "title", "")
    new_data = {**entry.data, CONF_APP_NAME: app_name}
    shown = shown_name(new_data, title)
    link = getattr(getattr(entry, "runtime_data", None), "link", None)
    devices = _devices_to_rename(hass, entry, shown)
    changed_data = stored != app_name
    changed_title = ours and getattr(entry, "title", "") != app_name
    changed_link = link is not None and getattr(link, "name", None) != shown
    if not (changed_data or changed_title or changed_link or devices):
        return
    if changed_data or changed_title:
        hass.config_entries.async_update_entry(entry, data=new_data, title=title)
    if link is not None:
        link.name = shown
    registry = dr.async_get(hass)
    for device_id, name in devices:
        registry.async_update_device(device_id, name=name)
    logs("lock_named", source=source,
         title=("changed" if changed_title else "kept" if not ours else "unchanged"),
         devices=len(devices))


def _devices_to_rename(hass: HomeAssistant, entry: Any, shown: str) -> list[tuple[str, str]]:
    """(device id, new name) for the lock's device and the Logbook device
    that exist and do not carry the name yet. A device not found is skipped
    (one not registered yet)."""
    address = entry.data.get(CONF_ADDRESS)
    if not address:
        return []
    registry = dr.async_get(hass)
    wanted = (
        ((DOMAIN, address), shown),
        ((DOMAIN, logbook_device_key(address)), f"{shown} Logbook"),
    )
    found: list[tuple[str, str]] = []
    for identifier, name in wanted:
        device = registry.async_get_device_by_identifier(identifier, entry.entry_id)
        if device is not None and getattr(device, "name", None) != name:
            found.append((device.id, name))
    return found


def linked_device_info(hass: Any, link: Any, entry_id: str, key: str, model: str) -> DeviceInfo:
    """A second device "via the lock", one card of its own: "<lock> <model>".

    The Logbook device is built here. `key` is
    the device's identifier; it is linked to the lock's device by its registry
    id (`via_device`, the identifier form, is deprecated in core 2026.9.3 and
    stops working in 2027.8). The id goes into the constructor: setting a
    device info like a dict is deprecated in 2026.12 and stops in 2027.12.
    If the lock's device is not in the registry yet the link is left out, which
    costs the "connected via" line and nothing else; ask again when the entity
    is added and it is there."""
    lock = None if hass is None else dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, link.address), entry_id)
    return DeviceInfo(
        identifiers={(DOMAIN, key)},
        manufacturer="Lockly",
        model=model,
        name=f"{link.name} {model}",
        **({"via_device_id": lock.id} if lock is not None else {}),
    )



def retire_dispatch_device(hass: Any, entry: Any, address: str) -> tuple[int, bool]:
    """Remove what is left of the lock's Dispatch device, which is no longer
    made: the entity registry rows of this entry whose unique id starts with
    `<address>_dispatch_` (the switches of every method, the development
    pair, any of a method retired earlier), then the device itself, only
    when no entity registry row points at it any more. Home Assistant
    removes every entity of a device that is removed, so a row still on it
    keeps it. Returns (rows removed, device removed)."""
    entities = er.async_get(hass)
    prefix = f"{address}_dispatch_"
    rows = [row for row in er.async_entries_for_config_entry(entities, entry.entry_id)
            if str(getattr(row, "unique_id", "")).startswith(prefix)]
    for row in rows:
        entities.async_remove(row.entity_id)
    devices = dr.async_get(hass)
    device = devices.async_get_device_by_identifier(
        (DOMAIN, dispatch_device_key(address)), entry.entry_id)
    if device is None:
        return len(rows), False
    if er.async_entries_for_device(entities, device.id, include_disabled_entities=True):
        return len(rows), False
    devices.async_remove_device(device.id)
    return len(rows), True


def retire_lock_events(hass: Any, address: str) -> bool:
    """Remove the registry row of the lock's event entity ("Lockly C events"),
    which is no longer made: left there it would show as unavailable for good.
    Returns whether there was one."""
    entities = er.async_get(hass)
    entity_id = entities.async_get_entity_id("event", DOMAIN, f"{address}_lock_events")
    if entity_id is None:
        return False
    entities.async_remove(entity_id)
    return True
