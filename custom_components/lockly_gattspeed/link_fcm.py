"""The Cloud Notifications push: the person's name for a change, and the
count of the ones that never came.

Lockly's app notification for a change carries the person and Lockly's own
time stamp, as the lock's Wi-Fi push carries its own (rework #49). The two
are joined, either order, one to one (`link_console.apply_push`, `apply_fcm`
here, `fcm_match.same_change`), and Dispatch is told the person
(`Dispatch.named`). A notification that came first is kept `FCM_PARTNER_S`
for its Wi-Fi push, and still alone at the read after push
(`name_read_after_s`) may ask the name read (`_fcm_read_for_name`;
rulebook § 2, *Two reads may connect for themselves*). Still alone at
`FCM_PARTNER_S`, it may send the phone notification alone
(`_fcm_phone_alone`, `Dispatch.phone_alone`; plan 2026-12-11, part 4). How
long a change's event waits for its name, and what names it, is Dispatch's
(`dispatch.py`).

**The missed-notification count** (rework #66): a Wi-Fi push that moved the
bolt and carried Lockly's stamp is followed, a moment later, by the Cloud
Notifications push about the same change. When `FCM_MISSING_CHANGES` such
changes in a row find no partner within `FCM_PARTNER_S`, while this lock is
served by its account's listener and the listener stays logged in, Home
Assistant is no longer hearing the Lockly Cloud Notification Server for this
lock: `live_options.py` raises the notice (`fcm_notice.py`). The next pairing
clears it. The count is in memory only, so a restart or reload starts it
again.

**Nothing here talks to Lockly or builds a frame.** `_fcm_read_for_name` may
ask the name read (`read_for_name`, `link_activity.py`), which connects for
itself and reads the lock's log. A Cloud
Notifications push never sets the bolt, confirms a command, counts as a push
heard, ends a waiting Home Assistant auto-lock or fires an event of its own.
It is one part of `LocklyLink`, which takes it in as a base class; the Wi-Fi
push it pairs with is taken in by `link_console.py`.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from homeassistant.core import callback

from .const import (
    FCM_MATCH_MS,
    FCM_MISSING_CHANGES,
    FCM_PARTNER_S,
    NAME_READ_AFTER_S,
    PHONE_NAME_LIMIT_S,
)
from .fcm_match import same_change
from .link_errors import _LOGGER


def _cancel_early(item: dict[str, Any]) -> None:
    """Cancel both timers of a Cloud Notifications push that came first."""
    for key in ("timer", "read_timer"):
        if item.get(key) is not None:
            item[key].cancel()
            item[key] = None


class FcmMixin:
    """The pairing, the early pushes' timers, and the missed count.

    State it writes: `_fcm_early` (Cloud Notifications pushes that came
    first), `_fcm_changes` (the stamped Wi-Fi pushes that moved the bolt or
    repeated it, kept by `_fcm_wifi_push` for `link_console.apply_push`; the pairing
    and the trim are here too), `_phone_name_limit_override`
    (`set_phone_name_limit_s`), `_name_read_after_override`
    (`set_name_read_after_s`), and the
    count's: `_fcm_watch`, `_fcm_notice_raise`, `_fcm_notice_clear` (the
    hooks `_LiveOptions` hands in), `_fcm_watch_timers`, `_fcm_missed`,
    `_fcm_missed_gen` and `_fcm_heard_no`. `_init_fcm()` (one call in
    `LocklyLink.__init__`) makes all of them but `_fcm_early` and
    `_fcm_changes`, which are made in `LocklyLink.__init__`.

    State it reads and other parts write: `dispatch` (the lock's
    `dispatch.Dispatch`, set at setup; None on a link with no entry),
    `status`, `caps`, `_publisher_attached` (`link_console.py`),
    `_motor_pending` (the motor's), `_stopping`, and `_loop`, `name` and
    `logs`, which every part uses.

    Host methods it calls: `read_for_name` (`link_activity.py`); and the
    properties `_confirming` (`link_confirm.py`) and `push_wanted`
    (`link_push.py`).
    """

    def _init_fcm(self) -> None:
        """The state this part owns (one call in `LocklyLink.__init__`)."""
        self._fcm_watch_timers: list[Any] = []
        """The missed-notification windows' timers (`link_fcm`, rework #66),
        cancelled at the stop."""
        self._fcm_watch: Callable[[], int | None] | None = None
        """The listener's login generation when this lock is to be counted,
        else None (`_LiveOptions._fcm_watch`, rework #66)."""
        self._fcm_notice_raise: Callable[[int], None] | None = None
        self._fcm_notice_clear: Callable[[], None] | None = None
        """Who raises and clears the missed-notification notice
        (`_LiveOptions`, set by `set_fcm_watch_hooks`)."""
        self._fcm_missed = 0
        """Changes in a row whose Cloud Notifications push never came."""
        self._fcm_missed_gen: int | None = None
        """The login generation the count belongs to."""
        self._fcm_heard_no = 0
        """Bumped at every pairing and every `fcm_heard`: a window that ends
        after a later one says nothing about the server."""
        self._phone_name_limit_override: float | None = None
        """The phone notification's wait for a name, set by the development
        overlay (`link_fcm.set_phone_name_limit_s`); None is
        `PHONE_NAME_LIMIT_S`."""
        self._name_read_after_override: float | None = None
        """The read after push, set by the development overlay
        (`link_fcm.set_name_read_after_s`); None is `NAME_READ_AFTER_S`."""

    @callback
    def apply_fcm(self, locked: bool, stamp_ms: int | None, arrived: datetime,
                  slot: int | None, name: str | None, method: str = "other") -> None:
        """A Cloud Notifications push that named this lock (`fcm_hub.py`):
        which way the bolt went, Lockly's own time stamp in milliseconds (or
        None), when the push arrived, the stored person's slot (or None), the
        person as the push wrote it (or None) and the method its sentence
        gives (`fcm_sentence.parse`, `other` when it gives none).

        Rework #49 joins it with the Wi-Fi push that moved the bolt and tells
        Dispatch the person (`Dispatch.named`): a change still held for its
        name then goes out with it. One that came first is kept
        `FCM_PARTNER_S` for its push, and still alone at the read after push
        (`name_read_after_s`) may ask the name read (`_fcm_read_for_name`).
        It never sets the bolt, confirms a command, counts as a push heard,
        ends a waiting Home Assistant auto-lock or fires an event of its
        own."""
        if self._stopping:
            return
        if stamp_ms is None:
            # Pairs with nothing and is not kept.
            self.logs("fcm_dropped", reason="no_stamp", waited_ms=0)
            return
        if self.dispatch is not None:
            # Paired, alone or skipped: the other direction's pending flag
            # goes (plan 2026-12-11, § 9).
            self.dispatch.notification_heard(bool(locked))
        now = datetime.now(timezone.utc)
        self._fcm_let_go(now)
        arrived = arrived or now
        entry = same_change(bool(locked), stamp_ms, self._fcm_changes, FCM_MATCH_MS)
        if entry is None:
            # Came first: kept for its Wi-Fi push for `FCM_PARTNER_S`.
            # Still alone at the read after push, the name read is asked
            # (`_fcm_read_for_name`).
            item: dict[str, Any] = {"locked": bool(locked), "stamp_ms": stamp_ms,
                                    "arrived": arrived, "person": (slot, name),
                                    "method": method, "timer": None, "read_timer": None}
            item["timer"] = self._loop.call_later(FCM_PARTNER_S, self._fcm_no_partner, item)
            item["read_timer"] = self._loop.call_later(
                self.name_read_after_s, self._fcm_read_for_name, item)
            self._fcm_early.append(item)
            return
        entry["fcm"] = (slot, name)
        self._fcm_paired("mqtt_first", stamp_ms, arrived, entry)
        dispatch = self.dispatch
        if entry["key"] is None or dispatch is None:
            return
        try:
            dispatch.named(entry["key"], slot, name)
        except Exception:  # noqa: BLE001 - the push's own work goes on
            _LOGGER.warning("%s: a push's automation event was not fired",
                            self.name, exc_info=True)

    def _fcm_wifi_push(self, locked: bool, stamp_ms: int, arrived: datetime | None,
                       repeat: bool = False) -> None:
        """A Wi-Fi push that moved the bolt and carried Lockly's stamp
        (`link_console.apply_push`, after its `_fire`): kept for its Cloud
        Notifications push in `_fcm_changes` (`arrived`, now when not given),
        and paired now with one that came first (rework #49). Unpaired, it is
        judged when its window ends (rework #66, `_fcm_watch_change`).

        `repeat`: the push only repeated the bolt shown (a read had shown the
        use first). It is kept for pairing only, so the use's own
        notification pairs with it and never goes out alone (plan
        2026-12-11, § 12): it fires nothing, and is never judged for the
        missed-notification count (a snapshot comes with no notification)."""
        now = datetime.now(timezone.utc)
        self._fcm_let_go(now)
        entry: dict[str, Any] = {"locked": bool(locked), "stamp_ms": stamp_ms,
                                 "arrived": arrived or now, "fcm": None,
                                 "key": None, "repeat": repeat}
        self._fcm_changes.append(entry)
        self._fcm_trim()
        early = same_change(bool(locked), stamp_ms, self._fcm_early, FCM_MATCH_MS)
        if early is not None:
            self._fcm_early[:] = [e for e in self._fcm_early if e is not early]
            _cancel_early(early)
            entry["fcm"] = early["person"]
            self._fcm_paired("fcm_first", early["stamp_ms"], early["arrived"], entry)
        if not repeat:
            self._fcm_watch_change(entry)

    def _fcm_person_for(self, locked: bool, stamp_ms: int | None,
                        key: str) -> tuple[int | None, str | None] | None:
        """`link_console.push_action` handed this push's change over under
        `key`: the change kept for it (`_fcm_entry`, this direction and this
        stamp) takes the key, so its Cloud Notifications push finds the change
        handed over. The person of the Cloud Notifications push already
        paired with it, else None (no change kept, or none paired yet)."""
        entry = self._fcm_entry(locked, stamp_ms)
        if entry is None:
            return None
        entry["key"] = key
        return entry["fcm"]

    def _fcm_paired(self, order: str, stamp_ms: int, arrived: datetime,
                    entry: dict[str, Any]) -> None:
        """A Cloud Notifications push (its `stamp_ms`, `arrived`) paired with
        the Wi-Fi push's `entry`: `fcm_paired` written (`order`: which came
        first; each gap is the notification's minus the push's), and the
        watch told (`_fcm_watch_paired`)."""
        self.logs("fcm_paired", order=order, stamp_gap_ms=stamp_ms - entry["stamp_ms"],
                  arrival_gap_ms=round((arrived - entry["arrived"]).total_seconds() * 1000),
                  locked=entry["locked"], repeat=bool(entry.get("repeat")))
        self._fcm_watch_paired()

    # ── The Cloud Notifications push (rework #49) ──────────────────────────

    @property
    def phone_name_limit_s(self) -> float:
        """How long a held change's phone notification may wait for its
        name: `PHONE_NAME_LIMIT_S` (30 s), unless the development overlay
        set another number for this install (`set_phone_name_limit_s`).
        Dispatch reads it when it holds a change."""
        override = self._phone_name_limit_override
        return PHONE_NAME_LIMIT_S if override is None else override

    @callback
    def set_phone_name_limit_s(self, seconds: float | None, by: str = "dev") -> None:
        """Development only (owner, 2026-12-05: "Make the wait for push
        notification 30s be adjustable dev overlay instead."): the overlay's
        *Phone notification name wait* number. None goes back to
        `PHONE_NAME_LIMIT_S`. A change is written (`phone_name_limit_changed`).
        It applies from the next held change, never to a wait already
        running. Nothing in the published integration calls it."""
        old = self.phone_name_limit_s
        self._phone_name_limit_override = None if seconds is None else float(seconds)
        new = self.phone_name_limit_s
        if new != old:
            self.logs("phone_name_limit_changed", old_s=old, new_s=new, by=by,
                      constant=seconds is None)

    @property
    def name_read_after_s(self) -> float:
        """The read after push: how long after the first of the pair (the
        Wi-Fi push, Lockly's notification) the name read is asked when the
        other has not come. `NAME_READ_AFTER_S` (0.5 s), unless the
        development overlay set another number for this install
        (`set_name_read_after_s`). Read when a push or a notification starts
        its timer, by Dispatch and by `apply_fcm`."""
        override = self._name_read_after_override
        return NAME_READ_AFTER_S if override is None else override

    @callback
    def set_name_read_after_s(self, seconds: float | None, by: str = "dev") -> None:
        """Development only (owner, 2026-12-06, rework #88: "I want dev
        adjustable on read after push"): the overlay's *Read after push*
        number. None goes back to `NAME_READ_AFTER_S`. A change is written
        (`name_read_after_changed`). It applies from the next push or
        notification, never to a timer already running. Nothing in the
        published integration calls it."""
        old = self.name_read_after_s
        self._name_read_after_override = None if seconds is None else float(seconds)
        new = self.name_read_after_s
        if new != old:
            self.logs("name_read_after_changed", old_s=old, new_s=new, by=by,
                      constant=seconds is None)

    def _fcm_let_go(self, now: datetime) -> None:
        """Drop the changes older than `FCM_PARTNER_S` whose event is not
        held. One whose event Dispatch still holds for its name is never
        dropped, so a Cloud Notifications push that comes late inside that
        wait still finds it."""
        partner = timedelta(seconds=FCM_PARTNER_S)
        self._fcm_changes[:] = [e for e in self._fcm_changes
                                if self._fcm_held(e) or now - e["arrived"] <= partner]
        self._fcm_trim()

    def _fcm_held(self, entry: dict[str, Any]) -> bool:
        """Whether Dispatch still holds this change's event for its name."""
        dispatch = self.dispatch
        return dispatch is not None and dispatch.holds(entry["key"])

    def _fcm_trim(self) -> None:
        """Keep at most 8 of the changes whose event is not held, the newest;
        one whose event is held is never trimmed."""
        free = [e for e in self._fcm_changes if not self._fcm_held(e)]
        # A bound on memory, not a timing.
        extra = free[:-8]
        if extra:
            self._fcm_changes[:] = [e for e in self._fcm_changes
                                    if not any(e is x for x in extra)]

    def _fcm_entry(self, locked: bool, stamp_ms: int | None) -> dict[str, Any] | None:
        """This push's change in `_fcm_changes`: the one with this direction
        and this stamp, or None (a push with no stamp)."""
        if stamp_ms is None:
            return None
        for entry in reversed(self._fcm_changes):
            if entry["locked"] is locked and entry["stamp_ms"] == stamp_ms:
                return entry
        return None

    @callback
    def _fcm_no_partner(self, item: dict[str, Any]) -> None:
        """A Cloud Notifications push that came first found no Wi-Fi push
        within `FCM_PARTNER_S`: it is let go, and may send the phone
        notification alone (`_fcm_phone_alone`)."""
        self._fcm_early[:] = [e for e in self._fcm_early if e is not item]
        item["timer"] = None
        _cancel_early(item)
        if self._stopping:
            return
        self.logs("fcm_dropped", reason="no_partner", waited_ms=round(FCM_PARTNER_S * 1000))
        self._fcm_phone_alone(item)

    def _fcm_phone_alone(self, item: dict[str, Any]) -> None:
        """The phone notification without the Wi-Fi push (owner, 2026-12-11:
        "The phone notification should be able to go out without mqtt"):
        Dispatch is asked (`Dispatch.phone_alone`, which checks its own
        state) only when no command of ours is in flight, and the bolt is
        known and shown the other way from the notification (plan 2026-12-11,
        4.3). Nothing is read, sent to the lock or set here."""
        dispatch = self.dispatch
        if dispatch is None:
            return
        if self._confirming or self._motor_pending:
            return
        status = self.status
        if status is None or status.locked is item["locked"]:
            return
        try:
            dispatch.phone_alone(item["locked"], item["person"],
                                 item["method"], item["arrived"])
        except Exception:  # noqa: BLE001 - the notification's own work goes on
            _LOGGER.warning("%s: a phone notification was not sent", self.name,
                            exc_info=True)

    @callback
    def _fcm_read_for_name(self, item: dict[str, Any]) -> None:
        """A Cloud Notifications push that came first is still alone at the
        read after push (`name_read_after_s`): the name read is asked, so
        the lock's record brings the change itself (it sets the bolt, fires
        the event and writes the row, as a record does with no push), only
        when all of these hold (plan 2026-12-05 § 2.4): it names a person
        other than the admin; the bolt shown is known and not already where
        it says; no command of ours is
        in flight; and the lock's Wi-Fi push is enabled. A Wi-Fi push that
        lands after it repeats the bolt shown and fires nothing more.
        Nothing is read before setup has attached the publisher (plan § 2.3,
        R-P2-2): a read then moves the bookmark with nobody to write its
        rows, so a notification during setup asks no read."""
        item["read_timer"] = None
        if (self._stopping or not self._publisher_attached
                or not any(e is item for e in self._fcm_early)):
            return
        slot, name = item["person"]
        if slot == 0 or (slot is None and name is None):
            return
        status = self.status
        if status is None or status.locked is item["locked"]:
            return
        if self._confirming or self._motor_pending:
            return
        if not self.push_wanted:
            return
        self.read_for_name("notification_only", None)

    def _fcm_halt(self) -> None:
        """The stop (`LocklyLink.async_stop`, at unload and when setup
        fails): every early push's timer is cancelled, and Dispatch drops
        every held event (`Dispatch.halt`). A held event is not published."""
        if self.dispatch is not None:
            self.dispatch.halt()
        for item in self._fcm_early:
            _cancel_early(item)
        self._fcm_early.clear()
        self._fcm_watch_halt()  # the missed-notification windows (#66)

    def set_fcm_watch_hooks(
        self,
        watch: Callable[[], int | None] | None,
        raise_notice: Callable[[int], None] | None,
        clear_notice: Callable[[], None] | None,
    ) -> None:
        """Who says whether this lock is counted, and who raises and clears
        the notice (`_LiveOptions`)."""
        self._fcm_watch = watch
        self._fcm_notice_raise = raise_notice
        self._fcm_notice_clear = clear_notice

    def _fcm_watch_generation(self) -> int | None:
        watch = self._fcm_watch
        if watch is None:
            return None
        caps = self.caps
        if caps is not None and not caps.supports_82_cmd:
            # An older lock's notifications are dropped by design (`fcm_hub`).
            return None
        try:
            return watch()
        except Exception:  # noqa: BLE001 - the count never costs the push
            return None

    @callback
    def _fcm_watch_change(self, entry: dict[str, Any]) -> None:
        """A change kept for its Cloud Notifications push (`_fcm_wifi_push`),
        after any pairing with one that came first: unpaired, it is judged
        when its window ends."""
        if entry.get("fcm") is not None or self._stopping:
            return
        generation = self._fcm_watch_generation()
        if generation is None:
            return
        handle = self._loop.call_later(
            FCM_PARTNER_S, self._fcm_window_ended, entry, generation, self._fcm_heard_no)
        self._fcm_watch_timers.append(handle)
        entry["watch_timer"] = handle

    @callback
    def _fcm_window_ended(self, entry: dict[str, Any], generation: int, heard_no: int) -> None:
        handle = entry.pop("watch_timer", None)
        self._fcm_watch_timers[:] = [h for h in self._fcm_watch_timers if h is not handle]
        if entry.get("fcm") is not None or self._stopping:
            return
        if heard_no != self._fcm_heard_no:
            # A later change paired (or the server sent something) inside
            # this window: the count already started again after it.
            return
        now = self._fcm_watch_generation()
        if now is None or now != generation:
            # Out of the hub, or the listener dropped or logged in again since
            # this change: it says nothing about the server.
            self._fcm_missed = 0
            self._fcm_missed_gen = now
            return
        if self._fcm_missed_gen != generation:
            self._fcm_missed = 0
            self._fcm_missed_gen = generation
        self._fcm_missed += 1
        if self._fcm_missed < FCM_MISSING_CHANGES:
            return
        changes, self._fcm_missed = self._fcm_missed, 0
        raise_notice = self._fcm_notice_raise
        if raise_notice is not None:
            raise_notice(changes)

    @callback
    def fcm_heard(self) -> None:
        """The server sent something about this lock that pairs with nothing
        (a sentence the parser does not know): it is sending, so the count
        starts again (`fcm_hub`)."""
        self._fcm_missed = 0
        self._fcm_heard_no += 1

    @callback
    def _fcm_watch_paired(self) -> None:
        """A Cloud Notifications push paired with its change: the count starts
        again and a notice that is up goes."""
        self._fcm_missed = 0
        self._fcm_heard_no += 1
        clear_notice = self._fcm_notice_clear
        if clear_notice is not None:
            clear_notice()

    def _fcm_watch_halt(self) -> None:
        """At the stop: every window's timer is cancelled."""
        for handle in self._fcm_watch_timers:
            handle.cancel()
        self._fcm_watch_timers.clear()
