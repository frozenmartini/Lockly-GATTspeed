"""The Home Assistant auto-lock: a lock command after the door closes, kept
in its own spot until the bolt is known locked.

This is the auto-lock that is ours, set in Options: a delay after the door
contact reports shut, then a lock command. It is not the lock's own timer,
the hardware auto-lock, which we only observe (`link_relock.py`). It is one part of
`LocklyLink`, which takes it in as a base class; the connection object is in
`link.py`, the motor in `link_motor.py`, the command line it waits in is `link_queue.py`.

**The second spot (owner, 2026-10-08 evening, `plans/radio-fallback-and-queue.md`
§ 00.2 gap 8, § 11.3).** Once its delay has run the auto-lock takes the command
line's second spot and **never goes away by itself**. It leaves only when
(`autolock_left reason`):

* `read_locked` -- a read at most `AUTOLOCK_READ_FRESH_S` old says locked;
* `door_opened` -- the door opens again;
* `contact_unavailable` -- the door contact goes unavailable (while Core is
  stopping the saved copy is kept, for the next start to judge);
* `unlock_sent` -- an unlock is sent, anyone's (Auto Unlock's included); one
  sent during the delay cancels the armed auto-lock instead
  (`autolock_cancelled reason: unlock_sent`, owner 2026-10-09: every unlock
  ends the auto-lock, as a keypad unlock does);
* `unlocked_elsewhere` -- an unlock we did not send (a keypad, a key, the
  app, Apple Home) was made after the spot was taken: a `0x94` record of it,
  stamped since then, not our own command's (owner, 2026-10-09: "They are
  no different than user press"). One made during the delay, before
  the spot is taken, cancels the armed auto-lock instead (`autolock_cancelled
  reason: unlocked_elsewhere`), and the records already read since the close
  are checked again when the spot is taken (owner, 2026-10-09);
* `replaced` -- a newer close's auto-lock fires, and takes the spot afresh;
* `lock_sent_ahead` -- a lock ahead of it was accepted by the lock (its
  success ack): one frame for both. A lock refused, answered with an error or
  not answered leaves the spot standing (owner, 2026-10-09);
* `credentials_rejected` -- the lock refused our credentials: reauth is the
  way out, and no round goes again with the same master code. The saved copy
  is kept, so the reload after reauth restores the spot;
* `burst_locked` / `burst_unlocked` -- an Apple Home burst, either way (owner,
  2026-10-09, § 12.7); one during the delay cancels it instead. After
  `burst_locked` the burst's read may call it back (`link_autolock_reasons.py`);
* `jam` -- the confirm read a jam for a frame of the spot's own (Step RT,
  RT-23, owner 2026-10-24: *"Lock jammed no retry"*): the entity shows Jammed,
  and no round follows (`link_lockretry._round_confirm_jammed`); and, since
  Step JAM, a lock of ours the lock answered `failure_0x01` (`link_jam.py`).
  A jam ends every spot.

A person's or an automation's lock that did not succeed takes this same spot
as a lock-retry spot (Step RT, RT-20; `link_lockretry.py`, `origin:
lock_retry`). With no door contact configured the door is none of its
reasons (RT-21), and switching the auto-lock off does not end it.

Today's skips end it too: `already_locked` and `door_not_closed` when a round
is about to go, `locked_while_waiting` and `opened_while_waiting` once the
radio is ours. So does switching it off (`disabled`), but not E5's lock-back.
It never reads before sending.

**Rounds and the back-off.** Each try to send is a round: **one**
`_async_motor(lock=True, autolock=True)` call, through the radio line like any
command, bounded by `COMMAND_LIFE_S`, going only while spot 1 is empty. A
round that ends with the spot still taken -- no link, refused, no ack, a reply
that could not be read, or an accepted lock whose confirm did not read it
locked -- is followed by the next after `AUTOLOCK_BACKOFF_S` (5 s doubling to
5120 s). After the last one fails no round is timed and the spot stays until
an exit (`autolock_rounds_ended`; no persistent notification since Step JAM,
owner 2026-10-27). The waiting spot is saved in the entry's
options and restored at startup (`restore_autolock_spot`). **A round also goes
at once on a reason** (owner, 2026-10-09, § 12.1): the lock heard again after
a silence of its own, using up no timed step, paced by a back-off of its own,
and going on after the last timed round (`link_autolock_reasons.py`).

**The safety amendment of 2026-10-08 ("Full retry, amend now") is what allows
this, and only for this:** a round is only ever a lock, called with the
literals `lock=True, autolock=True`, from a timer or a callback, never from a
loop. A round never sends an unlock. Inside a round the motor is unchanged:
one frame, one `_exchange`; the next frame is the next round's. A person's or
an automation's lock that did not succeed takes this same spot as a
lock-retry spot (`link_lockretry.py`, Step RT); a jam ends every spot with no
round after it (`autolock_left` `reason: jam`).

**An Apple Home burst ends it, and never makes it send** (owner, 2026-10-09,
§ 12.1, replacing the pause that held it for the burst's read).
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from bleak_retry_connector import BLEAK_RETRY_EXCEPTIONS
from homeassistant.core import callback

from .activity import bolt_locked
from .const import AUTOLOCK_BACKOFF_S, AUTOLOCK_READ_FRESH_S, LOCK_BACK, LOCK_RETRY
from .link_errors import (
    CommandExpired,
    CommandRejected,
    CredentialError,
    LinkDroppedInFlight,
    LockJammed,
    LocklyError,
    ReplyMismatch,
)
from .link_manager import AUTOLOCK_RELEASE, NO_TAIL, WINDOW_TAIL
from .proto import ProtoError

# What a round's failure says about how it ended, for `autolock_retry after`.
_NO_ACK_CAUSES = (TimeoutError, LinkDroppedInFlight, *BLEAK_RETRY_EXCEPTIONS)


def _utc_iso(when: datetime | None) -> str | None:
    return None if when is None else when.isoformat(timespec="milliseconds")


def _parse_utc(text: Any) -> datetime | None:
    if not isinstance(text, str):
        return None
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        return None
    return when if when.tzinfo is not None else when.replace(tzinfo=timezone.utc)


def _round_after(err: BaseException, sent: bool) -> str:
    """How a failed round ended (`autolock_retry after`): from the error the
    motor raised, and whether this round's frame went out."""
    if isinstance(err, CommandExpired):
        return "expired"
    if isinstance(err, CommandRejected):
        return "rejected"
    if isinstance(err, LockJammed):
        return "jammed"
    if not sent:
        return "error"
    cause = err.__cause__
    if isinstance(cause, ReplyMismatch):
        return "mismatch"
    if isinstance(cause, ProtoError):
        return "unreadable"
    if isinstance(cause, _NO_ACK_CAUSES):
        return "no_ack"
    if cause is None and type(err) is LocklyError and str(err).startswith("motor ACK"):
        return "not_accepted"
    return "error"


