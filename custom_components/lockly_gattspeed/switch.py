"""The lock's switches: the Report Log.

The Report Log is the one switch on the lock's own card. The connection
manager owns the link and lets go by itself (connection policy § 1, § 2), so
there is no standing choice to make. No hold switch exists, and nothing
restores the saved state of one an earlier version left.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_REPORT_EPISODE, LOCK_SETTINGS, component_subentry_id
from .entity import LocklyEntity
from .link import LocklyLink
from .models import LocklyGattspeedConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LocklyGattspeedConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    from .paddock import is_paddock

    if is_paddock(entry):
        # Each phone's Auto Unlock (owner, 2026-10-03), where the Paddock has
        # a Sidecar door to hear them at. Its connect press is Auto Unlock's
        # first step: no Auto GATTspeed switch of its own (owner, 2026-10-09).
        # Since Step G the Paddock's controller adds and removes them: one
        # per phone while a door board is admitted for Auto Unlock, none
        # otherwise. Nothing is added here by itself.
        controller = getattr(entry.runtime_data, "auto_unlock", None)
        if controller is not None:
            controller.attach_platform("switch", async_add_entities)
        return
    data = entry.runtime_data
    lock_sub = component_subentry_id(entry, LOCK_SETTINGS)
    async_add_entities([LocklyReportLogSwitch(data.link, entry, data.report)],
                       config_subentry_id=lock_sub)
    # Then the development overlay's switches on the lock's device, when there
    # is an overlay with them; nothing on any other install. Found at the
    # call: the package imports nothing of this platform.
    from . import _async_dev_lock_switches  # noqa: PLC0415

    if extra := await _async_dev_lock_switches(hass, entry, data.link):
        async_add_entities(extra, config_subentry_id=lock_sub)


class LocklyReportLogSwitch(LocklyEntity, SwitchEntity):
    """**Report Log** (owner, 2026-10-07): on, the lock's records go into a
    file the person can attach to an issue; off, the file is finished.

    One file per switch-on (`report_sink.ReportSink`). The state lives in the
    entry's options (`CONF_REPORT_EPISODE`), not in a restored state: the
    switch shows on after a restart before the file is reopened, and setup
    carries the same file on. Writing the options reloads nothing, because a
    lock entry has no update listener (`__init__.py`).

    Diagnostic, and always available: a report is wanted most when the lock
    is not answering.
    """

    _attr_translation_key = "report_log"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, link: LocklyLink, entry: Any, report: Any) -> None:
        super().__init__(link)
        self._entry = entry
        self._report = report
        self._attr_unique_id = f"{link.address}_report_log"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self._report is not None:
            # A file that stops taking lines ends its episode by itself.
            self.async_on_remove(self._report.add_listener(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return bool(self._entry.options.get(CONF_REPORT_EPISODE))

    @property
    def extra_state_attributes(self) -> dict[str, str | None]:
        """`file`: the part being written, by its name only; `folder`: where
        the files are, from the config folder."""
        from .report_sink import REPORT_FOLDER

        path = self._report.report.path if self._report is not None else None
        return {"file": path.name if path is not None and self.is_on else None,
                "folder": REPORT_FOLDER}

    async def async_turn_on(self, **kwargs) -> None:
        """A new file, unless one is being written: a second turn-on (an
        automation, a double tap) must not cut the capture in two. The sink
        checks that and starts in one step, so turn-ons that arrive together
        make one file (`ReportSink.async_start`)."""
        await self._report.async_start()
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        await self._report.async_stop()
        self.async_write_ha_state()

