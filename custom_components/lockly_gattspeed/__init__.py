"""Lockly GATTspeed -- local BLE GATT control of a Lockly smart lock.

Setup order matters and is not arbitrary:

1. build the credentials from the config entry
2. open the logs file, **before** the radio, so a failure to connect is itself
   recorded rather than lost
3. connect, and read status once -- which is what learns the lock model
4. only then hand entities a link that already knows what it is talking to

A lock that cannot be reached at setup raises `ConfigEntryNotReady`. It does
not become an entity that exists and does nothing: this is a front door, and
a control that looks operable but is not is worse than one that is plainly
missing.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any

from bleak.exc import BleakError
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import CONF_ADDRESS, CONF_EMAIL, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryNotReady,
)
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .const import (
    CONF_AUTOLOCK_DELAY,
    CONF_AUTOLOCK_SPOT,
    CONF_DOOR_CONTACT,
    CONF_CREDENTIAL_NAMES,
    CONF_HOUSE_CODE,
    CONF_LOCK_UUID,
    CONF_LOGBOOK,
    CONF_MASTER_CODE,
    CONF_PUSH_HEARD,
    CONF_USER_NAMES,
    DEFAULT_LOGBOOK,
    DOMAIN,
    LOCK_SETTINGS,
    LOGBOOK_SETTINGS,
    SUBENTRY_LOCK_COMPONENT,
    SUBENTRY_LOGBOOK,
    autolock_seconds,
    component_subentry_id,
    logbook_device_key,
)
from .account import async_forget_entry, async_settle_accounts
from .account_signin import AccountStorageError, accounts, active_accounts
from . import clock
from . import fcm_hub
from . import summary_picture
from .activity import (
    ActivityCursor,
    ActivityRecord,
    UserNames,
    is_visible,
    parse_slot,
    record_slot,
)
from .credential_names import CredentialNames
from .name_edits import NameEdits
from .lock_name import retire_dispatch_device, retire_lock_events, shown_name
from .link import (
    CredentialError,
    LocklyError,
    LocklyLink,
    NotConnected,
    UnsupportedModel,
)
from .command_log import CommandOrigins
from .logs import (
    Logs,
    async_logs_ready,
)
from .report_sink import ReportSink, async_report_ready
from .models import LocklyGattspeedConfigEntry, LocklyGattspeedData
from .paddock import (
    async_check_paddock_doors,
    async_forget_paddock,
    async_setup_paddock,
    async_setup_paddock_list,
    async_unload_paddock,
    is_paddock,
)
from .sidecar_card import (
    async_setup_sidecar,
    async_refuse_old_card,
    async_unload_sidecar,
    is_old_sidecar_card,
    is_sidecar_entry,
    note_lock_list_changed,
)
from .proto import Creds, ProtoError

# Two parts of a lock entry's life live in files of their own (`live_options.py`,
# `activity_publisher.py`); setup builds `_LiveOptions` and reads
# `_contact_is_open` and `_activity_publisher`, bound here again.
from .activity_publisher import _activity_publisher
from .live_options import _LiveOptions, _contact_is_open

_LOGGER = logging.getLogger(__name__)

DEV_LOCK_HOOK = "async_lock_started"
"""The development overlay's optional hook for a lock entry that is up, by
name: `async_lock_started(hass, entry, address, link, *, logs_enabled)`."""

DEV_LOCK_SENSORS_HOOK = "async_lock_sensors"
"""The development overlay's optional hook for a lock entry's sensor platform,
by name: `async_lock_sensors(hass, entry, link)`, which returns a list of the
overlay's own sensors for the lock's device, for the platform to add."""

DEV_LOCK_SWITCHES_HOOK = "async_lock_switches"
"""The development overlay's optional hook for a lock entry's switch platform,
by name: `async_lock_switches(hass, entry, link)`, which returns a list of
the overlay's own switches for the lock's device, for the platform to add."""

DEV_LOCK_NUMBERS_HOOK = "async_lock_numbers"
"""The development overlay's optional hook for a lock entry's number platform,
by name: `async_lock_numbers(hass, entry, link)`, which returns a list of the
overlay's own numbers for the lock's device, for the platform to add (the lead
adjustment, owner 2026-10-24)."""

_LIVE: dict[str, Any] = {}
"""Each lock entry's `_LiveOptions` by entry id, while it is set up: the
switch hook is asked only for the link it holds."""

DEV_PADDOCK_HOOK = "async_paddock_prepare"
"""The development overlay's optional hook for a Paddock entry being set up,
by name: `async_paddock_prepare(hass, entry)`, which returns the entry's
private session (`paddock.py` reads its switches and hands it the Paddock's
objects at the setup's milestones) -- the one hook whose result is used."""

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.LOCK,
    Platform.NUMBER,
    Platform.SENSOR,
    Platform.SWITCH,
]


def held_back_ready() -> bool:
    """Whether the held-back features (the Paddock's listening, the GATTspeed
    Sidecar's card, and their phone flows) may be set up here: only where the
    development overlay is present and valid (Step G, release admission).
    Without them the Paddock is only the list of the home's phones
    (`paddock.async_setup_paddock_list`).

    Reads what the loader already settled (`overlay.dev_if_ready`): never an
    import, a wait or the marker. `False` also covers "not looked for yet", so
    an async caller first awaits `async_held_back_ready`. The `.dev-install`
    marker is not part of this: a valid overlay with no marker is enough."""
    from .overlay import dev_if_ready  # noqa: PLC0415 -- found at the call, never bound at import

    return dev_if_ready() is not None


