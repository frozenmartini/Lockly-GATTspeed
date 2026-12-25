"""One Lockly session token per account, kept across restarts.

The vendor has no refresh token and no refresh endpoint: a token is a 24-hour
JWT, and the only way to a new one is `login` with the email and the
password's SHA-256 hex -- which is what the app does
(`research/auth-lifecycle-and-credential-cache-reharvest.md` §4.3, §4.4). So
the only lever is how *often* we log in, and a login per Core restart was the
wrong answer (owner, 2026-09-24): a development box restarting every few
minutes would sign in hundreds of times a day.

The token is kept in Home Assistant's storage, once per Lockly account, and
every cloud caller of every lock of the account shares it -- the account's one
Wi-Fi push session and the Logbook page's names sync alike. Each lock holds a
thin front (`CloudTokenCache`) that follows its account association. When
Remember is off, REST uses the session only until its `exp`; past it the
cache raises `NoStoredLogin`, and the feature asks for a sign-in. The Wi-Fi
push keeps the session's email and token past `exp` while Cloud Notifications
is on for a lock of the account (`async_push_token`, rework #113): the broker
takes an expired token. They go when the broker refuses it, or when no lock
wants the push any more.

**When a new token is fetched, and never otherwise:**

* there is none stored (`none_stored`) -- the first use after setup;
* a server refused the one we hold: the broker at CONNECT (`refused_mqtt`) or
  the REST API with a token code (`refused_cloud`). The caller retries once.

**With a saved sign-in, a token is used past its expiry until a server refuses it** (owner,
2026-10-19). It used to be replaced with ten minutes left (`expiring`). The
broker has been measured accepting a token days past its `exp` (the
expired-token watcher, 2026-10-15 on), so the push needs no new login at
all; a REST call meets `cod 408` once, and that refusal renews it.

A refusal of the *login itself* (wrong password, account disabled or gone)
drops the stored hash, raises the Repairs issue and clears the token --
`account.async_reject_login` -- and is never retried: repeating a refused login
is how an account gets locked.

Logins are serialised: two callers that find the token stale at once cause one
login, and a caller holding a token someone else already replaced is handed
the replacement rather than logging in again.

A token whose expiry cannot be read (not a JWT with `iat`/`exp` -- every one
measured so far is) is reused the same way.

The token is a bearer credential for the account; the stored hash beside it in
the entry is the stronger one (it never expires). Neither is ever logged:
records carry the reason, the times and counts only.
"""

from __future__ import annotations

import asyncio
import base64
import json
import math
import time
from collections.abc import Awaitable, Callable
from typing import Any, NoReturn

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_EMAIL

from .account import _locks, _same_account, account_key, async_reject_login, stored_login
from .account_signin import account_storage_pending, active_accounts
from .cloud import STEP_LOGIN, CloudAuthError, CloudTokenExpired
from .cloud_util import StopListening, strip_bearer, utc
from .const import DOMAIN

STORAGE_VERSION = 1

_wall = time.time
"""Wall-clock seconds; a token's `iat`/`exp` are wall-clock too. A seam for tests."""


def token_times(token: str) -> tuple[float, float] | None:
    """`iat` and `exp` from the token's JWT claims, and nothing else from them.

    The claims also name the account (`sub`, `userId`); those are never read
    out of here. None when the token is not a JWT carrying both times.
    """
    try:
        part = strip_bearer(token).split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        return float(claims["iat"]), float(claims["exp"])
    except (IndexError, ValueError, KeyError, TypeError):
        return None


def account_storage_key(key: str) -> str:
    """The account's one token store, by `account.account_key`."""
    return f"{DOMAIN}.account_{key}.token"


def session_record(email: str, token: str) -> dict[str, Any]:
    times = token_times(token)
    return {"email": email, "token": token,
            "expires": times[1] if times and math.isfinite(times[1]) else None}


class NoStoredLogin(StopListening):
    """The entry holds no email and hash, so no token can be fetched."""

    reason = "no_stored_login"


class LoginRejected(StopListening):
    """The server refused the stored login. It has been dropped and is in
    Repairs; nothing may try it again until the person signs in anew."""

    reason = "login_rejected"