class AutolockSpot:
    """The auto-lock waiting in spot 2: one per close, until it leaves."""

    __slots__ = ("id", "since_utc", "round", "rounds", "due_utc", "notice", "timer",
                 "sent", "listener", "quiet_mark", "timed_due", "heard_pace", "seqs")

    def __init__(self, spot_id: str, since_utc: datetime, round_: int = 0) -> None:
        self.id = spot_id
        self.since_utc = since_utc
        self.round = round_
        """The round running or due next: 0 is the one the delay's timer
        starts."""
        self.rounds = round_
        """Rounds started so far (a restored spot counts the ones before)."""
        self.due_utc: datetime | None = None
        self.notice = False
        """The last round has failed (`_autolock_rounds_ended`); the name is
        the saved copy's key from when a notice was raised then."""
        self.timer: asyncio.TimerHandle | None = None
        """The next round's back-off timer."""
        self.sent = False
        """The running round's own frame has gone out (`motor_sent`,
        `_autolock_frame_out`). Kept by the spot rather than read from
        `_command_seq`: since 2026-10-09 (owner) a lock from spot 1 that the lock
        did not accept leaves the spot standing, so a newer sequence number
        is no longer the round's own."""
        self.seqs: set[int] = set()
        """The frames of its own (`_command_seq`): each round's, and a lock
        press that took or joined it. A jam read for one ends the spot
        (Step RT, RT-23). Not saved: a restart ends every confirm."""
        # Tried on a reason (`link_autolock_reasons.py`): the listening
        # timer; when a silence was noticed, the last hearing before it (the
        # radios' clock, and the same moment on the loop's); a timed round
        # that fell due while a round on a reason ran; and the pace of those
        # rounds (how many went, and the loop time the next may go).
        self.listener: asyncio.TimerHandle | None = None
        self.quiet_mark: tuple[float, float] | None = None
        self.timed_due = False
        self.heard_pace: tuple[int, float] = (0, float("-inf"))

    def saved(self) -> dict[str, Any]:
        return {"id": self.id, "since_utc": _utc_iso(self.since_utc), "round": self.round,
                "due_utc": _utc_iso(self.due_utc), "notice": self.notice}


