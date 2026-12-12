"""The automation editor's Lockly conditions, type D (owner, 2026-12-10: four
types to try, each labelled with its letter).

- "Lock was last used by": true when every chosen lock's "Last used by"
  sensor names a person chosen (*Who*), and, when *How* is chosen, the way
  it was used.
- "Phone is home": true when every chosen phone's Paddock tracker is home.

Only this integration's "Last used by" sensors and Paddock trackers among
the target count; a target holding none of them is false. A thin shell on
purpose: the matching is `automation_feed.state_matches`.
"""

from __future__ import annotations

from typing import Any

import probatio

from homeassistant.const import CONF_OPTIONS, CONF_TARGET
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.condition import Condition
from homeassistant.helpers.target import TargetSelection, async_extract_referenced_entity_ids

from .automation_feed import state_matches
from .const import DOMAIN


def _schema(options: dict) -> probatio.Schema:
    return probatio.Schema({probatio.Required(CONF_TARGET): cv.TARGET_FIELDS,
                            probatio.Required(CONF_OPTIONS, default={}): options})


class _TypeD(Condition):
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
        picked = async_extract_referenced_entity_ids(self._hass, TargetSelection(self._target))
        ids = [e for e in picked.referenced | picked.indirectly_referenced if self._ours(e)]
        states = [self._hass.states.get(e) for e in ids]
        return bool(states) and all(s is not None and self._ok(s) for s in states)


class LastUsedBy(_TypeD):
    domain = "sensor"
    unique_suffix = "_last_used_by"
    schema = _schema({probatio.Required("person"): probatio.Any(cv.string, [str]),
                      probatio.Optional("method"): [str]})

    def _ok(self, state: Any) -> bool:
        return state_matches(state.state, state.attributes, self._options)


class PhoneHome(_TypeD):
    domain = "device_tracker"
    unique_suffix = "-presence"

    def _ok(self, state: Any) -> bool:
        return state.state == "home"


async def async_get_conditions(hass: Any) -> dict[str, type[Condition]]:
    return {"last_used_by": LastUsedBy, "phone_home": PhoneHome}