class _Token:
    """One account's token (`key`), loaded once, reused until a server refuses
    it. Every call names the entry that asked and the logs writer its records
    go to."""

    def __init__(self, hass: HomeAssistant, store_key: str, key: str,
                 login: Callable[[str, str], Awaitable[str]]) -> None:
        self.hass = hass
        self.key = key
        self._login = login
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, store_key)
        self._lock = asyncio.Lock()
        self._loaded = False
        self._token: str | None = None
        self._exp: float | None = None
        self.logins = 0

    def expires_in(self) -> int | None:
        return None if self._exp is None else round(self._exp - _wall())

    async def async_token(self, entry: Any, log: Callable[..., None]) -> str:
        async with self._lock:
            if not self._loaded:
                await self._async_load(log)
            if self._token is None:
                return await self._async_login(entry, log, "none_stored")
            return self._token

    async def async_renew(self, entry: Any, log: Callable[..., None],
                          refused: str, why: str) -> str:
        async with self._lock:
            if self._token is not None and self._token != refused:
                return self._token
            return await self._async_login(entry, log, why,
                                           old_expires_in_s=self.expires_in())

    async def async_adopt(self, log: Callable[..., None], token: str) -> None:
        async with self._lock:
            self._loaded = True
            await self._async_keep(log, token, "typed")

    async def async_clear(self) -> None:
        self._token = None
        self._exp = None
        self._loaded = True
        if not self._dropped():
            await self._store.async_save({})

    async def _async_load(self, log: Callable[..., None]) -> None:
        self._loaded = True
        data = await self._store.async_load() or {}
        token = data.get("token")
        if isinstance(token, str) and token:
            self._token = token
            exp = data.get("exp")
            self._exp = float(exp) if isinstance(exp, (int, float)) else None
            # Only the times: how long the token this restart inherited has
            # left (negative: past its expiry, and still used until refused).
            log("cloud_token_loaded",
                expires_at=utc(self._exp) if self._exp else None,
                expires_in_s=self.expires_in(),
                expired=self._exp is not None and self._exp <= _wall())

    def _dropped(self) -> bool:
        """An account's token whose account was dropped while a call was in
        flight (`async_drop_account_token`): no lock is on that account any
        more, so its store is never written again (review r50-fix #6)."""
        return ACCOUNTS.get(self.key) is not self

    def _stored_login(self, entry: Any) -> tuple[Any, tuple[str, str]] | None:
        """The login to sign in with, and the entry holding it: the asking
        entry's own, else any loaded lock entry of the account's."""
        own = stored_login(entry)
        if own and _same_account(entry, self.key):
            return entry, own
        for lock in _locks(self.hass):
            if (getattr(lock, "state", None) is ConfigEntryState.LOADED
                    and _same_account(lock, self.key)
                    and (login := stored_login(lock)) is not None):
                return lock, login
        return None

    async def _async_login(self, entry: Any, log: Callable[..., None],
                           reason: str, **extra: Any) -> str:
        found = self._stored_login(entry)
        if found is None:
            log("cloud_login_skipped", reason=reason, why="no_stored_login")
            raise NoStoredLogin
        holder, (email, password_hash) = found
        self.logins += 1
        try:
            token = await self._login(email, password_hash)
        except CloudAuthError as err:
            if err.step != STEP_LOGIN:
                raise
            dropped = async_reject_login(self.hass, holder, err.cod,
                                         password_hash, email=email)
            log("cloud_login_rejected", reason=reason, cod=err.cod,
                locks_dropped=dropped,
                note="stored login dropped on every lock holding it; "
                     "Repairs raised once; never retried")
            await self.async_clear()
            raise LoginRejected from err
        except Exception as err:
            log("cloud_login_failed", reason=reason, error=type(err).__name__,
                cod=getattr(err, "cod", None), login=self.logins)
            raise
        await self._async_keep(log, token, reason, login=self.logins, **extra)
        return token

    async def _async_keep(self, log: Callable[..., None], token: str, reason: str,
                          **extra: Any) -> None:
        times = token_times(token)
        self._token = token
        self._exp = times[1] if times else None
        if times is None:
            log("cloud_login", reason=reason, claims="unreadable",
                note="no readable expiry: reused until a server refuses it",
                **extra)
        else:
            iat, exp = times
            log("cloud_login", reason=reason, issued_at=utc(iat),
                expires_at=utc(exp), lifetime_s=round(exp - iat),
                expires_in_s=self.expires_in(), **extra)
        if self._dropped():
            return
        await self._store.async_save({"token": token, "exp": self._exp,
                                      "saved_at": _wall()})


