"""Lockly account identity, lock facts and legacy entry credential handling.

The account store in `account_signin` owns current sign-ins and session state.
The entry helpers below also handle earlier configurations whose login was
stored alongside each lock.

The app keeps exactly this pair and re-sends it to `login` whenever its 24-hour
token expires (`TokenRenewInterceptor.getNewToken`). There is no refresh
endpoint, no device binding and no one-session rule, so the pair signs in from
here the same way (backstage `lockly#016`). The typed password is never stored.

Several locks usually share one Lockly account, so the pair is handled as the
account's, one level above the lock. Each
entry still keeps its own copy of the pair and its own token file; nothing is
shared in storage. What is shared is what the entries are told:

* `async_reject_login` -- the server refused a pair at login. The hash is
  dropped from every lock entry still holding exactly that pair (a late
  refusal never erases a newer accepted hash), and **one** Repairs issue is
  raised for the account.
* `async_share_login` -- a sign-in with a new pair succeeded for one lock. The
  pair is written to every lock that held the old one (or had lost its hash),
  and the account's issue is cleared once no lock is left without a hash.
* `async_store_login` -- the typed sign-in of a names sync on a lock's Logbook
  page; the same sharing.
* setup and removal re-settle the issue (`async_settle_accounts`,
  `async_forget_entry`).

The invariant: **the account's Repairs issue exists exactly while some lock
entry holds the account's email with no hash.** Every move above ends by
recomputing it, so no path has to remember to clear it. The two ends of the
invariant are not stored anywhere else: a refusal leaves exactly "email, no
hash" behind, and nothing but a refusal ever writes an email without its hash.

The lock and its Bluetooth link are untouched by any of it: nothing on the
command path needs the account, and a sibling's lock codes, options and radio
are never written here.
"""

from __future__ import annotations

import hashlib
from typing import Any

from homeassistant.const import CONF_EMAIL
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir

from .cloud import shared_names
from .const import (
    CONF_CLOUD_MODEL,
    CONF_HUB_KIND,
    CONF_NAME_SHARED,
    CONF_PASSWORD_HASH,
    CONF_PROPERTY_ID,
    CONF_WIFI_SET_UP,
    DOMAIN,
    LOGIN_REJECTED_ISSUE,
)

REJECTION_REASONS = {
    "906": "wrong password",
    "409": "account disabled",
    "410": "account disabled",
    "9010": "account disabled",
    "903": "account no longer exists",
    "904": "account no longer exists",
}
"""Words for the Repairs issue, from the app's own `getErrorInfo()` strings."""

GENERIC_REASON = "sign-in refused"

ACCOUNT_ISSUE_PREFIX = f"{LOGIN_REJECTED_ISSUE}_account_"
"""The account issue's id starts with this; the 12 hex that follow are
`account_key`. The earlier per-lock ids were `login_rejected_<entry_id>`."""


def stored_login(entry: Any, hass: HomeAssistant | None = None) -> tuple[str, str] | None:
    """(email, password hash) when the entry holds both, else None."""
    if hass is not None:
        from .account_signin import account_storage_pending, active_accounts

        if account_storage_pending(hass):
            return None
        if (manager := active_accounts(hass)) is not None and (key := manager.key_for(entry)):
            return manager.login(key)
    email = entry.data.get(CONF_EMAIL)
    password_hash = entry.data.get(CONF_PASSWORD_HASH)
    if email and password_hash:
        return str(email), str(password_hash)
    return None


def account_key(email: str) -> str:
    """An opaque, stable name for the account: 12 hex of a SHA-256.

    From the email alone, stripped and lowercased as `cloud.device_id_for`
    does, so a refused hash being dropped does not change the account's name.
    Never the email itself: issue ids are shown in the registry and in URLs.
    """
    digest = hashlib.sha256(
        f"lockly_gattspeed:account:{str(email).strip().lower()}".encode())
    return digest.hexdigest()[:12]


def issue_id(email: str) -> str:
    """One Repairs issue per account, however many locks it holds."""
    return f"{ACCOUNT_ISSUE_PREFIX}{account_key(email)}"


def _is_lock(entry: Any) -> bool:
    """A lock's entry: neither the Paddock nor a Sidecar's card (those carry a
    `kind`), and not one the person chose to ignore. `paddock_kinds.is_lock`'s test,
    inline so this small module does not import the Paddock."""
    return (entry.data.get("kind") is None
            and getattr(entry, "source", None) != "ignore")


