"""The live state console: fast and slow (rework #62).

A *change* is one move of the bolt at the lock. Two kinds of source bring it,
and the console keeps them apart (the owner's decision of 2026-11-27):

- **Fast.** The lock's Wi-Fi push sets the bolt and is handed to Dispatch
  (`dispatch.py`, rework #69), which fires the automation event,
  `lockly_gattspeed_event`, stamped at the push's arrival. It writes **no
  Logbook row**. Our own command confirmed by its push is handed over the
  same way, from our own command log, stamped at the ack. The fast side
  still sends nothing itself: it asks the slow side for a read in two cases
  (owner, 2026-12-05; rulebook § 2, *Two reads may connect for
  themselves*): the name read, when only one of the Wi-Fi push and Lockly's
  notification has come by the read after push (`name_read_after_s`,
  0.5 s after the first; Dispatch asks it for a push;
  `link_fcm._fcm_read_for_name` for a notification), and the 6-minute
  read, when no read has brought a push's record
  (`link_manager._sync_unread_push_timer`).
- **Slow.** Every Logbook row comes from the lock's own record (a `0x94`
  page, or an older model's `0x04`), read on a link that is up anyway, and
  placed at the record's own time (`_take_records`). A record for a change
  a push already showed fires no second automation event
  (`record_fires_event`).

With no push (push off, no Wi-Fi, a lock on its advert) every record fires
both events, exactly as before.

**The Cloud Notifications push names the person** (rework #49). Lockly's
app notification for a change carries the person and Lockly's own time
stamp, as the Wi-Fi push carries its own. The two are joined, either order,
one to one (`apply_push` here, `apply_fcm` in `link_fcm.py`,
`fcm_match.same_change`), and Dispatch is told the person
(`Dispatch.named`). The console and `link_fcm.py` only do the joining, and
`link_fcm.py` asks the name read for a notification that came first: how
long a change's event waits for its name, and what names it, is
Dispatch's (`dispatch.py`). The bolt, the fast listeners and an unlock's
end of a waiting Home Assistant auto-lock never wait. The
Cloud Notifications push never brings a change of its own.

**The console sends nothing to the lock.** It builds no frame, sends no
command and retries nothing. The reads that bring the records are the
confirm's own `0x94` after our command (`link_confirm.py`), the door's, the one at
the idle window's end when a push moved the bolt since the last answered
page (`window_end`, `link_manager._async_window_expired`), and the two
above, which may connect for themselves.

Our own commands still waiting for their record are saved beside the
activity bookmark, so after a restart the next page still names them "by
Home Assistant" (`_save_waiting`, `restore_waiting`, in `link_ours.py`).

It is one part of `LocklyLink`, which takes it in as a base class; the
connection object is in `link.py`, and the push judged against our own
command in `link_push.py`.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from homeassistant.core import CALLBACK_TYPE, callback

from .activity import (
    OUR_COMMAND_TYPES,
    HIDDEN_TYPES,
    ActivityRecord,
    FastChange,
    bolt_locked,
    fcm_names,
    is_named,
)
from .const import (
    ACTIVITY_KEEP,
    OUR_RECORD_WINDOW_S,
)
from .link_errors import _LOGGER
from .our_records import PendingCommand, bolt_sent_there
from .proto.access_log import event_name

_ADMIN_APP_TYPES = frozenset({1, 43})
"""An app unlock (1) or lock (43) we did not send is the admin's, slot 0, on
its fast event (the owner's decision of 2026-11-22: "every 43 we did not send
is named as the admin")."""


class ConsoleMixin:
    """The push taken in as a fast change, and the records that write rows.

    State it owns: `_push_key_n` (the
    last fast change's key number), `_bolt_push_utc` (when the last push
    that moved a known bolt arrived, on Home Assistant's clock),
    `_page_asked_utc` (when the last answered page was asked for),
    `_quiet_records` (the record numbers of the page being taken that fire
    no automation event), `_publisher_attached` (`attach_publisher`) and
    `_fast_listeners`. The two times are saved and restored with the
    waiting list by `link_ours.py`. `_init_console()` (one call in
    `LocklyLink.__init__`) makes `_push_key_n`, `_quiet_records` and
    `_fast_listeners`; the rest are made in `LocklyLink.__init__`.

    State it reads and other parts write: `status`,
    `_cursor`, `activity` (appended to and trimmed here too) and
    `_activity_listeners` (`link_activity`), `_our_pending` (`link_ours`),
    `_stopping`, `name`; `dispatch` (the lock's `dispatch.Dispatch`, set at
    setup; None on a link with no entry, which then hands nothing on); and
    `logs`, `_logbook_write` and `_fire`, which every part uses.

    Host methods it calls: `_set_bolt` (`link.py`); `_set_jammed`
    (`link_jam.py`); `_push_confirm`, `_note_bolt_push`,
    `_push_held_for_ack` and `_note_push_heard` (`link_push.py`);
    `_match_our_records`, `_give_up_our_record`, `_note_waiting`,
    `_save_waiting`, `_write_waiting_soon`, `_keep_console_times` and
    `_save_console_times` (`link_ours.py`); `_fcm_wifi_push` and
    `_fcm_person_for` (`link_fcm.py`);
    `_save_cursor_soon`, `_position_from_records` and
    `add_activity_listener` (`link_activity.py`); `_autolock_unlock_pushed`
    (`link_autolock.py`); `_burst_pair_push` (`link_burst.py`);
    `_sync_unread_push_timer` and `_cancel_unread_push_timer`
    (`link_manager.py`).
    """

    def _init_console(self) -> None:
        """The state this part owns (one call in `LocklyLink.__init__`)."""
        self._push_key_n = 0
        """The number of the last key given to a fast change (`push:<n>`,
        `link_console._next_push_key`)."""
        self._quiet_records: set[int] = set()
        """The record numbers of the page being taken that fire no automation
        event (`link_console.record_fires_event`)."""
        self._fast_listeners: list[Callable[[Any], None]] = []
        """Who takes each fast change besides the publisher (the Apple Home
        trigger, `link_console.add_fast_listener`)."""

    # ── The push ───────────────────────────────────────────────────────────

    @callback
    def apply_push(self, locked: bool, event_code: Any, *, stamp_ms: int | None = None,
                   arrived: datetime | None = None) -> None:
        """A `deviceStateCallback` from the lock's Wi-Fi (`cloud_push.py`, the
        *Wi-Fi push* option; back in public code since Step W2).

        Owner, 2026-09-22: a lock or unlock from the phone app arrives this
        way, and its state is taken as it is. A push that repeats the current
        position (the lock re-sends a snapshot whenever its Wi-Fi is woken)
        changes nothing but is still written down.

        **A push that moves a known bolt is a fast change** (rework #62): the
        bolt is set and the automation event fired now, with no read; the
        Logbook row comes later, from the lock's own record. Its arrival is
        kept (`_bolt_push_utc`): a page asked for before it is older than the
        bolt shown, and a record of it fires no second event.

        **A push that confirms our own command is the confirm** (Step W2,
        `link_push`): `confirmed`, `via: push`, and the command's automation
        event is fired from our own command log, stamped at the ack
        (`_fire_command_event`). One that lands before the command's ack is
        judged at the ack.

        **With no position known yet** (no status read answered since the
        start) a push sets what it can and fires nothing: the lock sends a
        snapshot whenever its Wi-Fi is woken, and a snapshot is not a change.
        Its busy band is set all the same (review #9): a read the lock
        refuses just after it is the lock busy with that change, not a
        sign-in.

        **A push that moved the bolt is paired with its Apple Home burst**
        (`link_burst._burst_pair_push`): a push with no position known, a
        snapshot and a repeat pair with nothing.

        **Lockly's stamp and the arrival** (rework #49): `stamp_ms` is the
        Wi-Fi push's own time stamp in milliseconds, or None, and `arrived`
        when the account's session took the report (now when not given). A
        push that moved the bolt and carried a stamp is kept for its Cloud
        Notifications push (`_fcm_changes`), and joined at once with one that
        came first. One that repeated the bolt shown is kept too, for pairing
        only (a read showed the use first, so its notification has this push
        to pair with; plan 2026-12-11, § 12). Nothing else here depends on
        either.
        """
        was = self.status.locked if self.status is not None else None
        self._set_bolt(locked, source="push")
        code = event_code if type(event_code) is int else None    # as `push_action`
        if not locked and code is not None and bolt_locked(code) is False:
            # An unlock was made: a standing jam is over (Step JAM).
            self._set_jammed(False, source="push", event_code=event_code)
        confirmed = self._push_confirm(locked, event_code, was)
        changed = was is not None and was is not locked
        if was is not locked:
            # The busy band (`_read_busy_since`): a push that moved the bolt,
            # or one with no position known to compare with (review #9).
            self._note_bolt_push()
        if changed:
            # A page asked for before this is older than the bolt shown, and
            # a record of this change fires no second event (rework #62).
            self._bolt_push_utc = datetime.now(timezone.utc)
            self._save_console_times()
            # Its record unread: the 6-minute read is armed (owner,
            # 2026-12-05), unless one is already running for an older push.
            self._sync_unread_push_timer()
            # A report that moved the bolt shows the app's notifications are
            # on; the first may give the lock its Logbook (rework #12).
            self._note_push_heard()
            # An Apple Home burst and its push are one change (rework #50,
            # `link_burst`): paired, one to one, whichever came first.
            self._burst_pair_push()
        self.logs("push_state", locked=locked, event_code=event_code, changed=changed)
        self._fire()
        if stamp_ms is not None and (changed or was is locked):
            # Kept for its Cloud Notifications push, and paired now with one
            # that came first (rework #49, `link_fcm._fcm_wifi_push`). One
            # that repeated the bolt shown pairs only (plan 2026-12-11, § 12).
            self._fcm_wifi_push(locked, stamp_ms, arrived, repeat=not changed)
        if changed and not confirmed and not self._push_held_for_ack():
            # Not the newest command's: an older command of ours still
            # waiting, or someone else's action (`push_action`). This call
            # also carries an unlock to a waiting Home Assistant auto-lock
            # (`_push_unlock_counts`).
            self.push_action(locked, event_code, datetime.now(timezone.utc),
                             stamp_ms=stamp_ms)

    # ── A push that confirmed nothing ──────────────────────────────────────

    @callback
    def push_action(self, locked: bool, event_code: Any,
                    at: datetime | None = None, *, stamp_ms: int | None = None) -> None:
        """A push that moved the bolt and did not confirm our newest command.
        The entity already follows it (`_set_bolt`). Reached at the push
        (`apply_push`) and for a push kept for an ack that it did not confirm
        (`link_push._push_aside`).

        **First it is offered to our own commands still waiting**
        (`_offer_push_to_ours`): the push of an older command of ours can
        land after a newer command was sent, and it is that command's, never
        someone else's.

        Otherwise it is someone else's action. A hidden type goes to the
        developer journal and fires nothing. A push with no method code fires
        nothing. Any other is handed to Dispatch as a fast change, stamped
        at the push (`_hand_change`): an app unlock or lock we did not send is
        the admin's (slot 0); a type whose record names a person carries no
        name (rework #62). The Logbook row comes from the record.

        **The name** (rework #49, #69; owner, 2026-12-05). Dispatch decides
        whether the change's outputs wait for its name, for how long, and
        asks the name read (`Dispatch.change`). The console tells it one
        thing it alone knows: that the Cloud Notifications push of the same
        change is already in (the change is handed over with that person, and
        goes out at once); else the change is handed over plain. The bolt, the
        fast listeners (the Apple Home trigger) and an unlock's end of a
        waiting Home Assistant auto-lock never wait; anything that fails in
        the handing over costs only the event. A stop drops a held event.

        **An unlock among them ends a waiting Home Assistant auto-lock at
        its push, whatever its type** (owner, 2026-11-24: "all push count by
        itself"), on every branch: its delay is cancelled and its spot -- the
        lock-back's and the lock-retry's too -- left, `unlocked_elsewhere`
        (`link_autolock._autolock_unlock_pushed`).

        A link that is stopping fires nothing. The entity followed the push
        all the same."""
        if self._stopping:
            return
        at = at or datetime.now(timezone.utc)
        code = event_code if isinstance(event_code, int) and not isinstance(event_code, bool) else None
        if code is not None and self._offer_push_to_ours(bool(locked), code, at):
            return
        named = is_named(code)
        if code is not None and code in HIDDEN_TYPES:
            self._logbook_write("activity_hidden", type=code, event_id=None,
                                event_name=event_name(code), pwd_id=None,
                                when_utc=at.isoformat(), source="push")
            self.logs("push_action", locked=locked, event_code=event_code,
                      named=False, event_fired=False)
            self._push_unlock_counts(locked, code, at)
            return
        if code is None:
            # No method code: the change is shown and nothing is fired.
            self.logs("push_action", locked=locked, event_code=event_code,
                      named=named, event_fired=False)
            self._push_unlock_counts(locked, code, at)
            return
        # `event_fired` is this console's verdict: the change is handed on to
        # fire the automation event. Dispatch still fires nothing for a
        # lock with no source (`logbook_eligibility.event_eligible`), or
        # for a method whose event box is off.
        self.logs("push_action", locked=locked, event_code=event_code,
                  named=named, event_fired=True)
        change = FastChange(
            locked=bool(locked), open_type=code, at=at, stamped_at="push",
            key=self._next_push_key(),
            pwd_id=0 if code in _ADMIN_APP_TYPES else None)
        self._tell_fast(change)
        try:
            # Only Dispatch's outputs can wait, for the name (rework #49, #69).
            # The change kept for its Cloud Notifications push takes the key,
            # so that push finds the change handed over.
            person = self._fcm_person_for(bool(locked), stamp_ms, change.key)
            if fcm_names(code) and person is not None:
                # The Cloud Notifications push came first: it goes with its person.
                self._hand_change(change, person=person)
            else:
                self._hand_change(change)
        except Exception:  # noqa: BLE001 - the push's own work goes on
            _LOGGER.warning("%s: a push's automation event was not fired",
                            self.name, exc_info=True)
        self._push_unlock_counts(locked, code, at)

    @callback
    def _push_unlock_counts(self, locked: bool, code: int | None, at: datetime) -> None:
        """Someone else's push, after `_offer_push_to_ours`: an unlock ends
        a waiting Home Assistant auto-lock at its arrival `at`
        (`link_autolock._autolock_unlock_pushed`). A lock push does nothing
        here."""
        if not locked:
            self._autolock_unlock_pushed(at, code)

    def _offer_push_to_ours(self, locked: bool, code: int, at: datetime,
                            before_seq: int | None = None) -> bool:
        """A push that confirmed nothing is offered to our own commands still
        waiting, before it is anyone else's. Whether one took it.

        The push of an older command of ours can land after a newer one was
        sent. Left alone it would be fired as the admin's "by app", or
        confirm the newer command. So the confirm sites offer it here first
        to the commands older than the newest (`before_seq`, the newest's
        `seq`: `link_push._offer_to_older`, LC-97s), and a push that
        confirmed nothing is offered here to every one (`push_action`).

        The candidates, oldest first: the commands in `_our_pending` whose
        event has not fired yet, sent in this run, not sent to a bolt already
        where they asked (such a command moves nothing and pushes nothing),
        whose direction the push moves with an app type, and whose ack came
        no more than `OUR_RECORD_WINDOW_S` before the push arrived
        (measured: the push follows the ack by 1.19 s at most). The first
        takes it: its automation event is fired (`_fire_command_event`). Its
        confirm is not touched: it ended when the newer command took over."""
        if code not in OUR_COMMAND_TYPES or bolt_locked(code) is not locked:
            return False
        window = timedelta(seconds=OUR_RECORD_WINDOW_S)
        for entry in self._our_pending:
            if before_seq is not None and entry.seq >= before_seq:
                continue
            if entry.written or entry.restored or bolt_sent_there(entry):
                continue
            if entry.locked is not locked:
                continue
            if not timedelta(0) <= at - entry.ack_utc <= window:
                continue
            self._fire_command_event(entry, code)
            self.logs("push_for_older_command", seq=entry.seq, kind=entry.kind)
            return True
        return False

    def _next_push_key(self) -> str:
        n = self._push_key_n + 1
        self._push_key_n = n
        return f"push:{n}"

    # ── The fast side ──────────────────────────────────────────────────────

    @callback
    def _fire_command_event(self, entry: PendingCommand, event_code: int) -> None:
        """Our own command, confirmed by its push: its automation event is
        fired now, from our own command log ("... by Home Assistant", with
        the person
        who pressed), stamped at the command's ack. `event_code` is the app
        type the push carried, moving the commanded way
        (`link_push._push_moves_for` has just tested it).

        The command is marked `written` (its fast event fired) and stays
        pending until a record is matched to it or it is superseded: its
        record, when a page brings it, writes the row "by Home Assistant" at the ack
        and fires no second event (`_take_records`). Then the entities
        re-read, once."""
        entry.written = True
        self._fire_fast(FastChange(
            locked=entry.locked, open_type=event_code, at=entry.ack_utc,
            stamped_at="ack", key=self._next_push_key(),
            pwd_id=0, kind=entry.kind, presser=entry.pressed_by))
        self._save_waiting()
        self._fire()

    @callback
    def _fire_fast(self, change: FastChange) -> None:
        """Hand a fast change to the fast listeners (the Apple Home trigger)
        and to Dispatch, which fires the automation event (`_hand_change`)."""
        self._tell_fast(change)
        self._hand_change(change)

    @callback
    def _tell_fast(self, change: FastChange) -> None:
        """Hand a fast change to the fast listeners (the Apple Home trigger),
        at once."""
        for cb in list(self._fast_listeners):
            try:
                cb(change)
            except Exception:  # noqa: BLE001 - a listener never stops the push
                _LOGGER.debug("%s: a fast listener raised", self.name, exc_info=True)

    @callback
    def _hand_change(self, change: FastChange, *,
                     person: tuple[int | None, str | None] | None = None) -> None:
        """Hand a fast change to the lock's Dispatch (`dispatch.py`), which
        fires its automation event and notifies the phones: at once, or after
        its wait for the name. A change made before setup has finished (a
        push during setup) is kept there and sent at the attach
        (`Dispatch.attach`, LC-97y). A link with no Dispatch hands nothing
        on."""
        dispatch = self.dispatch
        if dispatch is None:
            return
        try:
            dispatch.change(change, person)
        except Exception:  # noqa: BLE001 - the push's own work goes on
            # What follows still runs: an unlock push ends a waiting Home
            # Assistant auto-lock (`_push_unlock_counts`), and our command's
            # waiting list is saved.
            _LOGGER.warning("%s: a push's automation event was not fired",
                            self.name, exc_info=True)

    @callback
    def add_fast_listener(self, cb: Callable[[FastChange], None]) -> CALLBACK_TYPE:
        """Join the fast changes (the Apple Home trigger only): each push
        change and each push-confirmed command of ours, at the push or the
        ack. Returns the remover."""
        self._fast_listeners.append(cb)

        def remove() -> None:
            if cb in self._fast_listeners:
                self._fast_listeners.remove(cb)

        return remove

    @callback
    def attach_publisher(self, publish: Callable[[ActivityRecord], None]) -> CALLBACK_TYPE:
        """Setup: the entry's publisher joins the record listeners, and the
        lock's Dispatch is told setup has finished: every fast change made
        before this (a push during setup, someone else's or our own
        command's) goes out now, once, oldest first, stamped at its push or
        its ack as it would have been then (`Dispatch.attach`), and the name
        reads due before it are asked. A setup that fails before this hands
        nothing on (LC-97y). From here the 6-minute read may run: armed now
        for a push the restored times show unread (nothing is read before
        this: a read moves the bookmark, and nobody would write its rows)."""
        remove = self.add_activity_listener(publish)
        self._publisher_attached = True
        if self.dispatch is not None:
            self.dispatch.attach()
        self._sync_unread_push_timer()
        return remove

    # ── The slow side: the records (rework #62) ────────────────────────────

    def record_fires_event(self, act: ActivityRecord) -> bool:
        """Whether this record, handed to the publisher now, fires the
        automation event as well as its Logbook row (`_take_records`, step 3)."""
        return act.event_id not in self._quiet_records

    def _take_records(self, out: list[ActivityRecord], trigger: str, newest: int,
                      asked_at: datetime | None = None) -> None:
        """New records, built, are taken (`link_activity._process_page`; the
        advert's live record, `link_advert`, comes the same way).

        In order:

        1. our own commands take their records (`_match_our_records`);
        2. `stale`: the page was asked for before the last push that moved
           the bolt (`_bolt_push_utc`). A stale page sets no bolt;
        3. `pushed` -- a push moved the bolt since the previous
           answered page was asked for (`_page_asked_utc`, before it moves on
           to this page). Then a record that moves the bolt fires no
           automation event, but for one: on a page that is not stale, the
           newest bolt-moving record fires it when it moves the bolt shown. A
           record that moves no bolt fires both events, as before. With no
           push, every record fires both. A record credited to our own
           command whose event fired at its push (`written`, this run) fires
           none, whatever the page. Then Dispatch is shown the page and its
           trigger (`Dispatch.page`): a record may name a change it still
           holds;
        4. a command restored from before a restart that no record of this
           answered page served stops waiting (`asked_at` set: the advert's
           one record ends no wait);
        5. every record is placed in `activity` (`_place_record`), written to
           the logs and handed to every listener, in record order (the
           publisher writes its row, and hands its event to Dispatch unless
           step 3 says no);
        6. the bookmark is saved at `newest`, the newest record of the page
           decides the bolt (`_position_from_records`), and the entities
           re-read; an answered page's `asked_at` becomes `_page_asked_utc`,
           and the 6-minute read's timer is set again from it
           (`_sync_unread_push_timer`).

        Nothing here sends or reads anything on the lock."""
        cursor = self._cursor
        credited = self._match_our_records(out, trigger)
        pushed_at = self._bolt_push_utc
        before = self._page_asked_utc
        stale = asked_at is not None and pushed_at is not None and asked_at < pushed_at
        pushed = pushed_at is not None and (before is None or pushed_at > before)
        # Our own command whose automation event fired at its push (`written`)
        # fires no second one from its record, on whichever page brings it:
        # one after a page that missed the record too, when no push has moved
        # the bolt since. One restored from before a restart is left as it was.
        quiet: set[int] = {number for number, entry in credited.items()
                           if entry.written and not entry.restored}
        if pushed:
            moving = [act for act in out if bolt_locked(act.open_type) is not None]
            shown = self.status.locked if self.status is not None else None
            for act in moving:
                if (act is moving[-1] and not stale
                        and bolt_locked(act.open_type) is not shown):
                    continue
                quiet.add(act.event_id)
        if asked_at is not None:
            for entry in [e for e in self._our_pending if e.restored]:
                self._give_up_our_record(entry.seq, "page", "none")
        dispatch = self.dispatch
        if dispatch is not None:
            try:
                dispatch.page(out, asked_at, trigger)
            except Exception:  # noqa: BLE001 - the page is taken whatever happens here
                _LOGGER.warning("%s: a held automation event was not named",
                                self.name, exc_info=True)
        self._quiet_records = quiet
        try:
            for act in out:
                self._place_record(act)
                # The console's verdict, as for a push: a record of a hidden
                # type, or on a lock with no source (`event_eligible`), is
                # still written to the journal only and fires nothing.
                self.logs("activity", **act.to_log(),
                          event_fired=act.event_id not in quiet)
                for cb in list(self._activity_listeners):
                    cb(act)
        finally:
            self._quiet_records = set()
        if asked_at is not None:
            # Before the bookmark's write below: Home Assistant starts that
            # write at once, so a time set after it was saved one page late,
            # and after a restart the last push looked unread (house check
            # 2026-12-05).
            self._page_asked_utc = asked_at
            self._keep_console_times()
        changed = self._note_waiting()
        if out:
            # The bookmark's own write carries the waiting list with it.
            self._save_cursor_soon(cursor, newest)
            self._position_from_records(out, stale=stale)
            self._fire()
        elif changed or asked_at is not None:
            # A page with nothing new still writes its time (`_save_console_times`).
            self._write_waiting_soon()
        if asked_at is not None:
            # The 6-minute read: this page may have brought the push's
            # record. Cancelled, then armed again only for a push that landed
            # after this page was asked for.
            self._cancel_unread_push_timer()
            self._sync_unread_push_timer()

    def _place_record(self, act: ActivityRecord) -> None:
        """Put a record into `activity`, which is kept in the order the
        changes happened: just after the last entry whose number is lower;
        with no lower number it goes to the front, and into an empty list it
        is simply added."""
        at = 0
        for i, kept in enumerate(self.activity):
            if kept.event_id is not None and kept.event_id < act.event_id:
                at = i + 1
        self.activity.insert(at, act)
        del self.activity[:-ACTIVITY_KEEP]