async def async_held_back_ready(hass: HomeAssistant) -> bool:
    """`held_back_ready`, after making sure the loader has answered.

    The answer is settled by `async_logs_ready`, which runs the loader's first
    `dev()` in the executor and so never imports on the event loop. Once the
    overlay is known usable the check is the plain read and nothing is awaited.
    """
    if held_back_ready():
        return True
    await async_logs_ready(hass)
    return held_back_ready()


def _refuse_held_back(entry: LocklyGattspeedConfigEntry) -> None:
    """End the setup of a Sidecar entry that has no overlay to run on: one
    fixed warning, then a configuration error, which Home Assistant does not
    retry. The entry and its data stay, so a development install can still
    set it up; unload and removal are untouched."""
    from homeassistant.exceptions import ConfigEntryError  # noqa: PLC0415

    _LOGGER.warning("Lockly GATTspeed %s is not available in this installation "
                    "and was not set up", "Sidecar")
    raise ConfigEntryError(translation_domain=DOMAIN, translation_key="not_enabled")


LOCK_COMPONENTS: tuple[tuple[str, str], ...] = (
    (LOCK_SETTINGS, "Lock"),
    (LOGBOOK_SETTINGS, "Logbook"),
)
"""Each lock's two `lock_component` subentries: (unique ID, title)."""


@callback
def async_reconcile_lock_components(
    hass: HomeAssistant, entry: LocklyGattspeedConfigEntry, logs: Any
) -> None:
    """Give the lock its *Lock* and *Logbook* subentries, and put its devices
    and entities under them. Runs at every setup of a lock, before the
    platforms and the update listener, so it fires no listener; it changes
    nothing when everything is in place already.

    1. A missing subentry is added, checked by unique ID first: Home Assistant
       refuses a unique ID that exists.
    2. The registry rows move, **entities first, then devices**. Moving a
       device first would make Home Assistant delete every entity row still
       on the old subentry, and one not added this run (a Logbook sensor of a
       lock with no Logbook now, an overlay entity switched off) would lose
       its row. The Logbook device goes to the Logbook subentry; every other
       device of the entry, a leftover Dispatch device included, to the Lock
       subentry. An entity row with no device stays where it is.
    3. A legacy `logbook` subentry is removed last, after the moves: removing
       a subentry deletes every device still on it. A title the user gave it
       is kept for the new Logbook subentry.

    One `lock_components_reconciled` record when anything changed. A failure
    of the moves is logged with `error` and the setup goes on, so a migration
    problem never keeps the door offline; the next setup tries again.
    """
    legacy = [sub for sub in entry.subentries.values()
              if sub.subentry_type == SUBENTRY_LOGBOOK]
    taken = {sub.unique_id for sub in entry.subentries.values()}
    added = 0
    for unique_id, title in LOCK_COMPONENTS:
        if unique_id in taken:
            continue
        if unique_id == LOGBOOK_SETTINGS and legacy:
            title = legacy[0].title or title
        hass.config_entries.async_add_subentry(
            entry,
            ConfigSubentry(
                subentry_type=SUBENTRY_LOCK_COMPONENT,
                unique_id=unique_id,
                title=title,
                data=MappingProxyType({}),
            ),
        )
        added += 1
    counts = {"subentries_added": added, "legacy_removed": 0,
              "entities_moved": 0, "devices_moved": 0}
    error: str | None = None
    try:
        _async_move_registry_rows(hass, entry, counts)
    except Exception as err:  # noqa: BLE001 - a migration never keeps the lock offline
        error = type(err).__name__
    else:
        for sub in legacy:
            hass.config_entries.async_remove_subentry(entry, sub.subentry_id)
            counts["legacy_removed"] += 1
    if error is not None:
        logs("lock_components_reconciled", **counts, error=error)
    elif any(counts.values()):
        logs("lock_components_reconciled", **counts)


def _async_move_registry_rows(hass: HomeAssistant, entry: LocklyGattspeedConfigEntry,
                              counts: dict[str, int]) -> None:
    """Step 2 of `async_reconcile_lock_components`: the entity rows of the
    entry onto their device's subentry, then the devices. Counts what moved."""
    lock_sub = component_subentry_id(entry, LOCK_SETTINGS)
    logbook_sub = component_subentry_id(entry, LOGBOOK_SETTINGS)
    logbook_device = (DOMAIN, logbook_device_key(entry.data[CONF_ADDRESS]))
    devices = dr.async_get(hass)
    wanted = {
        device.id: logbook_sub if logbook_device in device.identifiers else lock_sub
        for device in dr.async_entries_for_config_entry(devices, entry.entry_id)
    }
    entities = er.async_get(hass)
    for row in er.async_entries_for_config_entry(entities, entry.entry_id):
        target = wanted.get(row.device_id)
        if target is not None and row.config_subentry_id != target:
            entities.async_update_entity(row.entity_id, config_subentry_id=target)
            counts["entities_moved"] += 1
    for device in dr.async_entries_for_config_entry(devices, entry.entry_id):
        target = wanted.get(device.id)
        if target is not None and device.config_subentry_id != target:
            devices.async_update_device(device.id, new_config_subentry_id=target)
            counts["devices_moved"] += 1


