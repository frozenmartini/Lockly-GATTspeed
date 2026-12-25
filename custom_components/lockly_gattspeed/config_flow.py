"""Config flow: find the lock over BLE, then prove its credentials on it.

**The radio half** identifies a lock by its BLE address, which is the
`unique_id`. Discovery has to work off the *local name* -- `fff0` is not in
the advertisement and the manufacturer data is Apple/HomeKit, so neither of
Home Assistant's narrow matcher types is available. The name is also
shortened, differently depending on who is scanning, so only the prefix is
ever matched.

**The credential half has one route: signing in to the Lockly account.** The
three values it returns cannot be obtained any other way -- the lock uuid is
never advertised and no BLE read exposes it -- so a hand-entry form could only
ever be completed by someone who had already fetched them from this same
place.

The cloud is therefore a **setup-time** dependency and only that: nothing on
the command path ever calls `cloud.py`, the values it returns do not expire,
and an entry already set up keeps working with the vendor unreachable. When
the key material is absent the flow aborts rather than offering a step that
could only fail.

**Credentials are proved against the lock before an entry is created**, by
running the real connection object once. A typo in a master code is otherwise
invisible until the lock answers an opaque `F3` some time later, from a code
path that reads like a broken integration rather than a wrong digit.

`VERSION = 1`. **Do not bump it without adding `async_migrate_entry`** -- that
is the one change here that can strand a working configuration.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

import voluptuous as vol
from bleak.exc import BleakError

from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
    async_last_service_info,
    async_scanner_count,
)
from homeassistant.config_entries import (
    SOURCE_IGNORE,
    SOURCE_REAUTH,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_ADDRESS, CONF_EMAIL, CONF_NAME, CONF_PASSWORD
from homeassistant.core import HomeAssistant, callback
from homeassistant import data_entry_flow as flow
from homeassistant.data_entry_flow import section
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers import selector

from .cloud import (
    STEP_LOGIN,
    CloudAuthError,
    CloudError,
    CloudKeysUnavailable,
    CloudLock,
    CloudUserName,
    LockMembership,
    async_fetch_account,
    cloud_available,
    sha256_hex,
    shared_names,
)
from .paddock import (
    CONF_PHONE_ID,
    SUBENTRY_PHONE,
    is_lock,
    is_paddock,
    name_error,
    phones,
    tracked,
)
from . import notify_phones
from .automation_feed import NO_NAME, listed, tracker_entity_id, who_options
from .sidecar_card import SUBENTRY_BOARD, is_old_sidecar_card, is_sidecar_entry
from .sidecar_config_flow import (
    SUBENTRY_SIDECAR_PHONE,
    SidecarBoardFlow,
    SidecarPhoneFlow,
    SidecarSetupMixin,
    _async_enabled,
    _enabled,
)
from .const import (
    APPLE_HOME_DETECTED,
    APPLE_HOME_SHOWN_CHOICES,
    AUTOLOCK_CHOICES,
    AUTOLOCK_OFF,
    CONF_APPLE_HOME_SHOWN,
    CONF_APP_NAME,
    CONF_AUTOLOCK_DELAY,
    CONF_LOGBOOK,
    CONF_PUSH,
    CONF_DOOR_CONTACT,
    DOOR_CONTACT_DEVICE_CLASSES,
    CONF_HOUSE_CODE,
    CONF_LOCK_NAME,
    CONF_LOCK_UUID,
    CONF_MASTER_CODE,
    CONF_NAME_SHARED,
    CONF_PASSWORD_HASH,
    CONF_PROPERTY_ID,
    CONF_CREDENTIAL_NAMES,
    CONF_USER_NAMES,
    CONF_WIFI_SET_UP,
    DEFAULT_LOGBOOK,
    DEFAULT_PUSH,
    DOMAIN,
    LOCAL_NAME_PREFIXES,
    LOCK_SETTINGS,
    LOGBOOK_SETTINGS,
    SUBENTRY_LOCK_COMPONENT,
    autolock_seconds,
)
from .credential_names import credential_rows
from . import summary_picture
from . import name_rename, names_sync
from .link_activity import names_by_credential_now
from .lock_name import automatic_title, shown_name
from .account import (
    account_key,
    async_share_login,
    async_store_login,
    facts_changes,
    lock_facts,
    stored_login,
)
from .account_signin import (
    AccountMismatch, AccountStorageError, SignInChanged, account_storage_pending, accounts,
    active_accounts, async_finish_on_cancel, async_reject_saved_login, async_sign_in,
    lock_id, login_revision,
)
from .link import CredentialError, LocklyError, LocklyLink, UnsupportedModel
from .logs import Logs, async_logs_ready
from .proto import Creds, ProtoError
from .token_cache import async_drop_account_token, session_record
from . import fcm_hub
from .proto.crypto import check_master_code

_LOGGER = logging.getLogger(__name__)

MIN_UUID_BYTES = 12
"""`derive_key` reads `uuid[8..11]` and `uuid[0:4]`. Below twelve bytes there
is no key to build, and the failure downstream is opaque."""
CONF_REMEMBER_LOGIN = "remember_login"


async def _async_flow_logs(hass: HomeAssistant, journal: str,
                           address: str | None) -> Logs:
    """A flow's logs front: journal `config-flow`, `cloud-enrolment` or
    `cloud-names`, for the flow's lock. Its developer file is
    `<journal>-<address without colons>`, switched by the install marker like
    every other file this component writes. `async_logs_ready` is called by
    its module name, which the multi-lock tests patch."""
    await async_logs_ready(hass)
    return Logs(hass, kind=f"{journal}-{_address_suffix(address)}",
                journal=journal, address=address)


async def _async_log_login_shared(hass: HomeAssistant, address: str | None,
                                  source: str, siblings: int | None) -> None:
    """A sign-in that reached the account's other locks says how many.

    Its own short logs file, as for a changed route. A count only: never the
    email, the hash or any lock's identity.
    """

    if siblings is None:
        return
    logs = await _async_flow_logs(hass, "cloud-enrolment", address)
    logs("account_login_shared", source=source, siblings=siblings)
    await logs.async_close(outcome="login shared")


def _address_suffix(address: str | None) -> str:
    """A lock's address, colon-free, for a logs file's name.

    The developer files are named to the second, so two flows for two locks
    in one second would otherwise resolve to one filename and interleave. The
    address is owner-identifying, which is why the file stays local and the
    diagnostics dump never carries the filename."""
    return (address or "unknown").replace(":", "")


def _is_lockly(info: BluetoothServiceInfoBleak) -> bool:
    """Prefix only.

    The local name is *shortened* -- `PGK` through an ESPHome raw scan, longer
    through BlueZ, because BlueZ merges the scan response and the raw API does
    not. Matching a full model name works on one scanner and silently fails on
    the other.
    """
    return bool(info.name) and info.name.upper().startswith(LOCAL_NAME_PREFIXES)


class LocklyGattspeedConfigFlow(SidecarSetupMixin, ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._address: str | None = None
        self._ble_name: str | None = None
        self._discovered: dict[str, str] = {}
        self._cloud_locks: list[CloudLock] = []
        # Indexes into `self._cloud_locks` the pickers may show; None: every lock.
        self._listed_locks: list[int] | None = None
        # The home ids the home picker offers, in its order.
        self._homes: list[int] = []
        # The chosen lock's people, read in the sign-in session; None when
        # the roster could not be read. Handed to the entry by `_finish`.
        self._cloud_names: tuple[CloudUserName, ...] | None = None
        # The chosen lock's PINs, fingerprints, eBadges and RFID cards (rework
        # #51, #54), the same hand-off.
        self._cloud_credentials: tuple[Any, ...] | None = None
        # The chosen lock's facts (`lock_facts`: model, hub kind, Wi-Fi, shared
        # name and home), handed to the entry by `_finish`.
        self._cloud_facts: dict[str, Any] = {}
        self._cloud_app_name: str = ""
        # (email, password SHA-256 hex) from a sign-in that worked. The typed
        # password itself is dropped as soon as it is hashed.
        self._cloud_login: tuple[str, str] | None = None
        self._cloud_token: str | None = None
        self._membership: LockMembership | None = None
        self._cloud_revision: int | None = None
        self._previous_account: tuple[str | None, int] | None = None
        self._remember_login = False
        self._cloud_managed = False
        self._pending_account: dict[str, Any] | None = None
        self._siblings_shared: int | None = None
        """Set by `_finish` when a sign-in was passed to the account's other
        locks: how many were updated. None when there was no login."""
        self._left_account: str | None = None
        """Set by `_finish` when a reauth's sign-in moved the lock to another
        Lockly account: the email it was on before, whose saved token goes
        once no lock is left on that account."""
        self._left_login: tuple[str | None, str | None] | None = None
        """Set by `_finish` at a reauth, before the entry is written: the
        email and lock uuid the entry had, so a move to another
        account forgets the lock on the old account's Cloud Notifications
        device (rework #49)."""

    # ── Discovery ──────────────────────────────────────────────────────────

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()
        self._address = discovery_info.address
        self._ble_name = discovery_info.name
        self.context["title_placeholders"] = {"name": discovery_info.name}
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return await self.async_step_cloud()
        self._set_confirm_only()
        return self.async_show_form(
            step_id="bluetooth_confirm",
            description_placeholders={
                "name": self._ble_name or self._address or "",
                **self._signal(),
            },
        )

    def _signal(self) -> dict[str, str]:
        """How well this lock is heard, and by which radio.

        `async_last_service_info` is the newest advertisement over a
        **connectable** route, so `source` names the adapter or proxy that
        would actually carry the connection. That is the question someone asks
        after putting a proxy by the door: *is it being used?* -- and an
        integration cannot answer it by choosing, because Home Assistant's
        bluetooth manager picks the route itself. It can only report.

        Reported, never enforced. A weak signal is a reason to warn, not a
        reason to refuse: this project's own bench runs connected and held at
        signal levels that look alarming written down.
        """
        info = (
            async_last_service_info(self.hass, self._address, connectable=True)
            if self._address
            else None
        )
        if info is None:
            return {"rssi": "unknown", "source": "unknown"}
        return {"rssi": str(info.rssi), "source": str(info.source)}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """A lock; the Paddock and a Sidecar's card only once a lock is set up.

        The Paddock is optional (owner, 2026-09-25: offering it at the first
        setup "make it seems like its not optional"). So the first setup adds
        a lock, and the choice appears only in a home that already has one and
        no Paddock yet. The Sidecar card is offered while the house has none
        and a board with the Sidecar firmware is about: it is created with
        that board, and the next is added with **Add Sidecar** on it.

        The Paddock is offered on every install: without the development
        overlay it is the list of the home's phones, for their notifications.
        The Sidecar's card is held back there (Step G), however many Sidecar
        boards are about.
        """
        entries = [e for e in self.hass.config_entries.async_entries(DOMAIN)
                   if getattr(e, "source", None) != SOURCE_IGNORE]
        if not any(is_lock(e) for e in entries):
            return await self.async_step_lock(user_input)
        options = ["lock"]
        if not any(is_paddock(e) for e in entries):
            options.append("paddock")
        # Awaited every time, before the boards are asked: this primes the
        # loader. Held back without the overlay: no Sidecar, whatever boards
        # are about.
        if (await _async_enabled(self.hass) and not self._sidecar_exists()
                and self._new_sidecars()):
            options.append("sidecar")
        if options == ["lock"]:
            return await self.async_step_lock(user_input)
        return self.async_show_menu(step_id="user", menu_options=options)

    async def async_step_lock(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick from what is already in range.

        Paired with the manifest matchers rather than replacing them: a lock
        that has not fired discovery -- because nothing was scanning when it
        last advertised -- can still be added this way.
        """
        if user_input is not None:
            self._address = user_input[CONF_ADDRESS]
            self._ble_name = self._discovered.get(self._address)
            await self.async_set_unique_id(self._address, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            return await self.async_step_cloud()

        if not async_scanner_count(self.hass, connectable=True):
            # Distinct from "no lock in range", and the distinction matters:
            # a container install with no adapter passed through, and no proxy
            # configured, has no radio at all. Telling that person their lock
            # is out of range sends them to walk around the house with it.
            return self.async_abort(reason="no_bluetooth")

        configured = self._async_current_ids()
        found = [
            info
            for info in async_discovered_service_info(self.hass, connectable=True)
            if _is_lockly(info) and info.address not in configured
        ]
        self._discovered = {info.address: info.name for info in found}
        if not found:
            return self.async_abort(reason="no_devices_found")

        return self.async_show_form(
            step_id="lock",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ADDRESS): vol.In(
                        {
                            # Strongest first: with several locks the nearest
                            # is nearly always the one being set up, and the
                            # number is the whole point of showing it.
                            info.address: f"{info.name} ({info.address}) -- {info.rssi} dBm"
                            for info in sorted(
                                found, key=lambda i: i.rssi, reverse=True
                            )
                        }
                    )
                }
            ),
        )
    # ── The cloud fetch ────────────────────────────────────────────────────

    async def async_step_cloud(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Sign in and read the account's locks and people for setup."""
        if not cloud_available():
            # No RSA key material in this build. There is no second route to
            # fall back to any more, so say so plainly rather than show a form
            # whose every submission would fail.
            return self.async_abort(reason="cloud_unavailable")

        errors: dict[str, str] = {}
        if user_input is not None:
            email = user_input[CONF_EMAIL].strip()
            manager = accounts(self.hass)
            try:
                await manager.async_load()
            except AccountStorageError:
                return self._show_cloud({"base": "account_storage"})
            key = account_key(email)
            self._cloud_revision = manager.revision(key)
            if self.source == SOURCE_REAUTH:
                old_key = manager.key_for(self._get_reauth_entry())
                self._previous_account = (old_key, manager.revision(old_key))
            self._remember_login = bool(user_input.get(CONF_REMEMBER_LOGIN, False))
            self._cloud_token = None
            self._membership = None
            password_hash = sha256_hex(user_input[CONF_PASSWORD])
            del user_input
            # A logs file for the one network round trip in this integration.
            # Counts and outcomes only -- never the address, never the
            # password, never a code that comes back.
            logs = await _async_flow_logs(self.hass, "cloud-enrolment", self._address)
            outcome = "no attempt"
            try:
                logs("signin_attempt", account_chars=len(email))
                locks = await async_fetch_account(
                    async_get_clientsession(self.hass), email, password_hash,
                    on_verified=self._set_cloud_proof,
                )
            except CloudKeysUnavailable as err:
                # Guarded at the top of this step, so arriving here means the
                # key material went away mid-flow. Nothing to fall back to.
                outcome = "cloud route unavailable"
                logs("unavailable", error=str(err))
                return self.async_abort(reason="cloud_unavailable")
            except CloudAuthError as err:
                outcome = "rejected"
                logs("rejected", error=str(err))
                errors["base"] = "cloud_auth"
            except (CloudError, TimeoutError, OSError) as err:
                outcome = "unreachable"
                logs("failed", error=type(err).__name__, detail=str(err))
                errors["base"] = "cloud_unreachable"
            else:
                if not locks:
                    outcome = "account holds no usable lock"
                    logs("empty_account")
                    errors["base"] = "cloud_no_locks"
                else:
                    outcome = f"{len(locks)} lock(s) fetched"
                    # Per lock, how many people the roster gave; None where it
                    # could not be read. Counts only -- never a name.
                    # How each lock reaches Lockly: facts only, never the hub
                    # serial or the IoT client id they are read from.
                    logs("fetched", locks=len(locks), people=[
                        None if lock.user_names is None else len(lock.user_names)
                        for lock in locks],
                        hub_kinds=[lock.hub_kind for lock in locks],
                        wifi_set_up=[lock.wifi_set_up for lock in locks],
                        hub_incomplete=[lock.hub_incomplete for lock in locks])
                    self._cloud_locks = locks
                    self._cloud_login = (email, password_hash)
                    self._listed_locks = None
                    if self.source != SOURCE_REAUTH:
                        # One Lockly home per Home Assistant (rework #49):
                        # the house's home lists its locks only; with none
                        # yet and more than one home, ask which.
                        house = self._house_property()
                        homes = list(dict.fromkeys(
                            lock.property_id for lock in locks
                            if lock.property_id is not None))
                        if house is not None:
                            listed = [index for index, lock in enumerate(locks)
                                      if lock.property_id == house]
                            if listed:
                                self._listed_locks = listed
                        elif len(homes) > 1:
                            self._homes = homes
                            return await self.async_step_pick_property()
                    return await self._async_offer_locks()
            finally:
                await logs.async_close(outcome=outcome)

        return self._show_cloud(errors)

    def _set_cloud_proof(self, token: str, membership: LockMembership) -> None:
        self._cloud_token = token
        self._membership = membership

    def _house_property(self) -> int | None:
        """The house's Lockly home: the `CONF_PROPERTY_ID` of the first lock
        entry whose value is not None (rework #49). Ignored entries and
        entries that are not a lock are skipped, as `async_step_user` does;
        an entry holding None (a lock with no home) is passed over."""
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if getattr(entry, "source", None) == SOURCE_IGNORE or not is_lock(entry):
                continue
            home = entry.data.get(CONF_PROPERTY_ID)
            if home is not None:
                return home
        return None

    async def _async_offer_locks(self) -> ConfigFlowResult:
        """One listed lock is proved and saved at once; several go to the
        lock picker (rework #49)."""
        listed = (self._listed_locks if self._listed_locks is not None
                  else list(range(len(self._cloud_locks))))
        if len(listed) == 1:
            return await self._async_use_cloud_lock(self._cloud_locks[listed[0]])
        return await self.async_step_pick_lock()

    async def async_step_pick_property(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Which Lockly home this Home Assistant is for (rework #49).

        Shown at setup when the account has more than one home and no lock
        of the house has one yet. The answer lists that home's locks only.
        """
        if user_input is not None:
            home = self._homes[int(user_input["property_index"])]
            self._listed_locks = [
                index for index, lock in enumerate(self._cloud_locks)
                if lock.property_id == home
            ]
            return await self._async_offer_locks()
        return self._show_pick_property()

    def _show_pick_property(self) -> ConfigFlowResult:
        """The home picker, built in one place (rework #49). A home is named
        by the first of its locks that carries the home's name, else
        `HOME_FALLBACK` with its place in the dropdown."""
        labels: dict[str, str] = {}
        for index, home in enumerate(self._homes):
            name = next(
                (lock.property_name for lock in self._cloud_locks
                 if lock.property_id == home and lock.property_name),
                None,
            )
            labels[str(index)] = name or HOME_FALLBACK.format(index + 1)
        return self.async_show_form(
            step_id="pick_property",
            data_schema=vol.Schema({vol.Required("property_index"): vol.In(labels)}),
            description_placeholders={
                "name": self._ble_name or self._address or "",
                "notice": SETUP_NAME_SHARED_NOTICE
                if shared_names(self._cloud_locks)
                else "",
            },
        )

    def _show_cloud(self, errors: dict[str, str] | None = None) -> ConfigFlowResult:
        """The sign-in form, built in one place.

        Reached from the step itself and from a proving connection that failed
        with no other lock left to choose -- the same two-copies trap
        `_show_pick_lock` already closes.
        """
        fields = {vol.Required(CONF_EMAIL): str, vol.Required(CONF_PASSWORD): str}
        if self.source != SOURCE_REAUTH:
            fields[vol.Optional(CONF_REMEMBER_LOGIN, default=False)] = bool
        return self.async_show_form(
            step_id="cloud",
            data_schema=vol.Schema(fields),
            errors=errors or {},
            description_placeholders={"name": self._ble_name or self._address or ""},
        )

    async def async_step_pick_lock(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Which of the account's locks is the one in front of us.

        The account can hold several and the BLE name is shortened differently
        by different scanners, so matching it automatically would be guessing.
        The list is ordered to put a plausible match first and the person
        confirms.
        """
        if user_input is not None:
            return await self._async_use_cloud_lock(
                self._cloud_locks[int(user_input["lock_index"])]
            )

        return self._show_pick_lock()

    def _show_pick_lock(self, errors: dict[str, str] | None = None) -> ConfigFlowResult:
        """The picker, built in one place.

        Both the step and its error path show this form, and they were
        briefly two copies of the same schema -- which is how a list that
        renders one way on first sight and another after a failure happens.
        """
        discovered = (self._ble_name or "").upper()

        def rank(item: tuple[int, CloudLock]) -> tuple[int, str]:
            lock = item[1]
            name = (lock.ble_name or "").upper()
            matched = bool(name) and bool(discovered) and (
                name.startswith(discovered) or discovered.startswith(name)
            )
            return (0 if matched else 1, lock.name or lock.ble_name or lock.model)

        return self.async_show_form(
            step_id="pick_lock",
            data_schema=vol.Schema(
                {
                    vol.Required("lock_index"): vol.In(
                        {
                            str(index): " -- ".join(
                                part
                                for part in (lock.name, lock.ble_name, lock.model)
                                if part
                            )
                            or f"Lock {index + 1}"
                            for index, lock in sorted(
                                enumerate(self._cloud_locks), key=rank
                            )
                            if self._listed_locks is None
                            or index in self._listed_locks
                        }
                    )
                }
            ),
            errors=errors or {},
            description_placeholders={
                "name": self._ble_name or self._address or "",
                "notice": SETUP_NAME_SHARED_NOTICE
                if shared_names(self._cloud_locks)
                else "",
            },
        )

    async def _async_use_cloud_lock(self, lock: CloudLock) -> ConfigFlowResult:
        """Put cloud-fetched values through a syntax parse and a proving connection.

        They arrive from a vendor server, which makes them no more likely to be
        *right* for the lock actually in front of us -- the account may hold
        several. So they are parsed and proved by a connection, and a mismatch
        is reported against the picker rather than silently saved.
        """
        errors: dict[str, str] = {}
        self._cloud_names = lock.user_names
        self._cloud_credentials = lock.credentials
        self._cloud_facts = lock_facts(lock, self._cloud_locks)
        self._cloud_app_name = lock.name
        user_input = {
            CONF_MASTER_CODE: lock.master_code,
            CONF_LOCK_UUID: lock.uuid_hex,
            CONF_HOUSE_CODE: lock.house_code,
        }
        creds, field_error = _parse(user_input)
        if creds is None:
            # WARNING, not DEBUG, and deliberately. A record the account holds
            # but this cannot use is rare, is shown to the person as a dead
            # end, and is undiagnosable without knowing which field was wrong
            # -- and an installation running `logger.default: warning` never
            # sees a DEBUG line. The field *name* only; never its value.
            _LOGGER.warning(
                "cloud record for %s is unusable: bad %s",
                lock.name or "<unnamed lock>",
                ", ".join(sorted(field_error)) or "record",
            )
            errors["base"] = "cloud_bad_record"
            return await self._async_cloud_failed(errors)
        try:
            model = await self._async_validate(creds)
        except CredentialError:
            errors["base"] = "cloud_wrong_lock"
            return await self._async_cloud_failed(errors)
        except UnsupportedModel as err:
            return self.async_abort(
                reason="unsupported_model",
                description_placeholders={"error": str(err)},
            )
        except (LocklyError, TimeoutError, OSError, BleakError, ProtoError) as err:
            # `BleakError`: no radio could reach the lock (each try's last
            # attempt, as setup learned, `__init__.py`); `ProtoError`: an
            # answer that does not parse. Both are "cannot connect".
            _LOGGER.debug("validation could not reach the lock: %s", err)
            errors["base"] = "cannot_connect"
            return await self._async_cloud_failed(errors)
        if self.source == SOURCE_REAUTH:
            return await async_finish_on_cancel(self._async_finish_cloud_lock(
                creds, model, self._get_reauth_entry(),
            ))
        return await self._async_finish_cloud_lock(creds, model)

    async def _async_finish_cloud_lock(
        self, creds: Creds, model: str, reauth: Any = None,
    ) -> ConfigFlowResult:
        left_key = left_email = left_channel = left_token = None
        if reauth is not None:
            await self._async_log_facts_changes(
                facts_changes(reauth.data, self._cloud_facts))
        if self._cloud_login and self._cloud_revision is not None:
            manager = accounts(self.hass)
            email, password_hash = self._cloud_login
            key = account_key(email)
            old_key = manager.key_for(reauth) if reauth is not None else None
            old_email = (manager.email(old_key) or reauth.data.get(CONF_EMAIL)
                         if reauth is not None else None)
            old_session = manager.session(old_key)
            old_uuid = reauth.data.get(CONF_LOCK_UUID) if reauth is not None else None
            remember = self._remember_login if reauth is None and key not in manager.records else None
            membership = self._membership
            apply_args = dict(
                email=email, password_hash=password_hash,
                verified=list(membership.ids if membership is not None
                              else (item.uuid_hex for item in self._cloud_locks)),
                revision=self._cloud_revision, remember=remember,
                new_lock=creds.uuid.hex(), replacing=reauth,
                previous_account=self._previous_account,
                session=session_record(email, self._cloud_token) if self._cloud_token else None,
                complete=membership is None or membership.complete,
            )
            if reauth is None:
                # A new lock: Home Assistant has not created its entry yet, and
                # a flow can still be dropped before it does. Saving the account
                # now could leave one with no installed lock, so the save waits
                # for `async_on_create_entry`, which runs after the entry exists.
                self._pending_account = apply_args
                self._cloud_managed = True
            else:
                try:
                    self._siblings_shared = await self._async_apply_account(
                        manager, apply_args)
                except AccountMismatch:
                    return self._show_cloud({"base": "account_mismatch"})
                except SignInChanged:
                    return self._show_cloud({"base": "account_changed"})
                except AccountStorageError:
                    return self._show_cloud({"base": "account_storage"})
                self._cloud_managed = True
                if old_key and (old_key != key or lock_id(old_uuid) != creds.uuid.hex()):
                    left_key, left_email, left_channel = old_key, old_email, old_uuid
                    left_token = old_session["token"] if old_session is not None else None
        elif reauth is not None and (manager := active_accounts(self.hass)):
            self._cloud_managed = manager.key_for(reauth) is not None
        result = self._finish(creds, model)
        self._cloud_token = None
        self._membership = None
        self._cloud_login = None
        if reauth is not None:
            try:
                if left_key is not None:
                    await fcm_hub.async_forget_left(
                        self.hass, reauth.entry_id, left_email, left_channel,
                        token=left_token, key=left_key,
                    )
                elif self._left_account is not None:
                    email, channel = self._left_login
                    await fcm_hub.async_forget_left(self.hass, reauth.entry_id, email, channel)
                    await async_drop_account_token(self.hass, self._left_account)
            finally:
                self.hass.config_entries.async_schedule_reload(reauth.entry_id)
        if reauth is not None:
            await _async_log_login_shared(
                self.hass, self._address, "reauth", self._siblings_shared)
        return result

    @staticmethod
    async def _async_apply_account(manager: Any, args: dict[str, Any]) -> int:
        return await manager.async_apply(
            args["email"], args["password_hash"], args["verified"],
            **{key: value for key, value in args.items()
               if key not in ("email", "password_hash", "verified")})

    async def async_on_create_entry(self, result: ConfigFlowResult) -> ConfigFlowResult:
        """Save the account only once Home Assistant has created the lock entry.

        If the save fails the lock keeps working over Bluetooth and the person
        is told to sign in again under *Account settings*.
        """
        args, self._pending_account = self._pending_account, None
        if args is None:
            return result
        try:
            self._siblings_shared = await self._async_apply_account(
                accounts(self.hass), args)
        except (AccountMismatch, SignInChanged, AccountStorageError) as err:
            _LOGGER.warning("the Lockly account was not saved after setup: %s",
                            type(err).__name__)
            result["description"] = "account_not_saved"
            return result
        await _async_log_login_shared(
            self.hass, self._address, "setup", self._siblings_shared)
        return result

    async def _async_log_facts_changes(self, changes: dict[str, Any]) -> None:
        """A reauth that found one of the lock's facts changed says so.

        Its own short logs file, because the sign-in's has closed by the time
        a picked lock is proved. Facts only.
        """
        if not changes:
            return
        logs = await _async_flow_logs(self.hass, "cloud-enrolment", self._address)
        logs("lock_route_changed", source="reauth", changes=changes)
        await logs.async_close(outcome="lock route changed")

    async def _async_cloud_failed(self, errors: dict[str, str]) -> ConfigFlowResult:
        """Send a failed cloud attempt somewhere the person can act.

        Back to the picker when there is a choice left to make, otherwise to
        the sign-in step. Repeating the sign-in is not the empty gesture it
        would be if these values were fixed: the account holds the *current*
        master code, so re-fetching is exactly what recovers a lock whose code
        was changed on its own keypad -- which is the case reauth exists for.
        """
        if len(self._cloud_locks) > 1:
            return self._show_pick_lock(errors)
        self._cloud_locks = []
        return self._show_cloud(errors)

    async def _async_validate(self, creds: Creds) -> str:
        """Run the real connection object once, then put it away.

        Deliberately not a syntactic check with a hopeful message. This
        connects, reads status and learns the model -- the same path setup
        takes -- so "the credentials are wrong", "this model has no capability
        row" and "the lock is out of range" are told apart here, where the
        person can still do something about it, rather than at the first
        command.

        It takes the lock's only BLE slot for a few seconds. That is the cost
        of not creating an entry that was never going to work.
        """
        assert self._address is not None
        if self.source == SOURCE_REAUTH:
            await self._async_release_entry_link()
        logs = await _async_flow_logs(self.hass, "config-flow", self._address)
        link = LocklyLink(
            self.hass,
            address=self._address,
            name=self._ble_name or "Lockly",
            creds=creds,
            logs=logs,
        )
        try:
            # The radio line hands a turn on only at the lock's advert (Step
            # W4), and a link with no heartbeat hears none: this connect would
            # ask one radio and then wait out the line's bound for the next.
            # Setup gives every lock its heartbeat before the first connect
            # (`__init__.py`); the proving link gets it the same way, and
            # `async_stop` below stops it.
            link.start_heartbeat()
            await link.async_start()
            assert link.caps is not None
            return link.caps.model
        finally:
            # Always, including on the success path: the entry's own link is
            # created at setup and the lock accepts exactly one at a time.
            try:
                await link.async_stop()
            except Exception as stop_err:  # noqa: BLE001
                # Cleanup must never replace the exception it is cleaning up
                # after. `async_stop` guards only bleak's retry set around
                # the disconnect; anything else raised here would supersede
                # a `CredentialError` in flight and turn "wrong codes" into
                # "cannot connect". Same guard as setup.
                logs("teardown_failed", error=type(stop_err).__name__,
                     detail=str(stop_err))
            await logs.async_close(outcome="validation finished")

    async def _async_release_entry_link(self) -> None:
        """Reauth runs beside a loaded entry whose link may still hold the
        lock's only BLE slot.

        The runtime credential failure that starts a reauth does not drop the
        link -- the lock answers F3 and stays connected -- so the proving
        connection would contend with it. Stop it first: it was already
        useless, every poll on it fails, and a successful reauth reloads the
        entry and builds a new one. If the reauth is abandoned after this,
        the entry stays loaded with its link down until the next reload,
        which is the honest state for stale codes.
        """
        entry = self._get_reauth_entry()
        data = getattr(entry, "runtime_data", None)
        link = getattr(data, "link", None)
        if link is None:
            return  # setup never finished, so nothing is holding the slot
        await link.async_stop()

    def _finish(self, creds: Creds, model: str) -> ConfigFlowResult:
        """Persist what was proved, not what was typed.

        `_parse` strips separators and case before the proving connection,
        so the values in `creds` are the ones the lock accepted. Saving the
        typed form once let a colon-separated lock ID through validation and
        into the entry, where setup's `bytes.fromhex` refused it on every
        start.
        """
        assert self._address is not None
        data = {
            CONF_ADDRESS: self._address,
            CONF_LOCK_NAME: self._ble_name or model,
            CONF_MASTER_CODE: creds.master_code,
            CONF_LOCK_UUID: creds.uuid.hex(),
            CONF_HOUSE_CODE: creds.house_code,
        }
        if self._cloud_login and not self._cloud_managed:
            data[CONF_EMAIL], data[CONF_PASSWORD_HASH] = self._cloud_login
        # The lock's facts (`lock_facts`): written at setup, refreshed by reauth.
        data.update(self._cloud_facts)
        # The lock's name in the Lockly app, beside the facts and not one of
        # them (`CONF_APP_NAME`); an empty name is not stored.
        if self._cloud_app_name:
            data[CONF_APP_NAME] = self._cloud_app_name
        if self._cloud_names:
            # Setup moves these into the entry's names store and deletes the
            # key; see `CONF_USER_NAMES`.
            data[CONF_USER_NAMES] = [
                [person.user_id, person.first, person.last]
                for person in self._cloud_names
            ]
        if self._cloud_credentials:
            # The same hand-off for the credentials; see `CONF_CREDENTIAL_NAMES`.
            data[CONF_CREDENTIAL_NAMES] = credential_rows(self._cloud_credentials)
        if self.source == SOURCE_REAUTH:
            # The entry has an update listener (every Option applies live,
            # Step K), and core reports `async_update_reload_and_abort` on such
            # an entry (2026.9.3; an error from 2026.12.0). The listener
            # applies Options only, so reauth schedules the reload itself:
            # new credentials take effect through a fresh setup, as before.
            entry = self._get_reauth_entry()
            old = (entry.data.get(CONF_EMAIL), entry.data.get(CONF_PASSWORD_HASH))
            if self._left_login is None:
                self._left_login = (old[0], entry.data.get(CONF_LOCK_UUID))
            # The card's title follows the app's name only while it is still
            # one we set (`lock_name.automatic_title`).
            if self._cloud_app_name and automatic_title(entry):
                result = self.async_update_and_abort(
                    entry, title=self._cloud_app_name, data_updates=data)
            else:
                result = self.async_update_and_abort(entry, data_updates=data)
            if self._cloud_managed and (CONF_EMAIL in entry.data or CONF_PASSWORD_HASH in entry.data):
                self.hass.config_entries.async_update_entry(
                    entry, data={key: value for key, value in entry.data.items()
                                 if key not in (CONF_EMAIL, CONF_PASSWORD_HASH)},
                )
            if self._cloud_login and not self._cloud_managed:
                # The account's other locks get the new saved login too (email
                # and hash only, no reload), so none of them asks again.
                self._siblings_shared = async_share_login(
                    self.hass, entry, old, *self._cloud_login)
                if old[0] and account_key(old[0]) != account_key(self._cloud_login[0]):
                    self._left_account = old[0]
            return result
        if self._cloud_login and not self._cloud_managed:
            self._siblings_shared = async_share_login(
                self.hass, None, (None, None), *self._cloud_login)
        return self.async_create_entry(title=shown_name(data, ""), data=data)

    # ── Reauth ─────────────────────────────────────────────────────────────

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Reached at the third `FF` from the lock inside an hour (owner,
        2026-10-24, `credential_refusals`); `F3` and `FA` never open it.

        The stored credentials never expire on their own. The one thing that
        invalidates them is the master code being changed on the lock, so the
        fix is to be told the new one -- there is no token to refresh. The
        saved login fetches it first, once (owner, 2026-10-07); the sign-in
        form is the fallback.
        """
        self._address = entry_data[CONF_ADDRESS]
        self._ble_name = entry_data.get(CONF_LOCK_NAME)
        entry = self._get_reauth_entry()
        login = stored_login(entry, self.hass)
        if login is not None and cloud_available():
            result = await self._async_reauth_with_stored_login(entry, login)
            if result is not None:
                return result
        return await self.async_step_cloud()

    async def _async_reauth_with_stored_login(
        self, entry: Any, login: tuple[str, str]
    ) -> ConfigFlowResult | None:
        """Fetch the new codes with the saved login before asking for a password.

        The account holds the lock's current codes, and the entry keeps the
        email and password hash for exactly this. One sign-in, once per
        reauth: anything short of new codes for this lock returns None and
        the sign-in form is shown as before.

        **Only codes that differ from the entry's go on.** Identical codes
        proved again would reload the entry onto the codes the lock just
        refused, and the next refusal would start this again -- a loop of
        sign-ins and connections with nobody asked. With nothing new to try,
        the person decides.

        Changed codes are proved on the lock like any sign-in's
        (`_async_use_cloud_lock`); a failure there shows its error on the
        form, so it is never silent.
        """
        email, password_hash = login
        revision = login_revision(self.hass, email)
        manager = active_accounts(self.hass)
        managed_key = manager.key_for(entry) if manager is not None else None
        if managed_key is not None:
            self._cloud_revision = manager.revision(managed_key)
            self._previous_account = (managed_key, self._cloud_revision)
        logs = await _async_flow_logs(self.hass, "cloud-enrolment", self._address)
        outcome = "no attempt"
        try:
            logs("signin_attempt", account_chars=len(email), login="stored",
                 source="reauth")
            try:
                locks = await async_fetch_account(
                    async_get_clientsession(self.hass), email, password_hash,
                    **({"on_verified": self._set_cloud_proof} if managed_key else {}),
                )
            except CloudAuthError as err:
                outcome = "rejected"
                if err.step == STEP_LOGIN:
                    # The server refused the pair itself: drop it on every lock
                    # holding it and raise the account's one card, so the
                    # next reauth of any of them goes straight to the form
                    # A refusal at a later call says nothing about it.
                    dropped = await async_reject_saved_login(
                        self.hass, entry, email, password_hash, err.cod, revision)
                    logs("rejected", error=str(err), step=err.step,
                         locks_dropped=dropped)
                else:
                    logs("rejected", error=str(err), step=err.step)
                return None
            except (CloudError, TimeoutError, OSError) as err:
                outcome = "unreachable"
                logs("failed", error=type(err).__name__, detail=str(err))
                return None
            except Exception as err:  # noqa: BLE001
                # The saved login is a shortcut, never the only way through:
                # whatever breaks it, the form is still there.
                outcome = "failed"
                logs("failed", error=type(err).__name__, detail=str(err))
                return None
            if not locks:
                outcome = "account holds no usable lock"
                logs("empty_account")
                return None
            mine = str(entry.data.get(CONF_LOCK_UUID, "")).lower().replace(":", "")
            lock = next(
                (lk for lk in locks if lk.uuid_hex.replace(":", "") == mine), None)
            if lock is None and len(locks) == 1:
                lock = locks[0]
            self._cloud_locks = locks
            self._cloud_login = login
            if lock is None:
                # Several locks and none with this entry's id: the person
                # picks, still without typing a password.
                outcome = f"{len(locks)} lock(s) fetched, none matched"
                logs("reauth_fetched", locks=len(locks), matched=False)
                return await self.async_step_pick_lock()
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
            if stored is not None and fetched == stored:
                outcome = "codes unchanged"
                logs("codes_unchanged")
                self._cloud_locks = []
                self._cloud_login = None
                return None
            outcome = "new codes fetched"
            logs("reauth_fetched", locks=len(locks), matched=True)
        finally:
            await logs.async_close(outcome=outcome)
        return await self._async_use_cloud_lock(lock)

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Each lock has two subentries, *Lock* and *Logbook*, each with a
        gear, and the type's header button is *Account settings*
        (`LockComponentFlow`). No entry has a *Configure* gear of its own:
        there is no options flow. Phones live in the Paddock.
        Its row has **Add phone**, and every phone on it has a gear for its
        notifications (`PaddockPhoneFlow`, owner 2026-12-12). The Sidecar
        card's row has **Add Sidecar**, which puts another board on it
        (`SidecarBoardFlow`, owner 2026-12-20), and *Pair phone with
        Sidecar*, which adds a phone to be listened for (owner, 2026-11-17,
        #30): an iPhone by pairing it with a board, an Android phone by its
        Companion app's beacon. A card from before the boards moved into one
        card offers neither.

        The Sidecar's is listed only where the development overlay is
        available: this is synchronous, so it reads what the loader settled
        and never imports (a loaded Sidecar entry has settled it; before that
        nothing is offered)."""
        if is_paddock(config_entry):
            return {SUBENTRY_PHONE: PaddockPhoneFlow}
        if is_lock(config_entry):
            return {SUBENTRY_LOCK_COMPONENT: LockComponentFlow}
        if not _enabled():
            return {}
        if is_sidecar_entry(config_entry) and not is_old_sidecar_card(config_entry):
            return {SUBENTRY_BOARD: SidecarBoardFlow,
                    SUBENTRY_SIDECAR_PHONE: SidecarPhoneFlow}
        return {}


def suggesting(value: Any) -> dict[str, Any]:
    """A form field's current value as a suggestion, for fields that may be
    emptied. Never as a default: Home Assistant runs the form's schema over
    what was sent, so a default comes back in place of a cleared field."""
    return {"description": {"suggested_value": value}} if value else {}


def _parse(user_input: dict[str, Any]) -> tuple[Creds | None, dict[str, str]]:
    """Syntax first, so an unusable record does not cost a connection attempt.

    Each failure names the field it belongs to, for the warning the caller
    logs; the person sees `cloud_bad_record`.
    """
    master_code = user_input[CONF_MASTER_CODE].strip()
    uuid_hex = user_input[CONF_LOCK_UUID].strip().lower().replace(":", "")
    house_code = user_input[CONF_HOUSE_CODE].strip()

    if not master_code.isdigit():
        return None, {CONF_MASTER_CODE: "not_digits"}
    try:
        check_master_code(master_code)
    except ValueError:
        return None, {CONF_MASTER_CODE: "bad_master_code"}

    try:
        uuid = bytes.fromhex(uuid_hex)
    except ValueError:
        return None, {CONF_LOCK_UUID: "not_hex"}
    if len(uuid) < MIN_UUID_BYTES:
        return None, {CONF_LOCK_UUID: "uuid_too_short"}

    if not house_code.isdigit():
        return None, {CONF_HOUSE_CODE: "not_digits"}

    return Creds(master_code=master_code, uuid=uuid, house_code=house_code), {}


AUTOLOCK_GREYED = "autolock_greyed"
"""The Door sensor page's greyed copy of the auto-lock dropdown, shown until a sensor is chosen (owner, 2026-12-16:
"This help reduce jumping"). It is never saved."""


def _picture_rows(rows: Mapping[str, Any]) -> dict[Any, Any]:
    """Form rows that only carry a picture, in their help text (HA Form Lab page 1): a list with
    nothing to tick, each shown live by its own `visible=` condition. `default=[]` keeps a value in a shown row, as the
    conditions need. The save never reads them: each step saves its own keys by name."""
    return {
        flow.Optional(key, default=[], visible=[condition]): selector.SelectSelector(
            selector.SelectSelectorConfig(options=[], multiple=True, mode=selector.SelectSelectorMode.LIST))
        for key, condition in rows.items()
    }


def _autolock_dropdown(*, read_only: bool = False) -> selector.SelectSelector:
    return selector.SelectSelector(selector.SelectSelectorConfig(
        options=list(AUTOLOCK_CHOICES), translation_key="autolock_delay",
        mode=selector.SelectSelectorMode.DROPDOWN, read_only=read_only))


def _feeds(lock: Mapping[str, Any], **changes: Any) -> dict[str, Any]:
    """The lock's feeds as `summary_picture` takes them."""
    feeds = {key: lock[key] for key in ("broadcast", "door", "cloud", "apple")}
    return {**feeds, **changes}


NAME_SHARED_NOTICE = (
    "**Another lock on your Lockly account has the same name as this one.** "
    "A Lockly notification names a lock only by its name, so Home Assistant "
    "cannot tell the two apart and will not say who locked or unlocked this "
    "one. Everything else works. To fix it, give each lock its own name in "
    "the Lockly app, then open the *Logbook* gear beneath this lock on the "
    "Lockly GATTspeed integration page, turn on "
    "*Import names from Lockly* and press Submit."
)
"""Shown on the *Cloud Feeds* page when the entry's `name_shared` is
true: another lock of the account carries this lock's name (rework #49)."""

SETUP_NAME_SHARED_NOTICE = (
    "**Some locks on this account share a name.** A Lockly notification names "
    "a lock only by its name, so for those locks Home Assistant will not say "
    "who locked or unlocked. Everything else works. To fix it, give each lock "
    "its own name in the Lockly app, then open the *Logbook* gear beneath the "
    "lock on the Lockly GATTspeed integration page and turn on "
    "*Import names from Lockly* and press Submit."
)
"""Shown on the setup's lock picker and home picker when any two locks of the
account share a name (rework #49). No lock is refused."""

HOME_FALLBACK = "Home {}"
"""The home picker's label for a home whose name the account does not give;
filled with the home's place in the dropdown (rework #49)."""


_LOGBOOK_SECTIONS = ("people", "pin", "fingerprint", "ebadge", "card")
"""The Logbook page's parts, in order (rework #108): the people (a `0x52`
lock's *Names*, a `0x22` lock's *Lockly admin*), then each credential kind."""

_LOGBOOK_NAMES_INTRO = (
    "These names appear in new Logbook entries, phone notifications and automations. "
    "Your edits stay in Home Assistant. Clear a field to use the name from the Lockly app."
)

LOGBOOK_BOX_CAPS = {"people": 32, "pin": 64, "fingerprint": 32, "ebadge": 32, "card": 32}
"""How many boxes each part has room for (fixed keys `n01`.. in the strings,
whose labels and helps are placeholders: Home Assistant keeps a step's texts
until it restarts). A lock with more shows the first ones by slot number."""

_KIND_WORDS = {"people": ("Person", "people"), "pin": ("PIN", "PINs"),
               "fingerprint": ("Fingerprint", "fingerprints"), "ebadge": ("eBadge", "eBadges"),
               "card": ("RFID card", "RFID cards")}

_SEEN_HELP = "No name in Lockly. Seen in the Logbook."


@dataclass(frozen=True)
class _Box:
    """One name box: the `NameEdits` kind and key it edits, the text it was
    drawn with, its label and its help line."""

    kind: str
    key: int
    drawn: str
    label: str
    help: str


def _box_label(kind: str, key: int, by_credential: bool) -> str:
    if kind != "people":
        return f"{_KIND_WORDS[kind][0]} {key}"
    if key == 0:
        return ("Person 0 · also names PIN 0, the admin PIN" if by_credential
                else "Person 0 · account holder")
    if key == 1:
        return "Person 1 · sub-admin"
    return f"Person {key}"


def _logbook_boxes(link: Any, by_credential: bool
                   ) -> tuple[dict[tuple[str, str], _Box], dict[str, str]]:
    """The page's boxes, `(section, "nNN") -> _Box`, and each capped part's
    line. A `0x52` lock: one per person Lockly lists, the user named or the
    records used. A `0x22` lock: the Lockly admin (user 0), then one per
    PIN, fingerprint, eBadge and RFID card slot, plus an empty box for each
    slot the records used that has no name."""
    people = getattr(link, "user_names_store", None)
    credentials = getattr(link, "credential_names_store", None)
    edits = getattr(link, "name_edits", None)
    lockly_people = people.lockly_names if people is not None else {}
    shown_people = people.names if people is not None else {}
    boxes: dict[tuple[str, str], _Box] = {}
    more: dict[str, str] = {}
    for sec in _LOGBOOK_SECTIONS if by_credential else ("people",):
        if sec == "people":
            keys = set(lockly_people) | set(shown_people)
            if edits is not None:
                keys |= set(edits.seen("people"))
            if by_credential:
                keys &= {0}
        else:
            if credentials is None:
                continue
            keys = set(credentials.tables.get(sec, {})) | set(credentials.shown(sec))
            if edits is not None:
                keys |= set(edits.seen(sec))
        ordered = sorted(keys)
        cap = LOGBOOK_BOX_CAPS[sec]
        if len(ordered) > cap:
            ordered = ordered[:cap]
            more[sec] = f"The first {cap} {_KIND_WORDS[sec][1]} are shown."
        for index, key in enumerate(ordered, start=1):
            if sec == "people":
                lockly, shown = lockly_people.get(key), shown_people.get(key)
            else:
                lockly, shown = credentials.lockly_label(sec, key), credentials.shown_name(sec, key)
            if lockly:
                help_line = f"Lockly: {lockly}" + (" · changed here" if shown != lockly else "")
            else:
                help_line = _SEEN_HELP
            boxes[(sec, f"n{index:02d}")] = _Box(sec, key, shown or "",
                                                 _box_label(sec, key, by_credential), help_line)
    return boxes, more


def _logbook_placeholders(labels: Mapping[str, str], helps: Mapping[str, str],
                          sections: tuple[str, ...], more: Mapping[str, str], *,
                          first_section: str | None) -> dict[str, str]:
    """Every placeholder a Logbook step's texts name, filled: the boxes'
    labels and helps, the first section's shared help and each part's capped line."""
    out: dict[str, str] = {}
    for sec in sections:
        for index in range(1, LOGBOOK_BOX_CAPS[sec] + 1):
            out[f"{sec}_l{index:02d}"] = labels.get(f"{sec}_l{index:02d}", "")
            out[f"{sec}_h{index:02d}"] = helps.get(f"{sec}_h{index:02d}", "")
        out[f"{sec}_intro"] = _LOGBOOK_NAMES_INTRO + " " if sec == first_section else ""
        out[f"{sec}_more"] = " " + more[sec] if sec in more else ""
    return out


def _counted(count: int, kind: str) -> str:
    one, many = {"people": ("person", "people"), "pin": ("PIN", "PINs"),
                 "fingerprint": ("fingerprint", "fingerprints"),
                 "ebadge": ("eBadge", "eBadges"), "card": ("RFID card", "RFID cards")}[kind]
    return f"{count} {one if count == 1 else many}"


def _sync_result_line(sync: Any) -> str:
    """The import result and instructions at the top of Logbook settings."""
    if isinstance(sync.this, dict):
        read = ", ".join(_counted(int(sync.this.get(kind, 0)), kind)
                         for kind in ("pin", "fingerprint", "ebadge", "card"))
    else:
        read = _counted(int(sync.this or 0), "people")
    text = f"The list for this lock includes **{read}**."
    if sync.others:
        text += f" GATTspeed also imported names and labels for {', '.join(sync.others)}."
    if sync.partial:
        text += f" GATTspeed received no names or labels for {', '.join(sync.partial)}."
    if sync.failed:
        text += f" GATTspeed couldn’t import names and labels for {', '.join(sync.failed)} because of an error."
    if sync.skipped:
        reason = "it isn’t running" if len(sync.skipped) == 1 else "they aren’t running"
        text += f" GATTspeed skipped {', '.join(sync.skipped)} because {reason}."
    return (
        text + "\n\nAny names or labels you edited on this form are already saved. "
        "If you changed **Enable Logbook**, leave **Import names from Lockly** off "
        "and press **Submit** again to save that change.\n\n"
    )


class LockComponentFlow(ConfigSubentryFlow):
    """Each lock's two subentries, *Lock* and *Logbook*, and the type's
    header button, *Account settings*: one flow for the three.

    - **The gear** (`reconfigure`) opens the page of the subentry it is on,
      by the subentry's unique ID (its title is the user's): the Lock gear
      the lock's settings menu, the Logbook gear the Logbook page.
    - **The header button** (`user`) is *Account settings*. Every way out of
      it is a form or an abort, so it never creates a subentry.

    Every save writes the lock entry's options and ends with an abort; the
    lock's update listener (`live_options._LiveOptions`) applies what changed,
    with no reload (K2; owner, 2026-10-13: "nothing need setup that need
    restart"). The radio is not chosen, so no step here releases the link.
    There is no logs on/off setting: the logs file is switched by the install
    marker.
    """

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """*Account settings*, the header button (rework #111). The lock it
        was opened from does not choose the account: the form resolves it."""
        return await self.async_step_account_settings()

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """The gear: the Lock or the Logbook page, by the subentry's unique ID."""
        unique_id = self._get_reconfigure_subentry().unique_id
        if unique_id == LOCK_SETTINGS:
            return await self.async_step_init()
        if unique_id == LOGBOOK_SETTINGS:
            return await self.async_step_logbook(user_input)
        return self.async_abort(reason="unknown_component")

    def _lock_shown(self) -> dict[str, Any]:
        """What the Lock gear shows for this lock: its feeds and which rows it has.

        Cloud feed is offered only where the lock's own Wi-Fi is set up (owner, 2026-11-26), and counts only there: a
        stored switch without Wi-Fi does nothing (`const.CONF_PUSH`). Apple Home only for a model that can be paired.
        A lock that names its records by credential is the `0x22` command set, which announces its changes itself:
        it has the Broadcast row instead, and no Cloud feed or Apple Home. With no link and nothing stored, the `0x52`
        rows and timings are shown."""
        entry = self._get_entry()
        options = entry.options
        link = self._link()
        broadcast = names_by_credential_now(link)
        wifi = not broadcast and entry.data.get(CONF_WIFI_SET_UP) is True
        homekit = not broadcast and bool(getattr(getattr(link, "caps", None), "supports_homekit", False))
        return {
            "broadcast": broadcast,
            "door": bool(options.get(CONF_DOOR_CONTACT)),
            "cloud": wifi and bool(options.get(CONF_PUSH, DEFAULT_PUSH)),
            "apple": self._apple_shown() if homekit else "not_paired",
            "wifi": wifi,
            "homekit": homekit,
        }

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """The Lock gear's menu: the lock's settings, each its own page.

        Above the menu, the summary picture: how soon a lock or unlock made at
        the lock shows, for this lock's feeds (`summary_picture`; round 11,
        owner 2026-12-17), with what Lock state, Dispatch and Logbook are under
        their columns (owner 2026-12-24). Each row's title carries its
        setting; Basic feed and Broadcast are always on (HA Form Lab pages 50
        and 52)."""
        lock = self._lock_shown()
        statuses = {"basic": "Always on"}
        if lock["broadcast"]:
            statuses["broadcast"] = "Always on"
        statuses["door_contact"] = summary_picture.on_off(lock["door"])
        if lock["wifi"]:
            statuses["push"] = summary_picture.on_off(lock["cloud"])
        if lock["homekit"]:
            statuses["apple_home"] = summary_picture.APPLE_WORD[lock["apple"]]
        placeholders = {f"{option}_title": summary_picture.menu_title(option, status)
                        for option, status in statuses.items()}
        return self.async_show_menu(
            step_id="init", menu_options=list(statuses),
            description_placeholders={
                "lock_name": self._get_entry().title,
                "picture": summary_picture.picture_markdown(summary_picture.timings(**_feeds(lock))),
                "door_contact_help": summary_picture.door_menu_help(lock["broadcast"]),
                **placeholders,
            })

    async def async_step_basic(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """The Basic feed row: always on, with nothing to set, so it opens the
        menu again (HA Form Lab page 50)."""
        return await self.async_step_init()

    async def async_step_account_settings(
        self, user_input: dict[str, Any] | None = None,
    ) -> SubentryFlowResult:
        """Resolve the selected account without using the lock the flow was
        opened on."""
        manager = accounts(self.hass)
        try:
            await manager.async_load()
        except AccountStorageError:
            return self.async_abort(reason="account_storage")
        labels: dict[str, list[str]] = {}
        has_unassociated = False
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if not is_lock(entry) or not entry.data.get(CONF_LOCK_UUID):
                continue
            if (key := manager.key_for(entry)) is not None:
                labels.setdefault(key, []).append(entry.title)
            else:
                has_unassociated = True
        choices = {key: ", ".join(sorted(names)) for key, names in labels.items()}
        if has_unassociated:
            choices["new"] = "Other Lockly account"
        if user_input is not None:
            selected = user_input["account"]
            if selected not in choices:
                return self.async_abort(reason="account_unavailable")
            self._account_settings_key = None if selected == "new" else selected
            return await self.async_step_account_sign_in()
        if not labels or len(choices) == 1:
            self._account_settings_key = next(iter(labels), None)
            return await self.async_step_account_sign_in()
        return self.async_show_form(
            step_id="account_settings", data_schema=vol.Schema({
                vol.Required("account"): vol.In(choices),
            }),
        )

    async def async_step_account_sign_in(
        self, user_input: dict[str, Any] | None = None,
    ) -> SubentryFlowResult:
        manager = accounts(self.hass)
        key = getattr(self, "_account_settings_key", None)
        if key is not None and key not in manager.records:
            return self.async_abort(reason="account_unavailable")
        errors = {}
        remember = manager.remember(key)
        if user_input is not None:
            remember = bool(user_input.get(CONF_REMEMBER_LOGIN, remember))
            email = user_input.get(CONF_EMAIL, "").strip()
            password = user_input.get(CONF_PASSWORD, "")
            try:
                revision = self._account_settings_revision
                if revision != manager.revision(key):
                    raise SignInChanged
                if email or password or key is None:
                    if not (email and password):
                        errors["base"] = "account_credentials_required"
                    else:
                        await async_sign_in(self.hass, key, email, password,
                                            revision=revision, remember=remember)
                elif remember and manager.login(key) is None:
                    errors["base"] = "account_credentials_required"
                elif not remember and manager.remember(key):
                    await manager.async_disable(key, revision)
                if not errors:
                    return self.async_abort(reason="account_saved")
            except AccountMismatch:
                errors["base"] = "account_mismatch"
            except SignInChanged:
                errors["base"] = "account_changed"
                remember = manager.remember(key)
            except AccountStorageError:
                errors["base"] = "account_storage"
            except CloudAuthError:
                errors["base"] = "cloud_auth"
            except (CloudError, TimeoutError, OSError):
                errors["base"] = "cloud_unreachable"
        self._account_settings_revision = manager.revision(key)
        return self.async_show_form(
            step_id="account_sign_in", errors=errors, data_schema=vol.Schema({
                vol.Optional(CONF_REMEMBER_LOGIN, default=remember): bool,
                vol.Optional(CONF_EMAIL): str,
                vol.Optional(CONF_PASSWORD): str,
            }),
        )

    async def async_step_apple_home(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """The Apple Home row: what we detect of the lock's Apple Home pairing,
        read when the page opens, each pairing its own page with its own words
        and picture (HA Form Lab pages 80 to 82; owner, 2026-12-18: "3 pages
        depending on what's paired"). A lock not heard yet opens the Not paired
        page with one line in place of its timetable and note. No switch (rework #39,
        owner 2026-11-22: "We already read all adverts from lock. And that is
        enough as live detection."): the behaviour follows the lock's own word.

        The input is passed on, so a Submit sent here lands where it would on
        the page itself. The overlay's answer is awaited first, so the page
        chosen and its development dropdown agree on the override."""
        await _async_enabled(self.hass)
        state = self._lock_shown()["apple"]
        if state == "home_assistant":
            return await self.async_step_apple_home_home_assistant(user_input)
        if state == "apple":
            return await self.async_step_apple_home_apple(user_input)
        return await self.async_step_apple_home_not_paired(user_input)

    async def async_step_apple_home_not_paired(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """The Apple Home page for a lock not paired (or not heard yet)."""
        return await self._apple_page(user_input, step_id="apple_home_not_paired")

    async def async_step_apple_home_home_assistant(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """The Apple Home page for a lock paired to Home Assistant's HomeKit Device."""
        return await self._apple_page(user_input, step_id="apple_home_home_assistant")

    async def async_step_apple_home_apple(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """The Apple Home page for a lock paired to an Apple Home hub."""
        return await self._apple_page(user_input, step_id="apple_home_apple")

    async def _apple_page(self, user_input: dict[str, Any] | None, *, step_id: str) -> SubentryFlowResult:
        """One Apple Home page: its sentence and fold follow `step_id`, its
        timetable and note the state shown. Submit saves nothing new.

        With the development overlay present, a dropdown on top chooses what
        the Lock gear *shows* (`CONF_APPLE_HOME_SHOWN`, owner 2026-12-17: "Only
        display"), its picture swapping live; that is the only thing saved. The
        words follow it on the next open."""
        dev = await _async_enabled(self.hass)
        if user_input is not None:
            shown = user_input.get(CONF_APPLE_HOME_SHOWN)
            if dev and shown in APPLE_HOME_SHOWN_CHOICES:
                return self._save({CONF_APPLE_HOME_SHOWN: shown})
            return self._save({})
        lock = self._lock_shown()

        def picture(state: str) -> str:
            if state == "not_heard":
                return summary_picture.not_heard_picture()
            return summary_picture.page_picture("apple", state, **_feeds(lock, apple=state))

        placeholders = summary_picture.opening(step_id.replace("apple_home_", "apple-", 1))
        if not dev:
            return self.async_show_form(
                step_id=step_id, data_schema=vol.Schema({}),
                description_placeholders={**placeholders, "picture": picture(lock["apple"])})
        detected = self._apple_home_state()
        shown = self._get_entry().options.get(CONF_APPLE_HOME_SHOWN, APPLE_HOME_DETECTED)
        if shown not in APPLE_HOME_SHOWN_CHOICES:
            shown = APPLE_HOME_DETECTED
        rows = {f"apple_{choice}": {"field": CONF_APPLE_HOME_SHOWN, "value": choice}
                for choice in APPLE_HOME_SHOWN_CHOICES}
        schema = {
            flow.Required(CONF_APPLE_HOME_SHOWN, default=shown): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=list(APPLE_HOME_SHOWN_CHOICES), translation_key=CONF_APPLE_HOME_SHOWN,
                    mode=selector.SelectSelectorMode.DROPDOWN)),
            **_picture_rows(rows),
        }
        for choice in APPLE_HOME_SHOWN_CHOICES:
            placeholders[f"apple_{choice}_picture"] = picture(
                detected if choice == APPLE_HOME_DETECTED else choice)
        return self.async_show_form(
            step_id=step_id, data_schema=vol.Schema(schema),
            description_placeholders={**placeholders, "picture": ""})

    def _apple_shown(self) -> str:
        """The Apple Home state the Lock gear shows: the development
        override when one is chosen and the overlay is present, else the
        detected one. Display only: nothing that acts reads this."""
        shown = self._get_entry().options.get(CONF_APPLE_HOME_SHOWN, APPLE_HOME_DETECTED)
        if shown != APPLE_HOME_DETECTED and shown in APPLE_HOME_SHOWN_CHOICES and _enabled():
            return shown
        return self._apple_home_state()

    def _apple_home_state(self) -> str:
        """`not_paired`, `apple`, `home_assistant` or `not_heard`: the link's
        word, else the lock's last advertisement Home Assistant holds."""
        link = self._link()
        if link is None:
            return "not_heard"
        paired = getattr(link, "_homekit_paired", None)
        if paired is None:
            # Nothing heard since the start: the held advertisement, its own
            # device id naming the hub (the link has none of its own yet).
            advertised = getattr(link, "advertised_homekit_paired", None)
            paired = advertised() if advertised is not None else None
            if paired:
                return link.advertised_homekit_hub() or "apple"
        if paired is None:
            return "not_heard"
        if not paired:
            return "not_paired"
        return "home_assistant" if link._homekit_hub_entry() is not None else "apple"

    async def async_step_broadcast(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """The Bluetooth broadcast page of a lock with the older `0x22`
        commands: always on, nothing to set, so one body (HA Form Lab page 79).
        Submit saves nothing new."""
        if user_input is not None:
            return self._save({})
        lock = self._lock_shown()
        return self.async_show_form(
            step_id="broadcast", data_schema=vol.Schema({}),
            description_placeholders={
                "picture": summary_picture.page_picture("broadcast", "on", **_feeds(lock)),
                **summary_picture.opening("broadcast"),
            })

    async def async_step_push(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """The *Cloud feed* page: hear the lock through the Lockly
        account (rework #49). Off until switched on here (opt-in, rework #113);
        applied live. The switch, then the picture of its state, swapping live
        (HA Form Lab page 77). It carries the shared-name notice when another
        lock of the account shares this lock's name."""
        current = bool(self._get_entry().options.get(CONF_PUSH, DEFAULT_PUSH))
        if user_input is not None:
            return self._save({CONF_PUSH: bool(user_input.get(CONF_PUSH, DEFAULT_PUSH))})
        lock = self._lock_shown()
        schema = {
            flow.Required(CONF_PUSH, default=current): selector.BooleanSelector(),
            **_picture_rows({
                "cloud_0": {"field": CONF_PUSH, "value": False},
                "cloud_1": {"field": CONF_PUSH, "value": True},
            }),
        }
        return self.async_show_form(
            step_id="push",
            data_schema=vol.Schema(schema),
            description_placeholders={
                "notice": NAME_SHARED_NOTICE + "\n\n"
                if self._get_entry().data.get(CONF_NAME_SHARED) is True
                else "",
                "cloud_0_picture": summary_picture.page_picture("cloud", "0", **_feeds(lock)),
                "cloud_1_picture": summary_picture.page_picture("cloud", "1", **_feeds(lock)),
                "switch_label": summary_picture.switch_label_picture(),
                **summary_picture.opening("cloud"),
            },
        )

    def _autolock_warning(self, current: str) -> str:
        """What is wrong with this combination, in one sentence, or nothing.

        The lock's own auto-lock is the fallback for everything this
        integration cannot cover -- Home Assistant down, the link down, the
        contact unavailable -- and it only behaves as a fallback if its delay
        is *longer* than ours, so that ours normally gets there first.

        Reads the lock's own `autolock_delay_s` from the last status, which is
        the only place it is known. With no link and no status there is nothing
        to compare against and the form says nothing rather than guessing.
        """
        ours = autolock_seconds(current)
        if ours is None:
            return ""
        link = self._link()
        status = getattr(link, "status", None) if link is not None else None
        theirs = getattr(status, "autolock_delay_s", None)
        if theirs is None:
            return ""
        if theirs == 0:
            return (
                "The lock's own auto-lock is switched off. Turn it on in the "
                "Lockly app, with a delay longer than the one chosen here, so "
                "the door still locks if Home Assistant or the Bluetooth link "
                "is down."
            )
        if theirs <= ours:
            return (
                f"The lock's own auto-lock is set to {theirs:.0f} seconds, "
                "which is not longer than the delay chosen here, so the lock "
                "will usually get there first and this setting will rarely be "
                "the one that acts. Raise it in the Lockly app."
            )
        return ""

    async def async_step_door_contact(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """The Door sensor page: which Home Assistant binary sensor is on this
        door, and the Home Assistant auto-lock's delay (owner, 2026-12-15: "auto
        lock is supposed to be inside the door sensor form along with choosing
        door contact sensor"; HA Form Lab page 76).

        - The picker, then the dropdown, then the picture of the state,
          swapping live. Until a sensor is chosen the dropdown is a greyed
          copy, so nothing comes and goes above the picture; without a contact
          the auto-lock does nothing (R3, N08).
        - Leaving the picker empty clears the setting: the selector omits the
          key, and `_save` is told to drop it rather than merge it, so "none"
          is storable. The current contact is a suggested value, not a default:
          Home Assistant runs the schema over what the form sent, and a default
          would put the cleared contact straight back.
        - The save names its two keys: Home Assistant sends every shown row
          back, the greyed copy and the picture rows too. With the sensor
          cleared, the real dropdown is hidden and not sent, so a delay saved
          earlier stays as stored and comes back into force with a contact.
        - The lock's own door bits are not offered -- the wired one reads 1
          with nothing fitted.
        """
        if user_input is not None:
            return self._save(
                {key: user_input[key] for key in (CONF_DOOR_CONTACT, CONF_AUTOLOCK_DELAY) if key in user_input},
                clear=(CONF_DOOR_CONTACT,))
        options = self._get_entry().options
        current = options.get(CONF_DOOR_CONTACT)
        delay = options.get(CONF_AUTOLOCK_DELAY, AUTOLOCK_OFF)
        empty = {"field": CONF_DOOR_CONTACT, "operator": "not_exists"}
        chosen = {"field": CONF_DOOR_CONTACT, "operator": "exists"}
        schema = {
            flow.Optional(CONF_DOOR_CONTACT, **suggesting(current)): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="binary_sensor",
                    device_class=list(DOOR_CONTACT_DEVICE_CLASSES),
                )
            ),
            flow.Optional(AUTOLOCK_GREYED, default=delay, visible=[empty]): _autolock_dropdown(read_only=True),
            flow.Required(CONF_AUTOLOCK_DELAY, default=delay, visible=[chosen]): _autolock_dropdown(),
            **_picture_rows({"door_0": empty, "door_1": chosen}),
        }
        warning = self._autolock_warning(delay) if current else ""
        lock = self._lock_shown()
        return self.async_show_form(
            step_id="door_contact", data_schema=vol.Schema(schema),
            description_placeholders={
                "warning": warning + "\n\n" if warning else "",
                "door_0_picture": summary_picture.page_picture("door", "0", **_feeds(lock)),
                "door_1_picture": summary_picture.page_picture("door", "1", **_feeds(lock)),
                **summary_picture.opening("door-broadcast" if lock["broadcast"] else "door"),
            })

    def _save(self, user_input: dict[str, Any],
              clear: tuple[str, ...] = ()) -> SubentryFlowResult:
        """Merge, never replace, into the entry's latest options, and end the
        flow. The lock's update listener (`live_options._LiveOptions`) applies
        what changed, with no reload.

        Each step edits one key, so writing `user_input` alone would silently
        drop the other steps' settings. `clear` names keys that this step owns
        and that an empty answer removes -- an optional selector left blank
        omits its key, and merging alone could never store "none". A subentry
        flow cannot end in `async_create_entry` outside its `user` step, and
        Home Assistant refuses the `..._reload_and_abort` helpers on an entry
        with an update listener, so the save is an update and an abort.
        """
        entry = self._get_entry()
        merged = dict(entry.options)
        for key in clear:
            merged.pop(key, None)
        merged.update(user_input)
        self.hass.config_entries.async_update_entry(entry, options=merged)
        return self.async_abort(reason="settings_saved")


    async def async_step_logbook(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """The Logbook page (rework #108; owner, 2026-12-13: "The logbook on off
        is better suit here. So as the name sync."): the Logbook's explanation,
        the *Enable Logbook* switch, *Import names from Lockly*, and a box per person
        (a `0x52` lock) or per PIN, fingerprint, eBadge and RFID card slot (a
        `0x22` lock), filled with the name in use.

        Submit with the sync off saves the switch (`_save_logbook`, no reload) and the
        boxes the user changed (`NameEdits`, beside Lockly's names; nothing is
        written to the lock or to Lockly). With the sync on, the names are read
        for every lock on the account first (`names_sync`), then the changed
        boxes are saved on top, so the typing at this Submit is the newest
        change, and the page is drawn again with what was read. A lock that is
        not running shows the switch only.
        """
        link = self._link()
        if link is None or getattr(link, "user_names_store", None) is None:
            return await self.async_step_logbook_switch_only(user_input)
        if user_input is not None:
            self._logbook_on = bool(user_input.get(CONF_LOGBOOK, self._logbook_current()))
            changes = self._changed_boxes(user_input)
            if user_input.get("sync"):
                # The result line is this Submit's: an earlier sync's line
                # must not stand beside this one's error.
                self._result = ""
                if not cloud_available():
                    return self._logbook_form({"base": "cloud_unavailable"}, typed=user_input)
                self._held_changes = changes
                login = stored_login(self._get_entry(), self.hass)
                if login is None:
                    return await self.async_step_names_signin()
                result, errors = await self._async_names_with(*login, typed=False)
                if result is not None:
                    return result
                if errors.get("base") == "stored_login_rejected":
                    # The server refused the stored login; it has been dropped.
                    return await self.async_step_names_signin(errors=errors)
                return self._logbook_form(errors, typed=user_input)
            await self._async_apply_boxes(link, changes)
            return self._save_logbook(self._logbook_on)
        self._logbook_on = None
        self._held_changes = {}
        self._result = ""
        return self._logbook_form()

    async def async_step_logbook_credentials(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """`logbook` on a lock that names by credential: the same step, with
        its PINs, fingerprints, eBadges and RFID cards, not people (owner,
        2026-11-25: a user of such a lock never meets the app's people)."""
        return await self.async_step_logbook(user_input)

    async def async_step_names_signin_credentials(
        self, user_input: dict[str, Any] | None = None,
        errors: dict[str, str] | None = None,
    ) -> SubentryFlowResult:
        """`names_signin` on a lock that names by credential (its own text)."""
        return await self.async_step_names_signin(user_input, errors)

    def _names_by_credential(self) -> bool:
        """Whether this lock names by credential (rework #51): its
        capabilities when known, else whether its credentials' store holds a
        label (`names_by_credential_now`, rework #108)."""
        return names_by_credential_now(self._link())

    def _logbook_current(self) -> bool:
        if getattr(self, "_logbook_on", None) is not None:
            return bool(self._logbook_on)
        return bool(self._get_entry().options.get(CONF_LOGBOOK, DEFAULT_LOGBOOK))

    async def async_step_logbook_switch_only(
        self, user_input: dict[str, Any] | None = None,
    ) -> SubentryFlowResult:
        """Set the Logbook switch while the lock's names are unavailable."""
        if user_input is not None:
            return self._save_logbook(bool(user_input.get(CONF_LOGBOOK, DEFAULT_LOGBOOK)))
        return self.async_show_form(
            step_id="logbook_switch_only",
            data_schema=vol.Schema({
                vol.Required(CONF_LOGBOOK, default=bool(self._get_entry().options.get(
                    CONF_LOGBOOK, DEFAULT_LOGBOOK))): bool}),
            description_placeholders={"lock_name": self._get_entry().title})

    def _logbook_form(self, errors: dict[str, str] | None = None, *,
                      typed: Mapping[str, Any] | None = None) -> SubentryFlowResult:
        """The page. Drawn from the stores (the boxes' slots kept on `self`
        for the Submit), or again after an error with what the user typed."""
        link = self._link()
        by_credential = self._names_by_credential()
        if typed is None or not getattr(self, "_slots", None):
            self._slots, self._more = _logbook_boxes(link, by_credential)
            self._slots_credential = by_credential
        by_credential = self._slots_credential
        boxes = self._slots
        schema: dict[Any, Any] = {
            vol.Required(CONF_LOGBOOK, default=self._logbook_current()): bool,
            vol.Optional("sync", default=False): bool,
        }
        labels: dict[str, str] = {}
        helps: dict[str, str] = {}
        more: dict[str, str] = {}
        for sec in _LOGBOOK_SECTIONS if by_credential else ("people",):
            rows = [(key, box) for (s, key), box in boxes.items() if s == sec]
            if not rows:
                continue
            given = (typed or {}).get(sec) or {}
            inside = {}
            for key, box in rows:
                text = given.get(key, "") if typed is not None else box.drawn
                inside[vol.Optional(key, description={"suggested_value": text})] = str
                labels[f"{sec}_l{key[1:]}"] = box.label
                helps[f"{sec}_h{key[1:]}"] = box.help
            if getattr(self, "_more", {}).get(sec):
                more[sec] = self._more[sec]
            schema[vol.Required(sec)] = section(vol.Schema(inside), {"collapsed": False})
        placeholders = _logbook_placeholders(labels, helps, _LOGBOOK_SECTIONS
                                             if by_credential else ("people",), more,
                                             first_section=next((sec for sec, _ in boxes), None))
        placeholders["result"] = getattr(self, "_result", "") or ""
        placeholders["when"] = ""
        placeholders["lock_name"] = self._get_entry().title
        return self.async_show_form(
            step_id="logbook_credentials" if by_credential else "logbook",
            data_schema=vol.Schema(schema), errors=errors or {},
            description_placeholders=placeholders)

    def _changed_boxes(self, user_input: Mapping[str, Any]) -> dict[tuple[str, int], str]:
        """The boxes whose text differs from what they were drawn with:
        `(kind, key) -> text`, stripped (empty clears the user's name)."""
        changes: dict[tuple[str, int], str] = {}
        for (sec, key), box in (getattr(self, "_slots", None) or {}).items():
            part = user_input.get(sec)
            if not isinstance(part, Mapping):
                continue
            text = str(part.get(key, "") or "").strip()
            if text != box.drawn:
                changes[(box.kind, box.key)] = text
        return changes

    async def _async_apply_boxes(self, link: Any,
                                 changes: dict[tuple[str, int], str]) -> None:
        """Save the changed boxes on top of Lockly's names (`NameEdits`), rename
        everywhere (`name_rename`) and tell the entities."""
        edits = getattr(link, "name_edits", None)
        if edits is None or not changes:
            return
        people = link.user_names_store
        credentials = getattr(link, "credential_names_store", None)

        def shown(kind: str, key: int) -> str | None:
            if kind == "people":
                return people.names.get(key)
            return credentials.shown_name(kind, key) if credentials is not None else None

        def lockly(kind: str, key: int) -> str | None:
            if kind == "people":
                return people.lockly_names.get(key)
            return credentials.lockly_label(kind, key) if credentials is not None else None

        changed = await edits.async_set(changes, shown, lockly)
        name_rename.async_apply_renames(
            self.hass, [(old, new) for _kind, _key, old, new in changed], link.logs)
        link.notify_listeners()

    async def async_step_names_signin(
        self, user_input: dict[str, Any] | None = None,
        errors: dict[str, str] | None = None,
    ) -> SubentryFlowResult:
        """Sign in with a typed password; on success the login is stored, the
        names are read and the Logbook page is drawn again.

        The password is hashed at once and only the hash is kept, beside the
        email, exactly as the config flow does.
        """
        if not cloud_available():
            return self.async_abort(reason="cloud_unavailable")
        errors = dict(errors or {})
        if user_input is not None:
            result, errors = await self._async_names_with(
                user_input[CONF_EMAIL].strip(),
                sha256_hex(user_input[CONF_PASSWORD]),
                typed=True,
            )
            if result is not None:
                return result
        email = self._get_entry().data.get(CONF_EMAIL)
        return self.async_show_form(
            step_id=("names_signin_credentials" if self._names_by_credential()
                     else "names_signin"),
            data_schema=vol.Schema({
                vol.Required(CONF_EMAIL, **({"default": email} if email else {})): str,
                vol.Required(CONF_PASSWORD): str,
            }),
            errors=errors,
        )

    async def _async_names_with(
        self, email: str, password_hash: str, *, typed: bool
    ) -> tuple[SubentryFlowResult | None, dict[str, str]]:
        """Sync (`names_sync`), then the boxes changed at the Submit: the page
        drawn again with what was read, or None and the errors."""
        entry = self._get_entry()
        runtime = getattr(entry, "runtime_data", None)
        link = getattr(runtime, "link", None)
        store = link.user_names_store if link is not None else None
        if store is None:
            return None, {"base": "not_loaded"}
        tokens = getattr(runtime, "tokens", None)
        if account_storage_pending(self.hass):
            try:
                await accounts(self.hass).async_load()
            except AccountStorageError:
                return None, {"base": "account_storage"}
        manager = active_accounts(self.hass)
        key = account_key(email)
        revision = manager.revision(key) if manager is not None else 0
        expected = manager.key_for(entry) if manager is not None else None
        if expected is not None and expected != key:
            return None, {"base": "account_mismatch"}
        address = entry.data.get(CONF_ADDRESS)
        logs = await _async_flow_logs(self.hass, "cloud-names", address)
        outcome = "no attempt"
        try:
            sync = await names_sync.async_sync_names(
                self.hass, entry, email, password_hash,
                typed=typed, tokens=tokens, logs=logs)
            outcome = sync.outcome
        finally:
            await logs.async_close(outcome=outcome)
        if sync.errors:
            # The app name, the labels or the phones' lists may have moved
            # before the error (`names_sync._async_apply`): the entities
            # re-read either way.
            link.notify_listeners()
            return None, sync.errors
        if typed and manager is not None:
            try:
                shared = await manager.async_apply(
                    email, password_hash, sync.verified_locks, expected=expected,
                    revision=revision,
                    session=session_record(email, sync.token) if sync.token else None,
                    complete=sync.membership_complete,
                )
            except AccountMismatch:
                return None, {"base": "account_mismatch"}
            except SignInChanged:
                return None, {"base": "account_changed"}
            except AccountStorageError:
                return None, {"base": "account_storage"}
            await _async_log_login_shared(self.hass, address, "names", shared)
        elif typed:
            # The account this lock was on before the typed sign-in: if that
            # is another one, its saved token goes once no lock is left on it.
            left = entry.data.get(CONF_EMAIL)
            shared = async_store_login(self.hass, entry, email, password_hash)
            await _async_log_login_shared(self.hass, address, "names", shared)
            if left and account_key(left) != account_key(email):
                # Forgotten on the old account's Cloud Notifications device
                # first (rework #49), signed with that account's token.
                await fcm_hub.async_forget_left(
                    self.hass, entry.entry_id, left, entry.data.get(CONF_LOCK_UUID))
                await async_drop_account_token(self.hass, left)
        # The boxes changed at this Submit, on top of what was read: the
        # typing is the newest change.
        await self._async_apply_boxes(link, getattr(self, "_held_changes", {}) or {})
        self._held_changes = {}
        link.notify_listeners()
        self._result = _sync_result_line(sync)
        self._slots = {}
        return self._logbook_form(), {}

    def _link(self) -> Any:
        return getattr(getattr(self._get_entry(), "runtime_data", None), "link", None)

    def _save_logbook(self, enabled: bool) -> SubentryFlowResult:
        """Save the lock option through its live update listener."""
        entry = self._get_entry()
        self.hass.config_entries.async_update_entry(
            entry, options={**entry.options, CONF_LOGBOOK: enabled})
        return self.async_abort(reason="logbook_saved")


# ── The Paddock's phones: their notifications ────────────────────────────────

HOME_DOMAINS = ["person", "device_tracker", "binary_sensor", "input_boolean", "switch"]
"""What "This phone is home when" takes: a person, a device tracker, a
presence sensor, a toggle or a switch (owner, 2026-12-13)."""


class PaddockPhoneFlow(ConfigSubentryFlow):
    """*Add phone* on the Paddock's row, and the gear of every phone on it
    (rework #107; owner, 2026-12-12). *Add phone* asks for the phone's name
    only and makes a phone with no key and no notification rules: it gets no
    notification until its gear sets them, and is listened for by nothing.
    The gear is the one form for the phone's notification rules; it has no
    name field (Rename is Home Assistant's) and keeps every other key of the
    phone, a tracked phone's key included.

    The rules are stored as the phone's `notify` (`notify_phones.cleaned`)
    and read by Dispatch at each send, so a change applies with nothing
    reloaded: the gear updates the sub-entry and never reloads the Paddock
    (a loaded Paddock has an update listener, so the reload variant would
    raise)."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """*Add phone*: the name only. The phone is made with its id and no
        `notify`, the shape a Sidecar's pairing makes too; its gear sets the
        notification rules."""
        entry = self._get_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            name = str(user_input.get(CONF_NAME) or "").strip()
            if (err := name_error(name, [s.title for s in phones(entry)])) is not None:
                errors[CONF_NAME] = err
            if not errors:
                return self.async_create_entry(title=name, data={CONF_PHONE_ID: uuid4().hex})
        return self.async_show_form(step_id="user", data_schema=vol.Schema({
            vol.Required(CONF_NAME, default=str((user_input or {}).get(CONF_NAME) or "")): str,
        }), errors=errors)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        entry = self._get_entry()
        sub = self._get_reconfigure_subentry()
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = self._rule_errors(entry, user_input, sub.subentry_id)
            if not errors:
                return self.async_update_and_abort(
                    entry, sub, data_updates={notify_phones.CONF_NOTIFY: notify_phones.cleaned(
                        self._keep_hidden_methods(sub, user_input),
                        [e.entry_id for e in self._locks()])})
        shown = dict(user_input) if user_input is not None else self._stored(sub)
        return self.async_show_form(step_id="reconfigure", data_schema=self._schema(shown),
                                    errors=errors,
                                    description_placeholders={"phone_name": sub.title})

    @staticmethod
    def _keep_hidden_methods(sub: Any, user_input: dict[str, Any]) -> dict[str, Any]:
        """The submitted rules with the stored methods the form does not
        offer now kept (Auto Unlock while it cannot happen): the form leaves
        them out, and saving the gear untouched must not widen "Auto Unlock
        only" to every method."""
        stored = sub.data.get(notify_phones.CONF_NOTIFY)
        if not isinstance(stored, Mapping):
            return user_input
        offered = notify_phones.method_choices(_enabled())
        hidden = [m for m in listed(stored.get(notify_phones.METHODS_KEY)) if m not in offered]
        if not hidden:
            return user_input
        return {**user_input, notify_phones.METHODS_KEY: [
            *listed(user_input.get(notify_phones.METHODS_KEY)), *hidden]}

    def _locks(self) -> list[Any]:
        """The home's locks, as `is_lock` takes them (an ignored one left out)."""
        return [e for e in self.hass.config_entries.async_entries(DOMAIN) if is_lock(e)]

    def _stored(self, sub: Any) -> dict[str, Any]:
        """What the gear's form shows first: the stored rules (both directions
        when none are stored), and for a tracked phone with no home entity its
        own Paddock entity as the suggestion."""
        stored = sub.data.get(notify_phones.CONF_NOTIFY)
        shown = dict(stored) if isinstance(stored, Mapping) else {}
        if not shown.get(notify_phones.ACTIONS):
            shown[notify_phones.ACTIONS] = list(notify_phones.ACTION_CHOICES)
        if not shown.get(notify_phones.HOME) and tracked(sub):
            suggested = tracker_entity_id(self.hass, sub.data.get(CONF_PHONE_ID))
            if suggested:
                shown[notify_phones.HOME] = suggested
        return shown

    def _rule_errors(self, entry: Any, user_input: Mapping[str, Any],
                     own_id: str) -> dict[str, str]:
        """The checks at Submit: a home entity with "Only when away" and a
        phone to send to; one notify entity per phone; a direction ticked."""
        errors: dict[str, str] = {}
        to = user_input.get(notify_phones.TO)
        when = user_input.get(notify_phones.WHEN)
        if to and when != notify_phones.WHEN_ALWAYS and not user_input.get(notify_phones.HOME):
            errors[notify_phones.HOME] = "home_needed"
        if to:
            for sub in phones(entry):
                if sub.subentry_id == own_id:
                    continue
                other = sub.data.get(notify_phones.CONF_NOTIFY)
                if isinstance(other, Mapping) and other.get(notify_phones.TO) == to:
                    errors[notify_phones.TO] = "phone_taken"
                    break
        if not listed(user_input.get(notify_phones.ACTIONS)):
            errors[notify_phones.ACTIONS] = "direction_needed"
        return errors

    def _people(self) -> list[selector.SelectOptionDict]:
        """"No name", then every loaded lock's names (the people synced from
        Lockly and the credentials' labels), each once."""
        groups: list[list[Any]] = []
        for entry in self._locks():
            link = getattr(getattr(entry, "runtime_data", None), "link", None)
            if link is None:
                continue
            groups.append(list((getattr(link, "user_names", None) or {}).values()))
            credentials = getattr(link, "credential_names", None)
            groups.append(list(credentials.labels()) if credentials is not None else [])
        found = [n for n in who_options(*groups) if n != NO_NAME]
        return [selector.SelectOptionDict(value=NO_NAME, label="No name"),
                *(selector.SelectOptionDict(value=n, label=n) for n in found)]

    def _schema(self, shown: Mapping[str, Any]) -> vol.Schema:
        """The gear's form, the phone's notification rules. A select
        refuses a value that is not among its options, so the locks and the
        methods shown are first cut to what is offered now."""
        locks = self._locks()
        lock_ids = {e.entry_id for e in locks}
        methods = notify_phones.method_choices(_enabled())
        picked_locks = [i for i in listed(shown.get(notify_phones.LOCKS))
                        if i in lock_ids]
        picked_methods = [m for m in listed(shown.get(notify_phones.METHODS_KEY))
                          if m in methods]
        fields: dict[Any, Any] = {}
        fields[vol.Optional(notify_phones.TO, **suggesting(shown.get(notify_phones.TO)))] = (
            selector.EntitySelector(selector.EntitySelectorConfig(
                filter={"integration": "mobile_app", "domain": "notify"})))
        fields[vol.Optional(notify_phones.LOCKS, **suggesting(picked_locks))] = (
            selector.SelectSelector(selector.SelectSelectorConfig(
                options=[selector.SelectOptionDict(value=e.entry_id, label=e.title)
                         for e in locks],
                multiple=True, mode=selector.SelectSelectorMode.LIST)))
        fields[vol.Required(notify_phones.WHEN, default=(
            notify_phones.WHEN_ALWAYS if shown.get(notify_phones.WHEN) == notify_phones.WHEN_ALWAYS
            else notify_phones.WHEN_AWAY))] = selector.SelectSelector(selector.SelectSelectorConfig(
                options=[notify_phones.WHEN_AWAY, notify_phones.WHEN_ALWAYS],
                mode=selector.SelectSelectorMode.LIST, translation_key="notify_when"))
        fields[vol.Optional(notify_phones.HOME, **suggesting(shown.get(notify_phones.HOME)))] = (
            selector.EntitySelector(selector.EntitySelectorConfig(domain=HOME_DOMAINS)))
        fields[vol.Optional(notify_phones.ACTIONS,
                            **suggesting(listed(shown.get(notify_phones.ACTIONS))))] = (
            selector.SelectSelector(selector.SelectSelectorConfig(
                options=list(notify_phones.ACTION_CHOICES), multiple=True,
                mode=selector.SelectSelectorMode.LIST, translation_key="action")))
        fields[vol.Optional(notify_phones.METHODS_KEY, **suggesting(picked_methods))] = (
            selector.SelectSelector(selector.SelectSelectorConfig(
                options=list(methods), multiple=True,
                mode=selector.SelectSelectorMode.DROPDOWN, translation_key="method")))
        fields[vol.Optional(notify_phones.PEOPLE,
                            **suggesting(list(listed(shown.get(notify_phones.PEOPLE)))))] = (
            selector.SelectSelector(selector.SelectSelectorConfig(
                options=self._people(), multiple=True, custom_value=True,
                mode=selector.SelectSelectorMode.DROPDOWN)))
        return vol.Schema(fields)
