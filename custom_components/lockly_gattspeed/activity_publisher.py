"""The lock's access-log records, handed on as they are read (`_activity_publisher`).

Part of a lock entry's setup (`__init__.py`), kept in a file of its own. Each
new record read from the lock goes to the lock's Dispatch (the automation event
and the phone notification) and to the held Logbook rows, at the record's own
instant (our own command's at its ack, an advert record's when it was heard);
the developer journal takes every record. Which lock may fire an event, and
which record types are hidden, are `logbook_eligibility`'s and `activity`'s
rules, read here.

`__init__.py` binds `_activity_publisher` again and calls it at setup.
"""

from __future__ import annotations

from datetime import datetime

from homeassistant.core import HomeAssistant, callback

from .activity import ActivityRecord, describe, is_visible, record_slot
from .link import LocklyLink
from .logbook_eligibility import event_eligible, logbook_eligible
from .models import LocklyGattspeedConfigEntry


def _activity_publisher(hass: HomeAssistant, entry: LocklyGattspeedConfigEntry,
                        link: LocklyLink):
    """One bus event per new access-log record, at the record's own instant --
    except a record our own command's ack named, which is stamped at the ack
    (`stamped_at: ack`).

    `time_fired` is the public `async_fire` parameter (core 2026.9.3): the
    recorder stores it and the Logbook orders by it, so the line lands where
    the event happened, not when we happened to read it. A record whose frame
    is `unverified` is fired at read time instead, and says so in its data --
    a confident wrong instant is worse than a late honest one.

    **Fired only for a lock with a source** (a configured door contact,
    Apple Home use, push heard or its advert record heard:
    `logbook_eligibility.event_eligible`, rework #63) **and never for a hidden type**
    (`activity.HIDDEN_TYPES`: 82, 108, 110, 117, 118, 123). The developer journal takes every record
    either way.

    **Two events (Step N2-20, N2-22).** `EVENT_TYPE`, for automations, is
    handed to the lock's Dispatch here at the read (`Dispatch.record`,
    rework #69), which fires it when the method's event box is on and
    notifies the chosen phones when its phone box is; on a door with a
    GATTspeed Sidecar a thumbturn, Home Key or lock-button record's event
    waits there, by Dispatch's own timer, for the same name as its row
    (owner, 2026-12-10). The Logbook row is
    `LOGBOOK_EVENT_TYPE`, handed to the lock's held rows (`row_hold.py`):
    fired at once, or -- a thumbturn, Home Key or touchscreen-lock row on a
    door with a GATTspeed Sidecar -- held until its hearing window has closed, for the
    name of the phone the door's Sidecar heard (Step W5), and fired at the
    same `time_fired`. The `logbook` record in the logbook logs file is
    written when the row is fired, with `held_s`. The row asks its own
    question, `logbook_eligible`: a lock with a source and no Logbook fires
    the automation event and no row.

    **Rework #62: a record for a change a push already showed fires
    no automation event** (`link.record_fires_event`): its row only.

    **The fast side** is Dispatch's own (`dispatch.py`, rework #62, #69). A
    push (someone else's, or the one that confirmed our own command) fires
    `EVENT_TYPE` alone, stamped at its arrival or at our command's ack, and
    no Logbook row: "... by Home Assistant" with the person who pressed for ours
    (`stamped_at: ack`), how it moved for someone else's (`stamped_at:
    push`), with `key: push:<n>` and no record number. Same gate: a lock
    with a source, never a hidden type.

    Returns `publish`, for `link.attach_publisher`.
    """

    from .dispatch import event_data
    from .row_hold import HeldRow

    @callback
    def _publish(act: ActivityRecord) -> None:
        # The developer journal is written whatever the lock's Logbook says:
        # it never depends on eligibility, and a hidden type is in it too
        # (owner, 2026-10-07: hidden types stay in the diagnostic logs).
        if not is_visible(act):
            link._logbook_write("activity_hidden", type=act.open_type,
                                event_id=act.event_id, event_name=act.event_name,
                                pwd_id=act.pwd_id, when_utc=act.when_utc)
            return
        ours = link.sent_by_us(act)
        presser = link.pressed_by(act.event_id) if ours else None
        user, message = describe(act.open_type, act.pwd_id, act.event_name,
                                 link.user_names, ours=ours, presser=presser,
                                 credentials=link.credential_names)
        # The slot the name comes from, on the automation event (rework #108):
        # `pin_3` never changes with a rename.
        slot = record_slot(act.open_type, act.pwd_id, link.credential_names, ours=ours)
        time_fired: float | None = None
        stamp = "read"
        # Our command's ack can name a record that is not ours -- the lock
        # repeats the last record's number when the bolt did not move -- so
        # the join to the command goes only with a record `sent_by_us` says
        # is ours (review, 2026-09-27).
        acked = link.ack_time_for(act.event_id) if ours else None
        if acked is not None:
            # Our own command: at its ack, so the line follows the state
            # change the command made.
            time_fired, stamp = acked.timestamp(), "ack"
        elif act.frame == "advert":
            # The lock's advert record (Step C, AR-25, AR-33; rework #53): at
            # the moment its copy was heard, or at the byte-1 change before it
            # when the row is dated by it; not the record's own stamp.
            time_fired, stamp = datetime.fromisoformat(act.when_utc).timestamp(), "advert"
        elif act.when_utc and act.frame != "unverified":
            time_fired, stamp = datetime.fromisoformat(act.when_utc).timestamp(), "record"
        # The same row, word for word, goes into the logbook logs file when
        # the Logbook row is fired (`row_hold.py`) -- with the id of the
        # command that made it, where one of ours did. `published` says
        # whether the lock had a Logbook to put it in (Q-C).
        eligible = logbook_eligible(link)
        hold = link.row_hold
        row = HeldRow(act=act, ours=ours, presser=presser,
                      data=None, time_fired=time_fired, stamp=stamp,
                      command_id=link.command_for(act.event_id) if ours else None,
                      read_at=hold.now())
        if not event_eligible(link):
            # No source (`logbook_eligibility.py`): no bus event, so no
            # Logbook row and nothing for an automation to trigger on.
            hold.offer(row)
            return
        # The Logbook entity and device, and nothing of the lock's (owner,
        # 2026-09-23): a device page shows lines for its own entities and its
        # own device id, so this line shows on the Logbook's page and not on
        # the lock's. Without either -- the entity disabled or deleted -- the
        # line still reaches Home Assistant's Logbook, under no device.
        data = event_data(hass, entry, link, user=user, message=message,
                          fields=act.to_log(), stamped_at=stamp, at_record_time=stamp == "record",
                          slot=slot)
        if link.record_fires_event(act):
            # A copy: the Logbook row below keeps its own.
            link.dispatch.record(act, dict(data), time_fired, ours)
        # The Logbook row: now, or held for a name (N2-20). A lock with no
        # Logbook gets none (`row.data` left empty); its automation event
        # above has fired all the same (rework #63).
        if eligible:
            row.data = dict(data)
        hold.offer(row)

    return _publish