async def async_setup(hass: HomeAssistant, _config: dict[str, Any]) -> bool:
    """Load account policy before any lock or notification listener starts."""
    try:
        await accounts(hass).async_load()
    except AccountStorageError:
        _LOGGER.error("Could not save Lockly account settings")
    # The Lock gear's summary pictures. A failure here costs only the
    # pictures, never a lock.
    try:
        await summary_picture.async_register_pictures(hass)
    except Exception:  # noqa: BLE001
        _LOGGER.warning("Could not serve the Lock settings pictures", exc_info=True)
    return True


async def async_setup_entry(
    hass: HomeAssistant, entry: LocklyGattspeedConfigEntry
) -> bool:
    # The central logger (`logs.LogHub`). Its developer files go beside the
    # config, never inside the component directory: HACS replaces that
    # wholesale on every update and would take the record of what the lock did
    # with it. `logs.enabled` comes from the marker and the overlay: these are
    # developer logs, so they are written only on an install a developer
    # placed, and there is deliberately no switch for them in the config flow.
    # It also settles, off the event loop, whether the development overlay is
    # there, which the two entry kinds below need before anything else runs.
    await async_logs_ready(hass)
    if is_paddock(entry):
        # The house's phones (`paddock.py`): no lock, no link, no sign-in.
        # Without the overlay only the list of phones, for their
        # notifications: no listening, no platform, no timer.
        if not held_back_ready():
            return await async_setup_paddock_list(hass, entry)
        return await async_setup_paddock(hass, entry)
    if is_sidecar_entry(entry):
        # A GATTspeed Sidecar's own card (`sidecar_card.py`): no lock, no link.
        if not held_back_ready():
            _refuse_held_back(entry)
        if is_old_sidecar_card(entry):
            # One board's own card, from before the boards moved into one
            # Sidecar card: deleted and added again by hand, never migrated.
            await async_refuse_old_card(hass, entry)
        return await async_setup_sidecar(hass, entry)

    # The lock's Report Log (owner, 2026-10-07), before the setup's first
    # record: on the hub, and carrying on an episode the options hold, so a
    # restart or an Options save goes on in the same file. Its unload is
    # registered first so that it runs last: every other unload callback's
    # closing records still reach the file.
    report = await async_report_ready(hass, entry)
    entry.async_on_unload(report.async_detach)
    try:
        return await _async_setup_lock(hass, entry, report)
    except BaseException:
        # Home Assistant runs the unload callbacks of a failed setup too; the
        # detach is once only, so this and that are one.
        await report.async_detach()
        raise