class AutolockMixin:
    """The Home Assistant auto-lock (§11.8 of the Phase 11 plan; the second
    spot, 2026-10-08): a lock command a set delay after the door contact
    reports shut, sent again on a back-off until the bolt is known locked or
    one of the spot's exits.

    Off by default, inert without a door contact, and ended when the door
    reopens or the contact stops answering. Its rounds are the only automatic
    lock commands outside the motor itself; each sends at most one frame,
    through `_async_motor`, with a recheck once the radio is ours.

    State it owns: `_autolock_delay`, `_autolock_timer`, `_autolock_task`
    (the running round), `_autolock_spot` and `_autolock_saver`.
    `_init_autolock()` (one call in `LocklyLink.__init__`) makes
    `_autolock_saver`; the rest are made in `LocklyLink.__init__`.

    State it reads and other parts write: `door_open` (the door's), the
    `locked_now` property (Apple Home's), `status`, `_bolt_read_utc`,
    `_command_seq`, `_ack_times`, `_confirm_task`, `_autolock_waiting` and `_motor_pending`
    (the command line's), `_autolock_callback` (`link_autolock_reasons.py`),
    `_stopping`, `_loop`; and `hass`, `address`, `name` and `logs`, which
    every part uses.

    Host methods it calls: `_async_motor` (the motor, `link_motor.py`), once a
    round, with `recheck`; `_begin_work` and `_end_work` (the manager's,
    `link_manager.py`: every round is work, and keeps the window; its
    `older_command` property makes every "already locked" check fresh-only,
    rework #118); `_end_spot_two`
    (`link_queue.py`); `_schedule_log_read`; and, from
    `link_autolock_reasons.py`, `_autolock_bolt_locked`,
    `_autolock_callback_drop` and `_autolock_listen`. It also owns
    `_autolock_armed_utc`, the close that armed the delay. The motor calls
    `_autolock_unlock_sent` at an unlock's frame; the console calls
    `_autolock_unlock_pushed` at an unlock push not ours (`link_console`). Auto Unlock's lock-back
    (E5, `link_lockback.py`) takes this same spot, its records `origin: lock_back`.
    """

    def _init_autolock(self) -> None:
        """The state this part owns (one call in `LocklyLink.__init__`)."""
        self._autolock_saver: Callable[[dict | None], Any] | None = None

    @property
    def autolock_delay(self) -> float | None:
        """Seconds after a door close before we lock it ourselves, or None."""
        return self._autolock_delay

    def set_autolock_delay(self, seconds: float | None) -> None:
        """Set or clear our own auto-lock. Cancels anything already armed.

        Turning it off must not leave a timer behind that fires once more from
        the previous setting -- that would be a bolt thrown by a feature the
        person has just switched off. Its spot waiting leaves with it; E5's
        lock-back does not (`_autolock_leaves_on`).

        A new delay saved in Options while one is armed (K2) re-times it: the
        delay still counts from the close, so the timer is moved to the close
        plus the new delay -- now, if that has already passed."""
        before, self._autolock_delay = self._autolock_delay, seconds
        if seconds is None:
            self._cancel_autolock("disabled")
            return
        timer = self._autolock_timer
        if timer is None or before is None or seconds == before:
            return
        closed_at = timer.when() - before
        remaining = max(0.0, closed_at + seconds - self._loop.time())
        timer.cancel()
        self._autolock_timer = self._loop.call_later(remaining, self._autolock_fired)
        self.logs("autolock_armed", seconds=seconds, retimed=True,
                  remaining_s=round(remaining, 1))

    def set_autolock_saver(self, saver: Any) -> None:
        """Where the waiting spot is kept across a restart (`__init__.py`): a
        callable taking the spot's `saved()` dict, or None to clear it."""
        self._autolock_saver = saver

    # ── Our own auto-lock (owner's instruction, 2026-09-22) ────────────────

    @callback
    def _arm_autolock(self, is_open: bool) -> bool:
        """Door closed -> lock it ourselves after the configured delay.

        Opening the door cancels whatever is armed, and ends a spot waiting.
        Every path out of here either arms one timer or cancels one; there is
        never a second.

        True says the auto-lock has the close: the caller leaves it unread
        (owner, 2026-10-13, policy § 2: with the Home Assistant auto-lock on,
        no close read of our own at any delay; the auto-lock's confirm is the
        read after the close). Armed on a timer, it is True at every delay;
        at 0 (owner, 2026-10-03) there is no timer, the command starts now,
        and a command with nothing to do (the bolt already locked, an
        auto-lock already waiting, which it replaces) returns False, so the
        caller reads the close at once, as with the auto-lock off (rework
        #74). A timer that fires on nothing to do reads
        the close then (`_read_close_left_to_autolock`). Neither read runs on
        an older-command (`0x22`) lock, which reads nothing on a door move
        (rework #118).
        """
        if is_open:
            self._cancel_autolock("door_opened")
            return False
        if self._autolock_delay is None or self._stopping:
            return False
        self._cancel_autolock("superseded")
        # The close, kept on the armed timer: an unlock not ours stamped at or
        # after it cancels the auto-lock (owner, 2026-10-09).
        self._autolock_armed_utc = datetime.now(timezone.utc)
        self.logs("autolock_armed", seconds=self._autolock_delay)
        if self._autolock_delay > 0:
            self._autolock_timer = self._loop.call_later(
                self._autolock_delay, self._autolock_fired
            )
            return True
        if self._autolock_running() or self._autolock_skip_reason() is not None:
            self._autolock_fired()          # logs why it does not send
            return False
        # The command starts now, and tasks start eagerly: one that fails fast
        # reaches its `finally` before this returns. So the close's read is
        # left to it here, before the start -- a command that gets no confirm
        # then reads the close as at any other delay (the `0x94` read only,
        # never a second motor command for it). Not on an older-command
        # lock: it reads nothing on a door move (rework #118).
        self._close_read_to_autolock = not self.older_command
        self._autolock_fired()
        return True

    def _autolock_running(self) -> bool:
        """The spot is taken (a round running, or waiting out its back-off)."""
        return self._autolock_spot is not None

    def _autolock_round_running(self) -> bool:
        return self._autolock_task is not None and not self._autolock_task.done()

    def _autolock_unsent(self) -> int:
        """1 while a round waits in spot 2 with its frame not built: counted in
        `_motor_pending`, but it holds nothing Auto Unlock must wait for."""
        return 1 if self._autolock_waiting is not None else 0

    @callback
    def _cancel_autolock(self, reason: str, **detail: Any) -> None:
        # A burst's call-back waiting goes with any cancel (§ 12.1).
        self._autolock_callback_drop(reason)
        if self._autolock_leaves_on(reason):        # never a lock-back on `disabled`
            self._autolock_leave(reason)
        if self._autolock_timer is None:
            return
        self._autolock_timer.cancel()
        self._autolock_timer = None
        self.logs("autolock_cancelled", reason=reason, **detail)
        if reason not in ("door_opened", "superseded"):
            # Cancelled with the door still shut (the contact went quiet, the
            # auto-lock switched off): the close it was to read is read now.
            self._read_close_left_to_autolock()

    @callback
    def _autolock_unlock_sent(self, command_id: str | None) -> None:
        """An unlock's frame is out, anyone's -- a person's, an automation's,
        Auto Unlock's -- whatever its ack will say: every unlock ends the
        auto-lock (owner, 2026-10-09: "no different than user press"). One
        whose delay is running is cancelled, as a keypad unlock is
        (`unlocked_elsewhere`), and a spot waiting leaves (`unlock_sent`). The
        close is not read here: this unlock's own confirm, or its confirm
        fallback with no ack, reads the log after it, and a read started now
        would wait behind this frame and land between its ack and its
        confirm."""
        self._autolock_unlock_cancels(command_id)
        self._autolock_leave("unlock_sent", by=command_id)

    @callback
    def _autolock_unlock_cancels(self, command_id: str | None) -> None:
        """An unlock of ours cancels the armed auto-lock (`autolock_cancelled
        reason: unlock_sent`). Nothing armed: nothing to do."""
        if self._autolock_delay_running():
            self._close_read_to_autolock = False
            self._cancel_autolock("unlock_sent", by=command_id)

    @callback
    def _autolock_halt(self) -> None:
        """Teardown (`async_stop`): no timer of ours may fire a motor command
        at a lock this object no longer owns. The saved spot is **kept**, for
        the next start to restore -- a spot a burst removed included, while
        its call-back waits (the setup read then judges it)."""
        if self._autolock_timer is not None:
            self._autolock_timer.cancel()
            self._autolock_timer = None
        spot = self._autolock_spot
        for handle in ((spot.timer, spot.listener) if spot is not None else ()):
            if handle is not None:
                handle.cancel()
        if spot is not None:
            spot.timer = spot.listener = None
        self._autolock_callback = None

    def _autolock_delay_running(self) -> bool:
        """The delay is running."""
        return self._autolock_timer is not None

    @callback
    def _autolock_fired(self, cause: str = "delay", since: datetime | None = None) -> None:
        """The delay has run (`delay`), or a burst's read called the auto-lock
        back (`called_back`, `link_autolock_reasons.py`; `since`: the removed
        one's unlock boundary, which the new spot keeps)."""
        self._autolock_timer = None
        spot = self._autolock_spot
        if spot is not None and self._autolock_round_running() and spot.sent:
            # The round in flight has sent its frame: that is this same lock.
            # The newer one adds nothing, and the spot keeps the round.
            self.logs("autolock_skipped", reason="just_sent", autolock_id=spot.id)
            return
        self._autolock_task = self.hass.async_create_background_task(
            self._async_autolock(cause, since), f"lockly_gattspeed autolock {self.address}"
        )

    async def _async_autolock(self, cause: str = "delay", since: datetime | None = None) -> None:
        """The delay has run: take the spot -- replacing one already waiting,
        whose back-off starts over -- and run its round 0.

        Works with the hold off as well: the command connects and commands,
        and its round ends with the window, as every command does. Someone
        who asked for an auto-lock is asking for the radio to be used.
        """
        if self._stopping or self._autolock_delay is None:
            return
        reason = self._autolock_skip_reason()
        if reason is not None:
            self.logs("autolock_skipped", reason=reason)
            # A skip ends a spot already waiting (the bolt known locked, the
            # door not shut) -- except a lock-retry spot, which a status of
            # any age does not end: only a fresh read or a burst's flip
            # (RT-21); it keeps its rounds.
            if not self._stale_lock_keeps_retry_spot(reason):
                self._autolock_leave(reason)
            if reason != "door_not_closed":
                self._read_close_left_to_autolock()
            return
        closed = since or self._autolock_armed_utc
        act = None if closed is None else self._autolock_unlock_since(self.activity, closed)
        if act is not None:
            # An unlock not ours, read during the delay, since the close
            # (owner, 2026-10-09): round 0 is not
            # sent, and the close is not read again for it. With a delay
            # the read that found it came after the close; at delay 0 the
            # record was read before the close (only a lock clock running
            # ahead can stamp it after), so the close goes unread here
            # (found in review on 2026-10-09, and accepted as it is).
            detail = {"event_id": act.event_id, "open_type": act.open_type,
                      "trigger": act.trigger}
            self.logs("autolock_skipped", reason="unlocked_elsewhere", **detail)
            self._close_read_to_autolock = False
            self._autolock_leave("unlocked_elsewhere", **detail)
            return
        old = self._autolock_spot
        if old is not None:
            self._autolock_leave("replaced")
        spot = self._autolock_spot = AutolockSpot(
            f"al-{uuid.uuid4().hex[:12]}", since or datetime.now(timezone.utc))
        self.logs("autolock_waiting", autolock_id=spot.id,
                  replaced=old.id if old is not None else None, delay_s=self._autolock_delay)
        self._save_autolock_spot(spot)
        self._autolock_listen(spot)
        await self._async_autolock_round(spot, cause)

    @callback
    def _autolock_round_due(self, spot: AutolockSpot) -> None:
        """A back-off ran out: the spot's next round. One on a reason still
        running: this one goes when it ends (`timed_due`)."""
        spot.timer = None
        if self._autolock_spot is not spot or self._stopping:
            return
        if self._autolock_round_running():
            spot.timed_due = True
            return
        self._autolock_task = self.hass.async_create_background_task(
            self._async_autolock_round(spot), f"lockly_gattspeed autolock {self.address}"
        )

    async def _async_autolock_round(self, spot: AutolockSpot, cause: str = "timed") -> None:
        """One round: **one** lock command, then the back-off or an exit.

        A round never repeats its own frame. Whether another round follows is
        decided after this one has ended -- its confirm included -- by the
        spot still being there, and the next one starts from a timer or a
        reason (`cause`: `delay`, `timed`, `heard_again`, `called_back`),
        never from a loop here. A round on a reason (`heard_again`) has no
        round number and uses up no back-off step (owner, 2026-10-09, § 12.1).
        """
        if self._autolock_spot is not spot or self._stopping:
            return
        spot.sent = False
        reason_try = cause == "heard_again"
        round_ = None if reason_try else spot.round
        door = self._autolock_watches_door(spot)      # a lock-retry spot's: with a contact
        fresh = self._autolock_fresh_only(spot)       # a lock-retry spot's: a fresh read
        if spot.round or reason_try:
            # Each later round starts from what is known now: a fresh read
            # saying locked ends the spot, as do today's skips.
            if self._autolock_read_fresh_locked():
                self._autolock_leave("read_locked")
                return
            reason = self._autolock_skip_reason(door=door, fresh=fresh)
            if reason is not None:
                self.logs("autolock_skipped", reason=reason, autolock_id=spot.id,
                          round=round_)
                self._autolock_leave(reason)
                return
        spot.rounds += 1
        self.logs("autolock_firing", delay_s=self._autolock_delay, round=round_,
                  autolock_id=spot.id, cause=cause, **getattr(spot, "tag", {}))
        skipped: list[str] = []

        def recheck() -> str | None:
            why = self._autolock_recheck()
            if why is not None:
                skipped.append(why)
            return why

        seq_before = self._command_seq
        after: str | None = None
        refused_credentials = False
        # The round is one piece of work around its command and its confirm
        # (Step K1, policy section 2). It is work on the link whatever
        # started it: the idle window's link, another work's, or one it
        # connected for itself. It ends in the manager's finish rule with a
        # fresh window, as every command does (on an older-command lock a
        # window of 0 s: the link let go at once, rework #118) (owner, 2026-11-03: "the rule
        # needs to be removed. No other lock type can even use it."). On an
        # Apple Home lock that window then ends at our own lock's burst.
        self._begin_work("autolock_round")
        try:
            # The confirm is any command's: the ack, the pause, `0x94` on this
            # same link, then the finish rule -- on an Apple Home lock too,
            # whose hub wants the link next (owner, 2026-10-05).
            try:
                await self._async_motor(lock=True, recheck=recheck, autolock=True,
                                        pressed_by=self.person_or_phone(
                                            getattr(spot, "phone", None)),
                                        command=self._autolock_command(spot))
            except Exception as err:  # noqa: BLE001 - a background task must not raise
                after = _round_after(err, spot.sent)
                # The lock refused our credentials: reauth is the way out, not
                # another round with the same master code (found in the
                # safety review of 2026-10-08). The link stays up after a
                # refused frame, so no reconnect latch would stop the rounds
                # either. Since 2026-10-24 (owner) only the refusal that opened
                # the sign-in (the third FF in an hour) ends the rounds; any
                # other starts no reauth, so nothing else would lock the door,
                # and its rounds go on like any refusal's (the 2026-10-08 rule).
                refused_credentials = (isinstance(err, CredentialError)
                                       and err.sign_in)
                # Reported; this round's frame is not sent again by this call.
                # The spot, if it stands, sends a new one after its back-off
                # (amended 2026-10-08).
                self.logs("autolock_failed", error=type(err).__name__,
                          detail=str(err), round=round_, autolock_id=spot.id,
                          note=("not sent again: the lock answered that the lock "
                                "failed, and the spot left (jam)"
                                if isinstance(err, LockJammed) else
                                "tried again after the back-off while its spot stands; "
                                "the bolt's position is whatever the next read says"))
            finally:
                # The close's read is left here at any delay while
                # `_close_read_to_autolock` stands (set at the close, or at 0
                # as the command starts): then it is read now.
                if round_ == 0:
                    if self._last_confirm_seq > seq_before:
                        # Its confirm reads the log after the close.
                        self._close_read_to_autolock = False
                    elif refused_credentials:
                        # A read with the same master code would only be
                        # refused too, and ask for reauth again: the reload
                        # reads it.
                        self._close_read_to_autolock = False
                    else:
                        # No confirm (skipped once the radio was ours, not
                        # sent, refused, no ack): the close is read as it
                        # would have been.
                        self._read_close_left_to_autolock()
            # The motor awaits its let-go after a skip or a refusal: a newer
            # spot taken meanwhile is not this round's to end (found in code
            # review, 2026-10-09).
            if skipped:
                if self._autolock_spot is spot:
                    self._autolock_leave(skipped[0])
                return
            if refused_credentials:
                if self._autolock_spot is spot:
                    self._autolock_leave("credentials_rejected")
                return
            if after is None:
                if spot.sent:
                    # Accepted: the round ends with its confirm, whose read
                    # ends the spot if it finds the bolt locked.
                    confirm = self._confirm_task
                    if confirm is not None and not confirm.done():
                        await asyncio.wait([confirm])
                    after = "unconfirmed"
                else:
                    # Nothing went out and nothing failed: its spot ended
                    # under it, or the command never ran.
                    after = "error"
        finally:
            # The round's work ends on every way out, its confirm included:
            # the last work to end runs the finish rule with the window --
            # or, with the development switch on and the round's own lock
            # confirmed, lets the link go (plan B DO-1): now when its log read
            # is done -- the confirm's own 0x94, which brings every record
            # since the last page (rework #62) -- else after the burst's
            # read still to come.
            tail, by = WINDOW_TAIL, None
            if self._autolock_release_ok(spot, seq_before):
                if self._release_read_to_come():
                    self._release_after_read = True
                else:
                    tail, by = NO_TAIL, AUTOLOCK_RELEASE
            await self._end_work("autolock_round", tail=tail, by=by)
        if self._autolock_spot is not spot or self._stopping:
            return
        if reason_try:
            self._autolock_reason_ended(spot, after)
            return
        self._autolock_backoff(spot, after, cause)

    def _autolock_release_ok(self, spot: AutolockSpot, seq_before: int) -> bool:
        """At a round's end: the development switch *Release after the
        auto-lock read* is on (`set_autolock_release_dev`) and the round's
        own lock was confirmed -- its frame the newest, its confirm the
        newest and settled, not unconfirmed, no jam. Any round of this code
        (the Home Assistant auto-lock's, the lock-retry spot's, the
        lock-back's; owner, 2026-11-09). A round whose command failed,
        jammed or went unconfirmed keeps the window, as every command's."""
        seq = self._command_seq
        return (self._autolock_release_on
                and seq > seq_before and seq in spot.seqs
                and self._confirmed_seq == self._last_confirm_seq == seq
                and not self.unconfirmed and not self.jammed)

    @callback
    def _autolock_backoff(self, spot: AutolockSpot, after: str, cause: str = "timed") -> None:
        """The round failed with the spot still taken: time the next one, or,
        after the last, wait for an exit -- and for the
        lock heard again (`link_autolock_reasons.py`)."""
        spot.timed_due = False
        if spot.round >= len(AUTOLOCK_BACKOFF_S):
            spot.due_utc = None
            self._autolock_rounds_ended(spot)
            self._save_autolock_spot(spot)
            return
        wait = AUTOLOCK_BACKOFF_S[spot.round]
        spot.round += 1
        spot.due_utc = datetime.now(timezone.utc) + timedelta(seconds=wait)
        spot.timer = self._loop.call_later(wait, self._autolock_round_due, spot)
        self.logs("autolock_retry", autolock_id=spot.id, round=spot.round, backoff_s=wait,
                  due_utc=_utc_iso(spot.due_utc), after=after, cause=cause)
        self._save_autolock_spot(spot)

    # ── Leaving the spot ───────────────────────────────────────────────────

    @callback
    def _autolock_frame_out(self) -> None:
        """The running round's own frame went out (`motor_sent`): its
        sequence number is the spot's own (a jam read for it ends the spot)."""
        if self._autolock_spot is not None:
            self._autolock_spot.sent = True
            self._autolock_spot.seqs.add(self._command_seq)

    @callback
    def _autolock_leave(self, reason: str, *, by: str | None = None, **detail: Any) -> None:
        """The spot ends (`autolock_left`): its timer cancelled, a round still
        waiting for the radio ended with nothing sent, the saved copy
        cleared. A round whose frame is already out runs on to
        its end and is not followed by another. `detail` goes into the
        record as it is (`unlocked_elsewhere`'s record number)."""
        spot = self._autolock_spot
        waiting = self._end_spot_two(reason)
        if spot is None and waiting is None:
            return
        self._autolock_spot = None
        if spot is not None:
            for handle in (spot.timer, spot.listener):
                if handle is not None:
                    handle.cancel()
            spot.timer = spot.listener = None
        if spot is not None:
            waited = (datetime.now(timezone.utc) - spot.since_utc).total_seconds()
        else:
            waited = self._loop.time() - waiting.issued
        # Home Assistant does not unload entries at a Core stop, so a contact
        # reported unavailable on the way down lands here: the saved copy is
        # kept for the next start, whose restore judges the door and the
        # setup read afresh (found in review, 2026-10-08).
        # A credential refusal keeps it too: reauth reloads the entry, and the
        # restore sends the round with the new master code, so a door left
        # shut and unlocked is not forgotten (found in review,
        # 2026-10-08). Without a reauth no round goes: nothing restores it
        # until the next start, whose round meets the same refusal.
        # A burst showing locked keeps it while its read may call the
        # auto-lock back (`link_autolock_reasons.py`): a restart meanwhile
        # restores it, and the setup read judges it.
        keep_saved = spot is not None and (
            reason in ("credentials_rejected", "burst_locked")
            or (reason == "contact_unavailable"
                and getattr(self.hass, "is_stopping", False)))
        self.logs("autolock_left", autolock_id=spot.id if spot is not None else None,
                  reason=reason, by=by, **getattr(spot, "tag", {}),
                  command_id=waiting.command_id if waiting is not None else None,
                  rounds=spot.rounds if spot is not None else None,
                  waited_s=round(waited, 2), **detail,
                  **({"saved": "kept"} if keep_saved else {}))
        if spot is not None:
            if not keep_saved:
                self._save_autolock_spot(None)
            if getattr(spot, "tag", {}).get("origin") == LOCK_RETRY:
                self._fire()                # the lock entity's `lock_retry` goes

    @callback
    def _autolock_read(self, locked: bool | None) -> None:
        """A read of the bolt has just landed (`_set_bolt`, the status read):
        locked ends the spot (`read_locked`)."""
        if locked and (self._autolock_spot is not None or self._autolock_waiting is not None):
            self._autolock_leave("read_locked")

    @callback
    def _autolock_unlocked_by_records(self, records: list[Any]) -> None:
        """New `0x94` records have landed (`_position_from_records`, after the
        newest one has set the bolt): an unlock among them made after the spot
        was taken, and not by our own command, ends it (`unlocked_elsewhere`;
        owner, 2026-10-09). Whoever made it -- keypad, key, fingerprint,
        the app, Apple Home -- it is a person's unlock, like one sent through
        us (`unlock_sent`), and a late round must not lock the door onto them.
        **During the delay** -- the spot not yet taken -- one made at or after
        the close cancels the armed auto-lock (owner, 2026-10-09).

        The record is the one place such an unlock is told apart from the bolt
        merely being unlocked still, which is why the spot exists: a status
        read saying "unlocked" repeats that, and a change from locked to
        unlocked always starts from a reading taken before the spot (one
        taken after would have ended it, `read_locked`), so it cannot say
        when the unlock happened. A door read, the hardware auto-lock watch
        and the Apple Home broadcast all read the log, so their unlocks
        arrive here. A push that moved the bolt to unlocked is the other
        such place: it comes at the unlock, so it counts at its arrival
        (`_autolock_unlock_pushed`). A round whose frame is already out runs
        to its end, as with every exit."""
        since = self._autolock_unlock_boundary()
        if since is None:
            return
        act = self._autolock_unlock_since(records, since)
        if act is None:
            return
        self._autolock_unlocked_elsewhere(event_id=act.event_id, open_type=act.open_type,
                                          trigger=act.trigger)

    @callback
    def _autolock_unlock_pushed(self, at: datetime, open_type: int | None) -> None:
        """A push that moved the bolt to unlocked and confirmed none of our
        commands has arrived (`link_console.push_action`): someone else's
        unlock, a person's. **It counts at its arrival, whatever its type**
        (owner, 2026-11-24: "all push count by itself"), with no `0x94` asked
        for it: a Home Assistant auto-lock in its delay is cancelled, and its
        spot -- the lock-back's and the lock-retry's too -- is left, both
        `unlocked_elsewhere`, as a record stamped since the close or the spot
        does. A push comes about half a second after the lock's own stamp
        (our own ack to its push: median 0.51 s, at most 1.19 s), so its
        arrival is when the unlock happened; the "seconds late" once quoted
        was the lock's clock against Home Assistant's, not a delay.

        `at` is when the push arrived: one kept for our command's ack and
        judged at the ack is stamped when it came, and one that came before
        the close or the spot ends neither. A push with no method code
        (`open_type` None) counts the same: the push says the bolt is
        unlocked, and nothing says it is ours.

        A push's change is never in `activity` (rework #62: a push writes no
        row), so a burst's call-back would not find it when it comes: a
        call-back whose boundary it is after is ended now, whatever the
        push's type (`unlocked_elsewhere`), so the door is not locked onto
        the person when the call-back comes. Nothing here sends anything.

        The arrival and the boundary are both Home Assistant's own times, so
        they are compared exactly: a push that came even a moment before the
        close ends nothing (the whole-second rounding is for the lock's own
        stamps, `_autolock_unlock_since`)."""
        since = self._autolock_unlock_boundary()
        if since is not None:
            if at >= since:
                self._autolock_unlocked_elsewhere(event_id=None, open_type=open_type,
                                                  trigger="push")
            return
        watch = self._autolock_callback
        if (watch is not None and watch.unlocks_since is not None
                and at >= watch.unlocks_since):
            self._autolock_callback_drop("unlocked_elsewhere")

    def _autolock_unlock_boundary(self) -> datetime | None:
        """From when an unlock not ours ends what waits: the spot's own
        `since_utc`, or, during the delay, the close that armed it. None
        when neither waits."""
        spot = self._autolock_spot
        if spot is not None:
            return spot.since_utc
        if self._autolock_delay_running() and self._autolock_armed_utc is not None:
            return self._autolock_armed_utc
        return None

    @callback
    def _autolock_unlocked_elsewhere(self, **detail: Any) -> None:
        """An unlock not ours since the boundary: the spot is left, or the
        delay cancelled, `unlocked_elsewhere`. The unlock was after the
        close, so the close is not read again for it."""
        if self._autolock_spot is not None:
            self._autolock_leave("unlocked_elsewhere", **detail)
            return
        self._close_read_to_autolock = False
        self._cancel_autolock("unlocked_elsewhere", **detail)

    def _autolock_unlock_since(self, records: list[Any], since_utc: Any) -> Any:
        """The newest unlock record among `records` not ours, stamped at or
        after `since_utc`, or None. "At or after" is the record's own stamp,
        at whole seconds (the lock's resolution); a stamp the conversion is
        not sure of (`frame: unverified`) is not used, nor an advert
        record's (`frame: advert`, Step C, AR-27), which is when the copy
        was heard (or its byte-1 change), 3 to 14 s after a lone action and
        up to 51 s in a queue (measured, rework #53), not the lock's own stamp:
        it cannot say whether the unlock came at or after the close. Our own
        command's record is the one `sent_by_us` credits -- matched to the
        command by kind and time at the read (`our_records`), by its log
        number; the ack's number is not consulted."""
        since = since_utc.replace(microsecond=0)
        for act in reversed(records):
            if bolt_locked(act.open_type) is not False or self.sent_by_us(act) is not None:
                continue
            # Not an advert record's heard time (AR-27): an advert record
            # never ends, cancels or skips the auto-lock.
            at = (None if act.frame in ("unverified", "advert")
                  else _parse_utc(act.when_utc))
            if at is None or at < since:
                continue
            return act
        return None

    def _autolock_locked_fresh(self) -> bool:
        """The bolt known locked for a lock-retry spot (Step RT, RT-24: "a
        read <= `AUTOLOCK_READ_FRESH_S` old saying locked skips it"): a burst's
        flip as `_autolock_bolt_locked` counts it, else a fresh read. A status
        of any age does not count: a second lock onto a locked bolt is
        harmless, a door left unlocked is the worst outcome."""
        if (self.optimistic_locked is not None
                and self._autolock_flip_distrusted != self._flips):
            return self.optimistic_locked is True
        return self._autolock_read_fresh_locked()

    def _autolock_read_fresh_locked(self) -> bool:
        read = self._bolt_read_utc          # never one from before a lock-back's unlock
        # An advert lock record no read has confirmed: an older real read
        # within the 5 s must not vouch for it (Step C, AR-35; owner,
        # 2026-11-21: "Use as Optimistic lock state").
        return (read is not None and self.status is not None and self.status.locked is True
                and not self.bolt_unconfirmed
                and not self._lock_back_read_stale()
                and (datetime.now(timezone.utc) - read).total_seconds() <= AUTOLOCK_READ_FRESH_S)

    # ── The last round, and the saved copy ─────────────────────────────────

    @callback
    def _autolock_rounds_ended(self, spot: AutolockSpot) -> None:
        """The last round failed: no further round is timed, and the spot
        stays until one of its exits. Nothing is raised: the integration
        shows no persistent notification for the lock's state (owner,
        2026-10-27: *"Yeah we should not do notifications. Drop it."*); a
        lock-retry spot stays in the entity's `lock_retry`. `spot.notice`
        (the saved copy's `notice`) keeps meaning "the rounds have ended"."""
        spot.notice = True
        self.logs("autolock_rounds_ended", autolock_id=spot.id, rounds=spot.rounds,
                  **getattr(spot, "tag", {}))

    # ── The saved copy ─────────────────────────────────────────────────────

    @callback
    def _save_autolock_spot(self, spot: AutolockSpot | None) -> None:
        """Keep the waiting spot in the entry's options, or clear it."""
        if spot is not None:
            self.logs("autolock_saved", autolock_id=spot.id, round=spot.round,
                      due_utc=_utc_iso(spot.due_utc))
        saver = self._autolock_saver
        if saver is None:
            return
        try:
            saver(spot.saved() if spot is not None else None)
        except Exception as err:  # noqa: BLE001 - saving must never stop the auto-lock
            self.logs("autolock_save_failed", error=type(err).__name__)

    @callback
    def restore_autolock_spot(self, saved: Any) -> None:
        """At startup, after the setup read (`__init__.py`): the spot saved
        before the restart comes back if the door is still shut and the bolt
        was not read locked; otherwise it is dropped and cleared."""
        if not isinstance(saved, dict) or self._stopping:
            return
        spot_id = saved.get("id")
        round_ = saved.get("round") if isinstance(saved.get("round"), int) else 0
        reason = None
        origin = saved.get("origin")
        # A lock-retry spot judges the door only with a contact configured
        # (Step RT, RT-28): with none, `door_open` None does not drop it.
        door = origin != LOCK_RETRY or self._door_contact is not None
        if self._autolock_delay is None and origin not in (LOCK_BACK, LOCK_RETRY):
            # Switched off meanwhile: not in the exits, but the feature is
            # gone. E5's lock-back and a lock-retry spot go without it.
            reason = "disabled"
        elif door and self.door_open is None:
            reason = "contact_unavailable"
        elif door and self.door_open:
            reason = "door_opened"
        elif (self.status is not None and self.status.locked
              # Not for an advert lock record no read has confirmed (Step C,
              # AR-35; owner, 2026-11-21: "Use as Optimistic lock state").
              and not self.bolt_unconfirmed):
            reason = "read_locked"
        if reason is not None:
            self.logs("autolock_restored", autolock_id=spot_id, state="dropped",
                      reason=reason, round=round_)
            self._save_autolock_spot(None)
            return
        spot = self._autolock_spot_from(saved, str(spot_id or f"al-{uuid.uuid4().hex[:12]}"),
                                        _parse_utc(saved.get("since_utc"))
                                        or datetime.now(timezone.utc), round_)
        self._autolock_spot = spot
        self._autolock_listen(spot)
        due = _parse_utc(saved.get("due_utc"))
        self.logs("autolock_restored", autolock_id=spot.id, state="restored", reason=None,
                  round=round_)
        if saved.get("notice"):
            # Its rounds had ended: no round is timed after the last.
            self._autolock_rounds_ended(spot)
            return
        # Due at the saved time, or at once if that has passed. A spot saved
        # before its round 0 ended is due now.
        delay = 0.0 if due is None else max(
            0.0, (due - datetime.now(timezone.utc)).total_seconds())
        spot.due_utc = due
        spot.timer = self._loop.call_later(delay, self._autolock_round_due, spot)

    # ── Whether to send ────────────────────────────────────────────────────

    @callback
    def _read_close_left_to_autolock(self) -> None:
        """The close's read was left to an auto-lock that will not confirm:
        read the close now instead (`door_close_read skipped reason:
        autolock`, owner 2026-10-05)."""
        if not self._close_read_to_autolock or self._stopping:
            return
        self._close_read_to_autolock = False
        self._schedule_log_read("door_closed")

    def _autolock_skip_reason(self, door: bool = True, fresh: bool = False) -> str | None:
        """Why the auto-lock should not send, or None if it should. `door`
        False: the door is not a reason (a lock-retry spot with no contact
        configured, Step RT, RT-21). `fresh` True: the bolt is known locked
        only by a fresh read or a burst's flip (`_autolock_locked_fresh`, a
        lock-retry spot's, RT-24), never by a status of any age.

        On an older-command (`0x22`) lock every check is `fresh` (owner,
        2026-12-18, rework #118 decision C): no read follows its door moves,
        so a "locked" from an earlier read can be stale by the time the door
        shuts -- a missed broadcast of a hand unlock -- and skipping on it
        leaves the door unlocked. The round connects instead, and its own
        `0x1E` (the nonce's) decides; a lock onto a locked bolt is harmless."""
        fresh = fresh or self.older_command
        if door and self.door_open is not False:
            # Reopened between the timer firing and this task being scheduled.
            return "door_not_closed"
        if self._autolock_locked_fresh() if fresh else self._autolock_bolt_locked():
            # Already locked -- by hand, by the hardware auto-lock, or by a
            # command since the door shut. Nothing to send, and the entity is
            # already right, which is the thing a command would have fixed.
            # On an Apple Home lock the announcement's flip counts (owner,
            # 2026-09-30): a thumbturn lock announced after the close skips
            # this -- though a burst now ends a waiting auto-lock first -- and
            # a flip whose read failed when it was called back is set aside
            # for the last read (`_autolock_bolt_locked`).
            return "already_locked"
        return None

    def _autolock_recheck(self) -> str | None:
        """The same question again, once the radio is ours.

        The first check can be seconds stale: a read already on the radio
        holds the operation lock, and what it finds lands while the command
        waits. On 2026-09-23 the door-close read found a touch-screen lock and
        the auto-lock's lock went out 23 ms later anyway.
        """
        spot = self._autolock_spot
        reason = self._autolock_skip_reason(door=self._autolock_watches_door(spot),
                                            fresh=self._autolock_fresh_only(spot))
        if reason == "already_locked":
            return "locked_while_waiting"
        if reason == "door_not_closed":
            return "opened_while_waiting"
        return None
