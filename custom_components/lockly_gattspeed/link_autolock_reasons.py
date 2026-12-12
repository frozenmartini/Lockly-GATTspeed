"""The Home Assistant auto-lock and the two moments that move it at once: an
Apple Home burst, and the lock heard again after a silence.

The owner, 2026-10-09 (`plans/radio-fallback-and-queue.md` § 12.1, § 12.7):
*"use the burst as optimistic state ... and remove the auto lock if the auto
lock is in its command line spot and the burst showing."* The pause that held
the auto-lock for a burst's read "wasn't my design at all", and is gone.

**A burst ends the auto-lock, either way** (§ 12.7), while it waits -- its
delay running, or its spot taken (a round running, or its back-off):

* **showing locked** -- removed at once (`autolock_cancelled` during the
  delay, `autolock_left` in the spot, `reason: burst_locked`). No read before
  the auto-lock, ever ("fast and snappy");
* **showing unlocked** -- someone unlocked (Apple Home, a thumbturn), and any
  unlock ends the auto-lock (owner, 2026-10-09: an unlock not sent through us
  is "no different than user press"): `reason: burst_unlocked`. The next door
  close arms a new one.

**A burst never makes the auto-lock send.** Our own command's burst never
gets here: the trigger keeps it as `own_command` (`homekit_trigger.py`).

**Called back** (`autolock_callback`). After a burst showing locked removed
it, the burst's confirm read decides: a read saying unlocked -- the flip was
wrong -- calls the auto-lock back (`read_conflicts`), and so does a read that
fails (`read_failed`), or no read settling the flip within
`OPTIMISTIC_MAX_S` (`unsettled`; owner, 2026-10-09: a door left unlocked is
worse than a second lock frame). Called back is put back where it was: one
removed during its delay waits out the rest of that delay (its own deadline,
never sooner); one removed from its spot takes a new spot, round 0 at once.
Either way the removed one's unlock boundary goes with it -- an unlock not
ours stamped since its close or its spot ends it -- and the flip is set aside
if it was never read. One call-back per burst: this file makes no read of its
own, and a newer burst re-ties it (locked) or drops it (unlocked). It goes
only with the door still shut, the contact answering and the auto-lock still
on.

**Tried on a reason** (decided with the owner, 2026-10-08 and 2026-10-09:
the lock heard advertising again is a reason to try at once). While the spot
waits -- on its back-off, or after its last round -- the lock **heard again after
a silence** makes a round go at once, on every lock, not only Apple Home ones.
Heard by any radio of Home Assistant's, through the lock's heartbeat
(`lock_heartbeat.py`, Step W3: every radio, one packet counted once, a burst
never). The silence is
`AUTOLOCK_HEARD_GAP_S` (`const.py`): no radio has heard the lock for that long. Three things keep it from becoming a loop:

* **one try per silence -> heard**, so a lock that keeps advertising is
  tried once;
* **the silence must be the lock's own.** A connected lock does not
  advertise, so a silence with a connection of ours up or being made during
  it -- the held link, a round's, a read's, a confirm's -- does not count;
* **a slow back-off between reasons**, so it never stops (decided with the
  owner, 2026-10-08). The first try goes at once; after a
  try on a reason the next one waits at least the next step of the same
  5 s-doubling schedule (`AUTOLOCK_BACKOFF_S`), counted apart from the timed
  rounds and staying at the last step. A lock heard now and then by a far
  radio is tried at that pace, not every few seconds.

A try on a reason uses up no timed step: the timed rounds go on between them
on their own schedule, and tries on a reason go on after the last timed one
("it keeps trying"). One that comes while a round runs does nothing.

It is one part of `LocklyLink`, which takes it in as a base class. **Nothing
here builds or sends a frame**: a round it starts is the spot's own round
(`link_autolock.py`), one `_async_motor(lock=True, autolock=True)` call.
"""

from __future__ import annotations

from datetime import datetime

from homeassistant.components import bluetooth
from homeassistant.core import callback

from .const import AUTOLOCK_BACKOFF_S, AUTOLOCK_HEARD_GAP_S, AUTOLOCK_HEARD_SAMPLE_S, LOCK_RETRY
from .link_autolock import _utc_iso

_NEVER = float("-inf")
"""The quiet mark when the heartbeat has heard nothing yet: any hearing
is then a hearing after the silence."""

