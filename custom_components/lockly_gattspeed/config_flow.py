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
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_ADDRESS, CONF_EMAIL, CONF_NAME, CONF_PASSWORD
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import UnknownHandler
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers import selector

from .cloud import (
    CREDENTIAL_KINDS,
    STEP_LOGIN,
    CloudAuthError,
    CloudError,
    CloudKeysUnavailable,
    CloudLock,
    CloudUserName,
    async_fetch_account,
    async_fetch_account_with_token,
    async_login_hashed,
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
from .sidecar_card import is_sidecar_entry
from .sidecar_config_flow import (
    SUBENTRY_SIDECAR_PHONE,
    SidecarPhoneFlow,
    SidecarSetupMixin,
    _async_enabled,
    _enabled,
)
from .const import (
    AUTOLOCK_CHOICES,
    AUTOLOCK_OFF,
    CONF_APP_NAME,
    CONF_AUTOLOCK_DELAY,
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
    DEFAULT_PUSH,
    DOMAIN,
    LOCAL_NAME_PREFIXES,
    autolock_seconds,
)
from .credential_names import credential_rows
from .lock_name import async_apply_app_name, automatic_title, shown_name
from .account import (
    account_key,
    async_reject_login,
    async_share_login,
    async_store_login,
    facts_changes,
    lock_facts,
    stored_login,
)
from .link import CredentialError, LocklyError, LocklyLink, UnsupportedModel
from .logs import Logs, async_logs_ready
from .proto import Creds, ProtoError
from .token_cache import LoginRejected, NoStoredLogin, async_drop_account_token
from . import fcm_hub
from .proto.crypto import check_master_code

_LOGGER = logging.getLogger(__name__)

MIN_UUID_BYTES = 12
"""`derive_key` reads `uuid[8..11]` and `uuid[0:4]`. Below twelve bytes there
is no key to build, and the failure downstream is opaque."""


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
        no Paddock yet. A Sidecar is offered while a board with the Sidecar
        firmware has no card yet.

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
        if await _async_enabled(self.hass) and self._new_sidecars():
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
        """Sign in, read the account's locks and people, and keep the login.

        The typed password is hashed at once and never stored or logged. The
        entry keeps the email and that SHA-256 hash (`CONF_PASSWORD_HASH`) --
        what the app itself keeps to renew its token -- so later name updates
        need no form. Also kept: the three values the BLE path needs, which do
        not expire.
        """
        if not cloud_available():
            # No RSA key material in this build. There is no second route to
            # fall back to any more, so say so plainly rather than show a form
            # whose every submission would fail.
            return self.async_abort(reason="cloud_unavailable")

        errors: dict[str, str] = {}
        if user_input is not None:
            email = user_input[CONF_EMAIL].strip()
            # A logs file for the one network round trip in this integration.
            # Counts and outcomes only -- never the address, never the
            # password, never a code that comes back.
            logs = await _async_flow_logs(self.hass, "cloud-enrolment", self._address)
            outcome = "no attempt"
            password_hash = sha256_hex(user_input[CONF_PASSWORD])
            try:
                logs("signin_attempt", account_chars=len(email))
                locks = await async_fetch_account(
                    async_get_clientsession(self.hass), email, password_hash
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
        return self.async_show_form(
            step_id="cloud",
            data_schema=vol.Schema(
                {vol.Required(CONF_EMAIL): str, vol.Required(CONF_PASSWORD): str}
            ),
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
            await self._async_log_facts_changes(
                facts_changes(self._get_reauth_entry().data, self._cloud_facts))
        result = self._finish(creds, model)
        if self._left_account is not None:
            # The lock moved to another account: it is forgotten on the old
            # account's Cloud Notifications device (rework #49), signed with
            # that account's token as stored, then the old account's saved
            # token goes, unless another lock is still on it.
            email, channel = self._left_login
            await fcm_hub.async_forget_left(self.hass, self._get_reauth_entry().entry_id,
                                            email, channel)
            await async_drop_account_token(self.hass, self._left_account)
        await _async_log_login_shared(
            self.hass, self._address,
            "reauth" if self.source == SOURCE_REAUTH else "setup",
            self._siblings_shared)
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
        if self._cloud_login:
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
            self._left_login = (old[0], entry.data.get(CONF_LOCK_UUID))
            # The card's title follows the app's name only while it is still
            # one we set (`lock_name.automatic_title`).
            if self._cloud_app_name and automatic_title(entry):
                result = self.async_update_and_abort(
                    entry, title=self._cloud_app_name, data_updates=data)
            else:
                result = self.async_update_and_abort(entry, data_updates=data)
            self.hass.config_entries.async_schedule_reload(entry.entry_id)
            if self._cloud_login:
                # The account's other locks get the new saved login too (email
                # and hash only, no reload), so none of them asks again.
                self._siblings_shared = async_share_login(
                    self.hass, entry, old, *self._cloud_login)
                if old[0] and account_key(old[0]) != account_key(self._cloud_login[0]):
                    self._left_account = old[0]
            return result
        if self._cloud_login:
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
        login = stored_login(entry)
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
        logs = await _async_flow_logs(self.hass, "cloud-enrolment", self._address)
        outcome = "no attempt"
        try:
            logs("signin_attempt", account_chars=len(email), login="stored",
                 source="reauth")
            try:
                locks = await async_fetch_account(
                    async_get_clientsession(self.hass), email, password_hash
                )
            except CloudAuthError as err:
                outcome = "rejected"
                if err.step == STEP_LOGIN:
                    # The server refused the pair itself: drop it on every lock
                    # holding it and raise the account's one card, so the
                    # next reauth of any of them goes straight to the form
                    # A refusal at a later call says nothing about it.
                    dropped = async_reject_login(
                        self.hass, entry, err.cod, password_hash, email=email)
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
    def async_supports_options_flow(cls, config_entry) -> bool:
        """*Configure* on a lock's row only (owner, 2026-11-17, reworks #29
        and #31 to #34): the Paddock and a Sidecar's card have nothing left to
        set there. Home Assistant shows the button only where this is true."""
        return not (is_paddock(config_entry) or is_sidecar_entry(config_entry))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlow:
        """The lock's Options. The Paddock and a Sidecar's card have none: a
        request for theirs is answered as an unknown flow, never with the
        lock's pages."""
        if is_paddock(config_entry) or is_sidecar_entry(config_entry):
            raise UnknownHandler
        return LocklyOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Phones live in the Paddock. Its row has **Add phone**, and every
        phone on it a gear, for its notifications (`PaddockPhoneFlow`, on
        every install, owner 2026-12-12). A Sidecar's row adds a phone to be
        listened for (owner, 2026-11-17, #30): an iPhone by pairing it with
        the board, an Android phone by its Companion app's beacon.

        The Sidecar's is listed only where the development overlay is
        available: this is synchronous, so it reads what the loader settled
        and never imports (a loaded Sidecar entry has settled it; before that
        nothing is offered)."""
        if is_paddock(config_entry):
            return {SUBENTRY_PHONE: PaddockPhoneFlow}
        if not _enabled():
            return {}
        if is_sidecar_entry(config_entry):
            return {SUBENTRY_SIDECAR_PHONE: SidecarPhoneFlow}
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


APPLE_HOME_WORDS = {
    "not_paired": "This lock is not paired to Apple Home.",
    "home_assistant": "This lock is paired to Home Assistant's HomeKit. Nothing to do.",
    "apple": (
        "This lock is paired to an Apple Home hub (an Apple TV or HomePod). "
        "Apple Home talks to the lock only locally, and while the hub is "
        "connected Home Assistant waits for it, so the Home Assistant "
        "auto-lock and the Logbook can run late. Pairing the lock to Home "
        "Assistant's HomeKit instead avoids both."
    ),
    "not_heard": "This lock has not been heard yet. Open this page again in a minute.",
}
"""The Apple Home page's words for each detected state (rework #39, wording
agreed by the owner 2026-11-22)."""

NAME_SHARED_NOTICE = (
    "**Another lock on your Lockly account has the same name as this one.** "
    "A Lockly notification names a lock only by its name, so Home Assistant "
    "cannot tell the two apart and will not say who locked or unlocked this "
    "one. Everything else works. To fix it, give each lock its own name in "
    "the Lockly app, then run *Sync names from the Lockly app* here."
)
"""Shown on the *Cloud Notifications* page when the entry's `name_shared` is
true: another lock of the account carries this lock's name (rework #49)."""

SETUP_NAME_SHARED_NOTICE = (
    "**Some locks on this account share a name.** A Lockly notification names "
    "a lock only by its name, so for those locks Home Assistant will not say "
    "who locked or unlocked. Everything else works. To fix it, give each lock "
    "its own name in the Lockly app, then run *Sync names from the Lockly app* "
    "in the lock's options."
)
"""Shown on the setup's lock picker and home picker when any two locks of the
account share a name (rework #49). No lock is refused."""

HOME_FALLBACK = "Home {}"
"""The home picker's label for a home whose name the account does not give;
filled with the home's place in the dropdown (rework #49)."""


class LocklyOptionsFlow(OptionsFlow):
    """A menu of settings, each its own step.

    A plain `OptionsFlow` (K2; owner, 2026-10-13: "nothing need setup that need
    restart"): a save never reloads the entry. The lock's update listener
    (`live_options._LiveOptions`) applies each changed option to the running link.

    The radio is not chosen, so no step here releases the link. There is no
    logs on/off option: the logs file is switched by the install marker.
    """

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        # The Home Assistant auto-lock is offered only with a door contact:
        # without one it does nothing (R3, N08). A delay saved earlier stays
        # as stored and comes back into force with a contact.
        has_contact = bool(self.config_entry.options.get(CONF_DOOR_CONTACT))
        options = ["door_contact"]
        if has_contact:
            options.append("autolock")
        options.append("names")
        link = self._link()
        caps = getattr(link, "caps", None)
        if caps is not None and caps.supports_homekit:
            # Only for a model that can be paired to Apple Home at all.
            options.insert(options.index("names"), "apple_home")
        # Cloud Notifications is offered only where the lock's own Wi-Fi is
        # set up (owner, 2026-11-26). It applies live, with no reload.
        if self.config_entry.data.get(CONF_WIFI_SET_UP) is True:
            options.insert(options.index("names"), "push")
        return self.async_show_menu(
            step_id="init", menu_options=options)

    async def async_step_apple_home(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """What we detect of the lock's Apple Home pairing, read when the page
        opens. No switch (rework #39, owner 2026-11-22: "We already read all
        adverts from lock. And that is enough as live detection."): the
        behaviour follows the lock's own word. Submit saves nothing new."""
        if user_input is not None:
            return self._save({})
        state = self._apple_home_state()
        return self.async_show_form(
            step_id="apple_home",
            data_schema=vol.Schema({}),
            description_placeholders={
                "state": APPLE_HOME_WORDS[state],
            },
        )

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
            paired = link.advertised_homekit_paired()
            if paired:
                return link.advertised_homekit_hub() or "apple"
        if paired is None:
            return "not_heard"
        if not paired:
            return "not_paired"
        return "home_assistant" if link._homekit_hub_entry() is not None else "apple"

    async def async_step_push(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """The *Cloud Notifications* page: hear the lock through the Lockly
        account (rework #49). On unless switched off here; applied live. It
        carries the shared-name notice when another lock of the account
        shares this lock's name."""
        current = bool(self.config_entry.options.get(CONF_PUSH, DEFAULT_PUSH))
        if user_input is not None:
            return self._save({CONF_PUSH: bool(user_input.get(CONF_PUSH, DEFAULT_PUSH))})
        return self.async_show_form(
            step_id="push",
            data_schema=vol.Schema({vol.Required(CONF_PUSH, default=current): bool}),
            description_placeholders={
                "notice": NAME_SHARED_NOTICE + "\n\n"
                if self.config_entry.data.get(CONF_NAME_SHARED) is True
                else ""
            },
        )

    async def async_step_autolock(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Lock the door ourselves, a chosen time after the contact says shut.

        The warning is the point of the form as much as the dropdown is. The
        lock's own auto-lock is the fallback for everything this integration
        cannot cover -- Home Assistant down, the link down, the contact
        unavailable -- and it only behaves as a fallback if its delay is
        *longer* than ours, so that ours normally gets there first.

        Without a door contact the setting does nothing, so the menu does not
        offer it and a stale or direct visit is refused here, form or save
        (R3, N08). Nothing is written: a saved delay stays as it is.
        """
        if not self.config_entry.options.get(CONF_DOOR_CONTACT):
            return self.async_abort(reason="autolock_needs_contact")
        if user_input is not None:
            return self._save(user_input)
        current = self.config_entry.options.get(CONF_AUTOLOCK_DELAY, AUTOLOCK_OFF)
        return self.async_show_form(
            step_id="autolock",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_AUTOLOCK_DELAY, default=current): (
                        selector.SelectSelector(
                            selector.SelectSelectorConfig(
                                options=list(AUTOLOCK_CHOICES),
                                translation_key="autolock_delay",
                                mode=selector.SelectSelectorMode.DROPDOWN,
                            )
                        )
                    )
                }
            ),
            description_placeholders={"warning": self._autolock_warning(current)},
        )

    def _autolock_warning(self, current: str) -> str:
        """What is wrong with this combination, in one sentence, or nothing.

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

    async def async_step_names(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Read the lock's people, and the lock's own name in the app, from the
        Lockly account, with the stored login (`lock_name.async_apply_app_name`).

        With a login stored there is nothing to type: the form is a confirm.
        Without one -- a lock set up before logins were kept, or one whose
        stored login was rejected -- this hands over to `names_signin`. Ends in
        an abort rather than an options entry on purpose: nothing in the
        options changes, so the entry is not reloaded and the lock is not
        disconnected.
        """
        if not cloud_available():
            return self.async_abort(reason="cloud_unavailable")
        login = stored_login(self.config_entry)
        if login is None:
            return await self.async_step_names_signin()
        errors: dict[str, str] = {}
        if user_input is not None:
            result, errors = await self._async_names_with(*login, typed=False)
            if result is not None:
                return result
            if errors.get("base") == "stored_login_rejected":
                # The server refused the stored login; it has been dropped.
                return await self.async_step_names_signin(errors=errors)
        return self.async_show_form(
            step_id="names_credentials" if self._names_by_credential() else "names",
            data_schema=vol.Schema({}), errors=errors
        )

    async def async_step_names_credentials(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """`names` on a lock that names by credential: the same step, with
        text about its PINs, fingerprints, eBadges and RFID cards, not people (owner,
        2026-11-25: a user of such a lock never meets the app's people)."""
        return await self.async_step_names(user_input)

    async def async_step_names_signin_credentials(
        self, user_input: dict[str, Any] | None = None,
        errors: dict[str, str] | None = None,
    ) -> ConfigFlowResult:
        """`names_signin` on a lock that names by credential (its own text)."""
        return await self.async_step_names_signin(user_input, errors)

    def _names_by_credential(self) -> bool:
        """Whether this lock names by credential (rework #51). Known once the
        lock's status has been read since Home Assistant started
        (`link.credential_names`); until then the people's text is shown."""
        runtime = getattr(self.config_entry, "runtime_data", None)
        link = getattr(runtime, "link", None)
        return getattr(link, "credential_names", None) is not None

    async def async_step_names_signin(
        self, user_input: dict[str, Any] | None = None,
        errors: dict[str, str] | None = None,
    ) -> ConfigFlowResult:
        """Sign in with a typed password; on success the login is stored.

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
        email = self.config_entry.data.get(CONF_EMAIL)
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
    ) -> tuple[ConfigFlowResult | None, dict[str, str]]:
        """Fetch and replace: the finished result, or None and the errors."""
        runtime = getattr(self.config_entry, "runtime_data", None)
        link = getattr(runtime, "link", None)
        store = link.user_names_store if link is not None else None
        if store is None:
            return None, {"base": "not_loaded"}
        tokens = getattr(runtime, "tokens", None)
        errors, count = await self._async_fetch_names(
            email, password_hash, store, typed, tokens,
            credentials=getattr(link, "credential_names", None))
        if errors:
            return None, errors
        if typed:
            # The account this lock was on before the typed sign-in: if that
            # is another one, its saved token goes once no lock is left on it.
            left = self.config_entry.data.get(CONF_EMAIL)
            shared = async_store_login(self.hass, self.config_entry, email, password_hash)
            await _async_log_login_shared(
                self.hass, self.config_entry.data.get(CONF_ADDRESS), "names", shared)
            if left and account_key(left) != account_key(email):
                # Forgotten on the old account's Cloud Notifications device
                # first (rework #49), signed with that account's token.
                await fcm_hub.async_forget_left(
                    self.hass, self.config_entry.entry_id, left,
                    self.config_entry.data.get(CONF_LOCK_UUID))
                await async_drop_account_token(self.hass, left)
        link.notify_listeners()
        if isinstance(count, dict):
            # A lock that names by credential counts its labels, not people.
            return self.async_abort(
                reason="credential_names_updated",
                description_placeholders={
                    "pins": str(count.get("pin", 0)),
                    "fingerprints": str(count.get("fingerprint", 0)),
                    "ebadges": str(count.get("ebadge", 0)),
                    "rfid_cards": str(count.get("card", 0))},
            ), {}
        return self.async_abort(
            reason="names_updated", description_placeholders={"count": str(count)}
        ), {}

    async def _async_fetch_names(
        self, email: str, password_hash: str, store: Any, typed: bool,
        tokens: Any = None, credentials: Any = None,
    ) -> tuple[dict[str, str], Any]:
        """Fetch, find this entry's lock, apply its app name, replace the stored list with its people. Errors, count.

        The app name is applied as soon as the lock is found, so a roster that
        cannot be read still leaves the new name in place.

        `credentials` is `link.credential_names`: on a lock that names by
        credential the labels are what the step reads, so it fails only when
        they cannot be read, succeeds when only the people cannot (they then
        stay as stored), and gives the counts per kind instead of people.

        The stored login goes through the entry's shared token (`tokens`), so
        it signs in only when that token is missing or refused (an expired one is
        used until refused, owner 2026-10-19).
        A stored login the server refuses is dropped by the cache and raised
        in Repairs (`account.async_reject_login`), never retried. A typed one
        signs in itself, and on success its token becomes the shared one; if
        it is refused, that is just an error on the form.
        """
        logs = await _async_flow_logs(self.hass, "cloud-names",
                                      self.config_entry.data.get(CONF_ADDRESS))
        mine = str(self.config_entry.data.get(CONF_LOCK_UUID, "")).lower().replace(":", "")
        login = "typed" if typed else "stored"
        outcome = "no attempt"
        try:
            logs("signin_attempt", account_chars=len(email), login=login,
                 shared_token=not typed and tokens is not None)
            session = async_get_clientsession(self.hass)
            typed_token = None
            if typed or tokens is None:
                typed_token = await async_login_hashed(session, email, password_hash)
                locks = await async_fetch_account_with_token(session, typed_token, email)
            else:
                locks = await tokens.async_call(
                    lambda token: async_fetch_account_with_token(session, token, email))
        except LoginRejected as err:
            outcome = "rejected"
            logs("stored_login_rejected", cod=getattr(err.__cause__, "cod", None))
            return {"base": "stored_login_rejected"}, 0
        except NoStoredLogin:
            outcome = "no stored login"
            logs("failed", error="NoStoredLogin", detail="no stored login")
            return {"base": "cloud_unreachable"}, 0
        except CloudAuthError as err:
            outcome = "rejected"
            logs("rejected", error=str(err), login=login, step=err.step)
            if not typed and err.step == STEP_LOGIN:
                dropped = async_reject_login(
                    self.hass, self.config_entry, err.cod, password_hash,
                    email=email)
                logs("stored_login_rejected", cod=err.cod, locks_dropped=dropped)
                return {"base": "stored_login_rejected"}, 0
            if not typed:
                # The sign-in itself worked; a later call refused. That says
                # nothing about the stored credentials, so they are kept.
                return {"base": "cloud_unreachable"}, 0
            return {"base": "cloud_auth"}, 0
        except (CloudError, TimeoutError, OSError) as err:
            outcome = "unreachable"
            logs("failed", error=type(err).__name__, detail=str(err))
            return {"base": "cloud_unreachable"}, 0
        else:
            lock = next((lk for lk in locks if lk.uuid_hex.replace(":", "") == mine), None)
            if lock is None:
                outcome = "lock not on this account"
                logs("lock_not_found", locks=len(locks))
                return {"base": "names_lock_not_found"}, 0
            # Every later sign-in refreshes how the lock reaches Lockly. The
            # names step ends without a reload, and the update listener
            # applies nothing for a data update, so the lock stays connected.
            changes = facts_changes(self.config_entry.data, lock_facts(lock, locks))
            if changes:
                self.hass.config_entries.async_update_entry(
                    self.config_entry,
                    data={**self.config_entry.data, **lock_facts(lock, locks)})
                logs("lock_route_changed", source="options", changes=changes)
            # The lock's name in the app: `link.name` and both devices follow
            # it at once, the card's title only while it is still one we set
            # (`lock_name.py`); no reload.
            await async_apply_app_name(
                self.hass, self.config_entry, lock.name, source="options", logs=logs)
            # The PINs, fingerprints, eBadges and RFID cards ride on the same
            # device list (rework #51, #54): refreshed whether or not the roster
            # reads.
            runtime = getattr(self.config_entry, "runtime_data", None)
            link = getattr(runtime, "link", None)
            cred_store = getattr(link, "credential_names_store", None)
            counts = None
            if cred_store is not None and lock.credentials is not None:
                counts, cred_dropped = await cred_store.async_replace(lock.credentials)
                # Counts and slots only; never a label.
                logs("credential_names_fetched", source="options", counts=counts,
                     slots={kind: [c.slot for c in lock.credentials if c.kind == kind]
                            for kind in CREDENTIAL_KINDS},
                     dropped=cred_dropped, skipped=lock.credentials_skipped)
            if credentials is not None and lock.credentials is None:
                outcome = "credentials unreadable"
                logs("credentials_unreadable")
                return {"base": "credential_names_unreadable"}, 0
            if lock.user_names is None:
                logs("roster_unreadable")
                if credentials is None:
                    outcome = "roster unreadable"
                    return {"base": "names_unreadable"}, 0
            else:
                count, dropped = await store.async_replace(
                    (person.user_id, person.first, person.last)
                    for person in lock.user_names
                )
                outcome = f"{count} people"
                # Ids and counts only; a household's names are not logs material.
                logs("user_names_fetched", source="options", people=count,
                     ids=[person.user_id for person in lock.user_names], dropped=dropped)
            if credentials is not None:
                # `counts` is what `async_replace` kept; an empty registry
                # changes nothing and counts what is stored.
                count = counts if counts else {
                    kind: len(table) for kind, table in cred_store.tables.items()}
                outcome = "credentials " + ", ".join(
                    f"{kind} {n}" for kind, n in sorted(count.items()))
            if typed:
                logs("login_stored")
                if tokens is not None and typed_token is not None:
                    await tokens.async_adopt(typed_token, email=email)
            return {}, count
        finally:
            await logs.async_close(outcome=outcome)

    async def async_step_door_contact(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Which Home Assistant binary sensor is on this door, if any.

        Leaving it empty clears the setting: the selector omits the key, and
        `_save` is told to drop it rather than merge it, so "none" is storable.
        The current contact is a suggested value, not a default: Home
        Assistant runs the schema over what the form sent, and a default
        would put the cleared contact straight back.
        The lock's own door bits are not offered -- the wired one reads 1 with
        nothing fitted.
        """
        if user_input is not None:
            return self._save(user_input, clear=(CONF_DOOR_CONTACT,))
        current = self.config_entry.options.get(CONF_DOOR_CONTACT)
        schema = {
            vol.Optional(
                CONF_DOOR_CONTACT,
                **suggesting(current),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="binary_sensor",
                    device_class=list(DOOR_CONTACT_DEVICE_CLASSES),
                )
            )
        }
        return self.async_show_form(
            step_id="door_contact", data_schema=vol.Schema(schema)
        )

    def _link(self) -> Any:
        return getattr(getattr(self.config_entry, "runtime_data", None), "link", None)

    def _save(self, user_input: dict[str, Any],
              clear: tuple[str, ...] = ()) -> ConfigFlowResult:
        """Merge, never replace.

        `async_create_entry` writes the whole options dict, and each step edits
        one key, so writing `user_input` alone would silently drop the other
        step's setting. `clear` names keys that this step owns and that an
        empty answer removes -- an optional selector left blank omits its key,
        and merging alone could never store "none".
        """
        merged = dict(self.config_entry.options)
        for key in clear:
            merged.pop(key, None)
        merged.update(user_input)
        return self.async_create_entry(data=merged)


# ── The Paddock's phones: their notifications ────────────────────────────────

HOME_DOMAINS = ["person", "device_tracker", "binary_sensor", "input_boolean", "switch"]
"""What "This phone is home when" takes: a person, a device tracker, a
presence sensor, a toggle or a switch (owner, 2026-12-13)."""


class PaddockPhoneFlow(ConfigSubentryFlow):
    """*Add phone* on the Paddock's row, and the gear of every phone on it:
    one form, the phone's notification rules (rework #107; owner,
    2026-12-12). *Add phone* also names the phone, and makes a phone with no
    key: it gets notifications and is listened for by nothing. The gear has
    no name field (Rename is Home Assistant's) and keeps every other key of
    the phone, a tracked phone's key included.

    The rules are stored as the phone's `notify` (`notify_phones.cleaned`)
    and read by Dispatch at each send, so a change applies with nothing
    reloaded: the gear updates the sub-entry and never reloads the Paddock
    (a loaded Paddock has an update listener, so the reload variant would
    raise)."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        entry = self._get_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            name = str(user_input.get(CONF_NAME) or "").strip()
            if (err := name_error(name, [s.title for s in phones(entry)])) is not None:
                errors[CONF_NAME] = err
            errors.update(self._rule_errors(entry, user_input, None))
            if not errors:
                return self.async_create_entry(
                    title=name,
                    data={CONF_PHONE_ID: uuid4().hex,
                          notify_phones.CONF_NOTIFY: notify_phones.cleaned(
                              user_input, [e.entry_id for e in self._locks()])})
        shown = dict(user_input) if user_input is not None else {
            notify_phones.ACTIONS: list(notify_phones.ACTION_CHOICES)}
        return self.async_show_form(step_id="user", data_schema=self._schema(shown, name=True),
                                    errors=errors)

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
                                    errors=errors)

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
                     own_id: str | None) -> dict[str, str]:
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

    def _schema(self, shown: Mapping[str, Any], *, name: bool = False) -> vol.Schema:
        """The one form, for *Add phone* (`name`) and the gear. A select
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
        if name:
            fields[vol.Required(CONF_NAME, default=str(shown.get(CONF_NAME) or ""))] = str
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