ACCOUNTS: dict[str, _Token] = {}
"""Each account's token, by `account.account_key`: one per account however
many locks it holds."""


def _account_token(hass: HomeAssistant, email: str,
                   login: Callable[[str, str], Awaitable[str]]) -> _Token:
    """The account's token, made and put into `ACCOUNTS` with no await
    between. One left by another Home Assistant instance (one process has one;
    tests make many) is not this one's."""
    key = account_key(email)
    token = ACCOUNTS.get(key)
    if token is None or token.hass is not hass:
        token = ACCOUNTS[key] = _Token(hass, account_storage_key(key), key, login)
    return token


async def async_drop_account_token(hass: HomeAssistant, email: str | None,
                                   leaving: str | None = None) -> None:
    """With no lock entry left on the account `email` names (`leaving`, an
    entry on its way out, not counted), the account's token store and its
    place in `ACCOUNTS` go. An account a lock still uses keeps its token; no
    email is a no-op."""
    if not email:
        return
    key = account_key(email)
    if any(_same_account(lock, key) for lock in _locks(hass, leaving=leaving)):
        return
    ACCOUNTS.pop(key, None)
    await Store(hass, STORAGE_VERSION, account_storage_key(key)).async_remove()


async def async_remove_account_token(hass: HomeAssistant, entry: Any) -> None:
    """A lock entry removed: with the last lock entry of its account gone,
    the account's token store and its place in `ACCOUNTS` go too. Home
    Assistant has already dropped the entry, so it is not among the locks.
    A lock moved to another account drops the old one's token at the move
    (`async_drop_account_token`, from the config flow)."""
    await async_drop_account_token(hass, entry.data.get(CONF_EMAIL),
                                   leaving=entry.entry_id)


