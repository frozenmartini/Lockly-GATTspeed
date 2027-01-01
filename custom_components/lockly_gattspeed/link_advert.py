"""The lock's advert record, as the link acts on it (Step C, rework #48).

A lock of the older `0x22` command family puts the newest record of its own
access log in its advertisement (`advert_record.py`). The heartbeat hands
every radio's copy of it here (`link_heartbeat.py` registers
`advert_record_heard`). This part of `LocklyLink` (taken in as a base class;
the connection object is in `link.py`) reads the record's number against what
is already known and does one of three things:

* the next record after the last one known is taken at once, the way a log
  page's new record is: the bolt, the Logbook row, the saved place in the log.
  It is dated by when its copy was heard, or by the byte-1 change of the same
  action heard just before it (below). A lock taken this way is only shown
  locked, unconfirmed until the next read (owner, 2026-11-21: "Use as
  Optimistic lock state"): nothing that decides whether to send a lock counts
  it as locked;
* byte 1 is the bolt after the action its message reports (rework #53). A
  hand action is two messages: the 1st carries the previous record with the
  new byte 1, and the bolt is shown from it at once (a lock optimistic, as
  above), with no row; the 2nd brings the record;
* a record that cannot be taken that way (a number skipped, the first record
  heard after a start, one older than a record already known, a type the log
  does not know, or any record while a Home Assistant auto-lock waits) takes
  nothing from the advert and asks for one read of the lock's log, which
  brings the records with the lock's own times. A copy above every number
  known (`skipped`, or a 1st message whose own record was never heard,
  `mismatch`) is the newest word on the bolt, so its byte 1 is shown at once
  before that read (owner, 2026-11-23: "The latest message is always true");
* a record already known does nothing, nor does a byte 1 on an older number.

Each answered log page is checked against the records heard here. One that
disagrees with the lock's own log switches the advert off for this lock until
the next restart, and the bolt follows the page.

**Nothing here sends anything to the lock.** Its one read is the background
log read (`_schedule_log_read("advert")`, with that read's own tries); a
byte 1 asks for no read of its own, except while a Home Assistant auto-lock
waits, when its 1st message asks the one read its record would have
(`pending_autolock`). Any lock whose copies pass the layout check uses
them, whatever its command family (the owner's decision of 2026-11-22); a
lock whose model is not known yet does nothing with the bytes. The logs
records carry decoded fields, never the advert's bytes.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.core import callback

from . import advert_record
from .activity import ActivityRecord, bolt_locked
from .proto.access_log import OPEN_TYPES, event_name

SEEN_KEEP = 16
"""How many judged record numbers are kept, the newest (AR-21)."""


class AdvertMixin:
    """The lock's advert record: taken live, read for, or ignored.

    State it owns: `_advert_seen` (the
    newest `SEEN_KEEP` numbers judged, each with its record and whether its
    content changed since), `_advert_heard_max`, `_advert_asked` (the highest
    number a read was asked for), `_advert_off`, `_advert_checked` (numbers
    already compared with a page), `_advert_unreadable` (the counts since the
    last `advert_record`), `_advert_last_heard`, `_advert_told` (the
    unreadable reasons already written), `_advert_pending` (a byte-1 change
    waiting for its record, rework #53) and `_advert_listened` (the heartbeat
    the listener is on, and its undo: `link_heartbeat.py`). `_init_advert()`
    (one call in `LocklyLink.__init__`) makes `_advert_seen` to
    `_advert_pending` and `_advert_source` (the advert counts as the lock's
    source); `_advert_listened` is made by `_init_heartbeat()`
    (`link_heartbeat.py`).

    State it reads and other parts write: `caps`, `_stopping`, `_cursor`,
    `status`, `_advert_lock_utc` (`link.py`), `bolt_unconfirmed`
    (`link_activity.py`), `_ack_times` (`link_ours.py`), `jammed`
    and `_jam_check` (`link_jam.py`), `_autolock_spot` and `_autolock_waiting`
    (`link_autolock.py`).

    Host methods it calls: `_take_records` (`link_console.py`),
    `_schedule_log_read` (`link_activity.py`), `_autolock_delay_running` (`link_autolock.py`),
    `_set_bolt` and `_fire` (`link.py`: at a disagreement, and for byte 1),
    `eligibility.changed` (`logbook_eligibility.py`: the advert became, or
    stopped being, the lock's source, `_advert_source`, rework #64) and `logs`.
    """

    def _init_advert(self) -> None:
        """The state this part owns (one call in `LocklyLink.__init__`)."""
        self._advert_seen: dict[int, tuple[Any, bool]] = {}
        """The newest numbers judged this run (`link_advert.SEEN_KEEP`): the
        record heard, and whether a copy with other content came since."""
        self._advert_heard_max: int | None = None
        """The highest readable number heard this run; None before the first."""
        self._advert_asked: int | None = None
        """The highest number a log read was asked for (`advert` trigger)."""
        self._advert_off = False
        """A record disagreed with the lock's own log: off until the next start."""
        self._advert_source = False
        """The advert counts as this lock's source (`AdvertMixin.advert_source`,
        rework #64): from the first readable record, until a page that
        switched the advert off has been taken."""
        self._advert_checked: set[int] = set()
        """Numbers already compared with an answered page, once each."""
        self._advert_unreadable: dict[str, int] = {}
        """Unreadable copies by reason since the last `advert_record`."""
        self._advert_last_heard: datetime | None = None
        """When the last readable copy was heard (`quiet_s`)."""
        self._advert_told: set[str] = set()
        """The unreadable reasons already written this run."""
        self._advert_pending: tuple[int, bool, datetime] | None = None
        """A byte-1 change waiting for its record (rework #53): the number it
        was heard on, the new byte 1, and when. The next number's record of
        the same direction is dated by it; any higher number clears it."""

    @property
    def advert_source(self) -> bool:
        """Whether the advert counts as this lock's source (rework #64): a
        readable record was heard since the start, and no page that switched
        the advert off has had its records taken yet (`_advert_page_taken`).
        Read by `logbook_eligibility.source_why`."""
        return self._advert_source

    def _advert_page_taken(self) -> None:
        """An answered page's records have been taken (`link_activity.py`).
        An advert that page switched off stops being the source from here:
        after the page's own records had their event and row, not before."""
        if self._advert_off and self._advert_source:
            self._advert_source = False
            self.eligibility.changed()

    @callback
    def advert_record_heard(self, data: bytes, radio: str, rssi: int | None,
                            utc: datetime) -> None:
        """One radio's copy of the advert's record (`Heartbeat.record_listen`).

        Stops for an advert switched off, a link that is stopping or a model
        not known yet. An unreadable copy is counted. A copy
        whose number and content were already judged this run does nothing,
        nor does any further copy of a number whose content changed; the door
        in byte 1 and byte 16 are not content (`advert_record.Record`). A copy
        of a known number that differs only in byte 1's bolt is judged for it
        (a hand action's 1st message); one of another type or slot, or one
        back to its type's own byte 1 after a first copy against it (an older
        copy), is written once and ignored. Otherwise the number is judged
        (`advert_record.judge`) and acted on, with one `advert_record` logs
        record."""
        if self._advert_off or self._stopping:
            return
        caps = self.caps
        if caps is None:
            return
        record = advert_record.parse(data)
        if record is None:
            self._advert_unreadable_copy(data, radio)
            return
        previous = self._advert_last_heard
        self._advert_last_heard = utc
        quiet_s = (None if previous is None
                   else round(max(0.0, (utc - previous).total_seconds()), 1))
        number = record.event_id
        cursor = self._cursor
        bookmark = cursor.event_id if cursor is not None and cursor.loaded else None
        last_ack = cursor.last_ack_number if cursor is not None else None
        seen = self._advert_seen.get(number)
        first_flag: bool | None = None
        if seen is not None:
            known, changed = seen
            if changed or known == record:
                return
            own = bolt_locked(known.open_type)
            if ((known.open_type, known.slot) != (record.open_type, record.slot)
                    or (own is not None and known.flag_locked is not own)):
                # The same number with another type or slot: written once and
                # never acted on (AR-21). A page is still compared with the
                # copy acted on (AR-40; code review 2026-11-21, owner). So is
                # a copy back to the record's own byte 1 after a first copy
                # against it (rework #53 review): that first copy was already
                # the next action's 1st message, not acted on (`old` at a
                # start, `first_heard`, `autolock_waiting`), so this one is
                # older, a slow radio's, and must not flip the bolt back.
                self._advert_seen[number] = (known, True)
                self._advert_write(record, "ignored", "changed", radio, rssi, quiet_s,
                                   bookmark=bookmark, last_ack=last_ack)
                return
            # Only byte 1's bolt differs: a hand action's 1st message (rework #53).
            first_flag = known.flag_locked
        heard_max = self._advert_heard_max
        verdict, reason = advert_record.judge(
            number, bookmark=bookmark, last_ack=last_ack, heard_max=heard_max,
            heard_before=heard_max is not None,
            autolock_waiting=(self._autolock_delay_running()
                              or self._autolock_spot is not None
                              or self._autolock_waiting is not None),
            known_type=record.open_type in OPEN_TYPES,
            flag_locked=record.flag_locked,
            record_locked=bolt_locked(record.open_type),
            first_flag=first_flag)
        pending = self._advert_pending
        if pending is not None and number > pending[0]:
            # A higher number is judged: the byte-1 change is spent, after it
            # dates this copy's row if it is that action's record.
            self._advert_pending = None
        acts_on_flag = (verdict == advert_record.BOLT
                        or (verdict == advert_record.READ
                            and reason in ("pending_autolock", "mismatch")))
        if seen is not None:
            # Further copies of either content are silent, so a slow radio's
            # repeat of the old byte 1 cannot flip the bolt back.
            self._advert_seen[number] = (seen[0], True)
            if not acts_on_flag:
                self._advert_write(record, "ignored", "changed", radio, rssi, quiet_s,
                                   bookmark=bookmark, last_ack=last_ack)
                return
        else:
            # A first copy whose byte 1 was acted on is marked changed too:
            # no later copy of its number brings anything new.
            self._advert_seen[number] = (record, acts_on_flag)
            for older in sorted(self._advert_seen)[:-SEEN_KEEP]:
                del self._advert_seen[older]
            self._advert_heard_max = (number if heard_max is None
                                      else max(heard_max, number))
            if heard_max is None:
                # The first readable record: the advert is a source from here
                # on, before anything below is published (rework #64).
                self._advert_source = True
                self.eligibility.changed()
        if verdict == advert_record.BOLT:
            self._advert_pending = (number, record.flag_locked, utc)
            if not self._advert_bolt_from_flag(record):
                self._advert_write(record, "ignored", "pending_jam", radio, rssi,
                                   quiet_s, bookmark=bookmark, last_ack=last_ack)
                return
            self._advert_write(record, "bolt", reason, radio, rssi, quiet_s,
                               bookmark=bookmark, last_ack=last_ack,
                               optimistic=record.flag_locked)
            return
        if verdict == advert_record.LIVE:
            at = utc.isoformat()
            dated = (pending is not None and pending[0] == number - 1
                     and bolt_locked(record.open_type) is pending[1])
            act = ActivityRecord(
                event_id=number, open_type=record.open_type,
                event_name=event_name(record.open_type), pwd_id=record.pwd_id,
                relation_user_id=0, when_lock=None,
                when_utc=pending[2].isoformat() if dated else at,
                frame="advert", trigger="advert", pulled_at=at)
            self._advert_write(record, "row", reason, radio, rssi, quiet_s,
                               bookmark=bookmark, last_ack=last_ack,
                               optimistic=bolt_locked(record.open_type) is True,
                               dated_by_flag=dated)
            self._take_records([act], "advert", number)
            return
        if verdict == advert_record.READ:
            from_flag: bool | None = None
            if reason in ("skipped", "mismatch"):
                # The newest message is true (owner, 2026-11-23): its byte 1
                # now; the read brings every row, this copy's own included --
                # taking it first would move the saved place past the
                # missing records.
                from_flag = self._advert_bolt_from_flag(record)
            ask = number + 1 if reason == "pending_autolock" else number
            if reason == "pending_autolock":
                # The lock's log holds the record already; its 2nd message
                # is not asked again (AR-23).
                self._advert_pending = (number, record.flag_locked, utc)
            started = False
            asked = self._advert_asked
            if asked is None or ask > asked:
                # Asked whatever the answer: a read pending or deferred
                # follows the record, and a skip is not asked again (AR-23).
                self._advert_asked = ask
                started = self._schedule_log_read("advert")
            self._advert_write(record, "read", reason, radio, rssi, quiet_s,
                               bookmark=bookmark, last_ack=last_ack, read=started,
                               optimistic=from_flag is True and record.flag_locked,
                               from_flag=from_flag)
            return
        self._advert_write(record, "ignored", reason, radio, rssi, quiet_s,
                           bookmark=bookmark, last_ack=last_ack)

    def _advert_bolt_from_flag(self, record: advert_record.Record) -> bool:
        """Show the bolt from a copy's byte 1 (rework #53): False, and nothing
        set, where a record of the same direction would be held for a jam (a
        check runs, or Jammed and byte 1 says locked; `_jam_holds_records`).
        Byte 1 starts no jam check: the record behind it does, when it comes.
        Otherwise the bolt is set as from an advert record (a lock
        optimistic, an unlock live and arming the hardware auto-lock watch on
        a change), a change is written, and the entity follows."""
        locked = record.flag_locked
        if self._jam_check is not None or (self.jammed and locked):
            return False
        was = self.status.locked if self.status is not None else None
        self._set_bolt(locked, source="advert")
        if self.status is not None and was is not locked:
            # The record's own take then finds the bolt already there and
            # writes none (`_position_from_records`).
            self.logs("bolt_changed", locked=locked, source="advert",
                      event_id=None, open_type=None, from_flag=True,
                      autolock_delay_s=self.status.autolock_delay_s)
        self._fire()
        return True

    def _advert_unreadable_copy(self, data: Any, radio: str) -> None:
        """A copy that is not a record: counted; a `length` or `layout` one
        written once per run and reason (AR-43); an empty one only counted."""
        reason = advert_record.unreadable_reason(data)
        self._advert_unreadable[reason] = self._advert_unreadable.get(reason, 0) + 1
        if reason != "empty" and reason not in self._advert_told:
            self._advert_told.add(reason)
            self.logs("advert_record_unreadable", bytes=len(data), reason=reason,
                      heard_by=radio)

    def _advert_write(self, record: advert_record.Record, action: str, reason: str,
                      radio: str, rssi: int | None, quiet_s: float | None, *,
                      bookmark: int | None, last_ack: int | None,
                      optimistic: bool = False, read: bool = False,
                      dated_by_flag: bool | None = None,
                      from_flag: bool | None = None) -> None:
        """The one `advert_record` logs record for a number judged (AR-42):
        decoded fields only, with the unreadable counts since the last one.
        `dated_by_flag` is written on a `row`, `from_flag` on a `read` of a
        skipped or mismatched copy (rework #53), each only when given."""
        fields: dict[str, Any] = {
            "event_id": record.event_id, "open_type": record.open_type,
            "pwd_id": record.pwd_id, "flag_locked": record.flag_locked,
            "action": action, "reason": reason, "optimistic": optimistic,
            "bookmark": bookmark, "last_ack": last_ack, "heard_by": radio,
            "rssi": rssi, "quiet_s": quiet_s, "read": read,
            "door_open": record.door_open, "last_byte": record.last_byte,
        }
        if dated_by_flag is not None:
            fields["dated_by_flag"] = dated_by_flag
        if from_flag is not None:
            fields["from_flag"] = from_flag
        if self._advert_unreadable:
            fields["unreadable"] = dict(self._advert_unreadable)
            self._advert_unreadable.clear()
        self.logs("advert_record", **fields)

    def _advert_check_page(self, records: list[Any]) -> None:
        """An answered page's records (`_process_page`, every record of the
        page) against the advert's records of the same number heard this run
        (AR-40): each once; one that disagrees switches the advert off until
        the next start, and the bolt follows the page's newest record that
        moves it, unless a jam check runs or a jam stands."""
        if self._advert_off or not self._advert_seen:
            return
        for rec in records:
            number = rec.event_id
            seen = self._advert_seen.get(number)
            if seen is None or number in self._advert_checked:
                continue
            # The first copy, the one acted on, even when a later copy of the
            # number showed other content: a lock taken live and then shown
            # otherwise is still compared (code review 2026-11-21, owner).
            heard = seen[0]
            if heard.open_type not in OPEN_TYPES:
                continue
            self._advert_checked.add(number)
            self._advert_checked.intersection_update(self._advert_seen)
            if advert_record.agrees(heard, rec.open_type, rec.pwd_id):
                self.logs("advert_record_checked", event_id=number,
                          open_type=rec.open_type, pwd_id=rec.pwd_id)
                continue
            self._advert_off = True
            self.logs("advert_record_off", reason="disagrees", event_id=number,
                      advert_open_type=heard.open_type, advert_slot=heard.slot,
                      log_open_type=rec.open_type, log_pwd_id=rec.pwd_id)
            moving = [r for r in records if bolt_locked(r.open_type) is not None]
            if moving and self._jam_check is None and not self.jammed:
                newest = moving[-1]
                locked = bolt_locked(newest.open_type) is True
                was = self.status.locked if self.status is not None else None
                self._set_bolt(locked, source="log")
                if newest.event_id not in self._ack_times and was is not locked:
                    # Someone else's change, written here: the page's own take
                    # (`_position_from_records`) finds the bolt already there and
                    # writes none (code review, 2026-11-21).
                    self.logs("bolt_changed", locked=locked, source="log",
                              event_id=newest.event_id, open_type=newest.open_type,
                              autolock_delay_s=(self.status.autolock_delay_s
                                                if self.status else None))
                # The entity follows now: a page with nothing new fires nothing
                # else (owner, 2026-11-21).
                self._fire()
            return

    def _advert_lock_outlives_page(self, sent_at: datetime) -> bool:
        """Whether an answered page leaves the advert's optimistic lock
        unconfirmed (`bolt_unconfirmed`; code review 2026-11-21, owner): the
        lock was heard after the page's request went out, so the page may not
        hold its record; or a page disagreed with the advert (`_advert_off`)
        and set no bolt, so the lock is the advert's word against the log's.
        Such a page dates no read of the bolt. A 1E, a confirmed command of
        ours or a later page's record that moves the bolt confirms it."""
        if not self.bolt_unconfirmed:
            return False
        at = self._advert_lock_utc
        return self._advert_off or (at is not None and at >= sent_at)
