"""Battery, the Radio line of the last lock or unlock command, the Logbook,
and "Last operator" (who last used the lock, for automations, `automation_feed.py`).

Who and how a command was done are the lock entity's `lock_log`, `user` and
`method`. The Radio sensor is one sentence per lock or unlock command we send,
written when the command ends -- which radio carried it, the command, and how
long until the lock answered (`command_radio.py`).

Battery is `None` -- not 0, and not the last good reading -- whenever byte 8
of the status reply is `0xF1`. That flag is checked *before* byte 7, because
when it is set the percent byte is not a reading at all and publishing it
would show a confident wrong number on a lock that cannot measure itself.

**There is deliberately no signal-strength entity here**, and adding one back
would be a regression. RSSI is measured from received packets, and a held GATT
link stops the lock advertising -- so for as long as the integration is working
normally there is nothing to measure, and the only number available is whatever
was last heard before the link came up. Home Assistant would render that frozen
value in a sensor card indistinguishable from a live one, on a device whose
signal is the first thing anyone suspects when the lock misbehaves.

Where RSSI *is* worth showing, it already is:

- **the config flow's confirm step** (`bluetooth_confirm`), which shows the
  signal Home Assistant hears the lock at, and through which radio, read live
  beside the advice on placing a proxy -- the one decision the number should
  drive;
- **the logs files and `diagnostics.py`**, where `link.rssi` is recorded with
  the radio that heard it and carries its own timestamp, so nothing has to
  pretend the reading is current.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    EntityCategory,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .activity import ActivityRecord, is_visible, last_visible, record_wording
from .automation_feed import DOOR_WHATS, NO_NAME, who_options
from .const import (
    AUTOMATION_STATE_SIGNAL,
    DOMAIN,
    LOCK_SETTINGS,
    LOGBOOK_SETTINGS,
    component_subentry_id,
    last_used_by_unique_id,
    logbook_device_key,
    logbook_unique_id,
)
from .entity import LocklyEntity
from .link import LocklyLink
from .lock_name import linked_device_info
from .logbook_eligibility import logbook_eligible
from .models import LocklyGattspeedConfigEntry
from .paddock import add_dev_entities, is_paddock


def _by_subentry(sensors: list) -> list[list]:
    """The feed sensors grouped by the phone's sub-entry, in order."""
    groups: dict[str, list] = {}
    for sensor in sensors:
        groups.setdefault(sensor.subentry_id, []).append(sensor)
    return list(groups.values())


@dataclass(frozen=True, kw_only=True)
class LocklySensorDescription(SensorEntityDescription):
    value: Callable[[LocklyLink], int | str | None]


SENSORS: tuple[LocklySensorDescription, ...] = (
    LocklySensorDescription(
        key="battery",
        translation_key="battery",
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        # Diagnostic: it describes the device rather than the thing the device
        # does, which is the bolt. Enabled is stated rather than left implied --
        # a battery reading nobody sees is the one they wanted on the day it
        # mattered, and `entity_registry_enabled_default` is exactly the kind of
        # default a later edit flips without noticing.
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=True,
        value=lambda link: (
            None if link.status is None else link.status.battery_percent
        ),
    ),
)

RADIO = LocklySensorDescription(
    key="radio",
    translation_key="radio",
    # No device_class and no state_class: a sentence, not a measurement. Its
    # radio is the one whose connection slot held the lock for the command
    # -- attributed from the slot tables, never from which scanner last heard
    # an advertisement (see `LocklyLink._attribute_radio`).
    entity_category=EntityCategory.DIAGNOSTIC,
    entity_registry_enabled_default=True,
    value=lambda link: (link.command_radio or {}).get("state"),
)