async def _async_setup_lock(hass: HomeAssistant, entry: LocklyGattspeedConfigEntry,
                            report: ReportSink) -> bool:
    address: str = entry.data[CONF_ADDRESS]
    creds = Creds(
        master_code=entry.data[CONF_MASTER_CODE],
        uuid=bytes.fromhex(entry.data[CONF_LOCK_UUID]),
        house_code=entry.data.get(CONF_HOUSE_CODE, ""),
    )
    logs = Logs(hass, kind=f"link-{address.replace(':', '')}",
                journal="link", address=address)
    logs_enabled = logs.enabled
    # The next daylight saving change: the link arms its `0x1E` for it
    # (rework #65); computed here too, since the link does not exist yet.
    dst_next = clock.next_offset_change(clock.home_zone(hass), datetime.now(timezone.utc))
    logs("setup", address_len=len(address), **creds.to_log(),
         dst_next=dst_next.isoformat() if dst_next else None)
    # The lock's Lock and Logbook subentries, and its devices and entities
    # under them: before the platforms, which add each entity to its
    # subentry, and before the update listener, so nothing fires.
    async_reconcile_lock_components(hass, entry, logs)

    # How fast each radio has connected to this lock, kept across restarts
    # (owner, 2026-09-29): the radio race ranks radios by it. A missing or unreadable
    # file is an empty record, never a setup failure.
    from .radio_record import RadioRecordStore

    radio_store = await RadioRecordStore.async_load(hass, entry.entry_id)
    logs("radio_record_loaded", radios=radio_store.record.summary())
    # Written now at unload too: a reload from Options must not lose a connect
    # the delayed save had not written yet.
    entry.async_on_unload(radio_store.async_save)
    link = LocklyLink(
        hass,
        address=address,
        name=shown_name(entry.data, entry.title),
        creds=creds,
        logs=logs,
        radio_record=radio_store.record,
    )
    report.link = link
    # Dispatch (rework #69, #70): the lock's automation event and phone
    # notification. Made before anything can push or name a change, so a push
    # during setup is kept for the attach below; its stop listener drops what
    # is held when Home Assistant stops.
    from .dispatch import Dispatch

    link.dispatch = Dispatch(hass, entry, link)
    entry.async_on_unload(link.dispatch.async_start())
    # A credential rejection has to reach the user as a reauth prompt, not
    # as a reconnect loop against a front door's radio. The link counts the
    # failures; this is how it asks for help.
    link.set_reauth_callback(lambda: entry.async_start_reauth(hass))
    # What a refusal leads to (owner, 2026-10-24): counted per lock over the
    # hour, kept by address so a reload or a setup retry keeps the count; the
    # handler shows the notices and fetches the codes again.
    from .credential_actions import credential_handler, refusal_window

    link.refusals = refusal_window(hass, address)
    # The notices' title follows the link's name, so a rename shows at once.
    link.set_credential_callback(credential_handler(
        hass, entry, address, lambda: link.name, logs))
    # Before `async_start`: a configured contact means no scheduled poll is
    # armed, and that decision is taken when the link starts.
    # The Logbook switch (rework #108), before anything asks whether the lock
    # has a Logbook (the door contact below does).
    link.logbook_on = bool(entry.options.get(CONF_LOGBOOK, DEFAULT_LOGBOOK))
    door_contact: str | None = entry.options.get(CONF_DOOR_CONTACT) or None
    link.set_door_contact(door_contact)
    # Every Option applies live (K2): what the running link has, kept for the
    # update listener. At unload the contact's subscription goes (a plain
    # callback) and the HomeKit trigger stops (a coroutine, as its stop always
    # was, registered where the trigger starts, below).
    live = _LiveOptions(hass, entry, address, link)
    entry.async_on_unload(live.unsubscribe_contact)
    _LIVE[entry.entry_id] = live

    @callback
    def _forget_live() -> None:
        # Returns None: Home Assistant awaits whatever an unload callback returns.
        if _LIVE.get(entry.entry_id) is live:
            del _LIVE[entry.entry_id]

    entry.async_on_unload(_forget_live)
    # One Lockly token for every cloud caller, kept across restarts (owner,
    # 2026-09-24). Lazy: nothing signs in until a caller asks for a token.
    tokens = _token_cache(hass, entry, logs)
    # The Wi-Fi push listener (public since Step W2): listen-only, started
    # before the link connects so a report that arrives during the first
    # connect is heard. It runs when the *Wi-Fi push* option is on, a Lockly
    # sign-in is stored and the entry's `wifi_set_up` is True. One session
    # serves every lock of the account (`push_hub.py`); the entry's one unload
    # callback, registered here, takes this lock out of it, and the last lock
    # out stops it (`_LiveOptions`).
    live.attach_push(tokens, logs, creds.uuid.hex())
    entry.async_on_unload(live.async_unload_push)
    # The notification switches' notice (rework #39): checked by the link at
    # setup and daily, and on the triggers `_LiveOptions` starts; removed at
    # unload (setup's read raises it again if anything is still off).
    entry.async_on_unload(live.async_unload_push_switches)
    # Whether the lock's push has reported a bolt move before (rework #12):
    # push counts for the Logbook from the first answer on, before the next
    # report. Before the listener starts, which tells the Logbook it is wanted.
    link.restore_push_heard(entry.options.get(CONF_PUSH_HEARD))
    link.set_push_heard_saver(_push_heard_saver(hass, entry))
    await live.async_start_push()
    # Our own auto-lock is driven entirely by the contact's transitions, so it
    # is inert without one however it is configured.
    link.set_autolock_delay(
        autolock_seconds(entry.options.get(CONF_AUTOLOCK_DELAY))
        if door_contact else None
    )
    # The auto-lock waiting in its spot is kept across a restart (owner,
    # 2026-10-08 evening): written into the options, which reload nothing.
    link.set_autolock_saver(_autolock_saver(hass, entry))
    cursor = ActivityCursor(hass, entry.entry_id)
    await cursor.async_load()
    link.set_activity_cursor(cursor)
    # The changes that were waiting for a record before the restart
    # (`link_ours.restore_waiting`, rework #50).
    link.restore_waiting()
    # The names the user typed on the lock's Logbook page (rework #108),
    # loaded before the sign-in's hand-off below so a sync's rule (Lockly's
    # newer name wins) applies to it too.
    edits = NameEdits(hass, entry.entry_id, logs)
    await edits.async_load()
    link.set_name_edits(edits)
    logs("name_edits_loaded", **edits.to_log())
    # A seen slot's delayed save is written now at unload (the Store's own
    # save cancels its timer): a reload must not lose it, and a timer left
    # behind must not write a removed lock's names back.
    entry.async_on_unload(edits.async_save_if_changed)
    names = UserNames(hass, entry.entry_id, edits)
    await names.async_load()
    if CONF_USER_NAMES in entry.data:
        # Left by the config flow's sign-in, which has no store to write to.
        # Moved into the store once, then taken out of the entry.
        handed = entry.data[CONF_USER_NAMES]
        stored, dropped = await names.async_replace(_people_from_entry(handed))
        logs("user_names_fetched", source="sign_in", people=stored, dropped=dropped)
        hass.config_entries.async_update_entry(
            entry, data={k: v for k, v in entry.data.items() if k != CONF_USER_NAMES}
        )
    link.set_user_names(names)
    logs("user_names_loaded", **names.to_log())
    credentials = CredentialNames(hass, entry.entry_id, edits)
    await credentials.async_load()
    if CONF_CREDENTIAL_NAMES in entry.data:
        # The same hand-off for the lock's PINs, fingerprints, eBadges and
        # RFID cards (rework #51, #54).
        counts, dropped = await credentials.async_replace(
            entry.data[CONF_CREDENTIAL_NAMES]
            if isinstance(entry.data[CONF_CREDENTIAL_NAMES], list) else [])
        logs("credential_names_fetched", source="sign_in", counts=counts,
             dropped=dropped)
        hass.config_entries.async_update_entry(
            entry, data={k: v for k, v in entry.data.items()
                         if k != CONF_CREDENTIAL_NAMES}
        )
    link.set_credential_names(credentials)
    logs("credential_names_loaded", **credentials.to_log())
    # A slot the records used that has no name is noted, so the Logbook page
    # offers a box for it (rework #108).
    entry.async_on_unload(link.add_activity_listener(_seen_noter(link, edits)))
    # Whether a Lockly sign-in is stored -- never the email or the hash. The
    # account's one Repairs card is also settled here: raised while a lock of
    # the account has no hash, cleared once none has (a reauth reloads).
    logs("account_login", stored=async_settle_accounts(hass, entry))
    if door_contact:
        # The listener only reports changes; the door's state right now is
        # read from the state machine so `secured` is not unknown until the
        # first time the door moves.
        current = hass.states.get(door_contact)
        link.set_door_state(_contact_is_open(current.state if current else None))

    # The inner `finally` is the load-bearing part here, not the `except`
    # clauses below it. `async_start` connects, subscribes and arms the
    # keepalive before the status read that can still fail, so an entry that
    # reports failure can be holding a live connection with a running timer
    # -- and it holds it forever, because Home Assistant never calls
    # `async_unload_entry` for an entry that never finished setting up. On
    # this lock that is the only BLE slot.
    #
    # Enumerating exception types cannot close that hole, and the previous
    # version of this block tried: it named three and let every `proto` error
    # escape uncaught. The `finally` covers anything, named or not.
    started = False
    try:
        try:
            # Apple Home mode for the first connect too (the Sidecar's
            # cancel); the trigger confirms or undoes it after.
            link.prime_homekit_paired()
            # The lock's heartbeat (Step W3): every lock, before the first
            # connect; it hears what the radios receive. Stopped at unload,
            # and by `async_stop` when setup fails.
            link.start_heartbeat()
            entry.async_on_unload(link.stop_heartbeat)
            await link.async_start()
            # From here the lock's word turning paired checks the switches
            # (`_on_homekit_paired`); setup's own check has run.
            live.link_started = True
            if door_contact:
                # Listening from here, before anything else awaits, and the
                # door's state read again: the seed above is from before the
                # connect, and a door opened during it was heard by nobody --
                # a restored auto-lock would have locked into the open door
                # (code review 2026-10-09, finding 1).
                live.subscribe_contact(door_contact)
                current = hass.states.get(door_contact)
                link.set_door_state(_contact_is_open(current.state if current else None))
            # A resumed Report Log's first line, now that the lock is known.
            await report.async_link_ready()
            # The auto-lock that waited before the restart, now that the
            # setup read has run and the door's state is seeded: back if the
            # door is still shut and the bolt was not read locked.
            link.restore_autolock_spot(entry.options.get(CONF_AUTOLOCK_SPOT))
            # Forwarding is inside the guard on purpose. A platform that raises
            # here fails the entry just as surely, and Home Assistant will not
            # unload what it never finished setting up -- the link would be
            # orphaned exactly as it would be by `async_start` failing.
            entry.runtime_data = LocklyGattspeedData(link=link, logs=logs, tokens=tokens,
                                                     report=report)
            # The logbook logs file (owner, 2026-09-26): who asked for each
            # command and by what route, and every Logbook row word for word,
            # joined by the command's id. Developer logs, like the link's.
            # Attached before the platforms exist, so a command made the
            # moment the lock entity appears is written down too (review,
            # 2026-09-27); `Logs` does no I/O until a record is written.
            link.logbook = Logs(hass, kind=f"logbook-{address.replace(':', '')}",
                                journal="logbook", address=address)
            # Every log reply's raw body, one file a month (owner, 2026-11-22).
            link.raw_log = Logs(hass, kind=f"rawlog-{address.replace(':', '')}",
                                journal="rawlog", address=address)
            # Who sent each command, on every lock (owner, 2026-10-07): the
            # route it names (`via`) is what a Report Log is read for when a
            # lock "unlocked by itself".
            link.origins = CommandOrigins()
            entry.async_on_unload(link.origins.async_start(hass))
            # Whether this lock has a Logbook (Q-C), written down before the
            # platforms ask; the sensor platform and the publisher read it.
            link.eligibility.start()
            await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
            # The lock's Dispatch device is no longer made: what an earlier
            # build left of it goes, once the platforms have registered
            # what they still make. A failure here fails nothing.
            try:
                rows, device = retire_dispatch_device(hass, entry, address)
                if rows or device:
                    logs("dispatch_device_retired", rows=rows, device=device)
            except Exception as err:  # noqa: BLE001 - a cleanup never fails the lock
                logs("dispatch_device_retired", error=type(err).__name__)
            # The same for the lock's event entity an earlier build made.
            try:
                if retire_lock_events(hass, address):
                    logs("lock_events_retired")
            except Exception as err:  # noqa: BLE001 - as above
                logs("lock_events_retired", error=type(err).__name__)
            # The Logbook rows that wait for the name of the phone the door's
            # Sidecar heard (Steps N2, W5): fired unnamed at Home Assistant's
            # stop and at unload.
            from .row_hold import RowHold

            link.row_hold = RowHold(hass, link)
            entry.async_on_unload(link.row_hold.async_start())
            # A fast change a push made during setup, before this, goes
            # out now, stamped at its push or ack (`Dispatch.attach`, LC-97y).
            entry.async_on_unload(
                link.attach_publisher(_activity_publisher(hass, entry, link))
            )
            started = True
            # The lock took the codes: a password-error or "System error"
            # notice from before is done with (rework #71).
            from .credential_actions import dismiss_sign_in_notice

            dismiss_sign_in_notice(hass, address)
        finally:
            if not started:
                # Stop before any handler writes an outcome: `async_stop`
                # logs, and every handler below closes the logs file.
                try:
                    await link.async_stop()
                except Exception as stop_err:  # noqa: BLE001
                    # Cleanup must never replace the exception it is cleaning
                    # up after. An exception raised in a `finally` supersedes
                    # the one in flight, so a disconnect failing with a bare
                    # `OSError` would turn a `CredentialError` into a retry
                    # loop instead of a reauth prompt. Record it; let the
                    # original reach its handler.
                    logs("teardown_failed", error=type(stop_err).__name__,
                         detail=str(stop_err))
                # The push listeners leave and the notices go now, while the
                # logs file is open, as at an unload (rework #73): Home
                # Assistant runs the unload callbacks only after setup has
                # failed, and their records would be dropped. Both do nothing
                # the second time, when the callbacks run them again.
                for leave in (live.async_unload_push_switches, live.async_unload_push):
                    try:
                        await leave()
                    except Exception as leave_err:  # noqa: BLE001 - as above
                        logs("teardown_failed", error=type(leave_err).__name__,
                             detail=str(leave_err))
    except CredentialError as err:
        if err.sign_in:
            # The third FF inside the hour (owner, 2026-10-24): the sign-in is
            # open, and setup stops retrying until it is done.
            await logs.async_close(outcome="credentials rejected")
            raise ConfigEntryAuthFailed(str(err)) from err
        # Any other refusal asks for no sign-in: Home Assistant retries the
        # setup later and shows why; the hourly count goes on across retries.
        logs("setup_failed", error=type(err).__name__, detail=str(err))
        await logs.async_close(outcome="refused by the lock")
        raise ConfigEntryNotReady(str(err)) from err
    except UnsupportedModel as err:
        # Not retryable and not an auth problem: refusing is the only safe
        # reading of a lock type with no capability row, because guessing
        # which opcode drives the motor is guessing at a front door.
        await logs.async_close(outcome="unsupported model")
        raise ConfigEntryNotReady(str(err)) from err
    except (NotConnected, TimeoutError, OSError, BleakError) as err:
        # `BleakError` too: bleak_retry_connector's "no radio can reach it"
        # (`BleakOutOfConnectionSlotsError`) is one, and a lock no radio hears
        # yet is not ready, not failed. Without it Home Assistant marked the
        # entry failed and stopped retrying (2026-12-01, a silent lock).
        logs("setup_failed", error=type(err).__name__, detail=str(err))
        await logs.async_close(outcome="not ready")
        raise ConfigEntryNotReady(str(err)) from err
    except ProtoError as err:
        # A frame we could not build or a reply we could not parse. Retrying
        # changes nothing about *this* reply, but a lock that answers badly
        # once can answer well later, and the alternative is an unhandled
        # traceback in the user's log with no entity and no explanation.
        logs("setup_failed_protocol", error=type(err).__name__, detail=str(err))
        await logs.async_close(outcome="protocol error")
        raise ConfigEntryNotReady(str(err)) from err
    except LocklyError as err:
        # Every other refusal from the link that is not a credential or model
        # problem: the lock reported an error, answered for the wrong command,
        # or reports itself unprovisioned. Retrying is the right default for
        # all but the last, and the last says so in its message.
        logs("setup_failed", error=type(err).__name__, detail=str(err))
        await logs.async_close(outcome="lock refused")
        raise ConfigEntryNotReady(str(err)) from err
    except Exception as err:
        # Nothing above expected this -- including a platform raising during
        # forwarding. The link is already stopped by the `finally`; this
        # exists so the logs file still ends with a summary record instead of
        # stopping mid-run with nothing to say why.
        logs("setup_failed_other", error=type(err).__name__)
        await logs.async_close(outcome="setup failed")
        raise

    # The development overlay's recorders start only once the lock is up: a
    # setup that is going to be retried must not open and close a recorder
    # logs file on every attempt. Whether there is one, and whether it starts
    # anything, is the overlay's to say; this never fails the entry -- the
    # link is already running.
    await _async_dev_lock_started(hass, entry, address, link, logs_enabled)
    # A feature, not a recorder (owner, 2026-09-29, step 5): every install,
    # with no option (rework #39). Only its logs file is development-only.
    await live.async_start_homekit()
    # Registered once the trigger has started, after the overlay's hook, so
    # unload stops the trigger before the recorder's front closes (the
    # reviewed order; `test_dev_homekit_lifecycle`).
    entry.async_on_unload(live.async_unload_homekit)

    # Every Option applies in place (owner, 2026-10-13, policy § 1
    # *Switching*: "nothing need setup that need restart"): the Lock and
    # Logbook gears (`config_flow.LockComponentFlow`) write the entry's
    # options and this listener applies what changed, with no reload and no
    # link dropped. Home Assistant also calls it for a `data`-only update, for
    # the keys runtime code writes into the options and for a subentry added
    # or removed; none changes what it compares, so none applies anything.
    # Reauth updates the entry and schedules the reload itself
    # (`config_flow.py`): core reports `async_update_reload_and_abort` on an
    # entry with an update listener (2026.9.3; an error from 2026.12.0).
    entry.async_on_unload(entry.add_update_listener(live.async_updated))
    # Every Sidecar card writes the lock it now follows (Step B #43), and the
    # Paddock checks its doors (rework #115).
    note_lock_list_changed(hass, "lock_setup")
    return True


