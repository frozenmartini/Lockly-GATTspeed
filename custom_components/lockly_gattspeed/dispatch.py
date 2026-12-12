"""Dispatch: what goes out for a lock or unlock (rework #69, #70).

For each lock or unlock a lock's entry hears of, Dispatch produces two
things, and it is the only place either is produced:

- the **automation event**, `lockly_gattspeed_event`;
- the **phone notification**, "Front Door: Mary unlocked by PIN pad", sent
  through Home Assistant's mobile app to the phones chosen for this lock.

It is one object per lock (`link.dispatch`), made at setup before anything
can push, and it stands outside the link's console as the Logbook's rows do
(`row_hold.py`). It sends nothing to the lock, reads nothing from it, and
never touches the bolt or the log's bookmark.

**What it is told.** Four things, by the console (`link_console.py`) except
where a line names another sender:

- `change`: a lock or unlock happened (a Wi-Fi push, or our own command
  confirmed by its push);
- `named`: Lockly's notification named that change (`link_fcm.py`);
- `page`: a page of the lock's records came;
- `record`: one record of that page fires its own event (the entry's
  publisher, `activity_publisher._activity_publisher`).

**The wait for the name** (rework #69; owner, 2026-12-05). A change that is
someone else's, by a method that names a person (PIN pad, Fingerprint,
Face ID, RFID card, eBadge, Alexa, Google: `fcm_names`), that came with no
name, is held. Its
two outputs, the event and the phone notification, each go out once:

- with the name, as soon as Lockly's notification or the lock's own record
  names it;
- at the read after push (`link.name_read_after_s`, `NAME_READ_AFTER_S`
  0.5 s unless a development install set another), the name read is asked:
  the link reads the lock's log, on the open link or by connecting for it
  (`link.read_for_name`), and asks once more 1 s later (`NAME_READ_AGAIN_S`)
  when that read did not start or its page held no record of the type;
- the event goes out with no name at 4 s (`EVENT_NAME_LIMIT_S`); the phone
  notification waits for the read's end, `link.phone_name_limit_s` (30 s) at
  most; a read that gives up sends both at once, with no name.

**The name heard at the door** (owner, 2026-12-10, for these uses only:
it overrules N2-20 and N2-22, which had the automation event never wait for
this name). The lock records nobody for the thumbturn, a key, a Home Key tap
or a lock button. On a lock the Paddock follows (`link._row_namer`), with a
GATTspeed Sidecar at its door, such a use by someone else asks the namer who
was heard at the door, the same question the held Logbook entries ask
(`row_hold.py`): the event and the phone notification go out together, once,
with that name, when the namer's moment has passed (`HEARD_MARGIN_S` after
it, at most `EVENT_NAME_LIMIT_S` from the ask): about 0.5 s after a push.
Nobody heard, or the namer still waiting at the second ask, sends it with no
name. This wait is not the wait for the name above: it asks no name read,
holds nothing `holds()` sees, and is touched neither by Lockly's notification
nor by a page of records. A stop or an unload during it sends nothing.

Everything else goes out at once. The bolt shown, the Logbook's rows and
everything else of the push never wait.

**The phone notification without the Wi-Fi push** (owner, 2026-12-11: "The
phone notification should be able to go out without mqtt"; plan 2026-12-11,
part 4). Lockly's notification still alone at `FCM_PARTNER_S` asks
`phone_alone` (`link_fcm._fcm_phone_alone`): the phone notification alone
goes out, by the method its sentence gives, with no event, no hand-over, no
bolt, no Logbook row, no command and no read, when the bolt is known and
shown the other way (plan 4.3). A change or record of that
direction already waiting for its name takes it at once; otherwise that
direction's pending flag is set: the next change or record in that direction to arrive takes
it (at its arrival, so a use the other way while it waits for its name cannot
clear it first), and its phone goes out with no notification, once (`phone:
sent_alone_before`); any going out in the other direction, or a Cloud
Notification of the other direction (`notification_heard`), clears it. No
timer and no window.

**The automation types** (`automation_feed.py`, owner 2026-12-10). Each
going out whose event fires and that moved the bolt is handed to the
editor's Lockly types as one record, after the phone notification is
scheduled, inside its own guard: a hand-over that fails stops nothing.
The failed lock's own record of a jam of our lock (`link.jam_own_record`) is
handed to none of them (owner, 2026-12-10); its event fires as before.

**The two boxes.** Each going out has a *method* (`method_of`: keypad,
fingerprint, the thumbturn, our own command, ...), and each method has two
boxes: one for the event, one for the phone notification. The event box is
on and the phone box off until set. They are stored with the chosen phones
in the lock entry's options, and `settings` is the only reader, so the place
a person sets them can change without anything here changing.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
import logging
import time
from typing import Any

from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .activity import (  # noqa: F401 - the method tables are read through `dispatch` too
    _OUR_METHODS,
    _TYPE_METHODS,
    AUTO_USER,
    HIDDEN_TYPES,
    LOCK_BUTTONS,
    METHOD_WORDS,
    METHODS,
    ActivityRecord,
    FastChange,
    bolt_locked,
    describe,
    fcm_names,
    first_name,
    hand_named_type,
    method_of,
    sentence,
)
from .automation_feed import door_record, send
from .const import (
    CONF_DISPATCH_BOXES,
    CONF_NOTIFY_PHONES,
    DOMAIN,
    EVENT_NAME_LIMIT_S,
    EVENT_TYPE,
    HEARD_MARGIN_S,
    NAME_READ_AFTER_S,
    NAME_READ_AGAIN_S,
    PHONE_NAME_LIMIT_S,
    last_used_by_unique_id,
    logbook_device_key,
    logbook_unique_id,
)
from .logbook_eligibility import event_eligible
from .proto.access_log import PWD_ID_NONE, event_name
from .row_hold import EVENT_HOMEASSISTANT_STOP, Answer

_LOGGER = logging.getLogger(__name__)

EVENT, PHONE = "event", "phone"
"""The two boxes of a method, and the two outputs of a change."""
BOTH: tuple[str, str] = (EVENT, PHONE)

BOX_DEFAULT: tuple[bool, bool] = (True, False)
"""(event, phone) until set: the event fires as it always has, and no phone
is notified."""

_PERSON_METHODS = frozenset(
    {m for m, types in _TYPE_METHODS if any(fcm_names(t) for t in types)} | {"app"})
"""The methods that name a person (`fcm_names` types, and the app): a phone
notification alone that names a person with no method (`other`) goes out
when any of their phone boxes is on (plan 2026-12-11, 4.5)."""

_EARLY_KEEP = 32
"""How many changes made before the attach are kept; a bound on memory."""
_NAMED_KEEP = 32
"""How many record numbers that named a held change are remembered."""
_WARN_EVERY_S = 60.0
"""A phone notification that could not be sent is said in Home Assistant's
log at most this often."""


def place_on_logbook(hass: Any, entry: Any, link: Any, data: dict) -> None:
    """Put the Logbook's entity and device on an event's data, and nothing of
    the lock's (owner, 2026-09-23): a device page shows lines for its own
    entities and its own device id. Without either the event still fires,
    under no device."""
    if (entity_id := er.async_get(hass).async_get_entity_id(
            "sensor", DOMAIN, logbook_unique_id(link.address))) is not None:
        data["entity_id"] = entity_id
    if (device := dr.async_get(hass).async_get_device_by_identifier(
            (DOMAIN, logbook_device_key(link.address)), entry.entry_id)) is not None:
        data["device_id"] = device.id


def event_data(hass: Any, entry: Any, link: Any, *, user: str | None, message: str | None,
               fields: dict[str, Any], stamped_at: str, at_record_time: bool) -> dict:
    """The automation event's data: who and what, the record's fields, where it shows on the
    Logbook, and how it was stamped. The one place its keys are chosen."""
    data = {"entry_id": entry.entry_id, "lock_name": link.name, "user": user, "message": message,
            **fields}
    place_on_logbook(hass, entry, link, data)
    data["fired_at_record_time"] = at_record_time
    data["stamped_at"] = stamped_at
    return data


@dataclass
class _Held:
    """A change whose outputs wait for the name."""

    change: FastChange
    phone_limit_s: float
    """The phone notification's limit, read when the change was held: a new
    number applies from the next change."""
    waiting: set[str] = field(default_factory=lambda: {EVENT, PHONE})
    """The outputs not sent yet."""
    asks: int = 0
    """How many name reads were asked for it (two at most)."""
    reading: bool = False
    """Its last ask started and has not ended: the next page of a name read
    is its page, and a give-up ends its wait."""
    ask_due: bool = False
    """Its read after push came before setup attached the publisher: the
    attach asks."""
    timers: list[asyncio.TimerHandle] = field(default_factory=list)


@dataclass(frozen=True)
class _HeardAct:
    """A change as the namer reads a record: its type, its arrival as the
    stamp, `push` as the frame (the namer places the lock's move
    `PUSH_STAMP_LAG_S` before the arrival) and no read."""

    open_type: int
    when_utc: str
    frame: str = "push"
    pulled_at: str | None = None


@dataclass
class _Heard:
    """A going out that waits for the name heard at the door: a change, or a
    record with its event data."""

    act: Any
    """What the namer is asked about: the change's `_HeardAct`, or the record."""
    asked_at: datetime
    change: FastChange | None = None
    record: tuple[ActivityRecord, dict, float | None, str | None] | None = None
    """(the record, its event data, its `time_fired`, ours)."""
    timer: asyncio.TimerHandle | None = None
    alone_before: bool = False
    """The record's phone notification already went out alone: it took the
    pending flag at its arrival (`_take_alone`). A change's is by its key."""


