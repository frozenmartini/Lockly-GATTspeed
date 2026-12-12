"""Auto Unlock's lock-back (E5): one lock handed to the Home Assistant
auto-lock's spot.

The owner, 2026-10-09 (plan § 4, E5; `CLAUDE.md` § Safety, amended the same
day): *"E5 lock sent once. Auto-unlock door but never being open leave the
door unlocked. So after 60s if no one opening the door we will lock it. Then
read to confirm it's locked. If fail, try again just like auto-lock."*

So 60 s after an Auto Unlock's unlock press (`AUTO_UNLOCK_LOCK_BACK_S`) with
no door opening since (`link_hold.py` times it), the flow ends (E5) and one
lock goes to the Home Assistant auto-lock's own spot (`link_autolock.py`): its
round, its confirm read, its back-off of 5 s doubling to 5120 s,
its exits and its saved copy are the ones already built. The round is work
like any other (Step K1, 2026-10-13): it reuses the link if the idle window
still has it up, else connects cold, and ends in the manager's finish rule
for an auto-lock round (`link_autolock.py`). What is this file's:

* **the spot is taken whether or not the Home Assistant auto-lock is switched
  on** -- the owner's rule is about the flow, not the auto-lock Option -- so
  switching the auto-lock off leaves a lock-back waiting where it is (review
  R1, 2026-10-09; only the auto-lock's own spot leaves, `disabled`). Its exits
  are the spot's own: a read saying locked, the door opening, the contact
  going unavailable, an unlock sent, replaced, the credentials refused, a
  burst;
* **only a read newer than the Auto Unlock's own frame says the bolt is
  locked again** (review R1, 2026-10-09): the read from before the unlock --
  its confirm unanswered -- neither skips the lock-back nor ends its rounds;
* **its records say so**: `origin: lock_back` and the phone on
  `autolock_waiting`, `autolock_firing`, `autolock_left` and a skip, its saved
  copy too, and its Logbook row is "<phone> locked by Auto Unlock";
* **the bolt already locked** (`already_locked`, on such a read): the flow
  ends and nothing is sent.

**Nothing here builds or sends a frame.** A round is the spot's own round, one
`_async_motor(lock=True, autolock=True)` call in `link_autolock.py`. This only
ever asks for a lock; it never asks for an unlock.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from homeassistant.core import callback

from .command_log import AUTO_UNLOCK, HA_AUTOLOCK
from .const import LOCK_BACK, LOCK_RETRY
from .link_autolock import AutolockSpot, _parse_utc, _utc_iso
from .link_lockretry import LockRetryMixin, LockRetrySpot


class LockBackSpot(AutolockSpot):
    """The auto-lock's spot, taken by Auto Unlock's lock-back for a phone."""

    __slots__ = ("phone", "unlocked_utc")

    def __init__(self, spot_id: str, since_utc: datetime, round_: int = 0,
                 phone: str | None = None, unlocked_utc: datetime | None = None) -> None:
        super().__init__(spot_id, since_utc, round_)
        self.phone = phone
        self.unlocked_utc = unlocked_utc
        """When the Auto Unlock's frame went out; None restored (the setup
        read is newer). A burst's call-back carries it over in `tag`."""

    @property
    def tag(self) -> dict[str, Any]:
        """What its logs records carry beside the auto-lock's own fields, and
        what a burst's call-back takes to its new spot: the unlock-frame
        boundary rides along, or a called-back E5 would judge the bolt on a
        read from before its own unlock (Codex review 2026-10-09 (3))."""
        return {"origin": LOCK_BACK, "phone": self.phone,
                "unlocked_utc": _utc_iso(self.unlocked_utc)}

    def saved(self) -> dict[str, Any]:
        return {**super().saved(), **self.tag}


