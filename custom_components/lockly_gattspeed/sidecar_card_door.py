"""Which door a GATTspeed Sidecar is at: its lock, or the door's contact;
and where its boards are kept.

Part of the Sidecar's card (`sidecar_card.py`), kept in a file of its own.
Here are the rules every reader of "which lock is at this board's door"
goes through: the card itself, its Lock select, the radio line's Sidecar
tier, Auto Unlock's admission and the Paddock's doors. A card serves the
lock chosen on it, else the house's only lock (`locks_at`); a card whose
board serves no lock (`serves_no_lock`) has no lock at its door and
chooses the door's contact instead (`card_door`, `door_choices`).

Every board is a sub-entry of the one Sidecar card (owner, 2026-12-20: one
"Sidecar" card, each board inside it). A reader gets a board as a
`SidecarBoard`, a small read-only view with the names a board's own card had
(`data`, `options`, `title`, `entry_id`, `disabled_by`, `state`,
`runtime_data`), from `boards` or `enabled_cards`. A view never goes to the
kind tests (`is_lock`, `is_paddock`, `is_sidecar_entry`): its data has no
kind. The card's keys (`SIDECAR_KIND`, `CONF_SIDECAR_SOURCE`, `CONF_LOCKS`,
`CONF_BOARD_ROLE`) are here too, because these rules read them.
`sidecar_card.py` binds every public name of this file again, so
`sidecar_card.X` reads as it always did and no reader has to know which
file holds a name.

Nothing here talks to a board or sends anything to a lock: it reads the
config entries, each card's locks and whether its board is online, and
the door contacts' states. `SidecarBoard.update` writes a board's choices.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant

from .const import CONF_DOOR_CONTACT, DOMAIN, DOOR_CONTACT_DEVICE_CLASSES
from .paddock_kinds import CONF_KIND, is_lock
from .sidecar import is_sidecar, sidecar_for
from .sidecar_capability import ROLE_LOCK


SIDECAR_KIND = "sidecar"

SIDECAR_UNIQUE_ID = "sidecar"
"""One Sidecar card per house, so its `unique_id` is fixed."""

SIDECAR_TITLE = "Sidecar"
"""The card's title (owner, 2026-12-20: "Sidecar")."""

SUBENTRY_BOARD = "board"
"""A board on the Sidecar card: one sub-entry each, added with **Add
Sidecar**. Its title is the board's name, its unique id the board's source,
and its data holds the source and the board's three choices."""

CONF_SIDECAR_SOURCE = "sidecar_source"
"""The board, as `sidecar:<board MAC>`: the same value a lock stores when it
picks this board as its radio. Also the board's sub-entry's unique id."""

CONF_LOCKS = "locks"
"""In a board's data: the entry id of the lock at this board's door, as a list of
one (owner, 2026-10-01; one Sidecar, one lock since rework #27). Only its
first is read (`chosen_lock_ids`)."""

CONF_BOARD_ROLE = "board_role"
"""In a board's data: what the board last said it is in its `lockly_rssi` replies,
"lock" or "phones". Written by the card, never by
hand, and the only thing that says whether the board serves a lock
(`serves_no_lock`). A configuration and display hint only: Auto Unlock's
admission reads what the board said on the connection it has now
(`SidecarCard.evidence`, Step G), never this. `ROLE_LOCK` is
`sidecar_capability`'s."""


def is_sidecar_entry(entry: Any) -> bool:
    """Whether a config entry is the Sidecar card rather than a lock. Never
    given a board's view: its data has no kind."""
    return entry.data.get(CONF_KIND) == SIDECAR_KIND


def is_old_sidecar_card(entry: Any) -> bool:
    """Whether a config entry is a Sidecar card from before the boards moved
    into one card: one board's own card, its source in its data. It refuses
    to set up (owner, 2026-12-20: "I'll delete and re add"; no migration)."""
    return is_sidecar_entry(entry) and CONF_SIDECAR_SOURCE in entry.data


