"""What the link's credential refusals lead to on the Home Assistant side
(owner, 2026-10-24; the rule is `credential_refusals.py`).

The link counts each lock's refusals over the hour and names an action; this
module carries it out: a notice, a fetch of the codes with the saved login,
or the notice that opens the sign-in. Nothing here talks to the lock.
"""

from __future__ import annotations

from typing import Any, Callable

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import CONF_HOUSE_CODE, CONF_LOCK_UUID, CONF_MASTER_CODE, DOMAIN
from .credential_refusals import (
    PASSWORD_ERROR_TEXT,
    REFETCH,
    SIGN_IN,
    SYSTEM_ERROR,
    SYSTEM_ERROR_TEXT,
    RefusalWindow,
)

WINDOWS_KEY = f"{DOMAIN}_refusal_windows"
"""`hass.data` key: each lock's `RefusalWindow`, by address, so the count
outlives a reload and a setup retry."""


def refusal_window(hass: HomeAssistant, address: str) -> RefusalWindow:
    """The lock's refusal window, made on first use and kept for the run."""
    windows: dict[str, RefusalWindow] = hass.data.setdefault(WINDOWS_KEY, {})
    return windows.setdefault(address.upper(), RefusalWindow())


def notice_id(address: str, action: str) -> str:
    """One notice per lock and kind: a later one replaces it, never stacks."""
    return f"{DOMAIN}_refused_{address.replace(':', '').lower()}_{action}"


def credential_handler(hass: HomeAssistant, entry: Any, address: str,
                       name: str | Callable[[], str],
                       logs: Callable[..., None]) -> Callable[[str], None]:
    """The callback the link calls with an action (`set_credential_callback`).

    `name` is the notices' title: a string, or a callable read at notice time
    so a lock renamed since setup shows its new name."""

    @callback
    def handle(action: str) -> None:
        if action == SYSTEM_ERROR:
            persistent_notification.async_create(
                hass, SYSTEM_ERROR_TEXT, title=name() if callable(name) else name,
                notification_id=notice_id(address, SYSTEM_ERROR))
        elif action == SIGN_IN:
            # The link opens the sign-in itself (its reauth callback); this is
            # the words beside it.
            persistent_notification.async_create(
                hass, PASSWORD_ERROR_TEXT, title=name() if callable(name) else name,
                notification_id=notice_id(address, SIGN_IN))
        elif action == REFETCH:
            hass.async_create_background_task(
                async_refetch_codes(hass, entry, logs),
                f"{DOMAIN} refetch codes {address}")

    return handle


@callback
def dismiss_sign_in_notice(hass: HomeAssistant, address: str) -> None:
    """The lock accepted the codes at setup: the password-error words go, and
    the "System error" words too (rework #71: a third `FA` can come while
    the refetch that mends the lock is still running)."""
    persistent_notification.async_dismiss(hass, notice_id(address, SIGN_IN))
    persistent_notification.async_dismiss(hass, notice_id(address, SYSTEM_ERROR))


async def async_refetch_codes(hass: HomeAssistant, entry: Any,
                              logs: Callable[..., None]) -> str:
    """Fetch the lock's codes again with the saved login (the second `FA` or
    `FF` within the hour).

    Changed codes are saved to the entry and the entry reloads: its setup
    proves them on the lock, and a refusal there is counted like any other.
    Unchanged codes, no saved login, or any failure change nothing. Returns
    the outcome, which `credential_refetch` records; never the codes."""
    from .account import stored_login
    from .account_signin import async_reject_saved_login, login_revision
    from .cloud import (
        STEP_LOGIN,
        CloudAuthError,
        CloudError,
        async_fetch_account,
        cloud_available,
    )
    from .config_flow import _parse

    outcome = "failed"
    error: str | None = None
    try:
        login = stored_login(entry, hass)
        if login is None or not cloud_available():
            outcome = "no_saved_login"
            return outcome
        email, password_hash = login
        revision = login_revision(hass, email)
        try:
            locks = await async_fetch_account(
                async_get_clientsession(hass), email, password_hash)
        except CloudAuthError as err:
            outcome = "login_refused"
            if err.step == STEP_LOGIN:
                # The same as the sign-in's: the server refused the pair
                # itself, so it is dropped and the account's card raised.
                await async_reject_saved_login(
                    hass, entry, email, password_hash, err.cod, revision)
            return outcome
        except (CloudError, TimeoutError, OSError):
            outcome = "unreachable"
            return outcome
        mine = str(entry.data.get(CONF_LOCK_UUID, "")).lower().replace(":", "")
        lock = next((lk for lk in locks or [] if lk.uuid_hex.replace(":", "") == mine), None)
        if lock is None:
            outcome = "lock_not_on_account"
            return outcome
        stored, _ = _parse({
            CONF_MASTER_CODE: str(entry.data.get(CONF_MASTER_CODE, "")),
            CONF_LOCK_UUID: str(entry.data.get(CONF_LOCK_UUID, "")),
            CONF_HOUSE_CODE: str(entry.data.get(CONF_HOUSE_CODE, "")),
        })
        fetched, _ = _parse({
            CONF_MASTER_CODE: lock.master_code,
            CONF_LOCK_UUID: lock.uuid_hex,
            CONF_HOUSE_CODE: lock.house_code,
        })
        if fetched is None:
            outcome = "fetched_unusable"
            return outcome
        if stored is not None and fetched == stored:
            outcome = "codes_unchanged"
            return outcome
        hass.config_entries.async_update_entry(entry, data={
            **entry.data,
            CONF_MASTER_CODE: fetched.master_code,
            CONF_LOCK_UUID: fetched.uuid.hex(),
            CONF_HOUSE_CODE: fetched.house_code,
        })
        hass.config_entries.async_schedule_reload(entry.entry_id)
        outcome = "codes_saved"
        return outcome
    except Exception as err:  # noqa: BLE001 - a fetch must never break the lock
        outcome, error = "failed", type(err).__name__
        return outcome
    finally:
        try:
            if error is None:
                logs("credential_refetch", outcome=outcome)
            else:
                logs("credential_refetch", outcome=outcome, error=error)
        except Exception:  # noqa: BLE001
            pass


__all__ = [
    "WINDOWS_KEY", "async_refetch_codes", "credential_handler", "dismiss_sign_in_notice",
    "notice_id", "refusal_window",
]