class Dispatch:
    """One lock's automation event and phone notification."""

    def __init__(self, hass: Any, entry: Any, link: Any,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self.hass = hass
        self.entry = entry
        self.link = link
        self._now = now
        self._held: dict[str, _Held] = {}
        """key (`push:<n>`) -> the change held under it."""
        self._named_records: list[int] = []
        """The numbers of the records that named a held change: each fires no
        event of its own."""
        self._attached = False
        self._early: list[tuple[FastChange, str, int | None, tuple[str, ...]]] = []
        """What went out before the attach, oldest first: the change, how it
        went, how long it waited and which outputs."""
        self._ended = False
        """Home Assistant is stopping: nothing goes out any more."""
        self._warned_at = 0.0
        self._heard: dict[str | int, _Heard] = {}
        """The goings out that wait for the name heard at the door: by the
        change's key (`push:<n>`) or the record's number."""
        self._handover_warned = False
        """A failed hand-over to the automation types was said in Home
        Assistant's log: it is said once."""
        self._sent_alone: dict[bool, bool] = {True: False, False: False}
        """Per direction (`locked`): a phone notification went out alone
        (`phone_alone`) and no change or record in that direction has taken
        it since. The next one to arrive takes it (`_take_alone`); any going
        out in the other direction, and a Cloud Notification of the other
        direction (`notification_heard`), clears it."""
        self._alone_keys: set[str] = set()
        """The changes (by key) that took the pending flag at their arrival:
        their phone notification already went out alone, and goes out no
        more."""

    # ── Setup and stop ────────────────────────────────────────────────────

    @callback
    def async_start(self) -> Callable[[], None]:
        """Listen for Home Assistant's stop: what is held is dropped, so no
        timer notifies a phone during a shutdown. Returns the remover."""
        @callback
        def _at_stop(_event: Any) -> None:
            self._ended = True
            self.halt()

        return self.hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, _at_stop)

    @callback
    def attach(self) -> None:
        """Setup has finished: every output that went out before this is
        sent now, once, oldest first, stamped at its push or its ack as it
        would have been then. Then the name read is asked for each change
        still held whose read after push has passed (nothing is read before this: a
        read moves the log's bookmark, and nobody would write its rows). A
        setup that fails never gets here, and hands nothing on."""
        self._attached = True
        early, self._early = self._early, []
        for change, by, waited_ms, outputs in early:
            # Guarded each: one that raises neither fails setup nor loses the rest.
            self._out_change(change, by, waited_ms, outputs)
        for held in list(self._held.values()):
            if held.ask_due:
                held.ask_due = False
                self._ask(held.change.key)

    @callback
    def halt(self) -> None:
        """The link's stop, and Home Assistant's: every wait is cancelled and
        what is held or kept is dropped. Nothing goes out for it."""
        for held in self._held.values():
            _cancel(held)
        self._held.clear()
        for heard in self._heard.values():
            if heard.timer is not None:
                heard.timer.cancel()
        self._heard.clear()
        self._early.clear()
        self._alone_keys.clear()

    # ── What the console tells it ─────────────────────────────────────────

    @callback
    def change(self, change: FastChange,
               person: tuple[int | None, str | None] | None = None) -> None:
        """A lock or unlock happened. `person`: Lockly's notification came
        first and is already in, as (slot, name); the change goes out at once
        with it. Otherwise a change that names a person is held for its name
        (`_wants_name`), and everything else goes out at once."""
        if self._ended or change.open_type in HIDDEN_TYPES:
            return
        if self._take_alone(change.locked):
            self._alone_keys.add(change.key)
        if person is not None:
            if self._wants_name(change):
                # Only a change that would have been held writes its wait: a
                # lock with no source, or one neither output wants, waits
                # for nothing (`fcm_name_wait`).
                self._wait_ended(0, _person_result(person), BOTH)
            self._out_change(_with_person(change, person), "notification", 0)
            return
        if self._hears(change.open_type, change.kind):
            self._hear(change.key, _HeardAct(open_type=change.open_type,
                                             when_utc=change.at.isoformat()), change=change)
            return
        if not self._wants_name(change):
            self._out_change(change, "push", None)
            return
        limit = getattr(self.link, "phone_name_limit_s", PHONE_NAME_LIMIT_S)
        after = getattr(self.link, "name_read_after_s", NAME_READ_AFTER_S)
        held = _Held(change=change, phone_limit_s=float(limit))
        self._held[change.key] = held
        since = (self._now() - change.at).total_seconds()
        loop = self.hass.loop
        key = change.key
        held.timers += [
            loop.call_later(max(0.0, after - since), self._first_ask, key),
            loop.call_later(max(0.0, EVENT_NAME_LIMIT_S - since), self._event_limit, key),
            loop.call_later(max(0.0, held.phone_limit_s - since), self._phone_limit, key),
        ]

    def _wants_name(self, change: FastChange) -> bool:
        """Whether this change is held for its name: someone else's
        (`kind` None), by a method that names a person (`fcm_names`), on a
        lock where an event can fire (`event_eligible`), and wanted by one
        of its outputs at least (the event box on, or the phone box on with a
        phone chosen)."""
        if change.kind is not None or not fcm_names(change.open_type):
            return False
        if not event_eligible(self.link):
            return False
        event_on, phone_on = self.box(method_of(change.open_type))
        return event_on or (phone_on and bool(self.phones()))

    def holds(self, key: str | None) -> bool:
        """Whether the change with this key still waits for its name, for
        either output."""
        return key is not None and key in self._held

    @callback
    def named(self, key: str, slot: int | None, name: str | None) -> None:
        """Lockly's notification named the change with this key: every
        output not sent yet goes out, with the person, or with no name when
        the notification names nobody. One no longer held is left as it
        went."""
        held = self._held.get(key)
        if held is None:
            return
        self._send_waiting(held, _person_result((slot, name)), "notification",
                           _with_person(held.change, (slot, name)))

    @callback
    def page(self, out: list[ActivityRecord], asked_at: datetime | None,
             trigger: str | None = None) -> None:
        """A page of the lock's records came, oldest first. A held change is
        named by its own record: only on a page asked after the change
        arrived (`asked_at`; the advert's one record by when it was heard),
        and counting from the newest, so the newest held change of a type
        takes the newest record of that type. A record with nobody in its
        slot sends the change with no name. Either way the record fires no
        event of its own (`record`).

        A page with no record of the type ends no wait: it may have beaten
        the lock's own record. When it is the change's own name read's page
        (`trigger` `name`, asked after the change, while its ask runs), the
        read is asked once more, 1 s later, if this was its first."""
        if not self._held:
            return
        name_page = trigger == "name" and asked_at is not None
        for open_type in {h.change.open_type for h in self._held.values()}:
            records = [act for act in reversed(out) if act.open_type == open_type]
            asked = asked_at or (_heard_at(records[0]) if records else None)
            if asked is None:
                continue
            helds = sorted((h for h in self._held.values()
                            if h.change.open_type == open_type and h.change.at < asked),
                           key=lambda h: h.change.at, reverse=True)
            for held, act in zip(helds, records):
                self._named_records.append(act.event_id)
                del self._named_records[:-_NAMED_KEEP]
                if act.pwd_id == PWD_ID_NONE:
                    self._send_waiting(held, "record_no_person", "record", held.change)
                else:
                    self._send_waiting(held, "record", "record",
                                       replace(held.change, pwd_id=act.pwd_id))
            if not name_page:
                continue
            for held in helds[len(records):]:
                if held.reading:
                    held.reading = False
                    self._ask_again(held)

    @callback
    def record(self, act: ActivityRecord, data: dict, time_fired: float | None,
               ours: str | None) -> None:
        """A record fires its own event (the console's verdict,
        `link.record_fires_event`), with the data its Logbook row has. One
        that named a held change fires nothing: that change's event is its
        event."""
        if self._ended or act.event_id in self._named_records:
            return
        try:
            method = method_of(act.open_type, ours)
            if self._hears(act.open_type, ours):
                alone = self._take_alone(bolt_locked(act.open_type))
                self._hear(act.event_id, act, record=(act, data, time_fired, ours),
                           alone_before=alone)
                return
            # The failed lock's own record (a jam of our lock) moves no bolt
            # for the automation types (owner, 2026-12-10): no hand-over.
            jam = _jam_own_record(self.link, act)
            locked = None if jam else bolt_locked(act.open_type)
            self._go_out(method, data, time_fired,
                         what="record", by="record", waited_ms=None, outputs=BOTH,
                         locked=locked, jam=jam, alone_before=self._take_alone(locked))
        except Exception:  # noqa: BLE001 - the record's row is written whatever happens here
            _LOGGER.warning("%s: a record's automation event was not fired",
                            self.link.name, exc_info=True)

    # ── The phone notification without the Wi-Fi push ─────────────────────

    @callback
    def notification_heard(self, locked: bool) -> None:
        """A Cloud Notification of this direction came (paired, alone or
        skipped): the other direction's pending flag is cleared (plan
        2026-12-11, § 9)."""
        self._sent_alone[not bool(locked)] = False

    def _take_alone(self, locked: bool | None) -> bool:
        """A change or record of this direction arrived: whether its phone
        notification already went out alone. That direction's pending flag
        is taken now, at the arrival, once: a use the other way going out
        while this one waits for its name can no longer clear it first."""
        if locked is None or not self._sent_alone[bool(locked)]:
            return False
        self._sent_alone[bool(locked)] = False
        return True

    @callback
    def phone_alone(self, locked: bool, person: tuple[int | None, str | None],
                    method: str, arrived: datetime) -> None:
        """Lockly's notification is still alone at `FCM_PARTNER_S`
        (`link_fcm._fcm_phone_alone`, which has checked that no command of
        ours is in flight and that the bolt is known and shown the other
        way): the phone notification alone goes out, through `_go_out` with
        only the phone and no direction, so no event and no hand-over. Not
        after Home Assistant's stop, not on a lock where no event can fire,
        and not before setup has attached: skipped, not kept. When a phone
        went out, that direction's pending flag is set, or taken at once by a
        change or record of that direction still waiting for its name
        (`_claim_waiting`)."""
        if self._ended or not self._attached or not event_eligible(self.link):
            return
        slot, name = person
        named = slot is not None or bool(name)
        if method == "hardware_autolock":
            user = AUTO_USER
        else:
            user = (first_name(slot, self.link.user_names) if slot is not None else None) or name
        verb = "locked" if locked else "unlocked"
        message = verb if method == "other" else f"{verb} by {METHOD_WORDS[method]}"
        if method == "other" and named:
            phone_on = any(self.box(m)[1] for m in _PERSON_METHODS)
        else:
            phone_on = self.box(method)[1]
        data = {"lock_name": self.link.name, "user": user, "message": message}
        waited = max(0, round((self._now() - arrived).total_seconds() * 1000))
        self._go_out(method, data, arrived.timestamp(), what="notification_alone",
                     by="notification", waited_ms=waited, outputs=(PHONE,), locked=None,
                     phone_box=phone_on)
        # Only when a phone was there to notify (as `_async_notify` picks
        # them): a notification that reached no phone spends no later one's.
        live = [p for p in self.phones() if self.hass.states.get(p) is not None]
        if phone_on and live and not self._claim_waiting(bool(locked)):
            self._sent_alone[bool(locked)] = True

    def _claim_waiting(self, locked: bool) -> bool:
        """The phone notification alone just went out: a change or record of
        this direction that already arrived and still waits for its name
        (held, or heard at the door) takes the pending flag now, as it would
        have at its arrival, so its own phone notification does not go out
        again. The newest held or heard change first, else a heard record.
        False when none waits: the flag is set for the next to arrive."""
        changes = [h.change for h in self._held.values()
                   if PHONE in h.waiting and h.change.locked is locked]
        changes += [h.change for h in self._heard.values()
                    if h.change is not None and h.change.locked is locked]
        changes = [c for c in changes if c.key not in self._alone_keys]
        if changes:
            self._alone_keys.add(max(changes, key=lambda c: c.at).key)
            return True
        for heard in self._heard.values():
            if heard.record is None or heard.alone_before:
                continue
            act, _data, _time_fired, _ours = heard.record
            if bolt_locked(act.open_type) is locked:
                heard.alone_before = True
                return True
        return False

    # ── The name heard at the door ────────────────────────────────────────

    def _hears(self, open_type: int | None, ours: str | None) -> bool:
        """Whether this going out waits for the name heard at the door:
        someone else's, a thumbturn, key, Home Key or lock-button type
        (`hand_named_type`), on a lock the Paddock names (it has a namer),
        where an event can fire, and wanted by one of its outputs at least
        (as `_wants_name`)."""
        if ours or not hand_named_type(open_type):
            return False
        if getattr(self.link, "_row_namer", None) is None or not event_eligible(self.link):
            return False
        event_on, phone_on = self.box(method_of(open_type))
        return event_on or (phone_on and bool(self.phones()))

    def _ask_namer(self, act: Any) -> Answer:
        """The namer's answer, as the held Logbook entries ask it: a namer
        that is gone is `no_namer`, one that raises `namer_failed`, and both
        send the going out with no name."""
        namer = getattr(self.link, "_row_namer", None)
        if namer is None:
            return Answer("not_applicable", reason="no_namer")
        try:
            return namer(act, ours=None, slot_named=False)
        except Exception:  # noqa: BLE001 - a name never stops the event
            return Answer("not_applicable", reason="namer_failed")

    def _hear(self, key: str | int, act: Any, *, change: FastChange | None = None,
              record: tuple | None = None, alone_before: bool = False) -> None:
        """Ask who was heard at the door: the answer goes out now, or after
        one timer to the namer's moment (plus `HEARD_MARGIN_S`, at most
        `EVENT_NAME_LIMIT_S` from now), which asks once more."""
        heard = _Heard(act=act, asked_at=self._now(), change=change, record=record,
                       alone_before=alone_before)
        answer = self._ask_namer(act)
        if answer.kind != "wait" or answer.expired or answer.until is None:
            self._heard_out(heard, answer)
            return
        older = self._heard.pop(key, None)
        if older is not None:
            # The same record number again (a log-number restart): the older
            # goes out now, unnamed, never overwritten. Its own answer, not
            # the newer record's: `dispatch_heard` says why it went.
            if older.timer is not None:
                older.timer.cancel()
            self._heard_out(older, Answer("not_applicable", reason="replaced"))
        until_s = (answer.until - heard.asked_at).total_seconds() + HEARD_MARGIN_S
        delay = max(0.0, min(until_s, EVENT_NAME_LIMIT_S))
        heard.timer = self.hass.loop.call_later(delay, self._heard_due, key)
        self._heard[key] = heard

    @callback
    def _heard_due(self, key: str | int) -> None:
        """The namer's moment has passed: ask once more and go out with what
        comes back. Nothing goes out after a stop or an unload (`halt`)."""
        heard = self._heard.pop(key, None)
        if heard is None:
            return
        if heard.timer is not None:
            heard.timer.cancel()
        if self._ended:
            return
        self._heard_out(heard, self._ask_namer(heard.act))

    def _heard_out(self, heard: _Heard, answer: Answer) -> None:
        """The event and the phone notification go out together, once, with
        the name heard (or none), and `dispatch_heard` says how it went."""
        name = answer.name if answer.kind == "name" else None
        names = tuple(answer.names) if name else ()
        if answer.reason == "namer_failed":
            result = "namer_failed"
        elif answer.kind == "wait":
            result = "still_waiting"
        elif answer.kind != "name":
            result = "not_applicable"
        elif not name:
            result = "nobody"
        else:
            result = "several" if answer.reason == "several" else "named"
        waited = max(0, round((self._now() - heard.asked_at).total_seconds() * 1000))
        self.link.logs("dispatch_heard", waited_ms=waited, result=result,
                       reason=answer.reason, anchor=answer.anchor)
        if heard.change is not None:
            change = heard.change
            if name:
                change = replace(change, heard_name=name, heard_names=names)
            self._out_change(change, "push", waited)
            return
        act, data, time_fired, ours = heard.record
        if name:
            # Dispatch's own copy: the held Logbook entry keeps its own.
            data = {**data, "user": name}
        try:
            self._go_out(method_of(act.open_type, ours), data, time_fired,
                         what="record", by="record", waited_ms=waited, outputs=BOTH,
                         locked=bolt_locked(act.open_type), people=names,
                         alone_before=heard.alone_before)
        except Exception:  # noqa: BLE001 - a timer never raises
            _LOGGER.warning("%s: a record's automation event was not fired",
                            self.link.name, exc_info=True)

    # ── The name read ─────────────────────────────────────────────────────

    @callback
    def _first_ask(self, key: str) -> None:
        """At the read after push, still held: the name read is asked.
        Before setup has attached the publisher nothing is read; the attach
        asks."""
        held = self._held.get(key)
        if held is None or held.asks:
            return
        if not self._attached:
            held.ask_due = True
            return
        self._ask(key)

    @callback
    def _ask(self, key: str) -> None:
        """Ask the link for the name read: on the open link, or by
        connecting for it. One that does not start is asked once more, 1 s
        later."""
        held = self._held.get(key)
        if held is None or held.asks >= 2 or self._ended:
            return
        held.asks += 1
        try:
            started = bool(self.link.read_for_name("push_only", self._read_gave_up,
                                                   ask=held.asks))
        except Exception:  # noqa: BLE001 - the limits still send it
            _LOGGER.debug("%s: the name read was not asked", self.link.name, exc_info=True)
            started = False
        held.reading = started
        if not started:
            self._ask_again(held)

    def _ask_again(self, held: _Held) -> None:
        """The second ask, `NAME_READ_AGAIN_S` (1 s) from now, once per
        change."""
        if held.asks < 2:
            held.timers.append(self.hass.loop.call_later(
                NAME_READ_AGAIN_S, self._ask, held.change.key))

    @callback
    def _read_gave_up(self) -> None:
        """The name read gave up: every output not sent, of every held change
        whose ask was running, goes out with no name."""
        for held in [h for h in self._held.values() if h.reading]:
            self._send_waiting(held, "read_gave_up", "limit", held.change)

    # ── The limits ────────────────────────────────────────────────────────

    @callback
    def _event_limit(self, key: str) -> None:
        """4 s: the event goes out with no name, if it has not. With no phone
        to notify the wait ends here; with one, the phone keeps waiting. The
        event's wait is over either way: a method whose event box is off
        fires nothing now (`dispatch` `event_fired: false`), and a box turned
        on later fires no event long after 4 s."""
        held = self._held.get(key)
        if held is None or EVENT not in held.waiting:
            return
        _event_on, phone_on = self.box(method_of(held.change.open_type))
        if not (phone_on and self.phones()):
            self._send_waiting(held, "limit", "limit", held.change)
        else:
            self._send(held, (EVENT,), "limit", "limit", held.change)

    @callback
    def _phone_limit(self, key: str) -> None:
        """The phone's limit: what is still waiting goes out with no name."""
        held = self._held.get(key)
        if held is not None:
            self._send_waiting(held, "limit", "limit", held.change)

    # ── The wait's end ────────────────────────────────────────────────────

    def _send_waiting(self, held: _Held, result: str, by: str, change: FastChange) -> None:
        """Every output of a held change not sent yet goes out: the wait ends."""
        self._send(held, tuple(o for o in BOTH if o in held.waiting), result, by, change)

    def _send(self, held: _Held, outputs: tuple[str, ...], result: str, by: str,
              change: FastChange) -> None:
        """Some outputs of a held change go out, each once; when none is left
        the change is no longer held."""
        outputs = tuple(o for o in outputs if o in held.waiting)
        if not outputs:
            return
        if (PHONE not in outputs and PHONE in held.waiting
                and held.change.key in self._alone_keys):
            # Its phone notification already went out alone (`phone_alone`,
            # taken at its arrival): the phone waits no longer. It goes with
            # this output, where `_go_out` takes it out.
            outputs = outputs + (PHONE,)
        held.waiting.difference_update(outputs)
        if not held.waiting:
            self._held.pop(held.change.key, None)
            _cancel(held)
        waited = self._waited_ms(held)
        self._wait_ended(waited, result, outputs)
        self._out_change(change, by, waited, outputs)

    def _waited_ms(self, held: _Held) -> int:
        return max(0, round((self._now() - held.change.at).total_seconds() * 1000))

    def _wait_ended(self, waited_ms: int, result: str, outputs: tuple[str, ...]) -> None:
        self.link.logs("fcm_name_wait", output=_output_word(outputs),
                       waited_ms=waited_ms, result=result)

    # ── Going out ─────────────────────────────────────────────────────────

    def _out_change(self, change: FastChange, by: str, waited_ms: int | None,
                    outputs: tuple[str, ...] | None = None) -> None:
        """A change goes out (`outputs`: the event, the phone, or both): now,
        or at the attach when setup has not finished. Never raises into the
        push's own work or a timer."""
        outputs = BOTH if outputs is None else outputs
        if not self._attached:
            self._early.append((change, by, waited_ms, outputs))
            del self._early[:-_EARLY_KEEP]
            return
        try:
            self._send_change(change, by, waited_ms, outputs)
        except Exception:  # noqa: BLE001 - the push's own work goes on
            _LOGGER.warning("%s: a push's automation event was not fired",
                            self.link.name, exc_info=True)

    def _send_change(self, change: FastChange, by: str, waited_ms: int | None,
                     outputs: tuple[str, ...]) -> None:
        """The event of a change: at the push's arrival or our command's ack,
        with no record number and `key: push:<n>`. Only for a lock with a
        source (`event_eligible`)."""
        link = self.link
        alone = PHONE in outputs and change.key in self._alone_keys
        if PHONE in outputs:
            self._alone_keys.discard(change.key)
        if self._ended or not event_eligible(link):
            return
        name = event_name(change.open_type)
        user, message = describe(change.open_type, change.pwd_id, name,
                                 link.user_names, ours=change.kind,
                                 presser=change.presser if change.kind else None,
                                 heard_name=change.heard_name,
                                 credentials=link.credential_names)
        if user is None and change.name:
            # The person Lockly's notification named (rework #49).
            user = change.name
        at = change.at.isoformat()
        data = event_data(
            self.hass, self.entry, link, user=user, message=message,
            fields={"event_id": None, "open_type": change.open_type, "event_name": name,
                    "pwd_id": change.pwd_id, "relation_user_id": None, "when_lock": None,
                    "when_utc": at, "frame": "push", "trigger": "push", "pulled_at": at,
                    "key": change.key},
            stamped_at=change.stamped_at, at_record_time=False)
        self._go_out(method_of(change.open_type, change.kind), data,
                     change.at.timestamp(), what="change", by=by, waited_ms=waited_ms,
                     outputs=outputs, locked=change.locked, people=change.heard_names,
                     alone_before=alone)

    def _go_out(self, method: str, data: dict, time_fired: float | None, *,
                what: str, by: str, waited_ms: int | None,
                outputs: tuple[str, ...], locked: bool | None,
                people: tuple[str, ...] = (), jam: bool = False,
                phone_box: bool | None = None, alone_before: bool = False) -> None:
        """The one place the event fires and the phones are notified, each by
        its own box of this method (`phone_box`, when given, for the phone's)
        and only when it is in `outputs`. When the event fires and the going
        out moved the bolt (`locked`, None for a record that moved none, or
        the failed lock's own record of a jam: `jam`), it is handed to the
        automation types too, last.

        `alone_before`: its phone notification already went out alone (it
        took `phone_alone`'s pending flag at its arrival, `_take_alone`), so
        the phone is taken out of its outputs (`phone: sent_alone_before`).
        A going out with the event output and a direction (`locked`) clears
        the other way's flag."""
        event_on, phone_on = self.box(method)
        if phone_box is not None:
            phone_on = phone_box
        record_outputs = outputs
        alone_before = alone_before and PHONE in outputs
        if alone_before:
            outputs = tuple(o for o in outputs if o != PHONE)
        if locked is not None and EVENT in outputs:
            self._sent_alone[not locked] = False
        event_on = event_on and EVENT in outputs
        hand_over = event_on and locked is not None
        record = {"method": method, "what": what, "by": by,
                  "output": _output_word(record_outputs), "event_fired": event_on,
                  "named": data.get("user") is not None, "waited_ms": waited_ms,
                  "handed_over": hand_over}
        if jam:
            record["jam"] = True
        if event_on:
            self.hass.bus.async_fire(EVENT_TYPE, data, time_fired=time_fired)
        phones = self.phones() if phone_on and PHONE in outputs else []
        if alone_before:
            self.link.logs("dispatch", **record, phone="sent_alone_before", phones=0,
                           phones_missing=0)
        elif not phones:
            self.link.logs("dispatch", **record, phone="off", phones=0, phones_missing=0)
        else:
            self.hass.async_create_background_task(
                self._async_notify(phones, str(data.get("lock_name") or ""),
                                   sentence(data.get("user"), str(data.get("message") or "")),
                                   record),
                f"{DOMAIN} dispatch {self.link.address}")
        if hand_over:
            self._hand_over(method, data, bool(locked), people)

    def _hand_over(self, method: str, data: dict, locked: bool,
                   people: tuple[str, ...]) -> None:
        """Hand one lock or unlock to the automation types
        (`automation_feed.py`): the lock's entity and its "Last used by"
        sensor are named by their unique ids, as the Logbook's are
        (`place_on_logbook`). A failure stops nothing, and is said once in
        Home Assistant's log."""
        try:
            registry = er.async_get(self.hass)
            address = self.link.address
            send(self.hass, door_record(
                entry_id=self.entry.entry_id, lock_name=data.get("lock_name"),
                lock_entity_id=registry.async_get_entity_id("lock", DOMAIN, address),
                sensor_entity_id=registry.async_get_entity_id(
                    "sensor", DOMAIN, last_used_by_unique_id(address)),
                locked=locked, method=method, user=data.get("user"), people=people))
        except Exception:  # noqa: BLE001 - the event and the phone have gone already
            if not self._handover_warned:
                self._handover_warned = True
                _LOGGER.warning("%s: a lock or unlock was not handed to the automation types",
                                self.link.name, exc_info=True)

    async def _async_notify(self, phones: list[str], title: str, message: str,
                            record: dict) -> None:
        """Send one notification to the chosen phones, through Home
        Assistant's `notify.send_message`. A phone that is gone is left out;
        a call that fails is said in Home Assistant's log, at most once a
        minute. Never raises."""
        live = [p for p in phones if self.hass.states.get(p) is not None]
        sent = False
        if live:
            try:
                await self.hass.services.async_call(
                    "notify", "send_message",
                    {"entity_id": live, "title": title, "message": message},
                    blocking=True)
                sent = True
            except Exception as err:  # noqa: BLE001 - a notification never stops anything
                self._warn("%s: the phone notification was not sent (%s)",
                           self.link.name, type(err).__name__)
        else:
            self._warn("%s: no chosen phone can be notified", self.link.name)
        self.link.logs("dispatch", **record, phone="sent" if sent else "not_sent",
                       phones=len(live) if sent else 0,
                       phones_missing=len(phones) - len(live))

    def _warn(self, text: str, *args: Any) -> None:
        now = time.monotonic()
        if self._warned_at and now - self._warned_at < _WARN_EVERY_S:
            return
        self._warned_at = now
        _LOGGER.warning(text, *args)

    # ── Settings: the boxes and the phones, one stored table per lock ─────

    def _stored_boxes(self) -> dict[str, tuple[bool, bool]]:
        stored = self.entry.options.get(CONF_DISPATCH_BOXES)
        boxes: dict[str, tuple[bool, bool]] = {}
        for method, pair in (stored.items() if isinstance(stored, dict) else ()):
            if (method in METHODS and isinstance(pair, (list, tuple)) and len(pair) == 2
                    and all(isinstance(v, bool) for v in pair)):
                boxes[method] = (pair[0], pair[1])
        return boxes

    def box(self, method: str) -> tuple[bool, bool]:
        """(event, phone) of a method, as stored, else the default."""
        return self._stored_boxes().get(method, BOX_DEFAULT)

    def phones(self) -> list[str]:
        """The notify entities chosen for this lock, read now."""
        chosen = self.entry.options.get(CONF_NOTIFY_PHONES)
        return [p for p in chosen if isinstance(p, str)] if isinstance(chosen, list) else []

    @callback
    def set_box(self, method: str, output: str, on: bool, *, by: str = "") -> None:
        """Set one box of one method (`output`: `event` or `phone`), and keep
        it in the lock entry's options: a runtime key, so the write applies
        and reloads nothing. Only what differs from the default is stored."""
        if method not in METHODS or output not in (EVENT, PHONE):
            raise ValueError(f"no such box: {method} {output}")
        boxes = self._stored_boxes()
        event_on, phone_on = boxes.get(method, BOX_DEFAULT)
        pair = (bool(on), phone_on) if output == EVENT else (event_on, bool(on))
        if pair == (event_on, phone_on):
            return
        if pair == BOX_DEFAULT:
            boxes.pop(method, None)
        else:
            boxes[method] = pair
        options = {k: v for k, v in self.entry.options.items() if k != CONF_DISPATCH_BOXES}
        if boxes:
            options[CONF_DISPATCH_BOXES] = {m: list(p) for m, p in boxes.items()}
        self.hass.config_entries.async_update_entry(self.entry, options=options)
        self.link.logs("dispatch_box", method=method, output=output, on=bool(on), by=by)


