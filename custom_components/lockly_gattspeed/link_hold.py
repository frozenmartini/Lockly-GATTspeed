"""Auto Unlock's flow: the connect press, the unlock press, and the lock-back.

The link's one owner is the connection manager (`link_manager.py`, owner's
connection policy 2026-10-13 § 1): nothing here holds the link, hands it to
anyone or lets it go. What Auto Unlock does to the link is **work**, said to
the manager like any command's:

* **the connect press** (a phone stepping in rose at the door's Sidecar) is
  work from the press until the unlock press, or for `AUTO_UNLOCK_CONNECT_S`
  with no press (policy § 3 step 1, on every lock, Apple Home or not). It
  connects if the link is down and sends nothing. At 60 s with no press the
  work ends and the manager's finish rule runs;
* **the unlock** goes over that link, or cold, as a command: its confirm's
  end runs the finish rule. The connect press's work ends with the unlock's
  command, so the two are one piece of work and nothing lets go between them;
* **the attempts** (owner, 2026-10-13, policy § 4 *Auto Unlock attempts*):
  an unlock that happened is what uses the press's pass (one unlock per
  connect press, Step C, 2026-11-16). Inside the flow's window an
  attempt that sent nothing or was refused is tried again; a frame out with
  no answer is read first, and tried again only if the bolt is still locked.
  Attempts stop at a door opening, at any read showing the bolt unlocked, at
  the window's end, at the phone's switch turning off, and at anything that
  is not one of those two outcomes. Each attempt is a new command through
  `_async_auto_unlock_attempt` below, never a frame re-sent
  (`_async_auto_unlock_attempts` below is one of the family's two loops over
  a bolt command, beside `link_retry._async_unlock_attempts`, and the
  structural guard knows both). The attempts are paced
  like the Home Assistant auto-lock's rounds (owner, 2026-10-13, P2 answer
  1): before attempt n >= 2 the loop waits `AUTOLOCK_BACKOFF_S[n-2]` -- 5 s,
  10 s, 20 s -- and the window is `AUTO_UNLOCK_CONNECT_S` from the unlock
  press (P2 answer 4), so an attempt whose wait would end at or after it is
  not made;
* **E5, the lock-back** (`link_lockback.py`), is scheduled work of its own:
  `AUTO_UNLOCK_LOCK_BACK_S` from the unlock that happened (P2 answer 2: the
  person always gets 60 s to open the door), or from the unlock press when
  none was confirmed, with no door opening since, through the Home Assistant
  auto-lock's spot, connecting cold if the window has closed. E5 never fires
  while the press's attempts or their confirm are running: due then, it waits
  for their result. A door opening after the unlock ends the flow and that is
  all it does: the link is the manager's.

The flow's ends E1-E4 and the door hold -- the link kept through door use and
handed to the auto-lock -- were deleted on 2026-10-13 (Step K1, policy § 3:
"Do not retain the connection while waiting for the door to open or close";
§ 2: the idle window is the one tail). A second connect press during a flow
joins it; nothing is queued.
"""

from __future__ import annotations

import asyncio
from contextlib import suppress
from datetime import datetime, timezone
from typing import Any

from homeassistant.core import callback

from collections.abc import Callable

from .const import AUTO_UNLOCK_CONNECT_S, AUTO_UNLOCK_LOCK_BACK_S, AUTOLOCK_BACKOFF_S
from .auto_unlock_guard import auto_unlock_reason, canonical_source
from .command_log import AUTO_UNLOCK
from .link_attempt import MotorAttempt
from .link_connect import PRESS_RACE
from .link_errors import (
    _LOGGER,
    CONNECT_FAILURES,
    READ_FAILURES,
    CommandRejected,
    CredentialError,
    LocklyError,
    NotConnected,
)
from .link_retry import NO_ANSWER

WARM_UP = "auto_unlock_connect"
"""The connect press's work, as the manager names it."""

ATTEMPTS = "auto_unlock_attempts"
"""The unlock press's attempts, as work: from the first attempt to the last
one's end, so nothing lets go between two attempts."""

RETRY_AFTER = frozenset({"refused", "not_sent"})
"""Attempt outcomes that have not happened and may be tried again (policy
§ 4 *Auto Unlock attempts*)."""


