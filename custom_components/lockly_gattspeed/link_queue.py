"""The command line: a command waits for the connection (owner, 2026-10-08).

Until 2026-10-08 a lock or unlock pressed while GATTspeed was connecting was
refused at once under a hold, and on demand it took its own place behind the
connect lock -- so two presses 7 s apart during a slow connect (7:42 AM that
day) both went out, the second onto a bolt the first had already locked. The
owner's design, for every lock, Apple Home or not (2026-10-08 evening,
`plans/radio-fallback-and-queue.md` § 00):

* **Two spots.** Spot 1 holds one command, a person's or an automation's.
  Spot 2 belongs to the Home Assistant auto-lock alone: it waits behind spot
  1 and never replaces anything there.
* **Priority in spot 1: automation < user press < newer user press.** A
  person's press replaces whatever waits; a newer automation replaces an
  older one; an automation never replaces a person's press -- it ends at
  once, nothing sent (`command_refused`). Who is a person is
  `command_log.rank_of`.
* **A command lives `COMMAND_LIFE_S` (60 s) from its own issue**, never
  inheriting the life of the one it replaced. A connect that fails within it
  is followed by another; a link that drops before the frame -- at the radio,
  or in the status or nonce read the frame needs -- sends it back to waiting,
  with no count limit. When the life runs out it ends unsent
  (`command_expired`, `CommandExpired`).
* **The auto-lock's spot ends when a command ahead of it goes:** an unlock at
  its frame (`unlock_sent`), a lock once the lock accepted it
  (`lock_sent_ahead`, one frame for both; owner, 2026-10-09). A lock refused
  or unanswered leaves the spot standing.
* **The connect it waits on goes round the radio line** (`link_radio_line.py`)
  until the command's life runs out. A command joins the connect already under
  way, whoever started it and whatever radio it is going through (§ 00.2 gap
  9), and marks it as waited on (`command_waiting`), which lets a late link be
  used for it.

**Only a command whose frame has not been built may wait, move or be
replaced.** A command gives up its spot right before `frames.build`; from
`motor_sent` on, the motor's own rules apply unchanged -- one frame per call,
and a press tried again is a new command through this line (`link_retry.py`,
Step RT). Nothing here can send a frame. The same command just sent -- a frame in the same
direction, whoever sent it, whose confirm or confirm fallback is still
running -- is skipped by the motor (`command_skipped reason: just_sent`); a
frame the lock answered with a no is settled, and does not count.

It is one part of `LocklyLink`, which takes it in as a base class; the motor
(`_async_motor`, `_async_motor_once`) is in `link_motor.py` and calls into this.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any, NoReturn

from bleak_retry_connector import BLEAK_RETRY_EXCEPTIONS

from .const import COMMAND_CONNECT_GAP_S, COMMAND_LIFE_S
from .link_attempt import UNLOCKING
from .link_errors import (
    CONNECT_FAILURES,
    CommandExpired,
    CommandReplaced,
    NotConnected,
    SpotLeft,
    UnsupportedModel,
)
from .proto import Capabilities

# What a read before the frame raises when the link went down under it: our
# own "not connected" (`_exchange`, `LinkDroppedInFlight`, the nonce read's
# `NotSent`), or bleak's own from a write. Sent back to waiting only with the
# link down as well.
_DROPS = (NotConnected, *BLEAK_RETRY_EXCEPTIONS)


_HOLD_UNSETTLED = frozenset({"confirm", "read_failed", "stopping", "error"})
"""How an unlock loop can end with a frame of its own not yet settled
(`_press_hold_end`): accepted (its confirm is to come), a no-answer whose read
failed, teardown, or an exception. Any other end follows a no or a read that
found the bolt did not move."""


class QueuedCommand:
    """A command in one of the command line's two spots."""

    __slots__ = ("command_id", "action", "rank", "spot", "issued", "expires",
                 "replaced_by", "left", "own_task", "run", "retry_at", "link_place")

    def __init__(self, command_id: str, action: str, rank: str, spot: int,
                 issued: float, life_from: float | None = None) -> None:
        self.command_id = command_id
        self.action = action
        self.rank = rank
        """`user` or `automation` (`command_log.rank_of`)."""
        self.spot = spot
        """1 for a person's or an automation's command, 2 for the auto-lock."""
        self.issued = issued
        """Loop time the command was issued (`_async_motor`'s entry): its
        own, never the one it replaced (owner, 2026-10-08 evening)."""
        self.expires = (issued if life_from is None else life_from) + COMMAND_LIFE_S
        """When it ends unsent. For the auto-lock: when this round ends. An
        unlock attempt after the first counts from the press's start
        (`life_from`, RT-31), so no attempt waits past the press's life."""
        self.replaced_by: str | None = None
        self.left: str | None = None
        """Why spot 2 was ended under it (`autolock_left`'s reason)."""
        self.own_task: asyncio.Task | None = None
        """The connect this command started or joined, if any."""
        self.run: Any = None
        """The connect run this command last waited on, whoever started it
        (the hold's reconnect, a read's, its own)."""
        self.retry_at: float | None = None
        """After a connect it waited on failed: when it may start the next."""
        self.link_place: Any = None
        """Where the last link it saw up stood in its radio line
        (`link_radio_line.LinePlace`). If that link drops before the frame,
        the next connect carries on from the radio after it (owner,
        2026-10-09, § 12.3); taken by that connect, and gone with the
        command."""


