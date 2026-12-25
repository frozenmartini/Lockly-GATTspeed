"""A lock entry's Options, applied to its running link in place (`_LiveOptions`).

Part of a lock entry's setup (`__init__.py`), kept in a file of its own. An
Options save reaches the running link here, with no reload: the door contact's
subscription (and the Paddock told when it changed), the Home Assistant
auto-lock's delay, and the Wi-Fi push and Cloud Notifications joined or left,
with the notification switches' check and its notice. It also starts the lock's
HomeKit read trigger at setup and stops it at unload. Nothing here drops the
link or sends a lock command; the one connection it asks for is the
notification switches' read.

`__init__.py` builds one `_LiveOptions` per lock at setup, and binds again the
names it reads, so `lockly_gattspeed._LiveOptions` is the same class it was.
The logger is the package's, so the Core log reads as before.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import logging
from typing import Any

from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_track_state_change_event

from .const import (
    CONF_APP_NAME,
    CONF_AUTOLOCK_DELAY,
    CONF_DOOR_CONTACT,
    CONF_LOCK_UUID,
    CONF_NAME_SHARED,
    CONF_LOGBOOK,
    CONF_PUSH,
    CONF_WIFI_SET_UP,
    DEFAULT_LOGBOOK,
    DEFAULT_PUSH,
    autolock_seconds,
)
from .account import account_key
from .account_signin import SIGNAL, active_accounts
from . import push_hub
from . import fcm_hub
from .link import LocklyLink
from .logs import Logs
from .paddock import async_check_paddock_doors

# The package's own logger, not one named after this file: the Core log and
# the tests see the same name as before the split (as `link_errors.py` does).
_LOGGER = logging.getLogger(__package__)


def _contact_is_open(state: str | None) -> bool | None:
    """`on` is open for every door-class binary sensor; anything but on/off is
    unknown."""
    if state == "on":
        return True
    if state == "off":
        return False
    return None


def _live_shape(entry: Any) -> dict[str, Any]:
    """The Options the running link applies, from the options alone. The
    runtime keys (`autolock_spot`, `push_heard`, the Report Log's), the retired ones and
    `data` are not in it, so writing them applies nothing (K2)."""
    return {
        CONF_DOOR_CONTACT: entry.options.get(CONF_DOOR_CONTACT) or None,
        CONF_AUTOLOCK_DELAY: autolock_seconds(entry.options.get(CONF_AUTOLOCK_DELAY)),
        CONF_PUSH: bool(entry.options.get(CONF_PUSH, DEFAULT_PUSH)),
        CONF_LOGBOOK: bool(entry.options.get(CONF_LOGBOOK, DEFAULT_LOGBOOK)),
    }


class _LiveOptions:
    """A lock entry's Options, applied to its running link in place (Step K2;
    owner, 2026-10-13: "nothing need setup that need restart").

    Holds what the link was last given (`applied`), the door contact's state
    subscription and the HomeKit trigger's stop, so each can be swapped
    without a reload. One applier per changed key; nothing here drops the
    link or sends a command. The one connection it asks for is the
    notification switches' read (`check_push_switches`, rework #39), when the
    push option is turned on, a sign-in appears, or the lock says it is now
    paired to Apple Home."""

    def __init__(self, hass: HomeAssistant, entry: Any, address: str,
                 link: LocklyLink) -> None:
        self.hass = hass
        self.entry = entry
        self.address = address
        self.link = link
        self.applied = _live_shape(entry)
        self.contact_unsub: Callable[[], None] | None = None
        self.homekit_release: Callable[[], Awaitable[None]] | None = None
        self._homekit_lock = asyncio.Lock()
        self._unloaded = False
        self._push_tokens: Any = None
        self._push_logs: Any = None
        self._push_device_id = ""
        self._push_email: str | None = None
        """The email of the account whose Wi-Fi push session (`push_hub.py`)
        this lock joined, or `None` when it is in none: the one stop
        (`async_stop_push`) leaves that account's, even after the entry's
        email changed."""
        self._fcm_email: str | None = None
        """The email of the account whose Cloud Notifications hub
        (`fcm_hub.py`) this lock joined, or None."""
        self._push_lock = asyncio.Lock()
        self._push_closed = False
        self._managed_account: str | None = None
        self._session_state: str | None = None
        """The account session's state last written to this lock's logs file
        (`AccountSignIns.session_state`): only a change is written."""
        self._push_login = False
        """Whether a Lockly sign-in was stored when `async_updated` last
        looked: a sign-in that newly appears opens the listener's gate."""
        self.link_started = False
        """Setup's `link.async_start()` has returned: the lock's word turning
        paired checks the switches from here on."""
        self._push_switch_tasks: set[asyncio.Task] = set()
        link.set_on_homekit_paired(self._on_homekit_paired)
        link.set_push_switches_hooks(self._push_switches_skip, self._on_push_switches_read)
        link.set_fcm_watch_hooks(self._fcm_watch, self._raise_fcm_notice,
                                 self._clear_fcm_notice)

    # -- The notification switches (rework #39) -----------------------------

    def _push_switches_skip(self) -> str | None:
        """Why no `0xA3` check is wanted now, or None to check. Asked live at
        each check: the push option on, a sign-in stored, and the lock's own
        Wi-Fi known to be set up (a missing field is not)."""
        if self._unloaded:
            return "unloaded"
        if not self._push_option():
            return "push_off"
        tokens = self._push_tokens
        if tokens is None or tokens.email is None:
            return "no_stored_login"
        if self.entry.data.get(CONF_WIFI_SET_UP) is not True:
            return "no_wifi"
        return None

    @callback
    def _on_push_switches_read(self, flags: dict[str, Any], trigger: str) -> None:
        from .push_notice import async_update_push_notice

        if self._unloaded:
            return
        if (why := self._push_switches_skip()) is not None:
            # A check that started while it was wanted and ended after push
            # went off or the sign-in went: the notice those took away stays
            # away (no later check would clear it).
            self.link.logs("push_switches_check", state="skipped", trigger=trigger,
                           reason=why, note="read after the check stopped being wanted")
            return
        async_update_push_notice(self.hass, self.entry, self.link, flags, trigger)

    @callback
    def _delete_push_notice(self, why: str) -> None:
        from .fcm_notice import async_delete_fcm_notice
        from .push_notice import async_delete_push_notice

        async_delete_push_notice(self.hass, self.entry, self.link, why)
        # The missed-notification notice goes with it (rework #66).
        async_delete_fcm_notice(self.hass, self.entry, self.link, why)

    # -- The missed-notification notice (rework #66) ------------------------

    def _fcm_watch(self) -> int | None:
        """The listener's login generation when this lock's Wi-Fi pushes are
        to be counted against its Cloud Notifications pushes, else None: in
        its account's listener with a channel, logged in, and a lock whose
        notifications can be told apart (an app name, not shared by name)."""
        if self._unloaded or self._fcm_email is None:
            return None
        # A sign-in that went leaves the lock in the listener, but the fix
        # could check nothing for it (`fcm_hub._served`).
        email = self._push_tokens.email if self._push_tokens is not None else None
        if email is None or account_key(email) != account_key(self._fcm_email):
            return None
        data = self.entry.data
        if data.get(CONF_NAME_SHARED) is True:
            return None
        app_name = data.get(CONF_APP_NAME)
        if not isinstance(app_name, str) or not app_name:
            return None
        return fcm_hub.listening(self.hass, self._fcm_email, self.entry.entry_id)

    @callback
    def _raise_fcm_notice(self, changes: int) -> None:
        from .fcm_notice import async_raise_fcm_notice

        if not self._unloaded:
            async_raise_fcm_notice(self.hass, self.entry, self.link, changes)

    @callback
    def _clear_fcm_notice(self) -> None:
        from .fcm_notice import async_clear_fcm_notice

        if not self._unloaded:
            async_clear_fcm_notice(self.hass, self.entry, self.link)

    @callback
    def check_push_switches(self, trigger: str) -> None:
        """One check as its own background task (`options`, `sign_in`,
        `paired`): never awaited in the update listener or a callback."""
        if self._unloaded:
            return
        if any(not task.done() for task in self._push_switch_tasks):
            # One save can turn push on and store a sign-in together: one
            # check covers both.
            self.link.logs("push_switches_check", state="skipped", trigger=trigger,
                           reason="already_queued")
            return
        # Not started eagerly: from the `paired` hook this runs inside the
        # HomeKit trigger's `observe`, and none of the check (its work scope,
        # the operation lock, a frame) may start before that copy's own
        # handling has finished, as the untick task it replaced was.
        task = self.hass.async_create_background_task(
            self.link.async_check_push_switches(trigger),
            f"lockly_gattspeed push switches {self.address}", eager_start=False)
        self._push_switch_tasks.add(task)
        task.add_done_callback(self._push_switch_tasks.discard)

    @callback
    def _on_homekit_paired(self) -> None:
        """The lock's word turned paired, heard by the trigger after setup:
        the HomeKit push switch now counts (D24, as a check: "Only notify
        them")."""
        if self._unloaded or not self.link_started:
            return
        self.check_push_switches("paired")

    async def async_unload_push_switches(self) -> None:
        """At unload: no check starts or runs on, and the notice goes."""
        self._unloaded = True
        tasks = list(self._push_switch_tasks)
        for task in tasks:
            task.cancel()
        for task in tasks:
            try:
                await task
            except asyncio.CancelledError:
                current = asyncio.current_task()
                if current is not None and current.cancelling():
                    raise
            except Exception:  # noqa: BLE001 - the check never raises; unload goes on
                pass
        self._delete_push_notice("unload")

    @callback
    def subscribe_contact(self, contact: str | None) -> None:
        """Listen to `contact`'s transitions, and to no other contact."""
        self.unsubscribe_contact()
        if contact:
            self.contact_unsub = async_track_state_change_event(
                self.hass, [contact], _door_contact_listener(self.link))

    @callback
    def unsubscribe_contact(self) -> None:
        unsub, self.contact_unsub = self.contact_unsub, None
        if unsub is not None:
            unsub()

    def attach_push(self, tokens: Any, logs: Any, device_id: str) -> None:
        """What the Wi-Fi push listener is built from: the entry's token cache,
        its link logs front and the lock's device id (never logged). Setup
        calls this once, before the first start."""
        self._push_tokens = tokens
        self._push_logs = logs
        self._push_device_id = device_id
        self._push_login = tokens.email is not None
        if (manager := active_accounts(self.hass)) is not None:
            self._managed_account = manager.key_for(self.entry)
        self.entry.async_on_unload(async_dispatcher_connect(
            self.hass, SIGNAL, self._account_changed,
        ))

    @callback
    def _account_changed(self, key: str) -> None:
        manager = active_accounts(self.hass)
        if self._push_closed or manager is None:
            return
        current = manager.key_for(self.entry)
        previous = self._managed_account
        if key not in (current, previous):
            return
        if previous is not None and previous != current:
            manager.demand(previous, self.entry.entry_id, False)
        self._managed_account = current
        self._note_account_session()
        self.hass.async_create_task(self._async_account_changed(), "update Lockly cloud sign-in")

    async def _async_account_changed(self) -> None:
        if self._push_closed:
            return
        await self._async_push_login_appeared()
        await self.async_start_push()

    @callback
    def _note_account_session(self) -> None:
        """Write `account_session` when the account's session is newly kept
        for the push past its `exp`, or a kept one goes (rework #113). No
        token and no email."""
        manager = active_accounts(self.hass)
        key = self._managed_account
        logs = self._push_logs
        if manager is None or key is None or logs is None:
            return
        state = manager.session_state(key)
        previous, self._session_state = self._session_state, state
        if state == previous:
            return
        if state == "kept_for_push":
            logs("account_session", state="kept_for_push")
        elif previous == "kept_for_push" and state is None:
            logs("account_session", state="ended", why=manager.ended_reason(key))

    def _account_demand(self, wanted: bool) -> None:
        manager = active_accounts(self.hass)
        if manager is not None and (key := manager.key_for(self.entry)):
            manager.demand(key, self.entry.entry_id, wanted)

    def _push_option(self) -> bool:
        return bool(self.entry.options.get(CONF_PUSH, DEFAULT_PUSH))

    async def async_start_push(self) -> None:
        """Join the account's Wi-Fi push session (`push_hub.py`) if the
        option is on, a Lockly sign-in is stored and the lock's own Wi-Fi is
        known to be set up (`wifi_set_up`); otherwise say why not, once, and
        join nothing. The session starts with the first lock of the
        account to join, or with a join that finds it ended.

        A session already running with this lock in it is left alone, and so
        is everything after unload. The notification switches are checked by
        the link, not here (`_push_switches_skip`, rework #39). The token
        cache is not asked for a token here; the session asks it."""
        logs, tokens = self._push_logs, self._push_tokens
        if logs is None or tokens is None:
            return
        async with self._push_lock:
            if self._push_closed:
                return
            self._account_demand(self._push_option()
                                 and self.entry.data.get(CONF_WIFI_SET_UP) is True)
            if push_hub.is_running(self.hass, self._push_email, self._push_device_id):
                return
            if not self._push_option():
                self.link.set_push_wanted(False)
                logs("cloud_push", enabled=False, reason="option_off")
                return
            email = tokens.email
            if email is None:
                self.link.set_push_wanted(False)
                logs("cloud_push", enabled=False, reason="no_stored_login")
                return
            if self.entry.data.get(CONF_WIFI_SET_UP) is not True:
                self.link.set_push_wanted(False)
                logs("cloud_push", enabled=False, reason="no_wifi")
                return
            logs("cloud_push", enabled=True,
                 note="listen-only; the account's own reports")
            if (self._push_email is not None
                    and account_key(self._push_email) != account_key(email)):
                # In another account's session still (an email that changed):
                # out of that one first.
                await self._async_stop_push_locked()
            self._push_email = email
            running = await push_hub.async_join(
                self.hass, email, self._push_device_id, self.link.apply_push, logs, tokens)
            # Push counts for the Logbook once a report is heard (rework #12),
            # and only while the session is running: one that could not start
            # gives no Logbook on push.
            self.link.set_push_wanted(running)
            # A session kept for the push at load is first written here.
            self._note_account_session()
            # Cloud Notifications (rework #49), behind the same gate. An
            # optional ear never fails the lock.
            self._fcm_email = email
            try:
                await fcm_hub.async_join(
                    self.hass, email, self._push_device_id, self.entry.entry_id,
                    self.entry.data.get(CONF_LOCK_UUID), self.link.apply_fcm, logs, tokens)
            except Exception as err:  # noqa: BLE001 - an optional ear never fails the lock
                _LOGGER.warning("Cloud Notifications not joined: %s", type(err).__name__)

    async def async_stop_push(self) -> None:
        """Leave the account's Wi-Fi push session. With the last lock of the
        account out, the session stops and its task is waited for -- once,
        and the task even when the stop raised (`push_hub.async_leave`).
        Idempotent; in no session is a no-op."""
        async with self._push_lock:
            await self._async_stop_push_locked()

    async def _async_stop_push_locked(self) -> None:
        email, self._push_email = self._push_email, None
        fcm_email, self._fcm_email = self._fcm_email, None
        if email is not None:
            await push_hub.async_leave(self.hass, email, self._push_device_id)
        if fcm_email is not None:
            # Out of the listener: its notice goes too (rework #66).
            from .fcm_notice import async_delete_fcm_notice

            async_delete_fcm_notice(self.hass, self.entry, self.link, "left")
            try:
                await fcm_hub.async_leave(self.hass, fcm_email, self._push_device_id)
            except Exception as err:  # noqa: BLE001 - an optional ear never fails the lock
                _LOGGER.warning("Cloud Notifications not left: %s", type(err).__name__)

    async def async_unload_push(self) -> None:
        """The entry's one unload callback for the listener: stop whichever
        is running, and let no later *Wi-Fi push* change start another."""
        async with self._push_lock:
            self._push_closed = True
            self._account_demand(False)
            await self._async_stop_push_locked()

    async def _async_push_login_appeared(self) -> None:
        """A Lockly sign-in stored after setup -- a names sync on the Logbook page,
        or another lock's sign-in shared across the account -- opens the
        listener's gate (option on, sign-in stored), so it starts in place,
        with no reload, and the notification switches are checked (rework
        #39, trigger `sign_in`). Only a sign-in that newly appears does this:
        a listener that ended for good (a refused login) is never restarted
        by an ordinary save (Step W2 review, 2026-10-17). A sign-in that goes
        takes the notice with it."""
        tokens = self._push_tokens
        if tokens is None:
            return
        stored = tokens.email is not None
        appeared = stored and not self._push_login
        gone = self._push_login and not stored
        self._push_login = stored
        joined = self._push_email
        if (stored and joined is not None
                and account_key(joined) != account_key(tokens.email)):
            # A sign-in to another account: out of the old account's session
            # and into the new one's (LC-13).
            async with self._push_lock:
                await self._async_stop_push_locked()
            await self.async_start_push()
        if appeared:
            await self.async_start_push()
            if self._push_option():
                self.check_push_switches("sign_in")
        elif gone:
            if active_accounts(self.hass) is not None:
                await self.async_stop_push()
                self.link.set_push_wanted(False)
            self._delete_push_notice("sign_in_gone")

    async def _async_apply_push(self) -> None:
        """*Wi-Fi push* switched: on starts the listener (same gate as at
        setup) and checks the notification switches (rework #39, trigger
        `options`: a connection for one `0xA3` read); off stops it and takes
        the notice away. No reload."""
        if self._push_option():
            await self.async_start_push()
            self.check_push_switches("options")
        else:
            self._account_demand(False)
            # Taken before the stop clears it: the account the lock is
            # forgotten on (rework #49).
            email = self._fcm_email or (self._push_tokens.email
                                        if self._push_tokens is not None else None)
            key = self._managed_account if email is None else None
            await self.async_stop_push()
            self.link.set_push_wanted(False)  # the Logbook follows (#12)
            self._delete_push_notice("push_off")
            if self._push_logs is not None:
                self._push_logs("cloud_push", enabled=False, reason="option_off")
            if key or (email and self._push_tokens is not None):
                await fcm_hub.async_forget(
                    self.hass, email, self.entry.entry_id,
                    self.entry.data.get(CONF_LOCK_UUID), self._push_tokens, self._push_logs,
                    **({"key": key} if key else {}))

    async def async_unload_homekit(self) -> None:
        """At unload: stop the trigger, and let no listener still running
        start it again."""
        self._unloaded = True
        async with self._homekit_lock:
            await self.async_stop_homekit()

    async def async_stop_homekit(self) -> None:
        """Stop the HomeKit trigger if it runs, and close its front."""
        release, self.homekit_release = self.homekit_release, None
        if release is not None:
            await release()

    async def async_start_homekit(self) -> None:
        """Setup's start, once the lock is up: the trigger on every HomeKit
        model (no option since rework #39)."""
        async with self._homekit_lock:
            if self._unloaded:
                return
            self.homekit_release = await _async_start_trigger(
                self.hass, self.entry, self.address, self.link)

    async def async_updated(self, _hass: HomeAssistant, entry: Any) -> None:
        """The entry's update listener: apply what changed, nothing else."""
        await self._async_push_login_appeared()
        now = _live_shape(entry)
        changed = [key for key, value in now.items() if value != self.applied.get(key)]
        if not changed:
            return
        self.applied = now
        self.link.logs("options_applied", keys=changed)
        if CONF_LOGBOOK in changed:
            # First, as at setup: the contact's and the push's own
            # eligibility calls below must see the switch as it now is.
            self.link.logbook_on = now[CONF_LOGBOOK]
        if CONF_DOOR_CONTACT in changed:
            self._apply_door_contact(now[CONF_DOOR_CONTACT])
        if CONF_DOOR_CONTACT in changed or CONF_AUTOLOCK_DELAY in changed:
            # Inert without a contact, as at setup; None cancels anything armed.
            self.link.set_autolock_delay(
                now[CONF_AUTOLOCK_DELAY] if now[CONF_DOOR_CONTACT] else None)
        if CONF_PUSH in changed:
            await self._async_apply_push()
        if CONF_LOGBOOK in changed:
            # The Logbook switch (rework #108): the sensor's availability and
            # the rows follow `logbook_eligible`; the event is left alone.
            self.link.eligibility.changed()

    @callback
    def _apply_door_contact(self, contact: str | None) -> None:
        """Listen to the new contact, seed the door from it, and tell the
        Paddock (its door check reloads it when its doors changed)."""
        self.subscribe_contact(contact)
        current = self.hass.states.get(contact) if contact else None
        self.link.change_door_contact(
            contact, _contact_is_open(current.state if current else None))
        async_check_paddock_doors(self.hass, self.link.logs)


