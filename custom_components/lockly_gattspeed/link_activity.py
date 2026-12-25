"""The lock's access log: when to read it, the records, who did what.

The lock keeps a log of what happened to it (`0x94`, and on the older models
the one-shot `0x04`/`0x78`). This file decides when to read it, turns a page
of it into records, and keeps the cursor. Which records are our own
commands', and who sent each, is `link_ours.py`'s. What is done with the
records (the list of recent ones, the listeners told, which fire an
automation event) is the console's (`link_console._take_records`). It is one part of
`LocklyLink`, which takes it in as a base class; the connection object is in
`link.py`, the motor in `link_motor.py` and the radios in `link_radios.py`.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Any

from homeassistant.core import CALLBACK_TYPE, callback

from . import clock
from .activity import ActivityCursor, ActivityRecord, UserNames, bolt_locked, person_for
from .const import ANCHOR_TOLERANCE_S, LOG_QUICK_TIMEOUT_S
from .link_apple_home import EARLY_READ_S
from .link_errors import _LOGGER, READ_FAILURES, NotConnected, UnsupportedModel
from .link_manager import AUTOLOCK_RELEASE, NO_TAIL, RELEASE_READS
from .read_policy import next_gap
from .proto import frames, parse_access_log_page, parse_sync_log


CONNECTING_READS: tuple[str, ...] = ("door_closed", "homekit", "burst", "advert", "name",
                                     "unread_push")
"""Reads that bring the link up for themselves when it is released on purpose:
a door close's (owner, 2026-09-24: "always"; an opening's read connects in
`_async_log_until_answered`), the lock's Apple Home
broadcast's (`homekit_trigger`, owner 2026-09-29), the advert's read: the
04 that reads a record the lock's advert showed skipped or could not be taken
live (Step C, owner 2026-11-21: "Missing/skipped then 04 to read"), and the
two reads for a push's row (owner, 2026-12-05; rulebook § 2, *Two reads may
connect for themselves*): the read for a waiting name (`name`,
`read_for_name`: a method that names a person, 0.5 s after only one of the
Wi-Fi push and Lockly's notification has come; it keeps the usual 60 s
window) and the 6-minute read (`unread_push`: a push whose record no read
has brought in 6 minutes; it lets go at its end). Every other read stays
skipped while released: a push's row is otherwise read on a link that is up
(owner 2026-11-27: "Cold connect just to read should not be allowed", which
still stands before the 6 minutes), by the window's end read (`window_end`)."""


