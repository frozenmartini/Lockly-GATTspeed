"""The GATTspeed Sidecar card in Home Assistant.

The house has one Sidecar card, titled "Sidecar", beside the locks and the
Paddock, and every board is a sub-entry inside it (owner, 2026-12-20: "one
Sidecar card"; each board had a card of its own from 2026-09-28). The card
is created with its first board, and **Add Sidecar** adds the next. Each
board's device sits under its own row, and its device page is where the
board is looked after:

- **Reboot**: restarts the board. It refuses while the board is holding a
  lock, so a reboot never cuts a command short;
- **Lock**: the lock at this board's door (owner, 2026-10-01; it replaced the
  Auto Unlock lock when Auto Unlock was taken out). The board watches it,
  the radio line may carry it through this board, and the Paddock takes its
  door as this Sidecar's. Unset, the house's only lock. One Sidecar, one lock
  (rework #27, 2026-11-17: the Second lock went, and the Lock signal sensor
  with it, #25). On a board at a door with no lock (`serves_no_lock`, owner
  2026-10-04) it chooses the door's contact instead (owner, 2026-11-17), and
  the Paddock takes that door as this Sidecar's;
- **Pair phone with Sidecar** (*Add phone* until 2026-12-14), one button on
  the card: pairs an iPhone through a board, for the Paddock; with several
  boards its first page asks which.

The card has no Configure page (owner, 2026-11-17): what the board serves is
what its firmware says, and its entities always sit on a device of their own.

Home Assistant does not reload an entry when a sub-entry is added or
removed. The card's update listener reloads it when the set of boards
differs from the one its setup tried (`sidecar_boards_reload`), and every
board restarts with it; a board's own writes (its role, its Lock) change
its data and reload nothing. A card from before boards moved inside one card
refuses to set up (`sidecar_old_card_refused`): delete it, and add the board
again with **Add Sidecar**.

The board is told its lock in the phone list's command, `lockly_phones`, at
every board connection and when the lock or the phones change (rework #26,
firmware 2026.11.17.1). `lockly_status` is a
plain read of the board's counters, asked once per board connection and after
each connection to the lock through the board ends (`sidecar_status`, its
`why`). A board flashed before 2026.11.17.1 is asked neither its status nor
its phones, and its card notes `needs_reflash`: it still carries the lock's
link.

A board is read through its view, `SidecarBoard` (`sidecar_card_door.py`),
whose names are those a board's own card had. The card is in three files.
This one holds a board's card itself: what the board is,
what its entities show, the status read, the reboot, the board's role, pairing
a phone, saving the lock or the door chosen in its Lock select, and setup and
unload. `sidecar_card_door.py` holds which door a board is at: the rules that
read the lock or door contact chosen for it. `sidecar_card_phones.py` holds
the phone loop: the phone list sent to the board and the feed of phone
readings that comes back. Every public name in them is still read as
`sidecar_card.X`.

Every call goes over the ESPHome entry's own API client (`sidecar.execute`),
never as a Home Assistant action, like the lock's frames.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import CONF_DOOR_CONTACT, DOMAIN
from .logs import Logs, async_logs_ready
from .paddock_board_feed import BOARD_FEEDS, feed_for
from .paddock_doors import async_check_paddock_doors
from .paddock_kinds import is_paddock
from .sidecar import (
    CALL_SLACK_S,
    SIDECAR_PREFIX,
    Sidecar,
    SidecarError,
    execute,
    find_sidecars,
    response_body,
)
from .auto_unlock_guard import card_auto_unlock_reason, notify as notify_auto_unlock
from .sidecar_capability import (
    ROLE_LOCK,
    RuntimeWatch,
    SidecarEvidence,
    Token,
    esphome_runtime,
)
from .unload import discarding

# Every public name of the two part files is bound here again: `sidecar_card.X`
# reads as it did before the file was split, so no reader (the platforms, the
# config flow, the Paddock, Auto Unlock's admission, the tests) has to know
# which file holds a name. `PHONE_MS_DEFAULT` is `const`'s, read here by a test.
from .const import PHONE_MS_DEFAULT  # noqa: F401
from .sidecar_card_door import (  # noqa: F401
    CONF_BOARD_ROLE,
    CONF_LOCKS,
    CONF_SIDECAR_SOURCE,
    SIDECAR_KIND,
    SIDECAR_TITLE,
    SIDECAR_UNIQUE_ID,
    SUBENTRY_BOARD,
    LockChoice,
    SidecarBoard,
    boards,
    card_boards,
    card_door,
    chosen_lock_ids,
    chosen_locks,
    door_choices,
    enabled_cards,
    is_old_sidecar_card,
    is_sidecar_entry,
    lock_choices,
    lock_here,
    locks_at,
    serves_no_lock,
    sidecar_serves_no_lock,
    sidecars_serving,
)
from .sidecar_card_phones import (  # noqa: F401
    FEED_SHARE_MIN_REPLIES,
    FEED_SHARE_WINDOW_S,
    FEED_TIMER_SHARE,
    PHONES_RETRY_S,
    PHONES_WAIT_MS,
    STATUS_TIMEOUT_S,
    FeedTiming,
    PhoneHearingMixin,
    _monotonic,
    list_generation,
    paddock_phones,
    phone_list,
)

PLATFORMS: list[Platform] = [Platform.BUTTON, Platform.SELECT]

LINK_STATUS_FIELDS = (
    "can_cancel", "cancels_ok", "cancels_late", "aborts", "watchdog", "orphans_dropped",
    "adverts", "attempt_before", "attempt_during",
    # Connects opened with the full-time connect scan, and those that fell back
    # to the stack's own.
    "scan_opens", "scan_fallbacks",
    # The phone feed's answers since boot, sent after the lock's advert or by
    # the timer.
    "feed_advert", "feed_timer",
    # The answers the phone timer sent.
    "feed_phone",
    # Cancels the stack confirmed but never settled with a disconnect event,
    # their held link to the lock dropped by the board.
    "strays_dropped",
    # The answers a burst flag's change sent, and the flag changes dropped from
    # a full queue (Step SF).
    "feed_flag", "flag_dropped",
)
"""What `lockly_status` reports from `gattspeed_link` (2026-10-01): copied into
the `sidecar_status` record as they come, counts only. A field the board does
not send is left out."""

REBOOT_TIMEOUT_S = 5.0

ENROLL_WINDOW_S = 120
"""How long the board invites a phone to pair (owner, 2026-09-28: 2 minutes)."""

ENROLL_POLL_S = 10
"""One `lockly_enroll_wait` long-poll; the flow asks again until the window ends."""

ENROLL_GAP_S = 0.5
"""A pause between two asks while the window is open. The board itself waits
up to `ENROLL_POLL_S` before it answers; this only stops a board that answers
at once from being asked in a tight loop."""

ENROLL_DONE = ("captured", "no_irk", "failed", "timed_out", "cancelled")
"""The board's final answers; anything else means the window is still open."""