RADIO_FIELDS = ("radio", "command", "result", "seconds")
"""The Radio sensor's attributes (`command_radio.line`)."""


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LocklyGattspeedConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    if is_paddock(entry):
        # Each phone's Raw RSSI from each Sidecar's feed, off by default
        # (rework #26; the feed's other sensors are development meters).
        from .paddock_feed import feed_sensors

        for phone_sensors in _by_subentry(feed_sensors(entry, hass)):
            async_add_entities(phone_sensors, config_subentry_id=phone_sensors[0].subentry_id)
        # Then the development overlay's meters, when its session read
        # `paddock_meters: on` at the Paddock's setup; nothing without it.
        add_dev_entities(entry, "async_add_sensors", "Development Paddock meters not added",
                         async_add_entities)
        return
    link = entry.runtime_data.link
    # The Logbook sensor only for a lock that has a Logbook (a configured door
    # contact, Apple Home use, push heard or its advert record heard:
    # `logbook_eligibility.py`); for one that gains it later it is
    # created then, by the slot.
    slot = LogbookSlot(hass, link, entry, async_add_entities)
    lock_sub = component_subentry_id(entry, LOCK_SETTINGS)
    # Two adds, one per subentry: the lock's sensors first, so the lock's
    # device exists when the Logbook device links to it; then the Logbook
    # sensor, by the slot, onto the Logbook subentry.
    async_add_entities([*(LocklySensor(link, d) for d in SENSORS), LocklyRadioSensor(link),
                        LocklyLastUsedBy(link, entry.entry_id)], config_subentry_id=lock_sub)
    entry.async_on_unload(slot.close)
    entry.async_on_unload(link.eligibility.subscribe(slot.reconcile))
    slot.reconcile()    # after subscribing: it may have changed before there was anyone to tell
    # Then the development overlay's sensors on the lock's device, when the
    # install marker asks for them; nothing on any other install. Found at
    # the call: the package imports nothing of this platform.
    from . import _async_dev_lock_sensors  # noqa: PLC0415

    if extra := await _async_dev_lock_sensors(hass, entry, link):
        async_add_entities(extra, config_subentry_id=lock_sub)


class LocklySensor(LocklyEntity, SensorEntity):
    entity_description: LocklySensorDescription

    def __init__(self, link: LocklyLink, description: LocklySensorDescription) -> None:
        super().__init__(link)
        self.entity_description = description
        self._attr_unique_id = f"{link.address}_{description.key}"

    @property
    def native_value(self) -> int | str | None:
        return self.entity_description.value(self._link)


class LocklyRadioSensor(LocklySensor, RestoreEntity):
    """The last lock or unlock command we sent: `Proxy by the door · Unlock ·
    0.3 s` (rework #38). The link writes the line when a command ends
    (`link_command_radio.py`).

    **Always available**: a line about a command that could not connect has
    to show while the link is down, which is exactly when the base entity
    would hide it. **Restores its last line** after a restart and shows it
    until the first command of the run."""

    def __init__(self, link: LocklyLink) -> None:
        super().__init__(link, RADIO)
        self._restored: dict[str, Any] | None = None

    @property
    def available(self) -> bool:
        return True

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state not in (None, STATE_UNKNOWN, STATE_UNAVAILABLE):
            attributes = getattr(last, "attributes", None) or {}
            self._restored = {"state": last.state,
                              **{k: attributes.get(k) for k in RADIO_FIELDS}}

    def _line(self) -> dict[str, Any] | None:
        return self._link.command_radio or self._restored

    @property
    def native_value(self) -> str | None:
        line = self._line()
        return None if line is None else line.get("state")

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        line = self._line()
        return None if line is None else {k: line.get(k) for k in RADIO_FIELDS}


LAST_USED_BY_FIELDS = ("action", "method", "people", "former_names")
"""The "Last operator" sensor's attributes. `former_names` are the names the
slot showed before (rework #108), which the *Lockly last operator* condition still
matches."""


