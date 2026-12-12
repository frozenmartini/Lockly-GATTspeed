"""Apple Home's word on the bolt, and the lock's paired flag.

A lock paired with Apple Home announces every change of its bolt in its
Bluetooth advertisement. This file turns those announcements into an
optimistic bolt position shown at once, and keeps the flag that says whether
the lock is handled as an Apple Home lock at all. It is one part of
`LocklyLink`, which takes it in as a base class; the connection object is in
`link.py`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta

from homeassistant.components import bluetooth
from homeassistant.core import callback

from .homekit_adv import APPLE_MFR_ID, device_id, parse_homekit


OPTIMISTIC_MAX_S = 60.0
OPTIMISTIC_READS = 3
"""How long the Apple Home announcement's flip may stand with no read of the
bolt to settle it (owner, 2026-09-30, Step 2): the burst's own read follows
the burst hold (at most `BURST_HOLD_MAX_S`, `link_burst.py`) and answers
within seconds. A flip still unsettled after
this long had no confirm -- skipped, failed, never fired -- so a read is
asked for, up to `OPTIMISTIC_READS` times a minute apart. The flip stands
meanwhile: it is the newest word on the bolt, and the read before it is
older still (Opus verification, 2026-10-01)."""

NOTICE_LAG_S = 2.0
"""The notice follows the bolt by 1-2 s (`homekit_trigger.py`): a burst
heard less than this after the last read of the bolt announces a change that
read already saw."""

HOMEKIT_CONTROLLER = "homekit_controller"
"""Home Assistant's own HomeKit Controller integration: a config entry of it
whose `unique_id` is the lock's HomeKit device id is this Home Assistant's
pairing with the lock (`homekit_hub`, Step BN, BN-30)."""

EARLY_READ_S = NOTICE_LAG_S
"""A log page asked for less than this after a flip and holding nothing new
is "early" (`link_activity.py`): it may have beaten the change's own record,
so it settles nothing. The same 2 s the notice may lag the bolt by, the other
way round (2026-10-09)."""


class AppleHomeMixin:
    """Apple Home's word on the bolt.

    An Apple Home lock announces each bolt change in its advertisement. This
    mixin turns a burst of those announcements into an optimistic position
    that is shown at once: `optimistic_locked`, chained from one flip to the
    next and counted in `_flips`. A read of the bolt begun after the flip
    then confirms or corrects it; one begun before it leaves the flip
    standing. If no read comes within `OPTIMISTIC_MAX_S`, it asks for one, up
    to `OPTIMISTIC_READS` times. It also owns the lock's paired flag
    (`_homekit_paired`), which decides `homekit_mode`. Apple Home mode
    changes nothing in how the link is kept or let go: a lock in it runs the
    same flow as a lock with the Wi-Fi push on (owner, 2026-11-02: "There is
    no Apple home special feature").

    `_on_homekit_paired` is the hook the lock's word turning "paired" calls
    (`_LiveOptions` sets it; `None` by default, so a link without one does
    nothing): from not paired or unknown to paired, heard by the trigger,
    never from setup's prime. It checks the notification switches (rework
    #39, `link_push_switches.py`).

    `homekit_hub` says which hub holds the pairing (Step BN, BN-30):
    `"home_assistant"` when this Home Assistant's own HomeKit Controller has
    an entry for the lock's HomeKit device id, `"apple"` when the lock is
    paired to anything else (an Apple home hub, another Home Assistant, or no
    id known), None when the lock is not paired or has not said. Only the
    burst's hold reads it (BN-15); `homekit_mode` does not (BN-31).

    State it owns: `_homekit_paired`, `_homekit_device_id`,
    `_on_homekit_paired`, `optimistic_locked`, `_optimistic_at`,
    `_optimistic_timer`, `_optimistic_reads`, `_flips` (`_init_apple_home()`,
    one call in `LocklyLink.__init__`, makes `_homekit_paired`,
    `_homekit_device_id`, `_on_homekit_paired`, `_optimistic_timer` and
    `_optimistic_reads`; the rest are made in `LocklyLink.__init__`).
    `_homekit_device_id` is the lock's HomeKit device id from its regular
    advertisement (`homekit_adv.device_id`; None until one is heard; never in
    a record or a log line), set by `_set_homekit_paired`. A burst flips the
    bolt shown whenever the lock is in Apple Home mode and the burst's own
    push did not come first (rework #50: a
    burst and its push are paired, one to one, whichever comes first,
    `link_burst.py`; owner, 2026-11-03: "There's nothing i need to turn
    off").

    State it reads and other parts write: `status`, `_bolt_read_utc`,
    `_read_began_at_flip`, `_stopping`, `_loop`; the burst gate's
    `_burst_paired` and `_burst_heard_utc` (`link_burst.py`); and `hass`,
    `address` and `logs`, which every part uses.

    Host methods it calls: `_schedule_log_read` (the access log's,
    `link_activity.py`), `_fire` (in `link.py`), and the auto-lock's
    (`link_autolock_reasons.py`, owner 2026-10-09, § 12.1): `_autolock_burst`
    at a flip (`broadcast_change`, `counted_change`), which ends a waiting
    auto-lock either way and never sends; `_autolock_burst_read` when a read
    settles it; `_autolock_burst_superseded` when our own command does; and
    `_autolock_burst_read_failed` when no read has come by `OPTIMISTIC_MAX_S`;
    the Logbook's `eligibility.changed` when Apple Home use changes; and the
    burst gate's `_burst_pairing_clear` when Apple Home is switched off.
    """

    def _init_apple_home(self) -> None:
        """The state this part owns (one call in `LocklyLink.__init__`)."""
        self._homekit_paired: bool | None = None
        """The lock's own word on its Apple Home pairing, from its regular
        advertisement, set by the HomeKit trigger (`set_homekit_paired`).
        None until heard, or whenever the trigger is not running -- a model
        that cannot pair."""
        self._homekit_device_id: str | None = None
        """The lock's HomeKit device id, from its regular advertisement
        (`_set_homekit_paired`); None until one is heard."""
        self._on_homekit_paired: Callable[[], None] | None = None
        """The hook the lock's word turning "paired" calls
        (`set_on_homekit_paired`); None: nothing is told."""
        self._optimistic_timer: asyncio.TimerHandle | None = None
        self._optimistic_reads = 0

    @property
    def homekit_mode(self) -> bool:
        """Whether this lock is handled as an Apple Home lock (owner,
        2026-09-30): a model that can pair, and the lock itself saying it is
        paired in its advertisement. The first is what starts the HomeKit
        trigger at all (there is no option since rework #39, owner
        2026-11-22: "We already read all adverts from lock. And that is
        enough as live detection."); the second is the lock's own word, which
        no account setting carries. A paired
        lock announces every change of its bolt, and the announcement is the
        optimistic state; the link, the door reads and the watches are the
        same as on every other lock (owner, 2026-11-02)."""
        return self._homekit_paired is True

    @property
    def homekit_hub(self) -> str | None:
        """Which hub holds the lock's Apple Home pairing (Step BN, BN-30):
        `"home_assistant"` when the lock says it is paired and one of this Home
        Assistant's `homekit_controller` config entries (other than an ignored
        discovery) has the lock's device id as its `unique_id`; `"apple"`
        when it says paired and there is no such entry, or no id is known.
        A disabled entry does not count (review 2026-11-03 #5: nobody here
        reads the lock through it); one not loaded, or retrying, does;
        None when it is not paired or has not said. Read from the config
        entries at every call: a short list, no cache and no listener, so an
        entry added or removed is seen at the next evaluation. Owner,
        2026-11-03: "treat HA HomeKit pairing as HomeKit not paired"."""
        if self._homekit_paired is not True:
            return None
        return "home_assistant" if self._homekit_hub_entry() is not None else "apple"

    def _homekit_hub_entry(self, hkid: str | None = None):
        """This Home Assistant's `homekit_controller` entry holding the lock's
        pairing (`homekit_hub`), or None: its `unique_id` the lock's device
        id (`hkid` when given, else the one last heard), not an ignored
        discovery, not disabled."""
        if hkid is None:
            hkid = self._homekit_device_id
        if hkid is None:
            return None
        for entry in self.hass.config_entries.async_entries(HOMEKIT_CONTROLLER):
            if (getattr(entry, "unique_id", None) == hkid
                    and getattr(entry, "source", None) != "ignore"
                    and not getattr(entry, "disabled_by", None)):
                return entry
        return None

    @callback
    def set_on_homekit_paired(self, hook: Callable[[], None] | None) -> None:
        """Who is told when the trigger hears the lock's word turn paired."""
        self._on_homekit_paired = hook

    @callback
    def set_homekit_paired(self, paired: bool, *, device_id: str | None = None) -> None:
        """The HomeKit trigger heard the lock say whether it is paired, with
        the advertisement's HomeKit device id when it has one (BN-21)."""
        self._set_homekit_paired(paired, device_id=device_id)

    @callback
    def prime_homekit_paired(self) -> None:
        """Before setup's first connect, take the paired flag from the lock's
        last advertisement Home Assistant already holds (2026-10-01). The
        trigger, which says so for good, starts only once the model is known
        -- after that connect -- so without this the first connect of every
        start went outside Apple Home mode. `forget_homekit_paired` undoes it
        if the trigger then does not start."""
        apple = self._held_homekit_advert()
        paired = self._advert_paired(apple)
        if paired is not None:
            self._set_homekit_paired(paired, always_log=True,
                                     device_id=device_id(apple),
                                     via="advertisement")

    @callback
    def advertised_homekit_paired(self) -> bool | None:
        """Whether the lock's last advertisement Home Assistant holds says it
        is paired to Apple Home; None when none is held, or it says nothing
        of pairing. The Options page's Apple Home step shows it when nothing
        has been heard since the start (rework #39)."""
        return self._advert_paired(self._held_homekit_advert())

    @callback
    def advertised_homekit_hub(self) -> str | None:
        """`homekit_hub` as the lock's last advertisement Home Assistant holds
        has it: `"home_assistant"` when it says paired and its HomeKit device
        id is one of this Home Assistant's HomeKit Controller entries,
        `"apple"` when it says paired otherwise, None when it says not paired
        or none is held. Reads only: the Options page's Apple Home step shows
        it when nothing has been heard since the start."""
        apple = self._held_homekit_advert()
        if self._advert_paired(apple) is not True:
            return None
        return ("home_assistant" if self._homekit_hub_entry(device_id(apple)) is not None
                else "apple")

    def _held_homekit_advert(self) -> bytes | None:
        """The Apple payload of the lock's last advertisement Home Assistant
        holds (`manufacturer_data[76]`), or None."""
        info = bluetooth.async_last_service_info(self.hass, self.address,
                                                 connectable=False)
        data = getattr(info, "manufacturer_data", None) or {}
        return data.get(APPLE_MFR_ID)

    @staticmethod
    def _advert_paired(apple: bytes | None) -> bool | None:
        """The paired word of a regular Apple payload; None without one."""
        parsed = parse_homekit(apple)
        if parsed and parsed.get("kind") == "regular" and "paired" in parsed:
            return bool(parsed["paired"])
        return None

    @callback
    def forget_homekit_paired(self) -> None:
        """The trigger did not start: the lock is not handled as an Apple
        Home lock, whatever its advertisement said."""
        if self._homekit_paired is not None:
            self._set_homekit_paired(None)

    @callback
    def _set_homekit_paired(self, paired: bool | None, *, always_log: bool = False,
                            device_id: str | None = None, **fields) -> None:
        """The one writer of the paired flag (Step K2): the trigger's word,
        the setup's prime and the forget all come through here.

        A change of `homekit_mode` is a change of Apple Home use. It changes
        nothing about the link (owner, 2026-11-02: one flow for every lock):
        a window running runs on, and nothing connects or lets go. The
        Logbook follows it, and the trigger hearing the lock's word turn
        "paired" calls the paired hook. A `device_id` given is kept (and an earlier one kept
        when none is): `homekit_hub` reads it, and the record carries the hub
        word only (BN-30), with the matching entry's state (`hub_entry`) when
        the hub is this Home Assistant: a leftover entry shows there."""
        was = self.homekit_mode
        was_paired = self._homekit_paired
        self._homekit_paired = paired
        if device_id is not None:
            self._homekit_device_id = device_id
        changed = self.homekit_mode != was
        if changed and not self.homekit_mode:
            # Apple Home switched off: no burst will come to pair with
            # (rework #50, `link_burst.py`).
            self._burst_pairing_clear()
        if changed or always_log:
            entry = self._homekit_hub_entry() if paired is True else None
            state = getattr(entry, "state", None) if entry is not None else None
            if state is not None:
                fields["hub_entry"] = getattr(state, "value", state)
            self.logs("homekit_mode", on=self.homekit_mode, paired=paired,
                      hub=self.homekit_hub, **fields)
        self.eligibility.changed()  # the Logbook follows Apple Home use
        if (paired is True and was_paired is not True
                and fields.get("via") != "advertisement"):
            # The lock's own word that it is now paired with Apple Home,
            # heard by the trigger: once per flip, never from setup's prime
            # (setup's own check covers that). Rework #39: the notification
            # switches are checked, the HomeKit push switch included.
            hook = self._on_homekit_paired
            if hook is not None:
                try:
                    hook()
                except Exception:   # noqa: BLE001 -- the hook must never break the writer
                    pass

    @property
    def locked_now(self) -> bool | None:
        """The bolt as best known: the announcement's flip while one is
        unconfirmed, else the last read. None until either."""
        if self.optimistic_locked is not None:
            return self.optimistic_locked
        return None if self.status is None else self.status.locked

    @callback
    def _optimistic_unsettled(self) -> None:
        """`OPTIMISTIC_MAX_S` after a flip and no read has settled it: the
        confirm read was skipped, failed or never fired. Ask for one, a few
        times; the flip stands until a read lands (review 2026-10-01)."""
        self._optimistic_timer = None
        if self.optimistic_locked is None or self._stopping:
            return
        self._optimistic_reads += 1
        # No read settled it: a burst's call-back goes now (§ 12.1).
        self._autolock_burst_read_failed("unsettled")
        self.logs("optimistic_unsettled", announced=self.optimistic_locked,
                  read_says=None if self.status is None else self.status.locked,
                  seconds=self._optimistic_age_s(),
                  read_asked=self._optimistic_reads)
        self._schedule_log_read("homekit")
        if self._optimistic_reads < OPTIMISTIC_READS:
            self._optimistic_timer = self._loop.call_later(
                OPTIMISTIC_MAX_S, self._optimistic_unsettled)

    @callback
    def _start_flip(self, locked: bool) -> None:
        """Show `locked` at once, unsettled, with its timer. Counted in
        `_flips`, so a read begun before it settles nothing (review
        2026-10-01 #1)."""
        self.optimistic_locked = locked
        self._optimistic_at = self._loop.time()
        self._flips += 1
        self._optimistic_reads = 0
        self._cancel_optimistic_timer()
        self._optimistic_timer = self._loop.call_later(
            OPTIMISTIC_MAX_S, self._optimistic_unsettled)

    def _optimistic_age_s(self) -> float | None:
        """Seconds since the flip shown, or None."""
        if self._optimistic_at is None:
            return None
        return round(self._loop.time() - self._optimistic_at, 1)

    @callback
    def _cancel_optimistic_timer(self) -> None:
        if self._optimistic_timer is not None:
            self._optimistic_timer.cancel()
            self._optimistic_timer = None

    @callback
    def broadcast_change(self, *, source: str, via: str,
                         gsn: int | None = None,
                         heard: datetime | None = None) -> bool | None:
        """The lock announced a bolt change to Apple Home that is not our
        own command's: flip the position held (owner, 2026-09-30). Returns
        the new position, or None when nothing was flipped -- the lock not
        in Apple Home mode (`reason: not_paired`), the burst's own push
        already in (`reason: push_first`: `burst_heard` paired the two, and
        the push set the bolt; rework #50), no position known to
        flip from (the chain starts from a read, never from a guess), or a
        burst heard late for a change a read already saw (`heard`, less the
        notice's lag behind the bolt, before the last read of the bolt)."""
        if not self.homekit_mode:
            self.logs("optimistic_skipped", reason="not_paired", source=source, via=via)
            return None
        if self._burst_paired:
            # The push for this change came first (`link_burst`): it set the
            # bolt, so no flip and no auto-lock call-back.
            self.logs("optimistic_skipped", reason="push_first", source=source, via=via)
            return None
        if (heard is not None and self._bolt_read_utc is not None
                and heard - timedelta(seconds=NOTICE_LAG_S) < self._bolt_read_utc):
            self.logs("optimistic_skipped", reason="stale_burst", source=source, via=via,
                      heard_after_read_s=round(
                          (heard - self._bolt_read_utc).total_seconds(), 1))
            return None
        was = self.locked_now
        if was is None:
            self.logs("optimistic_skipped", reason="no_known_state", source=source, via=via)
            return None
        self._start_flip(not was)
        self.logs("optimistic_state", was=was, now=not was, source=source, via=via,
                  gsn=gsn, read_says=None if self.status is None else self.status.locked)
        # Our auto-lock, armed or waiting, ends either way; nothing is sent
        # for a burst (owner, 2026-10-09, § 12.7).
        self._autolock_burst(not was)
        if not self._log_read_pending and self._log_read_deferred is None:
            # The burst's read (`burst_heard`, called first) never started:
            # a call-back armed just now is called back at once, as
            # `read_on_broadcast` does (review 2026-11-03 #1, owner: "b").
            self._autolock_burst_read_failed("skipped")
        self._fire()
        return not was

    @callback
    def counted_change(self, locked: bool, *, changes: int,
                       gsn: int | None = None) -> bool:
        """The lock's counter step counted the changes since the last step
        (about 3 each), and from the position before their burst that makes
        `locked` (owner, 2026-10-01): two thumbturns a second apart are one
        burst and one flip, and this puts the position back. Shown at once,
        unsettled -- the confirm read that follows has the last word, and a
        read begun before it settles nothing. Returns whether it changed the
        position shown. Only in Apple Home mode, as `broadcast_change`.

        A result that knows the direction -- a push, a page, a `0x1E`, a
        confirm -- newer than the newest burst (`_bolt_read_utc` after
        `_burst_heard_utc`) wins over the count, which only infers it: the
        count changes nothing (`optimistic_counted skipped=newer_result`;
        rework #50). On a lock with no push nothing is newer than the burst,
        and the count acts as before."""
        if not self.homekit_mode:
            return False
        heard, read = self._burst_heard_utc, self._bolt_read_utc
        if heard is not None and read is not None and read > heard:
            self.logs("optimistic_counted", now=locked, changes=changes, gsn=gsn,
                      skipped="newer_result",
                      read_says=None if self.status is None else self.status.locked)
            return False
        shown = self.locked_now
        if shown is None:
            return False
        read_says = None if self.status is None else self.status.locked
        if shown is locked:
            self.logs("optimistic_counted", now=locked, changes=changes, gsn=gsn,
                      agreed=True, read_says=read_says)
            return False
        self._start_flip(locked)
        self.logs("optimistic_counted", was=shown, now=locked, changes=changes, gsn=gsn,
                  agreed=False, read_says=read_says)
        self._autolock_burst(locked)
        self._fire()
        return True

    @callback
    def _settle_optimistic(self, locked: bool, source: str) -> None:
        """A read of the bolt landed: its word wins over the announcement's."""
        began = self._read_began_at_flip
        predates = began is not None and self._flips > began
        if self.optimistic_locked is None:
            return
        if predates:
            # Announced after this read began: the page predates the change,
            # so it settles nothing. The flip stands, with its timer, for its
            # own confirm read (review 2026-10-01 #1).
            self.logs("optimistic_kept", announced=self.optimistic_locked,
                      read_says=locked, source=source, reason="announced_during_read")
            return
        agreed = self.optimistic_locked is locked
        self.logs("optimistic_confirmed" if agreed else "optimistic_corrected",
                  announced=self.optimistic_locked, read_says=locked, source=source,
                  seconds=self._optimistic_age_s())
        self._clear_optimistic()
        # A burst's call-back is decided by this read (2026-10-09, § 12.1).
        self._autolock_burst_read(source)

    @callback
    def _clear_optimistic(self) -> None:
        self.optimistic_locked, self._optimistic_at = None, None
        self._optimistic_reads = 0
        self._cancel_optimistic_timer()

    @callback
    def _supersede_optimistic(self, lock: bool | None = None,
                              command_id: str | None = None) -> None:
        """Our own command is going out: it sets the bolt, and its confirm
        reads. The flip before it was not wrong, so it is not "corrected"
        (Opus verification, 2026-10-01) -- superseded. `lock` and
        `command_id` are that command's, for a burst's call-back."""
        if self.optimistic_locked is None:
            return
        self.logs("optimistic_superseded", announced=self.optimistic_locked,
                  seconds=self._optimistic_age_s())
        self._clear_optimistic()
        self._autolock_burst_superseded(lock, command_id)