class SidecarBoard:
    """One board on the Sidecar card, read the way a board's own card was:
    `data` is the board's sub-entry's data (one mapping: its source and its
    three choices), `options` the same without the source (the choices a
    board's own card kept in its options), `title` its name, `entry_id` its
    sub-entry id, `disabled_by` and `state` the card's, `runtime_data` this
    board's `SidecarCard` (None while it has none). `entry` and `subentry`
    are the two it wraps. Two views of one board are equal.

    Home Assistant changes a sub-entry in place, so a view always reads the
    board as it is now. It writes only through `update`."""

    __slots__ = ("entry", "subentry")

    def __init__(self, entry: Any, subentry: Any) -> None:
        self.entry = entry
        self.subentry = subentry

    @property
    def data(self) -> Mapping[str, Any]:
        return self.subentry.data

    @property
    def options(self) -> Mapping[str, Any]:
        return {k: v for k, v in self.subentry.data.items() if k != CONF_SIDECAR_SOURCE}

    @property
    def title(self) -> str:
        return self.subentry.title

    @property
    def entry_id(self) -> str:
        return self.subentry.subentry_id

    @property
    def subentry_id(self) -> str:
        return self.subentry.subentry_id

    @property
    def disabled_by(self) -> Any:
        return getattr(self.entry, "disabled_by", None)

    @property
    def state(self) -> Any:
        return getattr(self.entry, "state", None)

    @property
    def runtime_data(self) -> Any:
        cards = getattr(getattr(self.entry, "runtime_data", None), "cards", None)
        return cards.get(self.subentry_id) if isinstance(cards, dict) else None

    @property
    def deleted(self) -> bool:
        """The board was deleted from the card, and the card's reload has not
        run yet."""
        return self.subentry_id not in (getattr(self.entry, "subentries", None) or {})

    def update(self, hass: HomeAssistant, **changes: Any) -> bool:
        """Write `changes` into the board's data, a `None` removing its key.
        False, and nothing written, when the board was deleted (Home
        Assistant would raise) or nothing changed."""
        if self.deleted:
            return False
        data = dict(self.subentry.data)
        for key, value in changes.items():
            if value is None:
                data.pop(key, None)
            else:
                data[key] = value
        return bool(hass.config_entries.async_update_subentry(
            self.entry, self.subentry, data=data))

    def __eq__(self, other: object) -> bool:
        return (isinstance(other, SidecarBoard)
                and other.entry is self.entry and other.subentry_id == self.subentry_id)

    def __hash__(self) -> int:
        return hash((id(self.entry), self.subentry_id))

    def __repr__(self) -> str:
        return f"SidecarBoard({self.subentry_id!r})"


def card_boards(entry: Any) -> list[SidecarBoard]:
    """The boards on one Sidecar card, in the card's order. None on an old
    card: its board is its own data, never a sub-entry."""
    return [SidecarBoard(entry, sub)
            for sub in (getattr(entry, "subentries", None) or {}).values()
            if getattr(sub, "subentry_type", None) == SUBENTRY_BOARD]


def boards(hass: HomeAssistant) -> list[SidecarBoard]:
    """Every board on the Sidecar card, enabled or not; none without a card."""
    return [board for entry in hass.config_entries.async_entries(DOMAIN)
            if is_sidecar_entry(entry) for board in card_boards(entry)]


def serves_no_lock(entry: Any) -> bool:
    """Whether a Sidecar's card serves no lock: the board said it is a
    phones-only board (`CONF_BOARD_ROLE`). A board that has not said, or an
    older one that cannot, serves a lock. A board that says "phones" wins
    over any lock chosen before.

    Such a card has no lock at its door: none chosen, none watched, never a
    radio for a lock (owner, 2026-10-04: one firmware, with a lock or
    without). Its Lock select chooses the door's contact instead."""
    role = entry.options.get(CONF_BOARD_ROLE)
    return role is not None and role != ROLE_LOCK


def sidecar_serves_no_lock(hass: HomeAssistant, source: str | None) -> bool:
    """Whether the Sidecar named by `source` (`sidecar:<MAC>`) is a board
    that serves no lock. No such board: False."""
    if not source:
        return False
    for board in boards(hass):
        if board.data.get(CONF_SIDECAR_SOURCE) == source:
            return serves_no_lock(board)
    return False


def enabled_cards(hass: HomeAssistant) -> list[SidecarBoard]:
    """Every board on a Sidecar card the person has not disabled. Home
    Assistant lists disabled entries too unless asked not to, and a disabled
    card's boards serve no door (owner, 2026-10-05: a card disabled for a
    one-Sidecar test still counted as a covered door). A board on its own is
    never disabled: to take one out, delete it from the card and add it again
    later (owner, 2026-12-20)."""
    return [board for board in boards(hass) if not board.disabled_by]


def card_door(entry: Any) -> str | None:
    """The door contact chosen in a Sidecar's Lock select, for a card that
    serves no lock. A card with a lock has its lock's door instead, so None."""
    if not serves_no_lock(entry):
        return None
    return entry.options.get(CONF_DOOR_CONTACT) or None


def _contact_name(hass: HomeAssistant, entity_id: str) -> str:
    """A door contact by its name, else its entity id."""
    state = hass.states.get(entity_id)
    name = getattr(state, "attributes", {}).get("friendly_name") if state is not None else None
    return str(name) if name else entity_id


def door_choices(hass: HomeAssistant, card: Any) -> dict[str, str]:
    """The door contacts a Sidecar's card that serves no lock may choose in
    its Lock select, each under its name -> its entity id, in name order
    (owner, 2026-11-17: "Use sidecar lock selection dropdown to choose a door
    contact"). Every binary sensor whose device class is a door, an opening
    or a garage door, leaving out one that is a lock's door contact (a lock's
    door is set on the lock) and one another Sidecar's card has chosen. Two
    with one name get their entity id beside it, so the list never holds the
    same option twice.

    The contact this card has saved is always in the list, under its name,
    even when it would be left out now or is not there at all, so the select
    still shows what is chosen. `card` is the board (`SidecarBoard`)."""
    taken: set[str] = set()
    for other in hass.config_entries.async_entries(DOMAIN):
        if is_lock(other):
            taken.update(c for c in (other.options.get(CONF_DOOR_CONTACT),
                                     other.data.get(CONF_DOOR_CONTACT)) if c)
    for other in boards(hass):
        if other.entry_id != card.entry_id and other.options.get(CONF_DOOR_CONTACT):
            taken.add(other.options[CONF_DOOR_CONTACT])
    saved = card.options.get(CONF_DOOR_CONTACT) or None
    found = {
        state.entity_id: _contact_name(hass, state.entity_id)
        for state in hass.states.async_all("binary_sensor")
        if state.attributes.get("device_class") in DOOR_CONTACT_DEVICE_CLASSES
        and state.entity_id not in taken
    }
    if saved:
        found[saved] = _contact_name(hass, saved)
    counts = Counter(found.values())
    labels = {(f"{name} ({entity_id})" if counts[name] > 1 else name): entity_id
              for entity_id, name in found.items()}
    return dict(sorted(labels.items(), key=lambda item: (item[0].casefold(), item[0])))


