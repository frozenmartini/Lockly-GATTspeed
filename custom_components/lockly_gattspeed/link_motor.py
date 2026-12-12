"""The motor: one lock or unlock frame, built, sent and its ack read.

This is the one place a motor frame is built (`frames.build`) and sent.

* `_async_motor` is a command as the rest of the link sees it: who asked
  (the `command` row of the logbook logs file), the press's bookkeeping in
  the command line, the work the manager keeps the link for, and, whatever
  happens, the `command_result` row, the Radio sensor's line and the end of
  the work (the manager's finish rule, outside the operation lock);
* `_async_motor_once` is the frame: the command waits in its spot of the
  command line for the link and the radio (`link_queue.py`), leaves it right
  before `frames.build`, and from there makes exactly one `_exchange` call
  (`link_wire.py`); then the ack's verdict, the commanded direction
  published on an accepted ack, and the confirm started (`link_confirm.py`).

**One frame per call, whatever happens.** No loop, and no `except` or
`finally` here sends again. A frame that did not succeed is tried again
only by its caller, as a new call through every check: a person's or an
automation's press (`link_retry.py`), the lock-retry spot and the Home
Assistant auto-lock (`link_lockretry.py`, `link_autolock.py`), and Auto
Unlock's attempts (`link_hold.py`). A frame with no answer is an unknown
outcome, never a reason to send again here. A jam is not tried again by
anything (`link_jam.py`).

It is one part of `LocklyLink`, which takes it in as a base class; the
connection object, and `async_lock` and `async_unlock` that start a press,
are in `link.py`.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from bleak_retry_connector import BLEAK_RETRY_EXCEPTIONS

from .activity import AUTO_USER, OUR_AUTO_UNLOCK, OUR_LOCK, OUR_UNLOCK
from .command_log import HA_AUTOLOCK, rank_of
from .const import ACK_TIMES_KEEP, CHUNK
from .link_attempt import LOCKING, UNLOCKING, MotorAttempt
from .link_errors import (
    READ_FAILURES,
    CommandExpired,
    CommandRejected,
    CommandReplaced,
    CredentialError,
    LinkDroppedInFlight,
    LockJammed,
    LocklyError,
    NotConnected,
    ReplyMismatch,
    SpotLeft,
)
from .link_jam import JAM_ACK_RESULT
from .link_retry import NO_ANSWER
from .our_records import keep_last
from .proto import ProtoError, frames, parse_motor_ack


def _ago(now: float, then: float | None) -> float | None:
    return None if then is None else round(now - then, 2)


def _counts_delta(before: dict[str, Any], after: dict[str, Any] | None,
                  now: float) -> dict[str, Any]:
    """What a Sidecar's pump did over a motor's wait: counts only."""
    after = after or before
    out: dict[str, Any] = {k: after[k] - before[k]
                           for k in ("receives", "notifications", "dropped")}
    last = after.get("last_answer_at")
    out["last_answer_s"] = None if last is None else round(now - last, 2)
    return out


class MotorMixin:
    """The motor command: one frame per call, and nothing here sends again.

    State it writes: `_command_seq` and `_command_by_seq` (each frame's
    number and its command id, kept to `ACK_TIMES_KEEP`), `_last_command_at`,
    `_last_sent`, `_push_ack_seq`, `_last_ack_at`, `_ack_event`,
    `_effective_command_at` and `_effective_before`, `_motor_pending`, and
    the published `transition`, `unconfirmed` and `assumed_locked`; all made
    in `LocklyLink.__init__`.

    State it reads and other parts write: `_creds` (read, never logged),
    `_jam_check` (`link_jam.py`), `_cursor` (`link_activity.py`),
    `_connected_at`, `_last_notify_at` and `_buf` (the connect's and the
    wire's), `radio` and `_attributed` (`link_radios.py`), `locked_now`
    (`link_apple_home.py`), and `_loop` and `logs`, which every part uses.

    Host methods it calls: the command line's (`link_queue.py`), the wire's
    `_exchange` and `_classify` (`link_wire.py`), `_async_read_status`
    (`link_status.py`), the confirm and its fallback (`link_confirm.py`),
    `_our_command_acked` (`link_ours.py`), the auto-lock's marks
    (`link_autolock.py`, `link_lockretry.py`), Auto Unlock's
    (`link_hold.py`), the no-sensor window's (`link_nosensor.py`), the jam's
    (`link_jam.py`), `_supersede_optimistic` (`link_apple_home.py`),
    `_judge_push_before_ack` (`link_push.py`), `_carrier_now` and
    `_sidecar_counts` (`link_radios.py`), the Radio sensor's line
    (`link_command_radio.py`), the manager's work (`link_manager.py`), and
    `_fire` and `_logbook_write` (`link.py`).
    """

    async def _async_motor(self, *, lock: bool,
                           recheck: Callable[[], str | None] | None = None,
                           autolock: bool = False,
                           auto_unlock: bool = False,
                           pressed_by: str | None = None,
                           command: dict[str, Any] | None = None,
                           attempt: "MotorAttempt | None" = None) -> None:
        """Operate the bolt, then end the work: the manager's finish rule.

        The finish is **outside** the operation lock, and has to be: the
        manager refuses to let go while that lock is held, so a finish
        attempted from inside would silently do nothing and leave the
        link up for good.

        `attempt`, when given, is filled in as the command goes so the caller
        can read what happened whatever this raises (Auto Unlock's attempts).
        """
        # Who asked, before anything else can fail: a command refused for want
        # of a radio is still a command someone gave (owner, 2026-09-26).
        command = dict(command or {})
        if autolock:
            command.setdefault("user", AUTO_USER)
            command.setdefault("method", HA_AUTOLOCK)
        # One id of our own per command (review 2026-09-27: the Home Assistant
        # context id is reused by every action of one automation or script
        # run, so it is kept beside, as `context_id`, never as the key).
        command_id = f"gs-{uuid.uuid4().hex[:16]}"
        # A press tried again (`link_retry.py`, Step RT): its attempts after
        # the first carry the press's id, and the press has one `command` row
        # -- the first attempt's -- while every attempt's `command_result`
        # names both ids and the try it was (RT-37). Records only.
        press_id = command.get("press_id")
        if press_id is None:
            self._logbook_write("command", command_id=command_id,
                         action="lock" if lock else "unlock",
                         user=command.get("user"), method=command.get("method") or "unknown",
                         **{k: command[k] for k in ("context_id", "via", "system_user", "parent_id")
                            if command.get(k)})
        attempt = attempt if attempt is not None else MotorAttempt()
        attempt.issued = self._loop.time()
        attempt.rank = rank_of(command)
        started = time.monotonic()
        outcome = "error"
        if not autolock:
            self._press_issued(lock, LOCKING if lock else UNLOCKING, attempt.rank, command_id)
        self._motor_pending += 1
        self._begin_work("command")
        try:
            await self._async_motor_once(lock=lock, recheck=recheck, autolock=autolock,
                                         auto_unlock=auto_unlock,
                                         pressed_by=pressed_by, command_id=command_id,
                                         attempt=attempt)
            outcome = "skipped" if attempt.skipped else "accepted"
        except CommandReplaced:
            # Another command took the spot before this one's frame was built:
            # nothing was sent, and the call ends quietly.
            # The Logbook gets no row; the logbook logs file says `replaced`.
            outcome = "replaced"
            attempt.skipped = "replaced"
        except SpotLeft as left:
            # The auto-lock's spot ended under it (`autolock_left`): an
            # unlock sent, a lock accepted ahead of it, any exit. Nothing was
            # sent for it.
            outcome = "skipped"
            attempt.skipped = left.reason
        except CommandRejected:
            outcome = "rejected"
            raise
        except CredentialError:
            outcome = "credentials_rejected"
            raise
        except CommandExpired:
            # Its life ran out with nothing sent (owner, 2026-10-08 evening).
            outcome = "expired"
            raise
        except NotConnected:
            outcome = "not_sent"
            raise
        except LockJammed:
            # The lock answered that the lock failed (Step JAM); not an alarm
            # here: the entity's Jammed is the one alert.
            outcome = "jammed"
            raise
        except LocklyError:
            # `unknown` only where this attempt's frame went out: no ack, or
            # one that could not be read. A failure before the write is a
            # command that was never sent (review, 2026-09-27).
            outcome = "unknown" if attempt.sent else "failed"
            raise
        finally:
            # Runs on the failure paths too. A command that ended badly is
            # still a command that ended. Once a confirm has started it is
            # the work that is left, and its end runs the finish rule; a
            # connect still under way for a command that ended with nothing
            # sent is work too, and lets the radio go itself.
            self._leave_queue(attempt.queued)
            self._motor_pending -= 1
            if not autolock:
                # A held attempt's frame is the loop's: settled by its end
                # (`_press_hold_end`), so it does not mark the press group.
                self._press_ended(attempt.sent and not attempt.held, outcome, command_id)
            self._logbook_write("command_result", command_id=command_id, outcome=outcome,
                         sent=attempt.sent, ack_number=attempt.ack_event_id,
                         **({"skipped": attempt.skipped} if attempt.skipped else {}),
                         **({"press_id": press_id} if press_id is not None else {}),
                         tries=command.get("attempt", 1),
                         seconds=round(time.monotonic() - started, 2))
            # The radio this try's frame was built on, for the Radio line --
            # this try's, or its loop's at the loop's end. A link nobody could
            # name (`unknown`) still holds the last named link's radio, which
            # did not carry this frame, so the line names none (review of
            # plan D, #8).
            attempt.radio = (self.radio if attempt.seq is not None
                             and self._attributed != "unknown" else None)
            if not attempt.loop:
                # The Radio sensor's line for this try; a loop's tries are
                # the loop's to report, once, at its end. A frame the lock
                # answered with something other than success, a refusal or a
                # jam (`not_accepted`, an error frame) was answered: refused,
                # as the loops say it, not "no answer".
                word = ("refused" if outcome == "unknown" and attempt.ended not in NO_ANSWER
                        else outcome)
                self._note_command_radio(lock, word, time.monotonic() - started,
                                         radio=attempt.radio, command_id=command_id)
            await self._end_work("command")

    async def _async_motor_once(self, *, lock: bool,
                                recheck: Callable[[], str | None] | None = None,
                                autolock: bool = False,
                                auto_unlock: bool = False,
                                pressed_by: str | None = None,
                                command_id: str | None = None,
                                attempt: "MotorAttempt | None" = None) -> None:
        """Operate the bolt: **one frame per call, whatever happens.**

        No `except` in this method sends again, and none ever may: a frame
        is tried again by `link_retry.py` (a person's or an automation's
        press) or by the lock-retry spot (`link_lockretry.py`), each as a new
        call of this (owner, 2026-10-24: "if it's not success then you can
        try"). A timeout here means the outcome is unknown, not that nothing
        happened -- the caller reads first before sending again, since a
        blind re-send could lock a door someone is standing in, or unlock one
        they believe is shut.
        """
        attempt = attempt if attempt is not None else MotorAttempt()
        if not self._creds.house_code:
            raise LocklyError("no access code stored; the motor needs one")

        # The command line (owner, 2026-10-08 evening, `link_queue.py`): the
        # command takes its spot -- spot 1, or spot 2 for the Home Assistant
        # auto-lock, behind spot 1 -- and waits for the link, joining the
        # connect under way or starting one, and for the radio, for its life
        # (`COMMAND_LIFE_S`). A person's press replaces whatever waits in
        # spot 1; an automation's command never replaces a person's press and
        # ends here, nothing sent. The connect goes round the radio line
        # (`link_radio_line.py`): each radio asked at once, the lock's advert
        # handing the turn on.
        #
        # ⚠️ This is the one place this feature could quietly turn one frame
        # into two, so read it carefully. Waiting, moving to another radio,
        # waiting again after a drop and being replaced are not a frame sent
        # again: no frame has been built, nothing has been written, and the
        # bolt cannot have moved. The command gives up its spot right before
        # `frames.build`, and from there on there is exactly one `_exchange`
        # call below and no way back to waiting. A frame sent again is a new
        # call of this method by the caller (see the docstring).
        queued = self._take_queue_place(command_id or "", lock, rank=attempt.rank,
                                        issued=attempt.issued, autolock=autolock,
                                        life_from=attempt.life_from)
        if queued is None:
            attempt.skipped = "user_press_waiting"
            return
        attempt.queued = queued
        async with self._async_command_turn(
                queued, prepare=lambda: self._async_reads_before_frame(recheck)) as ready:
            caps, nonce, skip = ready
            if skip is not None:
                attempt.skipped = skip
                return

            # A newer press, or the auto-lock's spot ended, while this one's
            # status or nonce was being read: nothing has been built.
            self._check_spot(queued)
            if lock and self._jam_check == "ack":
                # A lock waiting behind one the lock answered `failure_0x01`:
                # not sent (owner, 2026-10-27, "4 skip"). A press made once
                # the check has read the bolt goes as usual.
                self.logs("command_skipped", command_id=command_id, action="lock",
                          rank=attempt.rank, reason="jam_check")
                attempt.skipped = "jam_check"
                return
            just = self._just_sent() if not autolock else None
            if just is not None and just[1] == lock:
                # The same command was just sent and is not settled yet -- its
                # confirm or confirm fallback still reading (owner, 2026-10-08
                # evening: "the same command that has just gone out is
                # skipped"). 7:42 AM that day: a second lock went out onto the
                # bolt the first had locked, and got no reply. Nothing is built
                # for this one. The auto-lock is not checked here: its spot has
                # exits of its own.
                self.logs("command_skipped", command_id=command_id,
                          action="lock" if lock else "unlock", rank=attempt.rank,
                          reason="just_sent", sent_command_id=just[2],
                          sent_s_ago=round(self._loop.time() - just[3], 2))
                attempt.skipped = "just_sent"
                return
            # From here the command is a sent one: it leaves its spot, and
            # nothing below returns to waiting.
            self._leave_queue(queued)
            self._command_seq += 1
            seq = self._command_seq
            attempt.seq = seq
            if command_id:
                keep_last(self._command_by_seq, seq, command_id, ACK_TIMES_KEEP)
            self._last_command_at = (self._loop.time(), datetime.now(timezone.utc))
            # A record of ours is numbered above the newest already read when
            # the frame leaves: the match's clock-free "after the send".
            cursor_at_send = self._cursor.event_id if self._cursor is not None else None
            self._effective_before = self._effective_command_at
            # Only a command that can move the bolt claims the Apple Home
            # broadcast's next step: one sent to a bolt already known to be
            # there -- an automation re-locking a locked door -- would make a
            # thumbturn after it read as ours.
            # The position the lock entity shows, before this command sets it
            # -- the announcement's flip included (review 2026-10-01): judged
            # against a stale read, a lock after an announced thumbturn
            # unlock would claim nothing, and its own burst would flip.
            known = (self.assumed_locked if self.assumed_locked is not None
                     else self.locked_now)
            if known is None or known != lock:
                self._effective_command_at = self._last_command_at[0]
            self._supersede_optimistic(lock, command_id)
            self.transition = LOCKING if lock else UNLOCKING
            self.unconfirmed = False
            self._fire()
            accepted = False
            # Why a frame that went out started no confirm of its own.
            unanswered = "error"
            # The lock answered and did not run it: refused (`0x02`), another
            # result, or an error frame. Settled, so not "just sent".
            answered_no = False
            try:
                started = time.monotonic()
                frame = frames.build(
                    caps.motor_opcode(), caps, self._creds,
                    lock=lock, access_code=self._creds.house_code,
                    **({"nonce": nonce} if caps.needs_nonce else {}),
                )
                self.logs("motor_sent", action="lock" if lock else "unlock",
                          frame_bytes=len(frame), opcode=f"0x{caps.motor_opcode():02X}",
                          trailer="nonce" if caps.needs_nonce else "timestamp",
                          command_id=command_id)
                # Why a written command gets no reply (2026-10-08, item 5):
                # what the link looked like, taken now and at the timeout.
                carrier = self._carrier_now()
                believed = ("locked" if known is True else "unlocked" if known is False
                            else None)
                board_before = self._sidecar_counts()
                written: list[bool] = []

                def on_written() -> None:
                    # **The one definition of "the frame left"** (K3b Part C,
                    # D4, 2026-10-13): every chunk's write has returned, so the
                    # radio has the frame. Everything that means "sent" is set
                    # here and nowhere earlier -- `_exchange` can raise
                    # `NotConnected` before a byte is written, and a frame
                    # refused before the write is a command never sent.
                    written.append(True)
                    attempt.sent = True
                    self._last_sent = (seq, lock, command_id, self._loop.time())
                    self._push_ack_seq = seq   # a push before the ack waits for it (`link_push`)
                    self.logs("motor_written", command_id=command_id,
                              seconds=round(time.monotonic() - started, 2),
                              chunks=-(-len(frame) // CHUNK), **carrier)
                    if not lock:
                        # An unlock, anyone's, ends the auto-lock -- armed or
                        # waiting in spot 2 -- here, at its frame, whatever the
                        # ack says. A lock ahead of it ends it only once
                        # accepted (below); refused or unanswered, it waits
                        # (owner, 2026-10-09).
                        self._autolock_unlock_sent(command_id)
                        self._nosensor_unlock_written(command_id)
                        if auto_unlock:
                            self._auto_unlock_sent()    # the flow's E5 mark
                    elif autolock:
                        self._autolock_frame_out()

                try:
                    raw = await self._exchange(frame, on_written=on_written)
                except (TimeoutError, LinkDroppedInFlight, *BLEAK_RETRY_EXCEPTIONS) as err:
                    # No reply, a write that failed part-way, or a link that
                    # dropped with the ACK outstanding. With the frame written
                    # it may have reached the lock, so the outcome is unknown;
                    # a write that raised before `on_written` is **not sent**
                    # (`written: false`, Part C): the bolt cannot have moved,
                    # so the position is not unknown. A plain `NotConnected`
                    # is the branch below, never "refused".
                    unanswered = "no_ack" if written else "not_sent"
                    if not attempt.held:
                        self.transition = None
                    if written:
                        self.unconfirmed = True
                    now = self._loop.time()
                    self.logs("motor_no_ack", error=type(err).__name__,
                              partial_bytes=len(self._buf),
                              seconds=round(time.monotonic() - started, 2),
                              written=bool(written), **carrier,
                              link_age_s=_ago(now, self._connected_at),
                              since_last_reply_s=_ago(now, self._last_notify_at),
                              previous_ack_s=_ago(now, self._last_ack_at),
                              commanded="locked" if lock else "unlocked",
                              bolt_believed=believed,
                              **({"sidecar": _counts_delta(board_before,
                                                           self._sidecar_counts(), now)}
                                 if board_before is not None else {}),
                              note=("outcome unknown; this call sends no second frame" if written
                                    else "nothing written; the command was not sent"))
                    self._fire()
                    if not written:
                        raise NotConnected(
                            "the write failed before the frame left; nothing was sent"
                        ) from err
                    raise LocklyError(
                        "no acknowledgement from the lock; the outcome "
                        "is unknown"
                    ) from err
                except NotConnected as err:
                    # The link was gone before a byte went out: nothing was
                    # sent, and the command ends `not_sent` (Part C). A drop
                    # with the frame out is `LinkDroppedInFlight`, above.
                    unanswered = "not_sent"
                    if not attempt.held:
                        self.transition = None
                    self.logs("motor_not_sent", error=type(err).__name__,
                              seconds=round(time.monotonic() - started, 2), **carrier)
                    self._fire()
                    raise

                try:
                    reply = self._classify(raw, caps.motor_opcode())
                    ack = parse_motor_ack(reply.plain)
                except (ProtoError, ReplyMismatch) as err:
                    # The frame went out and something came back that could
                    # not be read, or that belongs to another command. That is
                    # the timeout case with extra bytes: the outcome is unknown
                    # and has to be published as unknown, not left looking like
                    # nothing happened. The `finally` below would clear the
                    # transition on its own; it cannot know the frame was sent,
                    # so this is here.
                    if not attempt.held:
                        self.transition = None
                    self.unconfirmed = True
                    mismatch = isinstance(err, ReplyMismatch)
                    unanswered = "mismatch" if mismatch else "unreadable"
                    self.logs("motor_reply_mismatch" if mismatch else "motor_reply_unreadable",
                              error=type(err).__name__, reply_bytes=len(raw),
                              seconds=round(time.monotonic() - started, 2),
                              note="outcome unknown; this call sends no second frame")
                    self._fire()
                    raise LocklyError(
                        ("the lock answered for a different command" if mismatch
                         else "the lock answered but the reply could not be read")
                        + "; the outcome is unknown"
                    ) from err
                except LocklyError:
                    # An error frame for this command (an F3 on a stale nonce,
                    # a credential refusal): the lock answered, and did not
                    # run it.
                    answered_no = True
                    raise
                self._last_ack_at = self._loop.time()
                self.logs("motor_ack", seconds=round(time.monotonic() - started, 2),
                          **ack.to_log())
                self._ack_event = (seq, ack.event_id)
                attempt.ack_event_id = ack.event_id
                # Nothing is credited here: the ack's number is a hint, and
                # the record is matched when a read brings it in
                # (`_match_our_records`). An auto-lock round that names a
                # phone is Auto Unlock's lock-back (E5). Only a success ack
                # leaves a command waiting for a record: any other result
                # (`failure_0x..`, or the refusal) is a command the lock did
                # not run, which starts no confirm and so would never be
                # retired, and a read would credit it a stranger's record.
                if ack.accepted:
                    self._our_command_acked(
                        ack, seq=seq, command_id=command_id, pressed_by=pressed_by,
                        sent_utc=self._last_command_at[1], cursor_at_send=cursor_at_send,
                        bolt_at_send=known,
                        kind=(self._autolock_round_kind(pressed_by)
                              if autolock else OUR_AUTO_UNLOCK if auto_unlock
                              else OUR_LOCK if lock else OUR_UNLOCK))

                if ack.rejected:
                    unanswered = "rejected"
                    answered_no = True
                    # A refusal, not a report. The bolt did not move, but the
                    # position is treated as unknown and read once anyway.
                    self.transition = None
                    self.assumed_locked = None
                    self._fire()
                    try:
                        await self._async_read_status()
                    except READ_FAILURES as err:
                        # The refusal stands whatever the read does: a failed
                        # read here must not make the press look unsent and
                        # send the frame again (2026-10-27).
                        self.logs("rejected_read_failed", error=type(err).__name__)
                    raise CommandRejected(
                        "the lock refused the command (welcome mode is the known cause)"
                    )
                if lock and ack.result == JAM_ACK_RESULT:
                    # Our lock could not finish (Step JAM): nothing sends it
                    # again, and the bolt is read (`link_jam.py`). The log's 43
                    # for it never counts as locked.
                    unanswered = "jammed"
                    answered_no = True
                    if not attempt.held:
                        self.transition = None
                    self._lock_jammed_ack(seq, command_id, ack.to_log())
                    self._fire()
                    raise LockJammed(f"motor ACK reported {ack.to_log()['result_name']}")
                if not ack.accepted:
                    unanswered = "not_accepted"
                    answered_no = True
                    if not attempt.held:
                        self.transition = None
                    self._fire()
                    raise LocklyError(f"motor ACK reported {ack.to_log()['result_name']}")

                # Accepted. Publish the **commanded** direction -- never anything
                # read out of the ACK. There is no bolt position in a motor ACK;
                # reading one out of it is the bug that once published UNLOCKED
                # for a successful LOCK on a real front door.
                accepted = True
                self.assumed_locked = lock
                self.transition = None
                if lock and not autolock:
                    # One frame for both (`lock_sent_ahead`), still holding the
                    # radio, so no round can slip in behind it.
                    self._autolock_leave("lock_sent_ahead", by=command_id)
                self._fire()
            finally:
                # Refused, unanswered or unreadable: nothing moved, and the
                # Apple Home broadcast's next step is not this command's. An
                # earlier accepted command's still may be.
                attempt.ended = None if accepted else unanswered
                if not accepted:
                    self._effective_command_at = self._effective_before
                if answered_no and self._last_sent is not None and self._last_sent[0] == seq:
                    # A command the lock answered with a no is settled: pressing
                    # it again is a new command, not the same one still on its way.
                    self._last_sent = None
                if attempt.sent and not accepted and unanswered != "jammed":
                    # The frame went out and no confirm of its own will read
                    # the log: the confirm fallback's reads do (owner,
                    # 2026-10-08, item 8 -- the second lock at 7:43 AM got no
                    # reply, and nothing read the log until a push a minute
                    # later). Reads only; this call sends no second frame.
                    # A jam's reads are the jam check's (`link_jam.py`).
                    self._start_confirm_fallback(seq, lock, unanswered)
                # Nothing above is allowed to leave the entity stuck
                # mid-transition. Every intended exit already clears it,
                # but `_classify` and `parse_motor_ack` both raise, and
                # they sit between the assignment and every one of those
                # exits. A stranded transition shows "Locking..." on a
                # front door forever: nothing times it out, and no user
                # action clears it short of reloading the integration.
                # A held unlock's refused or unanswered attempt leaves it to the
                # loop (RT-39): shown through the gap, taken back at its end.
                keeps = attempt.held and (answered_no or unanswered in (
                    "no_ack", "not_sent", "mismatch", "unreadable"))
                if self.transition is not None and not keeps:
                    self.transition = None
                    self._fire()
                # A push that landed before the ack is judged now (`link_push`).
                self._judge_push_before_ack(seq)

        self._start_confirm(seq, lock)