class LocklyLastUsedBy(LocklyEntity, SensorEntity, RestoreEntity):
    """Who last locked or unlocked this lock, as the automation event named
    them: a name, initials for several, or "No name" (owner, 2026-12-10;
    `automation_feed.py`). Shown as "Last operator" since 0.7.0, "Last used
    by" before; the unique id keeps the old word. Its list of names is what
    fills the *Who* choice of "Lockly Dispatch Automation" and "Lockly last
    operator" by itself.

    - **The list** (`options`), made again at every write: "No name", the
      lock's stored people, on a lock that names by credential the labels of
      its PINs, fingerprints, eBadges and cards, every other name seen since
      the start, and the name restored.
    - **The hardware auto-lock and the Home Assistant auto-lock** show as
      "No name": neither is a person, and the `method` attribute already
      says which.
    - **Diagnostic, enabled by default** (owner, 2026-12-21: not on the
      lock's card). Home Assistant leaves a diagnostic entity out of a device
      or area pick, so the trigger and the condition ask for it
      (`primary_entities_only: false`, in their forms and their code). A
      person who hides or disables it still takes it out of such a pick.
    - **Always available**: it tells the past, which a link that is down
      does not change. **Restored** after a restart."""

    _attr_translation_key = "last_used_by"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.ENUM

    def __init__(self, link: LocklyLink, entry_id: str) -> None:
        super().__init__(link)
        self._entry_id = entry_id
        self._attr_unique_id = last_used_by_unique_id(link.address)
        self._value: str | None = None
        self._attrs: dict[str, Any] | None = None
        self._seen: list[str] = []
        """Every name a record brought since the start, oldest first."""
        self._restored: str | None = None
        self._attr_options = who_options()

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self) -> str | None:
        return self._value

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        return self._attrs

    def _make_options(self) -> None:
        credentials = self._link.credential_names
        labels = credentials.labels() if credentials is not None else ()
        self._attr_options = who_options(
            self._link.user_names.values(), labels, self._seen,
            () if self._restored is None else (self._restored,))

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state not in (None, STATE_UNKNOWN, STATE_UNAVAILABLE):
            attributes = getattr(last, "attributes", None) or {}
            self._value = self._restored = last.state
            self._attrs = {k: attributes.get(k) for k in LAST_USED_BY_FIELDS}
        self._make_options()
        self.async_on_remove(async_dispatcher_connect(
            self.hass, AUTOMATION_STATE_SIGNAL, self._on_record))

    @callback
    def _on_record(self, record: dict[str, Any]) -> None:
        """A lock or unlock of this lock was handed to the automation editor's parts."""
        if record.get("what") not in DOOR_WHATS or record.get("entry_id") != self._entry_id:
            return
        # Trimmed as the list's names are (`who_options`): a name with a
        # space at its end would otherwise be a state outside the list.
        user = str(record.get("user") or "").strip()
        if user and user not in self._seen:
            self._seen.append(user)
        self._value = user or NO_NAME
        self._attrs = {"action": record.get("action"), "method": record.get("method"),
                       "people": list(record.get("people") or ()),
                       "former_names": list(record.get("former_names") or ())}
        self._make_options()
        self.async_write_ha_state()

    @callback
    def _handle_update(self) -> None:
        """The link's word (a name sync among it): the list is made again."""
        self._make_options()
        super()._handle_update()


LOGBOOK_STATE = "active"
"""The Logbook entity's value, and it never changes (owner, 2026-09-23).

Everything about a record is in the attributes. A value that never changes
makes no Logbook line of its own, and -- unlike a sensor with a unit, which
Home Assistant leaves out of every Logbook query -- the entity stays visible
to the Logbook *card*, which resolves a device to its entities and asks only
for those (frontend `hui-logbook-card.ts`). The first version had a record
number and a unit: its device page worked and the card showed nothing.

A Core restart adds no line: the recorder starts each run with no previous
state to compare with (core 2026.9.3), and the Logbook skips a change with
no previous state. A reload of the entry can add one "changed to active"."""


