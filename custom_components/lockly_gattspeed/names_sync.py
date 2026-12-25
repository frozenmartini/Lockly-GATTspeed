"""A names sync: read the names in the Lockly app, for every lock on the
account (rework #108).

Pressed on a lock's Logbook page, the Logbook gear beneath the lock
(`LockComponentFlow.async_step_logbook`).
One sign-in and one fetch serve the whole account: the fetch already returns
every lock on it (`cloud.async_fetch_account_with_token`). Each loaded lock
entry whose lock is in the list, and which holds no other account's sign-in
(one with none saved is still the account's lock: the owner, 2026-12-13,
review r108), then gets, as the pressed lock always did: how it reaches Lockly (`lock_facts`), its name in the app
(`async_apply_app_name`), its PINs, fingerprints, eBadges and RFID cards and
its people (`async_replace`: Lockly's newer name wins over the user's, a slot
Lockly no longer lists goes). The phones' lists follow every shown name that
changed (`name_rename`), and each lock's entities re-read.

A lock entry that is not running is skipped: its stores are not in memory,
and a second store over the same file would race its own when it loads.

The pressed lock's errors are the page's (`errors`); a sibling's unreadable
names, or an error on it, are written in the logs file, named on the page's
result line, and fail nothing. The stored login goes
through the entry's shared token (`tokens`), so it signs in only when that
token is missing or refused. A stored login the server refuses is dropped and
raised in Repairs (`account.async_reject_login`), never retried; a typed one
signs in itself, and on success its token becomes the shared one.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from homeassistant.const import CONF_ADDRESS, CONF_EMAIL
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .account import account_key, facts_changes, lock_facts
from .account_signin import active_accounts, async_reject_saved_login, login_revision
from .cloud import (
    CREDENTIAL_KINDS,
    STEP_LOGIN,
    LockMembership,
    CloudAuthError,
    CloudError,
    async_fetch_account_with_token,
    async_login_hashed,
)
from .const import CONF_LOCK_UUID, DOMAIN
from .link_activity import names_by_credential_now
from .lock_name import async_apply_app_name
from .name_rename import async_apply_renames, is_lock
from .token_cache import LoginRejected, NoStoredLogin


@dataclass
class SyncResult:
    """What a sync did. `errors` are the pressed lock's (the page's);
    `this` its counts (people, or per kind on a lock that names by
    credential); `others` the names of the other locks updated, `partial`
    those Lockly sent no readable names for, `failed` those an error
    stopped, `skipped` those not running."""

    errors: dict[str, str] = field(default_factory=dict)
    this: Any = 0
    others: list[str] = field(default_factory=list)
    partial: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    outcome: str = "no attempt"
    verified_locks: tuple[str, ...] = ()
    membership_complete: bool = True
    token: str | None = field(default=None, repr=False)


def _uuid(value: Any) -> str:
    return str(value or "").lower().replace(":", "")


def _link(entry: Any) -> Any:
    return getattr(getattr(entry, "runtime_data", None), "link", None)


async def async_sync_names(hass: Any, entry: Any, email: str, password_hash: str, *,
                           typed: bool, tokens: Any, logs: Callable[..., Any]) -> SyncResult:
    """Sign in once, fetch the account, and apply it to the pressed lock and
    to every other loaded lock of the account. `logs` is the flow's
    `cloud-names` front; the caller closes it with `outcome`."""
    result = SyncResult()
    manager = active_accounts(hass)
    membership = LockMembership() if typed and manager is not None else None
    key = account_key(email)
    association = manager.key_for(entry) if manager is not None else None
    original_link = _link(entry)
    if association not in (None, key):
        result.errors = {"base": "account_changed"}
        return result
    revision = login_revision(hass, email)
    login = "typed" if typed else "stored"
    try:
        logs("signin_attempt", account_chars=len(email), login=login,
             shared_token=not typed and tokens is not None)
        session = async_get_clientsession(hass)
        typed_token = None
        if typed or tokens is None:
            typed_token = await async_login_hashed(session, email, password_hash)
            locks = await async_fetch_account_with_token(
                session, typed_token, email,
                **({"membership": membership} if membership is not None else {}),
            )
        else:
            locks = await tokens.async_call(
                lambda token: async_fetch_account_with_token(session, token, email))
    except LoginRejected as err:
        result.outcome = "rejected"
        logs("stored_login_rejected", cod=getattr(err.__cause__, "cod", None))
        result.errors = {"base": "stored_login_rejected"}
        return result
    except NoStoredLogin:
        result.outcome = "no stored login"
        logs("failed", error="NoStoredLogin", detail="no stored login")
        result.errors = {"base": "cloud_unreachable"}
        return result
    except CloudAuthError as err:
        result.outcome = "rejected"
        logs("rejected", error=str(err), login=login, step=err.step)
        if not typed and err.step == STEP_LOGIN:
            dropped = await async_reject_saved_login(
                hass, entry, email, password_hash, err.cod, revision)
            logs("stored_login_rejected", cod=err.cod, locks_dropped=dropped)
            result.errors = {"base": "stored_login_rejected"}
        elif not typed:
            # The sign-in itself worked; a later call refused. That says
            # nothing about the stored credentials, so they are kept.
            result.errors = {"base": "cloud_unreachable"}
        else:
            result.errors = {"base": "cloud_auth"}
        return result
    except (CloudError, TimeoutError, OSError) as err:
        result.outcome = "unreachable"
        logs("failed", error=type(err).__name__, detail=str(err))
        result.errors = {"base": "cloud_unreachable"}
        return result
    if manager is not None and (manager.key_for(entry) != association
                                or _link(entry) is not original_link
                                or entry not in hass.config_entries.async_entries(DOMAIN)):
        result.outcome = "account changed"
        result.errors = {"base": "account_changed"}
        return result
    by_uuid = {_uuid(lk.uuid_hex): lk for lk in locks}
    lock = by_uuid.get(_uuid(entry.data.get(CONF_LOCK_UUID)))
    if lock is None:
        result.outcome = "lock not on this account"
        logs("lock_not_found", locks=len(locks))
        result.errors = {"base": "names_lock_not_found"}
        return result
    renames: list[tuple[str, str]] = []
    result.errors, result.this, result.outcome = await _async_apply(
        hass, entry, lock, locks, logs, renames, sibling=False)
    touched = [entry]
    for other in hass.config_entries.async_entries(DOMAIN):
        if other is entry or other.entry_id == entry.entry_id or not is_lock(other):
            continue
        held = other.data.get(CONF_EMAIL)
        linked = manager.key_for(other) if manager is not None else None
        if (linked is not None and linked != key) or (held and account_key(held) != key):
            # Signed in to another account: that sign-in is the lock's own.
            # One with none saved is still the account's when the account
            # lists it (the owner, 2026-12-13).
            continue
        found = by_uuid.get(_uuid(other.data.get(CONF_LOCK_UUID)))
        if found is None:
            continue
        name = str(getattr(other, "title", "") or "")
        if _link(other) is None or getattr(_link(other), "user_names_store", None) is None:
            logs("names_sync_skipped", address=other.data.get(CONF_ADDRESS),
                 reason="not_loaded")
            result.skipped.append(name)
            continue
        try:
            other_errors, _count, _outcome = await _async_apply(
                hass, other, found, locks, logs, renames, sibling=True)
        except Exception as err:  # noqa: BLE001 - another lock's error fails nothing
            logs("names_sync_skipped", address=other.data.get(CONF_ADDRESS),
                 reason="failed", error=type(err).__name__)
            result.failed.append(name)
            touched.append(other)
            continue
        # Its app name or labels may have changed even when its names did not
        # read, so its entities are told either way.
        (result.partial if other_errors else result.others).append(name)
        touched.append(other)
    if typed and not result.errors:
        result.verified_locks = tuple(membership.ids if membership is not None else by_uuid)
        result.membership_complete = membership is None or membership.complete
        result.token = typed_token
        if manager is None and tokens is not None and typed_token is not None:
            await tokens.async_adopt(typed_token, email=email)
            logs("login_stored")
    async_apply_renames(hass, renames, logs)
    for done in touched:
        link = _link(done)
        if link is not None and done is not entry:
            link.notify_listeners()
    return result


async def _async_apply(hass: Any, entry: Any, lock: Any, locks: list[Any],
                       logs: Callable[..., Any], renames: list[tuple[str, str]], *,
                       sibling: bool) -> tuple[dict[str, str], Any, str]:
    """One lock's part of the sync: `(errors, count, outcome)`. The app name
    is applied as soon as the lock is found, so a roster that cannot be read
    still leaves the new name in place. On a lock that names by credential
    the labels are what the sync reads, so it fails only when they cannot be
    read, succeeds when only the people cannot (they then stay as stored),
    and gives the counts per kind instead of people."""
    where = {"address": entry.data.get(CONF_ADDRESS)} if sibling else {}
    # Every later sign-in refreshes how the lock reaches Lockly. The page
    # ends without a reload, and the update listener applies nothing for a
    # data update, so the lock stays connected.
    facts = lock_facts(lock, locks)
    changes = facts_changes(entry.data, facts)
    if changes:
        hass.config_entries.async_update_entry(entry, data={**entry.data, **facts})
        logs("lock_route_changed", source="options", changes=changes, **where)
    # The lock's name in the app: `link.name` and both devices follow it at
    # once, the card's title only while it is still one we set
    # (`lock_name.py`); no reload.
    await async_apply_app_name(hass, entry, lock.name, source="options", logs=logs)
    link = _link(entry)
    store = getattr(link, "user_names_store", None)
    by_credential = names_by_credential_now(link)
    # The PINs, fingerprints, eBadges and RFID cards ride on the same device
    # list (rework #51, #54): refreshed whether or not the roster reads.
    cred_store = getattr(link, "credential_names_store", None)
    counts = None
    if cred_store is not None and lock.credentials is not None:
        counts, cred_dropped = await cred_store.async_replace(lock.credentials)
        renames += getattr(cred_store, "last_renames", [])
        # Counts and slots only; never a label.
        logs("credential_names_fetched", source="options", counts=counts,
             slots={kind: [c.slot for c in lock.credentials if c.kind == kind]
                    for kind in CREDENTIAL_KINDS},
             dropped=cred_dropped, skipped=lock.credentials_skipped, **where)
    if by_credential and lock.credentials is None:
        logs("credentials_unreadable", **where)
        return {"base": "credential_names_unreadable"}, 0, "credentials unreadable"
    count: Any = 0
    outcome = "no change"
    if lock.user_names is None:
        logs("roster_unreadable", **where)
        if not by_credential:
            return {"base": "names_unreadable"}, 0, "roster unreadable"
    elif store is not None:
        count, dropped = await store.async_replace(
            (person.user_id, person.first, person.last) for person in lock.user_names)
        renames += getattr(store, "last_renames", [])
        outcome = f"{count} people"
        # Ids and counts only; a household's names are not logs material.
        logs("user_names_fetched", source="options", people=count,
             ids=[person.user_id for person in lock.user_names], dropped=dropped, **where)
    if by_credential:
        # `counts` is what `async_replace` kept; an empty registry changes
        # nothing and counts what is stored.
        count = counts if counts else {
            kind: len(table) for kind, table in getattr(cred_store, "tables", {}).items()}
        outcome = "credentials " + ", ".join(
            f"{kind} {n}" for kind, n in sorted(count.items()))
    return {}, count, outcome