def _autolock_saver(hass: HomeAssistant, entry: LocklyGattspeedConfigEntry):
    """Keep the waiting auto-lock in the entry's options, or clear it. No
    update listener, so the write reloads nothing (as the Report Log keeps
    its episode, `report_sink.py`)."""
    def save(saved: dict | None) -> None:
        options = {k: v for k, v in entry.options.items() if k != CONF_AUTOLOCK_SPOT}
        if saved is not None:
            options[CONF_AUTOLOCK_SPOT] = saved
        hass.config_entries.async_update_entry(entry, options=options)
    return save


def _push_heard_saver(hass: HomeAssistant, entry: LocklyGattspeedConfigEntry):
    """Keep the lock's first bolt-moving push report in the entry's options
    (rework #12). A runtime key, not in `live_options._live_shape`, so the write applies
    nothing."""
    def save() -> None:
        hass.config_entries.async_update_entry(
            entry, options={**entry.options, CONF_PUSH_HEARD: True})
    return save


def _seen_noter(link: Any, edits: NameEdits):
    """Note a visible record's slot when it has no shown name (rework #108):
    `slot_key` decides which slot a record names, as `slot_name` does
    (`record_slot`: never our own command, "Auto", or a record that moves no
    bolt)."""
    @callback
    def _note(act: ActivityRecord) -> None:
        if not is_visible(act):
            return
        found = parse_slot(record_slot(act.open_type, act.pwd_id, link.credential_names,
                                       ours=link.sent_by_us(act)))
        if found is None:
            return
        kind, key = found
        if kind == "people":
            named = link.user_names.get(key)
        else:
            store = link.credential_names_store
            named = store.shown_name(kind, key) if store is not None else None
        if not named:
            edits.note_seen(kind, key)
    return _note