class LogbookSlot:
    """Where the lock's Logbook sensor is created, once, whenever the lock
    gains a Logbook (Q-C, owner 2026-10-12).

    Apple Home use normally arrives after the platforms are set up -- the
    HomeKit trigger starts after they are forwarded, and a lock's own
    advertisement can turn it on at any time -- and the Lock gear can configure
    a door contact live. So the add-entities callback is kept, as the Paddock's
    phone switches keep theirs, and the sensor is added the moment the lock
    becomes eligible: at most once per setup, never by friendly name. Losing
    the Logbook later does not remove it: the sensor turns unavailable and
    keeps its registry row (`LocklyLogbook.available`).

    **A lock that has lost its Logbook before a reload** is still given the
    sensor at setup, unavailable, when the registry already holds its unique
    ID (Step R, R2, 2026-10-14): Home Assistant then never shows it as
    "no longer provided" with a Delete button, and its identity is kept. A lock
    that never had one gets nothing.

    **Nothing is added once the entry starts to unload.** Home Assistant has
    reset the platform by then, and a sensor handed to it would never be
    removed. The entry's state is the test: it is `SETUP_IN_PROGRESS` while
    the platforms are set up and `LOADED` after, and `UNLOAD_IN_PROGRESS`
    from before `async_unload_entry` runs until the entry's own unload
    callbacks have run (core 2026.9.3).
    """

    def __init__(self, hass: HomeAssistant, link: LocklyLink,
                 entry: LocklyGattspeedConfigEntry,
                 add: AddConfigEntryEntitiesCallback) -> None:
        self._hass = hass
        self._link = link
        self._entry = entry
        self._add = add
        self._added = False
        self._closed = False

    def _may_add(self) -> bool:
        """Only while the entry is being set up or is loaded."""
        return not self._closed and self._entry.state in (
            ConfigEntryState.SETUP_IN_PROGRESS, ConfigEntryState.LOADED)

    def _registered(self) -> bool:
        """Whether the registry already holds this lock's Logbook sensor."""
        return er.async_get(self._hass).async_get_entity_id(
            "sensor", DOMAIN, logbook_unique_id(self._link.address)) is not None

    def first(self) -> list[LocklyLogbook]:
        """The sensor to add now, in its own add (`reconcile`), or none."""
        if self._added or not self._may_add():
            return []
        if not (logbook_eligible(self._link) or self._registered()):
            return []
        self._added = True
        return [LocklyLogbook(self._link, self._entry.entry_id)]

    @callback
    def reconcile(self, *_: Any) -> None:
        """Add the sensor now, if the lock has a Logbook and none was added,
        to the lock's Logbook subentry, looked up now: the user may have
        deleted it while the lock was loaded. With none the add is skipped
        (Home Assistant would refuse it in its own task, where this `try`
        never sees it) and the slot stops for this setup; the lock's next
        setup brings the subentry back."""
        if not (entities := self.first()):
            return
        subentry_id = component_subentry_id(self._entry, LOGBOOK_SETTINGS)
        if subentry_id is None:
            self._closed = True
            self._link.logs("logbook_slot_failed", error="no_subentry")
            return
        try:
            self._add(entities, config_subentry_id=subentry_id)
        except Exception as err:  # noqa: BLE001 - the add must not break the link's own flow
            self._closed = True
            self._link.logs("logbook_slot_failed", error=type(err).__name__)

    @callback
    def close(self) -> None:
        """The entry unloads: ignore anything told after this."""
        self._closed = True