def _declares(board: Sidecar, action: str, name: str) -> bool:
    """Whether the board's `action` declares an argument `name` (Step SF,
    SF-33): the ESPHome entry's service carries its declared `args`, each
    with a `name`. A service that says nothing of its arguments (no `args`)
    is read as declaring it, so `_plain_status` takes such a board's
    `lockly_status` for an old one. Never raises."""
    try:
        args = getattr(board.services.get(action), "args", None)
        if args is None:
            return True
        return any(getattr(arg, "name", None) == name for arg in args)
    except Exception:  # noqa: BLE001 - the ask must go
        return True


def sidecar_link_ended(hass: HomeAssistant, source: str | None) -> None:
    """A connection to the lock through the Sidecar named by `source` has
    ended, a failed connect included: its card reads the board's counters
    (`SidecarCard.status_soon`, `why: link_ended`; rework #26). Called by
    the board's client (`link_sidecar.py`). No card: nothing. Never
    raises."""
    if not source:
        return
    try:
        for board in boards(hass):
            card = board.runtime_data
            if getattr(card, "source", None) == source and hasattr(card, "status_soon"):
                card.status_soon("link_ended")
                return
    except Exception:  # noqa: BLE001 - a card is not ours to break
        return


class SidecarCard(PhoneHearingMixin):
    """One board's card: what its entities read, and what they ask it to do.
    `entry` is the board's view (`SidecarBoard`), read as a board's own card
    was."""

    def __init__(self, hass: HomeAssistant, entry: SidecarBoard, logs: Logs) -> None:
        self.hass = hass
        self.entry = entry
        self.logs = logs
        self.source: str = entry.data[CONF_SIDECAR_SOURCE]
        self.name: str = entry.title
        self.status: dict[str, Any] | None = None
        """The last `lockly_status` answer, for the diagnostics download:
        `rssi` (dBm or None), `heard_s` (seconds since the board last heard
        the lock, or None), `connected` (the board holds that lock now),
        `lock`, the lock's name, and `version`."""
        self._callbacks: list[Callable[[], None]] = []
        self._status_task: asyncio.Task | None = None
        """The status read running, if any: one at a time, a second request
        while it runs is dropped."""
        self._status_read = False
        """Whether the board's counters were read on its current connection
        (`why: connected`): once per connection, like `_role_read`."""
        self._wake = asyncio.Event()
        """Set to end the phone loop's pause at once: a new board
        connection, or a new lock chosen, so the board hears its lock
        without waiting out the pause."""
        self._last_problem: str | None = None
        self.feed = feed_for(self.source, self.name)   # the same object across reloads
        """What this board hears of the Paddock's phones, for the Paddock."""
        self.feed.clock = _monotonic
        self.feed.call_later = lambda delay, fn: hass.loop.call_later(delay, fn).cancel
        self.readings_logs: Logs | None = None
        """Every phone reading the board reports, one record each (owner,
        2026-10-01: the feed replaced the board's per-phone sensors, and the
        watchers that read those). Its own logs file, so the card's stays
        readable; set at setup."""
        self._sent_generation: int | None = None
        self._phone_ids: list[str] = []
        self._phones_problem: str | None = None
        self.feed_timing = FeedTiming()
        """The phone feed's answers (`feed_reply`)."""
        self.beat_interval_ms: int | None = None
        """One beat of this lock, in ms, as the beat clock last measured it;
        read from the heartbeat of the lock the board watches before each ask
        (`_learn_beat`). None until it is learned: asks carry
        `PHONE_MS_DEFAULT` then."""
        self._feed_problem: str | None = None
        self.card_phones: list[tuple[str, str]] = paddock_phones(hass)
        """(phone_id, name) of the Paddock's phones: the names the phone feed's
        logs file writes."""
        self._role_read = False
        """Whether the board has said what it is since it last came online.
        With no phones to listen for, the card still asks it once."""
        self.evidence = SidecarEvidence()
        """What the board has said it is on its current connection -- its
        explicit role and firmware version -- bound to that connection and
        cleared at every new one (Step G). Auto Unlock's admission reads it
        through `auto_unlock_guard.auto_unlock_reason`; the saved
        `board_role` option is never evidence."""
        self.closed = False
        """Set at unload: a card that is closing admits nothing."""
        self._watch = RuntimeWatch(hass, self.source, self._sync_capability)
        """Tells the card when the board's ESPHome connection may have
        changed (loaded, unloaded, replaced, availability)."""
        self._capability_said: tuple[Any, ...] | None = None
        """The last (reason, generation, role, version) told to the Paddock
        and written: the same again is not repeated."""

    # ── What the board is, on this connection (Step G) ─────────────────────

    @callback
    def _sync_capability(self) -> None:
        """Re-read the board's ESPHome connection and bind the evidence to
        it: a new runtime, client or availability starts a new generation
        and clears what the old one said. Then say the verdict if it moved.
        Called by the watch, and before every exchange that brings evidence.
        Never raises."""
        if self.closed:
            return
        try:
            rebound = self.evidence.bind(esphome_runtime(self.hass, self.source), reason="offline")
        except Exception:  # noqa: BLE001 - another integration's runtime is optional
            self.evidence.invalidate("unreadable")
            rebound = True
        if rebound:
            # A new connection is asked what it is again, phones or not; is
            # told its phones and its lock again, at once (rework #26: a board
            # that rebooted has forgotten both); and its counters are read
            # again once it has them.
            self._role_read = False
            self._sent_generation = None
            self._status_read = False
            self._wake.set()
        self._say_capability()

    def _evidence_request(self, field: str) -> Token:
        """A place for a request about `field`, taken before its await, on
        the connection the board has now."""
        self._sync_capability()
        return self.evidence.request(field)

    def _apply_evidence(self, token: Token, value: Any) -> None:
        """The reply to `token`: kept only when it is still current
        (`SidecarEvidence.apply`), then the verdict said if it moved. The
        connection is re-read first, so a reply asked for on a connection
        that has since been replaced -- a reconnect nobody watched, seen by
        its new `device_info` (P3-3) -- lands on a new generation and is
        dropped."""
        self._sync_capability()
        if self.evidence.apply(token, value):
            self._say_capability()

    @callback
    def _say_capability(self) -> None:
        """Write and tell the Paddock the card's eligibility for Auto Unlock
        (`auto_unlock_guard.card_auto_unlock_reason`, the one predicate)
        when it, or the generation, role or version behind it, changed."""
        try:
            reason = card_auto_unlock_reason(self.hass, self.source)
        except Exception:  # noqa: BLE001 - the predicate never raises; belt and braces
            reason = "sidecar_offline"
        evidence = self.evidence
        state = (reason, evidence.generation, evidence.role, evidence.version)
        if state == self._capability_said:
            return
        self._capability_said = state
        self.logs("sidecar_auto_unlock", eligible=reason is None, reason=reason,
                  generation=evidence.generation, role=evidence.role,
                  version=evidence.version, cleared_by=evidence.cleared_by)
        failed = notify_auto_unlock(self.hass, self.source, reason, evidence.generation)
        if failed:
            # An observer's failure changes nothing decided above.
            self.logs("sidecar_auto_unlock", problem="observer_failed", errors=failed,
                      generation=evidence.generation)

    def start_capability_watch(self) -> None:
        """Subscribe to the board's connection changes (setup, after the
        card is the entry's runtime). A failed subscription is written once;
        admission reads the runtime live either way."""
        problem = self._watch.start()
        if problem is not None:
            self.logs("sidecar_auto_unlock", problem="watch_failed", error=problem)

    @callback
    def close_capability(self) -> None:
        """Unload: the evidence is cleared first and the Paddock told
        (`sidecar_offline`), then the subscriptions go. A reply or a callback
        landing later is inert. Once: the second call (the entry's hook
        after the unload that already closed it) does nothing."""
        if self.closed:
            return
        self.closed = True
        self.evidence.invalidate("unloaded")
        self._say_capability()
        self._watch.stop()

    # ── What the entities read ──────────────────────────────────────────────

    @property
    def board(self) -> Sidecar | None:
        """The board's ESPHome entry, loaded or not; None if it is not found."""
        for sidecar in find_sidecars(self.hass):
            if sidecar.source == self.source:
                return sidecar
        return None

    @property
    def online(self) -> bool:
        board = self.board
        return board is not None and board.available and board.client is not None

    def can(self, action: str) -> bool:
        """The board is answering and was flashed with `action`."""
        board = self.board
        return self.online and board is not None and action in board.services

    @property
    def serves_no_lock(self) -> bool:
        """The board is at a door with no lock (`serves_no_lock`)."""
        return serves_no_lock(self.entry)

    def chosen_locks(self) -> list[LockChoice]:
        """The locks chosen on the card, still set up, in order."""
        return chosen_locks(self.hass, self.entry)

    def locks_here(self) -> list[LockChoice]:
        """The lock(s) at this board's door (`locks_at`)."""
        return locks_at(self.hass, self.entry)

    def note_lock_here(self, change: str) -> None:
        """Write the lock this card follows and why (`lock_here`), with what
        changed: `card_setup`, or a lock entry's `lock_setup`, `lock_unload`
        or `lock_removed` (`note_lock_list_changed`). Only the followed lock
        is named, never the one that changed: a removed lock's name is no
        longer one the Report Log masks."""
        lock, reason = lock_here(self.hass, self.entry)
        self.logs("sidecar_lock_here", lock=lock.title if lock else None,
                  reason=reason, change=change, locks=len(lock_choices(self.hass)))

    def watched(self) -> LockChoice | None:
        """The lock the board is told to watch: the lock here, or None."""
        here = self.locks_here()
        return here[0] if here else None

    # ── Updates ─────────────────────────────────────────────────────────────

    def register_callback(self, cb: Callable[[], None]) -> Callable[[], None]:
        self._callbacks.append(cb)
        return lambda: self._callbacks.remove(cb)

    @callback
    def _fire(self) -> None:
        for cb in list(self._callbacks):
            cb()

    def _note_once(self, last: str | None, problem: str | None, event: str,
                   fields: dict[str, Any]) -> str | None:
        """Log `problem` as `event` if it differs from `last`; returns it, the
        new `last`. None is a return to normal and logs nothing."""
        if problem != last and problem is not None:
            self.logs(event, reason=problem, **fields)
        return problem

    def _problem(self, problem: str | None, **fields: Any) -> None:
        """Log a reason the board's counters cannot be read, once per change
        of reason."""
        self._last_problem = self._note_once(
            self._last_problem, problem, "sidecar_status_unavailable", fields)

    def _status_blocked(self, board: Sidecar | None) -> tuple[str, dict[str, Any]] | None:
        """Why the board's counters cannot be read now, with the record's
        fields, or None when they can: at a door with no lock, offline, a
        board flashed before 2026.11.17.1 (`lockly_status` still takes an
        address, or `lockly_phones` takes no lock: decision 5 of rework #26,
        no fallback), or no lock to watch."""
        if self.serves_no_lock:
            return "serves_no_lock", {}
        if board is None or not self.online:
            return "board_offline", {}
        if not self._plain_status(board):
            return "needs_reflash", {}
        if self.watched() is None:
            return "no_lock_to_watch", {"locks": len(lock_choices(self.hass))}
        return None

    @staticmethod
    def _plain_status(board: Sidecar) -> bool:
        """Whether the board has today's `lockly_status`, a plain read (no
        `address`), and is told its lock with its phones (`lockly_phones`
        declares `lock`). A `lockly_status` that says nothing of its
        arguments is read as declaring `address` (`_declares`): an old one,
        never asked."""
        if "lockly_status" not in board.services or "lockly_phones" not in board.services:
            return False
        return (not _declares(board, "lockly_status", "address")
                and _declares(board, "lockly_phones", "lock"))

    def _note_status_state(self, board: Sidecar | None) -> bool:
        """From the phones pass: note why the counters cannot be read
        (`sidecar_status_unavailable`, once per change of reason), and
        whether they can."""
        blocked = self._status_blocked(board)
        if blocked is not None:
            self.status = None
            self._problem(blocked[0], **blocked[1])
            return False
        if self._last_problem not in (None, "status_failed"):
            # Back to normal: nothing to log, and the same reason later is
            # a change again.
            self._last_problem = None
        return True

    @callback
    def status_soon(self, why: str) -> None:
        """Read the board's counters on a task of its own, not awaited (a
        connection to the lock through this board has ended). Dropped while
        one runs, or when the card is closing."""
        if self.closed or (self._status_task is not None and not self._status_task.done()):
            return
        self._status_task = self.hass.async_create_background_task(
            self.async_read_status(why), f"lockly_gattspeed sidecar status {self.source}")

    async def async_read_status(self, why: str) -> None:
        """One `lockly_status` read (`why`: `connected` or `link_ended`).
        Asked only of a board that can be read (`_status_blocked`). Never
        raises but on a cancel."""
        try:
            board = self.board
            if self._status_blocked(board) is not None or board is None:
                return
            status = await self._async_status_of(board, why)
            if status is not None:
                self.status = status
                self._problem(None)
        except asyncio.CancelledError:
            raise
        except Exception as err:  # noqa: BLE001 - a read must never break the card
            self._problem("status_failed", error=type(err).__name__)

    async def _async_status_once(self, board: Sidecar) -> None:
        """The counters, once per board connection (`why: connected`),
        after the phone list's command so the board already knows its
        lock. Why they cannot be read is noted at every pass, once per
        change, the connection's read done or not (review of Plan B: a lock
        cleared after the read went unnoted)."""
        if not self._note_status_state(board) or self._status_read:
            return
        self._status_read = True
        if self._status_task is not None and not self._status_task.done():
            return   # a read is running: it is this connection's
        task = asyncio.current_task()
        self._status_task = task
        try:
            await self.async_read_status("connected")
        finally:
            if self._status_task is task:
                self._status_task = None

    async def _async_status_of(self, board: Sidecar, why: str) -> dict[str, Any] | None:
        # The version this reply brings is evidence for the connection the
        # board has now (Step G): its place is taken before the await, and a
        # failed or unreadable reply clears the version until a good one.
        lock = self.watched()
        version_token = self._evidence_request("version")
        try:
            result = await execute(board, "lockly_status", {},
                                   want_data=True, timeout=STATUS_TIMEOUT_S)
            body = response_body(result)
            if not isinstance(body, dict):
                raise ValueError("lockly_status: body is not an object")
        except (SidecarError, ValueError) as err:
            self._apply_evidence(version_token, None)
            self._problem("status_failed", error=type(err).__name__)
            return None
        self._apply_evidence(version_token, body.get("version"))
        rssi = body.get("rssi")
        heard_ms = body.get("heard_ms")
        status = {
            "rssi": int(rssi) if isinstance(rssi, (int, float)) else None,
            "heard_s": (round(heard_ms / 1000, 1)
                        if isinstance(heard_ms, (int, float)) else None),
            "connected": bool(body.get("connected")),
            "lock": lock.title if lock is not None else None,
            "version": body.get("version") if isinstance(body.get("version"), str) else None,
        }
        # The link component's counters: the cancel and the lock's advert counts.
        link_fields = {k: body.get(k) for k in LINK_STATUS_FIELDS if k in body}
        self.logs("sidecar_status", why=why, lock=status["lock"], rssi=status["rssi"],
                  heard_s=status["heard_s"], connected=status["connected"],
                  uptime_s=body.get("uptime_s"), version=status["version"],
                  **link_fields)
        return status

    # ── What the entities ask for ───────────────────────────────────────────

    async def async_reboot(self) -> None:
        """Restart the board. Raises `SidecarError` when it cannot, or refuses."""
        board = self.board
        if board is None or not self.can("lockly_reboot"):
            self.logs("sidecar_reboot_refused",
                      reason="needs_reflash" if self.online else "board_offline")
            raise SidecarError(
                "lockly_reboot: " + ("needs a reflash" if self.online else "board offline"),
                answered=True)
        self.logs("sidecar_reboot_requested")
        try:
            await execute(board, "lockly_reboot", {}, timeout=REBOOT_TIMEOUT_S)
        except SidecarError as err:
            self.logs("sidecar_reboot_refused", reason=str(err), answered=err.answered)
            raise
        self.logs("sidecar_reboot_sent")
        self.status = None
        self._fire()

    # ── What the board says it is ───────────────────────────────────────────

    async def _async_ask_role(self, board: Sidecar) -> None:
        """With no phones to listen for, ask the board once, at once, what it
        is: a board at a door with no lock says so only in its phone replies."""
        if self._role_read:
            return
        self._read_role(await self._async_rssi(board, 0))

    async def async_ask_role_first(self) -> None:
        """Setup's first act: ask an online, flashed board what it is, before
        the lock fallback can run (a first status ask; until 2026-10-28 the
        Apple Home follow too). Live, 2026-10-05 12:34:37 AM PDT
        [07:34:37Z], a fresh card on a board flashed as `phones` ran half a second as a lock-serving
        card for want of this. Asked whatever `board_role` is kept (Step G):
        the option is a hint, and what the board says on this connection is
        the evidence. A reply with no role keeps nothing and goes on as before;
        one that does not answer, or answers nothing, is
        left to the phone pass, which asks again -- except a board flashed
        before 2026.11.17.1, which the phone pass asks nothing (D2 of rework
        #85). Bounded by the ask's own 5 s, never raises."""
        board = self.board
        if board is None or not self.online or "lockly_rssi" not in board.services:
            return
        try:
            await self._async_ask_role(board)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - setup never waits on or fails for it
            return

    def _read_role(self, body: Any) -> None:
        """Keep what a `lockly_rssi` reply says the board is, in the card's
        options: a configuration and display hint. An empty reply says
        nothing, and the board is asked again. A reply with no role leaves
        the option as it is, and for Auto Unlock's admission that board is
        unknown, never a lock (Step G; the evidence is `_async_rssi`'s)."""
        if not isinstance(body, dict) or not body:
            return
        self._role_read = True
        role = body.get("role")
        if not isinstance(role, str) or not role:
            return
        previous = self.entry.options.get(CONF_BOARD_ROLE)
        if role == (previous or ROLE_LOCK):
            return
        self.entry.update(self.hass, **{CONF_BOARD_ROLE: role})
        version = body.get("version")
        self.logs("sidecar_role", role=role,
                  version=version if isinstance(version, str) else None,
                  previous=previous)
        # With a lock or without changes the Paddock's doors.
        async_check_paddock_doors(self.hass, self.logs)
        self._fire()

    # ── Pairing a phone; the lock or the door here ──────────────────────────

    async def async_enroll_start(self) -> str:
        """Open the board's pairing window. Returns the name it advertises
        under, for the person to tap. Raises `SidecarError` when the board
        cannot (not flashed with it, offline) or refuses (holding a lock)."""
        board = self.board
        if board is None or not self.can("lockly_enroll_start"):
            reason = "needs_reflash" if self.online else "board_offline"
            self.logs("sidecar_enroll_refused", reason=reason)
            raise SidecarError(f"lockly_enroll_start: {reason}", answered=True)
        try:
            result = await execute(board, "lockly_enroll_start",
                                   {"window_ms": ENROLL_WINDOW_S * 1000},
                                   want_data=True, timeout=STATUS_TIMEOUT_S)
            body = response_body(result)
        except (SidecarError, ValueError) as err:
            self.logs("sidecar_enroll_refused", reason=str(err))
            raise SidecarError(str(err), answered=True) from err
        name = str(body.get("name") or "")
        self.logs("sidecar_enroll_started", window_s=ENROLL_WINDOW_S, advertised_as=name)
        return name

    async def async_enroll_wait(self) -> dict[str, Any]:
        """The board's pairing result, waiting up to `ENROLL_POLL_S`.

        `state` is one of `ENROLL_DONE` once finished. The IRK is in the answer
        only when captured, and this method never writes it -- or the phone's
        address -- anywhere: the logs file gets the state and the reason."""
        board = self.board
        if board is None or not self.can("lockly_enroll_wait"):
            return {"state": "board_offline"}
        try:
            result = await execute(board, "lockly_enroll_wait",
                                   {"timeout_ms": ENROLL_POLL_S * 1000},
                                   want_data=True, timeout=ENROLL_POLL_S + CALL_SLACK_S)
            body = response_body(result)
        except (SidecarError, ValueError) as err:
            return {"state": "no_answer", "error": type(err).__name__}
        if body.get("state") in ENROLL_DONE:
            self.logs("sidecar_enroll_result", state=body.get("state"),
                      fail_reason=body.get("fail_reason") or None,
                      key_received=bool(body.get("irk")))
        return body

    async def async_enroll_cancel(self) -> None:
        board = self.board
        if board is None or not self.can("lockly_enroll_cancel"):
            return
        try:
            await execute(board, "lockly_enroll_cancel", {}, timeout=STATUS_TIMEOUT_S)
        except SidecarError:
            return
        self.logs("sidecar_enroll_cancelled")

    async def async_set_lock(self, entry_id: str | None) -> None:
        """Choose the lock at this board's door, or clear it. Refused on a
        card that serves no lock: there is no lock at its door to choose.
        The phone loop is woken, so the board is told at once."""
        if self.serves_no_lock:
            self.logs("sidecar_locks_refused", reason="serves_no_lock")
            return
        self.entry.update(self.hass, **{CONF_LOCKS: [entry_id] if entry_id else None})
        chosen = self.chosen_locks()
        self.logs("sidecar_locks", locks=[lock.title for lock in chosen])
        # The chosen lock is the door this board is at, to the Paddock.
        async_check_paddock_doors(self.hass, self.logs)
        self._wake.set()
        self._fire()

    async def async_set_door(self, entity_id: str | None) -> None:
        """Choose the door contact of this board's door, or clear it: the
        Lock select on a board that serves no lock (owner, 2026-11-17). Kept
        as the card's `door_contact`, the key the card's Configure page once
        saved, so a door chosen there carries over. Refused on a card that
        serves a lock: its door is its lock's. The Paddock is asked to check
        its doors, as for a lock, and the other cards' lists follow (a door
        one card takes leaves the others' lists)."""
        previous = self.entry.options.get(CONF_DOOR_CONTACT) or None
        if not self.serves_no_lock:
            self.logs("sidecar_door", door=entity_id, previous=previous,
                      refused="serves_a_lock")
            return
        self.entry.update(self.hass, **{CONF_DOOR_CONTACT: entity_id or None})
        self.logs("sidecar_door", door=entity_id or None, previous=previous)
        # The door this board is at, to the Paddock.
        async_check_paddock_doors(self.hass, self.logs)
        self._fire()
        for other in boards(self.hass):
            card = other.runtime_data
            if isinstance(card, SidecarCard) and card is not self:
                card._fire()


