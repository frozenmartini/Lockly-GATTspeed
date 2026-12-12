"""A person's or an automation's press tries again (Step RT, Part U; owner,
2026-10-24: "if it's not success then you can try").

The motor (`link_motor.py` `_async_motor`, `_async_motor_once`) still sends **one
frame per call**. This module is the loop over it for the two presses:

* **An unlock** (`_async_unlock_attempts`) tries again inside the press, for
  the press's life (`COMMAND_LIFE_S` from the first attempt's issue, RT-31):
  refused or not sent -> again after a gap (`UNLOCK_RETRY_GAPS_S`, RT-32;
  0 after a `0x22` stale-nonce `F3`, whose next attempt reads `0x1E` first,
  RT-33); a frame out with no answer -> **read first**, and again only when
  the read says the bolt is still locked (RT-30). It stops for a real no
  (welcome mode), the sign-in, a second `F3` on a fresh nonce, a newer press,
  the life running out, the bolt known unlocked, or teardown. A late unlock
  when nobody is at the door is itself a door left unlocked, so the bound is
  the press's own life and nothing longer.
* **A lock** (`_async_lock_press`) makes its first try inside the press (and
  the `F3` resend at once), then hands anything short of an accepted ack to
  the lock-retry spot (`link_lockretry.py`, RT-20 (a)): the press returns with
  no error and the spot works on. An accepted lock press is registered so a
  confirm that gives up takes the spot too (RT-27).

Each attempt is a new command through `_async_motor` with every check it has
today; nothing here sends a frame, reads the lock, or calls a motor function
from an `except` handler. The attempts are one piece of work (`PRESS_ATTEMPTS`) so
the link is not let go between them. Every attempt is written
(`command_attempt`, RT-37) with the press's id, so a logs file can join a
press to its attempts.

Never imports `link.py` (RT-30): `LocklyLink` takes this in as a base. State
it reads and other parts write: `_last_sent`, `_bolt_read_utc`, `status`,
`optimistic_locked`, `assumed_locked`, `_operation_lock`, `_stopping`,
`_loop`. Host methods it calls: `_async_motor` (`link_motor.py`), `_async_read_status`
(`link_status.py`), `_async_connect_to_read` (`link_manager.py`), `_begin_work` /
`_end_work` (`link_manager.py`), `take_lock_retry_spot` / `register_lock_press`
(`link_lockretry.py`), `logs`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from homeassistant.core import callback

from .const import COMMAND_LIFE_S, UNLOCK_RETRY_GAPS_S
from .link_attempt import UNLOCKING, MotorAttempt
from .link_errors import (
    _LOGGER,
    READ_FAILURES,
    CommandExpired,
    CommandRejected,
    CredentialError,
    LockJammed,
    LocklyError,
    NotConnected,
    StaleNonceRefused,
    TransportRefused,
)
from .read_policy import next_gap

PRESS_ATTEMPTS = "command_attempts"
"""The work a press's attempts are, begun before the first and ended after the
last, so the manager does not let the link go between them."""

HELD_UNLOCK = UNLOCKING
"""The card's `transition` for an unlock (`link_attempt.UNLOCKING`). Held while
an unlock tries again (RT-39)."""

AGAIN_AFTER = frozenset({"refused", "not_sent"})
"""The attempt words that are tried again after a gap (RT-30)."""

NO_ANSWER = ("no_ack", "mismatch", "unreadable")
"""`MotorAttempt.ended` values meaning the frame left and nothing readable
came back: read first, never send again blind."""

UNLOCK_NO_LINE = frozenset({"replaced", "unlocked", "locked_since", "stopping", "error"})
"""The unlock press's ends that write no Radio line (rework #38): a newer
press, the bolt found unlocked by something else or a lock sent since,
teardown, and an unexpected failure (the logs files carry it)."""

SPOT_AFTER = frozenset({"refused", "not_sent", "expired", "no_answer"})
"""A lock press's not-success words that take a lock-retry spot; the word is
`take_lock_retry_spot`'s `after`."""


