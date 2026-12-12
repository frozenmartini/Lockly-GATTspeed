"""A person's or an automation's lock that did not succeed: the lock-retry
spot (Step RT, Part L).

The owner, 2026-10-24: *"The command that come directly from user should
always try until it can't succeed"*; *"It's bad when anything just
hanging"*. Decided at P0 (2026-10-26, (a)): a lock press whose first try did
not succeed -- refused, nothing sent, its life run out, no readable answer, or
accepted and then unconfirmed -- hands over to the Home Assistant auto-lock's
own spot, and the press ends with no error. A second lock onto a locked bolt
is harmless; a door left unlocked is the worst outcome.

The spot is the auto-lock's (`link_autolock.py`): its rounds, one
`_async_motor(lock=True, autolock=True)` each; its back-off of 5 s doubling to
5120 s; its last round (no notice since Step JAM: the entity's `lock_retry`
carries it); its exits and its saved copy. What is
this file's:

* **the press's own try was round 0's frame**, so taking the spot times round
  1 after `AUTOLOCK_BACKOFF_S[0]`, as a round 0 that failed would: nothing is
  sent at once, and nothing is read before a round (RT-24);
* **one spot** (RT-22): an auto-lock spot or a lock-back already standing is
  joined, not replaced (`lock_retry_joined`); a lock-retry spot standing when
  the door closes and the auto-lock fires is replaced by it (`replaced`);
* **the door is a reason only with a door contact configured** (RT-21): with
  no contact there is no `door_not_closed` skip and no `door_opened` or
  `contact_unavailable` exit. Switching the auto-lock off does not end it (as
  the lock-back);
* **an accepted press whose confirm gives up takes the spot** (RT-27): the
  press registers its frame (`register_lock_press`), and the confirm's
  `command_unconfirmed` calls `_lock_press_unconfirmed`;
* **a jam ends every spot, and no round follows** (RT-23, owner 2026-10-24:
  *"Lock jammed no retry"*): the confirm's `jam` verdict on a frame of the
  spot's own calls `_round_confirm_jammed`;
* its records carry `origin: lock_retry`, the press's `command_id` as
  `press_id`, the person as `user` (None for an automation; masked in a
  Report Log) and the first try's outcome as `after`.

**Nothing here builds or sends a frame, reads, or connects.** A round is the
spot's own round in `link_autolock.py`. This only ever asks for a lock.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from homeassistant.core import callback

from .activity import OUR_AUTOLOCK, OUR_LOCK_BACK, OUR_LOCK_RETRY, OurKind
from .const import LOCK_RETRY
from .link_autolock import AutolockSpot, _utc_iso


class LockRetrySpot(AutolockSpot):
    """The auto-lock's spot, taken by a lock press that did not succeed."""

    __slots__ = ("command_id", "by", "after")

    def __init__(self, spot_id: str, since_utc: datetime, round_: int = 0,
                 command_id: str | None = None, by: str | None = None,
                 after: str | None = None) -> None:
        super().__init__(spot_id, since_utc, round_)
        self.command_id = command_id
        """The press's own command id (the Logbook's `command`)."""
        self.by = by
        """The person who pressed, or None for an automation."""
        self.after = after
        """How the press's first try ended: refused, not_sent, expired,
        no_answer or unconfirmed (RT-20)."""

    @property
    def tag(self) -> dict[str, Any]:
        """What its logs records and its saved copy carry beside the
        auto-lock's own fields. Not `command_id` or `by`: `autolock_left`
        has fields of those names (the command that ended it)."""
        return {"origin": LOCK_RETRY, "press_id": self.command_id, "user": self.by,
                "after": self.after}

    def saved(self) -> dict[str, Any]:
        return {**super().saved(), **self.tag}