def _with_person(change: FastChange, person: tuple[int | None, str | None]) -> FastChange:
    """The change with the person Lockly's notification named: a stored slot
    as `pwd_id` (so the event names the stored person) and the notification's
    own text as `name`. `at` is never changed."""
    slot, name = person
    if slot is not None:
        return replace(change, pwd_id=slot, name=name)
    if name:
        return replace(change, name=name)
    return change


def _cancel(held: _Held) -> None:
    for timer in held.timers:
        timer.cancel()
    held.timers.clear()


def _output_word(outputs: tuple[str, ...]) -> str:
    """`event`, `phone` or `both`, for the logs files."""
    if EVENT in outputs and PHONE in outputs:
        return "both"
    return outputs[0] if outputs else "none"


def _person_result(person: tuple[int | None, str | None]) -> str:
    slot, name = person
    return "named" if slot is not None or name else "no_person"


def _heard_at(act: ActivityRecord) -> datetime | None:
    """When a record with no asked page (the advert's) was heard."""
    try:
        at = datetime.fromisoformat(act.pulled_at)
    except (TypeError, ValueError):
        return None
    return at if at.tzinfo is not None else at.replace(tzinfo=timezone.utc)


def _jam_own_record(link: Any, act: Any) -> bool:
    """Whether the record is the failed lock's own record of a jam of our
    lock (`link_jam.JamMixin.jam_own_record`); False if it cannot be told."""
    check = getattr(link, "jam_own_record", None)
    return bool(check(act)) if callable(check) else False
