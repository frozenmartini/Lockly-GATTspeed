"""Which door boards may press Auto Unlock right now, and the controls that
come and go with them (release cut, Step G; CONTRACT § 4).

The Paddock builds one of these at its setup, whatever the boards are worth
at that moment. It keeps, per lock-door board, an *admission*: the board's
card is eligible for its watched lock by the one predicate
(`auto_unlock_guard.card_auto_unlock_reason`), on the connection the board
has now (its evidence generation), for one selected lock. Every feed reading
from such a board is judged against that before it reaches the phone's
arrival presses (`paddock_arrival_presses.ArrivalPresses.reading`), and the
press's dispatch (`paddock_lock_follow._act_at_door`) is judged again by the
same predicate right before the lock's link is asked. Nothing here asks a
board anything, waits, retries or rechecks inside a command: it reads Home
Assistant's memory and the card's evidence.

**An admission starts an epoch.** A board admitted for the first time, on a
new connection, or for a different lock gets a new epoch and a `since` on the
radios' monotonic clock -- the clock every feed reading's `at` is on. A
reading made before `since` is a hearing from before the recovery, and is
dropped: receipt after the recovery does not make it new. The board's signal
history on every phone's presses (its climb, holds, hearing) is forgotten at every loss and every new admission, so no climb
accumulated before a loss can complete after it. Spent presses are kept: a
recovery never re-arms a trip, synthesizes an arrival or replays a press.

**The controls follow the admissions.** With at least one admitted board the
phone's Auto Unlock switch and its two press events are handed to the switch
and event platforms (one set per phone, the same unique ids every time);
with none they are removed through Home Assistant's own entity removal,
which keeps their registry rows and turns their state unavailable. The
person's on/off choice lives on the presses, not on the switch, so an outage
never resets it; a re-added switch restores from Home Assistant only the
first time in a process. Until the phone's preference is known, including
before the switch platform attaches, its readings are not delivered. A
handed-over switch's readings also wait for its add to complete.

**What this never does:** reload the Paddock, touch a phone's phase or
state, buffer or replay readings, re-arm a spent press, add a timeout, or
remove an entity before its own `async_added_to_hass` has completed (Home
Assistant marks an entity added right after that call, which would undo an
earlier removal), or run a removal inline inside a callback chain.

Lockless door boards have no admission: their readings reach the real
presses only as *another board's* Max RSSI, as does a lock-door board that
is not admitted; that can hold a press back and never make one.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import callback

from .paddock_arrival_presses import (TICK_FAILED_EVERY_S, AutoGattspeedPress,
                                      AutoUnlockPress, AutoUnlockSwitch)
from .paddock_board_feed import feed_known
from .paddock_readings import BoardValue

_LOGGER = logging.getLogger(__name__)

CONTROLS_PENDING = "controls_pending"
"""A refusal of this controller's own: the phone's preference is not known
yet, or its switch is handed over and not yet added."""
STALE_READING = "stale_reading"
"""A reading from before the board's admission."""
LOCK_CHANGED = "lock_changed"
"""A dispatch whose admission is for another lock than the one it would act
on."""
NO_ADMISSION = "sidecar_offline"
"""The dispatch's reason when the board has no admission and the predicate
gave none either: never admitted on this controller."""

PLATFORM_KINDS = ("switch", "event")


@dataclass(frozen=True)
class Admission:
    """One lock-door board, admitted: the evidence generation it was judged
    on, the controller's epoch it opened, when (the radios' clock), and the
    lock it was admitted for."""

    generation: int
    epoch: int
    since: float
    lock_id: str
    lock_address: str
    lock_title: str | None


class _Handed:
    """One phone's entities of one kind, handed to their platform."""

    def __init__(self, kind: str, entities: list[Any], epoch: int) -> None:
        self.kind = kind
        self.entities = entities
        self.epoch = epoch
        self.pending: set[int] = {id(e) for e in entities}
        """Handed over, `async_added_to_hass` not yet completed."""
        self.gone: set[int] = set()
        """Aborted by the platform, or removed (by us or by Home Assistant)."""

    @property
    def live(self) -> list[Any]:
        return [e for e in self.entities if id(e) not in self.pending and id(e) not in self.gone]

    @property
    def settled(self) -> bool:
        return not self.pending


