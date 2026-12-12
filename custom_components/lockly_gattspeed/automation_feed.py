"""What the automation editor's Lockly types are fed (owner, 2026-12-10: four
types to try, each labelled with its letter; the owner picks one after trying
them).

Each lock or unlock that fires the automation event, and each phone's
arrival, departure and Auto Unlock press, becomes one small record, sent on
two signals in this order and inside the same callback:

1. `AUTOMATION_STATE_SIGNAL`: the lock's "Last used by" sensor and its
   "Lockly C events" entity write their state;
2. `AUTOMATION_SIGNAL`: the triggers run ("Lockly A: Door unlocked", "Lockly
   B: All in one", ...).

So a "Lockly D" condition beside a Lockly trigger always reads the use that
started the automation, never the one before. Beside Home Assistant's own
"Lock unlocked" trigger it can read the one before: the bolt shown never
waits, the record can wait up to 4 s for its name.

The record's keys are chosen here and nowhere else (`door_record`,
`phone_record`), and the matching every trigger and condition does is here
too (`door_matches`, `dispatch_matches`, `phone_matches`,
`all_in_one_matches`, `state_matches`), so it can be tested without Home
Assistant's trigger code.
`trigger.py` and `condition.py` are thin shells around it.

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
PHONE_ARRIVED, PHONE_LEFT = "phone_arrived", "phone_left"
AUTO_UNLOCK_CONNECT_PRESS, AUTO_UNLOCK_PRESS = "auto_unlock_connect_press", "auto_unlock_press"
DOOR_WHATS = (DOOR_UNLOCKED, DOOR_LOCKED)
PRESS_WHATS = (AUTO_UNLOCK_CONNECT_PRESS, AUTO_UNLOCK_PRESS)
PHONE_WHATS = (PHONE_ARRIVED, PHONE_LEFT) + PRESS_WHATS
WHATS = DOOR_WHATS + PHONE_WHATS
"""Every *What happened*, in the order the form lists them."""

UNLOCKED, LOCKED = "unlocked", "locked"

NO_NAME = "no_name"
"""The "Last used by" state, and the *Who* choice, when nobody was named. The
hardware auto-lock and the Home Assistant auto-lock (`activity.AUTO_USER`)
count as nobody: neither is a person, and *How* already says which."""

UNLOCK_METHODS: tuple[str, ...] = (
    "keypad", "oac", "fingerprint", "card", "ebadge", "face", "multi_tier",
    "twin_credential", "duress", "sub_admin", "alexa", "google", "app", "hand",
    "exit_button", "home_key", "home_app", "zwave", "ha_command", "auto_unlock",
    "other",
)
"""The *How* a door can be unlocked by (`dispatch.METHODS`, from
`activity.UNLOCKS_BOLT` and Dispatch's own commands)."""

LOCK_METHODS: tuple[str, ...] = (
    "keypad", "app", "hand", "lock_buttons", "hardware_autolock", "ebadge", "alexa",
    "google", "home_key", "home_app", "zwave", "ha_command", "ha_autolock",
    "auto_unlock", "other",
)
"""The *How* a door can be locked by (from `activity.LOCKS_BOLT` and
Dispatch's own commands)."""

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


def event_types() -> list[str]:
    """The lock's "Lockly C events" entity's event types: `unlocked_<how>`
    and `locked_<how>`, from the two *How* lists."""
    return ([f"{UNLOCKED}_{m}" for m in UNLOCK_METHODS]
            + [f"{LOCKED}_{m}" for m in LOCK_METHODS])


def event_type(record: Mapping[str, Any]) -> str | None:
    """The event type a door record is shown as on the lock's event entity,
    or None for a pair in neither list (an action and a *How* that should
    not meet): such a record is left off that entity, never raised."""
    action, method = record.get("action"), record.get("method")
    methods = UNLOCK_METHODS if action == UNLOCKED else LOCK_METHODS if action == LOCKED else ()
    return f"{action}_{method}" if method in methods else None


# ── The records ─────────────────────────────────────────────────────────────

def door_record(*, entry_id: str, lock_name: str | None, lock_entity_id: str | None,
                sensor_entity_id: str | None, locked: bool, method: str,
                user: Any, people: Iterable[str] = ()) -> dict[str, Any]:
    """One lock or unlock, as every Lockly type reads it. `user` is who the
    automation event names (None for nobody); the hardware auto-lock's and
    the Home Assistant auto-lock's "Auto" is nobody here. `people` is
    everyone heard at the door when the name is theirs ("D & P"), else the
    one name, else none."""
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
    }