def _people_from_entry(handed: Any) -> list[tuple[int, str, str]]:
    """`CONF_USER_NAMES` as (user id, first, last), skipping anything malformed."""
    people: list[tuple[int, str, str]] = []
    for item in handed if isinstance(handed, list) else []:
        if (isinstance(item, (list, tuple)) and len(item) == 3
                and isinstance(item[0], int) and not isinstance(item[0], bool)):
            people.append((item[0], str(item[1] or ""), str(item[2] or "")))
    return people


async def async_unload_entry(
    hass: HomeAssistant, entry: LocklyGattspeedConfigEntry
) -> bool:
    if is_paddock(entry):
        return await async_unload_paddock(hass, entry)
    if is_sidecar_entry(entry):
        return await async_unload_sidecar(hass, entry)
    link = getattr(getattr(entry, "runtime_data", None), "link", None)
    if (hold := getattr(link, "row_hold", None)) is not None:
        # Held Logbook rows go now, unnamed, while the logs files are open.
        hold.flush_all("unload")
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        data = entry.runtime_data
        await data.link.async_stop()
        if (live := _LIVE.get(entry.entry_id)) is not None:
            # The listeners leave and the notices go now, while the logs files
            # are open: Home Assistant runs the unload callbacks only after
            # this returns, and their records would be dropped (rework #72).
            # In the callbacks' own order (last registered first), so the
            # notice is still recorded `why=unload`. Both do nothing the
            # second time, when the callbacks run them again. A raise here
            # must not stop the logs files below from closing.
            try:
                await live.async_unload_push_switches()
                await live.async_unload_push()
            except Exception as err:  # noqa: BLE001 - the unload goes on
                data.logs("teardown_failed", error=type(err).__name__,
                          detail=str(err))
        if hold is not None:
            # A row published while the platforms unloaded or the link
            # stopped (a push, a log read) goes too, before the logs close.
            hold.flush_all("unload")
        await data.logs.async_close(outcome="unloaded")
        if isinstance(data.link.logbook, Logs):
            await data.link.logbook.async_close(outcome="unloaded")
        if isinstance(data.link.raw_log, Logs):
            await data.link.raw_log.async_close(outcome="unloaded")
        # Every Sidecar card writes the lock it now follows (Step B #43), and
        # the Paddock checks its doors (rework #115).
        note_lock_list_changed(hass, "lock_unload")
    return unloaded