class AutoUnlockFlow:
    """One Auto Unlock flow (owner, 2026-10-09, plan § 4): from the connect
    press, or from the unlock press when no connect press came first, to its
    end. Times are the loop's."""

    __slots__ = ("phone", "connect_at", "unlock_at", "unlocked_utc", "pressed", "timer",
                 "warming", "attempting", "lock_back_due", "woken")

    def __init__(self, phone: str, connect_at: float | None) -> None:
        self.phone = phone
        """The phone that pressed: the connect press's, then the unlock
        press's whose frame went out last (the name E5's lock-back carries)."""
        self.connect_at = connect_at
        self.unlock_at: float | None = None
        """When `async_auto_unlock` fired: the warm-up's 60 s no longer
        apply, E5 counts. A later unlock press whose frame goes out moves it
        to its own press (review R1, 2026-10-09)."""
        self.unlocked_utc: datetime | None = None
        """When the unlock press's frame went out: a read older than this
        cannot tell E5 the bolt is locked again (review R1, 2026-10-09)."""
        self.pressed: tuple[str, float] | None = None
        """A later unlock press (phone, loop time) waiting for its frame: E5
        counts from it only once its frame goes out."""
        self.warming = False
        """The connect press's work (`WARM_UP`) is open and no unlock press
        has taken it over yet."""
        self.timer: asyncio.TimerHandle | None = None
        """The next end due: the warm-up's 60 s, or E5."""
        self.attempting = False
        """The unlock press's attempts, or the confirm of the one accepted,
        are running: their result (`_auto_unlock_result`) is not known yet."""
        self.lock_back_due = False
        """E5 came due while `attempting`: it runs when the result comes, unless
        the result is an unlock that happened (then E5 is re-armed from it)."""
        self.woken = asyncio.Event()
        """Set when the flow ends: a wait between two attempts ends with it."""


