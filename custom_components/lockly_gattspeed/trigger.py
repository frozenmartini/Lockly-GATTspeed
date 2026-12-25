"""The automation editor's Lockly trigger: **Lockly Dispatch Automation**
(owner, 2026-12-11). Lock and unlock together, picked by the lock's "Last
operator" sensor, with *Locked / Unlocked*, *Who* and *How*; the two Auto
Unlock presses are in *How*. Its runner adds `method_word`, the *How* as a
person reads it, for a TTS action (`{{ trigger.method_word }}`).

A thin shell on purpose: the records and every rule of the matching are in
`automation_feed.py`.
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
from .automation_feed import NO_NAME, dispatch_matches, listed
from .const import AUTOMATION_SIGNAL

_SCHEMA = probatio.Schema({
    probatio.Required(CONF_TARGET): cv.TARGET_FIELDS,
    probatio.Required(CONF_OPTIONS, default={}): {
        probatio.Optional("action"): [str],
        probatio.Optional("method"): [str],
        probatio.Optional("person"): probatio.Any(cv.string, [str])},
})

_NO_PERSON_METHODS = frozenset({"hardware_autolock", "ha_autolock"})
"""The *How* that never names a person: an auto-lock's "Auto" is nobody."""
NO_PERSON_REFUSED = "Auto lock and hardware have no person: leave Who empty."


def _payload(record: dict[str, Any]) -> dict[str, Any]:
    """What an automation's trigger variables get of a record: all of it but
    the former names, which are for matching only (rework #108). The
    `slot` stays."""
    return {k: v for k, v in record.items() if k != "former_names"}


class DispatchAutomation(Trigger):
    """The Lockly Dispatch Automation trigger (plan 2026-12-11, part 2): lock
    and unlock together, on the lock's "Last operator" sensor. That sensor is
    a diagnostic entity, which Home Assistant leaves out of a device or area
    target unless asked (`primary_entities_only`, here and in
    `triggers.yaml`)."""

    @classmethod
    async def async_validate_config(cls, hass: Any, config: dict) -> dict:
        """Refused at Save: a *Who* that names someone other than "No name",
        with every *How* chosen an auto-lock, which names nobody."""
        config = _SCHEMA(config)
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
                                                         TargetSelection(self._target),
                                                         primary_entities_only=False)
            chosen = picked.referenced | picked.indirectly_referenced
            if dispatch_matches(record, self._options, chosen):
                # The record itself gains no key.
                run_action({**_payload(record), "method_word": METHOD_WORDS[record["method"]]},
                           str(record.get("what", "")).replace("_", " "))

        return async_dispatcher_connect(self._hass, AUTOMATION_SIGNAL, _on)


async def async_get_triggers(hass: Any) -> dict[str, type[Trigger]]:
    return {"dispatch_automation": DispatchAutomation}