def phone_record(*, what: str, phone: str | None, tracker_entity_id: str | None,
                 lock_entity_id: str | None = None,
                 sensor_entity_id: str | None = None) -> dict[str, Any]:
    """One phone's arrival, departure or Auto Unlock press, as every Lockly
    type reads it: which, the phone's name and its Paddock tracker.

    A press also carries the lock it would act on (plan 2026-12-11, 2.3):
    its lock entity and "Last used by" sensor (None when no lock was found),
    `action` "unlocked", `method` the press itself and `user` the phone's
    name, as a door record's keys, for the Lockly Dispatch Automation
    trigger. The trial's press triggers read only what they read before."""
    if what not in PHONE_WHATS:
        raise ValueError(f"not a phone record: {what}")
    record: dict[str, Any] = {"what": what, "phone": phone,
                              "tracker_entity_id": tracker_entity_id}
    if what in PRESS_WHATS:
        record.update(lock_entity_id=lock_entity_id, sensor_entity_id=sensor_entity_id,
                      action=UNLOCKED, method=what, user=phone)
    return record


def tracker_entity_id(hass: Any, phone_id: str) -> str | None:
    """A Paddock phone's tracker, found in the entity registry by its unique
    id (`device_tracker.PhoneTracker`); None when it is not registered."""
    return er.async_get(hass).async_get_entity_id("device_tracker", DOMAIN,
                                                  f"{phone_id}-presence")


@callback
def send(hass: Any, record: dict[str, Any]) -> None:
    """Send a record on both signals, the entities' first. Each handler is a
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


def who_matches(user: str | None, people: Iterable[str], chosen: Iterable[str]) -> bool:
    """Whether a use's person is one of `chosen`: "No name" for nobody, else
    the name as shown (initials for several) or any one of the people behind
    it."""
    chosen = set(chosen)
    if user is None:
        return NO_NAME in chosen
    return bool(chosen & ({user} | set(people)))


def door_matches(record: Mapping[str, Any], options: Mapping[str, Any],
                 chosen: Iterable[str] | None,
                 field: str = "sensor_entity_id",
                 whats: Iterable[str] = DOOR_WHATS) -> bool:
    """Whether a door record runs a trigger with these `options` (*How*:
    `method`, *Who*: `person`; empty means any). `chosen` is the entity ids
    the trigger picked, looked for under `field` (type A: the "Last used by"
    sensor; type B: the lock entity); None means every lock. `whats` are the
    records it reads: a door's, and for the Lockly Dispatch Automation
    trigger a press's too (`dispatch_matches`)."""
    if record.get("what") not in set(whats):
        return False
    if chosen is not None and record.get(field) not in set(chosen):
        return False
    methods = listed(options.get("method"))
    if methods and record.get("method") not in methods:
        return False
    people = listed(options.get("person"))
    return not people or who_matches(record.get("user"), record.get("people") or (), people)


def dispatch_matches(record: Mapping[str, Any], options: Mapping[str, Any],
                     chosen: Iterable[str] | None) -> bool:
    """Whether a record runs the Lockly Dispatch Automation trigger (plan
    2026-12-11, 2.2): a door record, or a press record that carries its lock;
    *Locked / Unlocked* (`action`, empty: both) in front of `door_matches`
    (*Which lock* by the "Last used by" sensor, *How*, *Who*). A press
    matches only when its id is chosen in *How*: *How* left empty means every
    door use, never a press."""
    if record.get("what") in PRESS_WHATS:
        if record.get("sensor_entity_id") is None:
            return False
        if record.get("what") not in listed(options.get("method")):
            return False
    actions = listed(options.get("action"))
    if actions and record.get("action") not in actions:
        return False
    return door_matches(record, options, chosen, whats=DOOR_WHATS + PRESS_WHATS)


def phone_matches(record: Mapping[str, Any], chosen: Iterable[str] | None) -> bool:
    """Whether a phone record is one of the chosen trackers' (None: any)."""
    if record.get("what") not in PHONE_WHATS:
        return False
    return chosen is None or record.get("tracker_entity_id") in set(chosen)


def all_in_one_matches(record: Mapping[str, Any], options: Mapping[str, Any]) -> bool:
    """Type B: *What happened* first, then only the fields that belong to it
    (*Which lock*, *How* and *Who* for a door; *Which phone* for a phone); a
    field that does not belong is ignored."""
    if record.get("what") != options.get("what"):
        return False
    if record["what"] in DOOR_WHATS:
        locks = listed(options.get("lock"))
        return door_matches(record, options, locks or None, field="lock_entity_id")
    phones = listed(options.get("phone"))
    return phone_matches(record, phones or None)


def state_matches(state: str | None, attributes: Mapping[str, Any],
                  options: Mapping[str, Any]) -> bool:
    """Type D's "Lock was last used by": whether a "Last used by" sensor's
    state (and its `people` and `method`) matches the chosen *Who* and
    *How*."""
    if state is None or state in ("unknown", "unavailable"):
        return False
    people = listed(options.get("person"))
    user = None if state == NO_NAME else state
    if people and not who_matches(user, attributes.get("people") or (), people):
        return False
    methods = listed(options.get("method"))
    return not methods or attributes.get("method") in methods


def who_options(*groups: Iterable[Any]) -> list[str]:
    """The "Last used by" sensor's options: "No name" first, then every name
    of the groups given, each once, in the order given."""
    out = [NO_NAME]
    for group in groups:
        for name in group:
            name = "" if name is None else str(name).strip()
            if name and name not in out:
                out.append(name)
    return out
