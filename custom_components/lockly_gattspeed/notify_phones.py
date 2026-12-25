"""The home's phones and their notification rules: who gets a lock's phone notification.

The phones are the sub-entries of the one Paddock entry.
Each may carry a `notify` dict, written by the Paddock's phone form
(`config_flow.PaddockPhoneFlow`): where the notification goes, which locks,
when (only when the phone is away, or always), what tells that it is home,
which directions, methods and people. A phone with no `notify` gets nothing.

Dispatch (`dispatch.py`) reads the phones here at each send, so a change on
the form applies from the next notification, with nothing reloaded.

This module is public and is not one of the Paddock's own modules: it never
imports one, so it keeps its own copies of the few names it must recognise
(a test holds them equal to the Paddock's).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from .activity import METHODS
from .automation_feed import door_record, who_matches
from .const import DOMAIN

CONF_KIND = "kind"
PADDOCK_KIND = "paddock"
SUBENTRY_PHONE = "phone"

CONF_NOTIFY = "notify"
"""A phone sub-entry's notification rules (a dict of the seven keys below)."""
TO = "to"
"""The mobile app notify entity the notification is sent to."""
WHEN = "when"
"""`away` (only when this phone is away) or `always`."""
HOME = "home"
"""The entity that tells whether the phone is home."""
LOCKS = "locks"
"""The lock entry ids that notify this phone. Missing or empty: no lock."""
ACTIONS = "actions"
"""`locked` and / or `unlocked`. Never stored empty; missing: both."""
METHODS_KEY = "methods"
"""The methods that notify. Missing or empty: every method."""
PEOPLE = "people"
"""The names that notify, and `no_name` for nobody. Missing or empty: everyone."""

KEYS = (TO, WHEN, HOME, LOCKS, ACTIONS, METHODS_KEY, PEOPLE)

WHEN_AWAY = "away"
WHEN_ALWAYS = "always"
ACTION_LOCKED = "locked"
ACTION_UNLOCKED = "unlocked"
ACTION_CHOICES = (ACTION_LOCKED, ACTION_UNLOCKED)
HOME_STATES = ("home", "on")
"""The home entity's states that mean home. Anything else, a missing entity
included, means away."""


@dataclass(frozen=True)
class Phone:
    """One phone that may be notified, as its sub-entry holds it."""

    subentry_id: str
    title: str
    to: str
    when: str
    home: str | None
    locks: tuple[str, ...]
    actions: tuple[str, ...]
    methods: tuple[str, ...]
    people: tuple[str, ...]


def method_choices(with_auto_unlock: bool) -> tuple[str, ...]:
    """The methods the form offers: every method, Auto Unlock only where it
    can happen."""
    return tuple(m for m in METHODS if with_auto_unlock or m != "auto_unlock")


def _texts(value: Any) -> tuple[str, ...]:
    """A stored list as a tuple of non-empty texts, one text as itself
    (as the form reads it, `automation_feed.listed`); anything else as
    none."""
    if isinstance(value, str):
        value = (value,)
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(v for v in value if isinstance(v, str) and v)


def _phone(sub: Any) -> Phone | None:
    """A phone sub-entry's rules, or None when it has none to send by."""
    data = getattr(sub, "data", None)
    if not isinstance(data, Mapping):
        return None
    notify = data.get(CONF_NOTIFY)
    if not isinstance(notify, Mapping):
        return None
    to = notify.get(TO)
    if not isinstance(to, str) or not to:
        return None
    home = notify.get(HOME)
    actions = _texts(notify.get(ACTIONS)) or ACTION_CHOICES
    return Phone(
        subentry_id=str(getattr(sub, "subentry_id", "")),
        title=str(getattr(sub, "title", "")),
        to=to,
        when=WHEN_ALWAYS if notify.get(WHEN) == WHEN_ALWAYS else WHEN_AWAY,
        home=home if isinstance(home, str) and home else None,
        locks=_texts(notify.get(LOCKS)),
        actions=actions,
        methods=_texts(notify.get(METHODS_KEY)),
        people=_texts(notify.get(PEOPLE)),
    )


