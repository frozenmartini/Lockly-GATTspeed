"""The Logbook rows held for a name from the phone the door's Sidecar heard
(Steps N2 and W5).

Two events per record (owner, 2026-10-15, N2-20 and N2-22). The automation
event, `lockly_gattspeed_event`, is Dispatch's (`dispatch.py`): since
2026-12-10 (owner) it too waits for this name on such a door, by its own
timer and not here, and goes out with it. The Logbook row is a second event,
`lockly_gattspeed_logbook`, and it waits here: a thumbturn, Home Key or
touchscreen-lock row on a door with a GATTspeed Sidecar is held only until
its hearing window has closed (a couple of seconds after the lock's move,
`paddock_names`), then fired with the name at the record's own `time_fired`,
so it lands where it happened. Nothing waits for a door to open or a
crossing to settle.

**A held row is never dropped.** It is looked at again on each of the
Paddock's passes (no timer here) and fired once its window has closed; it is
fired unnamed when the Paddock stops following the lock, at the lock's unload
and at Home Assistant's stop. A namer that answers `wait` past its own bound
(`expired`: a safety net, which `paddock_names` never sets) has its row fired
unnamed too. A Core restart loses only the name.

**Every row is a record's** (rework #62): the lock's Wi-Fi push fires the
automation event and writes no row, so nothing of a push is held here.

**Nothing here touches the lock.** No read, no command, no timer on the link,
and the bolt's position and the log cursor are never consulted or changed.
A name that lands later only asks the lock's entities to write their state
again (`notify_listeners`); that is all it does after the publisher has
returned.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from homeassistant.core import callback

from .activity import ActivityRecord, hand_named_type, describe, sentence, slot_name
from .const import LOGBOOK_EVENT_TYPE
from .logs import EVENT_HOMEASSISTANT_STOP

ROW_NAMES_KEPT = 50
"""Names given to rows, remembered per lock for the entities (`row_name`)."""

_NOT_ASKED = ("type", "ours", "slot_named", "no_namer", "no_sidecar")
"""Answers that say nothing about who it was: no `row_named` record."""


@dataclass(frozen=True)
class Answer:
    """The namer's answer for one record (`paddock_names` makes them; it lives
    here so the held rows never import the Paddock family).

    `kind` is `not_applicable` (fire now, unnamed), `wait` (hold the row
    until the hearing window closes at `until`; `expired` when a namer says
    the wait is past its bound, a safety net that `paddock_names` never sets)
    or `name` (fire now with `name`, None when no phone could be named).
    The rest is for the logs: `window` is the hearing window the namer
    looked at (`anchor_at`, `start`, `end` in UTC, `by`: `door_open` or
    `last_10_s`, the count `door_rows` and the D in force, `door_best_db`),
    made by the namer and only copied here; `phones` what each phone heard
    in it, against its line; `by` the window's rule again, at the top of the
    record; `door` the Sidecar's name;
    `anchor` what placed the window (`stamp`,
    `read` when the read came before the stamp, or `push`); `user_id` the
    lock's stored user the name was matched to (Step PN), None when the
    name is a Paddock phone's, initials, or a name two users share.
    `names` is each person who passed, loudest first: the one name, or
    everyone behind the initials; empty with no
    name. It is for the automation editor only and never goes into a logs
    record (`to_log` leaves it out)."""

    kind: str
    name: str | None = None
    until: datetime | None = None
    expired: bool = False
    reason: str | None = None
    window: dict[str, Any] | None = None
    phones: list[dict[str, Any]] = field(default_factory=list)
    door: str | None = None
    anchor: str | None = None
    user_id: int | None = None
    names: tuple[str, ...] = ()

    def to_log(self) -> dict[str, Any]:
        return {"answer": self.kind, "name": self.name,
                "until": None if self.until is None else self.until.isoformat(timespec="milliseconds"),
                "reason": self.reason, "window": self.window, "phones": self.phones,
                "by": None if self.window is None else self.window.get("by"),
                "door": self.door,
                "anchor": self.anchor, "user_id": self.user_id}


@dataclass
class HeldRow:
    """One record's Logbook row, as the publisher worded it at the read."""

    act: ActivityRecord
    ours: str | None
    presser: str | None
    data: dict[str, Any] | None
    """The automation event's data; None when the lock has no Logbook."""
    time_fired: float | None
    stamp: str
    command_id: str | None
    read_at: datetime
    namer: Any = None
    until: datetime | None = None
    why: str | None = None
    """Why it was last held (the namer's reason: `window_open`)."""
    anchor: str | None = None
    """What placed the window it was last held on (the wait's `anchor`:
    `stamp`, `read` or `push`), so a row flushed while it waits logs the
    anchor its wait had."""

    @property
    def key(self) -> int | None:
        """What the row is held under: the record number."""
        return self.act.event_id