def _locks(hass: HomeAssistant, *extra: Any, leaving: str | None = None) -> list[Any]:
    """Every lock entry, loaded or not (a disabled one stays listed), plus the
    entries given that the registry may not list yet or any more."""
    seen: dict[str, Any] = {}
    for entry in (*hass.config_entries.async_entries(DOMAIN), *extra):
        if entry is None or entry.entry_id == leaving or entry.entry_id in seen:
            continue
        if _is_lock(entry):
            seen[entry.entry_id] = entry
    return list(seen.values())


def _same_account(entry: Any, key: str) -> bool:
    email = entry.data.get(CONF_EMAIL)
    return bool(email) and account_key(email) == key


@callback
def async_refresh_account_issue(
    hass: HomeAssistant, email: str | None, *, extra: tuple[Any, ...] = (),
    leaving: str | None = None, cod: str | None = None,
) -> bool:
    """Make the account's issue match the invariant. True while it is raised.

    Raised while a lock of this account holds the email without a hash; a
    recompute only *creates* one that is missing, so a refusal's precise reason
    is not overwritten by a generic one at the next setup.
    """
    if not email:
        return False
    key = account_key(email)
    refused = [e for e in _locks(hass, *extra, leaving=leaving)
               if _same_account(e, key) and not e.data.get(CONF_PASSWORD_HASH)]
    iid = issue_id(email)
    if not refused:
        ir.async_delete_issue(hass, DOMAIN, iid)
        return False
    if cod is not None or ir.async_get(hass).async_get_issue(DOMAIN, iid) is None:
        ir.async_create_issue(
            hass,
            DOMAIN,
            iid,
            is_fixable=False,
            is_persistent=True,
            severity=ir.IssueSeverity.WARNING,
            translation_key=LOGIN_REJECTED_ISSUE,
            translation_placeholders={
                "reason": REJECTION_REASONS.get(str(cod), GENERIC_REASON),
            },
        )
    return True


def _drop_hash(hass: HomeAssistant, entry: Any) -> None:
    hass.config_entries.async_update_entry(
        entry, data={k: v for k, v in entry.data.items() if k != CONF_PASSWORD_HASH})


@callback
def async_reject_login(
    hass: HomeAssistant, entry: Any, cod: str | None, refused_hash: str,
    *, email: str | None = None,
) -> int:
    """Stop using a pair the server refused, everywhere it is held, and say so
    once in Repairs. Returns how many entries had their hash dropped.

    `refused_hash` (and `email`, the entry's own when not given) is the pair
    the refused login was **tried with**, not whatever the entry holds now: an
    entry that has since been given a newer accepted pair keeps it (a late
    refusal must not erase it). Every lock entry of the account holding exactly
    the refused pair loses it, disabled and unloaded ones included, and the
    refusing entry is always among them. Never retried: the same pair gets the
    same answer, and repeating a refused login is how an account gets locked.
    """
    email = email if email is not None else entry.data.get(CONF_EMAIL)
    if not email:
        return 0
    key = account_key(email)
    dropped = 0
    for lock in _locks(hass, entry):
        if _same_account(lock, key) and lock.data.get(CONF_PASSWORD_HASH) == refused_hash:
            _drop_hash(hass, lock)
            dropped += 1
    # A late refusal that dropped nothing keeps the card's own reason.
    async_refresh_account_issue(hass, email, extra=(entry,),
                                cod=cod if dropped else None)
    return dropped


@callback
def async_share_login(
    hass: HomeAssistant, writer: Any | None,
    old: tuple[str | None, str | None], email: str, password_hash: str,
) -> int:
    """A sign-in with `email`/`password_hash` succeeded for `writer` (None for
    a lock being added). Write the pair to every other lock of the same
    account: one that held the old email and the old hash (only when the email
    is the same account, so a different email never moves a lock that still has
    its own login), one of the old email with no hash left (refused), or one
    of the new email with none, then settle the issue. Returns the siblings
    updated.

    Email and hash only, through the entry API, with no reload: a data update
    applies nothing. A sibling's lock codes, options and radio are never
    touched; if its lock later refuses its codes, its own reauth uses the new
    saved login and types nothing. `writer`'s own pair is also set here when it
    does not hold the new one yet (a no-op where the flow already wrote it).
    """
    old_email, old_hash = old
    old_key = account_key(old_email) if old_email else None
    new_key = account_key(email)
    updated = 0
    for lock in _locks(hass, writer):
        if writer is not None and lock.entry_id == writer.entry_id:
            continue
        held_email, held_hash = lock.data.get(CONF_EMAIL), lock.data.get(CONF_PASSWORD_HASH)
        if not held_email:
            continue
        held_key = account_key(held_email)
        sibling = ((held_key == old_key and (not held_hash or (
                        old_key == new_key and held_hash == old_hash)))
                   or (held_key == new_key and not held_hash))
        # By account, not spelling: a sibling keeps the spelling it signs in with.
        if sibling and (held_key, held_hash) != (new_key, password_hash):
            hass.config_entries.async_update_entry(
                lock, data={**lock.data, CONF_EMAIL: email,
                            CONF_PASSWORD_HASH: password_hash})
            updated += 1
    if writer is not None and (writer.data.get(CONF_EMAIL),
                               writer.data.get(CONF_PASSWORD_HASH)) != (email, password_hash):
        hass.config_entries.async_update_entry(
            writer, data={**writer.data, CONF_EMAIL: email,
                          CONF_PASSWORD_HASH: password_hash})
    async_refresh_account_issue(hass, email, extra=(writer,))
    if old_email and old_key != new_key:
        async_refresh_account_issue(hass, old_email, extra=(writer,))
    return updated


