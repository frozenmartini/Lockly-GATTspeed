"""The Paddock's own per-phone signal sensors, from the GATTspeed Sidecar's
feed (owner, 2026-10-01).

Until 2026-10-01 each phone's raw signal and 3 s max came from
`ble_rssi` sensors in the board's own YAML, one block and one secret per
phone -- a reflash to add or remove one. The board matches the phones it is
sent at runtime and reports each one's readings (`lockly_rssi`), so these
entities come from the feed, under the phone's own sub-entry, and come and go
with the phone.

**For users, Raw RSSI only** (rework #26, owner 2026-11-17: "Ship raw only.
Disable by default. The rest dev overlay."): `sensor.<user>_<sidecar>_rssi_raw`,
"<User> <Sidecar> Raw RSSI", the newest raw advert in each of the board's
replies (firmware 2026.11.13.1 on), with the card's sensors (no entity
category), off by default. No rule or gate reads it.

Max RSSI (`_rssi_max_3s`), RSSI (`_rssi_median_1s`, the board's 2 s median)
and Adverts (`_adverts`, the board's running count) are development meters
since rework #26: the overlay
makes them, on the base below, with the same unique ids, when the install
marker says `paddock_meters: on`. Without it their registry rows are removed
at the Paddock's setup (`DEV_FEED_ENDINGS`). Every feed sensor is created off
by default; one an install already has keeps its setting. The Report Log
reads the feed's records, not these entities.

(An earlier Raw RSSI under the same unique id was removed on 2026-10-24,
MS-3: firmware 2026.10.23.1 stopped sending the last advert's `rssi`. An
install that still has its registry row gets this one with that row's
setting.)
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (SensorDeviceClass, SensorEntity,
                                             SensorStateClass)
from homeassistant.const import SIGNAL_STRENGTH_DECIBELS_MILLIWATT
from homeassistant.core import callback

from .cards import slug
from .const import DOMAIN
from .paddock import Phone, place
from .paddock_board_feed import BOARD_FEEDS, BoardFeed


DEV_FEED_KINDS = ("rssi_max_3s", "rssi_median_1s", "adverts")
"""The feed sensors that are development meters (rework #26): made by the
overlay with the meters on."""

DEV_FEED_ENDINGS = tuple(f"-{kind.replace('_', '-')}" for kind in DEV_FEED_KINDS)
"""Their unique ids' endings: their registry rows are removed at the
Paddock's setup with the meters off (`paddock._remove_dev_feed_meters`)."""


def feed_sensors(entry: Any, hass: Any = None) -> list[SensorEntity]:
    """The public feed sensors: one Raw RSSI per phone per Sidecar feed known
    at setup."""
    return feed_sensors_of(entry, hass, (SidecarRaw,))


def feed_sensors_of(entry: Any, hass: Any, kinds: tuple[type, ...]) -> list[SensorEntity]:
    """One of each class in `kinds` per phone per Sidecar feed known at
    setup, in that order per phone (the overlay's meters use it too). Those
    made before the owner's names (2026-10-01) are renamed first, once."""
    listener = entry.runtime_data.listener
    out: list[SensorEntity] = []
    for source, feed in sorted(BOARD_FEEDS.items()):
        for phone in listener.phones:
            out += [kind(feed, source, phone) for kind in kinds]
    _rename_earlier(hass, out, getattr(entry.runtime_data, "logs", None))
    return out


def _rename_earlier(hass: Any, sensors: list[SensorEntity], logs: Any) -> None:
    """The three sensors made at the 2026-10-01 load had other unique ids
    (`...-sidecar-signal`) and ids (`sensor.<user>_<sidecar>_signal`). Moved to
    the new ones in the registry, so they keep their history; once, as the
    old unique id is gone after. A new id already taken leaves the old id."""
    from homeassistant.helpers import entity_registry as er

    registry = er.async_get(hass)
    for sensor in sensors:
        old_entity_id = next(
            (eid for uid in sensor.earlier_unique_ids
             if (eid := registry.async_get_entity_id("sensor", DOMAIN, uid)) is not None), None)
        if old_entity_id is None or registry.async_get_entity_id(
                "sensor", DOMAIN, sensor._attr_unique_id) is not None:
            continue
        new_entity_id = (sensor.entity_id if not registry.async_is_registered(sensor.entity_id)
                         else old_entity_id)
        try:
            registry.async_update_entity(old_entity_id, new_unique_id=sensor._attr_unique_id,
                                         new_entity_id=new_entity_id)
        except ValueError as err:
            if logs is not None:
                logs("feed_sensor_rename_failed", kind=sensor.kind, error=str(err)[:120])
            continue
        if logs is not None:
            logs("feed_sensor_renamed", kind=sensor.kind, entity_id=new_entity_id,
                 was=old_entity_id)


class _FeedSensor(SensorEntity):
    """A phone's reading from one board's feed. Off by default when new
    (rework #26): one an install already has keeps its setting."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_entity_registry_enabled_default = False
    _attr_device_class = SensorDeviceClass.SIGNAL_STRENGTH
    _attr_native_unit_of_measurement = SIGNAL_STRENGTH_DECIBELS_MILLIWATT
    _attr_state_class = SensorStateClass.MEASUREMENT
    kind = ""
    key = ""
    earlier: tuple[str, ...] = ()
    """Kinds this sensor had before (2026-10-01), newest first, for the one
    rename."""
    keeps_last = True
    """False: unavailable while the board sends no value (owner, 2026-10-02)."""

    def __init__(self, feed: BoardFeed, source: str, phone: Phone) -> None:
        self._feed = feed
        self._phone_id = phone.phone_id
        self.subentry_id = phone.subentry_id
        self._attr_translation_key = self.kind
        # "<User> <Sidecar> Max RSSI": the phone's card gives the user, the
        # Sidecar tells two boards' sensors apart (owner, 2026-10-01).
        self._attr_translation_placeholders = {"board": feed.name}
        board = source.replace(':', '').lower()
        self._attr_unique_id = f"{phone.phone_id}-{board}-{self.kind.replace('_', '-')}"
        self.earlier_unique_ids = [f"{phone.phone_id}-{board}-{kind.replace('_', '-')}"
                                   for kind in self.earlier]
        place(self, phone)
        # `<user>_<sidecar>_<kind>` (owner, 2026-10-01):
        # the Sidecar's name keeps two boards' sensors for one phone apart.
        self.entity_id = f"sensor.{slug(phone.name)}_{slug(feed.name)}_{self.kind}"
        self._attr_extra_state_attributes = {"board": feed.name}

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()

        @callback
        def _heard(phone_id: str, reading: dict[str, Any]) -> None:
            # An expiry carries only the keys that went unknown.
            if phone_id == self._phone_id and self.key in reading:
                self.async_write_ha_state()

        self.async_on_remove(self._feed.listen(_heard))

    @property
    def available(self) -> bool:
        return self.keeps_last or self.native_value is not None

    @property
    def native_value(self) -> int | None:
        reading = self._feed.readings.get(self._phone_id)
        value = None if reading is None else reading.get(self.key)
        return value if isinstance(value, (int, float)) else None


class SidecarRaw(_FeedSensor):
    """Raw RSSI: the newest raw advert of the phone in the board's last
    reply that carried one (rework #26, the reply's `raw`, firmware
    2026.11.13.1 on). Written at every such reply, about twice a second at
    most, not rate-capped. Keeps no last value: unavailable 4 s after the
    last one (`FEED_UNKNOWN_S`), and on a board that sends no `raw`."""
    kind = "rssi_raw"
    key = "raw"
    keeps_last = False