class AutolockCallback:
    """A burst showing locked removed the auto-lock: what calls it back."""

    __slots__ = ("flips", "during", "autolock_id", "since", "saved", "unlocks_since", "due",
                 "tag")

    def __init__(self, flips: int, during: str, autolock_id: str | None,
                 since: float, saved: bool, unlocks_since: datetime | None = None,
                 due: float | None = None, tag: dict | None = None) -> None:
        self.flips = flips
        """`_flips` of the burst it waits on: the read must settle that one."""
        self.during = during
        """`delay` or `spot`: what the burst removed."""
        self.autolock_id = autolock_id
        self.since = since
        self.saved = saved
        """The removed spot's saved copy was kept: a restart before the
        decision restores it, and the setup read judges it."""
        self.unlocks_since = unlocks_since
        """The removed one's unlock boundary: the close that armed the delay,
        or the spot's own `since_utc` (a spot restored at startup has no
        close). An unlock not ours stamped since it ends the call-back."""
        self.due = due
        """With `delay`: the loop time its delay was to run out. Called back,
        it waits out the rest (owner, 2026-10-09: never before the delay)."""
        self.tag = tag
        """The removed spot's `origin` and `phone` when it was Auto Unlock's
        lock-back (E5), or its `origin`, `press_id`, `user` and `after` when
        it was a lock-retry spot (Step RT): called back, it is that spot
        again, and goes with the Home Assistant auto-lock switched off as it
        did."""