def _door_contact_listener(link: LocklyLink):
    """Turn the contact's state-change events into `link.async_contact_changed`.

    Only real transitions count: `on`/`off` becoming the other, or the contact
    going unknown/unavailable (reported, no read). Attribute-only changes and
    restarts that re-publish the same state read nothing.
    """

    @callback
    def _changed(event: Event[EventStateChangedData]) -> None:
        new = event.data.get("new_state")
        old = event.data.get("old_state")
        new_state = new.state if new is not None else None
        old_state = old.state if old is not None else None
        if new_state == old_state:
            return
        link.async_contact_changed(_contact_is_open(new_state))

    return _changed


async def _async_start_trigger(hass: HomeAssistant, entry: Any,
                               address: str, link: LocklyLink,
                               ) -> Callable[[], Awaitable[None]] | None:
    """Start this lock's HomeKit read trigger (owner, 2026-09-29).

    On for every HomeKit model, with no option (rework #39), on every
    install, with or without the development overlay. Its own developer logs
    file -- every change, fire and result -- is the developer sink's to write,
    only where the install marker carries `homekit_trigger: on`; elsewhere it
    runs and writes no developer file. Never raises: the link is already up.

    Returns what stops it again (kept by `_LiveOptions`, which runs it at
    unload), or None when it did not start.
    """
    from . import homekit_trigger

    caps = link.caps
    if caps is None or not caps.supports_homekit:
        link.forget_homekit_paired()
        # Only models the app itself lists as HomeKit (`isSupportHomeKit`);
        # any other lock never advertises a HomeKit state.
        link.logs("homekit_trigger_skipped",
                  reason="model unknown" if caps is None else "no HomeKit",
                  model=None if caps is None else caps.model)
        return None
    # Its file is written only where the marker says `homekit_trigger: on`:
    # the developer sink's rule for the `hktrigger` journal.
    hkt_logs = Logs(hass, kind=f"hktrigger-{address.replace(':', '')}",
                    journal="hktrigger", address=address)
    try:
        stop = await homekit_trigger.async_start(hass, hkt_logs, address, link)
    except Exception as err:  # noqa: BLE001 - a trigger must never fail the lock
        link.forget_homekit_paired()
        hkt_logs("hkt_failed", error=type(err).__name__)
        await hkt_logs.async_close(outcome="failed to start")
        return None

    async def _release() -> None:
        """Stop the trigger, then close its front -- the front even when the
        stop raised (every cancel was tried all the same)."""
        outcome = "stop failed"
        try:
            stop()
            outcome = "stopped"
        except Exception as err:  # noqa: BLE001 - the front still closes, the unload goes on
            _LOGGER.warning("HomeKit read trigger stop failed: %s", type(err).__name__)
        finally:
            await hkt_logs.async_close(outcome=outcome)

    return _release
