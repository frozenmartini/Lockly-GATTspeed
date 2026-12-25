"""One Wi-Fi push session per Lockly account, shared by the account's locks.

The vendor's broker sends every session on an account all of that account's
reports. So one session is enough for every lock of the account: this module
holds it, decodes each report once, and hands each lock only its own `lock`
states (owner, 2026-11-23: one MQTT session per account, not one per lock).

**It sends nothing the listener does not already send.** The session is the
listen-only `cloud_push.CloudPushListener`, unchanged in what it may write:
CONNECT, PUBACK, PINGREQ and DISCONNECT, no PUBLISH and no SUBSCRIBE. This
module adds no packet, no request and no frame for any lock.

**It never sees a password or a hash.** The session takes its sign-in through
a lock's token front (`token_cache.py`): that of the first lock, in the order
they joined, that still has a stored sign-in on the account, asked at each use.

A lock joins when its *Wi-Fi push* option is on and its account has an email
the push may use -- a stored sign-in, or, with Remember off, the session kept
past its expiry for the push (rework #113) -- (the lock's own `_LiveOptions`
decides that, as before) and leaves when it would have stopped its own
listener. The session starts with the first lock to join
(or a join that finds the session ended) and stops when the last one leaves.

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
from typing import Any

from homeassistant.core import HomeAssistant

from .account import account_key
from .cloud_push import (
    CloudPushListener,
    broker_config,
    describe_other,
    lock_states,
    redacted,
)

_LOGGER = logging.getLogger(__package__)
"""The integration's own logger, as when the stop sequence lived in
`__init__.py`: its warnings read the same."""

TASK_PREFIX = "lockly_gattspeed push"
"""The session's task is named `<TASK_PREFIX> <account key>`: the opaque key,
never the email."""

_NO_MEMBER = frozenset({"push_other", "push_unparsed"})
"""The listener's records about a message it could not give to any lock: they
go once, to the lock that joined first. Every other record the listener writes
is about the session itself and goes to every lock."""


@dataclass
class Member:
    """One lock in the session: what its reports are handed to."""

    on_lock: Callable[..., None]
    """Called `on_lock(locked, event_code, stamp_ms=..., arrived=...)`."""
    logs: Callable[..., None]
    tokens: Any


class PushHub:
    """One account's session: one listener, one task, the locks it serves."""

    def __init__(self, hass: HomeAssistant, key: str) -> None:
        self.hass = hass
        self.key = key
        self.lock = asyncio.Lock()
        """Covers join, leave, start and stop."""
        self.members: dict[str, Member] = {}
        """By device id, lower case; in the order they joined."""
        self.listener: CloudPushListener | None = None
        self.task: asyncio.Task | None = None
        """Set together and cleared together, with no await between the
        task's creation and its being recorded here."""
        self.tokens = _HubTokens(self)

    # -- what the listener is given ------------------------------------------

    def first(self) -> Member | None:
        return next(iter(self.members.values()), None)

    def log(self, event: str, **fields: Any) -> None:
        """The listener's logs writer: a record about the session goes to
        every lock's logs file; one about a message no lock was named in, to
        the first lock's only."""
        if event in _NO_MEMBER:
            first = self.first()
            if first is not None:
                first.logs(event, **fields)
            return
        for member in list(self.members.values()):
            member.logs(event, **fields)

    def route(self, doc: Any, payload_bytes: int) -> int:
        """One report, decoded once: each lock it names gets `push_raw` in its
        own logs file (every other lock's id masked) and its own `lock`
        states; one it names no lock of is written once, to the first lock.
        Each lock's share runs in its own `try` (its logs writer, the masking,
        the decoding and its handler): one raising costs neither the session
        nor another lock its report. Returns the states handed."""
        members = list(self.members.items())
        ids = [device_id for device_id, _ in members]
        handed = 0
        named = False
        arrived = datetime.now(timezone.utc)
        for device_id, member in members:
            try:
                shape = describe_other(doc, device_id)
                if not shape.get("for_this_lock"):
                    continue
                named = True
                handed += self._route_one(doc, payload_bytes, device_id, member,
                                          ids, shape, arrived)
            except Exception as err:  # noqa: BLE001 - one lock must not cost the others
                _LOGGER.warning("Wi-Fi push report not applied: %s", type(err).__name__)
        if not named and members:
            device_id, member = members[0]
            try:
                others = ids[1:]
                member.logs("push_raw", payload_bytes=payload_bytes,
                            doc=redacted(doc, device_id, also=others))
                member.logs("push_other", topic_kind="user", payload_bytes=payload_bytes,
                            **describe_other(doc, device_id))
            except Exception as err:  # noqa: BLE001 - a record never costs the session
                _LOGGER.warning("Wi-Fi push report not written: %s", type(err).__name__)
        return handed

    @staticmethod
    def _route_one(doc: Any, payload_bytes: int, device_id: str, member: Member,
                   ids: list[str], shape: dict[str, Any], arrived: datetime) -> int:
        """One named lock's share of a report: its `push_raw`, then its `lock`
        states to its handler, or `push_other` when it has none. Returns the
        states handed. A handler that raises costs only its own state."""
        others = [other for other in ids if other != device_id]
        member.logs("push_raw", payload_bytes=payload_bytes,
                    doc=redacted(doc, device_id, also=others))
        states = lock_states(doc, device_id)
        handed = 0
        for locked, event_code, stamp_ms in states:
            handed += 1
            try:
                member.on_lock(locked, event_code, stamp_ms=stamp_ms, arrived=arrived)
            except Exception as err:  # noqa: BLE001 - one lock must not cost the others
                _LOGGER.warning("Wi-Fi push report not applied: %s", type(err).__name__)
        if not states:
            member.logs("push_other", topic_kind="user", payload_bytes=payload_bytes,
                        **shape)
        return handed

    def say(self, state: str) -> None:
        """`push_hub` to every lock: the count only."""
        for member in list(self.members.values()):
            member.logs("push_hub", state=state, locks=len(self.members))

    # -- start and stop (under `self.lock`) ----------------------------------

    def running(self) -> bool:
        task = self.task
        return task is not None and not task.done()

    def _start_locked(self, hass: HomeAssistant) -> bool:
        """Start the session. False, with a warning, if it could not be."""
        self.listener = self.task = None
        try:
            listener = CloudPushListener(broker_config(), self.tokens, self.route,
                                         self.log)
            run = listener.async_run()
            try:
                # No await from the task's creation to its being recorded.
                task = hass.async_create_background_task(
                    run, f"{TASK_PREFIX} {self.key}")
                self.listener, self.task = listener, task
            except BaseException:
                # Never handed to a task: closed here, or it would be a
                # coroutine garbage-collected unawaited.
                if inspect.getcoroutinestate(run) == inspect.CORO_CREATED:
                    run.close()
                try:
                    listener.stop()
                except Exception:  # noqa: BLE001 - the original error is the one raised
                    pass
                raise
        except Exception as err:  # noqa: BLE001 - an optional ear never fails the lock
            # A cancellation is not an `Exception` and goes on up.
            _LOGGER.warning("Wi-Fi push listener not started: %s", type(err).__name__)
            return False
        return True

    async def _stop_locked(self) -> None:
        """Stop the listener and wait for its task to end -- once, and the
        task even when the stop raised. Nothing running is a no-op. A stop
        that raises, or a task that ended with an error of its own, is said
        in one warning naming the exception's class only."""
        listener, task = self.listener, self.task
        self.listener = self.task = None
        if task is None:
            return
        try:
            listener.stop()
        except Exception as err:  # noqa: BLE001 - the task still goes
            _LOGGER.warning("Wi-Fi push listener stop failed: %s", type(err).__name__)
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
            _LOGGER.warning("Wi-Fi push listener ended with: %s", type(err).__name__)


