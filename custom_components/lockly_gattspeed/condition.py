"""The automation editor's Lockly conditions (owner, 2026-12-10).

- "Lockly last operator": true when every chosen lock's "Last operator"
  sensor names a person chosen (*Who*), and, when *How* is chosen, the way
  it was used.
- "Lockly phone home/away": true when the chosen phone's Paddock tracker is
  what was chosen, home or away. One phone each (owner, 2026-12-22): more
  phones are more conditions, joined with Home Assistant's own blocks. An
  unknown or unavailable tracker is neither.

Only this integration's "Last operator" sensors and Paddock trackers count;
a choice holding none of them is false. The sensor is a
diagnostic entity, which Home Assistant leaves out of a device or area target
unless asked (`primary_entities_only`, here and in `conditions.yaml`). A thin
shell on purpose: the matching is `automation_feed.state_matches`.
"""

from __future__ import annotations

from typing import Any

import probatio

from homeassistant.const import CONF_ENTITY_ID, CONF_OPTIONS, CONF_TARGET
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.condition import Condition
from homeassistant.helpers.target import TargetSelection, async_extract_referenced_entity_ids

from .automation_feed import state_matches
from .const import DOMAIN


def _schema(options: dict) -> probatio.Schema:
    return probatio.Schema({probatio.Required(CONF_TARGET): cv.TARGET_FIELDS,
                            probatio.Required(CONF_OPTIONS, default={}): options})


class _LocklyCondition(Condition):
    """True when every chosen entity of ours matches."""

    domain = ""
    unique_suffix = ""
    schema = _schema({})

    @classmethod
    async def async_validate_config(cls, hass: Any, config: dict) -> dict:
        return cls.schema(config)

    def __init__(self, hass: Any, config: Any) -> None:
        super().__init__(hass, config)
        self._target = config.target or {}
        self._options = config.options or {}

    def _ok(self, state: Any) -> bool:
        raise NotImplementedError

    def _ours(self, entity_id: str) -> bool:
        if not entity_id.startswith(self.domain + "."):
            return False
        entry = er.async_get(self._hass).async_get(entity_id)
        return (entry is not None and entry.platform == DOMAIN
                and str(entry.unique_id).endswith(self.unique_suffix))

    def _async_check(self, **kwargs: Any) -> bool:
        picked = async_extract_referenced_entity_ids(self._hass, TargetSelection(self._target),
                                                     primary_entities_only=False)
        ids = [e for e in picked.referenced | picked.indirectly_referenced if self._ours(e)]
        states = [self._hass.states.get(e) for e in ids]
        return bool(states) and all(s is not None and self._ok(s) for s in states)


class LastUsedBy(_LocklyCondition):
    domain = "sensor"
    unique_suffix = "_last_used_by"
    schema = _schema({probatio.Required("person"): probatio.Any(cv.string, [str]),
                      probatio.Optional("method"): [str]})

    def _ok(self, state: Any) -> bool:
        return state_matches(state.state, state.attributes, self._options)


def _one_phone(config: dict) -> dict:
    """The chosen phone as the target the check reads. A condition saved
    before the phone had a field of its own carries a target instead."""
    if phone := config[CONF_OPTIONS].get("phone"):
        return {**config, CONF_TARGET: {CONF_ENTITY_ID: [phone]}}
    if not config.get(CONF_TARGET):
        raise probatio.Invalid("Choose a phone.")
    return config


class PhoneHome(_LocklyCondition):
    """The key stays `phone_home`, and no choice means home, for automations
    saved when that was all it could check (rework #120)."""

    domain = "device_tracker"
    unique_suffix = "-presence"
    schema = probatio.All(probatio.Schema({
        probatio.Optional(CONF_TARGET): cv.TARGET_FIELDS,
        probatio.Required(CONF_OPTIONS, default={}): {
            probatio.Optional("phone"): cv.entity_id,
            probatio.Optional("state", default="home"): probatio.In(["home", "not_home"]),
        }}), _one_phone)

    def _ok(self, state: Any) -> bool:
        return state.state == self._options.get("state", "home")


async def async_get_conditions(hass: Any) -> dict[str, type[Condition]]:
    return {"last_used_by": LastUsedBy, "phone_home": PhoneHome}