class CloudTokenCache:
    """A lock entry's front to its account's token: every call goes to the
    token of the account the entry's email names now, looked up at the call;
    an entry with no email has no token and signs in nowhere. The front's logs
    writer takes the records of the calls it makes."""

    def __init__(self, hass: HomeAssistant, entry: Any,
                 login: Callable[[str, str], Awaitable[str]],
                 log: Callable[..., None]) -> None:
        self._hass = hass
        self._entry = entry
        self._login = login
        self._log = log

    def _shared(self, email: str | None = None) -> _Token | None:
        """The token of the account `email` names (the entry's own email when
        none is given); None for an entry with no email."""
        if account_storage_pending(self._hass):
            return None
        email = email or self._entry.data.get(CONF_EMAIL)
        return _account_token(self._hass, str(email), self._login) if email else None

    def _refuse(self, reason: str) -> NoReturn:
        """The entry holds no email, so no token can be fetched."""
        self._log("cloud_login_skipped", reason=reason, why="no_stored_login")
        raise NoStoredLogin

    def _managed(self):
        manager = active_accounts(self._hass)
        if manager is not None and (key := manager.key_for(self._entry)):
            return manager, key
        return None

    @staticmethod
    async def _async_drop_refused(manager, key: str, revision: int, refused: str,
                                  why: str | None) -> None:
        """No login can renew `refused`. A REST refusal only marks the session
        expired, so the push keeps its email and token (rework #113); any other
        refusal (the broker's) drops it."""
        if why == "refused_cloud":
            await manager.async_expire_session(key, revision, refused)
        else:
            await manager.async_invalidate(key, revision=revision, token=refused,
                                           why=why or "refused")

    async def _async_managed_token(self, manager, key: str, refused: str | None = None,
                                   why: str | None = None) -> str:
        async with manager.renewals.setdefault(key, asyncio.Lock()):
            session = manager.session(key)
            if session and session["token"] != refused:
                return session["token"]
            revision = manager.auth_revision(key)
            login = manager.login(key)
            if (why == "refused_mqtt" and login is None
                    and (kept := manager.push_session(key)) is not None
                    and kept["token"] != refused):
                # Another caller already replaced the token the broker refused.
                return kept["token"]
            if login is None:
                if refused is not None:
                    await self._async_drop_refused(manager, key, revision, refused, why)
                self._refuse("session_ended")
            try:
                token = await self._login(*login)
            except CloudAuthError as err:
                if err.step != STEP_LOGIN:
                    raise
                if await manager.async_invalidate(key, revision=revision,
                                                  password_hash=login[1], cod=err.cod):
                    raise LoginRejected from err
            else:
                if await manager.async_set_session(key, revision, session_record(login[0], token)):
                    self._log("cloud_login", reason="refused" if refused else "none_stored")
                    return token
            if (session := manager.session(key)) and session["token"] != refused:
                return session["token"]
            if refused is not None and manager.login(key) is None:
                # The login went while renewing. A session kept for the push
                # past its `exp` is not in `session()`, so the refused token is
                # matched on the stored one (rework #113).
                await self._async_drop_refused(
                    manager, key, manager.auth_revision(key), refused, why)
            self._refuse("account_changed")

    @property
    def email(self) -> str | None:
        if managed := self._managed():
            manager, key = managed
            return manager.email(key)
        login = stored_login(self._entry, self._hass)
        return login[0] if login else None

    @property
    def expires_at(self) -> float | None:
        """The held token's `exp`, wall-clock seconds; None if unknown."""
        if managed := self._managed():
            manager, key = managed
            session = manager.push_session(key)
            return session["expires"] if session else None
        token = self._shared()
        return None if token is None else token._exp

    @property
    def logins(self) -> int:
        token = self._shared()
        return 0 if token is None else token.logins

    def expires_in(self) -> int | None:
        if self._managed():
            expires = self.expires_at
            return round(expires - _wall()) if expires is not None else None
        token = self._shared()
        return None if token is None else token.expires_in()

    async def async_token(self) -> str:
        """The token held (or stored), expired or not; a login only when there
        is none. A server's refusal renews it (`async_renew`)."""
        if managed := self._managed():
            return await self._async_managed_token(*managed)
        token = self._shared()
        if token is None:
            self._refuse("none_stored")
        return await token.async_token(self._entry, self._log)

    async def async_push_token(self) -> str:
        """The Wi-Fi push's token: `async_token`, or, with no login and the
        session past its `exp`, the one kept for the push (rework #113)."""
        if managed := self._managed():
            manager, key = managed
            if manager.login(key) is None and manager.session(key) is None:
                if (kept := manager.push_session(key)) is not None:
                    return kept["token"]
            return await self._async_managed_token(manager, key)
        return await self.async_token()

    async def async_renew(self, refused: str, why: str) -> str:
        """A server refused `refused`: replace it, unless that already happened.

        `why` is `refused_mqtt` or `refused_cloud`.
        """
        if managed := self._managed():
            return await self._async_managed_token(*managed, refused, why)
        token = self._shared()
        if token is None:
            self._refuse(why)
        return await token.async_renew(self._entry, self._log, refused, why)

    async def async_call(self, call: Callable[[str], Awaitable[Any]]) -> Any:
        """Run a REST call with the token; on a token refusal, renew and run
        it once more. A second refusal is the caller's error."""
        token = await self.async_token()
        try:
            return await call(token)
        except CloudTokenExpired as err:
            self._log("cloud_token_refused", step=err.step, cod=err.cod,
                      expires_in_s=self.expires_in())
            token = await self.async_renew(token, "refused_cloud")
            return await call(token)

    async def async_adopt(self, token: str, email: str | None = None) -> None:
        """Keep a token a typed sign-in just obtained (the Logbook page's names sync), in
        the token of the account it was typed for (`email`), never the one
        the entry held before."""
        if active_accounts(self._hass) is not None:
            # Verified sign-in commits the session and account policy together.
            return
        account = self._shared(email)
        if account is not None:
            await account.async_adopt(self._log, token)