class UnlockNotDone(LocklyError):
    """The unlock's attempts ran out of the press's life without an accepted
    ack (RT-31): what the person is told, with the count and the last reason.
    `lock.py` turns it into the `unlock_not_done` message."""

    def __init__(self, tries: int, reason: str, seconds: float) -> None:
        super().__init__(f"not unlocked within {seconds:.0f} s after {tries} "
                         f"{'try' if tries == 1 else 'tries'}: {reason}")
        self.tries = tries
        self.reason = reason
        self.seconds = seconds


class PressAttempt(MotorAttempt):
    """What one attempt of a press did: a `MotorAttempt` (filled in by the
    motor as it goes) plus the two fields the loop needs, `stale_nonce` and
    `error`. For a press, `_async_press_attempt` sets three of the motor's
    fields: `held` (an unlock attempt of the loop that holds the card: its
    refusals leave it to the loop, RT-39), `loop` (an unlock attempt: the
    loop writes the Radio sensor's one line for the whole press, so the motor
    writes none for the attempt) and `life_from` (an unlock attempt after the
    first: the press's start, where its life counts from, RT-31)."""

    __slots__ = ("stale_nonce", "error")

    def __init__(self) -> None:
        super().__init__()
        self.stale_nonce = False
        """The refusal was a `0x22` `F3` on the status nonce: the next attempt
        reads `0x1E` first and goes at once (RT-33)."""
        self.error: Exception | None = None
        """What the motor raised, for the press to raise when the loop stops
        on it (RT-38), so the person sees today's message."""

    @property
    def command_id(self) -> str | None:
        """The attempt's own id, once it took its spot in the command line."""
        return None if self.queued is None else self.queued.command_id


