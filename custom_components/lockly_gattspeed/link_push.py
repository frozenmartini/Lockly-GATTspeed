"""The lock's Wi-Fi push, as the link sees it: our own command confirmed by
it.

A lock with Wi-Fi tells the vendor's cloud each time its bolt moves, and the
cloud passes that on as a push (`cloud_push.py`). Our own lock or unlock
pushes like any other, about half a second after its ack. When it comes, the
confirm need not wait for the lock's log to know the bolt: the push says the
bolt went where we asked (Step W2, 2026-10), and the command's automation
event is fired at once from our own command log
(`link_console._fire_command_event`, rework #62). The confirm still sends its
one `0x94` at the end of its first pause, for the Logbook row. It is one
part of `LocklyLink`, which takes it in as a base class; the connection
object is in `link.py`.

**Nothing here sends anything to the lock, retries anything or asks for a
read.** A push confirm changes no timing: the confirm's first pause is the
same whether or not a push is expected (owner, 2026-11-22).

**A push that fits an older command of ours still waiting** is that
command's, before the newest command judges it (`_offer_to_older`, with the
console's offer, `link_console._offer_push_to_ours`). **A push that confirmed
nothing** is the console's (`link_console.push_action`): an older command of
ours still waiting, or someone else's action. So is the
record that later arrives for a change a push already showed
(`link_console._take_records`).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from homeassistant.core import callback

from .activity import OUR_COMMAND_TYPES, bolt_locked
from .const import ACK_TIMES_KEEP, READ_BUSY_S
from .link_manager import RELEASE_READS
from .our_records import PendingCommand


class PushMixin:
    """The push confirm, and push as a way to have a Logbook.

    State it owns: `_push_before_ack`, `_push_ack_seq` (set at the
    frame's write), `_settled_seq`, `_relock_push_seq`, `_push_wanted`,
    `_push_heard`, `_push_heard_saver`. `_init_push()` (one call in
    `LocklyLink.__init__`) makes all of them but `_push_ack_seq` and
    `_settled_seq`, which are made in `LocklyLink.__init__`.

    State it reads and other parts write: `_command_seq`, `_confirmed_seq`,
    `_ack_event`, `_our_pending`, `_our_matched`, `_last_command_at`,
    `_last_ack_at`, `_command_by_seq`, `status`,
    `assumed_locked`, `eligibility`; and `logs`, `logbook` and `_fire`,
    which every part uses.

    `_bolt_push_at` (loop time of the last push that moved the bolt, for the
    busy band, `_read_busy_since`) is its own, set by `_init_push()`.
    """

    def _init_push(self) -> None:
        """The state this part owns (one call in `LocklyLink.__init__`)."""
        self._relock_push_seq: int | None = None
        """The unlock command whose push armed the watch (`link_push`): its
        matched record does not arm it again (W2-14)."""
        self._bolt_push_at: float | None = None
        """Loop time of the last push that moved the bolt, for the busy band
        (`link_push._read_busy_since`, Step RT RT-13)."""
        self._push_before_ack: tuple[int, bool, Any, bool | None, float] | None = None
        """(command sequence, locked, event code, bolt before, loop time): a
        push that landed between the send and the ack, judged at the ack."""
        self._push_wanted = False
        """The push listener was started (`link_push.set_push_wanted`)."""
        self._push_heard = False
        """A push that moved the bolt has been heard, now or before a
        restart (`link_push._note_push_heard`, `restore_push_heard`)."""
        self._push_heard_saver: Callable[[], None] | None = None
        """How the first such push is kept (`link_push.set_push_heard_saver`)."""

    # ── Push as a way to have a Logbook (rework #12) ───────────────────────

    @property
    def push_wanted(self) -> bool:
        """The push listener was started (`_LiveOptions.async_start_push`,
        whose own gate decides). Stays True until the option is switched off
        or a start finds it may not run, whether or not the session is up.
        Never persisted: setup's start sets it again."""
        return self._push_wanted

    @property
    def push_heard(self) -> bool:
        """The lock has sent at least one report over its Wi-Fi push that
        moved the bolt: the app's notifications are on. A repeat of the
        position it already had does not count. Kept across a restart (`CONF_PUSH_HEARD`,
        `restore_push_heard`) and never cleared."""
        return self._push_heard

    @callback
    def set_push_wanted(self, on: bool) -> None:
        """The listener was started (True) or the option switched off
        (False). The Logbook follows (`logbook_eligibility`)."""
        on = bool(on)
        if on == self.push_wanted:
            return
        self._push_wanted = on
        self.eligibility.changed()

    @callback
    def restore_push_heard(self, saved: Any) -> None:
        """Setup: the report heard before the restart. Before the first
        Logbook answer is written, so it tells no one."""
        self._push_heard = saved is True

    def set_push_heard_saver(self, save: Callable[[], None] | None) -> None:
        """How the first report is kept (`__init__._push_heard_saver`)."""
        self._push_heard_saver = save

    @callback
    def _note_push_heard(self) -> None:
        """A report that moved the bolt arrived (`link_console.apply_push`).
        The first is saved, written down and may give the lock its Logbook;
        every later one does nothing."""
        if self.push_heard:
            return
        self._push_heard = True
        save = self._push_heard_saver
        if save is not None:
            try:
                save()
            except Exception as err:  # noqa: BLE001 - the Logbook still follows for this run
                self.logs("push_heard_saved", saved=False, error=type(err).__name__)
            else:
                self.logs("push_heard_saved", saved=True)
        self.eligibility.changed()

    # ── The push confirm ───────────────────────────────────────────────────

    def _pending_for(self, seq: int) -> PendingCommand | None:
        """The pending entry of command `seq`, if it is still waiting for its
        record (an accepted ack left it; a read has not matched it yet)."""
        return next((e for e in reversed(self._our_pending) if e.seq == seq), None)

    def _awaiting_ack(self, seq: int) -> bool:
        """Command `seq`'s frame has left (`motor_written`) and its motor
        exchange has not ended: no ack yet. The exchange's end always judges
        what was kept (`_judge_push_before_ack`), so nothing kept is left
        behind by a command that never got an ack."""
        ack = self._ack_event
        return (self._push_ack_seq == seq
                and (ack is None or ack[0] != seq))

    @staticmethod
    def _push_moves_for(commanded: bool, locked: bool, event_code: Any,
                        was: bool | None) -> bool:
        """DECISIONS W2-12: the push changed the bolt (`was is not locked`:
        a snapshot or a repeat never confirms), to the commanded direction
        (`commanded`: True for a lock), with an app lock/unlock type moving
        that way (the kind test of `our_records._eligible`: a keypad or
        thumbturn push is someone else's)."""
        return (was is not locked and locked is commanded
                and event_code in OUR_COMMAND_TYPES and bolt_locked(event_code) is commanded)

    @callback
    def _push_confirm(self, locked: bool, event_code: Any, was: bool | None) -> bool:
        """A `lock` push arrived (`apply_push`, after `_set_bolt`). Returns
        whether it was taken: by an older command of ours still waiting
        (`_offer_to_older`), or as the confirm of our current command
        (`_settle_push_confirmed`).

        The older commands are offered it first: a push that fits one is
        that command's, before it is the newest's (ALGORITHM rule 2, LC-97s).
        One that lands between the send and the ack is kept
        (`_push_before_ack`) and judged at the ack in the same order
        (`_judge_push_before_ack`).

        A link that is stopping takes no push as a confirm (review #1): the
        waiting list it saves on the way out still holds the command as not
        written. The bolt was set all the same."""
        if self._stopping:
            return False
        seq = self._command_seq
        if self._confirmed_seq == seq:
            return False
        if self._awaiting_ack(seq):
            self._keep_push_for_ack((seq, locked, event_code, was, self._loop.time()))
            return False
        if self._offer_to_older(seq, locked, event_code, was,
                                datetime.now(timezone.utc)):
            return True
        entry = self._pending_for(seq)
        if entry is None or not self._push_moves_for(entry.locked, locked, event_code, was):
            return False
        self._settle_push_confirmed(seq, locked, event_code, self._seconds_since_ack())
        self._note_push_relock(seq, locked, was)
        self._fire_command_event(entry, event_code)
        return True

    def _offer_to_older(self, seq: int, locked: bool, event_code: Any,
                        was: bool | None, at: datetime) -> bool:
        """A push that moved the bolt, offered to our commands older than
        command `seq` (the newest) still waiting, oldest first, with LC-23b's
        candidates and bounds (`link_console._offer_push_to_ours`), before
        command `seq` judges it. Whether one took it. `at` is when the push
        arrived."""
        code = (event_code if isinstance(event_code, int)
                and not isinstance(event_code, bool) else None)
        if code is None or was is None or was is locked:
            return False
        return self._offer_push_to_ours(bool(locked), code, at, before_seq=seq)

    def _keep_push_for_ack(self, new: tuple) -> None:
        """Keep a push for the ack of the command now out. The slot holds one:
        a second push before the same ack keeps whichever could confirm the
        command (`_push_moves_for` against the direction the frame asked,
        `_last_sent`), the newer when both or neither could, and the other is
        someone else's action now (`_push_aside`), stamped when it arrived
        (review Rv P3-2, 2026-10-17)."""
        old = self._push_before_ack
        if old is None or old[0] != new[0]:
            self._push_before_ack = new
            return
        keep, aside = new, old
        if self._could_confirm(old) and not self._could_confirm(new):
            keep, aside = old, new
        self._push_before_ack = keep
        self._push_aside(aside)

    def _could_confirm(self, held: tuple) -> bool:
        sent = self._last_sent
        if sent is None or sent[0] != held[0]:
            return False
        _, locked, event_code, was, _ = held
        return self._push_moves_for(sent[1], locked, event_code, was)

    def _push_aside(self, held: tuple) -> None:
        """A kept push that confirmed nothing: if it moved the bolt, it is
        someone else's, its push action as it would have had at once,
        stamped when it arrived. One that came with no position known (no
        status read answered since the start) fires nothing, as the same
        push arriving outside the ack's wait does (review #10): it was only
        set on the bolt."""
        _, locked, event_code, was, at = held
        if was is None or was is locked:
            return
        self.push_action(locked, event_code, self._arrived_utc(at))

    def _arrived_utc(self, at: float | None) -> datetime:
        """When a kept push arrived (`at`, loop time), on our clock."""
        return datetime.now(timezone.utc) - timedelta(
            seconds=max(0.0, self._loop.time() - at) if at is not None else 0.0)

    def _push_held_for_ack(self) -> bool:
        """A push is kept for the ack of the command now out."""
        held = self._push_before_ack
        return held is not None and held[0] == self._command_seq

    @callback
    def _judge_push_before_ack(self, seq: int) -> None:
        """The motor exchange of `seq` ended (the ack site's `finally`): a
        push kept for it is judged now, with `_push_confirm`'s test and
        order: first offered to our older commands still waiting
        (`_offer_to_older`, LC-97s), then judged by command `seq`. One that
        confirms nothing, and moved the bolt, is someone else's: its push
        action, as it would have had at once, stamped when it arrived."""
        if self._push_ack_seq == seq:
            self._push_ack_seq = None
        held = self._push_before_ack
        if held is None or held[0] != seq:
            return
        self._push_before_ack = None
        if self._stopping:
            # A stopping link writes no change (review #1, as `_push_confirm`).
            return
        _, locked, event_code, was, at = held
        if self._offer_to_older(seq, locked, event_code, was, self._arrived_utc(at)):
            return
        entry = self._pending_for(seq) if self._confirmed_seq != seq else None
        if entry is not None and self._push_moves_for(entry.locked, locked, event_code, was):
            ack_at = self._last_ack_at
            seconds = (round(at - ack_at, 2) if at is not None and ack_at is not None
                       else 0.0)
            # The ack published the commanded direction after the push had
            # set the bolt (`assumed_locked`): the bolt is known now, before
            # the settle's one entity update (review Rv P3-5).
            if self.status is not None and self.status.locked is locked:
                self.assumed_locked = None
            # Its one entity update is the event's (`_fire_command_event`,
            # which always fires): the settle does not fire too (LC-97d).
            self._settle_push_confirmed(seq, locked, event_code, seconds, fire=False)
            self._note_push_relock(seq, locked, was)
            self._fire_command_event(entry, event_code)
            return
        self._push_aside(held)

    # ── The burst's read, at an auto-lock round's end ──────────────────────

    def _release_read_to_come(self) -> bool:
        """An Apple Home burst's read is still to come or running: deferred
        behind a confirm, reading now, or waiting for its retry. An auto-lock
        round ending with it still to come lets go after that read (plan B
        DO-1, `_release_after_read`)."""
        return (self._log_read_deferred in RELEASE_READS
                or (self._log_read_pending and self._log_read_trigger in RELEASE_READS)
                or (self._log_retry_timer is not None
                    and self._log_retry_trigger in RELEASE_READS))

    # ── The busy band (Step RT, RT-13) ───────────────────────────────────────

    def _note_bolt_push(self) -> None:
        """A push moved the bolt, or came with no position known to compare
        with (`apply_push`, review #9): the lock is busy with that change for
        `READ_BUSY_S`, as it is after our own motor frame."""
        self._bolt_push_at = self._loop.time()

    def _read_busy_since(self) -> dict[str, float | None] | None:
        """Seconds since our last motor frame and since the last push that
        moved the bolt, when either is within `READ_BUSY_S` (`_classify`
        reads a read's credential refusal inside it as busy); None outside.
        The motor's stamp is `_last_command_at`, taken as its frame is
        built."""
        now = self._loop.time()
        command = self._last_command_at
        since_motor = None if command is None else now - command[0]
        since_push = None if self._bolt_push_at is None else now - self._bolt_push_at
        # Judged on the raw seconds and rounded only for the record, so the
        # band ends at `READ_BUSY_S` exactly (2026-10-27).
        if not any(s is not None and s <= READ_BUSY_S for s in (since_motor, since_push)):
            return None
        return {"since_motor_s": None if since_motor is None else round(since_motor, 2),
                "since_push_s": None if since_push is None else round(since_push, 2)}

    def _seconds_since_ack(self) -> float:
        ack_at = self._last_ack_at
        return 0.0 if ack_at is None else round(self._loop.time() - ack_at, 2)

    def _note_push_relock(self, seq: int, locked: bool, was: bool | None) -> None:
        """The push's `_set_bolt` armed the hardware auto-lock watch for this
        unlock (it moved the bolt to unlocked on a known status): the record
        matched to it later does not arm it again (W2-14)."""
        if not locked and was is not None:
            self._relock_push_seq = seq

    def _relock_armed_by_push(self, record: int) -> bool:
        """Whether `record` is the matched record of the unlock whose push
        already armed the hardware auto-lock watch."""
        seq = self._relock_push_seq
        return seq is not None and self._our_matched.get(seq) == record

    def _settle_push_confirmed(self, seq: int, lock: bool, event_code: Any,
                               seconds: float, *, fire: bool = True) -> None:
        """Command `seq` confirmed by its push (DECISIONS W2-13): the bolt is
        already set (`_set_bolt`, source `push`). The confirm is settled
        (`_confirmed_seq`), so no `command_unconfirmed` and no fallback;
        written once per command (`_settled_seq`): a log confirm landing
        after it, or the fallback's, writes nothing again. The confirm's
        first pause is not cut short: it runs its full length, and one
        `0x94` then brings the record for the row (rework #62). The
        pending entry is kept, so that read still credits the record.
        `fire=False` where the event fired right after it updates the
        entities (`_judge_push_before_ack`)."""
        self._confirmed_seq = seq
        self._settled_seq.add(seq)
        while len(self._settled_seq) > ACK_TIMES_KEEP:
            self._settled_seq.discard(min(self._settled_seq))
        self.unconfirmed = False
        self.logs("confirmed", attempts=0, via="push", seconds=seconds,
                  locked=lock, event_code=event_code)
        self._logbook_write("command_confirmed",
                            command_id=self._command_by_seq.get(seq),
                            locked=lock, event_id=None, seconds=seconds, via="push")
        if fire:
            self._fire()