class LocklyLogbook(LocklyEntity, SensorEntity):
    """The lock's log, on a device of its own (owner, 2026-09-23).

    **Why a second device.** A device page's Activity panel shows the lines
    for its own entities and its own `device_id`. On the lock's device the
    bolt's state changes sit among the log lines, and removing entities
    cannot fix that while the lock entity is there. The bus event names this
    entity and this device and nothing of the lock's, so each line shows
    once here, once in Home Assistant's Logbook, and not on the lock's card.

    **Why a fixed value.** See `LOGBOOK_STATE`. The record is written as
    attributes once per new record -- never per page, so an unlock found in
    the same read as the door opening still fires -- and a plain state
    trigger (no `to:`) fires on an attribute change, which is all an
    automation needs ("announce who came home"). The attributes are fixed at
    the record: a later name sync does not rewrite them, because that would
    fire the trigger again. The attributes are written only for the newest
    change when the record is told (`last_visible(link.activity)`): a late
    record of an older change leaves them as they are, and a change written
    from its push keeps the push's attributes, with no `event_id`, after its
    record fills it (rework #50, LC-38 (b) and (c)).

    **Available while the lock has a Logbook.** The link dropping says nothing
    about the log, and unavailable-then-back would be two state changes an
    announcement reads as arrivals. What does make it unavailable is the lock
    losing its Logbook (no door contact configured and no Apple Home use,
    owner 2026-10-12, Q-C): it keeps its identity, settings and history, takes
    no records while unavailable, and on recovery shows future records only.

    **Hidden types never reach it** (`activity.HIDDEN_TYPES`): the
    attributes stay at the last record a person may see.
    """

    _attr_name = None
    _attr_translation_key = "logbook"

    def __init__(self, link: LocklyLink, entry_id: str) -> None:
        super().__init__(link)
        self._entry_id = entry_id
        self._attr_unique_id = logbook_unique_id(link.address)
        self._record: dict | None = None
        self._act: ActivityRecord | None = None
        self._named: str | None = None
        """The name heard for the row `_record` was worded with (Step N2)."""

    @property
    def device_info(self) -> DeviceInfo:
        # Linked to the lock by its registry id (`lock_name.linked_device_info`).
        # The lock's device exists by now -- the Battery sensor in the
        # platform's first `async_add_entities` call, made before this
        # entity's, registers it, and adds without an update run in order.
        return linked_device_info(getattr(self, "hass", None), self._link, self._entry_id,
                                  logbook_device_key(self._link.address), "Logbook")

    @property
    def available(self) -> bool:
        return logbook_eligible(self._link)

    @property
    def native_value(self) -> str:
        return LOGBOOK_STATE

    @property
    def extra_state_attributes(self) -> dict | None:
        return self._record

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._link.add_activity_listener(self._on_record))
        self.async_on_remove(self._link.eligibility.subscribe(self._on_eligibility))

    @callback
    def _on_eligibility(self, eligible: bool) -> None:
        """The lock gained or lost its Logbook: available or not, the record
        left as it was."""
        self.async_write_ha_state()

    @callback
    def _on_record(self, act: ActivityRecord) -> None:
        if not is_visible(act) or not logbook_eligible(self._link):
            return
        if last_visible(self._link.activity) is not act:
            # A late record of an older change (rework #50, LC-38 (c)).
            return
        self._act = act
        self._worded(act)
        self.async_write_ha_state()

    def _worded(self, act: ActivityRecord) -> None:
        ours = self._link.sent_by_us(act)
        presser = self._link.pressed_by(act.event_id)
        named = self._link.row_name(act.event_id)
        self._record = {
            "event_id": act.event_id,
            **record_wording(act, self._link.user_names, ours=ours, presser=presser,
                             heard_name=named,
                             credentials=self._link.credential_names),
            "when": act.when_utc,
        }
        self._named = named

    @callback
    def _handle_update(self) -> None:
        """A thumbturn, Home Key or touchscreen-lock row named later from the phone
        the door's Sidecar heard (Step W5): the record is reworded only if it is still the
        one shown -- the name is looked up by its own `event_id`, so a newer
        record in between keeps its own wording."""
        act = self._act
        if (act is not None and self._record is not None
                and self._record.get("event_id") == act.event_id
                and self._link.row_name(act.event_id) != self._named):
            self._worded(act)
        super()._handle_update()
