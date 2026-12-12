"""Who asked for a lock or unlock, and how -- for the logbook logs file.

Owner, 2026-09-26: every command gets a row saying who pressed and by what
route, with an id, so where a command came from can be checked directly
rather than guessed at from timing.

Home Assistant hands the lock entity the service call's `Context`. On its
own that says only *who* (`user_id`), never *how*: an automation's actions
run with no user at all. The how is recovered from the events Home Assistant
fires **with that same context** just before the call:

    automation_triggered   an automation ran; its actions reuse the context
    script_started         a script ran
    homekit_state_change   Home Assistant's HomeKit Bridge asked

`CommandOrigins` remembers the last few of those by context id, and
`describe` matches the lock call's context -- or its parent -- against them.
Nothing here can change what the lock does; it only writes down who asked.

The **method** names, and what each proves:

    ha_user          a signed-in Home Assistant user: a dashboard, the
                     companion app, or an API call made with their token --
                     Home Assistant does not say which of the three
    automation       an automation's action, named
    script           a script, named
    homekit_bridge   Home Assistant's HomeKit Bridge (renamed 2026-10-16;
                     older logs files carry its earlier name)
    system_user      a system user acting on its own, named -- e.g. Home
                     Assistant Cloud for Alexa or Google Assistant
    ha_autolock      our own Home Assistant auto-lock (user "Auto")
    auto_unlock      Auto Unlock, a phone arriving (user: the phone's name)
    unknown          no user and no known origin: another integration
                     calling the service directly, for one
"""

from __future__ import annotations

from collections import OrderedDict
from typing import Any

from homeassistant.core import HomeAssistant, callback

ORIGIN_EVENTS = ("automation_triggered", "script_started", "homekit_state_change")
"""The events whose context an ensuing lock call reuses."""

ORIGINS_KEEP = 256
"""Contexts remembered. A lock call follows its origin within seconds; this
is hours of a busy house's automations."""

ORIGINS_PER_CONTEXT = 8
"""Origins kept for one context: the first (the one `describe` names) and the
last few. A looping automation calling a script fires one origin per loop
under one context for as long as it runs (review, 2026-09-27)."""

HA_AUTOLOCK = "ha_autolock"
AUTO_UNLOCK = "auto_unlock"

USER_METHODS = ("ha_user", "homekit_bridge", "system_user")
"""The routes a person's command arrives by (owner, 2026-10-08 evening): a
dashboard press or the companion app, the HomeKit Bridge, and a voice assistant
through Home Assistant Cloud. A script counts when a person or a voice
assistant ran it (`rank_of`)."""


def rank_of(command: dict[str, Any] | None) -> str:
    """`user` or `automation`: where a command stands in the command line
    (`link_queue.py`). A user's press replaces whatever waits; an
    automation's never replaces a user's (owner, 2026-10-08 evening).

    Users: a dashboard press, Apple Home, a voice assistant, a script a
    person ran by hand. Not users: automations, our auto-lock, Auto Unlock
    ("it is automatic, so a person's press wins over it"). An unknown route
    -- another integration calling the service, or no description at all --
    is an automation (owner, 2026-10-09: confirmed; only the routes the owner
    named are users)."""
    if not command:
        return "automation"
    method = command.get("method")
    if method in USER_METHODS:
        return "user"
    if method == "script" and (command.get("user") or command.get("system_user")):
        return "user"
    return "automation"


class CommandOrigins:
    """context id -> the origins fired under it, oldest first."""

    def __init__(self) -> None:
        self._by_context: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()

    @callback
    def async_start(self, hass: HomeAssistant):
        """Listen; returns one callable that stops every listener."""
        stops = [hass.bus.async_listen(kind, self._record) for kind in ORIGIN_EVENTS]

        @callback
        def _stop() -> None:
            for stop in stops:
                stop()

        return _stop

    @callback
    def _record(self, event) -> None:
        context_id = getattr(getattr(event, "context", None), "id", None)
        if not context_id:
            return
        data = event.data or {}
        if event.event_type == "automation_triggered":
            origin = {"method": "automation", "name": data.get("name"),
                      "entity_id": data.get("entity_id")}
        elif event.event_type == "script_started":
            origin = {"method": "script", "name": data.get("name"),
                      "entity_id": data.get("entity_id")}
        else:
            origin = {"method": "homekit_bridge", "name": data.get("display_name"),
                      "entity_id": data.get("entity_id")}
        origins = self._by_context.setdefault(context_id, [])
        origins.append(origin)
        if len(origins) > ORIGINS_PER_CONTEXT:
            del origins[1:len(origins) - (ORIGINS_PER_CONTEXT - 1)]
        self._by_context.move_to_end(context_id)
        while len(self._by_context) > ORIGINS_KEEP:
            self._by_context.popitem(last=False)

    def origins_for(self, context) -> list[dict[str, Any]]:
        """What fired under this context, else under its parent."""
        for key in (getattr(context, "id", None), getattr(context, "parent_id", None)):
            if key and key in self._by_context:
                return list(self._by_context[key])
        return []


async def async_describe(hass: HomeAssistant, context,
                         origins: CommandOrigins | None) -> dict[str, Any]:
    """The `command` row's who-and-how fields for one lock call.

    `context_id` is Home Assistant's context id -- the same id it puts on an
    automation's trace and on its own Logbook, so a row here can be matched to
    either. It is **not** unique per command: every action of one automation
    or script run shares it, so the link mints the row's own `command_id`
    (review, 2026-09-27).
    """
    found = origins.origins_for(context) if origins is not None else []
    user_id = getattr(context, "user_id", None)
    user_name: str | None = None
    system = False
    if user_id and (auth := getattr(hass, "auth", None)) is not None:
        user = await auth.async_get_user(user_id)
        if user is not None:
            user_name = user.name or None
            system = bool(user.system_generated)
    if found:
        # The first origin is the one that started the chain: an automation
        # that runs a script is the automation's command.
        method = found[0]["method"]
    elif user_id and not system:
        method = "ha_user"
    elif user_id:
        method = "system_user"
    else:
        method = "unknown"
    return {
        "context_id": getattr(context, "id", None),
        "user": None if system else user_name,
        "method": method,
        "via": found or None,
        "system_user": user_name if system else None,
        "parent_id": getattr(context, "parent_id", None),
    }
