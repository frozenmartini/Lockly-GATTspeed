"""The Apple Home burst gate: let the link go at a burst, block our connects while
Apple has its turn, connect back.

Owner's burst rule (connection policy § 3, 2026-11-02): *"Burst message
disconnect, when rapid flag on lock appear connect back again. Keep alive 60s.
Only disconnect early when hearing burst."* -- and the watcher as the owner
set it on 2026-11-03: *"1 When silence is heard ... 2 Wait for gsn_x+3. Then
watcher gate opens."*

A burst is the lock's HomeKit notices after any bolt change, our own
command's included. The Apple Home trigger tells the link of each one
(`burst_heard`, once per burst, first in the trigger's handling), and on a
lock in Apple Home mode blocking starts. In the owner's gate words (rework
item 5, 2026-11-13) the gate is allowing or blocking: blocking starts at the
burst (and restarts at a newer one), ends at the first regular copy past x,
or expires at the limit. The code's names keep the older word "hold"
(`burst_hold`, `BURST_HOLD_MAX_S`, the `burst_hold_limit_s` number), and the
records keep their `state` values, with `blocking` beside them:

```text
burst heard  -> blocking starts, or restarts from the newer burst. A link that
                is up is let go at once -- under the connect lock, straight
                through `_async_drop_transport`, never through the finish rule
                and its deferrals (a confirm still watching is overruled: "any
                burst disconnects at once"). One log read is scheduled
                (`burst`): the pending work the reconnect is made for.
                Blocking is set to end past x, the lock's counter (GSN) as
                the Apple Home trigger holds it: forward only, so a slow
                radio's late older copy never pulls it back.
blocking     -> every connect of ours waits in `_async_connect`
                (`_burst_hold_wait`): at its top, and again inside the
                connect lock for a connect queued there when blocking began.
                A read's, a command's, the confirm's reconnect, Auto Unlock's
                warm-up. Nothing else waits, and a read that may not connect
                is still skipped where it is today.
the silence  -> `BURST_SILENCE_S` with no regular advert of the lock's, on
                the radios' clock, from the burst's first notice or the last
                regular copy heard, whichever is later: Apple's own
                connection, the lock silent while it holds it. The fast run
                right after our own release moves the mark and never counts;
                the notices never count.
ends         -> after the silence, the first regular copy whose GSN is past x
                (`homekit_adv.gsn_step`; any copy when no x is known): the
                Apple TV let go after reading. Blocking ends (`state=open`);
                the waiters wake. A copy still at x after the silence is
                stale: written once, and blocking goes on.
expired      -> `BURST_HOLD_MAX_S` from the start with no end: blocking
                expires and the waiting work connects cold.
the restore  -> blocking that began while our link was up gives it back when
                blocking ends or expires (owner, 2026-11-04 session 160):
                one connect of its own (`restore`), whatever work waits, and
                the finish rule after it starts the window. Blocking that
                began with our link down restores nothing.
```

When this Home Assistant's own HomeKit Controller holds the pairing
(`homekit_hub == "home_assistant"`) no hub reads the lock after a burst, so
blocking does not start and nothing is let go: the one log read is scheduled at once
and `burst_heard` says `ha_hub` (owner, 2026-11-03: "treat HA HomeKit pairing
as HomeKit not paired. No disconnect when burst happens.").

**The burst's log read is the fallback** (owner, 2026-11-23, rework #50:
"Apple home burst becomes a fallback"). A burst and the lock's Wi-Fi push for
the same change are paired, one push to one burst, no more than
`burst_pair_s` apart, whichever comes first (`burst_heard`,
`_burst_pair_push`). The read is still booked at every new burst; when its
moment comes -- blocking's end, or `burst_push_wait_s` after the burst on a
lock paired to this Home Assistant -- it is sent only while something still
needs it (`_burst_read_needed`): a burst with no push, a flip not yet
settled, another read refused while this one was booked (`_burst_read_owed`), or an auto-lock round's release
riding on it. Otherwise it is not sent (`access_log_skipped reason=satisfied`)
and nothing waits on it. A burst writes nothing either way: its push or the
read's page does.

Two clocks, kept apart on purpose. The silence is counted on the radios' clock
(`copy_heard`'s `now`, `info.time` as the trigger hands it on),
from the burst's first notice as the trigger gives it (`now`). Blocking's own
time -- `since_burst_s` in every record, the limit timer -- is on the event
loop's clock, from the call. They are not the same clock in every runtime, so
no field mixes them.

The copies come from the Apple Home trigger (`copy_heard`, one call per parsed
lock copy, a regular with its GSN or an encrypted notice with none). The
trigger's feed is Home Assistant's radios' copies, plus, since Step SF, a
GATTspeed Sidecar's regular counter (`via` `sidecar`: an advert answer's GSN
and a GSN flag record's, never an encrypted record's) and its encrypted flag
turning on as a notice; the clock's guesses never reach it. History: until
Step BN the signal was the heartbeat's fast flag after a gap.

**Nothing here sends a frame.** The burst gate lets a link go, decides when a
connect of ours may start, and connects once itself: the restore. The four
numbers (`silence_s`, `limit_s`, `pair_s`, `push_wait_s`) are adjustable by the
development overlay (`set_burst_hold_dev`), read at every use; every install
without the overlay runs the constants.

This is one part of `LocklyLink`, which takes it in as a base class.

State it owns, created by `_init_burst_hold` (one call in `LocklyLink.__init__`,
beside the manager's state, so `link.py` stays thin): `_burst_hold_since` and
`_burst_hold_until` (loop time; `_burst_hold_until` is None when no hold
runs), `_burst_hold_last_gsn` (the last regular copy's GSN, kept at all
times: x when the trigger gives none, and the `expired` record's), `_burst_hold_gsn_x`, `_burst_hold_mark`, `_burst_hold_last_copy` and
`_burst_hold_silence` (the radios' clock), `_burst_hold_stale_written`,
`_burst_hold_event`, `_burst_hold_timer`, `_burst_hold_ended`,
`_burst_hold_override`, `_burst_open_at` (loop time of the last `open`; None
once blocking starts again, at `expired` and at `stopping`: the radio line's
round 1 after an open, BF-20, BF-21), `_burst_restore` (whether blocking
began on our link: the restore is owed at its end), `_burst_released_at`
(loop time of the last release that let a link go: `_burst_cut_since`);
and the pairing (rework #50): `_push_unpaired_at` (loop time of the newest
push that wrote or held a change with no burst yet), `_burst_unpaired_at`
(loop time of the newest burst with no push yet), `_bursts_unpaired` (how
many bursts heard so far have no push: the need for a read, ended only by
an answered page, `link_activity.async_read_access_log`), `_burst_paired`
(whether the newest burst took a push on arrival), `_burst_heard_utc` (the
newest burst's first notice, `utc`), `_burst_read_owed` (a read was refused
while the burst's was booked) and `_burst_push_event` (set by the push that
pairs, and at teardown: the wait on a lock paired to this Home Assistant).

State it reads and other parts write: `_stopping`, `_client`, `connected`,
`_connect_run`, `_connect_lock`, `keepalives`, `_keepalives_at_connect`,
`_carrier_source`, `homekit_mode`, `homekit_hub`, `active_work`,
`window_open`, `optimistic_locked`, `_release_after_read`,
`_loop`, and `hass`, `address`, `name`, `logs`.

Host methods it calls: `_async_drop_transport` and `_fire` (`link.py`),
`_cancel_window`, `_begin_work` and `_end_work` (`link_manager.py`),
`_async_connect` (the restore) and `_link_changed_now`
(`link_connect.py`), `_schedule_log_read` (`link_activity.py`),
`_autolock_read_gave_up` (`link_autolock_reasons.py`).
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

from homeassistant.core import callback

from .const import BURST_PAIR_S, BURST_PUSH_WAIT_S
from .homekit_adv import gsn_step, step_is_ahead
from .link_errors import CONNECT_FAILURES, NotConnected

BURST_SILENCE_S = 4.0
"""The silence in the lock's regular adverts that must come before a copy
past x ends blocking (owner, 2026-11-03: "Change the watcher silence timer
to 4s. This should help cover different home with multiple Bluetooth spotty
signals."). The broadcast alone -- 3.3 to 3.7 s of notices with no regular
advert -- is shorter than this, so only a real link silence ends blocking."""

_BLOCKING = {"started": "starts", "restarted": "restarts", "open": "ends", "expired": "expired"}
"""The owner's gate words for the burst gate (rework item 5, 2026-11-13),
written beside `state` on the records that start or end blocking as
`blocking`. The progress records inside it (`silence`, `stale_gsn`,
`released`) carry none."""

BURST_HOLD_MAX_S = 15.0
"""How long blocking may run before it expires (owner, 2026-11-03: "1 accept" --
the limit 15 s: the Apple TV let go 8.3 to 12.4 s after the first notice in
every burst measured, and a 10 s limit expired first in about half)."""

_UNSET: Any = object()
"""`set_burst_hold_dev`: a number not given is left as it is."""

_BURST_NUMBERS = {"silence_s": "burst_silence_s", "limit_s": "burst_hold_limit_s",
                  "pair_s": "burst_pair_s", "push_wait_s": "burst_push_wait_s"}
"""`set_burst_hold_dev`'s key, and the property that reads that number as it
stands."""


class BurstHoldMixin:
    """The Apple Home burst gate; see the module docstring. Lets a link go, connects
    only for the restore, never sends."""

    # ── The state ─────────────────────────────────────────────────────────

    def _init_burst_hold(self) -> None:
        """The burst gate's state, at rest: not blocking, no x, the constants. Called
        once, from `LocklyLink.__init__`."""
        self._burst_hold_since: float | None = None
        self._burst_hold_until: float | None = None
        self._burst_hold_last_gsn: int | None = None
        self._burst_hold_gsn_x: int | None = None
        self._burst_hold_mark: float | None = None
        self._burst_hold_last_copy: float | None = None
        self._burst_hold_silence: float | None = None
        self._burst_hold_stale_written = False
        self._burst_hold_event = asyncio.Event()
        self._burst_hold_timer: asyncio.TimerHandle | None = None
        self._burst_hold_ended: str | None = None
        self._burst_hold_override: dict[str, float] = {}
        self._burst_open_at: float | None = None
        self._burst_restore = False
        self._burst_released_at: float | None = None
        self._push_unpaired_at: float | None = None
        self._burst_unpaired_at: float | None = None
        self._bursts_unpaired = 0
        self._burst_paired = False
        self._burst_heard_utc: datetime | None = None
        self._burst_read_owed = False
        self._burst_read_ended: str | None = None
        self._burst_push_event = asyncio.Event()

    # ── What the overlay and the records may ask ──────────────────────────

    @property
    def burst_hold_active(self) -> bool:
        """Whether the gate is blocking now: nothing of ours connects until
        blocking ends or expires."""
        return self._burst_hold_until is not None

    @property
    def burst_silence_s(self) -> float:
        """The silence, as it stands: `BURST_SILENCE_S` unless the development
        overlay set another (`set_burst_hold_dev`). Read at every use."""
        override = self._burst_hold_override.get("silence_s")
        return BURST_SILENCE_S if override is None else override

    @property
    def burst_hold_limit_s(self) -> float:
        """The limit, as it stands: `BURST_HOLD_MAX_S` unless the development
        overlay set another. Read each time blocking starts."""
        override = self._burst_hold_override.get("limit_s")
        return BURST_HOLD_MAX_S if override is None else override

    @property
    def burst_pair_s(self) -> float:
        """How far apart a burst and a push may be and still be one change:
        `BURST_PAIR_S` unless the development overlay set another
        (`set_burst_hold_dev`). Read at every push and every burst."""
        override = self._burst_hold_override.get("pair_s")
        return BURST_PAIR_S if override is None else override

    @property
    def burst_push_wait_s(self) -> float:
        """How long the burst's read waits for the push on a lock paired to
        this Home Assistant: `BURST_PUSH_WAIT_S` unless the development
        overlay set another. Read when the wait starts."""
        override = self._burst_hold_override.get("push_wait_s")
        return BURST_PUSH_WAIT_S if override is None else override

    # ── The burst ─────────────────────────────────────────────────────────

    @callback
    def burst_heard(self, *, now: float, utc: datetime, source: str, via: str,
                    gsn: int | None = None) -> str:
        """The Apple Home trigger heard a burst of the lock's: `now` its first
        notice's arrival on the radios' clock, `utc` the same moment, `source`
        the radio that brought it, `via` how (`push`, or `sidecar` for a
        GATTspeed Sidecar's burst flag), `gsn`
        the trigger's own counter (forward only, re-anchored after a reset:
        x; owner, 2026-11-03, after the review), or None when it has none.
        Runs inside the radios' per-copy handler: quick, never blocking.
        Returns the word the trigger writes as `hkt_burst`'s `hold`.

        The burst's log read carries the auto-lock's give-up
        (`_autolock_read_gave_up`): if it is given up, a call-back waiting
        on it goes at once (review 2026-11-03 #1).

        Every new burst is paired first, in both hub branches and at a
        restart of blocking (rework #50): it takes the push that came no
        more than `burst_pair_s` before it, if one waits (`_burst_paired`),
        else it counts as a burst with no push (`_bursts_unpaired`) that a
        push coming within `burst_pair_s` may still take
        (`_burst_pair_push`).

        With this Home Assistant's own HomeKit Controller as the hub
        (`ha_hub`) nothing is held or let go: the read goes at once, on the
        link if one is up, else connecting for itself as the push's read does
        (owner, 2026-11-03: "No disconnect when burst happens")."""
        if self._stopping:
            return "stopping"
        if not self.homekit_mode:
            return "not_apple_home"
        self._burst_pair_burst(utc)
        if self.homekit_hub == "home_assistant":
            self._schedule_log_read("burst", on_skipped=self._autolock_read_gave_up(None))
            return "ha_hub"
        loop_now = self._loop.time()
        restarted = self.burst_hold_active
        # The restore (owner, session 160): owed when blocking begins on our
        # link; a restart keeps what the first burst owed.
        on_link = self._client is not None or self.connected
        self._burst_restore = on_link or (restarted and self._burst_restore)
        since_burst_s = self._since_burst_s() if restarted else 0.0
        if self._burst_hold_timer is not None:
            self._burst_hold_timer.cancel()
        self._burst_hold_since = loop_now
        self._burst_hold_until = loop_now + self.burst_hold_limit_s
        if not restarted:
            # Blocking ends past x, the trigger's counter (the last regular
            # copy when it has none). A restart keeps the first burst's x
            # (BN-16): after two changes the counter is past it twice over,
            # and still past it.
            self._burst_hold_gsn_x = gsn if gsn is not None else self._burst_hold_last_gsn
        # The silence is counted again from this burst's first notice.
        self._burst_hold_mark = now
        self._burst_hold_last_copy = now
        self._burst_hold_silence = None
        self._burst_hold_stale_written = False
        self._burst_hold_ended = None
        self._burst_open_at = None
        self._burst_hold_event.clear()
        self._burst_hold_timer = self._loop.call_at(self._burst_hold_until,
                                                    self._burst_hold_expired)
        run = self._connect_run
        connecting = run is not None and run.phase != "done"
        state = "restarted" if restarted else "started"
        self.logs("burst_hold", state=state, blocking=_BLOCKING[state], since_burst_s=since_burst_s,
                  link_connected=self.connected, connecting=connecting,
                  work=list(self.active_work), window_open=self.window_open,
                  source=source, via=via, gsn=self._burst_hold_gsn_x,
                  silence_s=self.burst_silence_s, limit_s=self.burst_hold_limit_s,
                  restore=self._burst_restore)
        # The window ends here, at the burst (policy § 1: "a burst ends the
        # window early"), before the pending read's work could end it.
        self._cancel_window("cancelled", by="burst")
        # A late link parked for a waiting command has no connect run and is
        # not the link, so the release below never sees it: it is let go
        # here, at the burst, not left up into blocking until its own timer.
        self._drop_parked_late()
        if self._client is not None or self.connected or connecting:
            # A link that is up is let go; a connect in flight completes first
            # (under the connect lock) and its fresh link is dropped there --
            # only while blocking is still on. A link taken after blocking
            # ended is kept: the work that waited is using it. A connect
            # still queued on the connect lock waits there for blocking's end
            # (`_async_connect`'s second wait, review 2026-11-03 #2).
            self.hass.async_create_background_task(
                self._async_burst_release(), f"lockly_gattspeed burst release {self.address}"
            )
        if not restarted:
            # The pending work: one log read, deferred behind our own confirm
            # when one is running (`access_log_deferred`), else its task waits
            # in `_async_connect` and connects cold at the open or the limit.
            self._schedule_log_read("burst", on_skipped=self._autolock_read_gave_up(None))
        return state

    async def _async_burst_release(self) -> None:
        """Let the link go for a burst: the release's shape (`_async_release`)
        without the finish rule, under the connect lock so a connect in flight
        completes first and is dropped on the spot -- while blocking is still
        on. A late link, taken only after blocking ended or expired, is kept:
        the work that waited is using it (owner, 2026-11-03:
        "skip if hold ended"), written `released=False skipped="hold_ended"`
        with nothing else touched. `wake_reply=True`: a read in flight fails
        at once instead of waiting out its reply timeout."""
        async with self._connect_lock:
            if self._stopping:
                return  # teardown lets go itself
            if not self.burst_hold_active:
                self.logs("burst_hold", state="released", released=False,
                          skipped="hold_ended", since_burst_s=self._since_burst_s())
                return
            self._cancel_window("cancelled", by="burst")
            self._carrier_source = None  # `carrier_source` (B21-20)
            if self._client is not None or self.connected:
                # Dated before the drop: a read in flight fails as the drop
                # wakes it, while the disconnect below is still awaited.
                self._burst_released_at = self._loop.time()
            had_client, was_connected = await self._async_drop_transport(
                "burst", wake_reply=True)
            released = had_client or was_connected
            if released:
                self.logs("link_released", reason="burst",
                          keepalives=self.keepalives - self._keepalives_at_connect)
        self.logs("burst_hold", state="released", released=released,
                  since_burst_s=self._since_burst_s())
        if released:
            self._fire()

    # ── The pairing: one push to one burst (rework #50) ───────────────────

    @callback
    def _burst_pair_burst(self, utc: datetime) -> None:
        """A new burst (`burst_heard`): it takes the push that came no more
        than `burst_pair_s` before it, if one waits -- that push already set
        the bolt -- else it is a burst with no push yet, counted until an
        answered page ends the need."""
        now = self._loop.time()
        self._burst_heard_utc = utc
        pushed = self._push_unpaired_at
        if pushed is not None and now - pushed <= self.burst_pair_s:
            self._push_unpaired_at = None
            self._burst_paired = True
            return
        self._bursts_unpaired += 1
        self._burst_unpaired_at = now
        self._burst_paired = False
        self._burst_push_event.clear()

    @callback
    def _burst_pair_push(self) -> None:
        """A push that wrote or held a change (`link_console.apply_push`,
        `changed` only): it takes the burst heard no more than
        `burst_pair_s` before it, if one waits -- the need for that burst's
        read ends, and a read waiting for the push is woken -- else it waits
        for the next burst."""
        now = self._loop.time()
        heard = self._burst_unpaired_at
        if heard is not None and now - heard <= self.burst_pair_s:
            self._burst_unpaired_at = None
            self._bursts_unpaired = max(0, self._bursts_unpaired - 1)
            self._burst_push_event.set()
            return
        self._push_unpaired_at = now

    @callback
    def _burst_pairing_clear(self) -> None:
        """The pairing at rest: teardown (`_halt_burst_hold`) and Apple Home
        switched off (`link_apple_home._set_homekit_paired`)."""
        self._push_unpaired_at = None
        self._burst_unpaired_at = None
        self._bursts_unpaired = 0
        self._burst_paired = False
        self._burst_heard_utc = None
        self._burst_read_owed = False

    def _burst_read_needed(self) -> bool:
        """Whether the burst's read, at its moment, still has a reason: a
        burst with no push; a flip standing unsettled; a read refused while
        this one was booked (`_burst_read_owed`); or an auto-lock round's
        release riding on it. Reads only."""
        return bool(self._bursts_unpaired > 0
                    or self.optimistic_locked is not None
                    or self._burst_read_owed
                    or self._release_after_read)

    async def _burst_read_due(self) -> bool:
        """The burst's read, at the top of its task
        (`link_activity._async_read_log_quietly`), link up or down: blocking
        waited out (`burst_read`, fenced; under `_stopping` it raises
        `NotConnected`), then the wait for the push on a lock paired to this
        Home Assistant, then whether it is still needed. True: the read goes
        as before. How the blocking it waited out finished is kept
        (`_burst_read_ended`) for the read's own connect, which then plans
        its round 1 on the GSN burst flag after an `open`, as a connect that
        waited out the hold itself does."""
        self._burst_read_ended = await self._burst_hold_wait("burst_read", fenced=True)
        await self._burst_push_wait()
        return self._burst_read_needed()

    async def _burst_push_wait(self) -> None:
        """With this Home Assistant's own HomeKit Controller as the hub there
        is no blocking: the burst's read waits up to `burst_push_wait_s` after
        the newest burst with no push (`_burst_unpaired_at`) for the push that
        pairs with it, woken early by that push and by
        teardown; no wait when the burst took a push on arrival. Holds no
        lock of the link. `burst_push_wait waited_s= push=`. Under
        `_stopping` it raises `NotConnected`."""
        if self.homekit_hub != "home_assistant" or self._burst_paired:
            return
        started = self._loop.time()
        # Counted from the burst (ALGORITHM § 4.3, 4.4: "1.0 s after the
        # burst"), not from this task: a read that reaches it later, deferred
        # behind our confirm or tried again, waits only what is left (LC-97x).
        heard = self._burst_unpaired_at
        wait_s = self.burst_push_wait_s
        if heard is not None:
            wait_s = max(0.0, wait_s - (started - heard))
        event = self._burst_push_event
        if not event.is_set() and wait_s > 0:
            try:
                await asyncio.wait_for(event.wait(), wait_s)
            except TimeoutError:
                pass
        if self._stopping:
            raise NotConnected(f"{self.name}: stopping during the burst's push wait")
        self.logs("burst_push_wait", waited_s=round(self._loop.time() - started, 2),
                  push=event.is_set())

    # ── The wait: the two places a connect of ours is held ────────────────

    async def _burst_hold_wait(self, purpose: str, fenced: bool = False) -> str | None:
        """In `_async_connect`, twice: at its top, before the joined-run check
        and the connect lock, and inside the lock, for a connect that was
        queued on it when blocking began (review 2026-11-03 #2; owner: "add 2nd
        wait"). Returns at once when the gate is not blocking; else waits for
        blocking to end, expire or be torn down -- and says how long
        (`connect_waited`; `fenced` marks a read's or the warm-up's). Under
        `_stopping` it raises `NotConnected`, as a connect that came up
        unwanted does. Nowhere else waits. Returns how the blocking it waited
        out finished (`open` / `expired`: `_burst_hold_ended`), or None when it
        did not wait (BF-21: the connect's round 1 after an open)."""
        if not self.burst_hold_active:
            return None
        started = self._loop.time()
        while self.burst_hold_active:
            await self._burst_hold_event.wait()
        if self._stopping:
            raise NotConnected(f"{self.name}: stopping during a burst hold")
        self.logs("connect_waited", reason="burst_hold",
                  waited_s=round(self._loop.time() - started, 2), purpose=purpose,
                  fenced=fenced, ended=self._burst_hold_ended)
        return self._burst_hold_ended

    # ── The watcher: the silence, then the GSN ────────────────────────────

    @callback
    def copy_heard(self, *, kind: str, gsn: int | None, now: float, utc: datetime,
                   source: str, via: str) -> None:
        """One parsed copy of the lock's, from the Apple Home trigger after its
        own handling of it (`kind` `regular` with its `gsn`, or `encrypted`
        with none; `now` on the radios' clock; `utc`, `source` and `via` as
        the trigger has them). Every copy is told, another radio's copy of a
        packet already heard included. Runs inside the radios' per-copy
        handler: quick, never blocking.

        At all times the last regular copy's GSN is kept: x for the next burst
        when the trigger gives none of its own. With the gate not blocking, or the link stopping, that
        is all. While blocking, a notice only moves the last-copy mark (for
        `quiet_s`); a regular copy is judged in two phases, in order:

        1. **The silence.** `now` less the mark -- the burst's first notice or
           the last regular copy, whichever is later -- reaching
           `burst_silence_s` is the silence, written once (`burst_hold
           state=silence`); until then the copy moves the mark.
        2. **The GSN.** The copy that ended the silence, and every regular
           copy after it: past x (`homekit_adv.step_is_ahead` of the
           `gsn_step`, so a copy from behind is not past; any copy when no
           x is known) ends blocking -- `burst_hold state=open gsn_from=
           gsn_to= silence_s= quiet_s= source=`, `quiet_s` from the last copy
           of any kind, the Apple TV's link as the radios saw it. Still at x,
           or from behind: `stale_gsn`, written once each time blocking
           starts, and the watcher waits for the next copy."""
        if kind == "regular" and gsn is not None:
            self._burst_hold_last_gsn = gsn
        if not self.burst_hold_active or self._stopping:
            return
        # Blocking is on, so `burst_heard` set both marks with it.
        last_copy = self._burst_hold_last_copy
        self._burst_hold_last_copy = max(last_copy, now)
        if kind != "regular" or gsn is None:
            return
        if self._burst_hold_silence is None:
            mark = self._burst_hold_mark
            gap = now - mark
            if gap < self.burst_silence_s:
                self._burst_hold_mark = max(mark, now)
                return
            self._burst_hold_silence = gap
            self.logs("burst_hold", state="silence", silence_s=round(gap, 2),
                      since_burst_s=self._since_burst_s(), source=source)
        x = self._burst_hold_gsn_x
        step = gsn_step(x, gsn)
        if step is None or step_is_ahead(step):
            # Never below 0: a copy dated before the newest one heard can
            # end blocking (review 2026-11-03 #3).
            self._end_burst_hold("open", gsn_from=x, gsn_to=gsn,
                                 silence_s=round(self._burst_hold_silence, 2),
                                 quiet_s=round(max(0.0, now - last_copy), 2), source=source)
            return
        if not self._burst_hold_stale_written:
            self._burst_hold_stale_written = True
            self.logs("burst_hold", state="stale_gsn", gsn=gsn, gsn_from=x,
                      since_burst_s=self._since_burst_s(), source=source)

    # ── The limit, the end, teardown ──────────────────────────────────────

    @callback
    def _burst_hold_expired(self) -> None:
        """The limit timer: blocking expires with no end. The waiting work connects cold.
        `silence_seen` says whether the Apple TV's silence was heard at all,
        `gsn` the counter as last heard: why blocking expired."""
        self._burst_hold_timer = None
        if not self.burst_hold_active or self._stopping:
            return
        self._end_burst_hold("expired", silence_seen=self._burst_hold_silence is not None,
                             gsn=self._burst_hold_last_gsn)

    @callback
    def _end_burst_hold(self, state: str, **fields: Any) -> None:
        """Blocking ends (`open`) or expires (`expired`; `stopping` writes nothing): the
        timer cancelled, every waiter woken, the command line's wait woken."""
        if self._burst_hold_timer is not None:
            self._burst_hold_timer.cancel()
            self._burst_hold_timer = None
        self._burst_hold_until = None
        self._burst_hold_ended = state
        self._burst_open_at = self._loop.time() if state == "open" else None
        restore, self._burst_restore = self._burst_restore, False
        if state != "stopping":
            self.logs("burst_hold", state=state, blocking=_BLOCKING[state],
                      since_burst_s=self._since_burst_s(), **fields)
        self._burst_hold_event.set()
        self._link_changed_now()
        if restore and state != "stopping" and not self._stopping:
            self.hass.async_create_background_task(
                self._async_burst_restore(state),
                f"lockly_gattspeed burst restore {self.address}")

    async def _async_burst_restore(self, ended: str) -> None:
        """Blocking that began on our link has ended or expired (`ended`: `open`
        or `expired`): the link is given back (owner, session 160: "restore it
        when hold closes"). The waiters the end woke go first, so a connect
        they start is joined rather than doubled. A link already up (kept, or
        brought back by that work) needs nothing: `burst_restore state=up`.
        Else one connect, as work of its own, so the finish rule after it
        starts the window as after any work: `connecting`, then `connected`
        or `failed` (nothing after `connecting` when the link is torn down
        meanwhile). A failed connect is not tried again here: the next work
        connects for itself."""
        await asyncio.sleep(0)
        if self._stopping:
            return
        if self.connected:
            self.logs("burst_restore", state="up", ended=ended)
            return
        # The link the burst took, given back: not new work of its own, so a
        # release an auto-lock round left for its read rides on (plan B DO-1).
        self._begin_work("restore", keeps_release=True)
        try:
            self.logs("burst_restore", state="connecting", ended=ended)
            await self._async_connect(purpose="restore", fenced=True)
        except CONNECT_FAILURES as err:
            # A teardown is no failure: the connect's own record says why
            # (`connect_failed reason=stopping`), and `failed` is an alarm.
            if not self._stopping:
                self.logs("burst_restore", state="failed", ended=ended,
                          error=type(err).__name__, detail=str(err)[:200])
        else:
            self.logs("burst_restore", state="connected", ended=ended)
        finally:
            await self._end_work("restore")

    @callback
    def _halt_burst_hold(self) -> None:
        """Teardown (`async_stop`, beside `_halt_manager`): the timer
        cancelled, every waiter released (it raises `NotConnected` under
        `_stopping`). Nothing holds across a reload; a copy told after this
        is ignored. The pairing is cleared, and a read waiting for its push
        is woken."""
        self._end_burst_hold("stopping")
        self._burst_pairing_clear()
        self._burst_push_event.set()

    def _burst_cut_since(self, read_began: float) -> bool:
        """Whether the burst release let our link go at or after `read_began`
        (loop time): the read that failed was cut by it (`confirm_read_failed
        burst_cut`, BD-35; `access_log_failed burst_cut`, session 160). Dated
        by the release, not the start of blocking (review 2026-11-05): a read whose
        own connect was in flight at the burst is sent after blocking began
        and cut by the release that follows, and blocking that restarts while a
        read waits for it lets nothing go. The read is spent as any failed
        read is -- counted for the house check, never un-counted."""
        return self._burst_released_at is not None and self._burst_released_at >= read_began

    def _since_burst_s(self) -> float | None:
        """Seconds since blocking last started, on the loop's clock."""
        if self._burst_hold_since is None:
            return None
        return round(self._loop.time() - self._burst_hold_since, 2)

    # ── The development numbers ───────────────────────────────────────────

    @callback
    def set_burst_hold_dev(self, *, silence_s: float | None = _UNSET,
                           limit_s: float | None = _UNSET,
                           pair_s: float | None = _UNSET,
                           push_wait_s: float | None = _UNSET, by: str = "dev") -> None:
        """Development only (owner, 2026-11-01: "I would prefer if these
        numbers are adjustable. Dev only."): the overlay's *Burst silence* and
        *Burst hold limit* numbers, and the pairing's two (rework #50:
        `pair_s`, `push_wait_s`). A number not given is left alone; None
        goes back to its constant. Each change is written
        (`burst_hold_changed number= value= was= by= constant=`). Read at every use: a new limit is used the
        next time blocking starts, never by a running one; a new silence by the next copy.
        Nothing in the published integration calls it."""
        for key, value in (("silence_s", silence_s), ("limit_s", limit_s),
                           ("pair_s", pair_s), ("push_wait_s", push_wait_s)):
            if value is _UNSET:
                continue
            was = getattr(self, _BURST_NUMBERS[key])
            if value is None:
                self._burst_hold_override.pop(key, None)
            else:
                self._burst_hold_override[key] = float(value)
            new = getattr(self, _BURST_NUMBERS[key])
            if new != was:
                self.logs("burst_hold_changed", number=key, value=new, was=was, by=by,
                          constant=value is None)


__all__ = ["BURST_SILENCE_S", "BURST_HOLD_MAX_S", "BurstHoldMixin"]