class _HubTokens:
    """The session's token: one lock's token front, picked again at each use
    (`_front`), so the next lock's once the first has left or lost its
    sign-in. Its records go to that lock's logs file."""

    def __init__(self, hub: PushHub) -> None:
        self._hub = hub

    def _front(self) -> Any:
        """The token front of the first lock, in the order they joined, that
        still has a stored sign-in on this session's account; with none, the
        first lock's (whose missing sign-in the session then says); with no
        lock, None. So a lock that lost its sign-in never holds the session
        from the others, and a lock signed in to another account since it
        joined (it leaves at its reload) does not lend this session that
        account's token (review r50-fix #9)."""
        members = list(self._hub.members.values())
        for member in members:
            email = member.tokens.email
            if email and account_key(email) == self._hub.key:
                return member.tokens
        return members[0].tokens if members else None

    @property
    def email(self) -> str | None:
        front = self._front()
        return front.email if front is not None else None

    @property
    def expires_at(self) -> float | None:
        front = self._front()
        return front.expires_at if front is not None else None

    async def async_token(self) -> str:
        # The push may use a token kept past its `exp` (rework #113).
        return await self._front().async_push_token()

    async def async_renew(self, refused: str, why: str) -> str:
        return await self._front().async_renew(refused, why)


HUBS: dict[str, PushHub] = {}
"""Each account's session, by `account.account_key`, while a lock is in it."""