class QueueMixin:
    """The command line's two spots, waiting for the link, and replacement.

    **It never sends a frame.** It writes `_queued` (spot 1),
    `_autolock_waiting` (spot 2), `_command_connect_task`, and the press's
    `transition`, `_press_shown`, `_press_group_sent`, `_press_pending` and `_press_holds`;
    it reads `connected`, `_connect_run`, `_link_changed`, `_operation_lock`,
    `_motor_pending`, `_stopping`, `caps`,
    `_last_sent`, `_command_seq` and the confirms' tasks.

    Host methods it calls: `_async_connect`, `_begin_work` and `_end_work`
    (the manager's, `link_manager.py`),
    `_link_changed_now`, `_async_read_status`, `_async_fresh_nonce`,
    `_async_nonce_at_connect` and `_fire`. The auto-lock's spot (`_end_spot_two` ends its waiting round) is
    `link_autolock.py`'s.
    """

    def _init_queue(self) -> None:
        """The state this part owns (one call in `LocklyLink.__init__`)."""
        self._press_shown: str | None = None
        """The Locking…/Unlocking… a press put up, while the commands that
        overlap it are out; cleared by the last of them to leave if none of
        them sent a frame (review 2026-10-01 #3)."""
        self._press_group_sent = False
        """Whether any command of the current overlapping press group wrote a
        frame."""
        self._press_pending = 0
        """Spot 1's commands between their entry and their end: the press
        group. The auto-lock is not one of them -- waiting in spot 2 it must
        not keep a press that ran out showing Unlocking…"""

    def _take_queue_place(self, command_id: str, lock: bool, *, rank: str,
                          issued: float, autolock: bool = False,
                          life_from: float | None = None) -> QueuedCommand | None:
        """A command enters its spot, by the priority rule. Returns None when
        it is refused: an automation's command meeting a person's press in
        spot 1 (nothing is sent for it)."""
        action = "lock" if lock else "unlock"
        now = self._loop.time()
        spot = 2 if autolock else 1
        q = QueuedCommand(command_id, action, rank, spot, issued, life_from)
        old: QueuedCommand | None = self._autolock_waiting if autolock else self._queued
        if old is not None and spot == 1 and rank != "user" and old.rank == "user":
            # A person's press waits: an automation never takes its spot
            # (owner, 2026-10-08 evening). Ended at once, quietly.
            self.logs("command_refused", command_id=command_id, action=action, rank=rank,
                      reason="user_press_waiting", waiting=old.command_id)
            return None
        if old is not None:
            old.replaced_by = command_id
            # The newer command takes the line where the old one left it: the
            # radio whose link dropped has had its turn, whoever waits now.
            q.link_place = old.link_place
            self.logs("command_replaced", command_id=old.command_id, replaced_by=command_id,
                      waited_s=round(now - old.issued, 2), action=old.action,
                      new_action=action, rank=old.rank, new_rank=rank)
        if autolock:
            self._autolock_waiting = q
        else:
            self._queued = q
        if old is not None:
            self._link_changed_now()
        waiting_behind = autolock and self._queued is not None
        if (not self.connected or self._operation_lock.locked() or old is not None
                or waiting_behind):
            self.logs("command_queued", command_id=command_id, action=action,
                      waiting_for=("spot_1" if waiting_behind
                                   else "connect" if not self.connected else "radio"),
                      rank=rank, spot=spot, expires_s=round(q.expires - now, 2))
        return q

    def _leave_queue(self, q: QueuedCommand | None) -> None:
        """Give up the spot: right before the frame is built, or on the way out.
        Spot 1 emptying wakes the auto-lock waiting behind it."""
        if q is None:
            return
        if self._queued is q:
            self._queued = None
            if self._autolock_waiting is not None:
                self._link_changed_now()
        elif self._autolock_waiting is q:
            self._autolock_waiting = None

    def _end_spot_two(self, reason: str) -> QueuedCommand | None:
        """End the auto-lock's round waiting in spot 2, its frame not built:
        it leaves with nothing sent (`SpotLeft`). Returns it, or None. The
        spot itself, and `autolock_left`, are `link_autolock.py`'s."""
        q = self._autolock_waiting
        if q is None:
            return None
        self._autolock_waiting = None
        q.left = reason
        self._link_changed_now()
        return q

    def _expire(self, q: QueuedCommand, waiting_for: str) -> NoReturn:
        """The command's life ran out with nothing sent (owner, 2026-10-08
        evening): written down, and the caller told."""
        run = q.run
        self.logs("command_expired", command_id=q.command_id, action=q.action,
                  rank=q.rank, spot=q.spot, waiting_for=waiting_for,
                  waited_s=round(self._loop.time() - q.issued, 2),
                  connect_id=getattr(run, "connect_id", None),
                  tries=len(run.tries) if run is not None else 0)
        if waiting_for == "connect":
            # Kept beside it because the watchers read it: the command could
            # not reach the lock.
            self.logs("motor_connect_failed", error="CommandExpired",
                      detail="no link within the command's life", command_id=q.command_id,
                      note="nothing was sent; its life ran out")
        raise CommandExpired(
            f"{self.name} could not be reached within {COMMAND_LIFE_S:g} s -- "
            "nothing was sent")

    def _check_spot(self, q: QueuedCommand) -> None:
        if q.replaced_by is not None:
            raise CommandReplaced(q.replaced_by)
        if q.left is not None:
            raise SpotLeft(q.left)

    @asynccontextmanager
    async def _async_command_turn(
            self, q: QueuedCommand,
            prepare: Callable[[], Awaitable[Any]]) -> AsyncIterator[Any]:
        """Wait for the link and for the radio; yield holding the operation
        lock with the link up. Raises `CommandReplaced` when another command
        took the spot, `SpotLeft` when the auto-lock's spot was ended,
        `CommandExpired` when the life ran out (nothing was sent in any).

        `prepare` is the reads the frame needs first -- the status read that
        names the model, the older commands' nonce -- run holding the radio,
        and what it returns is what this yields. Reads only, so safe to run
        again: a link that drops in them sends the command back to waiting
        like a drop at the radio (§ 00.3 gap 10; step 1 review, finding 1).
        A read that fails with the link still up ends the command, as
        before."""
        prepared: Any = None
        while True:
            await self._async_wait_for_link(q)
            waiting_for = "radio"
            try:
                async with asyncio.timeout(max(0.0, q.expires - self._loop.time())):
                    await self._operation_lock.acquire()
            except TimeoutError:
                self._check_spot(q)
                self._expire(q, waiting_for)
            try:
                self._check_spot(q)
            except BaseException:
                self._operation_lock.release()
                raise
            if q.spot == 2 and self._queued is not None:
                # A command took spot 1 while the auto-lock waited for the
                # radio: it goes first.
                self._operation_lock.release()
                continue
            if self.connected:
                q.link_place = self._link_place
                try:
                    prepared = await prepare()
                except BaseException as err:
                    self._operation_lock.release()
                    if self.connected or not isinstance(err, _DROPS):
                        raise
                    # The link dropped in a read the frame needed, before
                    # anything was built: back to waiting, within its life.
                    self.logs("command_queued", command_id=q.command_id, action=q.action,
                              waiting_for="connect", again=True, after="dropped_in_read",
                              error=type(err).__name__, rank=q.rank, spot=q.spot,
                              expires_s=round(q.expires - self._loop.time(), 2))
                    continue
                if (q.spot == 2 and self._queued is not None
                        and not (isinstance(prepared, tuple) and prepared
                                 and prepared[-1] is not None)):
                    # A press took spot 1 while the auto-lock was in its reads:
                    # it still goes first. The reads are reads only, and run
                    # again on the next turn (safety review, finding 2). A
                    # round whose reads found a skip ends with it now, nothing
                    # sent, rather than writing it twice (review of the fixes,
                    # finding 5).
                    self._operation_lock.release()
                    continue
                break
            # The link dropped while this command waited behind a read or
            # another command: back to waiting, within its life, with no
            # count limit (owner, 2026-10-08 evening).
            self._operation_lock.release()
            self.logs("command_queued", command_id=q.command_id, action=q.action,
                      waiting_for="connect", again=True, after="dropped",
                      rank=q.rank, spot=q.spot,
                      expires_s=round(q.expires - self._loop.time(), 2))
        skip = isinstance(prepared, tuple) and prepared and prepared[-1] is not None
        if not skip and self._loop.time() >= q.expires:
            # The reads the frame needed ran past its life: it ends unsent,
            # like any other (code review 2026-10-09, finding 2). A round
            # whose reads found a skip sends nothing either way and ends
            # with its skip.
            self._operation_lock.release()
            self._check_spot(q)
            self._expire(q, "reads")
        # Nothing between here and the frame awaits: the link checked above,
        # or by the last read's reply, is the link the frame is written to.
        try:
            yield prepared
        finally:
            self._operation_lock.release()

    async def _async_wait_for_link(self, q: QueuedCommand) -> None:
        """Wait until the link is up, joining the connect in progress or
        starting one, until the command's life runs out. The auto-lock waits
        while spot 1 is taken, and starts no connect of its own then."""
        while True:
            self._check_spot(q)
            if self.connected:
                # The link this command waits to use (behind spot 1, too).
                q.link_place = self._link_place
            now = self._loop.time()
            remaining = q.expires - now
            changed = self._link_changed
            timeout: float | None = None
            if q.spot == 2 and self._queued is not None:
                if remaining <= 0:
                    self._expire(q, "spot_1")
            elif self.connected:
                return
            elif self._stopping:
                raise NotConnected(f"{self.name} is stopping; nothing was sent")
            elif remaining <= 0:
                self._expire(q, "connect")
            else:
                timeout = self._connect_step(q, now)
                if timeout == 0:
                    continue
            wait = remaining if timeout is None else min(timeout, remaining)
            try:
                async with asyncio.timeout(max(0.0, wait)):
                    await changed.wait()
            except TimeoutError:
                pass

    def _connect_step(self, q: QueuedCommand, now: float) -> float | None:
        """Join the connect under way, or start one: what the command waits
        for next, as a timeout (None: until something changes; 0: look
        again now)."""
        run = self._connect_run
        if run is not None:
            if q.run is not run:
                q.run = run
                if run.for_command != q.command_id:
                    self.logs("connect_joined", connect_id=run.connect_id,
                              joiner=q.command_id, purpose=run.purpose)
            run.command_waiting.set()
            return None
        task = q.own_task
        if task is not None and task.done():
            err = (NotConnected(f"{self.name}: the connect was cancelled")
                   if task.cancelled() else task.result())
            if err is not None:
                # It failed with life left: the next connect, after a pause
                # (`COMMAND_CONNECT_GAP_S`, a guard on the loop).
                if q.retry_at is None:
                    q.retry_at = now + COMMAND_CONNECT_GAP_S
                if now < q.retry_at and self._late_parked is None:
                    # No pause when a late link is kept for the next run.
                    return q.retry_at - now
                self.logs("command_queued", command_id=q.command_id, action=q.action,
                          waiting_for="connect", again=True, after="connect_failed",
                          error=type(err).__name__, rank=q.rank, spot=q.spot,
                          expires_s=round(q.expires - now, 2))
            # Failed, or connected and the link has dropped since: another.
            q.retry_at = None
            task = None
        if task is None:
            running = self._command_connect_task
            if running is not None and not running.done():
                task = running
            else:
                task = self._command_connect_task = \
                    self.hass.async_create_background_task(
                        self._async_command_connect(),
                        f"lockly_gattspeed command connect {self.address}")
                # Its end wakes the waiters, whatever it ends with.
                task.add_done_callback(lambda _t: self._link_changed_now())
            q.own_task = task
        if task.done():
            return 0
        return None

    async def _async_command_connect(self) -> BaseException | None:
        """A connect for a waiting command, owned by the link so a replaced
        command leaving does not take it with it. Returns the failure, if
        any; the command reads it. Work of its own to the manager: its end
        runs the finish rule only when no command is left to use the link.

        An older-command lock reads status here, once the link is up (policy
        § 4 *Latency* 1, owner 2026-10-13): the command finds its nonce
        ready. That read never fails the connect."""
        error: BaseException | None = None
        self._begin_work("connect")
        try:
            await self._async_connect(purpose="command")
        except CONNECT_FAILURES as err:
            error = err
        except Exception as err:  # noqa: BLE001 - the command reads it and waits on
            error = err
        else:
            await self._async_nonce_at_connect("command_nonce")
        finally:
            await self._end_work("connect")
        return error

    # ── Right before the frame ─────────────────────────────────────────────

    async def _async_reads_before_frame(
            self, recheck: Callable[[], str | None] | None,
    ) -> tuple[Capabilities, bytes | None, str | None]:
        """What a motor frame needs read first, holding the radio: the model,
        the older commands' nonce, and the auto-lock's rechecks. Returns
        `(caps, nonce, skip)`; `skip` is the auto-lock's reason not to send.

        **Reads only, never a frame of the motor's**, so the command line may
        run it again after a link that drops in it (`_async_command_turn`'s
        `prepare`, step 1 review finding 1): nothing is built here.

        A refusal of this connection's own status read at connect
        (`_refused_at_connect`) ends the command here, nothing sent: the read
        already counted it and asked for reauth, so reading again would only
        do both twice (owner, 2026-10-18)."""
        refused, self._refused_at_connect = self._refused_at_connect, None
        if refused is not None:
            raise type(refused)(str(refused)) from refused
        if self.caps is None:
            # Learn the model before building a motor frame. Which
            # opcode moves this bolt is a per-model fact and the one
            # thing BOOTSTRAP will not answer.
            await self._async_read_status()
        caps = self.caps
        if caps is None:  # pragma: no cover - the read above raises first
            raise UnsupportedModel("lock model is unknown")

        # A command that is only wanted conditionally -- the auto-lock --
        # asks again here, after the wait for the radio and before any
        # frame exists. Nothing has been sent, so skipping is not a retry
        # and not a refusal; it is the command no longer being needed.
        skip = recheck() if recheck is not None else None
        if skip is not None:
            self.logs("autolock_skipped", reason=skip)
            return caps, None, skip

        nonce = await self._async_fresh_nonce(caps) if caps.needs_nonce else None
        if nonce is not None and recheck is not None:
            # The nonce read is an await of up to a few seconds, and the
            # door can reopen, the contact go quiet, or the read itself
            # find the bolt already locked during it. Ask once more, with
            # nothing sent yet (review 2026-09-27, finding 1: without this
            # the auto-lock could throw the bolt into an open door).
            skip = recheck()
            if skip is not None:
                self.logs("autolock_skipped", reason=skip, after="nonce_read")
                return caps, nonce, skip
        return caps, nonce, None

    def _just_sent(self) -> tuple[int, bool, str | None, float] | None:
        """The newest frame sent, while it is not settled: no newer frame
        since, and its confirm or its confirm fallback still running. None
        otherwise: "just sent" lasts until that command's confirm or confirm
        fallback ends, whoever sent it.

        Worked out from the running tasks rather than kept as a flag, so a
        path that ends a confirm without clearing one cannot leave a door
        command skipped for good."""
        sent = self._last_sent
        if sent is None or sent[0] != self._command_seq:
            return None
        if self._confirming and self._last_confirm_seq == sent[0]:
            return sent
        task = self._confirm_fallback_task
        if task is not None and not task.done() and self._confirm_fallback_seq == sent[0]:
            return sent
        return None

    # ── Locking…/Unlocking… from the press ─────────────────────────────────

    def _press_issued(self, lock: bool, pressed: str, rank: str, command_id: str) -> None:
        """A person's or an automation's command is issued (`_async_motor`,
        never the auto-lock): show its direction while it waits.

        Every install (owner, 2026-10-08 evening; development installs only
        since 2026-10-01): Locking…/Unlocking… from the press, so a connect
        that waits on the lock -- 19 s at 2:09 AM, the home hub holding it --
        does not look like a lost command. A command that replaces a waiting
        one shows its own direction; one the priority will refuse (an
        automation behind a person's press) changes nothing -- also when
        nothing is shown, the press having waited with the link up (step 1
        review, finding 2). The auto-lock shows it from its frame only, never
        through a wait."""
        if self._press_pending == 0:
            self._press_shown, self._press_group_sent = None, False
        waiting = self._queued
        # The priority will refuse it: an automation (or Auto Unlock) behind
        # a person's press (`_take_queue_place`).
        refused = waiting is not None and waiting.rank == "user" and rank != "user"
        # A held unlock's gap (`_press_hold_show`): a loop holds the card and no
        # attempt is in flight, so nothing waits and the card shows the held
        # Unlocking…; a newer press shows its own direction.
        gap = self._press_holds > 0 and self._motor_pending == 0
        if not self.connected and not refused and (
                self.transition is None or gap
                or (waiting is not None and self.transition == self._press_shown)):
            if self.transition != pressed:
                self.transition = self._press_shown = pressed
                self.logs("transition_at_press", action="lock" if lock else "unlock",
                          command_id=command_id)
                self._fire()
        self._press_pending += 1

    def _press_ended(self, sent: bool, outcome: str, command_id: str) -> None:
        """The command `_press_issued` counted has ended, sent or not."""
        self._press_pending -= 1
        self._press_group_sent |= sent
        if (self._press_pending == 0 and self._press_shown is not None
                and not self._press_group_sent and self.transition == self._press_shown):
            # Nothing went out, from this press or any that overlapped it (a
            # double tap, review 2026-10-01 #3): whichever leaves last takes
            # the press's Locking… back -- refused, expired or not sent -- and
            # the card shows what it showed before.
            self.transition = None
            self.logs("transition_at_press_cleared", outcome=outcome, command_id=command_id)
            self._fire()
        if self._press_pending == 0:
            self._press_shown, self._press_group_sent = None, False

    # ── Unlocking… held while an unlock tries again (RT-39, owner 2026-10-27) ──

    def _press_hold_begin(self) -> None:
        """An unlock's attempts begin (`link_retry.py`): the loop holds one
        count of `_press_pending` for its whole run, so one attempt's
        `_press_ended` -- which takes a press's Unlocking… back when nothing
        went out -- never clears the card between attempts. Released by
        `_press_hold_end`, on every path. While it runs, the attempts' own
        clears of the card and a read finding the bolt still locked leave it
        alone (`MotorAttempt.held`, `_press_holds`)."""
        self._press_pending += 1
        self._press_holds += 1

    def _press_hold_show(self, command_id: str | None) -> None:
        """A gap before the next attempt: the card shows Unlocking…. An
        attempt that sent nothing left it as the press showed it; one that
        sent a frame the lock refused, and a status read, cleared it. Shown
        again only where the card shows nothing; a newer press's own
        direction stands."""
        if self.transition is None:
            self.transition = self._press_shown = UNLOCKING
            self.logs("transition_at_press", action="unlock", command_id=command_id)
            self._fire()

    def _press_hold_end(self, outcome: str, command_id: str | None) -> None:
        """The unlock's attempts have ended, with success or not: release the
        loop's count. Whoever leaves last takes the press's Unlocking… back
        (as `_press_ended` does), the frames of the attempts notwithstanding
        -- the loop held it for the gaps, so it is the loop's to take back,
        whether the press or the motor put it up. An accepted ack, or a read
        finding the bolt unlocked, has already cleared it; then nothing is
        written.

        The loop's frames do not mark the press group as sent while it runs
        (`_async_motor` passes `sent and not held`): they are the loop's, and
        by the time it stops each was answered no or read as not moved. So a
        newer press still pending when the loop stops is the group's last
        word, and its own end takes the card back when it sent nothing
        (found in review: the card stayed on Unlocking… or Locking… with
        nothing pending). Only a frame that is still unsettled -- an accepted
        ack whose confirm is to come, a no-answer whose read failed, an
        exception, teardown -- is handed on as sent, and left to its confirm
        or read as before."""
        self._press_holds -= 1
        self._press_pending -= 1
        if self._press_pending > 0 and outcome in _HOLD_UNSETTLED:
            self._press_group_sent = True
        if (self._press_pending == 0 and self.transition is not None
                and self.transition in (self._press_shown, UNLOCKING)):
            self.transition = None
            self.logs("transition_at_press_cleared", outcome=outcome, command_id=command_id)
            self._fire()
        if self._press_pending == 0:
            self._press_shown, self._press_group_sent = None, False