class HoldMixin:
    """Auto Unlock's flow (see the module docstring). The class keeps the
    name the family imports it by; it holds nothing.

    State it owns, created by `_init_hold()` (one call in `LocklyLink.__init__`):
    `_auto_flow`, `_connect_press_race` (the development switch *Connect press without
    Sidecar*, plan B DO-2) and `_auto_unlock_running`; and the attempt's
    `_unlock_waiting` and `_unlock_sidecar` (the radio line reads those two,
    `link_radio_line.py`), which are made in `LocklyLink.__init__`.

    State it reads and other parts write: `connected`, `_stopping`, `_loop`,
    `_last_run` (`link_connect._end_run`); for the checks and the verdict the
    motor's `_motor_pending`, `_command_seq` and `_last_command_at`
    (`link_motor.py`), the confirm's `_confirm_task` and `_confirmed_seq`
    (`link_confirm.py`), `status`, `unconfirmed`, `_bolt_read_utc` and
    `assumed_locked`, the door's `_door_contact` and `door_open`
    (`link_door.py`); and `hass`, `address` and `logs`, which every part
    uses.

    Host methods it calls: `_begin_work`, `_end_work`, `_async_connect_to_read`
    (the manager's, `link_manager.py`), `_async_connect` (`link_connect.py`),
    `_lock_back` (`link_lockback.py`) at E5; and for the attempts
    `_async_motor` (`link_motor.py`), `_settle_unanswered` (`link_retry.py`),
    `_async_read_status` under `_operation_lock` (`link_status.py`),
    `person_or_phone` (`link_activity.py`), `_autolock_unsent`
    (`link_autolock.py`), `_confirming` (`link_confirm.py`) and `locked_now`
    (`link_apple_home.py`). `async_auto_unlock` below calls
    `_auto_unlock_pressed` at the press, `_async_auto_unlock_attempts` for
    the attempts, `_end_warm_up` when they have ended and `_auto_unlock_result`
    once the press's result is known; the motor calls
    `_auto_unlock_sent` at the Auto Unlock's frame; the door calls
    `_auto_unlock_door`.
    """

    def _init_hold(self) -> None:
        """The state this part owns (one call in `LocklyLink.__init__`)."""
        self._auto_flow = None
        """Auto Unlock's flow (`link_hold.AutoUnlockFlow`; owner, 2026-10-09,
        plan § 4): the connect press to its end. None otherwise."""
        self._auto_unlock_running = False
        self._connect_press_race = False
        """The development overlay's *Connect press without Sidecar* switch
        (`link_hold.set_connect_press_sidecar_dev`, plan B DO-2); off in
        every install."""

    @callback
    def _halt_flow(self) -> None:
        """Teardown (`async_stop`): no timer of the flow's may fire later. Its
        work is cleared by the manager's own halt."""
        flow, self._auto_flow = self._auto_flow, None
        if flow is None:
            return
        if flow.timer is not None:
            flow.timer.cancel()
        flow.woken.set()

    # ── The connect press: the warm-up ────────────────────────────────────

    async def async_auto_unlock_connect(self, phone: str, sidecar: str | None = None) -> None:
        """Auto Unlock's first step: the connect press (a phone stepping in
        rose at the door's Sidecar, its *Auto Unlock* switch on). The link is
        brought up and kept as work for the unlock press; nothing is sent.

        **Admitted first** (release cut, Step G): `sidecar`, the door board
        the press came from, must be online, serve this lock and have said
        on its current connection that it is a lock board on firmware new
        enough (`auto_unlock_guard.auto_unlock_reason`, one read of memory).
        Refused, the press is written as `auto_unlock_skipped` with
        `action: connect` and nothing else happens: no flow, no work, no
        connect, and a flow already running is left as it is. Admitting the
        connect authorizes no unlock: the unlock press is admitted on its
        own when it comes.

        Not a function of its own any more (owner, 2026-10-09: "There is no
        'auto gattspeed' function separately ... It is part of Auto Unlock
        chain"). With no unlock press the work ends `AUTO_UNLOCK_CONNECT_S`
        after this press, flat, and the manager's finish rule runs: a door
        movement or a command does not start it again. Every lock alike,
        Apple Home or not (policy § 3 step 1: a held link with no bolt move
        does not make Apple read). A press while a flow is running joins it.
        """
        if self._stopping:
            return
        reason = auto_unlock_reason(self.hass, self.address, sidecar)
        if reason is not None:
            self.logs("auto_unlock_skipped", phone=phone, reason=reason, action="connect")
            return
        if self._auto_flow is not None:
            self.logs("auto_unlock_connect", phone=phone, link="flow_running")
            return
        flow = self._auto_flow = AutoUnlockFlow(phone, self._loop.time())
        flow.warming = True
        self._begin_work(WARM_UP)
        flow.timer = self._loop.call_later(AUTO_UNLOCK_CONNECT_S,
                                           self._auto_unlock_flow_due, flow, "no_press_60s")
        self.logs("auto_unlock_flow", state="started", phone=phone, by="connect_press")
        if self.connected:
            self.logs("auto_unlock_connect", phone=phone, link="up")
            return
        self.logs("auto_unlock_connect", phone=phone, link="connecting")
        # With the development switch on, Home Assistant's radios race for
        # the warm-up with the Sidecar left out, three rounds (plan B DO-2):
        # the Sidecar judges the unlock press, and hears better while it
        # holds no link. Off, what every install does: `background`.
        purpose = PRESS_RACE if self._connect_press_race else "background"
        started = self._loop.time()
        try:
            # A read's kind of connect: a connect under way for a command is
            # joined.
            await self._async_connect(purpose=purpose, fenced=True)
        except CONNECT_FAILURES as err:
            # The work stays open for its 60 s: an unlock press inside them
            # connects for itself, as it does with no connect press at all.
            self.logs("auto_unlock_connect", phone=phone, link="connect_failed",
                      error=type(err).__name__, detail=str(err))
            if purpose == PRESS_RACE:
                self._press_race_failed(phone, started)

    def _press_race_failed(self, phone: str, started: float) -> None:
        """The connect press's race found no radio (plan B DO-2): written in
        the logs file only, never in Home Assistant's log (DO-24). A warm-up
        that joined a run already under way rode that run's plan: `joined`
        names its purpose. Only a run that ended after the press began is
        its own or the one it joined: a connect that failed with no run (a
        teardown in the burst hold's wait) writes no rounds and no radios,
        never an earlier run's."""
        run = self._last_run
        if run is not None and run.ended_at < started:
            run = None
        fields: dict = {}
        if run is not None and run.purpose != PRESS_RACE:
            fields["joined"] = run.purpose
        self.logs("auto_unlock_connect_failed", phone=phone,
                  attempts=run.rounds if run is not None else 0,
                  radios=list(run.radios) if run is not None else [],
                  seconds=round(self._loop.time() - started, 2), by=PRESS_RACE, **fields)

    @property
    def connect_press_sidecar_dev(self) -> bool:
        """Whether the development switch *Connect press without Sidecar* is
        on: True leaves the Sidecar out of the warm-up's connect."""
        return self._connect_press_race

    @callback
    def set_connect_press_sidecar_dev(self, exclude: bool, by: str = "dev") -> None:
        """Development only (owner, 2026-11-08, plan B DO-2; the overlay's
        *Connect press without Sidecar* switch): `exclude` races Home
        Assistant's radios for the connect press's warm-up with the Sidecar
        left out, three rounds (`PRESS_RACE`), then a record in the logs
        file. The unlock press's own connect is untouched (DO-22). Off, what
        every install does: the Sidecar's line first. Live: taken at the next
        connect press. A change is written (`connect_press_sidecar_changed`).
        Nothing in the published integration calls it."""
        was, self._connect_press_race = self._connect_press_race, bool(exclude)
        if self._connect_press_race != was:
            self.logs("connect_press_sidecar_changed", exclude=self._connect_press_race,
                      was=was, by=by)

    # ── The unlock press ──────────────────────────────────────────────────

    @callback
    def _auto_unlock_pressed(self, phone: str) -> bool:
        """The unlock press fired (`async_auto_unlock`, past its checks): the
        warm-up's 60 s no longer apply, the attempts' window counts from now,
        and E5 counts 60 s from now until an unlock happens (then from it,
        `_auto_unlock_result`). With no connect press before it, the flow
        starts here.

        Returns whether this press took over the connect press's work: the
        caller ends it (`_end_warm_up`) once its command has ended, so the
        link is one piece of work from the connect press to the unlock's
        confirm and nothing lets go between them.

        A later unlock press in the same flow (another phone's, the first
        refused by the lock) is kept until its frame goes out
        (`_auto_unlock_sent`); then E5 counts from it and the lock-back is
        that phone's (review R1, 2026-10-09: the owner's 60 s are "from auto
        unlock pressed"). A press stopped before its frame changes nothing."""
        if self._stopping:
            return False
        flow = self._auto_flow
        now = self._loop.time()
        if flow is not None and flow.unlock_at is not None:
            flow.pressed = (phone, now)
            return False
        if flow is None:
            flow = self._auto_flow = AutoUnlockFlow(phone, None)
            self.logs("auto_unlock_flow", state="started", phone=phone, by="unlock_press")
        else:
            self.logs("auto_unlock_flow", state="unlock_pressed", phone=phone,
                      seconds_after_connect=round(now - flow.connect_at, 2))
            if flow.timer is not None:
                flow.timer.cancel()
        flow.phone = phone
        flow.unlock_at = now
        flow.timer = self._loop.call_later(AUTO_UNLOCK_LOCK_BACK_S,
                                           self._auto_unlock_flow_due, flow, "lock_back")
        took_over, flow.warming = flow.warming, False
        return took_over

    async def _end_warm_up(self) -> None:
        """The unlock's attempts that took the connect press's work over have
        ended (`async_auto_unlock`'s `finally`): the warm-up ends with them.
        With a confirm still watching, that is the work left and its end runs
        the finish rule; without one, this end does."""
        await self._end_work(WARM_UP)

    # ── The attempts ──────────────────────────────────────────────────────

    async def _async_auto_unlock_attempts(self, phone: str, sidecar: str | None,
                                          still_wanted: Callable[[], bool] | None) -> tuple:
        """Auto Unlock's attempts (owner, 2026-10-13: "it has to happen
        first ... read first then try again"). Each attempt is
        `_async_auto_unlock_attempt` (below), a new command through the
        same checks. The loop decides from its one-word outcome:

        - `accepted` -- the ack accepted: the loop ends, and the caller waits
          for the confirm's verdict outside this work (the confirm is the
          work left, and its end runs the finish rule);
        - `refused`, `not_sent` -- try again, unless a stop applies;
        - `no_answer` -- read first (`_async_auto_unlock_read`): still locked
          -> try again; unlocked -> `unlocked`; no read -> stop;
        - anything else -- stop with that word.

        The stops (`_auto_unlock_stop`): the flow ended (the door opened),
        the window (`AUTO_UNLOCK_CONNECT_S` from the unlock press; owner,
        2026-10-13, P2 answer 4), the phone's switch off, teardown.

        **The pace** (owner, 2026-10-13, P2 answer 1: the Home Assistant
        auto-lock's spacing): before attempt n >= 2 the loop waits
        `AUTOLOCK_BACKOFF_S[n-2]` -- 5 s, then 10 s, then 20 s, about four
        tries in the minute. A wait that would end at or after the window's
        end is not begun and the attempt not made (`stop:window_ended`). The
        read first after no answer comes before the wait. Every stop applies
        again after the wait and before the attempt; the flow's end (the door
        opened, teardown) wakes the wait at once so the link is not kept
        through it. The attempts are one piece of work (`ATTEMPTS`) so
        nothing lets go between them, the wait included. Every attempt is
        written (`auto_unlock_attempt n, outcome, next`, and `wait` before a
        retry); the Logbook row comes from the one accepted ack, once.
        Returns `(word, attempt)`.
        """
        flow = self._auto_flow
        if flow is None or self._stopping:
            return "stop:stopping", None
        start = flow.unlock_at
        # The Radio line counts from these attempts' own start: a later
        # phone's press in the same flow keeps the first press's `unlock_at`
        # (`_auto_unlock_pressed`), which the window still counts from.
        begun = self._loop.time()
        flow.attempting = True
        n = 0
        outcome: str | None = None
        attempt = None
        end = "stop:stopping"
        self._begin_work(ATTEMPTS)
        try:
            while True:
                n += 1
                outcome, attempt = await self._async_auto_unlock_attempt(phone, sidecar, n)
                stop = self._auto_unlock_stop(flow, start, still_wanted)
                if outcome == "accepted":
                    nxt = "confirm"
                elif stop is not None:
                    nxt = stop
                elif outcome == "no_answer":
                    locked = await self._async_auto_unlock_read(phone, n)
                    if locked is True:
                        # The frame did not move the bolt: settled, so the
                        # next attempt is a new command, not "just sent".
                        self._settle_unanswered(attempt)
                    nxt = ("unlocked" if locked is False else "stop:read_failed"
                           if locked is None else
                           self._auto_unlock_stop(flow, start, still_wanted) or "retry")
                elif outcome in RETRY_AFTER:
                    nxt = "retry"
                else:
                    nxt = f"stop:{outcome}"
                fields = {}
                if nxt == "retry":
                    # The pace: the table is never run out inside the window
                    # (5 + 10 + 20 + 40 s > 60 s); past its end the last step
                    # repeats rather than a new constant being made up.
                    wait = AUTOLOCK_BACKOFF_S[min(n - 1, len(AUTOLOCK_BACKOFF_S) - 1)]
                    if self._loop.time() + wait - start >= AUTO_UNLOCK_CONNECT_S:
                        nxt = "stop:window_ended"
                    else:
                        fields["wait"] = wait
                self.logs("auto_unlock_attempt", phone=phone, n=n, outcome=outcome, next=nxt,
                          seconds=round(self._loop.time() - start, 2), **fields)
                if nxt == "confirm":
                    end = "accepted"
                    return "accepted", attempt
                if nxt != "retry":
                    end = nxt
                    return nxt, attempt
                await self._async_auto_unlock_wait(flow, wait)
                stop = self._auto_unlock_stop(flow, start, still_wanted)
                if stop is not None:
                    end = stop
                    return stop, attempt
        finally:
            self._auto_unlock_radio(end, outcome, attempt, begun)
            await self._end_work(ATTEMPTS)

    @callback
    def _auto_unlock_radio(self, end: str, outcome: str | None, attempt: Any,
                           start: float) -> None:
        """Auto Unlock's one Radio line, when its attempts end (rework #38),
        with the time from this unlock press (`start`, its attempts' own
        start). An accepted ack, or a read that found the bolt unlocked after
        an unanswered frame, is success, written at the ack and not after the
        confirm; teardown writes none; any other stop takes the last attempt's
        word (a skipped attempt writes none). The radio is the one its last
        frame was built on (`attempt.radio`)."""
        try:
            if attempt is None or end == "stop:stopping":
                return
            word = "accepted" if end in ("accepted", "unlocked") else outcome
            queued = attempt.queued
            self._note_command_radio(False, word, self._loop.time() - start,
                                     radio=attempt.radio,
                                     command_id=getattr(queued, "command_id", None))
        except Exception:  # noqa: BLE001 - a sensor line must never stop the attempts' end
            _LOGGER.debug("%s: Radio line not written", self.name, exc_info=True)

    async def _async_auto_unlock_wait(self, flow: AutoUnlockFlow, wait: float) -> None:
        """The pace between two attempts: `wait` seconds, or until the flow
        ends (the door opened, teardown), whichever is first. Not a bolt
        command: the loop's one command is `_async_auto_unlock_attempt`."""
        with suppress(TimeoutError):
            async with asyncio.timeout(wait):
                await flow.woken.wait()

    @callback
    def _auto_unlock_stop(self, flow: AutoUnlockFlow, start: float,
                          still_wanted: Callable[[], bool] | None) -> str | None:
        """Why the attempts must stop before another, or None."""
        if self._stopping:
            return "stop:stopping"
        if self._auto_flow is not flow:
            return "stop:flow_ended"
        if self._loop.time() - start >= AUTO_UNLOCK_CONNECT_S:
            return "stop:window_ended"
        if still_wanted is not None and not still_wanted():
            return "stop:switch_off"
        return None

    @callback
    def _auto_unlock_result(self, outcome: str) -> None:
        """The unlock press's result is known (`async_auto_unlock`, once, before
        the Paddock hears it). `unlocked` -- the unlock happened: E5 counts
        `AUTO_UNLOCK_LOCK_BACK_S` from now (owner, 2026-10-13, P2 answer 2:
        the person always gets 60 s to open the door); `unlocked_utc` stays the
        frame time of the attempt that left. Anything else leaves the
        press-armed E5 as the fallback -- a door that may be unlocked and never
        opened is still locked back -- and runs it now if it came due during
        the attempts (`lock_back_due`). A flow that ended meanwhile (the door
        opened) owes nothing."""
        flow = self._auto_flow
        if flow is None or not flow.attempting or self._stopping:
            return
        flow.attempting = False
        due, flow.lock_back_due = flow.lock_back_due, False
        if outcome != "unlocked":
            if due:
                self._auto_unlock_end(flow, "lock_back")
            return
        if flow.timer is not None:
            flow.timer.cancel()
        flow.timer = self._loop.call_later(AUTO_UNLOCK_LOCK_BACK_S,
                                           self._auto_unlock_flow_due, flow, "lock_back")
        self.logs("auto_unlock_flow", state="unlocked", phone=flow.phone,
                  seconds=round(AUTO_UNLOCK_LOCK_BACK_S, 2))

    async def _async_auto_unlock_read(self, phone: str, n: int) -> bool | None:
        """A frame left and no answer came: read the bolt before anything
        else (owner: "read first then try again"). Connects for the read if
        the link dropped. Returns the bolt as read, or None when no read
        answered -- which does not say "still locked"."""
        try:
            if not await self._async_connect_to_read("auto_unlock_attempt"):
                return None
            async with self._operation_lock:
                status = await self._async_read_status(trigger="auto_unlock_attempt")
        except READ_FAILURES as err:
            self.logs("auto_unlock_read_failed", phone=phone, attempt=n,
                      error=type(err).__name__)
            return None
        return status.locked

    @callback
    def _auto_unlock_sent(self) -> None:
        """The Auto Unlock's frame is out (`_async_motor`, the radio ours):
        marked for E5 (a read older than it cannot say the bolt is locked
        again), and E5 moved to a later unlock press whose frame this is
        (review R1, 2026-10-09)."""
        flow = self._auto_flow
        if self._stopping or flow is None or flow.unlock_at is None:
            return
        flow.unlocked_utc = datetime.now(timezone.utc)
        pressed, flow.pressed = flow.pressed, None
        if pressed is None:
            return
        flow.phone, flow.unlock_at = pressed
        if flow.timer is not None:
            flow.timer.cancel()
        flow.timer = self._loop.call_at(flow.unlock_at + AUTO_UNLOCK_LOCK_BACK_S,
                                        self._auto_unlock_flow_due, flow, "lock_back")
        self.logs("auto_unlock_flow", state="unlock_pressed_again", phone=flow.phone,
                  seconds=round(flow.unlock_at + AUTO_UNLOCK_LOCK_BACK_S - self._loop.time(), 2))

    # ── The door, and the ends ────────────────────────────────────────────

    @callback
    def _auto_unlock_door(self, is_open: bool) -> None:
        """The door moved (`link_door.py`). Before the unlock press it changes
        nothing (the warm-up runs on). After it, an opening ends the flow: the
        person is through, and no lock-back is owed. A close changes nothing
        of the flow's; the Home Assistant auto-lock is the door's own
        (`link_autolock.py`)."""
        flow = self._auto_flow
        if flow is None or flow.unlock_at is None or not is_open:
            return
        self._auto_unlock_end(flow, "door_opened")

    @callback
    def _auto_unlock_flow_due(self, flow: AutoUnlockFlow, reason: str) -> None:
        """The warm-up's 60 s with no unlock press (`no_press_60s`), or E5
        (`lock_back`: no door opening in 60 s after the unlock press), is
        due."""
        flow.timer = None
        if self._auto_flow is not flow or self._stopping:
            return
        if reason == "lock_back" and flow.attempting:
            # E5 never fires while the attempts run: it waits for their result
            # (`_auto_unlock_result`), which runs it or re-arms it.
            flow.lock_back_due = True
            self.logs("auto_unlock_flow", state="lock_back_waiting", phone=flow.phone)
            return
        self._auto_unlock_end(flow, reason)

    @callback
    def _auto_unlock_end(self, flow: AutoUnlockFlow, reason: str) -> None:
        """The flow ends, logged with a plain reason (`end: E5` on the
        lock-back, the one lettered end left). Its connect press's work, if
        still open, ends here: the manager's finish rule runs. E5 hands one
        lock to the auto-lock's spot (`link_lockback.py`)."""
        self._auto_flow = None
        if flow.timer is not None:
            flow.timer.cancel()
            flow.timer = None
        flow.woken.set()
        start = flow.connect_at if flow.connect_at is not None else flow.unlock_at
        fields = {"end": "E5"} if reason == "lock_back" else {}
        self.logs("auto_unlock_flow", state="ended", reason=reason, phone=flow.phone,
                  seconds=round(self._loop.time() - start, 2), **fields)
        if flow.warming:
            flow.warming = False
            self.hass.async_create_background_task(
                self._end_work(WARM_UP), f"lockly_gattspeed warm-up end {self.address}")
        if reason == "lock_back":
            self._lock_back(flow.phone, flow.unlocked_utc)

    async def async_auto_unlock(self, phone: str, sidecar: str | None = None, *,
                                on_result: Callable[[str], None] | None = None,
                                still_wanted: Callable[[], bool] | None = None) -> None:
        """Auto Unlock (owner, 2026-10-03; attempts 2026-10-13): unlock for a
        phone stepping in whose signal climbed at the door's Sidecar.

        **One unlock per connect press, and it has to happen** (owner,
        2026-10-13: "it has to happen first"; Step C, 2026-11-16: one per
        connect press). This method counts nothing: the Paddock's presses
        hear the result through `on_result` and use the phone's pass when it
        says `unlocked` or `stop:not_locked`. An attempt that sent nothing
        or was refused has not happened and is tried again inside the flow's
        window; a frame out with no answer is read first and tried again only
        if the bolt is still locked. The attempts are `link_hold.py`'s
        (`_async_auto_unlock_attempts`); each one is a new command through
        `_async_auto_unlock_attempt` below, never a frame re-sent. A user's or
        an automation's unlock tries again inside its press, by `link_retry.py`
        (Step RT).

        Sent only with the door contact shut and the bolt known locked,
        checked before each attempt, once (owner: not checked again inside
        the command). It goes once the radio is ours:

        - **its connect press holding the link** -- at once, over it;
        - **that connect still running** -- after it, over the link it brings
          up (one connect at a time, `_connect_lock`);
        - **no link** (its connect failed, or no connect press) -- a connect
          of its own through the door's Sidecar (`sidecar`, where the lock's
          own radio is not a Sidecar).

        While it waits, a Sidecar attempt the lock does not answer -- it is
        not advertising -- is not tried again: the board is told to cancel,
        and Home Assistant's radios take the connect. The Sidecar is needed
        hearing the phones (owner).

        **Admitted first** (release cut, Step G): `sidecar` must name an
        online Sidecar that serves this lock and has said, on its current
        connection, that it is a lock board on firmware new enough
        (`auto_unlock_guard.auto_unlock_reason`, one read of memory, no board
        call). Refused, the press is written as `auto_unlock_skipped` and
        nothing else happens: no flow, no frame. The door and bolt checks
        follow as before. The guard is here and in the connect press only --
        never inside the command, its confirm, or a lock-back.

        `on_result` is told once how it ended: `unlocked`, or `stop:<why>`
        (the Paddock spends the board's arm on `unlocked` only).
        `still_wanted` is asked before a retry: the phone's Auto Unlock switch
        turned off stops the attempts.
        """
        outcome = "stop:stopping"
        try:
            if self._stopping:
                return
            reason = auto_unlock_reason(self.hass, self.address, sidecar)
            if reason is None:
                sidecar = canonical_source(sidecar)
                reason = self._auto_unlock_skip_reason()
            if reason is not None:
                self.logs("auto_unlock_skipped", phone=phone, reason=reason, action="unlock")
                outcome = f"stop:{reason}"
                return
            self.logs("auto_unlock_firing", phone=phone, connected=self.connected)
            # The flow: E5 counts from here (plan § 4), and the connect press's
            # work, if this press takes it over, ends with the attempts.
            warm_up = self._auto_unlock_pressed(phone)
            self._auto_unlock_running = True
            try:
                outcome, attempt = await self._async_auto_unlock_attempts(phone, sidecar,
                                                                          still_wanted)
            finally:
                self._auto_unlock_running = False
                if warm_up:
                    await self._end_warm_up()
            if outcome == "accepted":
                # Outside the flow's work: the confirm is the work left, and
                # its end runs the finish rule (policy § 3).
                outcome = await self._async_auto_unlock_confirmed(attempt)
            if outcome != "unlocked":
                self.logs("auto_unlock_failed", phone=phone, reason=outcome,
                          note="no unlock happened; the board's arm is not spent")
        finally:
            # The flow hears the result first: an unlock that happened re-arms
            # E5 from now; otherwise an E5 that came due meanwhile runs.
            self._auto_unlock_result(outcome)
            if on_result is not None:
                try:
                    on_result(outcome)
                except Exception:  # noqa: BLE001 - the Paddock's bookkeeping never fails the flow
                    _LOGGER.debug("%s: Auto Unlock result callback failed", self.name,
                                  exc_info=True)

    async def _async_auto_unlock_attempt(self, phone: str, sidecar: str | None,
                                         n: int) -> tuple[str, MotorAttempt]:
        """One Auto Unlock attempt: a new command through the same checks as
        the first press (the Sidecar's admission, the door and bolt checks),
        then one `_async_motor`. The only place an Auto Unlock frame is
        built; `link_hold.py` loops over it and never over the motor. Returns
        one word for the loop, and the attempt:

        - `accepted` -- the ack accepted; the confirm's verdict is still to
          come (`_async_auto_unlock_confirmed`, after the loop);
        - `refused` -- the lock answered no (`F3`, welcome mode, not accepted);
        - `not_sent` -- nothing left: no radio within its life, `NotSent`, a
          connect or write that failed before `on_written`;
        - `no_answer` -- the frame left and no readable ack came back;
        - `credential` -- an `FA` or `FF` on the motor: the attempts end (an `F3`
          is `refused`, tried again); the sign-in opens only at the third `FF` in
          an hour;
        - `skipped:<why>` -- someone else's command is in the line, or a
          check failed before the frame;
        - `failed` -- any other failure before the frame left.
        """
        attempt = MotorAttempt()
        attempt.loop = True     # the loop writes the Radio sensor's one line (`link_hold.py`)
        if n > 1:
            reason = auto_unlock_reason(self.hass, self.address, sidecar)
            if reason is None:
                reason = self._auto_unlock_skip_reason(retry=True)
            if reason is not None:
                self.logs("auto_unlock_skipped", phone=phone, reason=reason, action="unlock",
                          attempt=n)
                return f"skipped:{reason}", attempt
        self._unlock_waiting = not self.connected
        self._unlock_sidecar = sidecar
        try:
            await self._async_motor(lock=False, auto_unlock=True,
                                    pressed_by=self.person_or_phone(phone),
                                    command={"user": phone, "method": AUTO_UNLOCK},
                                    attempt=attempt)
        except CredentialError:
            return "credential", attempt
        except CommandRejected:
            return "refused", attempt
        except NotConnected:
            return "not_sent", attempt
        except LocklyError:
            if not attempt.sent:
                return "failed", attempt
            return ("no_answer" if attempt.ended in NO_ANSWER
                    else "refused"), attempt
        except Exception as err:  # noqa: BLE001 - a background task must not raise
            self.logs("auto_unlock_error", phone=phone, error=type(err).__name__,
                      detail=str(err), attempt=n)
            return "failed", attempt
        finally:
            self._unlock_waiting = False
            self._unlock_sidecar = None
        if attempt.skipped:
            return f"skipped:{attempt.skipped}", attempt
        return "accepted", attempt

    async def _async_auto_unlock_confirmed(self, attempt: MotorAttempt) -> str:
        """The ack accepted: wait for the confirm's verdict (the lock's own
        record, `_async_confirm_loop`). The press's pass is used only by an unlock
        that happened, so only a read showing the bolt unlocked after our frame
        says `unlocked`; an accepted ack alone does not
        (`accepted_unconfirmed`, `accepted_locked`, `accepted_superseded`)."""
        task = self._confirm_task
        if task is not None and not task.done():
            with suppress(Exception):
                await asyncio.shield(task)
        if self._stopping:
            return "accepted_unconfirmed"
        if attempt.seq != self._command_seq:
            return "accepted_superseded"
        if self._confirmed_seq != attempt.seq:
            return "accepted_unconfirmed"
        return "unlocked" if self.status is not None and self.status.locked is False \
            else "accepted_locked"

    def _auto_unlock_skip_reason(self, *, retry: bool = False) -> str | None:
        """Why Auto Unlock must not send, or None if it may. `retry`: one of
        its own attempts asking again, so the flow running is not a reason.

        The bolt's last read can trail our own last command: after an
        accepted unlock it says locked until the confirm lands, and after a
        command with no ack it says whatever it said before. Another phone's
        Auto Unlock in that gap is an unlock after an unknown outcome (review
        2026-10-03 #1), so a command still running, being confirmed, or not
        known to have landed stops it too. One check, before anything. The
        auto-lock waiting in spot 2, its frame not built, is not a command in
        progress here (owner, 2026-10-08 evening): an unlock sent ends it."""
        if self._auto_unlock_running and not retry:
            return "in_progress"
        if self._motor_pending - self._autolock_unsent() or self._confirming:
            return "command_in_progress"
        if self.unconfirmed and (
                self._bolt_read_utc is None or self._last_command_at is None
                or self._bolt_read_utc < self._last_command_at[1]):
            return "last_command_unknown"
        if not self._door_contact:
            return "no_door_contact"
        if self.door_open is not False:
            return "door_not_closed"
        if self.assumed_locked is False:
            return "not_locked"
        locked = self.locked_now
        if locked is None:
            return "bolt_unknown"
        if not locked:
            return "not_locked"
        return None
