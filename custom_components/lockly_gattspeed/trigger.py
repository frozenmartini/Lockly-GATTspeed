"""The automation editor's Lockly triggers (owner, 2026-12-10: four types to
try, each labelled with its letter; the owner picks one after trying them).

- **Lockly A**, one trigger for each thing that happens: "Door unlocked" and
  "Door locked" (picked by the lock's "Last used by" sensor, with *Who* and
  *How*), "Phone arrived home", "Phone left home", "Auto Unlock connect
  press" and "Auto Unlock press" (picked by the phone's Paddock tracker).
- **Lockly B**, one trigger for everything: "All in one", no target; *What
  happened*, then *Which lock*, *Which phone*, *How* and *Who*.
- **Lockly Dispatch Automation** (owner, 2026-12-11): lock and unlock
  together, picked by the lock's "Last used by" sensor, with *Locked /
  Unlocked*, *Who* and *How*; the two Auto Unlock presses are in *How*. Its
  runner adds `method_word`, the *How* as a person reads it, for a TTS
  action (`{{ trigger.method_word }}`).

A thin shell on purpose: the records and every rule of the matching are in
`automation_feed.py`. The keys carry no letter, so an automation made during
the trial keeps working when the labels go.
"""

from __future__ import annotations

from typing import Any

import probatio

from homeassistant.const import CONF_OPTIONS, CONF_TARGET
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.target import TargetSelection, async_extract_referenced_entity_ids
from homeassistant.helpers.trigger import Trigger

from .activity import METHOD_WORDS
from .automation_feed import (
    AUTO_UNLOCK_CONNECT_PRESS,
    AUTO_UNLOCK_PRESS,
    DOOR_LOCKED,
    DOOR_UNLOCKED,
    DOOR_WHATS,
    NO_NAME,
    PHONE_ARRIVED,
    PHONE_LEFT,
    all_in_one_matches,
    dispatch_matches,
    door_matches,
    listed,
    phone_matches,
)
from .const import AUTOMATION_SIGNAL

_SCHEMA_A = probatio.Schema({
    probatio.Required(CONF_TARGET): cv.TARGET_FIELDS,
    probatio.Required(CONF_OPTIONS, default={}): {
        probatio.Optional("method"): [str],
        probatio.Optional("person"): probatio.Any(cv.string, [str])},
})

_SCHEMA_B = probatio.Schema({probatio.Required(CONF_OPTIONS, default={}): dict})

_SCHEMA_DISPATCH = probatio.Schema({
    probatio.Required(CONF_TARGET): cv.TARGET_FIELDS,
    probatio.Required(CONF_OPTIONS, default={}): {
        probatio.Optional("action"): [str],
        probatio.Optional("method"): [str],
        probatio.Optional("person"): probatio.Any(cv.string, [str])},
})

_NO_PERSON_METHODS = frozenset({"hardware_autolock", "ha_autolock"})
"""The *How* that never names a person: an auto-lock's "Auto" is nobody."""
NO_PERSON_REFUSED = "Auto lock and hardware have no person: leave Who empty."


class _TypeA(Trigger):
    """Type A: one trigger per thing that happens, on the lock's or the
    phone's device."""

    what = ""

    @classmethod
    async def async_validate_config(cls, hass: Any, config: dict) -> dict:
        return _SCHEMA_A(config)

    def __init__(self, hass: Any, config: Any) -> None:
        super().__init__(hass, config)
        self._options = config.options or {}
        self._target = config.target or {}

    async def async_attach_runner(self, run_action: Any, did_not_trigger: Any = None) -> Any:
        @callback
        def _on(record: dict[str, Any]) -> None:
            if record.get("what") != self.what:
                return
            picked = async_extract_referenced_entity_ids(self._hass,
                                                         TargetSelection(self._target))
            chosen = picked.referenced | picked.indirectly_referenced
            if self.what in DOOR_WHATS:
                ok = door_matches(record, self._options, chosen)
            else:
                ok = phone_matches(record, chosen)
            if ok:
                run_action(dict(record), self.what.replace("_", " "))

        return async_dispatcher_connect(self._hass, AUTOMATION_SIGNAL, _on)


class AllInOne(Trigger):
    """Type B: one trigger, everything in one form, no target."""

    @classmethod
    async def async_validate_config(cls, hass: Any, config: dict) -> dict:
        return _SCHEMA_B(config)

    def __init__(self, hass: Any, config: Any) -> None:
        super().__init__(hass, config)
        self._options = config.options or {}

    async def async_attach_runner(self, run_action: Any, did_not_trigger: Any = None) -> Any:
        @callback
        def _on(record: dict[str, Any]) -> None:
            if all_in_one_matches(record, self._options):
                run_action(dict(record), str(record.get("what", "")).replace("_", " "))

        return async_dispatcher_connect(self._hass, AUTOMATION_SIGNAL, _on)


class DispatchAutomation(Trigger):
    """The Lockly Dispatch Automation trigger (plan 2026-12-11, part 2): lock
    and unlock together, on the lock's "Last used by" sensor."""

    @classmethod
    async def async_validate_config(cls, hass: Any, config: dict) -> dict:
        """Refused at Save: a *Who* that names someone other than "No name",
        with every *How* chosen an auto-lock, which names nobody."""
        config = _SCHEMA_DISPATCH(config)
        options = config[CONF_OPTIONS]
        people = listed(options.get("person"))
        methods = listed(options.get("method"))
        if (any(p != NO_NAME for p in people) and methods
                and all(m in _NO_PERSON_METHODS for m in methods)):
            raise probatio.Invalid(NO_PERSON_REFUSED)
        return config

    def __init__(self, hass: Any, config: Any) -> None:
        super().__init__(hass, config)
        self._options = config.options or {}
        self._target = config.target or {}

    async def async_attach_runner(self, run_action: Any, did_not_trigger: Any = None) -> Any:
        @callback
        def _on(record: dict[str, Any]) -> None:
            picked = async_extract_referenced_entity_ids(self._hass,
                                                         TargetSelection(self._target))
            chosen = picked.referenced | picked.indirectly_referenced
            if dispatch_matches(record, self._options, chosen):
                # The record itself gains no key: the trial's are unchanged.
                run_action({**record, "method_word": METHOD_WORDS[record["method"]]},
                           str(record.get("what", "")).replace("_", " "))

        return async_dispatcher_connect(self._hass, AUTOMATION_SIGNAL, _on)


def _type_a(what: str) -> type[Trigger]:
    return type(f"TypeA_{what}", (_TypeA,), {"what": what})


TYPE_A = (DOOR_UNLOCKED, DOOR_LOCKED, PHONE_ARRIVED, PHONE_LEFT,
          AUTO_UNLOCK_CONNECT_PRESS, AUTO_UNLOCK_PRESS)
"""The six keys of type A, each its own trigger."""


async def async_get_triggers(hass: Any) -> dict[str, type[Trigger]]:
    return {**{what: _type_a(what) for what in TYPE_A}, "all_in_one": AllInOne,
            "dispatch_automation": DispatchAutomation}