@dataclass(frozen=True)
class LockChoice:
    """A lock entry, as the card needs it."""

    entry_id: str
    title: str
    address: str


def lock_choices(hass: HomeAssistant) -> list[LockChoice]:
    """Every lock set up in Lockly GATTspeed, loaded or not."""
    found = []
    for entry in hass.config_entries.async_entries(DOMAIN):
        if not is_lock(entry):
            continue
        found.append(LockChoice(entry.entry_id, entry.title,
                                entry.data.get(CONF_ADDRESS, "")))
    return found


def sidecars_serving(hass: HomeAssistant, address: str) -> list[str]:
    """The `sidecar:<MAC>` source of every Sidecar that is online and has the
    lock at `address` among its card's locks (`SidecarCard.locks_here`). A
    Sidecar serving another door is never one of them. A Sidecar that serves
    no lock has no locks here, so it is never one of them either.

    The one answer to "which Sidecars may carry this lock?". Never raises: a
    card is not ours to break."""
    found: list[str] = []
    for board in boards(hass):
        card = board.runtime_data
        here = getattr(card, "locks_here", None)
        source = getattr(card, "source", None)
        if not callable(here) or not is_sidecar(source):
            continue
        try:
            locks = here()
        except Exception:  # noqa: BLE001
            continue
        if (any(str(getattr(lock, "address", "")).upper() == address.upper()
                for lock in locks)
                and sidecar_for(hass, source) is not None):
            found.append(source)
    return found


def chosen_locks(hass: HomeAssistant, entry: Any) -> list[LockChoice]:
    """The locks chosen on a Sidecar's card, still set up, in order."""
    by_id = {lock.entry_id: lock for lock in lock_choices(hass)}
    return [by_id[i] for i in chosen_lock_ids(entry) if i in by_id]


def locks_at(hass: HomeAssistant, entry: Any) -> list[LockChoice]:
    """The lock(s) at a Sidecar's door: those chosen on its card; otherwise
    the house's only lock. Several and no way to tell: none, rather than a
    guess (MS3-39: a Sidecar serves the locks its card names, and nothing
    else; the radio a lock once picked no longer exists).

    The one rule for "which locks is this Sidecar at?": the card's own
    signal and the radio line's Sidecar tier use it, and so does
    the Paddock's door (refactor sweep 2026-10-03: the Paddock had a rule of
    its own that skipped the radio rename and the only-lock fallback). At
    most one: one Sidecar, one lock (rework #27). A card that serves no lock
    has none here: never the radio's locks, never the house's only lock
    (owner, 2026-10-04)."""
    if serves_no_lock(entry):
        return []
    if chosen := chosen_locks(hass, entry):
        return chosen
    locks = lock_choices(hass)
    return locks[:1] if len(locks) == 1 else []


def lock_here(hass: HomeAssistant, entry: Any) -> tuple[LockChoice | None, str]:
    """The lock a Sidecar's card follows (`locks_at`'s first, or None) and
    why, for the `sidecar_lock_here` record (Step B #43): `serves_no_lock`,
    `chosen`, `chosen_lock_gone` (the chosen lock's entry was removed: an
    unloaded, failed or disabled one is still listed, so still `chosen`),
    `no_lock` (the house has none), `only_lock`, or `none_two_locks` (two or
    more, none chosen). The lock always comes from `locks_at`, so this
    explains the one rule and never makes a second one."""
    here = locks_at(hass, entry)
    lock = here[0] if here else None
    if serves_no_lock(entry):
        return lock, "serves_no_lock"
    if chosen_locks(hass, entry):
        return lock, "chosen"
    if chosen_lock_ids(entry):
        return lock, "chosen_lock_gone"
    count = len(lock_choices(hass))
    if count == 0:
        return lock, "no_lock"
    return lock, "only_lock" if count == 1 else "none_two_locks"


def chosen_lock_ids(entry: Any) -> list[str]:
    """The entry id chosen on a Sidecar's card, as a list of at most one:
    `CONF_LOCKS`'s first. None on a card that serves no lock, whatever was
    chosen before."""
    if serves_no_lock(entry):
        return []
    ids = entry.options.get(CONF_LOCKS)
    if isinstance(ids, list):
        return [str(i) for i in ids if i][:1]
    return []
