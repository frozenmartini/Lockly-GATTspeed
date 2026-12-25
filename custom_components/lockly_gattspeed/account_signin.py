"""Account membership, saved credentials, and the independent cloud session."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Coroutine, Iterable
from typing import Any

from homeassistant.const import CONF_EMAIL
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.singleton import singleton
from homeassistant.helpers.storage import Store

from .account import (
    ACCOUNT_ISSUE_PREFIX, GENERIC_REASON, REJECTION_REASONS, _is_lock, _locks, account_key,
    stored_login,
)
from .const import (
    CONF_LOCK_UUID, CONF_PASSWORD_HASH, CONF_PUSH, CONF_WIFI_SET_UP, DEFAULT_PUSH, DOMAIN,
    LOGIN_REJECTED_ISSUE,
)

STORE_KEY = f"{DOMAIN}.sign_ins"
SIGNAL = f"{DOMAIN}_account_sign_in_changed"
_LOGGER = logging.getLogger(__name__)
_SAVE_RETRY_SECONDS = 60


class SignInChanged(Exception):
    """The account changed after this operation started."""


class AccountMismatch(Exception):
    """The authenticated account or its installed locks do not match."""


class AccountStorageError(OSError):
    """Home Assistant could not confirm the account update on disk."""


class _AccountWriteUnconfirmed(AccountStorageError):
    """The write returned but Home Assistant could not read it back."""


async def async_finish_on_cancel[T](operation: Coroutine[Any, Any, T]) -> T:
    """Finish a state change that has started before propagating cancellation."""
    task = asyncio.create_task(operation)
    cancellation = None
    while True:
        try:
            result = await asyncio.shield(task)
        except asyncio.CancelledError as err:
            if task.cancelled():
                raise
            cancellation = err
        except Exception:
            if cancellation is not None:
                raise cancellation
            raise
        else:
            if cancellation is not None:
                raise cancellation
            return result


def lock_id(value: Any) -> str:
    return str(value or "").lower().replace(":", "")


@callback
@singleton(STORE_KEY)
def accounts(hass: Any) -> AccountSignIns:
    return AccountSignIns(hass)


def active_accounts(hass: Any) -> AccountSignIns | None:
    manager = hass.data.get(STORE_KEY)
    return manager if manager is not None and manager.loaded else None


def account_storage_pending(hass: Any) -> bool:
    manager = hass.data.get(STORE_KEY)
    return manager is not None and not manager.loaded


def login_revision(hass: Any, email: str) -> int | None:
    manager = active_accounts(hass)
    return manager.auth_revision(account_key(email)) if manager is not None else None


async def async_reject_saved_login(hass: Any, entry: Any, email: str, password_hash: str,
                                  cod: str | None, revision: int | None) -> int:
    manager = active_accounts(hass)
    key = account_key(email)
    if manager is not None and key in manager.records and revision is not None:
        rejected = await manager.async_invalidate(key, revision=revision,
                                                  password_hash=password_hash, cod=cod)
        return len(manager.records[key]["lock_ids"]) if rejected else 0
    from .account import async_reject_login

    return async_reject_login(hass, entry, cod, password_hash, email=email)


async def async_sign_in(hass: Any, key: str | None, email: str, password: str, *,
                        revision: int, remember: bool | None = None) -> None:
    """One user-initiated Lockly sign-in followed by membership verification."""
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    from .cloud import async_fetch_account_lock_ids, async_login_hashed, sha256_hex
    from .token_cache import session_record

    email = email.strip()
    authenticated = account_key(email)
    if key is not None and authenticated != key:
        raise AccountMismatch
    manager = accounts(hass)
    if key is None:
        # The form had no account identity yet. A previously removed account
        # can have a revision even though it has no current record.
        revision = manager.revision(authenticated)
    if ((authenticated in manager.records) != (key is not None)
            or manager.revision(authenticated) != revision):
        raise SignInChanged
    session = async_get_clientsession(hass)
    password_hash = sha256_hex(password)
    del password
    token = await async_login_hashed(session, email, password_hash)
    verified = await async_fetch_account_lock_ids(session, token, email)
    await manager.async_apply(
        email, password_hash, verified.ids, expected=key, revision=revision,
        remember=remember, session=session_record(email, token), complete=verified.complete,
    )


class AccountSignIns:
    """One durable account record, committed before notifying its listeners."""

    def __init__(self, hass: Any) -> None:
        self.hass = hass
        self.store = Store(hass, 1, STORE_KEY, private=True, atomic_writes=True)
        self.loaded = False
        self.records: dict[str, dict[str, Any]] = {}
        self._lock = asyncio.Lock()
        self._revision: dict[str, int] = {}
        self._auth_revision: dict[str, int] = {}
        self._expiry: dict[str, asyncio.TimerHandle] = {}
        self._demand: dict[str, set[str]] = {}
        self._kept: set[str] = set()
        self.ended_why: dict[str, str] = {}
        """Why each account's session last went (`expired`, `push_off`,
        `refused_mqtt`, `login_rejected`, ...), for the lock's logs file."""
        self._save_retry: asyncio.TimerHandle | None = None
        self.renewals: dict[str, asyncio.Lock] = {}

    async def _async_persist(self, records: dict[str, dict[str, Any]]) -> None:
        data = {"accounts": records}
        try:
            await self.store.async_save(data)
        except (HomeAssistantError, OSError) as err:
            raise AccountStorageError from err
        try:
            # Core logs certain write failures without raising. Read separately
            # so startup cannot remove legacy credentials after a failed save.
            confirmed = await Store(self.hass, 1, STORE_KEY).async_load()
        except (HomeAssistantError, OSError) as err:
            raise _AccountWriteUnconfirmed from err
        if confirmed != data:
            raise AccountStorageError

    async def async_load(self) -> None:
        try:
            await self._async_load()
        except AccountStorageError:
            raise
        except (HomeAssistantError, OSError) as err:
            raise AccountStorageError from err

    async def _async_load(self) -> None:
        from .token_cache import STORAGE_VERSION, account_storage_key, session_record

        async with self._lock:
            if self.loaded:
                return
            saved = await self.store.async_load() or {}
            records = dict(saved.get("accounts", {}))
            installed = {lock_id(e.data.get(CONF_LOCK_UUID)) for e in _locks(self.hass)}
            entries: dict[str, list[Any]] = {}
            legacy_tokens = {}
            for entry in _locks(self.hass):
                email = entry.data.get(CONF_EMAIL)
                if email and lock_id(entry.data.get(CONF_LOCK_UUID)):
                    entries.setdefault(account_key(email), []).append(entry)
            for key, group in entries.items():
                legacy_tokens[key] = Store(self.hass, STORAGE_VERSION, account_storage_key(key))
                if key in records:
                    continue
                pairs = [pair for e in group if (pair := stored_login(e)) is not None]
                record: dict[str, Any] = {
                    "remember": True,
                    "lock_ids": sorted({lock_id(e.data[CONF_LOCK_UUID]) for e in group}),
                }
                if pairs and len({pair[1] for pair in pairs}) == 1:
                    record["login"] = list(pairs[0])
                    cached = await legacy_tokens[key].async_load() or {}
                    if isinstance(token := cached.get("token"), str) and token:
                        record["session"] = session_record(pairs[0][0], token)
                else:
                    record["reason"] = GENERIC_REASON
                records[key] = record
            for key, record in list(records.items()):
                members = sorted(installed.intersection(record["lock_ids"]))
                if not members:
                    del records[key]
                    continue
                records[key] = {**record, "lock_ids": members}
                session = record.get("session")
                if (session and not record.get("login") and not self._unexpired(session)
                        and not self._push_wanted_ids(members)):
                    records[key].pop("session")
            if records != saved.get("accounts", {}):
                await self._async_persist(records)
            self.records = records
            for key, legacy in legacy_tokens.items():
                if key in records:
                    await legacy.async_remove()
            for group in entries.values():
                for entry in group:
                    if self.key_for(entry):
                        data = {k: v for k, v in entry.data.items()
                                if k not in (CONF_EMAIL, CONF_PASSWORD_HASH)}
                        self.hass.config_entries.async_update_entry(entry, data=data)
            self.loaded = True
            issue_ids = {f"{ACCOUNT_ISSUE_PREFIX}{key}" for key in records}
            for domain, iid in list(ir.async_get(self.hass).issues):
                if (domain == DOMAIN and iid.startswith(f"{LOGIN_REJECTED_ISSUE}_")
                        and iid not in issue_ids):
                    ir.async_delete_issue(self.hass, DOMAIN, iid)
            for key in records:
                self._schedule_expiry(key)
                self.refresh_issue(key)
                async_dispatcher_send(self.hass, SIGNAL, key)

    def key_for(self, entry: Any) -> str | None:
        if entry is None or not _is_lock(entry):
            return None
        uuid = lock_id(entry.data.get(CONF_LOCK_UUID))
        return next((key for key, record in self.records.items()
                     if uuid in record["lock_ids"]), None)

    def remember(self, key: str) -> bool:
        return bool(self.records.get(key, {}).get("remember"))

    def login(self, key: str | None) -> tuple[str, str] | None:
        pair = self.records.get(key, {}).get("login")
        return (pair[0], pair[1]) if pair else None

    def session(self, key: str | None) -> dict[str, Any] | None:
        """The session a REST call may use: one with a login behind it, or one
        before its `exp`."""
        session = self.records.get(key, {}).get("session")
        return session if session and (self.login(key) or self._unexpired(session)) else None

    def push_session(self, key: str | None) -> dict[str, Any] | None:
        """The session the Wi-Fi push may use (rework #113): `session()`, or,
        while Cloud Notifications is on for a lock of the account, the stored
        one past its `exp`. The broker takes an expired token, and the email is
        its username; neither can sign in again."""
        if (session := self.session(key)) is not None:
            return session
        session = self.records.get(key, {}).get("session")
        return session if session and self.push_wanted(key) else None

    def push_wanted(self, key: str | None) -> bool:
        """Cloud Notifications is on, and the lock's own Wi-Fi set up, for an
        enabled lock of the account. Read from the entries, so it answers at
        load before any lock is set up."""
        record = self.records.get(key)
        return bool(record) and self._push_wanted_ids(record["lock_ids"])

    def _push_wanted_ids(self, lock_ids: Iterable[str]) -> bool:
        wanted = set(lock_ids)
        return any(
            lock_id(e.data.get(CONF_LOCK_UUID)) in wanted
            and getattr(e, "disabled_by", None) is None
            and bool(e.options.get(CONF_PUSH, DEFAULT_PUSH))
            and e.data.get(CONF_WIFI_SET_UP) is True
            for e in _locks(self.hass)
        )

    def session_state(self, key: str | None) -> str | None:
        """`fresh` (a login, or before `exp`), `kept_for_push` (past `exp`,
        kept for the push), or None (no session the push may use)."""
        if self.session(key) is not None:
            return "fresh"
        return "kept_for_push" if self.push_session(key) is not None else None

    def ended_reason(self, key: str | None) -> str:
        """Why the session kept for the push stopped being one, for the logs
        file: `push_off` while it is still stored but no enabled lock wants it
        (a lock removed, moved, or its option changed; it goes next), else the
        reason its drop recorded."""
        if self.records.get(key, {}).get("session") is not None:
            return "push_off"
        return self.ended_why.get(key, "unknown")

    @staticmethod
    def _unexpired(session: dict[str, Any]) -> bool:
        expires = session["expires"]
        return expires is not None and expires > time.time()

    def email(self, key: str | None) -> str | None:
        if login := self.login(key):
            return login[0]
        if session := self.push_session(key):
            return session["email"]
        return None

    def revision(self, key: str | None) -> int:
        return self._revision.get(key, 0)

    def auth_revision(self, key: str) -> int:
        return self._auth_revision.get(key, 0)

    async def _commit(
        self, changes: dict[str, dict[str, Any] | None], *,
        signed_in: str | None = None, retry_on_failure: bool = False,
        accept_unconfirmed: bool = False,
    ) -> None:
        records = dict(self.records)
        for key, record in changes.items():
            if record is None:
                records.pop(key, None)
            else:
                records[key] = record
        # An executor write can finish after its await is cancelled. Hold the
        # caller's account lock until the result is confirmed and published.
        await async_finish_on_cancel(self._async_commit_records(
            records, changes, signed_in, retry_on_failure, accept_unconfirmed,
        ))

    async def _async_commit_records(
        self, records: dict[str, dict[str, Any]], changes: dict[str, dict[str, Any] | None],
        signed_in: str | None, retry_on_failure: bool, accept_unconfirmed: bool,
    ) -> None:
        unconfirmed = None
        try:
            await self._async_persist(records)
        except AccountStorageError as err:
            if isinstance(err, _AccountWriteUnconfirmed):
                # The new snapshot may already be on disk. Keep subsequent
                # writes from rebuilding the store with the previous values.
                unconfirmed = err
            elif not retry_on_failure:
                raise
            # An expired session, a refusal, or a removed entry has already
            # happened. Apply that change in memory and retry the disk save.
            if self._save_retry is None:
                _LOGGER.warning("Could not confirm Lockly account settings on disk. Retrying.")
                self._schedule_save_retry()
        else:
            if self._save_retry is not None:
                self._save_retry.cancel()
                self._save_retry = None
        previous = self.records
        self.records = records
        for key in changes:
            self._revision[key] = self.revision(key) + 1
            before, after = previous.get(key, {}), records.get(key, {})
            if key == signed_in or any(before.get(field) != after.get(field)
                                      for field in ("login", "session")):
                self._auth_revision[key] = self.auth_revision(key) + 1
            self._schedule_expiry(key)
            self.refresh_issue(key)
            async_dispatcher_send(self.hass, SIGNAL, key)
        if unconfirmed is not None and not (retry_on_failure or accept_unconfirmed):
            raise unconfirmed

    def _schedule_save_retry(self) -> None:
        self._save_retry = self.hass.loop.call_later(
            _SAVE_RETRY_SECONDS, self._retry_save,
        )

    def _retry_save(self) -> None:
        self.hass.async_create_task(self._async_retry_save(), "save Lockly account cleanup")

    async def _async_retry_save(self) -> None:
        async with self._lock:
            if self._save_retry is None:
                return
            self._save_retry.cancel()
            self._save_retry = None
            try:
                await self._async_persist(self.records)
            except AccountStorageError:
                self._schedule_save_retry()

    async def async_apply(
        self, email: str, password_hash: str, verified: Iterable[str], *,
        revision: int, expected: str | None = None, remember: bool | None = None,
        new_lock: str | None = None, session: dict[str, Any] | None = None,
        replacing: Any = None, previous_account: tuple[str | None, int] | None = None,
        complete: bool = True,
    ) -> int:
        """Commit verified membership and credentials, preserving other accounts."""
        key = account_key(email)
        verified = {uuid for value in verified if (uuid := lock_id(value))}
        if (expected is not None and key != expected) or (
            new_lock is not None and new_lock not in verified
        ):
            raise AccountMismatch
        async with self._lock:
            if revision != self.revision(key):
                raise SignInChanged
            old_key = self.key_for(replacing) if replacing is not None else None
            old_uuid = lock_id(replacing.data.get(CONF_LOCK_UUID)) if replacing is not None else None
            if replacing is not None and previous_account != (old_key, self.revision(old_key)):
                raise SignInChanged
            installed = {
                lock_id(e.data.get(CONF_LOCK_UUID)) for e in _locks(self.hass)
                if self.key_for(e) in (None, key)
                and (not e.data.get(CONF_EMAIL) or account_key(e.data[CONF_EMAIL]) == key)
            }
            if new_lock is not None:
                if any(new_lock in record["lock_ids"] for other, record in self.records.items()
                       if other != key and (other != old_key or new_lock != old_uuid)):
                    raise AccountMismatch
                installed.add(new_lock)
            found = verified & installed
            if not found:
                raise AccountMismatch
            members = found
            if not complete or replacing is not None:
                # Missing records in a partial reply cannot disprove existing
                # membership. Reauth can replace only the proven target.
                members = found | (installed & set(self.records.get(key, {}).get("lock_ids", ())))
                if old_key == key and old_uuid != new_lock:
                    members.discard(old_uuid)
            enabled = self.remember(key) if remember is None else remember
            record = {
                "lock_ids": sorted(members),
                "remember": enabled,
            }
            if enabled:
                record["login"] = [email, password_hash]
            if session and (enabled or self._unexpired(session)
                            or self._push_wanted_ids(record["lock_ids"])):
                record["session"] = session
            changes = {key: record}
            if old_key and old_key != key:
                old_record = self.records[old_key]
                remaining = sorted(set(old_record["lock_ids"]) - {old_uuid})
                changes[old_key] = {**old_record, "lock_ids": remaining} if remaining else None
            # Reauth must update the entry to match any applied membership.
            # If the write returned but readback failed, retry from the new
            # snapshot while the flow finishes the entry update.
            await self._commit(changes, signed_in=key, accept_unconfirmed=replacing is not None)
            return len(found - {new_lock})

    async def async_disable(self, key: str, revision: int) -> None:
        async with self._lock:
            if revision != self.revision(key):
                raise SignInChanged
            if key not in self.records:
                raise AccountMismatch
            record = {**self.records[key], "remember": False}
            record.pop("login", None)
            record.pop("reason", None)
            if ((session := record.get("session")) and not self._unexpired(session)
                    and not self.push_wanted(key)):
                record.pop("session")
            await self._commit({key: record})

    async def async_set_session(self, key: str, revision: int, session: dict[str, Any]) -> bool:
        async with self._lock:
            if (key not in self.records or self.auth_revision(key) != revision
                    or (not self.login(key) and not self._unexpired(session))):
                return False
            record = {**self.records[key], "session": session}
            await self._commit({key: record}, signed_in=key)
            return True

    async def async_invalidate(
        self, key: str, *, revision: int, password_hash: str | None = None,
        token: str | None = None, cod: str | None = None,
        why: str | None = None, unless_push_wanted: bool = False,
    ) -> bool:
        """Drop the account's session (and, with `password_hash`, its login).
        `unless_push_wanted` re-checks under the lock that no lock has turned
        Cloud Notifications on since the caller decided (rework #113)."""
        async with self._lock:
            record = dict(self.records.get(key, {}))
            if not record or self.auth_revision(key) != revision:
                return False
            if unless_push_wanted and self.push_wanted(key):
                return False
            if password_hash is not None:
                pair = self.login(key)
                if pair is None or pair[1] != password_hash:
                    return False
                record.pop("login")
                record["reason"] = REJECTION_REASONS.get(str(cod), GENERIC_REASON)
            if token is not None and record.get("session", {}).get("token") != token:
                return False
            if "session" in record:
                self.ended_why[key] = (why or ("login_rejected" if password_hash is not None
                                               else "refused"))
            record.pop("session", None)
            await self._commit({key: record}, retry_on_failure=True)
            return True

    async def async_expire_session(self, key: str, revision: int, token: str) -> bool:
        """A REST server refused `token` and no login can renew it: mark the
        session expired, so REST stops using it, and keep it for the push
        while Cloud Notifications wants it (rework #113). The commit's expiry
        check drops it at once when nothing wants it, as before."""
        async with self._lock:
            record = dict(self.records.get(key, {}))
            session = record.get("session")
            if (not record or self.auth_revision(key) != revision or session is None
                    or session.get("token") != token):
                return False
            now, expires = time.time(), session["expires"]
            if expires is not None and expires <= now:
                # Already past `exp`: REST no longer uses it, nothing to save.
                return True
            record["session"] = {**session, "expires": now}
            await self._commit({key: record}, retry_on_failure=True)
            return True

    def _schedule_expiry(self, key: str) -> None:
        if handle := self._expiry.pop(key, None):
            handle.cancel()
        if self.session_state(key) != "kept_for_push":
            self._kept.discard(key)
        session = self.records.get(key, {}).get("session")
        if session is None or self.login(key) or session["expires"] is None:
            return
        self._expiry[key] = self.hass.loop.call_later(
            max(0, session["expires"] - time.time()), self._expire, key,
            self.auth_revision(key), session["token"],
        )

    def _expire(self, key: str, revision: int, token: str) -> None:
        if self.session(key) is not None:
            self._schedule_expiry(key)
            return
        if self.push_wanted(key):
            # Kept for the push past its `exp` (rework #113): tell the locks
            # once, so their logs files say so. An earlier end's reason is
            # not this session's.
            if key not in self._kept:
                self._kept.add(key)
                self.ended_why.pop(key, None)
                async_dispatcher_send(self.hass, SIGNAL, key)
            return
        self.hass.async_create_task(
            self.async_invalidate(key, revision=revision, token=token, why="expired",
                                  unless_push_wanted=True),
            "expire Lockly cloud session",
        )

    def demand(self, key: str, entry_id: str, wanted: bool) -> None:
        entries = self._demand.setdefault(key, set())
        if (entry_id in entries) == wanted:
            return
        if wanted:
            entries.add(entry_id)
        else:
            entries.discard(entry_id)
            self.hass.async_create_task(self._async_prune(key), "prune Lockly cloud session")
        self.refresh_issue(key)

    async def _async_prune(self, key: str) -> None:
        """A lock stopped wanting the push: drop a session kept for it past
        its `exp` once no enabled lock of the account wants it (rework #113).
        Decided under the lock, so a push turned back on meanwhile keeps it."""
        async with self._lock:
            record = dict(self.records.get(key, {}))
            session = record.get("session")
            if (session is None or record.get("login") or self._unexpired(session)
                    or self.push_wanted(key)):
                return
            self.ended_why[key] = "push_off"
            record.pop("session")
            await self._commit({key: record}, retry_on_failure=True)

    def refresh_issue(self, key: str) -> None:
        reason = self.records.get(key, {}).get("reason")
        if reason:
            translation = "account_login_rejected"
        elif key in self.records and self._demand.get(key) and not (
            self.login(key) or self.push_session(key)
        ):
            translation = "account_sign_in_required"
        else:
            ir.async_delete_issue(self.hass, DOMAIN, f"{ACCOUNT_ISSUE_PREFIX}{key}")
            return
        ir.async_create_issue(
            self.hass, DOMAIN, f"{ACCOUNT_ISSUE_PREFIX}{key}", data={"account_id": key},
            is_fixable=True, is_persistent=bool(reason), severity=ir.IssueSeverity.WARNING,
            translation_key=translation,
            translation_placeholders={"reason": reason} if reason else None,
        )

    async def async_remove(self, entry: Any) -> None:
        async with self._lock:
            if (key := self.key_for(entry)) is None:
                return
            record = self.records[key]
            members = set(record["lock_ids"]) - {lock_id(entry.data.get(CONF_LOCK_UUID))}
            self._demand.get(key, set()).discard(entry.entry_id)
            await self._commit(
                {key: {**record, "lock_ids": sorted(members)} if members else None},
                retry_on_failure=True,
            )