class AutolockReasonsMixin:
    """The auto-lock ended by a burst, called back by its read, and tried at
    once when the lock is heard again.

    State it owns, created in `LocklyLink.__init__`: `_autolock_callback`,
    `_autolock_flip_distrusted` (`_flips` of a flip whose read failed, set
    aside for the auto-lock's checks). It reads the lock's heartbeat
    (`link_heartbeat.py`). Per
    spot, on `AutolockSpot`: `listener`, `quiet_mark`, `timed_due`,
    `heard_pace`.

    State it reads and other parts write: `_autolock_spot`, `_autolock_timer`,
    `_autolock_waiting`, `_autolock_delay` (the auto-lock's), `optimistic_locked`,
    `locked_now` and `_flips` (Apple Home's), `door_open`, `status`,
    `_log_read_pending`, `_log_read_deferred`, `_stopping`, `_loop`; for
    whether a connection of ours is up or being made, `connected`,
    `_connect_run`, `_lingering`, `_late_parked` and `_connected_at` (the
    connection's); and `hass`, `address` and `logs`, which every part uses.

    Host methods it calls: `_cancel_autolock`, `_autolock_leave`,
    `_autolock_fired`, `_autolock_round_due`, `_autolock_round_running`,
    `_async_autolock_round`, `_save_autolock_spot` (`link_autolock.py`). It
    is called by `broadcast_change`, `counted_change`, `_settle_optimistic`,
    `_supersede_optimistic` and `_optimistic_unsettled` (`link_apple_home.py`),
    `read_on_broadcast` (`link_activity.py`) and the auto-lock itself.
    """

    def _autolock_bolt_locked(self) -> bool | None:
        """The bolt as the auto-lock judges it: `locked_now`, except a flip
        whose read failed when the auto-lock was called back for it, which is
        set aside for the last read. A newer burst's flip counts again.

        For Auto Unlock's lock-back, a read older than the Auto Unlock's own
        frame is not known locked (review R1, 2026-10-09): its confirm
        unanswered, it is the bolt from before the unlock.

        An advert lock record no read has confirmed (`bolt_unconfirmed`,
        Step C, AR-35) is not known locked, checked first."""
        # Owner, 2026-11-21: "Use as Optimistic lock state": shown, never
        # counted as locked by anything that decides whether to send a lock.
        if self.bolt_unconfirmed:
            return None
        if (self.optimistic_locked is not None
                and self._autolock_flip_distrusted != self._flips):
            return self.optimistic_locked
        locked = None if self.status is None else self.status.locked
        return None if locked and self._lock_back_read_stale() else locked

    # ── A burst ends it, either way ────────────────────────────────────────

    @callback
    def _autolock_burst(self, announced: bool) -> None:
        """A burst flipped the position shown (`broadcast_change`,
        `counted_change`): an auto-lock waiting ends, either way (owner,
        2026-10-09, § 12.7). Nothing is sent for a burst."""
        reason = "burst_locked" if announced else "burst_unlocked"
        spot = self._autolock_spot
        armed = self._autolock_timer is not None
        due = self._autolock_timer.when() if armed else None     # before it is cancelled
        watch, self._autolock_callback = self._autolock_callback, None
        if spot is None and not armed and watch is None and self._autolock_waiting is None:
            return
        self._cancel_autolock(reason)               # the delay
        self._autolock_leave(reason)                # the spot (its saved copy kept if locked)
        if not announced:
            if watch is not None:
                self._autolock_callback_end(watch, reason)
            return
        tag = None
        if spot is not None:
            during, autolock_id, saved = "spot", spot.id, True
            unlocks_since, due, tag = spot.since_utc, None, getattr(spot, "tag", None)
            if tag is not None and tag.get("origin") == LOCK_RETRY:
                # The tries so far travel with the call-back, so the row
                # counts every try since `since` (2026-10-27).
                tag = {**tag, "rounds": spot.rounds}
        elif armed:
            during, autolock_id, saved = "delay", None, False
            unlocks_since = self._autolock_armed_utc
        elif watch is not None:
            # A newer burst showing locked: the call-back waits on its read.
            during, autolock_id, saved = watch.during, watch.autolock_id, watch.saved
            unlocks_since, due, tag = watch.unlocks_since, watch.due, watch.tag
        else:
            return
        self._autolock_callback = AutolockCallback(
            self._flips, during, autolock_id, self._loop.time(), saved, unlocks_since, due,
            tag)
        self.logs("autolock_callback", state="watching", reason=reason, during=during,
                  autolock_id=autolock_id, again=watch is not None)

    @callback
    def _autolock_burst_read(self, source: str) -> None:
        """A read settled the flip (`_settle_optimistic`). Judged on the next
        loop turn, once the read's records are in: an unlock among them is
        someone's, and the call-back then skips (`unlocked_elsewhere`)."""
        watch = self._autolock_callback
        if watch is None or watch.flips != self._flips:
            return
        self._loop.call_soon(self._autolock_burst_decide, watch, watch.flips, source)

    @callback
    def _autolock_burst_decide(self, watch: AutolockCallback, flips: int,
                               source: str) -> None:
        if self._autolock_callback is not watch or watch.flips != flips:
            return
        if self.locked_now is True:
            self._autolock_callback = None
            self._autolock_callback_end(watch, "read_locked",
                                        read_says="locked", source=source)
            return
        # The flip was wrong: still unlocked, the door shut.
        self._autolock_call_back("read_conflicts", read_says="unlocked", source=source)

    @callback
    def _autolock_burst_read_failed(self, how: str) -> None:
        """The burst's read gave up or was never started (`read_on_broadcast`;
        `reason: read_failed`, an alarm), or no read settled the flip by
        `OPTIMISTIC_MAX_S` (`how` = `unsettled`; `reason: unsettled`, not an
        alarm: a read may have answered and settled nothing, and a read that
        failed has said so already). Either way the auto-lock is called back,
        the flip set aside (owner, 2026-10-09: a door left unlocked is worse
        than a second lock frame)."""
        if self._autolock_callback is None or self.optimistic_locked is None:
            return
        self._autolock_flip_distrusted = self._flips
        if how == "unsettled":
            self._autolock_call_back("unsettled")
        else:
            self._autolock_call_back("read_failed", read=how)

    @callback
    def _autolock_burst_superseded(self, lock: bool | None, command_id: str | None) -> None:
        """A command of ours goes out over the flip (`_supersede_optimistic`):
        no read will settle it now. An **unlock** ends the auto-lock, as
        every unlock does. A **lock** calls it back behind that lock: the
        lock's success ack ends it (`lock_sent_ahead`), and a lock refused or
        unanswered leaves it to send (owner, 2026-10-09: "per our fall
        back"). From a callback, so its spot is taken after this frame's turn
        has begun."""
        watch = self._autolock_callback
        if watch is None:
            return
        if lock is False:
            self._autolock_callback = None
            self._autolock_callback_end(watch, "unlock_sent", by=command_id)
            return
        self._loop.call_soon(self._autolock_call_back, "superseded_lock", None, command_id)

    @callback
    def _autolock_call_back(self, reason: str, read_says: str | None = None,
                            by: str | None = None, **detail: str) -> None:
        """Put back where it was: removed during its delay, the rest of that
        delay, then round 0; removed from its spot, a new spot, round 0 now.
        Only with the door shut, the contact answering, the feature on, and
        nothing newer armed or waiting. The round checks for an unlock not
        ours since the removed one's boundary, and its spot keeps it. The
        feature on is not asked of Auto Unlock's lock-back or a lock-retry
        spot (`watch.tag`); the door is asked of a lock-retry spot only with a
        contact configured (Step RT, RT-21)."""
        watch = self._autolock_callback
        if watch is None:
            return
        self._autolock_callback = None
        retry = watch.tag is not None and watch.tag.get("origin") == LOCK_RETRY
        door = not retry or self._door_contact is not None
        why = None
        if self._stopping:
            why = "stopping"
        elif self._autolock_delay is None and watch.tag is None:
            why = "disabled"
        elif door and self.door_open is None:
            why = "contact_unavailable"
        elif door and self.door_open:
            why = "door_opened"
        elif self._autolock_spot is not None or self._autolock_timer is not None:
            why = "newer"
        if why is not None:
            self._autolock_callback_end(watch, why, read_says=read_says, by=by, **detail)
            return
        if watch.saved:
            # The new spot saves itself; the removed one is not restored too.
            self._save_autolock_spot(None)
        rest = None if watch.due is None else watch.due - self._loop.time()
        rest = rest if rest is not None and rest > 0 else None
        self.logs("autolock_callback", state="called_back", reason=reason,
                  during=watch.during, autolock_id=watch.autolock_id, read_says=read_says,
                  by=by, waited_s=round(self._loop.time() - watch.since, 2),
                  rest_s=None if rest is None else round(rest, 2), **detail)
        if retry:
            # A lock-retry spot, put back as itself (`link_lockretry.py`).
            self._lock_retry_called_back(watch.tag, watch.unlocks_since)
            return
        if watch.tag is not None:
            # Auto Unlock's lock-back, put back as itself (`link_lockback.py`).
            self._lock_back_called_back(watch.tag, watch.unlocks_since)
            return
        if rest is not None:
            # The delay put back with its own deadline (owner, 2026-10-09):
            # an unlock read meanwhile cancels it, as during any delay.
            self._autolock_timer = self._loop.call_later(
                rest, self._autolock_fired, "called_back", watch.unlocks_since)
            return
        self._autolock_fired(cause="called_back", since=watch.unlocks_since)

    @callback
    def _autolock_callback_end(self, watch: AutolockCallback, reason: str,
                               **detail: str | None) -> None:
        """The call-back is not needed (`dropped`): logged, and the removed
        spot's kept copy cleared -- unless a newer spot holds it now."""
        if watch.saved and not self._stopping and self._autolock_spot is None:
            self._save_autolock_spot(None)
        self.logs("autolock_callback", state="dropped", reason=reason, during=watch.during,
                  autolock_id=watch.autolock_id,
                  waited_s=round(self._loop.time() - watch.since, 2), **detail)

    @callback
    def _autolock_callback_drop(self, reason: str) -> None:
        """The auto-lock is cancelled for good (the door opened, the contact
        went quiet, switched off, a new close armed a new one): a call-back
        waiting goes with it."""
        watch = self._autolock_callback
        if watch is None or (reason == "disabled" and watch.tag is not None):
            return          # a lock-back goes with the auto-lock off (review R1, 2026-10-09)
        self._autolock_callback = None
        self._autolock_callback_end(watch, reason)

    def _autolock_read_gave_up(self, then):
        """`read_on_broadcast`'s give-up, with the call-back's after it: the
        burst's read will not come."""
        def gave_up() -> None:
            try:
                if then is not None:
                    then()
            finally:
                self._autolock_burst_read_failed("gave_up")
        return gave_up

    # ── Tried on a reason: the lock heard again ────────────────────────────

    @callback
    def _autolock_listen(self, spot) -> None:
        """Start listening for the lock heard again while `spot` waits."""
        if spot.listener is None and not self._stopping:
            spot.listener = self._loop.call_later(AUTOLOCK_HEARD_SAMPLE_S,
                                                  self._autolock_heard_tick, spot)

    def _autolock_ours_busy(self) -> bool:
        """A connection of ours is up or being made: a link (held, a
        command's, a read's or a confirm's), a connect run, a proxy try left
        running, or a late link kept. A connected lock does not advertise."""
        return (self.connected or self._connect_run is not None
                or bool(self._lingering) or self._late_parked is not None)

    @callback
    def _autolock_heard_tick(self, spot) -> None:
        """Once a second while the spot stands: a silence of the lock's own
        noticed, then a hearing after it, starts one round now -- unless the
        last round on a reason was too recent (its pace)."""
        spot.listener = None
        if self._autolock_spot is not spot or self._stopping:
            return
        self._autolock_listen(spot)
        if self._autolock_round_running() or self._autolock_ours_busy():
            # The lock is quiet while we are connected to it: our own link,
            # a round's, a read's or a confirm's is not the lock coming back
            # (owner, 2026-10-09: one try per silence, never a loop). A
            # silence is noticed only with no connection of ours.
            spot.quiet_mark = None
            return
        newest, heard_by = self._autolock_heard_newest()
        now = bluetooth.MONOTONIC_TIME()
        if spot.quiet_mark is None:
            if newest is None:
                spot.quiet_mark = (_NEVER, self._loop.time())
            elif now - newest >= AUTOLOCK_HEARD_GAP_S:
                spot.quiet_mark = (newest, self._loop.time() - (now - newest))
            return
        mark, since = spot.quiet_mark
        if newest is None or newest <= mark:
            return
        spot.quiet_mark = None              # one try per silence -> heard
        linked = self._connected_at
        if linked is not None and linked >= since:
            # A connection of ours came and went inside the silence, between
            # two samples: the silence was ours, not the lock's.
            return
        tries, not_before = spot.heard_pace
        if self._loop.time() < not_before:
            # Too soon after the last round on a reason: a slow back-off
            # between reasons (decided with the owner, 2026-10-08), so a lock
            # heard now and then by a far radio is not tried every few seconds.
            return
        silent = None if mark == _NEVER else round(newest - mark, 2)
        self.logs("autolock_heard_again", autolock_id=spot.id, silent_s=silent,
                  heard_by=heard_by, next_round=spot.round if spot.timer is not None else None,
                  tries=tries)
        self._autolock_task = self.hass.async_create_background_task(
            self._async_autolock_round(spot, cause="heard_again"),
            f"lockly_gattspeed autolock {self.address}")

    @callback
    def _autolock_reason_ended(self, spot, after: str) -> None:
        """A round on a reason failed with the spot still taken. The timed
        schedule runs on as it was -- no step used up (owner, 2026-10-09)
        -- and a timed round that fell due meanwhile goes now. The next round
        on a reason waits a back-off of its own: the same steps as the timed
        rounds (`AUTOLOCK_BACKOFF_S`), counted apart, staying at the last."""
        tries = spot.heard_pace[0]
        wait = AUTOLOCK_BACKOFF_S[min(tries, len(AUTOLOCK_BACKOFF_S) - 1)]
        spot.heard_pace = (tries + 1, self._loop.time() + wait)
        self.logs("autolock_retry", autolock_id=spot.id,
                  round=spot.round if spot.timer is not None or spot.timed_due else None,
                  backoff_s=None, due_utc=_utc_iso(spot.due_utc), after=after,
                  cause="heard_again", heard_wait_s=wait)
        if spot.timed_due:
            # From a callback: this round's own task ends first.
            spot.timed_due = False
            self._loop.call_soon(self._autolock_round_due, spot)

    def _autolock_heard_newest(self) -> tuple[float | None, str | None]:
        """The newest hearing of the lock (`MONOTONIC_TIME`) and which radio
        heard it: the lock's heartbeat's last beat (`lock_heartbeat.py`, Step
        W3) -- every radio of Home Assistant's, one packet counted once, a
        burst never. Since Step B1 a beat is a packet of the lock's beat clock,
        stamped with the packet's time. None with no heartbeat or nothing
        heard yet."""
        heartbeat = self.heartbeat
        beat = None if heartbeat is None else heartbeat.last
        if beat is None:
            return None, None
        return beat.stamp, beat.radio