class AutoUnlockController:
    """The Paddock's admissions, feed gate, dispatch gate and controls."""

    def __init__(self, hass: Any, entry: Any, logs: Callable[..., None],
                 presses: dict[str, Any],
                 lock_sources: Iterable[str], lockless_sources: Iterable[str],
                 now: Callable[[], float]) -> None:
        """`presses`: phone_id -> the phone's presses.
        `lock_sources`: the canonical sources of the door boards whose card
        serves a lock (configured; admitted or not); `lockless_sources`: the
        boards whose card serves none. Every Sidecar feed is listened to.
        `now` is the radios' monotonic clock."""
        self._hass = hass
        self._entry = entry
        self._logs = logs
        self._presses = presses
        self._lock_sources = frozenset(lock_sources)
        self._lockless_sources = frozenset(lockless_sources)
        self._now = now
        self._admitted: dict[str, Admission] = {}
        self._last_reason: dict[str, str] = {}
        self._refused: set[tuple[str, str | None, str]] = set()
        """(board, phone, reason) episodes already written."""
        self._epoch = 0
        self._adders: dict[str, Callable[..., Any]] = {}
        self._controls: dict[str, dict[str, _Handed]] = {}
        self._by_entity: dict[int, tuple[str, str]] = {}
        self._feeds: dict[str, Callable[[], None]] = {}
        self._unsubscribe: Callable[[], None] | None = None
        self._lock = asyncio.Lock()
        self._scheduled: Any = None
        self._tasks: set[asyncio.Task] = set()
        self._closed = False
        self._tick_at: float | None = None
        self._tick_admissions: dict[str, Admission | None] = {}
        """Each lock-door board's admission as judged at the tick `_tick_at`:
        `_sync` once per board per tick, whatever the phones (RS-22)."""
        self._canonical: dict[Any, str | None] = {}
        self._tick_failed_at: dict[str, float] = {}

    # ── Lifecycle ──────────────────────────────────────────────────────────

    def start(self) -> None:
        """Subscribe to the cards' eligibility, then judge every configured
        lock-door board from its current state, so a change between the two
        cannot be missed. Before the platforms: a platform attaching while a
        board is admitted hands its entities over at once."""
        from .auto_unlock_guard import subscribe  # noqa: PLC0415 -- acyclic at the call

        if self._closed:
            return
        self._unsubscribe = subscribe(self._hass, self._listener)
        for source in sorted(self._lock_sources):
            self._sync(source)

    def attach_feeds(self) -> None:
        """Listen to every door board's feed known now; one that appears
        later is attached when its card announces itself. After the
        platforms, so the switch is restored before the first reading."""
        for source in sorted(self._lock_sources | self._lockless_sources):
            self._attach_feed(source)

    def close(self) -> None:
        """Unload: admit nothing more, let go of the feeds and the
        subscription, drop what was scheduled. The platforms' own unload
        removes the entities; one that reports gone after this is ignored.
        Idempotent, returns None (an entry's unload hook)."""
        if self._closed:
            return
        self._closed = True
        if self._scheduled is not None:
            self._scheduled.cancel()
            self._scheduled = None
        self._admitted.clear()
        for remove in self._feeds.values():
            try:
                remove()
            except Exception:  # noqa: BLE001 - never stops an unload
                pass
        self._feeds.clear()
        if self._unsubscribe is not None:
            unsubscribe, self._unsubscribe = self._unsubscribe, None
            try:
                unsubscribe()
            except Exception:  # noqa: BLE001
                pass

    @property
    def closed(self) -> bool:
        return self._closed

    # ── Admissions ─────────────────────────────────────────────────────────

    @property
    def wanted(self) -> bool:
        """Whether the phones' controls should exist: some board admitted."""
        return bool(self._admitted) and not self._closed

    def admitted(self, source: str) -> Admission | None:
        """The board's admission as of now (judged afresh), or None."""
        return self._sync(source)

    def admissions(self) -> dict[str, Admission]:
        return dict(self._admitted)

    def reason(self, source: str) -> str | None:
        """Why the board is not admitted now, or None when it is."""
        return None if self._sync(source) is not None else self._last_reason.get(source)

    def _evaluate(self, source: str) -> tuple[str | None, int, tuple[str, str, str | None] | None]:
        """The predicate, the evidence generation and the card's selected
        lock, read now. Never raises: a lookup that fails is a refusal."""
        from .auto_unlock_guard import card_auto_unlock_reason, evidence_generation  # noqa: PLC0415

        try:
            reason = card_auto_unlock_reason(self._hass, source)
            generation = evidence_generation(self._hass, source)
            lock = self._watched(source) if reason is None else None
        except Exception:  # noqa: BLE001 - admits nothing
            return NO_ADMISSION, 0, None
        if reason is None and lock is None:
            reason = NO_ADMISSION
        return reason, generation, lock

    def _watched(self, source: str) -> tuple[str, str, str | None] | None:
        """The lock the board's card has selected (`SidecarCard.watched`):
        (entry id, address, title), or None."""
        from .auto_unlock_guard import canonical_source  # noqa: PLC0415
        from .sidecar_card import CONF_SIDECAR_SOURCE, enabled_cards  # noqa: PLC0415

        for entry in enabled_cards(self._hass):
            if canonical_source(entry.data.get(CONF_SIDECAR_SOURCE)) != source:
                continue
            watched = getattr(getattr(entry, "runtime_data", None), "watched", None)
            lock = watched() if callable(watched) else None
            if lock is None or not getattr(lock, "entry_id", None):
                return None
            return (str(lock.entry_id), str(getattr(lock, "address", "") or ""),
                    getattr(lock, "title", None))
        return None

    def _sync(self, source: str) -> Admission | None:
        """Judge one lock-door board now and keep the admissions in step:
        a new admission (first, a new connection, another lock) opens an
        epoch and forgets the board's signal history; a loss forgets it too
        and may take the controls down. Returns the admission, or None."""
        if self._closed or source not in self._lock_sources:
            return None
        reason, generation, lock = self._evaluate(source)
        current = self._admitted.get(source)
        if reason is None and lock is not None:
            lock_id, address, title = lock
            if (current is not None and current.generation == generation
                    and current.lock_id == lock_id):
                return current
            self._epoch += 1
            admission = Admission(generation, self._epoch, float(self._now()), lock_id, address,
                                  title)
            self._admitted[source] = admission
            # The reason this admission ends, read before it is cleared
            # (review 2026-10-13, P3-1: it was cleared first and read null).
            previous = self._last_reason.pop(source, None)
            was = "admitted" if current is not None else previous
            self._refused = {key for key in self._refused if key[0] != source}
            self._forget(source)
            self._logs("arrival_presses_admitted", board=source, generation=generation,
                       epoch=self._epoch, lock=title,
                       lock_changed=current is not None and current.lock_id != lock_id,
                       was=was)
            self._controls_changed()
            return admission
        reason = reason or NO_ADMISSION
        self._last_reason[source] = reason
        if current is not None:
            del self._admitted[source]
            self._forget(source)
        self._refuse(source, reason, None, generation, was_admitted=current is not None)
        if current is not None:
            self._controls_changed()
        return None

    def _forget(self, source: str) -> None:
        """Every phone's real presses forget this board's signal history;
        spent presses and other boards' evidence stay."""
        for presses in self._presses.values():
            try:
                presses.forget_board(source)
            except Exception as err:  # noqa: BLE001 - never stops the controller
                self._logs("arrival_presses_failed", where="forget", phone=presses.phone.name,
                           error=type(err).__name__)

    def _refuse(self, source: str, reason: str, phone: str | None, generation: int,
                **fields: Any) -> None:
        """Write a refusal once per (board, phone, reason) episode; an
        admission of the board clears its episodes."""
        key = (source, phone, reason)
        if key in self._refused:
            return
        self._refused.add(key)
        self._logs("arrival_presses_refused", board=source, phone=phone, reason=reason,
                   generation=generation, epoch=self._epoch, **fields)

    @callback
    def _listener(self, source: Any, _reason: Any, _generation: Any) -> None:
        """A card's eligibility changed (`auto_unlock_guard.subscribe`): its
        feed is attached if it is new, and the board judged from the current
        state -- never from the notification's own values, which may be
        behind what memory says by the time this runs."""
        from .auto_unlock_guard import canonical_source  # noqa: PLC0415

        if self._closed:
            return
        canonical = canonical_source(source)
        if canonical is None:
            return
        if canonical in self._lock_sources:
            self._attach_feed(canonical)
            self._sync(canonical)
        elif canonical in self._lockless_sources:
            self._attach_feed(canonical)

    # ── The feeds ──────────────────────────────────────────────────────────

    def _attach_feed(self, source: str) -> None:
        if self._closed or source in self._feeds:
            return
        feed = feed_known(source)
        if feed is None:
            return
        self._feeds[source] = feed.listen(self._from_feed)

    @property
    def feeds(self) -> list[str]:
        """The sources whose feeds are listened to."""
        return sorted(self._feeds)

    @callback
    def _from_feed(self, phone_id: str, reading: dict[str, Any]) -> None:
        """A board's reading of a phone: a lock-door board's goes to the
        phone's real presses once the board is admitted now and the reading
        is from after that admission; a lockless board's to the real presses
        as another board's. Nothing else reaches anything."""
        from .auto_unlock_guard import canonical_source  # noqa: PLC0415

        if self._closed or "max3" not in reading:
            return
        source = canonical_source(reading.get("source"))
        if source is None:
            return
        if source in self._lock_sources:
            if (presses := self._presses.get(phone_id)) is not None:
                self._deliver(source, phone_id, presses, reading)
        elif source in self._lockless_sources:
            if (presses := self._presses.get(phone_id)) is not None:
                self._other(presses, source, reading)

    def _deliver(self, source: str, phone_id: str, presses: Any, reading: dict[str, Any]) -> None:
        admission = self._sync(source)
        if admission is None:
            # Not admitted: its Max RSSI is still another board's evidence
            # to the real presses, which can only hold a press back.
            self._other(presses, source, reading)
            return
        if self._controls_pending(phone_id):
            self._refuse(source, CONTROLS_PENDING, presses.phone.name, admission.generation)
            self._other(presses, source, reading)
            return
        at = reading.get("at")
        if not isinstance(at, (int, float)) or at < admission.since:
            self._refuse(source, STALE_READING, presses.phone.name, admission.generation,
                         at=at, since=admission.since)
            return
        try:
            presses.reading(source, reading)
        except Exception as err:  # noqa: BLE001 - never stops the feed
            self._logs("arrival_presses_failed", where="feed", error=type(err).__name__)

    def _other(self, presses: Any, source: str, reading: dict[str, Any]) -> None:
        try:
            presses.other_board(source, reading)
        except Exception as err:  # noqa: BLE001 - never stops the feed
            self._logs("arrival_presses_failed", where="other_board", error=type(err).__name__)

    # ── The tick (Step RS, RS-20, RS-67) ───────────────────────────────────

    def tick(self, now: float, phone_id: str, values: Any) -> None:
        """The Listener's tick hook (`Listener.tick_hooks`): one phone's
        stage `values` at `now` (by radio or board name: a `StageValue` per
        Home Assistant radio, a `BoardValue` per Sidecar) routed to its
        presses, which judge on them (`ArrivalPresses.tick`). A lock-door
        board is the presses' own only while it is admitted now, the
        phone's controls are not pending and its newest tell is from after
        the admission (`at >= since`), as `_deliver` lets a reading through;
        otherwise, and for every other board, it is another board's value,
        which can only hold a press back. Never raises: a failure is
        written at most once a minute per phone."""
        if self._closed:
            return
        presses = self._presses.get(phone_id)
        if presses is None:
            return
        try:
            own, others, radios = self._route(now, phone_id, values)
            presses.tick(now, own, others, radios)
        except Exception as err:  # noqa: BLE001 - a tick never raises (RS-23)
            last = self._tick_failed_at.get(phone_id)
            if last is None or not 0.0 <= now - last < TICK_FAILED_EVERY_S:
                self._tick_failed_at[phone_id] = now
                self._logs("arrival_presses_failed", where="tick",
                           phone=presses.phone.name, error=type(err).__name__)

    def _route(self, now: float, phone_id: str, values: Any
               ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        """`values` sorted for the presses: their own boards and every
        other board, by source, and the Home Assistant radios by name. A
        lock-door board's value is the presses' own only while the board is
        admitted, the phone's controls are not pending, and the tell its Max
        RSSI came from (`max3_at`; `at` with the Max RSSI blank) is from the
        admission on (RS-67): a window report can stamp the slot newer than
        the hearing it repeats (review 2026-11-08, finding 1)."""
        own: dict[str, Any] = {}
        others: dict[str, Any] = {}
        radios: dict[str, Any] = {}
        pending: bool | None = None
        for name, value in (values or {}).items():
            if not isinstance(value, BoardValue):
                radios[name] = value
                continue
            source = self._source_of(value.source)
            if source in self._lock_sources:
                admission = self._tick_admission(source, now)
                if admission is not None:
                    if pending is None:
                        pending = self._controls_pending(phone_id)
                    at = value.max3_at if value.max3 is not None else value.at
                    if (not pending and isinstance(at, (int, float))
                            and at >= admission.since):
                        own[source] = value
                        continue
            others[source if source is not None else name] = value
        return own, others, radios

    def _source_of(self, raw: Any) -> str | None:
        """A board slot's source, canonical (`canonical_source`), as the feed
        path judges it; kept per raw source."""
        if raw not in self._canonical:
            from .auto_unlock_guard import canonical_source  # noqa: PLC0415

            self._canonical[raw] = canonical_source(raw)
        return self._canonical[raw]

    def _tick_admission(self, source: str, now: float) -> Admission | None:
        """The board's admission at this tick: judged afresh (`_sync`) once
        per board per tick, the same answer for every phone."""
        if now != self._tick_at:
            self._tick_at = now
            self._tick_admissions = {}
        if source not in self._tick_admissions:
            self._tick_admissions[source] = self._sync(source)
        return self._tick_admissions[source]

    # ── The dispatch ───────────────────────────────────────────────────────

    def dispatch_reason(self, source: str, lock_id: str) -> str | None:
        """Why a press at `source` must not be dispatched to the lock
        `lock_id` now, or None: the board judged afresh, and its admission
        must be for that very lock. The caller has already run the predicate
        with the lock's address; this adds the lock identity."""
        admission = self._sync(source)
        if admission is None:
            return self._last_reason.get(source, NO_ADMISSION)
        if admission.lock_id != lock_id:
            return LOCK_CHANGED
        return None

    # ── The controls ───────────────────────────────────────────────────────

    def attach_platform(self, kind: str, async_add_entities: Callable[..., Any]) -> None:
        """A platform (`switch`, `event`) gives the controller the way to
        add its entities; with a board admitted they are handed over at
        once, inside the platform's own setup."""
        if kind not in PLATFORM_KINDS:
            raise ValueError(kind)
        if self._closed:
            return
        self._adders[kind] = async_add_entities
        if self.wanted:
            self._hand_over_all()

    def controls(self, phone_id: str) -> dict[str, list[Any]]:
        """The phone's live entities by kind (added and not gone)."""
        return {kind: record.live for kind, record in self._controls.get(phone_id, {}).items()}

    def _controls_pending(self, phone_id: str) -> bool:
        record = self._controls.get(phone_id, {}).get("switch")
        if record is None:
            return not self._presses[phone_id].auto_unlock_known
        return not record.settled

    def _make(self, kind: str, presses: Any) -> list[Any]:
        if kind == "switch":
            return [AutoUnlockSwitch(presses, self._logs, controller=self)]
        return [AutoGattspeedPress(presses, controller=self), AutoUnlockPress(presses, controller=self)]

    def _hand_over_all(self) -> None:
        """Hand every phone the entities it is missing, one set per kind:
        a set already handed over (pending, added, or gone by the platform's
        doing) is never handed over again while the controls stay wanted."""
        if self._entry.state not in (ConfigEntryState.SETUP_IN_PROGRESS, ConfigEntryState.LOADED):
            return      # the platforms are reset (or going): a late add is never removed
        for phone_id, presses in self._presses.items():
            handed = self._controls.setdefault(phone_id, {})
            for kind, adder in list(self._adders.items()):
                if kind in handed:
                    continue
                entities = self._make(kind, presses)
                record = handed[kind] = _Handed(kind, entities, self._epoch)
                for entity in entities:
                    self._by_entity[id(entity)] = (phone_id, kind)
                self._logs("arrival_controls", phone=presses.phone.name, kind=kind,
                           change="handed_over", epoch=self._epoch, count=len(entities))
                try:
                    adder(entities, config_subentry_id=presses.phone.subentry_id)
                except Exception as err:  # noqa: BLE001 - the platform refused them
                    record.pending.clear()
                    record.gone.update(id(e) for e in entities)
                    for entity in entities:
                        entity.mark_gone()
                    self._logs("arrival_controls", phone=presses.phone.name, kind=kind,
                               change="aborted", epoch=self._epoch, error=type(err).__name__)
                    if kind == "switch":
                        presses.auto_unlock_known = True

    def entity_added(self, entity: Any) -> None:
        """An entity's `async_added_to_hass` completed. If the controls are
        no longer wanted it is removed next, never inline."""
        found = self._by_entity.get(id(entity))
        if found is None:
            return
        phone_id, kind = found
        record = self._controls.get(phone_id, {}).get(kind)
        if record is None or id(entity) in record.gone:
            return
        record.pending.discard(id(entity))
        presses = self._presses.get(phone_id)
        self._logs("arrival_controls", phone=presses.phone.name if presses else None, kind=kind,
                   change="added", epoch=record.epoch)
        if not self.wanted:
            self._controls_changed()

    def entity_gone(self, entity: Any) -> None:
        """An entity's `async_on_remove` ran: the platform aborted its add,
        or it was removed (by this controller, or by Home Assistant at the
        platform's unload or the person's doing). A set that is gone by
        another's doing is not handed over again until the controls were
        not wanted in between."""
        found = self._by_entity.pop(id(entity), None)
        if found is None:
            return
        phone_id, kind = found
        record = self._controls.get(phone_id, {}).get(kind)
        if record is None or id(entity) in record.gone:
            return
        aborted = id(entity) in record.pending
        record.pending.discard(id(entity))
        record.gone.add(id(entity))
        presses = self._presses.get(phone_id)
        if aborted and kind == "switch" and presses is not None:
            # The platform never added the switch (a row the person disabled,
            # a collision): the preference stands as it is, off by default.
            presses.auto_unlock_known = True
        if not self._closed:
            self._logs("arrival_controls", phone=presses.phone.name if presses else None,
                       kind=kind, change="aborted" if aborted else "removed_by_platform",
                       epoch=record.epoch)

    def _controls_changed(self) -> None:
        """Schedule a transition, never inline: the caller may be inside an
        entity's add, a feed callback or a card's notification."""
        if self._closed or self._scheduled is not None:
            return
        self._scheduled = self._hass.loop.call_soon(self._run_transition)

    def _run_transition(self) -> None:
        self._scheduled = None
        if self._closed:
            return
        task = self._hass.async_create_task(self._async_transition(),
                                            "lockly_gattspeed paddock auto unlock controls")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _async_transition(self) -> None:
        """Bring the controls to the wanted state, one transition at a time:
        wanted, hand over what is missing; not wanted, remove what is live
        (what is still pending is removed once added), and look again."""
        async with self._lock:
            while not self._closed:
                if self.wanted:
                    self._hand_over_all()
                    return
                if not await self._async_remove_unwanted():
                    return

    async def _async_remove_unwanted(self) -> bool:
        """Remove every live entity, through Home Assistant's own removal,
        and forget the sets that are settled. Returns whether anything was
        removed (the caller looks again, the state may have moved)."""
        removed = False
        for phone_id, handed in list(self._controls.items()):
            for kind, record in list(handed.items()):
                for entity in record.live:
                    record.gone.add(id(entity))
                    self._by_entity.pop(id(entity), None)
                    presses = self._presses.get(phone_id)
                    self._logs("arrival_controls", phone=presses.phone.name if presses else None,
                               kind=kind, change="removed", epoch=record.epoch)
                    removed = True
                    try:
                        entity.mark_gone()
                        remover = getattr(entity, "async_remove", None)
                        if remover is not None:
                            await remover()
                    except Exception as err:  # noqa: BLE001 - the next one still goes
                        self._logs("arrival_presses_failed", where="remove",
                                   error=type(err).__name__)
                if record.settled:
                    del handed[kind]
        return removed