@callback
def async_store_login(hass: HomeAssistant, entry: Any, email: str,
                      password_hash: str) -> int:
    """Keep a pair that just signed in (a names sync's typed one), tell the
    account's other locks, and settle the issue. Returns siblings updated."""
    old = (entry.data.get(CONF_EMAIL), entry.data.get(CONF_PASSWORD_HASH))
    return async_share_login(hass, entry, old, email, password_hash)


@callback
def async_settle_accounts(hass: HomeAssistant, entry: Any) -> bool:
    """At setup: drop the earlier per-lock issues, and settle every account.

    Before the account was the unit each lock raised `login_rejected_<entry_id>`, and a removed lock
    left its card behind (persistent issues are never deleted with the entry),
    so the registry is walked, not the entries. Each refused account then gets
    its one card back from the invariant -- including an account whose only
    refused lock is disabled and will never set up. Returns whether `entry`
    holds a stored login.
    """
    from .account_signin import account_storage_pending, active_accounts

    if (manager := active_accounts(hass)) is not None:
        if key := manager.key_for(entry):
            manager.refresh_issue(key)
        return stored_login(entry, hass) is not None
    if account_storage_pending(hass):
        return False
    locks = _locks(hass, entry)
    live = {issue_id(e) for lock in locks if (e := lock.data.get(CONF_EMAIL))}
    registry = ir.async_get(hass)
    for domain, iid in list(registry.issues):
        # An account card no lock's email names is an orphan: a removal that
        # stopped before `async_forget_entry` left it.
        if (domain == DOMAIN and iid.startswith(f"{LOGIN_REJECTED_ISSUE}_")
                and iid not in live):
            ir.async_delete_issue(hass, DOMAIN, iid)
    done: set[str] = set()
    for lock in locks:
        email = lock.data.get(CONF_EMAIL)
        if email and account_key(email) not in done:
            done.add(account_key(email))
            async_refresh_account_issue(hass, email, extra=(entry,))
    return stored_login(entry) is not None


@callback
def async_forget_entry(hass: HomeAssistant, entry: Any) -> None:
    """A lock is being removed: its account's card must not outlive the last
    refused lock that held it. The other locks' data is not touched."""
    email = entry.data.get(CONF_EMAIL)
    if email:
        async_refresh_account_issue(hass, email, leaving=entry.entry_id)


def lock_facts(lock: Any, locks: list[Any]) -> dict[str, Any]:
    """What a sign-in says about how this lock reaches Lockly, for the entry.

    The model string, which hub is attached, whether the lock's own Wi-Fi is
    set up, whether another lock of the account carries the same name, and the
    Lockly home the lock is in. `locks` is the account's whole list, so the
    name is compared against every lock of the account. Facts only: the hub
    serial and the IoT client id they come from were dropped in
    `cloud.parse_lock_records`.
    """
    return {
        CONF_CLOUD_MODEL: lock.model,
        CONF_HUB_KIND: lock.hub_kind,
        CONF_WIFI_SET_UP: lock.wifi_set_up,
        CONF_NAME_SHARED: lock.name in shared_names(locks),
        CONF_PROPERTY_ID: lock.property_id,
    }


def facts_changes(data: Any, facts: dict[str, Any]) -> dict[str, Any]:
    """`{key: [old, new]}` for every fact that differs from the entry's.

    An entry made before these were kept has none of them, so its first
    sign-in reports each one as changed from None. That is true, and it is the
    record of when they were first learned.

    A changed home is `"property_changed": True`, with no old or new value: the
    home's id is the owner's, and what this returns is logged as
    `lock_route_changed`, which reaches the Report Log.
    """
    changes: dict[str, Any] = {}
    for key, new in facts.items():
        old = data.get(key)
        if old == new:
            continue
        if key == CONF_PROPERTY_ID:
            changes["property_changed"] = True
        else:
            changes[key] = [old, new]
    return changes
