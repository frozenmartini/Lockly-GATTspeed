"""The Paddock's doors: which doors it watches, and which Sidecar card and lock
are on each.

The watched doors are each enabled GATTspeed Sidecar card's door and no others
(`watched_doors`): the door contact of the lock the card serves or, on a card
that serves no lock, the contact chosen in its Lock select. The functions here
go from a door to its card, its lock and the names and sources its board's
readings carry. `door_cards` is what the doors are built from; when it
changes, `async_check_paddock_doors` reloads the Paddock, which takes its doors
at setup only.

Moved here from `paddock.py` word for word (rework #89). The functions that need
`sidecar_card` import it inside themselves, as they did there: `sidecar_card`
imports the Paddock's modules at its own top.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from homeassistant.core import HomeAssistant, callback

from .const import CONF_DOOR_CONTACT, DOMAIN
from .logs import Logs
from .paddock_board_feed import BOARD_FEEDS
from .paddock_kinds import is_lock, is_paddock


def watched_doors(hass: HomeAssistant) -> list[str]:
    """The doors the Paddock watches: each enabled Sidecar card's door, and
    no other (owner, 2026-11-17, rework #34). A card that serves a lock gives
    that lock's door contact (`_card_first_lock_door`); a card that serves
    no lock gives the contact chosen in its Lock select
    (`sidecar_card.card_door`). A card with neither is on no door.

    Read at the Paddock's setup. A lock's door contact or a Sidecar card's
    door changing reloads the Paddock itself (`async_check_paddock_doors`).
    """
    from .sidecar_card import card_door, enabled_cards

    doors = {card_door(card) or _card_first_lock_door(hass, card)
             for card in enabled_cards(hass)}
    return sorted(d for d in doors if d)


def _lock_on_door(hass: HomeAssistant, door: str) -> Any:
    """The lock entry whose door contact `door` is, or None."""
    return next((e for e in hass.config_entries.async_entries(DOMAIN)
                 if is_lock(e) and e.options.get(CONF_DOOR_CONTACT) == door), None)


def sidecar_doors_of(hass: HomeAssistant, doors: Iterable[str]) -> list[str]:
    """Those of `doors` that have a GATTspeed Sidecar card on them."""
    return [d for d in doors if _door_sidecar_card(hass, d) is not None]


def _door_sidecar_card(hass: HomeAssistant, door: str) -> Any:
    """The GATTspeed Sidecar card on a door: the Sidecar of the lock whose
    door contact it is; else a card that serves no lock with this door on
    its own card. None for a lock with no Sidecar."""
    from .sidecar_card import card_door, enabled_cards

    lock = _lock_on_door(hass, door)
    if lock is not None and (card := _sidecar_card_on(hass, lock)) is not None:
        return card
    return next((e for e in enabled_cards(hass) if card_door(e) == door), None)


def _lock_door(hass: HomeAssistant, lock_id: str) -> str | None:
    """A lock entry's door contact, or None."""
    entry = hass.config_entries.async_get_entry(lock_id)
    return (entry.options.get(CONF_DOOR_CONTACT) or None) if entry is not None else None


def _card_first_lock_door(hass: HomeAssistant, card: Any) -> str | None:
    """The door contact of a Sidecar card's first lock (`locks_at`, the
    card's own rule; `SidecarCard.watched` is the same lock), or None."""
    from .sidecar_card import locks_at

    first = next(iter(locks_at(hass, card)), None)
    return _lock_door(hass, first.entry_id) if first is not None else None


def _sidecar_card_on(hass: HomeAssistant, lock: Any) -> Any:
    """The GATTspeed Sidecar card on a lock's door: a card that has chosen
    this lock (*Lock*) first, else one whose locks
    (`sidecar_card.locks_at`, the card's own rule) include it."""
    from .sidecar_card import chosen_lock_ids, enabled_cards, locks_at

    cards = enabled_cards(hass)
    for card in cards:
        if lock.entry_id in chosen_lock_ids(card):
            return card
    for card in cards:
        if any(here.entry_id == lock.entry_id for here in locks_at(hass, card)):
            return card
    return None


def _door_card_of(hass: HomeAssistant, source: str) -> Any:
    """The enabled Sidecar card whose board has the canonical `source`
    (`sidecar:<MAC>`), or None. By source only (Step G): a board's display
    name is a label two cards may share, never an identity."""
    from .auto_unlock_guard import canonical_source
    from .sidecar_card import CONF_SIDECAR_SOURCE, enabled_cards

    for card in enabled_cards(hass):
        if canonical_source(card.data.get(CONF_SIDECAR_SOURCE)) == source:
            return card
    return None


def _door_cards(hass: HomeAssistant, sidecar_doors: list | None,
                serving_a_lock: bool = False, lockless: bool = False) -> list[Any]:
    """The Sidecar cards on the watched doors, in door order. With
    `serving_a_lock`, only those whose card serves a lock; with `lockless`,
    only those whose card serves none."""
    from .sidecar_card import serves_no_lock

    cards = [c for c in (_door_sidecar_card(hass, door) for door in sidecar_doors or [])
             if c is not None]
    if serving_a_lock:
        cards = [c for c in cards if not serves_no_lock(c)]
    if lockless:
        cards = [c for c in cards if serves_no_lock(c)]
    return cards


def _door_boards(hass: HomeAssistant, sidecar_doors: list | None) -> set[str]:
    """The names and sources of the Sidecars on the watched doors: a feed
    reading carries both, and the source survives a rename."""
    from .sidecar_card import CONF_SIDECAR_SOURCE

    cards = _door_cards(hass, sidecar_doors)
    return ({c.title for c in cards} | {c.data.get(CONF_SIDECAR_SOURCE) for c in cards}) - {None}


def _door_sources(hass: HomeAssistant, sidecar_doors: list | None,
                  serving_a_lock: bool = False, lockless: bool = False) -> dict[str, Any]:
    """The canonical source (`sidecar:<MAC>`) of each Sidecar on the
    watched doors -> its card entry. The identity a feed reading carries and
    the controller judges by; a display name is never one."""
    from .auto_unlock_guard import canonical_source
    from .sidecar_card import CONF_SIDECAR_SOURCE

    found: dict[str, Any] = {}
    for card in _door_cards(hass, sidecar_doors, serving_a_lock, lockless):
        source = canonical_source(card.data.get(CONF_SIDECAR_SOURCE))
        if source is not None:
            found.setdefault(source, card)
    return found


def _lock_door_sources(hass: HomeAssistant, sidecar_doors: list | None) -> dict[str, Any]:
    """The door boards configured to serve a lock, by canonical source:
    the boards the arrival presses are built for (Step G: configured, not
    admitted -- the controller admits each one reading by reading)."""
    return _door_sources(hass, sidecar_doors, serving_a_lock=True)


def _lockless_door_sources(hass: HomeAssistant, sidecar_doors: list | None) -> dict[str, Any]:
    """The door boards whose card serves no lock, by canonical source: their
    readings reach the presses only as another board's value."""
    return _door_sources(hass, sidecar_doors, lockless=True)


def _boards_on_door(hass: HomeAssistant, door: str) -> set[str]:
    """Every name a door's Sidecar's readings can carry -- its card's title,
    its source, and its feed's name now -- for the presses' door opening.
    Empty for a door with no Sidecar card."""
    from .sidecar_card import CONF_SIDECAR_SOURCE

    card = _door_sidecar_card(hass, door)
    if card is None:
        return set()
    source = card.data.get(CONF_SIDECAR_SOURCE)
    feed = BOARD_FEEDS.get(source)
    return {card.title, source, feed.name if feed is not None else None} - {None}


def door_cards(hass: HomeAssistant, leaving: Any = None) -> tuple:
    """What the Paddock's doors are built from, sorted: one (source, the
    card's own door, serves no lock, chosen lock ids) per Sidecar card, from
    the cards' stored options; then one ("lock", entry id, door contact) per
    lock with a contact; then one ("only_lock", source, entry id) per card
    that follows the house's only lock with none chosen, which a lock added
    or removed changes (rework #115). The association matters even when
    several locks share a contact: moving a card's first lock to another
    contact changes its door. `leaving` is the Sidecar card being removed or
    disabled (every board on it is left out), or one board."""
    from .sidecar_card import (CONF_SIDECAR_SOURCE, card_door, chosen_lock_ids,
                               chosen_locks, enabled_cards, locks_at, serves_no_lock)

    staying = [e for e in enabled_cards(hass) if not _leaving(e, leaving)]
    cards = tuple(sorted(
        (str(e.data.get(CONF_SIDECAR_SOURCE) or ""), card_door(e), serves_no_lock(e),
         tuple(chosen_lock_ids(e)))
        for e in staying))
    locks = tuple(sorted(
        ("lock", e.entry_id, str(e.options.get(CONF_DOOR_CONTACT)))
        for e in hass.config_entries.async_entries(DOMAIN)
        if is_lock(e) and e.options.get(CONF_DOOR_CONTACT)))
    only = tuple(sorted(
        ("only_lock", str(e.data.get(CONF_SIDECAR_SOURCE) or ""), lock.entry_id)
        for e in staying if not chosen_locks(hass, e) for lock in locks_at(hass, e)))
    return cards + locks + only


def _leaving(board: Any, leaving: Any) -> bool:
    """Whether a board is `leaving`, or on the card that is."""
    return leaving is not None and (board == leaving or getattr(board, "entry", None) is leaving)


@callback
def async_check_paddock_doors(hass: HomeAssistant, logs: Logs | None,
                              leaving: Any = None,
                              pending: Iterable[str] = ()) -> None:
    """Reload every set-up Paddock whose Sidecar doors have changed since its
    setup: a card's door, its role (with a lock or without), its chosen
    locks, or the card itself, added or removed (lockless Sidecar,
    2026-10-04); or a lock's contact, or the lock itself (rework #115). The
    Paddock takes its doors at setup only.

    Logged `sidecar_door_paddock_reload` to `logs`, the card's or the
    lock's; to the Paddock's own logs file when None (a removed card's is
    closed by then, and a lock set up or removed names none).
    At startup the tuple is built from stored options on both sides, so
    nothing reloads. `pending` are Paddocks whose reload is already
    scheduled: their next setup reads the doors afresh, so they are left
    alone. A Paddock scheduled here is marked with the doors it reloads for,
    so a second check before that reload runs does not schedule another."""
    now = None
    for entry in hass.config_entries.async_entries(DOMAIN):
        data = getattr(entry, "runtime_data", None)
        if (not is_paddock(entry) or data is None or entry.entry_id in pending
                or getattr(data, "reload_scheduled", False)):
            continue
        before = getattr(data, "door_cards", None)
        if before is None:
            continue
        if now is None:
            now = door_cards(hass, leaving)
        if now == before:
            continue
        log = logs if logs is not None else getattr(data, "logs", None)
        if log is not None:
            log("sidecar_door_paddock_reload", paddock=entry.entry_id,
                  old=[list(card) for card in before], new=[list(card) for card in now])
        data.door_cards = now
        hass.config_entries.async_schedule_reload(entry.entry_id)