async def _async_dev_hook(name: str, warning: str, *args: Any, **kwargs: Any) -> Any:
    """Await the development overlay's hook `name`, if there is an overlay
    with one, and return what it returned.

    Looked up by name on `overlay.dev()`, which `async_logs_ready` has already
    asked in the executor, so it answers here from what it kept. No overlay,
    or one without the hook: `None`, silently -- every published install.

    A hook that raises an ordinary exception, or is not an awaitable function,
    is one warning, `<warning>: <ExceptionClass>`, naming the exception's class
    only -- never its message, a traceback or a path -- and `None`: setup goes
    on without it. A cancellation, or any other `BaseException`, propagates.
    The lock hooks return nothing; the Paddock's (`DEV_PADDOCK_HOOK`) returns
    its private session, which is why the result is handed back.
    """
    from .overlay import dev  # noqa: PLC0415 -- found at the call, never bound at import

    try:
        module = dev()
        hook = None if module is None else getattr(module, name, None)
        if hook is not None:
            return await hook(*args, **kwargs)
    except Exception as err:  # noqa: BLE001 - the overlay never fails a lock
        _LOGGER.warning("%s: %s", warning, type(err).__name__)
    return None


async def _async_dev_lock_started(hass: HomeAssistant, entry: Any, address: str,
                                  link: LocklyLink, logs_enabled: bool) -> None:
    """The development overlay's lock hook (`_async_dev_hook`), once the lock
    is up. `logs_enabled` is the link front's developer writer as setup found
    it; it is handed on, never acted on here: what to start is the overlay's
    call."""
    await _async_dev_hook(DEV_LOCK_HOOK, "Development recorders not started",
                          hass, entry, address, link, logs_enabled=logs_enabled)


