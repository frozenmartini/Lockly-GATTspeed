"""Diagnostics, written on the assumption they will be pasted into a public
issue -- because that is what they are for.

Nothing owner-specific leaves this function. The BLE address is redacted along
with the credentials: a MAC is not a secret in the cryptographic sense, but it
is owner-specific, and this integration's rule is that owner-specific material
does not reach a public repository.

The lock's own state is emitted through `Status.to_log()`, which is a
safe-by-construction projection -- the nonce is excluded there rather than
filtered here, so a field added to `Status` later cannot leak by default.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_ADDRESS, CONF_EMAIL
from homeassistant.core import HomeAssistant

from .account import account_key
from .const import (
    CONF_APP_NAME,
    CONF_CREDENTIAL_NAMES,
    CONF_DOOR_CONTACT,
    CONF_NOTIFY_PHONES,
    CONF_HOUSE_CODE,
    CONF_LOCK_NAME,
    CONF_LOCK_UUID,
    CONF_MASTER_CODE,
    CONF_PASSWORD_HASH,
    CONF_PROPERTY_ID,
    CONF_REPORT_EPISODE,
    CONF_REPORT_LABEL,
    CONF_USER_NAMES,
    DOMAIN,
)
from .models import LocklyGattspeedConfigEntry
from .paddock import is_lock, is_paddock, phones
from .report_mask import mask_mac
from .sidecar_card import CONF_BOARD_ROLE, is_old_sidecar_card, is_sidecar_entry

TO_REDACT = {
    CONF_ADDRESS, CONF_MASTER_CODE, CONF_LOCK_UUID, CONF_HOUSE_CODE,
    CONF_EMAIL, CONF_PASSWORD_HASH, CONF_USER_NAMES, CONF_CREDENTIAL_NAMES,
    # A household's name for a door is a house value, as the door contact is.
    CONF_APP_NAME,
    # The lock's Bluetooth name ends in part of its serial (the model stays).
    CONF_LOCK_NAME,
    # The door contact's entity id names a room and a door in this house.
    CONF_DOOR_CONTACT,
    # A phone's notify entity id is built from the phone's name, usually a
    # person's (rework #70).
    CONF_NOTIFY_PHONES,
    # The Report Log's episode is its file's name: no file name reaches a
    # dump (`report` below says whether one is on).
    CONF_REPORT_EPISODE,
    # The Lockly home's id is the owner's; the not-loaded path dumps `data`.
    CONF_PROPERTY_ID,
    # The retired radio choice (a radio's address). Nothing writes or reads it
    # now, but an entry from somewhere else could still hold it, and the
    # not-loaded path below dumps `data` and `options` (MS3-47). A literal,
    # because the constant is gone.
    "preferred_source",
}


def _runtime(entry: Any) -> Any:
    """`entry.runtime_data`, or None for an entry that is not loaded: a real
    unloaded entry raises on the access, and the test harness gives None."""
    try:
        return entry.runtime_data
    except AttributeError:
        return None


def _radio(value: Any) -> str | None:
    """A radio's name for a dump. `link.radio` is the radio's name, but it can
    be the raw source when a holder has no scanner, and a local adapter's
    source is its Bluetooth MAC: masked, so none reaches a public issue."""
    return None if not value else mask_mac(str(value))


def _board_block(card: Any) -> dict[str, Any]:
    """One board on the Sidecar card. No board MAC and no lock address:
    owner-specific, and not needed to tell whether the board works."""
    board = card.board
    return {"online": card.online,
            "actions": sorted(board.services) if board else [],
            # Whether the board is at a door with no lock, which is what it
            # last said it is ("lock" or "phones"; None until it says).
            "serves_no_lock": card.serves_no_lock,
            "role": card.entry.options.get(CONF_BOARD_ROLE),
            "watching_a_lock": card.watched() is not None,
            "locks_here": len(card.locks_here()),
            "locks_chosen": len(card.chosen_locks()),
            "status": {k: v for k, v in (card.status or {}).items() if k != "lock"}}


def _lock_row(index: int, entry: Any, this: Any, shared: bool) -> dict[str, Any]:
    """One lock, anonymously: its place in the list, never its id, title,
    address or account. `radio_now` is the radio carrying the link this
    moment (null when it is not connected); `radio_last` is the last radio
    that carried it, kept after the link is let go."""
    runtime = _runtime(entry)
    link = getattr(runtime, "link", None)
    connected = bool(link is not None and link.connected)
    last = None if link is None else _radio(link.radio)
    return {
        "index": index,
        "this_lock": entry is this,
        "loaded": link is not None,
        "connected_now": connected,
        "radio_now": last if connected else None,
        "radio_last": last,
        "account_shared": shared,
    }


def _locks_summary(hass: HomeAssistant, entry: Any) -> dict[str, Any]:
    """The configured locks and how each stands: an allow-list, built field by
    field. Paddock and Sidecar entries are not locks and are not counted. Never
    the email, the account key, a token or a path: `account_shared` only says
    whether another lock entry signs in with the same account."""
    locks = [e for e in hass.config_entries.async_entries(DOMAIN) if is_lock(e)]
    if is_lock(entry) and all(e is not entry for e in locks):
        locks.append(entry)
    keys = [account_key(e.data.get(CONF_EMAIL)) if e.data.get(CONF_EMAIL) else None
            for e in locks]
    rows = [_lock_row(i, e, entry, key is not None and keys.count(key) > 1)
            for i, (e, key) in enumerate(zip(locks, keys), start=1)]
    return {"configured": len(locks), "locks": rows}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: LocklyGattspeedConfigEntry
) -> dict[str, Any]:
    if is_paddock(entry):
        # A count only. A phone's name is usually a person's, and its key
        # follows that person's phone.
        return {"kind": "paddock", "phones": len(phones(entry))}
    if is_sidecar_entry(entry):
        cards = getattr(getattr(entry, "runtime_data", None), "cards", None)
        if not isinstance(cards, dict):
            # A card from before the boards moved into one card, refused at
            # setup, or a card not loaded: nothing runs to describe.
            return {"kind": "sidecar", "old_card": is_old_sidecar_card(entry)}
        return {"kind": "sidecar", "boards": [_board_block(card) for card in cards.values()]}
    runtime = _runtime(entry)
    summary = _locks_summary(hass, entry)
    if runtime is None or getattr(runtime, "link", None) is None:
        # Not loaded (disabled, or setup failed): what can be said without a
        # link, and never an exception where the person is asking for help.
        return {
            "entry": async_redact_data(dict(entry.data), TO_REDACT),
            "options": async_redact_data(dict(entry.options), TO_REDACT),
            "loaded": False,
            "summary": summary,
        }
    link = runtime.link
    caps = link.caps
    last_radio = _radio(link.radio)
    return {
        "loaded": True,
        "summary": summary,
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "options": async_redact_data(dict(entry.options), TO_REDACT),
        "link": {
            "connected": link.connected,
            # Beside `connected`, what the manager is doing: `connected`
            # false with nothing working and no window is the resting state;
            # a window open says the link is being kept for more work.
            "active_work": list(link.active_work),
            "window_open": link.window_open,
            "available": link.available,
            "rssi": link.rssi,
            # The radio's *name*, never its source: a local adapter's source
            # is the adapter's MAC, and a diagnostics dump is the one thing
            # here people paste into a public issue (`_radio` masks it).
            # `link.radio` is only ever the last radio that carried the link,
            # kept after it is let go, so it is `radio_now` only while
            # connected; the other is always `radio_last`.
            "radio_now": last_radio if link.connected else None,
            "radio_last": last_radio,
            "keepalives": link.keepalives,
            "unsolicited_notifications": link.unsolicited,
            "auth_failures": link.auth_failures,
            "command_unconfirmed": link.unconfirmed,
            "transition": link.transition,
            "assumed_locked": link.assumed_locked,
        },
        "model": None
        if caps is None
        else {
            "lock_type": caps.lock_type,
            "model": caps.model,
            "provenance": caps.provenance.value,
            "motor_opcode": f"0x{caps.motor_opcode():02X}",
            "supports_timestamp": caps.supports_timestamp,
            "aes_encrypt_f0": caps.aes_encrypt_f0,
        },
        "status": None if link.status is None else link.status.to_log(),
        # Phase 11.3. Slot numbers and open types only -- there is no code,
        # name or key material in a log record.
        "activity": {
            "cursor": None if link._cursor is None else link._cursor.to_log(),
            "last_log_read": link.last_log_read,
            "recent": [a.to_log() for a in link.activity],
            "backlog_lock_local": link.backlog,
        },
        # Deliberately not the filename: it is named after the BLE
        # address, which is redacted three lines up. The local file may
        # carry it -- it never leaves the machine -- but a diagnostics
        # dump is written to be pasted into a public issue.
        # Whether a Report Log is on, and the lock's name in its files. No
        # path and no file name: the folder is the person's, and they attach
        # the file themselves.
        "report": {
            "active": bool(entry.options.get(CONF_REPORT_EPISODE)),
            "label": entry.options.get(CONF_REPORT_LABEL) or None,
        },
        "logs": {
            "enabled": runtime.logs.enabled,
            "records_written": runtime.logs.written,
            "records_dropped": runtime.logs.dropped,
        },
    }