class LockBackMixin(LockRetryMixin):
    """E5: the lock-back taken into the auto-lock's spot. It also takes the
    lock-retry spot (`link_lockretry.py`, Step RT) into `LocklyLink`, and its
    hooks below answer for that kind too.

    State it owns: none of its own -- the spot is the auto-lock's
    (`_autolock_spot`, `_autolock_task`).

    State it reads and other parts write: `_autolock_spot`, `_autolock_delay`
    (the auto-lock's), `_stopping`; and `hass`, `address`, `name` and `logs`,
    which every part uses.

    Host methods it calls: `_autolock_skip_reason`, `_autolock_leave`,
    `_save_autolock_spot`, `_async_autolock_round` (`link_autolock.py`),
    `_autolock_listen` (`link_autolock_reasons.py`). It is called by
    `link_hold.py` at E5, by `link_autolock.py` for the round's command,
    and by `link_autolock_reasons.py` for a call-back.
    """

    @callback
    def _lock_back(self, phone: str, unlocked: datetime | None = None) -> None:
        """E5 is due (`link_hold._auto_unlock_end`): the lock-back's round 0,
        as the auto-lock's own task. `unlocked`: when the Auto Unlock's frame
        went out, None if it never did."""
        if self._stopping:
            return
        self._autolock_task = self.hass.async_create_background_task(
            self._async_lock_back(phone, unlocked=unlocked),
            f"lockly_gattspeed lock-back {self.address}")

    def _lock_back_read_stale(self, unlocked: datetime | None = None) -> bool:
        """The bolt's last read is older than the Auto Unlock's frame
        (`unlocked`, else the waiting lock-back's): it cannot say the bolt is
        locked again (review R1, 2026-10-09), as `_auto_unlock_skip_reason`'s
        `last_command_unknown` judges a read against the last command. The
        recheck once the radio is ours reads nothing (owner) and asks this."""
        if unlocked is None:
            unlocked = getattr(self._autolock_spot, "unlocked_utc", None)
        read = self._bolt_read_utc
        return unlocked is not None and (read is None or read < unlocked)

    def _autolock_leaves_on(self, reason: str) -> bool:
        """Whether the auto-lock's cancel for `reason` ends the spot
        (`_cancel_autolock`). Switched off (`disabled`) ends the auto-lock's
        own spot, never a lock-back: E5 goes whether or not the auto-lock is
        on (owner, 2026-10-09; review R1, 2026-10-09). Nor a lock-retry spot,
        which the door ends only with a contact configured (Step RT, RT-21)."""
        spot = self._autolock_spot
        if reason == "disabled":
            return not isinstance(spot, (LockBackSpot, LockRetrySpot))
        if reason in ("door_opened", "contact_unavailable"):
            return self._autolock_watches_door(spot)
        return False

    @callback
    def _lock_back_called_back(self, tag: dict[str, Any], since: datetime | None) -> None:
        """An Apple Home burst showing locked removed the lock-back's spot and
        its read called it back (`link_autolock_reasons.py`): it takes a new
        spot, round 0 now, the removed one's unlock boundary kept -- both of
        them: `since` (unlocks not ours) and the unlock frame's time."""
        self._autolock_task = self.hass.async_create_background_task(
            self._async_lock_back(tag.get("phone"), since=since, cause="called_back",
                                  unlocked=_parse_utc(tag.get("unlocked_utc"))),
            f"lockly_gattspeed lock-back {self.address}")

    async def _async_lock_back(self, phone: str | None,
                               since: datetime | None = None,
                               cause: str = LOCK_BACK,
                               unlocked: datetime | None = None) -> None:
        """Take the spot -- replacing one waiting, which there should not be
        -- and run its round 0. Skipped (the bolt read locked since the Auto
        Unlock's frame, the door not shut): nothing sent."""
        if self._stopping:
            return
        tag = {"origin": LOCK_BACK, "phone": phone, "unlocked_utc": _utc_iso(unlocked)}
        reason = self._autolock_skip_reason()
        if reason == "already_locked" and self._lock_back_read_stale(unlocked):
            # The read is from before our own unlock: the spot is taken, and
            # its round settles it (review R1, 2026-10-09).
            reason = None
        if reason is None and since is not None and self._autolock_unlock_since(
                self.activity, since) is not None:
            # Called back: an unlock not ours since the removed spot, as the
            # auto-lock's own call-back skips (`_async_autolock`).
            reason = "unlocked_elsewhere"
        if reason is None and (self.jammed or self._jam_check is not None):
            # A lock answered `failure_0x01` since the Auto Unlock: nothing
            # sends it again (Step JAM). Not in `_autolock_skip_reason`, so a
            # later close's auto-lock, a new command, still goes.
            reason = "jammed"
        if reason is not None:
            self.logs("autolock_skipped", reason=reason, **tag)
            if not self._stale_lock_keeps_retry_spot(reason):
                self._autolock_leave(reason)
            return
        old = self._autolock_spot
        if old is not None:
            self._autolock_leave("replaced")
        spot = self._autolock_spot = LockBackSpot(
            f"lb-{uuid.uuid4().hex[:12]}", since or datetime.now(timezone.utc), phone=phone,
            unlocked_utc=unlocked)
        self.logs("autolock_waiting", autolock_id=spot.id,
                  replaced=old.id if old is not None else None,
                  delay_s=self._autolock_delay, **tag)
        self._save_autolock_spot(spot)
        self._autolock_listen(spot)
        await self._async_autolock_round(spot, cause)

    def _autolock_command(self, spot: Any) -> dict[str, Any] | None:
        """The round's command, for a lock-back: Auto Unlock as the route,
        the phone as the user; the one who pressed (`pressed_by`) is the stored
        user the phone's name holds, else the phone (`person_or_phone`), so its
        Logbook row reads "<who> locked by Auto Unlock".
        None for the auto-lock's own ("Auto locked by Home Assistant"). A lock-retry
        spot's names the person who pressed, if one did, on the route of the
        auto-lock (its rank stays an automation's, `rank_of`)."""
        if isinstance(spot, LockRetrySpot):
            return {"user": spot.by, "method": HA_AUTOLOCK} if spot.by else None
        phone = getattr(spot, "phone", None)
        if not isinstance(spot, LockBackSpot) or not phone:
            return None
        return {"user": phone, "method": AUTO_UNLOCK}

    def _autolock_spot_from(self, saved: dict[str, Any], spot_id: str,
                            since: datetime, round_: int) -> AutolockSpot:
        """A restored spot (`restore_autolock_spot`): the lock-back's or the
        lock-retry spot's if it was saved as one."""
        if saved.get("origin") == LOCK_RETRY:
            return self._lock_retry_from(saved, spot_id, since, round_)
        if saved.get("origin") == LOCK_BACK:
            phone = saved.get("phone")
            return LockBackSpot(spot_id, since, round_,
                                phone=phone if isinstance(phone, str) else None)
        return AutolockSpot(spot_id, since, round_)