class RetryMixin:
    """The attempts loop over the motor, for a person's or an automation's
    press. One part of `LocklyLink`."""

    # ── One attempt ───────────────────────────────────────────────────────

    async def _async_press_attempt(self, lock: bool, pressed_by: str | None,
                                   command: dict[str, Any] | None, press_id: str | None,
                                   n: int, life_from: float | None = None
                                   ) -> tuple[str, PressAttempt]:
        """One attempt of a press: one `_async_motor`, a new command through
        the same checks as the first. Returns one word for the loop, and the
        attempt (RT-30):

        - `accepted` -- the ack accepted; the confirm runs as today;
        - `refused` -- the lock answered no: an `F3` (`stale_nonce` set), a
          credential refusal not opening the sign-in, `F5`, a not-accepted
          result, any error frame for the command;
        - `not_sent` -- nothing left: the write failed before `on_written`,
          `NotSent`, the link gone before a byte went out;
        - `no_answer` -- the frame left and no readable ack came back;
        - `rejected` -- the refusal that is a real no (welcome mode);
        - `jammed` -- a lock answered `failure_0x01` (Step JAM);
        - `credential_sign_in` -- the refusal opened the sign-in;
        - `replaced` -- a newer press took its spot: nothing was sent;
        - `expired` -- its life ran out waiting for the link: nothing sent;
        - `skipped:<why>` -- the motor built nothing (`just_sent`, an
          automation behind a person's press);
        - `failed` -- any other failure before the frame left.

        Attempts after the first carry the press's id (`press_id`) and their
        number in `command`, so the motor's records carry both ids (RT-37).
        An unlock attempt after the first also carries the press's start
        (`life_from`): its wait for the link ends at the press's life, not at
        sixty seconds from its own start (RT-31).
        Anything that is not a `LocklyError` is left to raise as today.
        """
        attempt = PressAttempt()
        attempt.held = not lock    # an unlock's loop holds the card (RT-39); a lock's press does not
        attempt.loop = not lock    # and reports the press as one Radio line; a lock's tries each do
        attempt.life_from = life_from
        cmd = dict(command or {})
        if press_id is not None:
            cmd["press_id"] = press_id
            cmd["attempt"] = n
        try:
            await self._async_motor(lock=lock, pressed_by=pressed_by, command=cmd,
                                    attempt=attempt)
        except StaleNonceRefused as err:
            attempt.error, attempt.stale_nonce = err, True
            return "refused", attempt
        except CommandRejected as err:
            attempt.error = err
            return "rejected", attempt
        except LockJammed as err:
            attempt.error = err
            return "jammed", attempt
        except CredentialError as err:
            attempt.error = err
            return ("credential_sign_in" if err.sign_in else "refused"), attempt
        except CommandExpired as err:
            attempt.error = err
            return "expired", attempt
        except NotConnected as err:
            attempt.error = err
            return "not_sent", attempt
        except LocklyError as err:
            attempt.error = err
            if not attempt.sent:
                return "failed", attempt
            return ("no_answer" if attempt.ended in NO_ANSWER else "refused"), attempt
        if attempt.skipped == "replaced":
            return "replaced", attempt
        if attempt.skipped:
            return f"skipped:{attempt.skipped}", attempt
        return "accepted", attempt

    async def _async_unlock_attempt(self, pressed_by: str | None, command: dict[str, Any] | None,
                                    press_id: str | None, n: int,
                                    life_from: float | None = None) -> tuple[str, PressAttempt]:
        """One unlock attempt (`_async_press_attempt`); `life_from` is the
        press's start for an attempt after the first."""
        return await self._async_press_attempt(False, pressed_by, command, press_id, n, life_from)

    async def _async_lock_attempt(self, pressed_by: str | None, command: dict[str, Any] | None,
                                  press_id: str | None, n: int) -> tuple[str, PressAttempt]:
        """One lock attempt (`_async_press_attempt`)."""
        return await self._async_press_attempt(True, pressed_by, command, press_id, n)

    # ── The unlock's attempts ─────────────────────────────────────────────

    async def _async_unlock_attempts(self, pressed_by: str | None = None,
                                     command: dict[str, Any] | None = None) -> None:
        """A person's or an automation's unlock: attempts until one is
        accepted, inside the press's life (RT-30 to RT-34).

        The loop decides from each attempt's word:

        - `accepted` -> done; the confirm runs as today;
        - `refused`, `not_sent` -> again after the gap: 0 s after a
          stale-nonce `F3` (the next attempt reads `0x1E` first), else
          `UNLOCK_RETRY_GAPS_S[n-1]` (the last repeats); a gap that would end
          at or past the life is not begun (`stop:life_ended`);
        - a **second** stale-nonce `F3` in a row -> `stop:rejected`: the nonce
          was fresh, so the lock is refusing for another reason (RT-33);
        - `no_answer` -> a status read first (read again, 1 s then 2 s apart,
          only when the lock refused it as busy or garbled): unlocked -> `unlocked_by_read`
          (the entity is set by the read, as every status read sets it);
          still locked -> that frame is settled (`_settle_unanswered`) and the
          loop goes on after the gap; no read -> `stop:read_failed`, the
          confirm fallback reading on as today;
        - anything else -> `stop:<word>`.

        Before every attempt and every gap: teardown, the life (60 s from the
        first attempt's issue), and the bolt known unlocked since the press
        (a read, a push, a log record or a burst's flip) end it.

        What the press raises (RT-38, `_attempts_end`): `UnlockNotDone` after
        the life; the motor's own error for a real no, the sign-in, an
        expired wait, a failed read and the rest; nothing for a newer press, a
        skipped attempt, or a bolt found unlocked.
        """
        n = 0
        press_id: str | None = None
        start = 0.0
        since = datetime.now(timezone.utc)
        stale_run = 0
        mark = self._command_seq
        rank = "user"
        final = "error"
        word: str | None = None
        attempt: PressAttempt | None = None
        self._begin_work(PRESS_ATTEMPTS)
        # RT-39: "Unlocking…" is held from the first attempt's issue to the
        # loop's end -- one count of `_press_pending` kept for the whole run,
        # so no attempt's `_press_ended` takes it back, and shown again in a
        # gap where an attempt or a read cleared it. Released in the `finally`.
        self._press_hold_begin()
        try:
            while True:
                n += 1
                word, attempt = await self._async_unlock_attempt(
                    pressed_by, command, press_id, n, start if n > 1 else None)
                if n == 1:
                    start = attempt.issued
                    press_id = attempt.command_id
                    rank = attempt.rank
                # Our own frames are not newer presses: the mark is taken as
                # the attempt returns, before any read or gap (RT-30).
                mark = self._command_seq
                stale = word == "refused" and attempt.stale_nonce
                stale_run = stale_run + 1 if stale else 0
                fields: dict[str, Any] = {"attempt_id": attempt.command_id}
                wait = 0.0
                if word == "accepted":
                    nxt = "confirm"
                elif word == "no_answer":
                    locked = await self._async_attempt_read(
                        fields,
                        stop=lambda: self._attempts_stop(start, since, mark, rank))
                    if locked is False:
                        nxt = "unlocked_by_read"
                    elif locked is None:
                        nxt = ((self._attempts_stop(start, since, mark, rank)
                                if fields.get("read") == "stopped" else None)
                               or "stop:read_failed")
                    else:
                        # The frame did not move the bolt: settled, so the
                        # next attempt is a new command, not "just sent".
                        self._settle_unanswered(attempt)
                        nxt = self._attempts_stop(start, since, mark, rank) or "retry"
                elif stale and stale_run >= 2:
                    nxt = "stop:rejected"
                elif word in AGAIN_AFTER:
                    nxt = self._attempts_stop(start, since, mark, rank) or "retry"
                else:
                    nxt = f"stop:{word}"
                if nxt == "retry":
                    if not stale:
                        wait = UNLOCK_RETRY_GAPS_S[min(n - 1, len(UNLOCK_RETRY_GAPS_S) - 1)]
                        if self._loop.time() + wait - start >= COMMAND_LIFE_S:
                            nxt = "stop:life_ended"
                    if nxt == "retry":
                        fields["wait_s"] = wait
                self.logs("command_attempt", command_id=press_id, action="unlock", n=n,
                          outcome=word, next=nxt,
                          seconds=round(self._loop.time() - start, 2), **fields)
                if nxt in ("confirm", "unlocked_by_read"):
                    final = nxt
                    return
                if nxt != "retry":
                    final = nxt[5:]
                    self._attempts_end(nxt, n, attempt)
                    return
                self._press_hold_show(press_id)
                if wait:
                    await asyncio.sleep(wait)
                    stop = self._attempts_stop(start, since, mark, rank)
                    if stop is not None:
                        self.logs("command_attempt", command_id=press_id, action="unlock", n=n,
                                  outcome="gap", next=stop,
                                  seconds=round(self._loop.time() - start, 2))
                        final = stop[5:]
                        self._attempts_end(stop, n, attempt)
                        return
        finally:
            self._unlock_press_radio(final, word, attempt, start, press_id)
            try:
                self._press_hold_end(final, press_id)
            finally:
                await self._end_work(PRESS_ATTEMPTS)

    @callback
    def _unlock_press_radio(self, final: str, word: str | None, attempt: PressAttempt | None,
                            start: float, press_id: str | None) -> None:
        """The unlock press's one Radio line, at its end, with the total time
        from its first attempt's issue (rework #38). A confirm or a read that
        found the bolt unlocked is success; a press that ended with nothing to
        say (`UNLOCK_NO_LINE`, a skipped attempt, an unexpected error) writes
        none; any other end takes the last attempt's word."""
        try:
            if attempt is None or final in UNLOCK_NO_LINE or final.startswith("skipped"):
                return
            outcome = "accepted" if final in ("confirm", "unlocked_by_read") else word
            self._note_command_radio(False, outcome, self._loop.time() - start,
                                     radio=attempt.radio, command_id=press_id)
        except Exception:  # noqa: BLE001 - a sensor line must never stop the press's end
            _LOGGER.debug("%s: Radio line not written", self.name, exc_info=True)

    @callback
    def _attempts_stop(self, start: float, since: datetime, mark: int, rank: str) -> str | None:
        """Why the attempts must stop before another, or None: teardown, the
        press's life, a newer press, the bolt known unlocked since the press.

        A newer press (RT-30's `CommandReplaced`, whenever it arrives): another
        frame was built since `mark` (a person's or an automation's, the
        auto-lock's, the lock-retry spot's -- ours are marked as each attempt
        returns), or a press of another sender waits in spot 1. When the
        newest frame out was a lock (`_last_sent`), it ends as
        `stop:locked_since`: an unlock is never sent over a lock sent after
        the person pressed it. Any newer frame ends the loop either way."""
        if self._stopping:
            return "stop:stopping"
        if self._loop.time() - start >= COMMAND_LIFE_S:
            return "stop:life_ended"
        if self._command_seq != mark:
            sent = self._last_sent
            return ("stop:locked_since" if sent is not None and sent[0] == self._command_seq
                    and sent[1] is True else "stop:replaced")
        waiting = self._queued
        if waiting is not None and (waiting.rank == "user" or rank != "user"):
            return "stop:replaced"
        if self._bolt_unlocked_since(since):
            return "stop:unlocked"
        return None

    @callback
    def _bolt_unlocked_since(self, since: datetime) -> bool:
        """The bolt known unlocked by something newer than the press: a
        burst's flip (`optimistic_locked`), or a read, push or log record
        written since the press (`status.locked` with `_bolt_read_utc`).
        Not `assumed_locked`: it may be left over from before the press, and
        an accepted unlock of anyone's since the press already ends the loop
        as a newer frame (`stop:replaced`) or as ours (`confirm`) (2026-10-27)."""
        if self.optimistic_locked is False:
            return True
        read = self._bolt_read_utc
        return (read is not None and read >= since
                and self.status is not None and self.status.locked is False)

    async def _async_attempt_read(self, fields: dict[str, Any],
                                  stop: Callable[[], str | None] | None = None) -> bool | None:
        """A frame left and no answer came: read the bolt before anything
        else (owner: "read first then try again"). Connects for the read if
        the link dropped. Returns the bolt as read, or None when no read
        answered -- which does not say "still locked". What it found goes
        into the attempt's record (`fields`).

        A read the lock refused as busy or garbled (`TransportRefused`: a
        credential code inside the busy band, or `F5`) is read again,
        `read_policy`'s `attempt_read` gaps apart (owner, 2026-10-27):
        it comes about a second after our own frame, when the lock is
        expected to say busy, and a read sends no unlock. `stop` is asked
        before each read after the first; a reason ends the reads with
        `read: stopped`. Any other failure, or no link, ends them at once."""
        k = 1
        while True:
            try:
                if not await self._async_connect_to_read("unlock_attempt"):
                    fields["read"] = "no_link"
                    return None
                async with self._operation_lock:
                    status = await self._async_read_status(trigger="unlock_attempt")
            except READ_FAILURES as err:
                fields["read"] = "failed"
                fields["read_error"] = type(err).__name__
                gap = next_gap("attempt_read", k) if isinstance(err, TransportRefused) else None
                if gap is None:
                    return None
                await asyncio.sleep(gap)
                if stop is not None and stop() is not None:
                    fields["read"] = "stopped"
                    return None
                k += 1
                fields["reads"] = k
                continue
            fields["read"] = "locked" if status.locked else "unlocked"
            fields.pop("read_error", None)
            return status.locked

    @callback
    def _settle_unanswered(self, attempt: MotorAttempt) -> None:
        """A read newer than the attempt's unanswered frame says the bolt is
        still locked (owner, 2026-10-13: "read first then try again"): that
        frame's outcome is known -- the bolt did not move
        -- so it is settled as a frame the lock answered no to is
        (`_async_motor_once`'s `answered_no`), and the next attempt is a new
        command, not "the same one still on its way" (`just_sent`). Only the
        attempt's own frame; the just-sent rule stands for everything else.
        The confirm fallback's reads run on, and the next command ends them."""
        if self._last_sent is not None and self._last_sent[0] == attempt.seq:
            self._last_sent = None

    def _attempts_end(self, stop: str, tries: int, attempt: PressAttempt) -> None:
        """The loop stopped short of an accepted ack: what the press raises
        (RT-38). `stop:life_ended`, or an attempt after the first that
        expired -> `UnlockNotDone` with the count and the last reason; a newer press, a skipped attempt or a bolt found unlocked
        -> nothing; everything else -> the motor's own error (a real no, the
        sign-in, an expired wait, a failed read), so the person sees today's
        message. Returns when nothing is raised."""
        if stop == "stop:life_ended" or (stop == "stop:expired" and tries > 1):
            # A later attempt that outlived the press's life waiting for the
            # link: the press made tries before it, so it ends as one that
            # ran out of life, not "nothing was sent" (2026-10-27). A first
            # attempt's expiry keeps `CommandExpired`, which is true.
            reason = str(attempt.error) if attempt.error is not None else (
                attempt.ended or attempt.skipped or "not accepted")
            raise UnlockNotDone(tries, reason, COMMAND_LIFE_S) from attempt.error
        if stop in ("stop:replaced", "stop:unlocked", "stop:locked_since") or stop.startswith("stop:skipped:"):
            return
        if attempt.error is not None:
            raise attempt.error
        if stop == "stop:stopping":
            raise NotConnected("the link is stopping; nothing more was sent")
        raise LocklyError(f"the command ended without an accepted answer ({stop[5:]})")

    # ── The lock press ────────────────────────────────────────────────────

    async def _async_lock_press(self, pressed_by: str | None = None,
                                command: dict[str, Any] | None = None) -> None:
        """A person's or an automation's lock (RT-36, RT-20 (a), RT-27): the
        first try inside the press, the `0x22` stale-nonce resend at once
        (RT-33), then the hand-over.

        - `accepted` -> the press is registered (`register_lock_press`) so a
          confirm that gives up takes the spot, and the press returns at the
          ack as today;
        - `refused` with `stale_nonce` -> attempt 2 at once; a second `F3`
          is a refusal like any other and goes to the spot;
        - `rejected` (welcome mode), `credential_sign_in` -> raise as today,
          no spot;
        - `jammed` (`failure_0x01`, Step JAM) -> return with no error and no
          spot: nothing sends the lock again, and the entity shows Jammed
          (`link_jam.py`);
        - `replaced`, `skipped:<why>` -> return as today, nothing sent;
        - `refused`, `not_sent`, `expired`, `no_answer` -> the lock-retry
          spot (`take_lock_retry_spot`): `taken` or `joined` -> return with
          no error, the spot works on; `skipped` or `stopping` -> raise as
          today;
        - `failed` (a failure before the frame RT-20 does not name) -> raise
          as today.
        """
        n = 1
        # Who pressed, for the spot's tag and its row (RT-26): the name the
        # entity passes, else the command's user.
        by = pressed_by if pressed_by is not None else (command or {}).get("user")
        self._begin_work(PRESS_ATTEMPTS)
        try:
            word, attempt = await self._async_lock_attempt(pressed_by, command, None, 1)
            press_id = attempt.command_id
            start = attempt.issued
            if word == "refused" and attempt.stale_nonce:
                self.logs("command_attempt", command_id=press_id, action="lock", n=1,
                          outcome=word, next="retry", wait_s=0.0,
                          seconds=round(self._loop.time() - start, 2),
                          attempt_id=attempt.command_id)
                n = 2
                word, attempt = await self._async_lock_attempt(pressed_by, command, press_id, 2)
            if word == "accepted":
                nxt = "confirm"
            elif word in SPOT_AFTER and not self._stopping:
                nxt = "spot"
            else:
                nxt = f"stop:{word}"
            fields: dict[str, Any] = {}
            if nxt == "spot":
                result = self.take_lock_retry_spot(
                    press_id, by, word,
                    seq=attempt.seq if attempt.sent else None)
                fields["spot"] = result
            self.logs("command_attempt", command_id=press_id, action="lock", n=n, outcome=word,
                      next=nxt, seconds=round(self._loop.time() - start, 2),
                      attempt_id=attempt.command_id, **fields)
            if nxt == "confirm":
                if attempt.seq is not None:
                    self.register_lock_press(attempt.seq, press_id, by)
                return
            if nxt == "spot" and fields["spot"] in ("taken", "joined"):
                return
            if word in ("replaced", "jammed") or word.startswith("skipped:"):
                return
            if attempt.error is not None:
                raise attempt.error
            raise LocklyError(f"the command ended without an accepted answer ({word})")
        finally:
            await self._end_work(PRESS_ATTEMPTS)