class ActivityMixin:
    """The access log: when to read it, the records, who did what.

    **It only reads: nothing here sends a motor command.** Its `frames.build`
    calls are the log reads (`0x94`, the one-shot `0x04`/`0x78`); the `0xA3`
    notification switches are `link_push_switches.py`'s. The structural test
    that no file calls a builder directly covers this one too.

    Safety-adjacent: `_reschedule_log_read` and `_last_page_types` are
    entangled with the motor and its confirm, which write and read the same
    state. Change them only with that in mind. Which of a page's records are
    our own commands' is `link_ours.py`'s (`_match_our_records`).

    State it owns: `_cursor`, `_user_names`, `_credential_names`,
    `activity` (the console appends to
    it, fills and trims it: `link_console.py`), `backlog`,
    `last_log_read`, `_log_read_pending`, `_log_read_trigger`, `_log_retry_trigger`,
    `_log_retry_timer` (`async_stop` also writes it), `_last_page_types` (the
    motor reads it),
    `_read_began_at_flip` (Apple Home reads it), `_log_read_deferred`,
    `_log_read_deferred_skipped`, `_log_read_deferred_n` (the confirm also writes them),
    `_bolt_read_utc` (`_set_bolt` and `_async_read_status` also write it),
    `_started_at` and `_activity_listeners`. `_init_activity()` (one call in
    `LocklyLink.__init__`) makes `_user_names`, `_credential_names`,
    `backlog`, `_started_at` and Step N2's `_row_namer`, `_row_names` and
    `row_hold`; the rest are made in `LocklyLink.__init__`. A release read's
    end also clears the manager's `_release_after_read` and `_window_owed`
    (`link_manager.py`).

    State it reads and other parts write: `_ack_times` (`link_ours.py`); the
    motor's `_effective_command_at` and `_last_command_at`; `_advert_lock_utc`
    (`_set_bolt`'s, read by `bolt_unconfirmed`); Apple Home's `_flips` and
    `_optimistic_at`; the door's `_last_door_event`;
    `_buf`, `caps`, `status`, `_status_this_connection`,
    `connected`, `_operation_lock`, `_creds` (read, never logged), `raw_log`,
    `_stopping`, `_loop` and `name`; Step N2's `_row_namer`, `_row_names` and
    `row_hold` (set in `_init_activity()`); the burst gate's
    `_bursts_unpaired` and `_burst_read_owed` (`link_burst.py`: a page ends
    the bursts' need, a read refused behind the burst's makes it owed); and
    `hass`, `address` and `logs`, which every part uses.

    Host methods it calls: `_set_bolt` and `_fire` (`link.py`); `_exchange`
    and `_classify` (`link_wire.py`); `_async_read_status` (`link_status.py`);
    the `_confirming` property (`link_confirm.py`); `_may_connect_to_read`,
    `_async_connect_to_read`, `_begin_work`, `_end_work`,
    `_unread_push_waited_s` and `_window_end_read_due` (the manager's,
    `link_manager.py`); `_settle_optimistic` (Apple Home's,
    `link_apple_home.py`); `_autolock_unlocked_by_records` (the
    auto-lock's, `link_autolock.py`); `_autolock_read_gave_up` with
    `_autolock_burst_read_failed` (`link_autolock_reasons.py`);
    `_take_records` (the console's, `link_console.py`); `_match_our_records`
    and `_note_waiting` (`link_ours.py`); `_burst_read_due` and
    `_burst_cut_since` (the burst gate's, `link_burst.py`);
    `_advert_check_page`, `_advert_page_taken` and
    `_advert_lock_outlives_page` (`link_advert.py`); and `_jam_holds_records`
    (`link_jam.py`).
    """

    def _init_activity(self) -> None:
        """The state this part owns (one call in `LocklyLink.__init__`)."""
        self._user_names: UserNames | None = None
        self._credential_names: Any = None
        """The lock's `CredentialNames` (rework #51), set at setup."""
        self._name_edits: Any = None
        """The names the user typed on the Logbook page (`NameEdits`, rework
        #108), set at setup."""
        self.logbook_on = True
        """The lock's *Logbook* switch (`CONF_LOGBOOK`, rework #108), read at
        setup and applied live (`_LiveOptions`); `logbook_eligibility` asks it."""
        self.backlog: list[dict] = []
        """Records before the first cursor, lock-local, for diagnostics only."""
        self._started_at = datetime.now(timezone.utc)
        """Lower bound for "written since we have been watching" (`_frame_for`)."""
        self._row_namer: Any = None
        """Step N2: the Paddock's namer for thumbturn and touchscreen-lock
        rows (`set_row_namer`); `None` when no Paddock follows this lock."""
        self._row_names: dict[int | str, str] | None = None
        """event_id -> the name the namer gave that row, written by the held
        rows (`row_hold.RowHold`) and read by the entities (`row_name`); a
        row with no record number (written from a push) is kept under its key."""
        self.row_hold: Any = None
        """The lock's `row_hold.RowHold`, set at setup. Nothing here reads,
        sends or schedules anything on the lock."""

    def set_row_namer(self, namer: Any) -> None:
        """The Paddock hands its namer for this lock's rows (`None` takes it
        back). The link family never imports the Paddock: the namer is a
        callable, asked per record by the held rows."""
        if namer is not None and self._row_namer is not None and self._row_namer is not namer:
            self.logs("row_namer_replaced")
        self._row_namer = namer
        if self.row_hold is not None:
            self.row_hold.namer_changed()

    def row_name(self, event_id: int | None) -> str | None:
        """The name given to this record's row from the phone the door's Sidecar
        heard, if any."""
        return (self._row_names or {}).get(event_id)

    def set_activity_cursor(self, cursor: ActivityCursor) -> None:
        self._cursor = cursor

    def set_user_names(self, names: UserNames) -> None:
        self._user_names = names

    @property
    def user_names(self) -> dict[int, str]:
        """user id -> name, for whoever is putting words on a record."""
        return self._user_names.names if self._user_names else {}

    def set_credential_names(self, store: Any) -> None:
        self._credential_names = store

    @property
    def credential_names(self) -> Any:
        """The lock's `CredentialNames` for whoever is putting words on a
        record, **only** on a lock that names by credential
        (`Capabilities.names_by_credential`, rework #51); else None, so the
        people table names every slot as before. The one place that decides:
        callers pass it on."""
        caps = self.caps
        if caps is None or not caps.names_by_credential:
            return None
        return self._credential_names

    @property
    def credential_names_store(self) -> Any:
        """The persisted store itself, for whoever is *writing* the labels."""
        return self._credential_names

    def set_name_edits(self, edits: Any) -> None:
        self._name_edits = edits

    @property
    def name_edits(self) -> Any:
        """The names the user typed on the Logbook page (`NameEdits`), or None."""
        return self._name_edits

    def former_names(self, slot: str | None) -> list[str]:
        """The names a slot (`activity.slot_key`: `pin_3`, `person_2`) showed
        before, less every name a person or slot on any loaded lock shows now:
        a newer owner of a name wins (rework #108, owner 2026-12-13). What an
        automation's saved *Who* and a phone's list still match."""
        from .activity import parse_slot
        from .name_rename import shown_names

        found = parse_slot(slot)
        if found is None or self._name_edits is None:
            return []
        former = self._name_edits.former(*found)
        if not former:
            return []
        shown = shown_names(self.hass)
        return [name for name in former if name not in shown]

    def person_or_phone(self, phone: str | None) -> str | None:
        """Who an Auto Unlock row names for a Paddock phone (owner, 2026-11-12):
        the lock's stored user the phone's name holds ("Dana's iPhone" ->
        "Dana"), the same match as a heard thumbturn row
        (`activity.person_for`); with no match, the phone's own name."""
        person = person_for(phone, self.user_names)
        return person[0] if person else phone

    @property
    def user_names_store(self) -> UserNames | None:
        """The persisted store itself, for whoever is *writing* a name."""
        return self._user_names

    @callback
    def notify_listeners(self) -> None:
        """Tell the entities to re-read. Public because a name set by service
        changes what they display with nothing on the radio to notice."""
        self._fire()

    @callback
    def add_activity_listener(self, cb: Callable[[ActivityRecord], None]) -> CALLBACK_TYPE:
        self._activity_listeners.append(cb)

        def remove() -> None:
            self._activity_listeners.remove(cb)

        return remove

    @callback
    def read_on_broadcast(self, on_skipped: Callable[[], None] | None = None) -> bool:
        """A log read asked for by the lock's Apple Home broadcast
        (`homekit_trigger.py`, owner 2026-09-29). It connects for itself like a
        door's, and is skipped like any other read while one is pending or a
        command is being confirmed. Returns whether a read was started -- the
        trigger waits on nothing otherwise. `on_skipped` is that one read's
        give-up: called if, having been started or deferred, it cannot run
        after all. Either way, a burst's call-back waiting on it goes then
        (`link_autolock_reasons.py`, owner 2026-10-09, § 12.1)."""
        started = self._schedule_log_read(
            "homekit", on_skipped=self._autolock_read_gave_up(on_skipped))
        if not started and not self._log_read_pending and self._log_read_deferred is None:
            self._autolock_burst_read_failed("skipped")
        return started

    @property
    def last_command_age_s(self) -> float | None:
        """Seconds since our last motor command that could have moved the bolt
        was sent, or None. A command the lock refused or never answered moved
        nothing and marks no change in the Apple Home broadcast, so it is
        skipped over rather than counted."""
        if self._effective_command_at is None:
            return None
        return self._loop.time() - self._effective_command_at

    @callback
    def _schedule_log_read(self, trigger: str,
                           on_skipped: Callable[[], None] | None = None, *,
                           n: int | None = None) -> bool:
        """One access-log read, in the background, never two at once.

        Returns whether a read will run: started now, or deferred behind the
        confirm that owns the link. False is a skip, and says so in the logs
        file. `on_skipped` goes with the read -- through the deferral and the
        tries after a failure -- and is called if it is given up. `n` is the try (`read_policy`,
        kind `access_log`): 1 for the first, and when none is given; every
        try after the first reads with a fresh nonce."""
        connects = trigger in CONNECTING_READS and self._may_connect_to_read()
        if self._stopping or not (self.connected or connects):
            self.logs("access_log_skipped", trigger=trigger,
                      reason="not connected" if not self.connected else "stopping")
            return False
        if self._log_read_pending:
            self._note_refused(trigger, self._log_read_trigger)
            self.logs("access_log_skipped", trigger=trigger, reason="read pending")
            return False
        if self._confirming:
            # Live run 2026-09-21: a `0x94` page read queued behind a motor
            # command ran between the ack and the confirm's status reads, and
            # each command then took two eight-second read timeouts to
            # confirm. The confirm owns the link until it is done; the read
            # waits for it and runs from the confirm's `finally`.
            if self._log_read_deferred is None:
                self._log_read_deferred = trigger
                self._log_read_deferred_skipped = on_skipped
                self._log_read_deferred_n = n
                self.logs("access_log_deferred", trigger=trigger,
                          reason="command being confirmed")
                return True
            self._note_refused(trigger, self._log_read_deferred)
            self.logs("access_log_skipped", trigger=trigger, reason="deferred")
            return False
        self._log_read_pending = True
        self._log_read_trigger = trigger
        self.hass.async_create_background_task(
            self._async_read_log_quietly(trigger, on_skipped, n=n),
            f"lockly_gattspeed access log {self.address}",
        )
        return True

    @callback
    def read_for_name(self, why: str, on_gave_up: Callable[[], None] | None, *,
                      ask: int = 1) -> bool:
        """The read for a waiting name (owner, 2026-12-05; rulebook § 2): one
        log read, on the link if it is up, else by connecting for it. `why`:
        `push_only` (Dispatch, for a push whose notification has not come)
        or `notification_only` (the console, for a notification whose push
        has not come). It is an ordinary log read: it keeps the usual 60 s
        window at its end, so the door's read rides it, and it is tried as
        any log read is. `on_gave_up` is called if it is given up. Returns
        whether it will run (`name_read` says so; `ask` is Dispatch's count)."""
        connected = bool(self.connected)
        started = self._schedule_log_read("name", on_skipped=on_gave_up)
        self.logs("name_read", why=why, ask=ask, started=started, connected=connected)
        return started

    def _note_refused(self, trigger: str, holder: str | None) -> None:
        """`trigger`'s read was refused behind `holder`'s (reading now, or
        deferred behind our confirm): behind the burst's read, the one read of
        the slot that can be skipped `satisfied`, it owes every asker but
        another burst's its page (ALGORITHM rule 9, LC-74, LC-97k, LC-97o;
        rework #62 kept only this debt). Sets only the slot's flag; nothing
        here sends or schedules."""
        if holder == "burst" and trigger != "burst":
            self._burst_read_owed = True

    async def _async_read_log_quietly(self, trigger: str,
                                      on_skipped: Callable[[], None] | None = None,
                                      *, n: int | None = None) -> None:
        if trigger == "unread_push" and not self._window_end_read_due():
            # A 6-minute read deferred behind our command's confirm (code
            # review 2026-12-05, finding 6): the confirm's own page brought
            # the record meanwhile, so nothing is sent and nothing connects.
            self._log_read_pending = False
            self._log_read_trigger = None
            self.logs("unread_push_read", state="not_needed",
                      waited_s=self._unread_push_waited_s())
            return
        n = n if n is not None else 1
        failed = False
        # The read failed for want of a link: no try follows (Step RT, RT-16).
        # Its connect already went round the radio line.
        no_link = False
        # The read was cut by the burst release (it let our link go after the
        # read began, its own connect included): the burst lets the link go
        # and nothing else, so the read waits out the hold and goes again
        # (owner, session 160: "It supposed to cut connection alone"). The
        # try is spent, as BD-35's is.
        burst_cut = False
        # Before the connect (review 2026-11-05): a connect in flight at the
        # burst completes, the read is sent on it, and the release drops it.
        read_began = self._loop.time()
        # Before the connect: the page may predate a flip announced while it
        # connects. Not for the burst's own read (review fix pass 2026-11-03):
        # `burst_heard` schedules it just before that burst's flip, in the
        # same callback, and this task starts at once (eager), so a stamp here
        # would call its page older than the very flip it is for. It is
        # stamped when it reads (`async_read_access_log`), after the hold.
        began = None if trigger == "burst" else self._flips
        # A `burst` read carries a release an auto-lock round left for it
        # (`_release_after_read`, plan B DO-1); any other read ends it. The
        # work's scope is chosen here, once, and this same scope is the one
        # ended below (rework #50).
        if trigger == "advert":
            # The advert's read (Step C, AR-31): maintenance work, protected
            # while it runs, that lets the link go when it ends and leaves a
            # running window alone (owner, 2026-11-21: "Let go at once").
            scope = "advert_read"
            self._begin_work(scope, tail=NO_TAIL)
        elif trigger == "unread_push":
            # The 6-minute read (owner, 2026-12-05): maintenance work that
            # may connect for itself and lets the link go at its end ("Holding
            # it makes no sense. So disconnect after."); a running window is
            # left as it is.
            scope = "unread_push_read"
            self._begin_work(scope, tail=NO_TAIL)
        elif trigger == "window_end":
            # The window's end read (rework #62, `link_manager`): one
            # `0x94` / `0x04` on the link that is up, after a push moved the
            # bolt since the last answered page. It starts no window, and
            # lets the link go at its end.
            scope = "window_end_read"
            self._begin_work(scope, tail=NO_TAIL, keeps_release=True)
        else:
            scope = "log_read"
            self._begin_work(scope, keeps_release=trigger in RELEASE_READS)
        try:
            if trigger == "burst" and not await self._burst_read_due():
                # The burst's read is the fallback (rework #50,
                # `link_burst`): at its moment -- blocking's end, or the wait
                # for the push on a lock paired to this Home Assistant --
                # nothing needs it any more. Not sent; ended as a read that
                # did not fail. Its give-up is the auto-lock's, which does
                # nothing with no flip standing.
                self.logs("access_log_skipped", trigger=trigger, reason="satisfied")
                self._read_gave_up(on_skipped)
            elif (trigger in CONNECTING_READS and not self.connected
                    and self._may_connect_to_read()
                    and not await self._async_connect_to_read(trigger)):
                # Recorded once, as `read_connect_failed`. A read now could
                # only fail again and say so twice (review, 2026-09-24), and
                # none is tried after it (RT-16).
                failed = no_link = True
            else:
                await self.async_read_access_log(trigger=trigger, fresh_nonce=n > 1,
                                                 began_at_flip=began)
                if trigger == "burst":
                    # Answered: what it owed another asker is paid.
                    self._burst_read_owed = False
        except TimeoutError:
            failed = True
            burst_cut = self._burst_cut_since(read_began)
            self.logs("access_log_failed", trigger=trigger, error="TimeoutError",
                      partial_bytes=len(self._buf), retry=n > 1, n=n, burst_cut=burst_cut)
        except READ_FAILURES as err:
            # `TransportRefused` (an `F5`, or a refusal in the busy band) is
            # one of these, and tried again like a dropped reply.
            failed = True
            burst_cut = self._burst_cut_since(read_began)
            no_link = isinstance(err, NotConnected) and not burst_cut
            self.logs("access_log_failed", trigger=trigger,
                      error=type(err).__name__, detail=str(err), retry=n > 1, n=n,
                      burst_cut=burst_cut)
        finally:
            self._log_read_pending = False
            self._log_read_trigger = None
            # Whether a try is left, and its gap (`read_policy`). The window's
            # end read has none: it is one read on the link it lets go of at
            # its end, so a later try would find no link to read on.
            left = (next_gap("access_log", n)
                    if failed and not self._stopping and trigger != "window_end" else None)
            again = burst_cut and left is not None and trigger in CONNECTING_READS
            gap = left if not again and not no_link and self.connected else None
            if again:
                # No gap of ours: the hold is the wait. Scheduled at once, the
                # try's connect waits in `_async_connect` for the hold's end.
                self.logs("access_log_retry", trigger=trigger, n=n + 1, in_s=None,
                          after="burst_hold")
                self._reschedule_log_read(trigger, on_skipped, n=n + 1)
            elif gap is not None:
                # The next try of `read_policy`'s table, on a link that is up;
                # past its last, the read is given up below.
                self.logs("access_log_retry", trigger=trigger, n=n + 1, in_s=gap)
                self._log_retry_trigger = trigger
                self._log_retry_timer = self._loop.call_later(
                    gap, self._log_retry_fired, trigger, on_skipped, n + 1)
            elif failed:
                self._read_given_up(trigger, on_skipped)
            # The read an auto-lock round left its release for, answered: the
            # link is let go now (the window it would start is the one the
            # switch takes away). A try that failed keeps the flag for its
            # retry, and ends with the window as before.
            release = (trigger in RELEASE_READS and not failed
                       and self._release_after_read)
            if release:
                # The round that left the release asked for no window, and any
                # work begun since would have ended the release: no window is
                # owed to this finish (rework #50).
                self._release_after_read = False
                self._window_owed = False
                await self._end_work(scope, tail=NO_TAIL, by=AUTOLOCK_RELEASE)
            elif scope != "log_read":
                await self._end_work(scope, tail=NO_TAIL)
            else:
                await self._end_work(scope)

    @callback
    def _log_retry_fired(self, trigger: str,
                         on_skipped: Callable[[], None] | None = None,
                         n: int = 2) -> None:
        self._log_retry_timer = None
        self._reschedule_log_read(trigger, on_skipped, n=n)

    @callback
    def _reschedule_log_read(self, trigger: str,
                             on_skipped: Callable[[], None] | None, *,
                             n: int | None = None) -> None:
        """Schedule a promised read again, or tell its asker it will not come."""
        if (not self._schedule_log_read(trigger, on_skipped=on_skipped, n=n)
                and not self._log_read_pending):
            # Skipped with no read running: nothing will stand in for it. A
            # read that is running delivers the records, to the trigger's
            # oldest waiting fire.
            self._read_given_up(trigger, on_skipped)

    def _read_given_up(self, trigger: str,
                       on_skipped: Callable[[], None] | None) -> None:
        """A read of the slot is given up: failed on its last try, or skipped
        when asked again with no read running. Its asker is told
        (`_read_gave_up`); the burst's read will not come, so what it owed
        another asker is lost with it (LC-74, LC-97w); and a release it
        carried is over (plan B DO-1)."""
        self._read_gave_up(on_skipped)
        if trigger == "burst":
            self._burst_read_owed = False
        if trigger in RELEASE_READS:
            self._release_after_read = False

    def _read_gave_up(self, on_skipped: Callable[[], None] | None) -> None:
        """A read asked for with a give-up will not run after all: tell whoever
        asked -- the HomeKit trigger's fire -- so it is closed as skipped
        rather than booked an empty read. Never raises into the link."""
        if on_skipped is None:
            return
        try:
            on_skipped()
        except Exception:  # noqa: BLE001
            _LOGGER.debug("%s: a read's give-up raised", self.name, exc_info=True)

    async def async_read_access_log(self, *, trigger: str = "manual",
                                    fresh_nonce: bool = False,
                                    quick: bool = False,
                                    began_at_flip: int | None = None
                                    ) -> list[ActivityRecord]:
        """Read the newest page of the access log.

        Returns the records new since the cursor, oldest first. A first read
        (no cursor) sets the cursor at the newest record and returns nothing:
        the backlog is kept lock-local for diagnostics and is never fired.

        Reads only: `0x94` page 1 (or the one-shot log); its stamps are read in
        Home Assistant's zone (rework #65). Nothing here moves the bolt or
        writes a setting. Runs under the operation lock, so it never
        interleaves with a command or a status read.
        """
        if not self.connected:
            raise NotConnected(f"{self.name} is not connected")
        started = time.monotonic()
        if began_at_flip is None:
            began_at_flip = self._flips
        async with self._operation_lock:
            # The older-command rows' one-shot log read reuses the nonce this
            # connection already read, as their command does, and reads
            # status first only when this connection has not read it yet (a
            # connection made for a read, any Vision Elite connection, a
            # reconnect). The owner's rule (2026-11-20): reuse the nonce until
            # an F3. Each status read issues a new nonce and cancels the one
            # before; a log read does not use it up. An F3 clears the
            # connection's read (`_classify`), so the read's next try reads
            # status first.
            one_shot = self.caps is not None and self.caps.log_opcode != frames.OP_ACCESS_LOG
            unread = one_shot and not self._status_this_connection
            if (fresh_nonce or unread or self.status is None
                    or not self.status.nonce):
                await self._async_read_status(trigger="nonce", quick=fresh_nonce or one_shot)
            caps = self.caps
            if caps is None:  # pragma: no cover - the read above raises first
                raise UnsupportedModel("lock model is unknown")
            nonce = self.status.nonce  # type: ignore[union-attr]
            timeout = LOG_QUICK_TIMEOUT_S if quick else None
            log_opcode = caps.log_opcode
            if log_opcode is None:  # pragma: no cover - no served row says so
                raise UnsupportedModel(f"{caps.model} has no activity log to read")
            # How long after the flip shown this page is asked for (`early`).
            flip_age = (None if self._optimistic_at is None
                        else self._loop.time() - self._optimistic_at)
            # The moment the log request goes out, after any status read for
            # the nonce: `access_log_read` is written only at the end, and its
            # `seconds` also counts that status read (owner, 2026-10-25: the
            # read is marked when it is sent).
            self.logs("access_log_sent", trigger=trigger, opcode=f"0x{log_opcode:02X}",
                      fresh_nonce=fresh_nonce)
            # When the request went out: an advert lock heard after it is not
            # confirmed by this page (`_advert_lock_outlives_page`), and a
            # push that arrived after it is newer than this page
            # (`link_console._take_records`, rework #50).
            sent_at = datetime.now(timezone.utc)
            # The Apple Home bursts heard so far with no push (rework #50,
            # `link_burst`): this page brings every record made before it was
            # asked for, so it ends their need when it is taken -- theirs,
            # not a burst's heard after this.
            bursts_before = self._bursts_unpaired
            if log_opcode == frames.OP_ACCESS_LOG:
                raw = await self._exchange(frames.build(
                    log_opcode, caps, self._creds, nonce=nonce, cursor=1),
                    timeout=timeout)
                plain = self._classify(raw, log_opcode).plain
                page = parse_access_log_page(plain)
            else:
                # The older-command models: one request, every record in the
                # reply, 10 or 11 bytes each by the row's firmware rules.
                raw = await self._exchange(frames.build(
                    log_opcode, caps, self._creds, nonce=nonce), timeout=timeout)
                plain = self._classify(raw, log_opcode).plain
                page = parse_sync_log(plain, wide=log_opcode == frames.OP_SYNC_LOG_WIDE)
        pulled_at = datetime.now(timezone.utc)
        self._last_page_types = {r.event_id: r.open_type for r in page.records}
        # The page settles only the flips announced before the read began.
        self._read_began_at_flip = began_at_flip
        try:
            try:
                new = self._process_page(page, trigger, pulled_at,
                                         asked_at=sent_at)
            finally:
                # Even when taking the page raised: an advert it switched off
                # must not stay the source for the next page's records.
                self._advert_page_taken()
            self._bursts_unpaired = max(0, self._bursts_unpaired - bursts_before)
            self.last_log_read = {
                "at": pulled_at.isoformat(), "trigger": trigger, **page.to_log(),
                "opcode": f"0x{log_opcode:02X}", "new": len(new),
                "seconds": round(time.monotonic() - started, 2),
            }
            # A page with nothing new, asked for within `EARLY_READ_S` of an
            # Apple Home burst's flip, may simply have beaten the change's own
            # record: it says nothing about the bolt, so it settles nothing and
            # dates no read. The case is a door close's read started at the
            # burst, which would otherwise settle a thumbturn's lock as
            # "unlocked" and call the auto-lock back before its delay
            # (2026-10-09).
            early = not new and flip_age is not None and flip_age < EARLY_READ_S
            self.logs("access_log_read", **self.last_log_read,
                      cursor=self._cursor.to_log() if self._cursor else None,
                      **({"early": True} if early else {}))
            # The page's decrypted body, whole, into the monthly raw logs file
            # (owner, 2026-11-22: "log all the raw responses every 94 and 04").
            # Development installs only: no other sink takes this journal.
            self.raw_log("access_log_raw", trigger=trigger,
                         opcode=f"0x{log_opcode:02X}", payload_bytes=len(plain),
                         payload_hex=plain.hex().upper())
            if self._log_retry_timer is not None and not early:
                # A read after the failed one landed: the retry would read the
                # same page for nothing (2026-10-01, rapid thumbturns: the race
                # read's retry connected after the step's read had all four
                # records). Its fire, if any, has this read's records.
                self._log_retry_timer.cancel()
                self._log_retry_timer = None
                self.logs("access_log_retry_dropped", trigger=self._log_retry_trigger,
                          by=trigger)
            if self.status is not None and not early:
                # A page with nothing new says the bolt is where the last record
                # left it: that settles an announced flip too (review
                # 2026-10-01), else a burst heard late for a change already
                # read would stand uncorrected for good.
                self._settle_optimistic(self.status.locked, "log")
            if not early and not self._advert_lock_outlives_page(sent_at):
                # A page that may not hold the advert's lock, or disagreed
                # with it and set no bolt, dates no read (code review
                # 2026-11-21, owner): the lock stays unconfirmed.
                self._bolt_read_utc = pulled_at
        finally:
            self._read_began_at_flip = None
        return new

    def _save_cursor_soon(self, cursor: ActivityCursor, newest: int) -> None:
        """Save the read cursor on its own task, not awaited."""
        self.hass.async_create_background_task(
            cursor.async_save(newest),
            f"lockly_gattspeed cursor {self.address}",
        )

    def _process_page(self, page, trigger: str, pulled_at: datetime, *,
                      asked_at: datetime | None = None
                      ) -> list[ActivityRecord]:
        """An answered page: its new records built and taken
        (`link_console._take_records`). `asked_at` is when the request went
        out (`async_read_access_log`'s `sent_at`): the console ends a wait,
        and judges whether the page is older than a push, by it. Stamps are
        read in Home Assistant's zone (rework #65)."""
        cursor = self._cursor
        zone = clock.home_zone(self.hass)

        records = sorted(page.records, key=lambda r: r.event_id)
        if not records:
            return []
        self._advert_check_page(records)
        newest = records[-1].event_id
        if cursor is None or not cursor.loaded:
            # First read ever: watermark at the newest record; the backlog is
            # kept as the lock wrote it and never converted or fired (owner).
            self.backlog = [{**r.to_log(), "frame": "lock_local"} for r in records]
            self.logs("access_log_backlog", records=len(records), newest_event_id=newest,
                      note="never converted, never fired; diagnostics only")
            # A command of ours sent before the first page was ever read is
            # still matched to its record here (as its confirm found it by
            # the ack's number before Step N); the backlog itself is not fired.
            self._match_our_records([
                ActivityRecord.from_record(
                    r, zone=zone,
                    frame=self._frame_for(r, zone, pulled_at),
                    trigger=trigger, pulled_at=pulled_at.isoformat())
                for r in records], trigger)
            if cursor is not None:
                self._note_waiting()    # a command matched here waits no more
                self._save_cursor_soon(cursor, newest)
            return []

        new = [r for r in records if r.event_id > cursor.event_id]
        if page.total > page.count and len(new) == len(records):
            self.logs("access_log_more_pages", total=page.total, page=page.count,
                      note="every record on the page is new; older new records "
                           "may exist on further pages and were not read")
        # Build, match, then fire: every record of the page exists before our
        # pending commands are matched to them, and every match is made before
        # any listener asks `sent_by_us` or `pressed_by` about a record.
        out: list[ActivityRecord] = []
        for rec in new:
            frame = self._frame_for(rec, zone, pulled_at)
            out.append(ActivityRecord.from_record(
                rec, zone=zone, frame=frame,
                trigger=trigger, pulled_at=pulled_at.isoformat()))
        self._take_records(out, trigger, newest, asked_at)
        return out

    @property
    def bolt_unconfirmed(self) -> bool:
        """The bolt is shown locked by an advert lock record and no read of
        the bolt is newer (Step C, AR-35 (c)): an optimistic lock (owner,
        2026-11-21: "Use as Optimistic lock state"). Any 1E, any answered
        page and any confirmed command of ours is a newer read, and confirms
        it; but not a page asked for before the lock was heard, nor one that
        disagreed with the advert and set no bolt
        (`_advert_lock_outlives_page`, code review 2026-11-21). Nothing that decides whether to send a lock counts it as locked."""
        at = self._advert_lock_utc
        if at is None or self.status is None or self.status.locked is not True:
            return False
        read = self._bolt_read_utc
        return read is None or read <= at

    @callback
    def _position_from_records(self, new: list[ActivityRecord], *,
                               stale: bool = False) -> None:
        """New records -> where the bolt is, and whether someone else moved it.

        The newest record whose type moves the bolt decides (`bolt_locked`);
        door, alarm and housekeeping records decide nothing. A record that is
        not our own command's is an uncommanded change, and is logged. An
        unlock, ours or not, arms the relock watch (`_set_bolt`). Ours is a
        record `_match_our_records` credited to a command of ours, by its log
        number (`_ack_times`), never by the ack's number.

        `stale` (rework #50): the page was asked for before a push that none
        of its records claimed, so it is older than a change already shown.
        It sets no bolt; its records still reach the jam hold and the
        auto-lock's test, as any page's do.
        """
        moving = [a for a in new if bolt_locked(a.open_type) is not None]
        if not moving:
            return
        newest = moving[-1]
        locked = bolt_locked(newest.open_type)
        if self._jam_holds_records(moving):
            # A jam check runs, or a lock record meets a standing jam: the
            # status read decides, not the log (Step JAM, `link_jam.py`).
            self._autolock_unlocked_by_records(moving)
            return
        if stale:
            self._autolock_unlocked_by_records(moving)
            return
        was = self.status.locked if self.status is not None else None
        ours = newest.event_id in self._ack_times
        # An advert record (Step C, AR-35): a lock, ours or not, is an
        # optimistic mark (owner, 2026-11-21: "Use as Optimistic lock
        # state"); someone else's unlock is live. An advert unlock of ours
        # keeps `command`.
        advert = newest.frame == "advert" and (locked or not ours)
        source = "advert" if advert else ("command" if ours else "log")
        self._set_bolt(locked, source=source,
                       record=newest.event_id if ours else None)
        # An unlock made since the auto-lock took its spot ends it (owner,
        # 2026-10-09: an unlock not sent through us is a person's, like a press).
        self._autolock_unlocked_by_records(moving)
        if ours or was is locked:
            return
        self.logs("bolt_changed", locked=locked, source=source,
                  event_id=newest.event_id, open_type=newest.open_type,
                  autolock_delay_s=self.status.autolock_delay_s if self.status else None)

    def _frame_for(self, rec, zone: tzinfo, pulled_at: datetime) -> str:
        """How sure the UTC conversion is (see `activity.py`): a clock that is
        off (set by another phone, or reset by a battery change) lands
        `unverified`."""
        utc = rec.when_utc(zone)
        if utc is None:
            return "unverified"

        def near(anchor: tuple[float, datetime] | None) -> bool:
            return (anchor is not None
                    and abs((utc - anchor[1]).total_seconds()) <= ANCHOR_TOLERANCE_S)

        if near(self._last_door_event):
            return "anchored_door"
        if near(self._last_command_at):
            return "anchored_command"
        # Written since the last read and not in the future: the lock's clock
        # is where our last `0x1E` put it.
        last = self.last_log_read["at"] if self.last_log_read else None
        lower = datetime.fromisoformat(last) if last else self._started_at
        if (lower - timedelta(seconds=ANCHOR_TOLERANCE_S) <= utc
                <= pulled_at + timedelta(seconds=ANCHOR_TOLERANCE_S)):
            return "current_offset"
        return "unverified"

    async def _async_log_until_answered(self, trigger: str) -> None:
        """A door moved: read the lock's log, and keep asking until it answers.

        Owner, 2026-09-22: the door reads `0x94`, not `0x1E` -- one read that
        says what happened, who did it, and (from the newest record that moves
        the bolt) where the bolt is. Each read waits `LOG_QUICK_TIMEOUT_S` per
        reply; one that fails is followed by another after the gap
        `read_policy` gives for `door_change` (1, 2, then 4 s: four tries,
        Step RT RT-10), and `poll_timeout` / `poll_failed` say which try it
        was and when the next goes (`next_in_s`, None at the last). A connect
        that fails ends it at once: its connect went round the radio line.
        Reads only.
        """
        self._begin_work("door_read")
        try:
            attempt = 0
            while True:
                attempt += 1
                if self._stopping or not await self._async_connect_to_read(trigger):
                    return
                gap = next_gap("door_change", attempt)
                try:
                    await self.async_read_access_log(trigger=trigger, quick=True)
                    return
                except TimeoutError:
                    self.logs("poll_timeout", partial_bytes=len(self._buf),
                              attempt=attempt, next_in_s=gap, trigger=trigger,
                              read="log")
                except READ_FAILURES as err:
                    self.logs("poll_failed", error=type(err).__name__,
                              detail=str(err), attempt=attempt, next_in_s=gap,
                              trigger=trigger, read="log")
                if gap is None:
                    break
                await asyncio.sleep(gap)
            self.logs("poll_gave_up", trigger=trigger, attempts=attempt,
                      read="log",
                      note="no log answer; the next door change reads again")
        finally:
            await self._end_work("door_read")


def names_by_credential_now(link: Any) -> bool:
    """Whether the lock names its records by credential (rework #51), for
    the Logbook page's layout, its sign-in steps and the names sync (rework
    #108): the lock's capabilities when known; before the first status
    read since Home Assistant started, whether its credentials' store holds
    any label."""
    caps = getattr(link, "caps", None)
    if caps is not None:
        return bool(getattr(caps, "names_by_credential", False))
    store = getattr(link, "credential_names_store", None)
    return bool(store is not None and any(getattr(store, "tables", {}).values()))