def _is_paddock(entry: Any) -> bool:
    data = getattr(entry, "data", None)
    return isinstance(data, Mapping) and data.get(CONF_KIND) == PADDOCK_KIND


def phones(hass: Any) -> list[Phone]:
    """Every phone of the Paddock that has somewhere to send to: the phone
    sub-entries of the Paddock entry (not ignored, not disabled) whose
    `notify` holds a `to`. Anything of another shape is skipped."""
    found: list[Phone] = []
    for entry in hass.config_entries.async_entries(DOMAIN):
        if not _is_paddock(entry):
            continue
        if getattr(entry, "source", None) == "ignore" or getattr(entry, "disabled_by", None):
            continue
        for sub in (getattr(entry, "subentries", None) or {}).values():
            if getattr(sub, "subentry_type", None) != SUBENTRY_PHONE:
                continue
            phone = _phone(sub)
            if phone is not None:
                found.append(phone)
    return found


def wants_method(phone: Phone, methods: Iterable[str]) -> bool:
    """Whether the phone's method list is empty or holds one of `methods`."""
    return not phone.methods or bool(set(methods) & set(phone.methods))


def refusal(hass: Any, phone: Phone, *, locked: bool | None, methods: tuple[str, ...],
            user: Any, people: Iterable[str], former: Iterable[str] = ()) -> str | None:
    """None when this phone gets the notification, else why not, in one
    word: `direction`, `method`, `people` or `home`. The lock is judged by
    the caller. `locked` None (a jam, a record that moved no bolt) passes the
    direction. `methods` is the going out's method, or the candidates of a
    notification that names a person and no method. The people are compared
    as the door trigger's Who compares them, on the same values, the slot's
    former names (`former`, rework #108) included."""
    if locked is not None:
        action = ACTION_LOCKED if locked else ACTION_UNLOCKED
        if action not in phone.actions:
            return "direction"
    if not wants_method(phone, methods):
        return "method"
    if phone.people:
        method = methods[0] if len(methods) == 1 else "other"
        record = door_record(entry_id="", lock_name=None, lock_entity_id=None,
                             sensor_entity_id=None, locked=bool(locked), method=method,
                             user=user, people=people)
        if not who_matches(record["user"], record["people"], phone.people, former):
            return "people"
    if phone.when != WHEN_ALWAYS:
        state = hass.states.get(phone.home) if phone.home else None
        if state is not None and state.state in HOME_STATES:
            return "home"
    return None


def cleaned(user_input: Mapping[str, Any], lock_ids: Iterable[str]) -> dict[str, Any]:
    """The `notify` dict a form stores: only the known keys, the locks cut
    to those that exist now, the methods to the known ones, empty lists left
    out."""
    out: dict[str, Any] = {}
    to = user_input.get(TO)
    if isinstance(to, str) and to:
        out[TO] = to
    out[WHEN] = WHEN_ALWAYS if user_input.get(WHEN) == WHEN_ALWAYS else WHEN_AWAY
    home = user_input.get(HOME)
    if isinstance(home, str) and home:
        out[HOME] = home
    existing = set(lock_ids)
    locks = [lock for lock in _texts(user_input.get(LOCKS)) if lock in existing]
    if locks:
        out[LOCKS] = list(dict.fromkeys(locks))
    picked = set(_texts(user_input.get(ACTIONS)))
    actions = [a for a in ACTION_CHOICES if a in picked]
    if actions:
        out[ACTIONS] = actions
    chosen = set(_texts(user_input.get(METHODS_KEY)))
    methods = [m for m in METHODS if m in chosen]
    if methods:
        out[METHODS_KEY] = methods
    people = list(dict.fromkeys(p.strip() for p in _texts(user_input.get(PEOPLE)) if p.strip()))
    if people:
        out[PEOPLE] = people
    return out
