"""Home or away, for each phone in the Lockly GATTspeed Paddock.

One entity per phone, on a device named after the phone, and named "Paddock":
"Alex iPhone" gives `device_tracker.alex_iphone_paddock` (owner,
2026-09-25). The suffix keeps it clear of the Companion app's own
`device_tracker.<phone>`.

The state is decided by `paddock.Listener`. This entity shows it, restores it
after a restart, and is written only when it changes or, while home, at most
once a minute with a fresh radio and signal. A phone not yet decided is
*unknown*, never `not_home` (code review 2026-09-25 #1).

A normal entity, not a diagnostic one (owner, 2026-09-25, code review #11):
Home Assistant's tracker base class files trackers under Diagnostic, which
hides them from generated dashboards and leaves them out of the HomeKit
bridge. This one is for every automation in the house.

**The automation types** (owner, 2026-12-10; `automation_feed.py`): a phone
that goes from away to home is handed over as "phone arrived", from home to
away as "phone left". Judged after the restore: a restart, or a phone first
decided after one, hands over nothing.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.device_tracker import BaseScannerEntity, SourceType
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .automation_feed import PHONE_ARRIVED, PHONE_LEFT, phone_record, send, tracker_entity_id
from .paddock import Listener, Phone, place

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: Any,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    listener: Listener = entry.runtime_data.listener
    for phone in listener.phones:
        # Tied to the phone's sub-entry, so Home Assistant removes the entity
        # and its device when the phone is deleted.
        async_add_entities([PhoneTracker(listener, phone)],
                           config_subentry_id=phone.subentry_id)


class PhoneTracker(BaseScannerEntity, RestoreEntity):
    """A phone the Paddock listens for."""

    _attr_has_entity_name = True
    _attr_translation_key = "paddock"
    _attr_should_poll = False
    _attr_source_type = SourceType.BLUETOOTH_LE
    _attr_entity_category = None

    def __init__(self, listener: Listener, phone: Phone) -> None:
        self._listener = listener
        self._phone = phone
        self._attr_unique_id = f"{phone.phone_id}-presence"
        self._was_home: bool | None = None
        """The state last shown, for telling a move between home and away."""
        place(self, phone)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state in ("home", "not_home"):
            self._listener.restore(self._phone, last.state == "home")
        else:
            self._listener.restore(self._phone, None)
        self._was_home = self._phone.home
        self.async_on_remove(
            self._listener.subscribe(self._phone, self._presence_written))

    def _presence_written(self) -> None:
        """The Paddock's word for this phone: shown, then a move between home
        and away handed to the automation types (a failure there stops
        nothing; it is said in Home Assistant's log)."""
        self.async_write_ha_state()
        was, now = self._was_home, self._phone.home
        self._was_home = now
        if was is None or now is None or was == now:
            return
        try:
            send(self.hass, phone_record(
                what=PHONE_ARRIVED if now else PHONE_LEFT, phone=self._phone.name,
                tracker_entity_id=tracker_entity_id(self.hass, self._phone.phone_id)))
        except Exception:  # noqa: BLE001 - the phone's state is shown whatever happens here
            _LOGGER.warning("%s: a phone's move was not handed to the automation types",
                            self._phone.name, exc_info=True)

    @property
    def is_connected(self) -> bool | None:
        """None while undecided, which Home Assistant shows as unknown.

        Shown as `not_home`, an undecided phone would be saved as away by a
        reload in that window, restored as a real away, and its next hearing
        would fire an arrival."""
        return self._phone.home

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return dict(self._phone.shown)