def _hub_for(hass: HomeAssistant, key: str) -> PushHub:
    """The account's hub, made and put into `HUBS` with no await between the
    lookup and the insert. A hub left by another Home Assistant instance (one
    process has one; tests make many) is not this one's."""
    hub = HUBS.get(key)
    if hub is None or hub.hass is not hass:
        hub = HUBS[key] = PushHub(hass, key)
    return hub


def hub_of(hass: HomeAssistant, email: str | None, device_id: str) -> PushHub | None:
    """The hub this lock is a member of, or None."""
    if not email:
        return None
    hub = HUBS.get(account_key(email))
    if hub is None or hub.hass is not hass or device_id.lower() not in hub.members:
        return None
    return hub


def is_running(hass: HomeAssistant, email: str | None, device_id: str) -> bool:
    """Whether this lock is in a session whose task is still running."""
    hub = hub_of(hass, email, device_id)
    return hub is not None and hub.running()


async def async_join(hass: HomeAssistant, email: str, device_id: str,
                     on_lock: Callable[..., None], logs: Callable[..., None],
                     tokens: Any) -> bool:
    """Add a lock to its account's session; start the session when none is
    running (none yet, or one that ended). The gate (option on, a sign-in
    stored) is the caller's. Returns whether the session is running
    afterwards: False when it had to start and could not (the lock stays a
    member, so a later join or the next lock's tries again). `on_lock` is
    called `on_lock(locked, event_code, stamp_ms=..., arrived=...)`."""
    key = account_key(email)
    device_id = device_id.lower()
    while True:
        hub = _hub_for(hass, key)
        async with hub.lock:
            if HUBS.get(key) is not hub:
                continue          # the last lock left while this one waited
            new = device_id not in hub.members
            hub.members[device_id] = Member(on_lock, logs, tokens)
            if not hub.running():
                started = hub._start_locked(hass)
                if started:
                    hub.say("started")
                return started
            if new:
                hub.say("joined")
            return True


async def async_leave(hass: HomeAssistant, email: str, device_id: str) -> None:
    """Take a lock out of its account's session; with the last one out, stop
    the session, wait for its task and drop the hub from `HUBS`."""
    key = account_key(email)
    device_id = device_id.lower()
    hub = HUBS.get(key)
    if hub is None or hub.hass is not hass:
        return
    async with hub.lock:
        if HUBS.get(key) is not hub or device_id not in hub.members:
            return
        if len(hub.members) == 1:
            hub.members[device_id].logs("push_hub", state="stopped", locks=0)
            try:
                await hub._stop_locked()
            finally:
                hub.members.clear()
                if HUBS.get(key) is hub:
                    del HUBS[key]
            return
        member = hub.members.pop(device_id)
        member.logs("push_hub", state="left", locks=len(hub.members))
        hub.say("left")
