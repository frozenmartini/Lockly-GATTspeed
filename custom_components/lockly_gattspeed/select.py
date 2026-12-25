"""Selects: the lock at a GATTspeed Sidecar's door, or its door contact.

On the Sidecar's own card: **Lock**. On a board that serves a lock it decides
which lock the board watches, which lock the radio line's Sidecar tier serves,
and which door the Paddock takes as this Sidecar's. One Sidecar, one lock.

On a board at a door with no lock the same dropdown chooses that door's
contact sensor instead, and the Paddock takes that door as this Sidecar's.
The list switches when the board says what it serves, at a connection.
"""

from __future__ import annotations


from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_DOOR_CONTACT
from .sidecar_card import (
    LockChoice,
    SidecarCard,
    SidecarEntity,
    door_choices,
    is_sidecar_entry,
    lock_choices,
)

NO_LOCK = "none"
"""The option for "nothing chosen", a lock or a door contact. Translated in
`strings.json`."""


async def async_setup_entry(
    hass: HomeAssistant,
    entry: object,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    if is_sidecar_entry(entry):
        # Each board's under its own row on the Sidecar card.
        for subentry_id, card in entry.runtime_data.cards.items():  # type: ignore[attr-defined]
            async_add_entities([SidecarLock(card)], config_subentry_id=subentry_id)


def labels(locks: list[LockChoice]) -> dict[str, LockChoice]:
    """Each lock under its name; two locks with one name get their address's
    last four digits added, so the list never holds the same option twice."""
    counts: dict[str, int] = {}
    for lock in locks:
        counts[lock.title] = counts.get(lock.title, 0) + 1
    out: dict[str, LockChoice] = {}
    for lock in locks:
        label = lock.title
        if counts[label] > 1:
            label = f"{label} ({lock.address.replace(':', '')[-4:]})"
        out[label] = lock
    return out


class SidecarLock(SidecarEntity, SelectEntity):
    """The lock at this board's door, or none; on a board that serves no
    lock, the door's contact sensor, or none."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, card: SidecarCard) -> None:
        super().__init__(card, "lock")

    def _chosen(self) -> LockChoice | None:
        chosen = self._card.chosen_locks()
        return chosen[0] if chosen else None

    _doors_now: dict[str, str] | None = None
    """The doors worked out once for the state write in progress (review
    2026-11-17 of Plan C: `options` and `current_option` each asked for
    them); None outside a write, where each ask works them out afresh."""

    def _doors(self) -> dict[str, str]:
        """`door_choices`, with a contact named `none` shown with its entity
        id beside it: the bare word is the option for nothing chosen (review
        2026-11-17 of Plan C)."""
        if self._doors_now is not None:
            return self._doors_now
        return {(f"{label} ({door})" if label == NO_LOCK else label): door
                for label, door in door_choices(self._card.hass, self._card.entry).items()}

    @callback
    def async_write_ha_state(self) -> None:
        if not self._card.serves_no_lock:
            super().async_write_ha_state()
            return
        self._doors_now = self._doors()
        try:
            super().async_write_ha_state()
        finally:
            self._doors_now = None

    @property
    def options(self) -> list[str]:
        if self._card.serves_no_lock:
            return [NO_LOCK, *self._doors()]
        return [NO_LOCK, *labels(lock_choices(self._card.hass))]

    @property
    def current_option(self) -> str:
        if self._card.serves_no_lock:
            saved = self._card.entry.options.get(CONF_DOOR_CONTACT)
            return next((label for label, door in self._doors().items()
                         if saved and door == saved), NO_LOCK)
        chosen = self._chosen()
        if chosen is None:
            return NO_LOCK
        for label, lock in labels(lock_choices(self._card.hass)).items():
            if lock.entry_id == chosen.entry_id:
                return label
        return NO_LOCK

    async def async_select_option(self, option: str) -> None:
        if self._card.serves_no_lock:
            await self._card.async_set_door(self._doors().get(option))
            return
        lock = labels(lock_choices(self._card.hass)).get(option)
        await self._card.async_set_lock(lock.entry_id if lock else None)