def device_info(card: SidecarCard) -> DeviceInfo:
    """The device a board's entities sit on: always a device of its own
    (owner, 2026-11-17), under the board's row on the Sidecar card."""
    return DeviceInfo(identifiers={(DOMAIN, card.source)}, name=card.name,
                      manufacturer="Lockly GATTspeed", model="GATTspeed Sidecar")


class SidecarEntity(Entity):
    """An entity on a Sidecar's card."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, card: SidecarCard, key: str) -> None:
        self._card = card
        self._attr_translation_key = key
        self._attr_unique_id = f"{card.source}_{key}"
        self._attr_device_info = device_info(card)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._card.register_callback(self.async_write_ha_state))


def note_lock_list_changed(hass: HomeAssistant, change: str) -> None:
    """A lock entry set up, unloaded or was removed (`change`: `lock_setup`,
    `lock_unload`, `lock_removed`): every board on a loaded Sidecar card
    writes the lock it now follows (`SidecarCard.note_lock_here`). A card
    that is disabled or not loaded writes nothing; its next setup writes its
    own. That
    includes a card whose setup failed: Home Assistant leaves its
    `runtime_data` in place, so the state is read too. Then the Paddock
    checks its doors (rework #115): a lock gone, one more or one fewer, or a
    contact changed while its lock was not running can move a board's door.
    Nothing while Home Assistant stops. Never raises: a card is not ours to
    break."""
    from homeassistant.config_entries import ConfigEntryState

    if getattr(hass, "is_stopping", False):
        return
    try:
        entries = enabled_cards(hass)
    except Exception:  # noqa: BLE001
        return
    running = (ConfigEntryState.SETUP_IN_PROGRESS, ConfigEntryState.LOADED)
    for entry in entries:
        card = getattr(entry, "runtime_data", None)
        if not isinstance(card, SidecarCard):
            continue
        if getattr(entry, "state", ConfigEntryState.LOADED) not in running:
            continue
        try:
            card.note_lock_here(change)
        except Exception:  # noqa: BLE001
            continue
    if entries:                      # no board, no Paddock door
        try:
            async_check_paddock_doors(hass, None)
        except Exception:  # noqa: BLE001
            return


class SidecarBoards:
    """The Sidecar card's runtime: one `SidecarCard` per board, by its
    sub-entry id (`cards`), and the boards its setup tried (`tried`), which
    the update listener compares with the boards the card holds now."""

    def __init__(self) -> None:
        self.cards: dict[str, SidecarCard] = {}
        self.tried: frozenset[str] = frozenset()
        self.reload_scheduled = False

    def first_logs(self) -> Logs | None:
        """The first board's logs file, for a record of the card as a whole;
        None with no board."""
        return next((card.logs for card in self.cards.values()), None)


def card_logs(hass: HomeAssistant, entry: Any) -> Logs | None:
    """Where a record of the card as a whole goes: the first board's logs
    file, else the Paddock's, else None."""
    runtime = getattr(entry, "runtime_data", None)
    if isinstance(runtime, SidecarBoards) and (logs := runtime.first_logs()) is not None:
        return logs
    from .paddock import paddock_entry  # noqa: PLC0415 - the Paddock imports this module's names

    paddock = paddock_entry(hass)
    return getattr(getattr(paddock, "runtime_data", None), "logs", None)


async def async_refuse_old_card(hass: HomeAssistant, entry: Any) -> None:
    """End the setup of a Sidecar card from before the boards moved into one
    card (`is_old_sidecar_card`; owner, 2026-12-20: "I'll delete and re
    add"). `sidecar_old_card_refused` goes to that board's own logs file,
    then a configuration error with a translated message saying to delete it
    and add the board again, which Home Assistant does not retry. Nothing is
    migrated or deleted."""
    from homeassistant.exceptions import ConfigEntryError  # noqa: PLC0415

    await async_logs_ready(hass)
    mac = str(entry.data.get(CONF_SIDECAR_SOURCE) or "")[len(SIDECAR_PREFIX):]
    logs = Logs(hass, kind=f"sidecar-{mac.replace(':', '')}", journal="sidecar", address=None)
    logs("sidecar_old_card_refused")
    await logs.async_close(outcome="refused")
    raise ConfigEntryError(translation_domain=DOMAIN, translation_key="sidecar_old_card")


async def _async_setup_board(hass: HomeAssistant, entry: Any, board: SidecarBoard,
                             runtime: SidecarBoards) -> SidecarCard:
    """Set up one board on the card, as a board's own card was set up, but
    for the Paddock's reload and door check, which the card does once after
    every board."""
    mac = board.data[CONF_SIDECAR_SOURCE][len(SIDECAR_PREFIX):]
    logs = Logs(hass, kind=f"sidecar-{mac.replace(':', '')}",
                journal="sidecar", address=None)
    card = SidecarCard(hass, board, logs)
    card.readings_logs = Logs(hass, kind=f"phonefeed-{mac.replace(':', '')}",
                              journal="phonefeed", address=None)
    # The board's card from here, so the first ask below is judged as this
    # card's evidence (Step G); nothing reads it before the setup returns
    # that did not already.
    runtime.cards[board.subentry_id] = card
    # Before anything that serves a lock: the role decides whether it does.
    await card.async_ask_role_first()
    found = card.board
    logs("sidecar_setup", board_found=found is not None, online=card.online,
         actions=sorted(found.services) if found else [],
         locks=len(lock_choices(hass)), locks_chosen=len(card.chosen_locks()))
    # Watching the board's connection for Auto Unlock's admission (Step G):
    # closed by `async_unload_sidecar`, which clears the evidence first; the
    # hook covers a setup that fails part of the way.
    card.start_capability_watch()
    entry.async_on_unload(discarding(card.close_capability))
    # The lock it follows, with its role known.
    card.note_lock_here("card_setup")
    # The Paddock reads this on every pass: the board is one more radio to it.
    BOARD_FEEDS[card.source] = card.feed
    entry.async_on_unload(discarding(BOARD_FEEDS.pop, card.source, None))
    listening = hass.async_create_background_task(
        card.async_hear_phones(), f"lockly_gattspeed sidecar phones {mac}")
    entry.async_on_unload(discarding(listening.cancel))
    return card


async def async_setup_sidecar(hass: HomeAssistant, entry: Any) -> bool:
    """Set up the Sidecar card: every board on it, one by one. Each board's
    phone loop tells it its phones and its lock and reads its counters
    (rework #26: no timer). A board that is offline or unflashed is not a
    setup failure: its card says so, and the loop finds it. A card with no
    board sets up too: deleting the last board leaves the card."""
    await async_logs_ready(hass)
    runtime = SidecarBoards()
    entry.runtime_data = runtime
    on_card = card_boards(entry)
    # Tried, set up or not: the listener compares the boards with these, so a
    # board whose setup failed never reloads the card on every write.
    runtime.tried = frozenset(board.subentry_id for board in on_card)
    for board in on_card:
        await _async_setup_board(hass, entry, board, runtime)
    # A Paddock set up before a board's feed existed has no sensors for it and
    # no listener on it (review 2026-10-01: the two entries set up side by
    # side, in no fixed order). Its reload binds it; one that has read every
    # feed -- this card's own reload -- needs none, phones or not. Once for
    # all the boards: two reloads would drop every phone's entities twice.
    missing: set[str] = set()
    for card in runtime.cards.values():
        missing.update(
            other.entry_id for other in hass.config_entries.async_entries(DOMAIN)
            if is_paddock(other) and other.entry_id not in card.feed.paddocks)
    logs = runtime.first_logs()
    for other in hass.config_entries.async_entries(DOMAIN):
        if (other.entry_id in missing
                and getattr(other, "runtime_data", None) is not None
                # A Paddock that is only the list of phones listens to no feed.
                and getattr(other.runtime_data, "listener", None) is not None
                # One that has scheduled its own reload reads the feeds then.
                and not getattr(other.runtime_data, "reload_scheduled", False)):
            if logs is not None:
                logs("sidecar_feed_paddock_reload", paddock=other.entry_id)
            hass.config_entries.async_schedule_reload(other.entry_id)
    # A board that changed its door, its role or its locks since the Paddock
    # set up (chosen while it was unloaded, or a new board, or a board
    # deleted) changes the Paddock's doors. A Paddock reloaded just above for
    # a feed reads them afresh anyway.
    async_check_paddock_doors(hass, logs, pending=missing)
    # After the last board: each board's first role answer writes its data
    # during its setup, and every such write calls the listeners.
    entry.async_on_unload(entry.add_update_listener(_async_boards_changed))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # A board added or deleted while the boards above were set up (each
    # board's setup awaits the board) called no listener: none was registered
    # yet, and the previous setup's went with its unload. Compared once here,
    # so a second **Add Sidecar** that lands during the first one's reload
    # still reloads the card. The reload waits for this setup to end.
    await _async_boards_changed(hass, entry)
    return True


async def _async_boards_changed(hass: HomeAssistant, entry: Any) -> None:
    """The card's update listener: a board added or deleted reloads the card
    (Home Assistant reloads nothing for a sub-entry), so every board is set up
    again; any other write -- a board's Lock, its role -- changes a board's
    data and reloads nothing. Once per change: a second write before the
    reload runs schedules nothing more."""
    runtime = getattr(entry, "runtime_data", None)
    if not isinstance(runtime, SidecarBoards) or runtime.reload_scheduled:
        return
    now = frozenset(board.subentry_id for board in card_boards(entry))
    if now == runtime.tried:
        return
    runtime.reload_scheduled = True
    if (logs := card_logs(hass, entry)) is not None:
        logs("sidecar_boards_reload", before=len(runtime.tried), after=len(now))
    hass.config_entries.async_schedule_reload(entry.entry_id)


async def async_unload_sidecar(hass: HomeAssistant, entry: Any) -> bool:
    # The platforms first: if they refuse, the card goes on running, and the
    # Paddock must still see its feeds (review 2026-09-28 #2).
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if not unloaded:
        return False
    runtime = entry.runtime_data
    cards = list(runtime.cards.values()) if isinstance(runtime, SidecarBoards) else []
    for card in cards:
        # Auto Unlock's evidence first (Step G): cleared and the Paddock told
        # before anything else of the card goes, so a late reply or callback
        # finds nothing to revive. The hook covers a setup that failed part way.
        card.close_capability()
        # Deliberately before the `async_on_unload` hook that pops it too: the
        # Paddock stops reading the feed before the logs close, and the hook
        # still covers a setup that failed part of the way.
        BOARD_FEEDS.pop(card.source, None)
    # A card the owner disabled is not coming back up: no setup follows to
    # tell the Paddock, and it built its doors at setup. Only a disabled one --
    # an ordinary reload's setup does that itself, and a second reload here
    # would drop every phone's entities twice. The logs are still open: the
    # reload is written to the first board's.
    if getattr(entry, "disabled_by", None):
        async_check_paddock_doors(hass, runtime.first_logs() if cards else None,
                                  leaving=entry)
    for card in cards:
        await card.logs.async_close(outcome="unloaded")
        if card.readings_logs is not None:
            await card.readings_logs.async_close(
                outcome="unloaded", **card.feed_timing.summary())
    return True