async def _async_dev_lock_sensors(hass: HomeAssistant, entry: Any,
                                  link: LocklyLink) -> list:
    """The development overlay's sensors for a lock's device
    (`_async_dev_hook`), asked by the sensor platform once per lock entry: a
    list, empty on every install without the overlay, without the hook, or
    whose hook failed or answered with anything but a list. Adding them is
    the platform's."""
    found = await _async_dev_hook(DEV_LOCK_SENSORS_HOOK, "Development lock sensors not added",
                                  hass, entry, link)
    return found if isinstance(found, list) else []


async def _async_dev_lock_switches(hass: HomeAssistant, entry: Any,
                                   link: LocklyLink) -> list:
    """The development overlay's switches for a lock's device
    (`_async_dev_hook`), asked by the switch platform once per lock entry: a
    list, empty on every install without the overlay, without the hook, or
    whose hook failed or answered with anything but a list, and for a link
    that is no longer the entry's."""
    live = _LIVE.get(entry.entry_id)
    if live is None or live.link is not link:
        return []
    found = await _async_dev_hook(DEV_LOCK_SWITCHES_HOOK, "Development lock switches not added",
                                  hass, entry, link)
    return found if isinstance(found, list) else []


async def _async_dev_lock_numbers(hass: HomeAssistant, entry: Any,
                                  link: LocklyLink) -> list:
    """The development overlay's numbers for a lock's device
    (`_async_dev_hook`), asked by the number platform once per lock entry: a
    list, empty on every install without the overlay, without the hook, or
    whose hook failed or answered with anything but a list."""
    found = await _async_dev_hook(DEV_LOCK_NUMBERS_HOOK, "Development lock numbers not added",
                                  hass, entry, link)
    return found if isinstance(found, list) else []


async def async_remove_entry(hass: HomeAssistant, entry: Any) -> None:
    """A removed lock takes its stored Lockly token, radio record, names,
    credential labels and activity cursor with it."""
    if is_paddock(entry):
        await async_forget_paddock(hass, entry)
        return
    if is_sidecar_entry(entry):
        # The Sidecar card gone takes its boards' doors with it: the Paddock
        # reloads without them. Their logs files are closed by now, so the
        # record goes to the Paddock's. An old card has no boards: nothing
        # changes.
        async_check_paddock_doors(hass, None, leaving=entry)
        return
    from homeassistant.helpers.storage import Store

    from .const import STORAGE_VERSION as ENTRY_STORAGE_VERSION
    from .radio_record import RadioRecordStore
    from .token_cache import async_remove_account_token

    # Every Sidecar card writes the lock it now follows (Step B #43), and the
    # Paddock checks its doors (rework #115). Home Assistant has already
    # dropped this entry from its list, so it is not among the locks. Before
    # the storage removals, which can raise.
    note_lock_list_changed(hass, "lock_removed")
    # The account's Repairs card must not outlive the last lock that needed it.
    # Before the storage removals, so one that raises cannot skip it.
    async_forget_entry(hass, entry)
    # The lock is forgotten on its account's Cloud Notifications device
    # (rework #49), signed with the account's token as stored: no renewal and
    # no sign-in, so a refused token cannot reach the other locks' sign-in.
    # Before the account's token goes.
    manager = active_accounts(hass)
    key = manager.key_for(entry) if manager else None
    email = manager.email(key) if manager and key else entry.data.get(CONF_EMAIL)
    if email or key:
        await fcm_hub.async_forget(hass, email, entry.entry_id, entry.data.get(CONF_LOCK_UUID),
                                   None, fcm_hub.account_logs(hass, email),
                                   **({"key": key} if key else {}))
    # The account's one token goes with its last lock entry (LC-16).
    await async_remove_account_token(hass, entry)
    if manager is not None:
        await manager.async_remove(entry)
    await RadioRecordStore(hass, entry.entry_id).async_remove()
    # The lock's people, its credentials' labels and its activity cursor go
    # with it too: a name never outlives the lock it was read for.
    for suffix in ("names", "credentials", "renames", "activity"):
        await Store(hass, ENTRY_STORAGE_VERSION,
                    f"{DOMAIN}.{entry.entry_id}.{suffix}").async_remove()


def _token_cache(hass: HomeAssistant, entry: Any, logs: Logs) -> Any:
    """The entry's token cache, signing in with the stored email and hash."""
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    from .cloud import async_login_hashed
    from .token_cache import CloudTokenCache

    async def _login(email: str, password_hash: str) -> str:
        return await async_login_hashed(async_get_clientsession(hass), email,
                                        password_hash)

    return CloudTokenCache(hass, entry, _login, logs)