class RowHold:
    """One lock's held Logbook rows. Owned by the lock entry, made at setup."""

    def __init__(self, hass: Any, link: Any,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self.hass = hass
        self.link = link
        self._now = now
        self.rows: dict[int | None, HeldRow] = {}
        self._listening: dict[int, Callable[[], None]] = {}
        """id(namer) -> its `listen` remover, for each namer a row waits on."""

    def now(self) -> datetime:
        return self._now()

    @callback
    def async_start(self) -> Callable[[], None]:
        """Listen for Home Assistant's stop; returns the remover."""
        @callback
        def _at_stop(_event: Any) -> None:
            # A callback, so it runs on the event loop: a plain function is an
            # Executor job in Home Assistant, and `bus.async_fire` raises there.
            self.flush_all("stop")

        return self.hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, _at_stop)

    # ── The publisher's side ──────────────────────────────────────────────

    @callback
    def offer(self, row: HeldRow) -> None:
        """Fire the row's Logbook event now, or hold it for a name."""
        answer = self._ask(row)
        if answer.kind == "wait" and not answer.expired:
            row.until, row.why, row.anchor = answer.until, answer.reason, answer.anchor
            older = self.rows.pop(row.key, None)
            if older is not None:
                # The same record number again (a log-number restart): the old
                # row is fired, never overwritten.
                self._fire_safe(older, None, flushed="replaced")
            self.rows[row.key] = row
            self._listen(row.namer)
            self.link._logbook_write(
                "row_held", event_id=row.act.event_id,
                type=row.act.open_type,
                until=None if answer.until is None else answer.until.isoformat(timespec="milliseconds"),
                why=answer.reason)
            return
        if answer.kind == "wait":
            self._fire_safe(row, answer, flushed="deadline")
            return
        self._fire_safe(row, answer)

    def _ask(self, row: HeldRow) -> Any:
        namer = self.link._row_namer
        row.namer = namer
        if not hand_named_type(row.act.open_type):
            return Answer("not_applicable", reason="type")
        if namer is None:
            return Answer("not_applicable", reason="no_namer")
        slot_named = slot_name(row.act.open_type, row.act.pwd_id,
                               self.link.user_names,
                               self.link.credential_names) is not None
        try:
            return namer(row.act, ours=row.ours, slot_named=slot_named)
        except Exception as err:  # noqa: BLE001 - a name never stops a row
            self.link._logbook_write("row_namer_failed", event_id=row.act.event_id,
                                     error=type(err).__name__)
            return Answer("not_applicable", reason="namer_failed")

    # ── The Paddock's side ────────────────────────────────────────────────

    def _listen(self, namer: Any) -> None:
        if namer is None or id(namer) in self._listening or not hasattr(namer, "listen"):
            return
        self._listening[id(namer)] = namer.listen(
            lambda why, namer=namer: self._on_namer(why, namer))

    def _on_namer(self, why: str, namer: Any) -> None:
        """The namer's word reaches `recheck` here, and nothing it raises goes
        back to the caller (the Paddock's pass, the recorder's tick): the other
        locks' turn on the same pass must still come."""
        try:
            self.recheck(why, namer)
        except Exception as err:  # noqa: BLE001 - a name never stops the pass
            self._failed(None, err)

    @callback
    def recheck(self, why: str = "pass", namer: Any = None) -> None:
        """The Paddock's pass (or a changed namer): look again at every held
        row. Rows whose namer is gone go unnamed (`unfollow`): `namer`, when
        given, is the one that spoke, and `unfollow` from it ends only its
        rows."""
        current = self.link._row_namer
        for event_id, row in list(self.rows.items()):
            if event_id not in self.rows:
                continue
            if why == "unfollow" and namer is not None and row.namer is not namer:
                continue
            if why == "unfollow" or row.namer is None or row.namer is not current:
                self._release(row, None, flushed="unfollow")
                continue
            answer = self._ask(row)
            if answer.kind == "wait":
                if answer.expired:
                    self._release(row, answer, flushed="deadline")
                else:
                    row.until, row.why, row.anchor = answer.until, answer.reason, answer.anchor
                continue
            self._release(row, answer)
        self._forget_namers()

    @callback
    def namer_changed(self) -> None:
        """The link's namer was set, replaced or taken back."""
        if self.rows:
            self.recheck("namer")

    @callback
    def flush_all(self, why: str) -> None:
        """Every held row, unnamed, now: the unload, Home Assistant's stop."""
        for row in list(self.rows.values()):
            self._release(row, None, flushed=why)
        self._forget_namers()

    def _forget_namers(self) -> None:
        waiting = {id(r.namer) for r in self.rows.values()}
        for key in [k for k in self._listening if k not in waiting]:
            try:
                self._listening.pop(key)()
            except Exception:  # noqa: BLE001 - a namer already closed
                pass

    def _release(self, row: HeldRow, answer: Any, *, flushed: str | None = None) -> None:
        self.rows.pop(row.key, None)
        self._fire_safe(row, answer, flushed=flushed)

    def _fire_safe(self, row: HeldRow, answer: Any, *, flushed: str | None = None) -> None:
        """Fire a row; whatever raises is logged and goes no further, so the
        loop over the other rows goes on. The Logbook event is the last step of
        `_fire`, taken even when the steps before it failed."""
        try:
            self._fire(row, answer, flushed=flushed)
        except Exception as err:  # noqa: BLE001 - a row is never lost to a failure
            self._failed(row, err)

    def _failed(self, row: HeldRow | None, err: Exception) -> None:
        try:
            self.link._logbook_write(
                "row_namer_failed", event_id=None if row is None else row.act.event_id,
                error=type(err).__name__)
        except Exception:  # noqa: BLE001 - the log of a failure cannot fail a row
            pass

    # ── Firing ────────────────────────────────────────────────────────────

    def _fire(self, row: HeldRow, answer: Any, *, flushed: str | None = None) -> None:
        act, link = row.act, self.link
        name = (answer.name if answer is not None and answer.kind == "name"
                and flushed is None else None)
        user, message = describe(act.open_type, act.pwd_id, act.event_name,
                                 link.user_names, ours=row.ours, presser=row.presser,
                                 heard_name=name, credentials=link.credential_names)
        held_s = round(max(0.0, (self._now() - row.read_at).total_seconds()), 1)
        # A row held for a name keeps the data set at its read; only the
        # Logbook switch is asked again (rework #108).
        eligible = row.data is not None and getattr(link, "logbook_on", True)
        try:
            self._record_fired(row, answer, user, message, name, held_s, eligible, flushed)
        except Exception as err:  # noqa: BLE001 - the Logbook event below still goes
            self._failed(row, err)
        if not eligible:
            return
        time_fired = row.time_fired
        if time_fired is None and row.until is not None:
            time_fired = row.read_at.timestamp()     # held: still at the read
        self.hass.bus.async_fire(
            LOGBOOK_EVENT_TYPE,
            {**row.data, "user": user, "message": message, "held_s": held_s},
            time_fired=time_fired)

    def _record_fired(self, row: HeldRow, answer: Any, user: Any, message: str,
                      name: str | None, held_s: float, eligible: bool,
                      flushed: str | None) -> None:
        """Everything about a fired row except the Logbook event: its logs
        records, the name kept for the entities, the entities told."""
        act, link = row.act, self.link
        # The row, word for word, at the moment it is fired: one per record.
        link._logbook_write("logbook", row=sentence(user, message), user=user,
                            message=message, event_id=act.event_id,
                            open_type=act.open_type, event_name=act.event_name,
                            pwd_id=act.pwd_id, when_utc=act.when_utc,
                            stamped_at=row.stamp, published=eligible,
                            command_id=row.command_id, held_s=held_s,
                            source="record")
        reason = None if answer is None else answer.reason
        if hand_named_type(act.open_type) and (flushed is not None or reason not in _NOT_ASKED):
            # A row flushed with no answer still logs every field, null.
            fields = (answer or Answer("")).to_log()
            fields.pop("answer", None)
            fields.pop("until", None)
            fields.pop("name", None)    # `to_log()` adds it; `user` carries it
            fields["user"] = name   # `user`: always masked in the Report Log
            # The namer's anchor; for a row flushed while it waited (no answer)
            # the one its wait was placed on; else the record's stamp.
            placed = fields.pop("anchor", None) or row.anchor or "stamp"
            if flushed is not None:
                fields["reason"] = flushed
            link._logbook_write(
                "row_named", event_id=act.event_id, source="record",
                anchor=placed,
                type=act.open_type, held_s=held_s, **fields)
        if flushed is not None:
            link._logbook_write("row_flushed", event_id=act.event_id,
                                type=act.open_type, why=flushed, held_s=held_s)
        # Kept under the record's number, which `row_name` answers by.
        kept = act.event_id
        if name and kept is not None:
            names = link._row_names if link._row_names is not None else {}
            names.pop(kept, None)    # a repeated number is the newest again
            names[kept] = name
            while len(names) > ROW_NAMES_KEPT:
                del names[next(iter(names))]     # oldest given, not lowest number
            link._row_names = names
            # The lock entity and the Logbook sensor re-read (`row_name`).
            link.notify_listeners()
