"""What the automation editor's Lockly trigger and conditions are fed.

Each lock or unlock that fires the automation event, and each phone's Auto
Unlock press, becomes one small record, sent on two signals in this order and
inside the same callback:

1. `AUTOMATION_STATE_SIGNAL`: the lock's "Last operator" sensor writes its
   state;
2. `AUTOMATION_SIGNAL`: the Lockly Dispatch Automation trigger runs.

So a "Lockly last operator" condition beside that trigger always reads the use
that started the automation, never the one before. Beside Home Assistant's own
"Lock unlocked" trigger it can read the one before: the bolt shown never
waits, the record can wait up to 4 s for its name.

The record's keys are chosen here and nowhere else (`door_record`,
`press_record`), and the matching the trigger and the condition do is here
too (`dispatch_matches`, `state_matches`), so it can be tested without Home
Assistant's trigger code. `trigger.py` and `condition.py` are thin shells
around it.

Nothing here touches a lock, a radio or a board: a record is only words about
what already happened.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .activity import AUTO_USER
from .const import AUTOMATION_SIGNAL, AUTOMATION_STATE_SIGNAL, DOMAIN

DOOR_UNLOCKED, DOOR_LOCKED = "door_unlocked", "door_locked"
AUTO_UNLOCK_CONNECT_PRESS, AUTO_UNLOCK_PRESS = "auto_unlock_connect_press", "auto_unlock_press"
DOOR_WHATS = (DOOR_UNLOCKED, DOOR_LOCKED)
PRESS_WHATS = (AUTO_UNLOCK_CONNECT_PRESS, AUTO_UNLOCK_PRESS)

UNLOCKED, LOCKED = "unlocked", "locked"

NO_NAME = "no_name"
"""The "Last operator" state, and the *Who* choice, when nobody was named. The
hardware auto-lock and the Home Assistant auto-lock (`activity.AUTO_USER`)
count as nobody: neither is a person, and *How* already says which."""

DISPATCH_METHODS: tuple[str, ...] = (
    "keypad", "oac", "fingerprint", "face", "card", "ebadge", "home_key", "multi_tier",
    "twin_credential", "duress", "sub_admin", "lock_buttons",
    "hand", "exit_button",
    "app", "home_app", "alexa", "google", "zwave", "ha_command",
    "hardware_autolock", "ha_autolock", "auto_unlock", AUTO_UNLOCK_CONNECT_PRESS,
    AUTO_UNLOCK_PRESS,
    "other",
)
"""The *How* of the Lockly Dispatch Automation trigger (plan 2026-12-11,
2.1), each id separate, in this order: outside, inside, remote, automatic,
other (no group names). Its words are `activity.METHOD_WORDS`."""

_AUTO_METHODS = frozenset({"hardware_autolock", "ha_autolock"})


# ── The records ─────────────────────────────────────────────────────────────

def door_record(*, entry_id: str, lock_name: str | None, lock_entity_id: str | None,
                sensor_entity_id: str | None, locked: bool, method: str,
                user: Any, people: Iterable[str] = (), slot: str | None = None,
                former_names: Iterable[str] = ()) -> dict[str, Any]:
    """One lock or unlock, as the trigger and the sensor read it. `user` is who the
    automation event names (None for nobody); the hardware auto-lock's and
    the Home Assistant auto-lock's "Auto" is nobody here. `people` is
    everyone heard at the door when the name is theirs ("D & P"), else the
    one name, else none. `slot` is the slot the name comes from (`pin_3`)
    and `former_names` the names that slot showed before, still free (rework
    #108): a *Who* saved with an older name still matches."""
    who = None if user is None or user == "" else str(user)
    if who == AUTO_USER and method in _AUTO_METHODS:
        who = None
    people = tuple(people)
    if not people and who is not None:
        people = (who,)
    return {
        "what": DOOR_LOCKED if locked else DOOR_UNLOCKED,
        "entry_id": entry_id,
        "lock_name": lock_name,
        "lock_entity_id": lock_entity_id,
        "sensor_entity_id": sensor_entity_id,
        "action": LOCKED if locked else UNLOCKED,
        "method": method,
        "user": who,
        "people": list(people),
        "slot": slot,
        "former_names": list(former_names),
    }


def press_record(*, what: str, phone: str | None, tracker_entity_id: str | None,
                 lock_entity_id: str | None = None,
                 sensor_entity_id: str | None = None) -> dict[str, Any]:
    """One phone's Auto Unlock press: which, the phone's name and its Paddock
    tracker, and the lock it would act on (plan 2026-12-11, 2.3): its lock
    entity and "Last operator" sensor (None when no lock was found),
    `action` "unlocked", `method` the press itself and `user` the phone's
    name, as a door record's keys."""
    if what not in PRESS_WHATS:
        raise ValueError(f"not a press: {what}")
    return {
        "what": what,
        "phone": phone,
        "tracker_entity_id": tracker_entity_id,
        "lock_entity_id": lock_entity_id,
        "sensor_entity_id": sensor_entity_id,
        "action": UNLOCKED,
        "method": what,
        "user": phone,
    }


def tracker_entity_id(hass: Any, phone_id: str) -> str | None:
    """A Paddock phone's tracker, found in the entity registry by its unique
    id (`device_tracker.PhoneTracker`); None when it is not registered."""
    return er.async_get(hass).async_get_entity_id("device_tracker", DOMAIN,
                                                  f"{phone_id}-presence")


@callback
def send(hass: Any, record: dict[str, Any]) -> None:
    """Send a record on both signals, the sensor's first. Each handler is a
    callback, so both run here, in this order, before this returns."""
    async_dispatcher_send(hass, AUTOMATION_STATE_SIGNAL, record)
    async_dispatcher_send(hass, AUTOMATION_SIGNAL, record)


# ── The matching ────────────────────────────────────────────────────────────

def listed(value: Any) -> list[str]:
    """A form field as a list: one text, several, or none."""
    if value is None or value == "":
        return []
    if isinstance(value, str):
        return [value]
    return [str(v) for v in value if v is not None and v != ""]


def who_matches(user: str | None, people: Iterable[str], chosen: Iterable[str],
                former: Iterable[str] = ()) -> bool:
    """Whether a use's person is one of `chosen`: "No name" for nobody, else
    the name as shown (initials for several), any one of the people behind
    it, or a name the slot showed before (`former`, rework #108: an
    automation saved with "Dana" still runs for that person after a rename)."""
    chosen = set(chosen)
    if user is None:
        return NO_NAME in chosen
    return bool(chosen & ({user} | set(people) | set(former)))


def dispatch_matches(record: Mapping[str, Any], options: Mapping[str, Any],
                     chosen: Iterable[str] | None) -> bool:
    """Whether a record runs the Lockly Dispatch Automation trigger with these
    `options` (plan 2026-12-11, 2.2): a door record, or a press record that
    carries its lock. *Locked / Unlocked* (`action`), *How* (`method`) and
    *Who* (`person`) each match any of their choices, and everything when left
    empty; only a press must have its id chosen in *How*, so *How* left empty
    means every door use, never a press. `chosen` is the entity ids the
    trigger picked, looked for as the record's "Last operator" sensor; None
    means every lock."""
    what = record.get("what")
    methods = listed(options.get("method"))
    if what in PRESS_WHATS:
        if record.get("sensor_entity_id") is None or what not in methods:
            return False
    elif what not in DOOR_WHATS:
        return False
    if chosen is not None and record.get("sensor_entity_id") not in set(chosen):
        return False
    actions = listed(options.get("action"))
    if actions and record.get("action") not in actions:
        return False
    if methods and record.get("method") not in methods:
        return False
    people = listed(options.get("person"))
    return not people or who_matches(record.get("user"), record.get("people") or (), people,
                                     record.get("former_names") or ())


def state_matches(state: str | None, attributes: Mapping[str, Any],
                  options: Mapping[str, Any]) -> bool:
    """The "Lockly last operator" condition: whether a "Last operator"
    sensor's state (and its `people` and `method`) matches the chosen *Who*
    and *How*."""
    if state is None or state in ("unknown", "unavailable"):
        return False
    people = listed(options.get("person"))
    user = None if state == NO_NAME else state
    if people and not who_matches(user, attributes.get("people") or (), people,
                                  attributes.get("former_names") or ()):
        return False
    methods = listed(options.get("method"))
    return not methods or attributes.get("method") in methods


def who_options(*groups: Iterable[Any]) -> list[str]:
    """The "Last operator" sensor's options: "No name" first, then every name
    of the groups given, each once, in the order given."""
    out = [NO_NAME]
    for group in groups:
        for name in group:
            name = "" if name is None else str(name).strip()
            if name and name not in out:
                out.append(name)
    return out
