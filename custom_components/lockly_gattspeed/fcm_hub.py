"""One Cloud Notifications device per Lockly account, shared by its locks.

Lockly's push server sends a notification about a lock to every device
registered on the lock's account and subscribed to its channel (the lock's
uuid). So one device is enough for every lock of the account: this module
holds it, its registration and its one connection to Google, and hands each
push to the one lock it names (rework #49).

**What it sends, and when.** At each start: Google's check-in with the stored
pair, or, the first time or when every try fails, a new registration with
Google (check-in, ``register3``, the Firebase install and the web-push
registration), which gives a new FCM token. To Lockly's push server, only when
the device is not registered with the token it has (the first time, a new
token, or a store a forget emptied): the device's registration, the channel
list, and an ADD for each lock's channel that is missing. A lock that joins a
registered device later: one ADD, unless its channel is recorded as added. So
a plain restart sends nothing to Lockly. A failed call is not sent again until
the next start. A REMOVE and the device's deletion are sent only by
`async_forget`; a lock leaving sends nothing.

**A push only ever names a lock.** It never sets a bolt, confirms a command,
fires an event or writes a Logbook row here: the named lock's `on_fcm` is
handed what the sentence says, and that is all.

**The text is kept for development only.** `fcm_raw` writes each decrypted
push's title and body as they came, with the names of its fields, to the
account's first lock. No Report Log takes that event, so only a development
install's own logs files hold a sentence, and with it a person's name. The
other records here carry what was concluded, never the text.

**It never sees a password or a hash.** Every Lockly call is signed through a
lock's token front (`token_cache.py`); a forget at a lock's removal or for an
account a sign-in left uses the account's token as stored, and never signs in.

`HUBS` is a module-level table, like the integration's other per-entry tables,
not `hass.data`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
import inspect
import logging
import time
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from . import fcm_register, fcm_sentence
from .account import _locks, _same_account, account_key, stored_login
from .account_signin import active_accounts
from .cloud import CloudTokenExpired
from .const import CONF_APP_NAME, CONF_NAME_SHARED, DOMAIN
from .fcm_client import Credentials, FcmSupervisor
from .token_cache import STORAGE_VERSION, LoginRejected, NoStoredLogin, account_storage_key

_LOGGER = logging.getLogger(__package__)
"""The integration's own logger: its warnings read as the Wi-Fi push hub's."""

TASK_PREFIX = "lockly_gattspeed fcm"
"""The device's task is named `<TASK_PREFIX> <account key>`: the opaque key,
never the email."""

STORE_VERSION = 1

SEEN_PUSHES = 200
"""How many `pushId`s are remembered, in memory, to drop a redelivered push."""

MAX_PUSH_AGE_S = 60
"""A push whose own time stamp is older than this when it arrives is not
announced (rework #114). Google delivers what Lockly sent while the listener
was stopped, minutes or hours late, and announcing it says something is
happening now. A normal push arrives in a fraction of a second."""

RAW_TEXT_MAX = 300
"""The most characters of a push's title or body that `fcm_raw` writes."""

_wall = time.time
"""Wall-clock seconds, for how long a push took to arrive. A seam for tests."""


def _session(hass: HomeAssistant) -> Any:
    """Home Assistant's shared HTTP session. A seam for tests."""
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    return async_get_clientsession(hass)


def store_key(key: str) -> str:
    """The account's device store, by `account.account_key`."""
    return f"{DOMAIN}.fcm.{key}"


@dataclass
class Member:
    """One lock served by the device: what its pushes are handed to."""

    entry_id: str
    channel: str | None
    """The lock's uuid, its channel on Lockly's push server. Never logged."""
    on_fcm: Callable[[bool, int | None, datetime, int | None, str | None, str], None]
    logs: Callable[..., None]
    tokens: Any


def _google_device(stored: dict[str, Any]) -> fcm_register.GoogleDevice | None:
    """The stored registration with Google, or None when it is not whole."""
    android_id = stored.get("android_id")
    security_token = stored.get("security_token")
    texts = [stored.get(name) for name in ("private", "public", "secret", "fcm_token")]
    if not isinstance(android_id, int) or not isinstance(security_token, int):
        return None
    if not all(isinstance(text, str) and text for text in texts):
        return None
    private, public, secret, fcm_token = texts
    return fcm_register.GoogleDevice(
        android_id=android_id, security_token=security_token, private_b64=private,
        public_b64=public, secret_b64=secret, fcm_token=fcm_token)


def _registered(stored: dict[str, Any] | None) -> bool:
    """Registered with Lockly: an FCM token and a device id stored, and that
    token the one last registered. Nothing stored is never registered."""
    if not stored:
        return False
    token, device_id = stored.get("fcm_token"), stored.get("device_id")
    return (isinstance(token, str) and bool(token)
            and isinstance(device_id, str) and bool(device_id)
            and stored.get("registered_token") == token)


class FcmHub:
    """One account's device: its store, one task, the locks it serves."""

    def __init__(self, hass: HomeAssistant, key: str) -> None:
        self.hass = hass
        self.key = key
        self.lock = asyncio.Lock()
        """Covers join, leave, start, stop and a forget."""
        self.members: dict[str, Member] = {}
        """By device id, lower case; in the order they joined."""
        self.task: asyncio.Task | None = None
        self.supervisor: FcmSupervisor | None = None
        self.stored: dict[str, Any] | None = None
        """The store as this hub holds it; None until the task loads it."""
        self.store = Store(hass, STORE_VERSION, store_key(key))
        self.queue: asyncio.Queue[str] = asyncio.Queue()
        """Entry ids of locks that joined; the task decides whether to ADD."""
        self._tried: set[str] = set()
        """Entry ids whose ADD was sent in this run."""
        self._lockly_failed = False
        """This run has no device, or its registration or channel list failed:
        nothing more to Lockly in this run."""
        self._seen: dict[str, None] = {}

    # -- what the client and the registration are given ------------------------

    def first(self) -> Member | None:
        return next(iter(self.members.values()), None)

    def log(self, event: str, **fields: Any) -> None:
        """The device's logs writer: every record about the device goes to
        every lock's logs file."""
        for member in list(self.members.values()):
            member.logs(event, **fields)

    def say(self, state: str) -> None:
        """`fcm_hub` to every lock: the count only."""
        for member in list(self.members.values()):
            member.logs("fcm_hub", state=state, locks=len(self.members))

    def _front(self) -> Any:
        """The token front of the first lock, in the order they joined, that
        still has a stored sign-in on this device's account; with none, the
        first lock's; with no lock, None."""
        members = list(self.members.values())
        for member in members:
            email = member.tokens.email
            if email and account_key(email) == self.key:
                return member.tokens
        return members[0].tokens if members else None

    def _member_of(self, entry_id: str) -> Member | None:
        return next((m for m in list(self.members.values()) if m.entry_id == entry_id), None)

    def on_push(self, payload: dict | None, decrypt: str, persistent_id: str,
                sent_ms: int | None) -> None:
        """A push from the client: dropped with one record, or handed to the
        one lock it names. Never raises."""
        try:
            self._on_push(payload, decrypt)
        except Exception as err:  # noqa: BLE001 - a push never fails the client
            _LOGGER.warning("Cloud Notifications push not handed on: %s", type(err).__name__)

    def _on_push(self, payload: dict | None, decrypt: str) -> None:
        first = self.first()
        if decrypt == "failed":
            if first is not None:
                first.logs("fcm_push", decrypt="failed")
            return
        inner = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(inner, dict):
            inner = payload
        fields = inner if isinstance(inner, dict) else {}
        title = fields.get("title") if isinstance(fields.get("title"), str) else ""
        body = fields.get("body") if isinstance(fields.get("body"), str) else ""
        push_id = fields.get("pushId")
        raw = fields.get("pushTimestamp")
        digits = str(raw) if isinstance(raw, (str, int)) and not isinstance(raw, bool) else ""
        stamp = int(digits) if digits.isascii() and digits.isdigit() else None
        # The text as it came, for the development logs only (`fcm_raw`): before
        # anything decides what the push is, so every decrypted push has one.
        if first is not None:
            try:
                first.logs("fcm_raw", title=title[:RAW_TEXT_MAX], body=body[:RAW_TEXT_MAX],
                           keys=sorted(str(key) for key in fields),
                           push_to_rx_ms=(round(_wall() * 1000 - stamp)
                                          if stamp is not None else None))
            except Exception:  # noqa: BLE001 - a development record never costs the push
                pass
        # A redelivery: only a pushId that is a non-empty string is remembered.
        if isinstance(push_id, str) and push_id:
            if push_id in self._seen:
                if first is not None:
                    first.logs("fcm_dropped", reason="redelivered")
                return
            self._seen[push_id] = None
            while len(self._seen) > SEEN_PUSHES:
                del self._seen[next(iter(self._seen))]
        # Too old to announce (rework #114): the push server's own stamp says
        # it was sent long before it reached us. A missing stamp, or one ahead
        # of our clock, is not judged here.
        if stamp is not None:
            age_ms = round(_wall() * 1000 - stamp)
            if age_ms > MAX_PUSH_AGE_S * 1000:
                if first is not None:
                    first.logs("fcm_dropped", reason="too_old", age_ms=age_ms)
                return
        # Which lock: the names of every loaded lock of the account, served or not.
        manager = active_accounts(self.hass)
        loaded = [entry for entry in _locks(self.hass)
                  if (manager.key_for(entry) == self.key if manager is not None
                      else _same_account(entry, self.key))
                  and getattr(getattr(entry, "runtime_data", None), "link", None) is not None]
        named = [(entry, entry.data.get(CONF_APP_NAME)) for entry in loaded]
        named = [(entry, name) for entry, name in named if isinstance(name, str) and name]
        names = [name for _entry, name in named]
        name = fcm_sentence.which_lock(title, body, names)
        if name is None:
            if first is not None:
                first.logs("fcm_dropped", reason="no_lock")
            return
        entry = next(entry for entry, entry_name in named if entry_name == name)
        if title == fcm_sentence.LOCKLY_TITLE:
            title_kind = "lockly"
        elif title in names:
            title_kind = "lock_name"
        else:
            title_kind = "other"
        member = self._member_of(entry.entry_id)
        target = member if member is not None else first
        if entry.data.get(CONF_NAME_SHARED) is True:
            if target is not None:
                target.logs("fcm_dropped", reason="name_shared")
            return
        link = entry.runtime_data.link
        caps = link.caps
        if caps is not None and not caps.supports_82_cmd:
            if target is not None:
                target.logs("fcm_dropped", reason="older_lock")
            return
        if member is None:
            if target is not None:
                target.logs("fcm_dropped", reason="not_served")
            return
        parsed = fcm_sentence.parse(title, body, name)
        if parsed is None:
            member.logs("fcm_unparsed", words=len(body.split()), title_kind=title_kind)
            # The server is sending for this lock: its missed-notification
            # count starts again (rework #66).
            heard = getattr(link, "fcm_heard", None)
            if heard is not None:
                heard()
            return
        locked, person, method = parsed
        slot: int | None = None
        if person is None:
            person_kind = "none"
        else:
            store = link.user_names_store
            people = store.people if store is not None else {}
            slot = fcm_sentence.slot_of(person, people)
            person_kind = "slot" if slot is not None else "unmatched"
        name_text = None if person is None or person in fcm_sentence.ADMINS else person
        push_to_rx_ms = round(_wall() * 1000 - stamp) if stamp is not None else None
        member.logs("fcm_push", title_kind=title_kind, locked=locked, person=person_kind,
                    push_to_rx_ms=push_to_rx_ms, decrypt="ok")
        try:
            member.on_fcm(locked, stamp, datetime.now(timezone.utc), slot, name_text, method)
        except Exception as err:  # noqa: BLE001 - one lock's handler costs nothing else
            _LOGGER.warning("Cloud Notifications push not handed on: %s", type(err).__name__)

    # -- the task ----------------------------------------------------------------

    async def _save(self) -> None:
        await self.store.async_save(dict(self.stored))

    async def _run(self) -> None:
        """Load the store, check in or register with Google, register with
        Lockly when needed, then listen and serve the queue. Never raises but
        `CancelledError`."""
        try:
            await self._run_body()
        except Exception as err:  # noqa: BLE001 - an optional ear never fails the lock
            _LOGGER.warning("Cloud Notifications listener error: %s", type(err).__name__)

    async def _run_body(self) -> None:
        self._tried = set()
        self._lockly_failed = False
        self.stored = await self.store.async_load() or {}
        session = _session(self.hass)
        device, new = await fcm_register.async_checkin_or_register(
            session, _google_device(self.stored), self.log)
        if device is not None and new:
            self.stored.update({
                "android_id": device.android_id,
                "security_token": device.security_token,
                "private": device.private_b64,
                "public": device.public_b64,
                "secret": device.secret_b64,
                "fcm_token": device.fcm_token,
            })
            await self._save()
        if device is None:
            # No device: the next start tries again. A join in this run sends
            # nothing.
            self._lockly_failed = True
            await self._serve_queue(session)
            return
        if not _registered(self.stored):
            await self._register_with_lockly(session, device.fcm_token)
        self.supervisor = FcmSupervisor(
            Credentials(device.android_id, device.security_token, device.private_b64,
                        device.secret_b64),
            self.on_push, self.log)
        await asyncio.gather(self.supervisor.run(), self._serve_queue(session))

    async def _register_with_lockly(self, session: Any, fcm_token: str) -> None:
        """The device's registration, then the channel sync. A failure ends
        this run's part with Lockly."""
        device_id = self.stored.get("device_id") or fcm_register.new_device_id()
        self.stored["device_id"] = device_id
        await self._save()
        front = self._front()
        done = await fcm_register.async_step(
            self.log, "registrations",
            lambda: front.async_call(lambda token: fcm_register.async_registrations(
                session, token, device_id, fcm_token)))
        if done is None:
            self._lockly_failed = True
            return
        self.stored["registered_token"] = fcm_token
        await self._save()
        present = await fcm_register.async_step(
            self.log, "channels",
            lambda: front.async_call(lambda token: fcm_register.async_channel_list(
                session, token, device_id)))
        if present is None:
            self._lockly_failed = True
            return
        present = {item.lower() for item in present}
        for member in list(self.members.values()):
            if not member.channel:
                continue
            if member.channel.lower() not in present:
                self._tried.add(member.entry_id)
                if await self._add(session, member, device_id) is None:
                    continue
            self._record(member.entry_id)
        await self._save()

    async def _add(self, session: Any, member: Member, device_id: str) -> Any:
        """One ADD of the member's channel, signed with its own token front."""
        tokens, channel = member.tokens, member.channel
        return await fcm_register.async_step(
            self.log, "channel_add",
            lambda: tokens.async_call(lambda token: fcm_register.async_channel(
                session, token, device_id, channel, "ADD")))

    def _record(self, entry_id: str) -> None:
        """The entry's channel recorded as added, while it is still a member."""
        if self._member_of(entry_id) is None:
            return
        channels = list(self.stored.get("channels") or [])
        if entry_id not in channels:
            self.stored["channels"] = [*channels, entry_id]

    async def _serve_queue(self, session: Any) -> None:
        """For each lock that joined: one ADD when its channel is not recorded,
        the device is registered and nothing failed with Lockly in this run."""
        while True:
            entry_id = await self.queue.get()
            member = self._member_of(entry_id)
            if (member is None or not member.channel or not _registered(self.stored)
                    or self._lockly_failed
                    or entry_id in (self.stored.get("channels") or [])
                    or entry_id in self._tried):
                continue
            self._tried.add(entry_id)
            if await self._add(session, member, self.stored["device_id"]) is None:
                continue
            if self._member_of(entry_id) is not None:
                self._record(entry_id)
                await self._save()

    # -- start and stop (under `self.lock`) --------------------------------------

    def running(self) -> bool:
        task = self.task
        return task is not None and not task.done()

    def _start_locked(self, hass: HomeAssistant) -> bool:
        """Start the device's task. False, with a warning, if it could not be."""
        self.supervisor = self.task = None
        try:
            run = self._run()
            try:
                # No await from the task's creation to its being recorded.
                self.task = hass.async_create_background_task(
                    run, f"{TASK_PREFIX} {self.key}")
            except BaseException:
                # Never handed to a task: closed here, or it would be a
                # coroutine garbage-collected unawaited.
                if inspect.getcoroutinestate(run) == inspect.CORO_CREATED:
                    run.close()
                raise
        except Exception as err:  # noqa: BLE001 - an optional ear never fails the lock
            _LOGGER.warning("Cloud Notifications listener not started: %s",
                            type(err).__name__)
            return False
        return True

    async def _stop_locked(self) -> None:
        """Stop the client and wait for the task to end -- once, and the task
        even when the stop raised. Nothing running is a no-op."""
        supervisor, task = self.supervisor, self.task
        self.supervisor = self.task = None
        if task is None:
            return
        if supervisor is not None:
            try:
                supervisor.stop()
            except Exception as err:  # noqa: BLE001 - the task still goes
                _LOGGER.warning("Cloud Notifications listener stop failed: %s",
                                type(err).__name__)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            # The task's own cancellation is how it ends; one aimed at the
            # caller of this cleanup is not swallowed.
            current = asyncio.current_task()
            if current is not None and current.cancelling():
                raise
        except Exception as err:  # noqa: BLE001 - it had ended with an error of its own
            _LOGGER.warning("Cloud Notifications listener ended with: %s", type(err).__name__)


HUBS: dict[str, FcmHub] = {}
"""Each account's device, by `account.account_key`, while a lock is in it."""


def _hub_for(hass: HomeAssistant, key: str) -> FcmHub:
    """The account's hub, made and put into `HUBS` with no await between the
    lookup and the insert. A hub left by another Home Assistant instance is
    not this one's."""
    hub = HUBS.get(key)
    if hub is None or hub.hass is not hass:
        hub = HUBS[key] = FcmHub(hass, key)
    return hub


def _hub_of_account(hass: HomeAssistant, email: str | None) -> FcmHub | None:
    if not email:
        return None
    hub = HUBS.get(account_key(email))
    if hub is None or hub.hass is not hass:
        return None
    return hub


def account_logs(hass: HomeAssistant, email: str | None) -> Callable[..., None] | None:
    """The logs front of the first lock served on the account, or None."""
    hub = _hub_of_account(hass, email)
    first = hub.first() if hub is not None else None
    return first.logs if first is not None else None


# -- rework #66: the missed-notification notice and its fix -------------------


def listening(hass: HomeAssistant, email: str | None, entry_id: str) -> int | None:
    """The login generation of the account's listener when this lock is a
    member with a channel, the device is registered with Lockly and the
    listener is logged in; else None. The same lock the notice's fix can
    check (`_served`). Sends nothing."""
    hub = _hub_of_account(hass, email)
    if hub is None or not _registered(hub.stored):
        return None
    member = hub._member_of(entry_id)
    supervisor = hub.supervisor
    if member is None or not member.channel or supervisor is None:
        return None
    return supervisor.login_generation


def _served(hass: HomeAssistant, entry: Any) -> tuple[FcmHub, Member, str] | None:
    """The hub, the member and the device id the notice's fix works with, or
    None when this lock is not served (no sign-in, no hub, nothing stored,
    not registered with Lockly, not a member or no channel)."""
    manager = active_accounts(hass)
    key = manager.key_for(entry) if manager is not None else None
    login = stored_login(entry, hass)
    email = manager.email(key) if key else login[0] if login else None
    hub = _hub_of_account(hass, email)
    if hub is None or not _registered(hub.stored):
        return None
    member = hub._member_of(entry.entry_id)
    if member is None or not member.channel:
        return None
    return hub, member, str(hub.stored["device_id"])


async def _channels(hass: HomeAssistant, member: Member, device_id: str) -> list[str] | None:
    """The channels Lockly holds for the device, through the lock's own token
    front; None when the call failed (`async_step` writes the record)."""
    session = _session(hass)
    return await fcm_register.async_step(
        member.logs, "channels",
        lambda: member.tokens.async_call(lambda token: fcm_register.async_channel_list(
            session, token, device_id)))


async def async_check_channel(hass: HomeAssistant, entry: Any) -> tuple[str, int | None]:
    """The fix's check, on the person's press only: whether Lockly's push
    server still holds this lock's channel for the device. One list, never an
    ADD. `hub.lock` is not held over the call (a join or leave would wait).

    Returns (`present` / `missing` / `not_in_hub` / `unreachable`, the
    number of channels or None)."""
    served = _served(hass, entry)
    if served is None:
        return "not_in_hub", None
    _hub, member, device_id = served
    present = await _channels(hass, member, device_id)
    if present is None:
        return "unreachable", None
    channel = str(member.channel).lower()
    return ("present" if channel in present else "missing"), len(present)


async def async_add_channel(hass: HomeAssistant, entry: Any) -> tuple[str, int | None]:
    """The fix's subscribe, on the person's press only: one ADD of this
    lock's channel, then the list again. A channel not yet recorded as added
    is recorded, under `hub.lock`, after the calls.

    Returns (`added` / `not_added` / `not_in_hub` / `unreachable`, the number
    of channels or None)."""
    served = _served(hass, entry)
    if served is None:
        return "not_in_hub", None
    hub, member, device_id = served
    session = _session(hass)
    channel = str(member.channel)
    done = await fcm_register.async_step(
        member.logs, "channel_add",
        lambda: member.tokens.async_call(lambda token: fcm_register.async_channel(
            session, token, device_id, channel, "ADD")))
    if done is None:
        return "unreachable", None
    present = await _channels(hass, member, device_id)
    if present is None:
        return "unreachable", None
    if channel.lower() not in present:
        return "not_added", len(present)
    async with hub.lock:
        stored = hub.stored
        if (stored is not None and entry.entry_id not in (stored.get("channels") or [])
                and hub._member_of(entry.entry_id) is member):
            hub._record(entry.entry_id)
            await hub._save()
    return "added", len(present)


async def async_join(hass: HomeAssistant, email: str, device_id: str, entry_id: str,
                     channel: str | None, on_fcm: Callable[..., None],
                     logs: Callable[..., None], tokens: Any) -> None:
    """Add a lock to its account's device; start the device's task when none
    is running (none yet, or one that ended). Returns at once: everything that
    talks to Google or Lockly runs in the task. The gate is the caller's."""
    key = account_key(email)
    device_id = device_id.lower()
    while True:
        hub = _hub_for(hass, key)
        async with hub.lock:
            if HUBS.get(key) is not hub:
                continue          # the last lock left while this one waited
            new = device_id not in hub.members
            hub.members[device_id] = Member(entry_id, channel, on_fcm, logs, tokens)
            if new:
                hub.queue.put_nowait(entry_id)
            if not hub.running():
                if hub._start_locked(hass):
                    hub.say("started")
                return
            if new:
                hub.say("joined")
            return


async def async_leave(hass: HomeAssistant, email: str, device_id: str) -> None:
    """Take a lock out of its account's device; with the last one out, stop
    the task, wait for it and drop the hub from `HUBS`. Sends nothing, and
    keeps the store."""
    key = account_key(email)
    device_id = device_id.lower()
    hub = HUBS.get(key)
    if hub is None or hub.hass is not hass:
        return
    async with hub.lock:
        if HUBS.get(key) is not hub or device_id not in hub.members:
            return
        if len(hub.members) == 1:
            hub.members[device_id].logs("fcm_hub", state="stopped", locks=0)
            try:
                await hub._stop_locked()
            finally:
                hub.members.clear()
                if HUBS.get(key) is hub:
                    del HUBS[key]
            return
        member = hub.members.pop(device_id)
        member.logs("fcm_hub", state="left", locks=len(hub.members))
        hub.say("left")


class _StoredToken:
    """The account's token as stored, and nothing else: no renewal and no
    sign-in. For a lock's removal and the account a sign-in left."""

    def __init__(self, token: str | None) -> None:
        self._token = token

    async def async_call(self, call: Callable[[str], Any]) -> Any:
        if not self._token:
            raise NoStoredLogin()
        return await call(self._token)


async def _stored_token(hass: HomeAssistant, key: str) -> str | None:
    """The account's token from its token store, or None."""
    manager = active_accounts(hass)
    if manager is not None and key in manager.records:
        session = manager.session(key)
        return session["token"] if session else None
    stored = await Store(hass, STORAGE_VERSION,
                         account_storage_key(key)).async_load()
    token = stored.get("token") if isinstance(stored, dict) else None
    return token if isinstance(token, str) and token else None


def _warn_failed(event: str, **fields: Any) -> None:
    """With no lock's logs file to write to: a failed step is one warning."""
    if fields.get("result") == "failed":
        _LOGGER.warning("Cloud Notifications not forgotten: %s %s", fields.get("step"),
                        fields.get("error"))


async def async_forget(
    hass: HomeAssistant, email: str | None, entry_id: str, channel: str | None,
    tokens: Any | None, logs: Callable[..., None] | None, *, key: str | None = None,
) -> None:
    """Forget a lock on its account's device: when the store records its
    channel, one REMOVE, and the record goes whatever the answer; then, with
    no channel recorded any more, the device's registration is deleted and
    the store removed, whatever the answer.

    `tokens` is the lock's token front (it renews once); None signs with the
    account's token as stored, with no renewal and no sign-in. After a refused
    or missing sign-in nothing more is sent. Never raises but
    `CancelledError`."""
    try:
        if key is None:
            if not email:
                return
            key = account_key(email)
        # With no hub, an empty one holds the account's lock, so a join
        # meanwhile waits for the forget and then makes its own hub.
        while True:
            hub = _hub_for(hass, key)
            async with hub.lock:
                if HUBS.get(key) is not hub:
                    continue      # dropped while this forget waited
                try:
                    await _async_forget(hass, hub, key, entry_id, channel,
                                        tokens, logs)
                finally:
                    if not hub.members and HUBS.get(key) is hub:
                        del HUBS[key]
                return
    except Exception as err:  # noqa: BLE001 - a forget never fails the caller
        _LOGGER.warning("Cloud Notifications not forgotten: %s", type(err).__name__)


async def _async_forget(hass: HomeAssistant, hub: FcmHub | None, key: str,
                        entry_id: str, channel: str | None, tokens: Any | None,
                        logs: Callable[..., None] | None) -> None:
    if hub is not None and hub.stored is not None:
        store, stored = hub.store, hub.stored
    else:
        # The hub has not loaded its store yet, or there is no hub.
        store = Store(hass, STORE_VERSION, store_key(key))
        stored = await store.async_load()
        if not isinstance(stored, dict):
            return
    device_id = stored.get("device_id")
    if not isinstance(device_id, str) or not device_id:
        return
    if logs is None and hub is not None and hub.first() is not None:
        logs = hub.first().logs
    write = logs if logs is not None else _warn_failed
    session = _session(hass)
    front = tokens if tokens is not None else _StoredToken(await _stored_token(hass, key))
    ended = False
    channels = list(stored.get("channels") or [])
    if entry_id in channels:
        async def remove() -> Any:
            nonlocal ended
            try:
                return await front.async_call(lambda token: fcm_register.async_channel(
                    session, token, device_id, channel, "REMOVE"))
            except (LoginRejected, NoStoredLogin, CloudTokenExpired):
                # Refused or missing sign-in: nothing more is sent.
                ended = True
                raise

        await fcm_register.async_step(write, "channel_remove", remove)
        channels = [c for c in channels if c != entry_id]
        stored["channels"] = channels
        if channels:
            await store.async_save(dict(stored))
    if channels:
        return
    if not ended:
        await fcm_register.async_step(
            write, "unregister",
            lambda: front.async_call(lambda token: fcm_register.async_unregister(
                session, token, device_id)))
    await store.async_remove()
    if hub is not None:
        hub.stored = {}


async def async_forget_left(
    hass: HomeAssistant, entry_id: str, old_email: str | None, channel: str | None, *,
    token: str | None = None, key: str | None = None,
) -> None:
    """Forget a lock on the account a sign-in moved it from, signed with that
    account's token as stored: no renewal and no sign-in. Never stops the
    sign-in."""
    if not (old_email or key):
        return
    try:
        await async_forget(hass, old_email, entry_id, channel,
                           _StoredToken(token) if token else None,
                           account_logs(hass, old_email), key=key)
    except Exception as err:  # noqa: BLE001 - never stops the sign-in
        _LOGGER.warning("Cloud Notifications not forgotten: %s", type(err).__name__)