class LockRetryMixin:
    """A lock press that did not succeed, handed to the auto-lock's spot.

    State it owns: `_lock_press` (the accepted lock press waiting on its
    confirm: `(seq, command_id, by)` or None), created by `_init_lockretry()`
    (one call in `LocklyLink.__init__`). The spot is the auto-lock's
    (`_autolock_spot`, `_autolock_task`).

    State it reads and other parts write: `_autolock_spot`, `_command_seq`,
    `_door_contact`, `_stopping`; and `hass`, `address`, `name` and `logs`,
    which every part uses.

    Host methods it calls: `_autolock_skip_reason`, `_autolock_leave`,
    `_autolock_backoff`, `_async_autolock_round`,
    `_autolock_unlock_since` (`link_autolock.py`), `_autolock_listen`
    (`link_autolock_reasons.py`), `_logbook_write` and `_fire` (`link.py`),
    `_set_jammed` (`link_jam.py`). It is a base of
    `LockBackMixin` (`link_lockback.py`), which takes it into `LocklyLink`.
    It is called by the lock press (`link_retry.py`), by the motor
    (`link_motor.py`), by the confirm (`link_confirm.py`), and by
    `link_autolock_reasons.py` for a call-back.
    """

    def _init_lockretry(self) -> None:
        """The state this part owns (one call in `LocklyLink.__init__`)."""
        self._lock_press: tuple[int, str | None, str | None] | None = None
        """An accepted lock press waiting on its confirm, `(seq, command_id,
        by)`: its confirm giving up takes the lock-retry spot
        (`link_lockretry.py`, RT-27)."""

    @property
    def lock_retry(self) -> dict[str, Any] | None:
        """The lock entity's `lock_retry` attribute: `{id, since, round, by}`
        while a lock-retry spot stands, else None."""
        spot = self._autolock_spot
        if not isinstance(spot, LockRetrySpot):
            return None
        return {"id": spot.id, "since": _utc_iso(spot.since_utc), "round": spot.round,
                "by": spot.by}

    def _autolock_watches_door(self, spot: Any) -> bool:
        """Whether the door is a reason for `spot`: always for the auto-lock
        and the lock-back; for a lock-retry spot only with a door contact
        configured (RT-21)."""
        return not isinstance(spot, LockRetrySpot) or self._door_contact is not None

    def _stale_lock_keeps_retry_spot(self, reason: str) -> bool:
        """A skip for `already_locked` found on a status of any age, while a
        lock-retry spot stands: the spot is not ended by it (RT-21: a read
        at most `AUTOLOCK_READ_FRESH_S` old or a burst's flip ends it). The
        door-close auto-lock and the lock-back ask this before they leave
        the spot on a skip (2026-10-27)."""
        return (reason == "already_locked"
                and self._autolock_fresh_only(self._autolock_spot)
                and not self._autolock_locked_fresh())

    def _autolock_fresh_only(self, spot: Any) -> bool:
        """Whether `spot` judges the bolt locked only on a fresh read or a
        burst's flip (a lock-retry spot, RT-24); the auto-lock's own and the
        lock-back keep `_autolock_bolt_locked` (RT-02)."""
        return isinstance(spot, LockRetrySpot)

    @callback
    def take_lock_retry_spot(self, command_id: str | None, by: str | None, after: str,
                             seq: int | None = None) -> str:
        """The press's first try did not succeed (`after`: refused, not_sent,
        expired, no_answer or unconfirmed):
        the lock goes to the spot. `seq`: the press's frame, when one went
        out, so a jam its confirm fallback reads ends the spot (RT-23).

        `joined`: an auto-lock spot or a lock-back stands, and keeps standing
        (RT-22). `taken`: a lock-retry spot, round 1 after the first back-off
        (the press was round 0's frame); a lock-retry spot already standing
        is left (`replaced`) and this press takes the spot afresh (RT-21),
        keeping the old spot's frames so a jam on any of them still ends it
        (RT-23). `skipped`: the bolt is known locked
        by a fresh read or a burst's flip (a status of any age is not enough),
        or the door is not shut with a contact configured -- nothing to do.
        `stopping`: teardown. Never raises; sends and reads nothing.
        While our failed lock's jam check runs, `skipped` too: nothing sends
        the lock again after `failure_0x01` (Step JAM)."""
        if self._stopping:
            return "stopping"
        if self._jam_check == "ack":
            self.logs("autolock_skipped", reason="jam_check", origin="lock_retry",
                      press_id=command_id, user=by, after=after)
            return "skipped"
        standing = self._autolock_spot
        carried: set[int] = set()
        if isinstance(standing, LockRetrySpot):
            carried = set(standing.seqs)
            self._autolock_leave("replaced", by=command_id)
            standing = None
        if standing is not None:
            if seq is not None:
                standing.seqs.add(seq)
            self.logs("lock_retry_joined", autolock_id=standing.id,
                      joined_origin=getattr(standing, "tag", {}).get("origin", "autolock"),
                      press_id=command_id, user=by, after=after)
            self._logbook_write("lock_retry", state="joined", command_id=command_id,
                                autolock_id=standing.id, user=by, after=after)
            return "joined"
        tag = {"origin": LOCK_RETRY, "press_id": command_id, "user": by, "after": after}
        reason = self._autolock_skip_reason(door=self._door_contact is not None, fresh=True)
        if reason is not None:
            self.logs("autolock_skipped", reason=reason, **tag)
            return "skipped"
        spot = self._autolock_spot = LockRetrySpot(
            f"al-{uuid.uuid4().hex[:12]}", datetime.now(timezone.utc),
            command_id=command_id, by=by, after=after)
        spot.rounds = 1                     # the press's own try
        spot.seqs |= carried
        if seq is not None:
            spot.seqs.add(seq)
        self.logs("lock_retry_waiting", autolock_id=spot.id, **spot.tag)
        self._logbook_write("lock_retry", state="started", command_id=command_id,
                            autolock_id=spot.id, user=by, after=after)
        self._autolock_listen(spot)
        self._autolock_backoff(spot, after, cause="press")     # saves it; round 1 timed
        self._fire()
        return "taken"

    def _autolock_round_kind(self, pressed_by: str | None) -> str:
        """The kind of our command an auto-lock round's accepted frame is
        (`_our_command_acked`, `link_ours.py`): a lock-retry spot's round is
        `OUR_LOCK_RETRY`, carrying its tries so far (the press included) and
        who pressed, for its row "<who> locked by Home Assistant after <n>
        tries" (RT-26); else the lock-back's (a phone) or the auto-lock's."""
        spot = self._autolock_spot
        if isinstance(spot, LockRetrySpot):
            return OurKind(OUR_LOCK_RETRY, tries=spot.rounds, by=spot.by)
        return OUR_LOCK_BACK if pressed_by else OUR_AUTOLOCK

    # ── An accepted press whose confirm gives up (RT-27) ───────────────────

    @callback
    def register_lock_press(self, seq: int, press_id: str | None, by: str | None) -> None:
        """An accepted lock press's frame (`seq`, at its ack): its confirm
        giving up takes the spot (`_lock_press_unconfirmed`). One at a time;
        a newer frame makes it stale."""
        self._lock_press = (seq, press_id, by)

    def _claim_lock_press(self, seq: int) -> tuple[int, str | None, str | None] | None:
        """The registration for `seq`, taken off; None if there is none, or
        a newer frame has gone out since it (then dropped)."""
        press = self._lock_press
        if press is None:
            return None
        if self._command_seq != press[0]:
            self._lock_press = None         # a newer frame went out
            return None
        if press[0] != seq:
            return None
        self._lock_press = None
        return press

    @callback
    def _lock_press_unconfirmed(self, seq: int, lock: bool) -> str | None:
        """The confirm published `command_unconfirmed` for `seq`: for a
        registered lock press the spot is taken (`after: unconfirmed`) or
        joined. None when `seq` is no registered lock press."""
        if not lock:
            return None
        press = self._claim_lock_press(seq)
        if press is None:
            return None
        return self.take_lock_retry_spot(press[1], press[2], "unconfirmed", seq=seq)

    # ── A jam (RT-23) ──────────────────────────────────────────────────────

    @callback
    def _round_confirm_jammed(self, seq: int, open_type: int | None = None) -> None:
        """The confirm (or its fallback) read a jam for `seq`: the entity
        shows Jammed (Step JAM; it was a notice). A registered lock press is
        dropped and takes no spot. A frame of the standing spot's own -- a
        round's, or the press that took or joined it -- ends the spot
        (`autolock_left reason: jam`), and no round follows; an armed Home
        Assistant auto-lock delay is cancelled (`jam`)."""
        self._set_jammed(True, source="log_record", open_type=open_type)
        press = self._lock_press
        if press is not None and press[0] == seq:
            self._lock_press = None
        spot = self._autolock_spot
        if spot is not None and seq in spot.seqs:
            self._autolock_leave("jam", open_type=open_type)
        # An armed Home Assistant auto-lock delay would lock the jammed bolt
        # again: cancelled, as the ack's jam does (`_lock_jammed_ack`).
        self._cancel_autolock("jam")

    # ── The restore, the call-back ─────────────────────────────────────────

    def _lock_retry_from(self, saved: dict[str, Any], spot_id: str, since: datetime,
                         round_: int) -> LockRetrySpot:
        """A restored lock-retry spot (`restore_autolock_spot`, RT-28)."""
        def text(key: str) -> str | None:
            value = saved.get(key)
            return value if isinstance(value, str) else None
        return LockRetrySpot(spot_id, since, round_, command_id=text("press_id"),
                             by=text("user"), after=text("after"))

    @callback
    def _lock_retry_called_back(self, tag: dict[str, Any], since: datetime | None) -> None:
        """An Apple Home burst showing locked removed the lock-retry spot and
        its read called it back (`link_autolock_reasons.py`): a new spot,
        round 0 now, as the lock-back's call-back."""
        if self._stopping:
            return
        self._autolock_task = self.hass.async_create_background_task(
            self._async_lock_retry_called_back(tag, since),
            f"lockly_gattspeed lock retry {self.address}")

    async def _async_lock_retry_called_back(self, tag: dict[str, Any],
                                            since: datetime | None) -> None:
        if self._stopping:
            return
        door = self._door_contact is not None
        reason = self._autolock_skip_reason(door=door, fresh=True)
        if reason is None and since is not None and self._autolock_unlock_since(
                self.activity, since) is not None:
            reason = "unlocked_elsewhere"
        spot = self._lock_retry_from(tag, f"al-{uuid.uuid4().hex[:12]}",
                                     since or datetime.now(timezone.utc), 0)
        # Round 0 again for the back-off; the count carries on from the
        # removed spot's, so "after <n> tries since <time>" stays true (owner, 2026-10-27).
        rounds = tag.get("rounds")
        spot.rounds = rounds if isinstance(rounds, int) and not isinstance(rounds, bool) else 0
        if reason is not None:
            self.logs("autolock_skipped", reason=reason, **spot.tag)
            self._autolock_leave(reason)
            return
        if self._autolock_spot is not None:
            self._autolock_leave("replaced")
        self._autolock_spot = spot
        self.logs("lock_retry_waiting", autolock_id=spot.id, cause="called_back", **spot.tag)
        self._save_autolock_spot(spot)
        self._autolock_listen(spot)
        self._fire()
        await self._async_autolock_round(spot, "called_back")
