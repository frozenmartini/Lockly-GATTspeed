"""Describe our activity events for the Logbook.

Home Assistant loads this platform by name from every integration that ships
one. The event carries its own wording so the describer stays a formatter:
the row is "[user] [message]" -- "Mary unlocked by PIN pad" -- or the
message alone, "unlocked by hand" (owner, 2026-09-23).

**No entity id in the description**, though the event names the Logbook
entity for filing. Given one, the frontend prints that entity's friendly name
in place of ours -- live, 2026-09-23: "PGK728WRHK0222 Logbook … was unlocked
by Home Assistant". The event's own `entity_id` and `device_id` are what put
the row on the Logbook device's page; the description only says what it reads.
"""

from __future__ import annotations

from collections.abc import Callable

from homeassistant.components.logbook.const import (
    LOGBOOK_ENTRY_MESSAGE,
    LOGBOOK_ENTRY_NAME,
)
from homeassistant.core import Event, HomeAssistant, callback

from .const import DOMAIN, LOGBOOK_EVENT_TYPE


@callback
def async_describe_events(
    hass: HomeAssistant,
    async_describe_event: Callable[[str, str, Callable[[Event], dict[str, str]]], None],
) -> None:
    """Register the describer for `LOGBOOK_EVENT_TYPE` only.

    The automation event (`EVENT_TYPE`) fires at the read and makes no row of
    its own: the row is its own event, which may wait for the name of the
    phone the door's Sidecar heard (Steps N2-22, W5), so each row shows once."""

    @callback
    def describe(event: Event) -> dict[str, str]:
        data = event.data
        return {
            LOGBOOK_ENTRY_NAME: data.get("user") or "",
            LOGBOOK_ENTRY_MESSAGE: data.get("message", "reported activity"),
        }

    async_describe_event(DOMAIN, LOGBOOK_EVENT_TYPE, describe)
