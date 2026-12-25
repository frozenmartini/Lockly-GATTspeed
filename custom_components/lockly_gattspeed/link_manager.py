"""The connection manager: one owner of the link, one timer.

The link has one owner (owner's connection policy, 2026-10-13, § 1 *One owner,
one timer*). No flow, switch or door hold owns it. Every piece of work
that needs the lock -- a command and its confirm, a demand read, a door's read,
the daily status, the hardware auto-lock watch's read -- says so here when it
starts and when it ends, and the manager decides what happens to the link in
between and afterwards:

```text
work starts  -> the idle window (if any) is cancelled; the link is acquired or
                reused by the work itself (a cold connect, or the one that is up)
work ends    -> the finish rule: start the idle window (60 s, 30 s on a 0x22 lock),
                on every lock -- Apple Home in use or not (owner, 2026-11-02:
                "There's no longer be any rule about Apple home disconnect
                after command. Default with keep alive.")
                a maintenance read (`tail="no_tail"`) neither starts nor resets
                the window: it lets go if no window runs, else leaves it alone
                setup (the connect at an integration load or a Home Assistant
                restart) ends `no_tail` too, Apple Home or not (owner,
                2026-10-17): the link is let go when its reads end, so no
                window and no keepalive follow it; work that ends while setup
                still runs keeps its own window (`OWES_THROUGH`, 2026-10-18)
the window   -> its own clock, "work finished at"; new work cancels it; a drop
                ends it; at expiry the link is let go
```

**One development exception** (plan B DO-1, `set_autolock_release_dev`): with
the switch on, an auto-lock round whose own lock was confirmed ends `no_tail`
(`by=AUTOLOCK_RELEASE`) after its log read -- at the round's end, or at the end
of the push read still to come (`_release_after_read`, `RELEASE_READS`) --
unless, at that finish, the door is open, the bolt is not known locked or the
lock shows Jammed: then the window, `link_finish release_kept`.

**Keepalive** (four zero bytes every `KEEPALIVE_INTERVAL_S`) runs whenever the
link is up and stops when the link is let go: during a window, and during
work that sends nothing for a while (Auto Unlock's connect press holds the
link for up to 60 s, policy § 3 step 1). It is timed from the last write
(`_last_write`), which is **not** the window's clock: a keepalive write never
moves `_work_finished_at`.

**Nothing reconnects an idle link.** A drop ends the window; the next work
connects cold, through the radio line, as the command line already does.

This is one part of `LocklyLink`, which takes it in as a base class. It sends
nothing to the lock but the keepalive's zero bytes.

State it owns: `_work` (scope -> count
of the work running under that name), `_window_owed` (work by the policy
ended while other work ran, so the finish owes a window; also cleared by
the release read's end, `link_activity.py`), `_idle_timer`, `_idle_due_at`,
`_idle_after`, `_work_finished_at`, `_keepalive_timer`, `_last_write`,
`_keepalives_at_last_summary`; and, for the development switch *Release
after the auto-lock read* (plan B DO-1), `_autolock_release_on`,
`_release_after_read` (also cleared by a drop, `link.py`, and by the read's
end, `link_activity.py`) and `_release_by`. The finish that would spend that
release reads `door_open`, `jammed` and `locked_now` first
(`_autolock_release_kept`). `_init_manager()` (one call in
`LocklyLink.__init__`) makes `_idle_timer`, `_idle_due_at`, `_idle_after`,
`_work_finished_at`, `_keepalive_timer`, `_keepalives_at_last_summary`,
`_release_by`, `_idle_window_override` and `_unread_push_timer`; the rest
are made in `LocklyLink.__init__`.

State it reads and other parts write: `connected`, `_client`, `keepalives`,
`_keepalives_at_connect`, `_connect_lock`, `_operation_lock`,
`_motor_pending` (the motor's), `_stopping`,
`_loop` and the `_confirming` property (the motor's); and `hass`, `address`
and `logs`, which every part uses.

Host methods it calls: `_async_connect` (`link_connect.py`),
`_async_drop_transport` and `_fire` (`link.py`), `_schedule_log_read`
(`link_activity.py`).

**The 6-minute read** (owner, 2026-12-05; rulebook § 2): a Wi-Fi push that
moved the bolt and whose record no read has brought in `UNREAD_PUSH_READ_S`
gets one log read that connects for itself and lets go at its end
(`_sync_unread_push_timer`, `_unread_push_timer`, also created by
`_init_manager()`; it reads `_bolt_push_utc`, `_page_asked_utc` and
`_publisher_attached`, the console's).
"""

from __future__ import annotations

import asyncio

from bleak_retry_connector import BLEAK_RETRY_EXCEPTIONS

from homeassistant.core import callback

from datetime import datetime, timezone

from .const import (
    IDLE_WINDOW_OLDER_S,
    IDLE_WINDOW_S,
    KEEPALIVE_INTERVAL_S,
    KEEPALIVE_SUMMARY_EVERY,
    UNREAD_PUSH_READ_S,
    WRITE_UUID,
)
from .link_errors import CONNECT_FAILURES

WINDOW_TAIL = "window"
"""`tail` of work that is work by the policy: it ends in the finish rule."""

NO_TAIL = "no_tail"
"""`tail` of a maintenance or scheduled observation read (K DECISIONS, call
8): protected while it runs, it neither starts nor resets the window. Setup
ends with it too (owner, 2026-10-17: no keepalive after an integration or Home
Assistant restart), though it is not a maintenance read (`OWES_THROUGH`)."""

WINDOW_ZERO = "window_zero"
"""`link_released` reason when the window's length is 0 s: the link is let go
the moment the work finishes (rework #118; an older-command lock's length)."""

MAINTENANCE = frozenset({"poll", "status_refresh", "relock_watch", "nosensor_read",
                         "jam_check", "advert_read", "push_switches", "window_end_read",
                         "unread_push_read"})
"""The maintenance reads that finish `no_tail` (K DECISIONS, call 8). Work
by the policy that ends while only these still run owes the window to the
finish: a read that happens to end last neither extends the window nor
takes it away (review R P3-1). A round of the Home Assistant auto-lock is
not maintenance: it keeps the window, as the command inside it does.
`advert_read` is the advert's read (Step C, AR-31): it lets the link go at
its end, so a command that ends while it still runs keeps its own window
(`OWES_THROUGH`). `push_switches` is the notification switches' check and
the repair's set (rework #39, `link_push_switches.py`). `window_end_read` is
the window's end read (rework #62): it neither starts nor cancels a
window, and lets the link go at its end when none is left. `unread_push_read`
is the 6-minute read (owner, 2026-12-05): it may connect for itself, and lets
the link go at its end, as the advert's read does."""

OWES_THROUGH = MAINTENANCE | {"setup"}
"""Work still running that does not take a finished command's window: the
maintenance reads, and setup (owner, 2026-10-18: setup's own ending lets go,
but a press or a read by the policy that ends while setup still runs keeps its
window, whichever of the two ends last)."""


AUTOLOCK_RELEASE = "autolock_release"
"""`by` of the finish that lets the link go after an auto-lock round, with
the development switch on (`set_autolock_release_dev`, plan B DO-1)."""
RELEASE_READS = frozenset({"burst"})
"""The log reads an auto-lock round's release waits for when its own read is
still to come (`_release_after_read`): on an Apple Home lock the read after
the burst, which brings the same record and runs on the reconnect at the open
(plan B DO-1, the Apple-hub case). The round's own `0x94` is its confirm's
(rework #62)."""


class ManagerMixin:
    """One owner of the link and one timer; see the module docstring.

    Safety-adjacent: `_finish_locked` keeps the guards that stop a release
    from stranding a command -- a read or command in flight, a command waiting
    for the radio, a confirm still watching. Nothing disconnects, and the
    window cannot run out, between a transaction's first read and its confirm.
    Change them only with that in mind.
    """

    def _init_manager(self) -> None:
        """The state this part owns (one call in `LocklyLink.__init__`)."""
        self._keepalive_timer: asyncio.TimerHandle | None = None
        self._keepalives_at_last_summary = 0
        self._unread_push_timer: asyncio.TimerHandle | None = None
        """The 6-minute read's timer (`link_manager._sync_unread_push_timer`):
        armed while a Wi-Fi push that moved the bolt has no read of its
        record."""
        self._idle_window_override: float | None = None
        """The idle window's length set by the development overlay
        (`link_manager.set_idle_window_s`); None is `idle_window_default_s`."""
        self._release_by: str | None = None
        """A release asked for by work that ended while other work ran
        (`_end_work(by=)`): the `by` of the finish that lets the link go."""
        self._idle_timer: asyncio.TimerHandle | None = None
        self._idle_due_at: float | None = None
        self._idle_after: str | None = None
        self._work_finished_at: float | None = None
        """The idle window's own clock: when the work that started it ended."""

    # ── What the entities and diagnostics may ask ─────────────────────────

    @property
    def available(self) -> bool:
        """"Can this still be commanded." Disconnected is the resting state,
        and a press waits for a connect of its own (the command line), so the
        lock is available whenever this object is not being torn down."""
        return not self._stopping

    @property
    def active_work(self) -> tuple[str, ...]:
        """The names of the work running now, for diagnostics."""
        return tuple(sorted(self._work))

    @property
    def window_open(self) -> bool:
        """Whether the idle window is running: the link is up with no work,
        waiting for more, and will be let go when the window runs out."""
        return self._idle_timer is not None

    # ── Work ──────────────────────────────────────────────────────────────

    @callback
    def _begin_work(self, scope: str, *, tail: str = WINDOW_TAIL,
                    keeps_release: bool = False) -> None:
        """Work that needs the lock starts. Work by the policy cancels the
        window; a maintenance read (`tail="no_tail"`) leaves it running.

        Any work starting ends a release an auto-lock round left for its log
        read (`_release_after_read`), except that read itself and the burst's
        restore of the link it took (`keeps_release`); work by the policy
        also ends a release still owed to the finish (`_release_by`): its
        own window wins."""
        self._work[scope] = self._work.get(scope, 0) + 1
        if not keeps_release:
            self._release_after_read = False
        if tail == WINDOW_TAIL:
            self._release_by = None
            self._cancel_window("cancelled", by=scope)

    async def _end_work(self, scope: str, *, tail: str = WINDOW_TAIL,
                        by: str | None = None) -> None:
        """Work ends. The last work to end runs the finish rule; while any
        other work runs, nothing happens here -- that work finishes. `by`
        names a release this end asks for (`AUTOLOCK_RELEASE`, with `tail`
        `no_tail`): kept for the finish, whichever work ends last."""
        if by is not None:
            self._release_by = by
        count = self._work.get(scope, 0)
        if count <= 1:
            self._work.pop(scope, None)
        else:
            self._work[scope] = count - 1
        if tail == WINDOW_TAIL and self._work and set(self._work) <= OWES_THROUGH:
            # Owed to the finish though a maintenance read or setup ends
            # after this (review R P3-1: the read ending last used to release
            # the link where the command's window was due; setup the same,
            # owner 2026-10-18).
            self._window_owed = True
        if self._work or self._stopping:
            return
        await self._async_finish(scope, WINDOW_TAIL if self._window_owed else tail)

    @callback
    def _drop_work(self, scope: str) -> None:
        """Work that failed, whose owner tears the link down next (setup:
        `async_stop` follows the exception): the scope ends with no finish
        rule, so a failed setup neither starts a window nor writes a finish."""
        count = self._work.get(scope, 0)
        if count <= 1:
            self._work.pop(scope, None)
        else:
            self._work[scope] = count - 1

    # ── The finish rule ───────────────────────────────────────────────────

    async def _async_finish(self, after: str, tail: str) -> None:
        """Run the finish rule once nothing is working.

        Under the connect lock, so a connect cannot start while the radio is
        still letting go (code review 2026-09-24 #7): a Sidecar answers "busy"
        until its disconnect reaches IDLE. Waiting here also means a connect
        in progress finishes first, so the guards are read after it.
        """
        async with self._connect_lock:
            await self._finish_locked(after, tail)

    async def _finish_locked(self, after: str, tail: str) -> None:
        """`_async_finish`'s body; the caller holds `_connect_lock`.

        ⚠️ **Being blocked is a deferral, not a decision.** Every guard below
        returns and says so, and whatever was blocking ends its own work and
        runs this again -- the motor, the confirm, every read -- so the
        deferral is picked up rather than dropped (2026-09-21: a release
        deferred behind a scheduled read was never retried, and the radio
        stayed held for 17 s).
        """
        if self._stopping:
            # Teardown lets go itself.
            return
        if self._work:
            return
        if self._operation_lock.locked():
            self.logs("release_deferred", reason="a read or command is in flight")
            return
        if self._motor_pending:
            # A command is waiting for the operation lock, which a read has
            # just let go of: `locked()` is False in that instant. Releasing
            # here would send the command back to waiting for a connect of
            # its own, a needless one, for an auto-lock's round too.
            self.logs("release_deferred", reason="a command is waiting for the radio")
            return
        if self._confirming:
            self.logs("release_deferred", reason="a confirm is still watching")
            return
        # Past the deferrals: the finish is decided now, so the owed window
        # is paid (or moot) here, and a release owed to it is spent.
        self._window_owed = False
        by, self._release_by = self._release_by, None
        if not self.connected and self._client is None:
            # Nothing is up: nothing to keep and nothing to let go. A window
            # that was running ended with the drop (`_disconnected`).
            self._clear_window()
            return
        kept = None
        if tail == NO_TAIL and by == AUTOLOCK_RELEASE:
            # Judged here, where the link would go, not at the round's end:
            # never the window after an unlock or a door-open read (policy
            # § 3, the HA auto-lock's step 3). A keypad or thumbturn unlock
            # the push read brought, or a door opened while that read held
            # the radio (its own read skipped `busy`, so no work began to end
            # the release), keeps the window.
            kept = self._autolock_release_kept()
            if kept is not None:
                tail = WINDOW_TAIL
        if tail == NO_TAIL:
            # `by`: the auto-lock round's release (`AUTOLOCK_RELEASE`), when a
            # maintenance read or the push read ended after the round.
            extra = {"by": by} if by is not None else {}
            if self._idle_timer is not None:
                # A maintenance read on a window link: the window goes on
                # from where it was (policy § 2: maintenance does not extend
                # the window).
                self.logs("link_finish", rule=NO_TAIL, after=after, window="kept", **extra)
                return
            self.logs("link_finish", rule=NO_TAIL, after=after, **extra)
            await self._async_release(NO_TAIL)
            return
        extra = {"release_kept": kept} if kept is not None else {}
        if self.idle_window_s <= 0:
            # A window of 0 s: let go the moment our work finishes (owner,
            # 2026-12-18, rework #118: "The faster we let go, the better.").
            # The older-command (`0x22`) lock's length: it sends no broadcast
            # while the link is up, and nothing comes over the link unasked.
            self.logs("link_finish", rule=WINDOW_TAIL, after=after, seconds=0, **extra)
            await self._async_release(WINDOW_ZERO)
            return
        self.logs("link_finish", rule=WINDOW_TAIL, after=after, **extra)
        self._start_window(after)

    def _autolock_release_kept(self) -> str | None:
        """Why an auto-lock round's release (`AUTOLOCK_RELEASE`) keeps the
        window after all, at the finish that would let the link go: the door
        is open (`door_open`), the lock shows Jammed, or the bolt is not
        known locked now (`not_locked`: an unlock read after the round).
        None: the release goes ahead. Reads only."""
        if self.door_open is True:
            return "door_open"
        if self.jammed:
            return "jammed"
        if self.locked_now is not True:
            return "not_locked"
        return None

    async def _async_release(self, reason: str) -> None:
        """Let the link go, and say so once if something was open."""
        self._clear_window()
        self._carrier_source = None  # `carrier_source` (B21-20)
        had_client, was_connected = await self._async_drop_transport("releasing the link")
        if not (had_client or was_connected):
            # Nothing was open, so nothing was released. Saying otherwise put
            # two `link_released` records in the file for one disconnect.
            return
        self.logs("link_released", reason=reason,
                  keepalives=self.keepalives - self._keepalives_at_connect)
        self._fire()

    # ── The idle window ───────────────────────────────────────────────────

    @property
    def older_command(self) -> bool:
        """Whether this is an older-command (`0x22`) lock. False while the
        model is not yet known (no status read has answered): until then the
        lock is handled as a `0x52` lock."""
        caps = self.caps
        return caps is not None and not caps.supports_82_cmd

    @property
    def idle_window_default_s(self) -> float:
        """The idle window every install runs, by the lock's motor command:
        `IDLE_WINDOW_OLDER_S` (0 s: let go when the work finishes; owner,
        2026-12-18, rework #118) on an older-command (`0x22`) lock,
        `IDLE_WINDOW_S` (60 s) on a `0x52` lock and while the model is not
        yet known (no status read has answered)."""
        return IDLE_WINDOW_OLDER_S if self.older_command else IDLE_WINDOW_S

    @property
    def idle_window_s(self) -> float:
        """How long the idle window runs: `idle_window_default_s`, unless the
        development overlay set another length for this install
        (`set_idle_window_s`). Every `link_window started` record carries it."""
        override = self._idle_window_override
        return self.idle_window_default_s if override is None else override

    @callback
    def set_idle_window_s(self, seconds: float | None, by: str = "dev") -> None:
        """Development only (owner, 2026-10-13: "I try 60s first but I might
        change the number higher or lower when we get the report from real
        users"): the overlay's *Idle window* number sets the window's length
        (owner, 2026-10-26, `plans/race-length-and-devices-20261026.md`
        Part 2; it was the install marker's `idle_window_s:` line). None goes
        back to `idle_window_default_s`. A change is written (`idle_window_changed`).
        Nothing in the published integration calls it; it takes effect from
        the next window, never re-times a running one."""
        old = self.idle_window_s
        self._idle_window_override = None if seconds is None else float(seconds)
        new = self.idle_window_s
        if new != old:
            self.logs("idle_window_changed", old_s=old, new_s=new, by=by,
                      constant=seconds is None)

    @property
    def autolock_release_dev(self) -> bool:
        """Whether the development switch *Release after the auto-lock read*
        is on (`set_autolock_release_dev`)."""
        return self._autolock_release_on

    @callback
    def set_autolock_release_dev(self, on: bool, by: str = "dev") -> None:
        """Development only (owner, 2026-11-08, plan B DO-1; the overlay's
        *Release after the auto-lock read* switch): on, an auto-lock round
        whose own lock was confirmed lets the link go after its log read
        instead of starting the window -- every round of the auto-lock's
        code, the Home Assistant auto-lock's, the lock-retry spot's and the
        lock-back's (owner, 2026-11-09: "Release on All of them from the same
        code."). Off, what every install does: the window. Live: taken at
        the next round's end. A change is written (`autolock_release_changed`).
        Nothing in the published integration calls it."""
        was, self._autolock_release_on = self._autolock_release_on, bool(on)
        if self._autolock_release_on != was:
            self.logs("autolock_release_changed", on=self._autolock_release_on,
                      was=was, by=by)

    @callback
    def _start_window(self, after: str) -> None:
        """Start the idle window, timed from now: work has just finished."""
        if self._idle_timer is not None:
            self._idle_timer.cancel()
        now = self._loop.time()
        self._work_finished_at = now
        self._idle_after = after
        seconds = self.idle_window_s
        self._idle_due_at = now + seconds
        self._idle_timer = self._loop.call_at(self._idle_due_at, self._window_expired)
        self.logs("link_window", state="started", after=after, seconds=seconds)
        self._schedule_keepalive()

    @callback
    def _cancel_window(self, state: str, **fields) -> None:
        """End a running or overdue window, and say why: `cancelled` by new
        work, `dropped` by the link going down."""
        if self._idle_due_at is None:
            return
        idle_s = (round(self._loop.time() - self._work_finished_at, 1)
                  if self._work_finished_at is not None else None)
        after = self._idle_after
        self._clear_window()
        self.logs("link_window", state=state, after=after, idle_s=idle_s, **fields)

    @callback
    def _clear_window(self) -> None:
        if self._idle_timer is not None:
            self._idle_timer.cancel()
            self._idle_timer = None
        self._idle_due_at = None
        self._idle_after = None

    @callback
    def _window_expired(self) -> None:
        """The window ran out with no new work: let the link go."""
        self._idle_timer = None
        if self._stopping or self._idle_due_at is None:
            return
        self.hass.async_create_background_task(
            self._async_window_expired(), f"lockly_gattspeed idle window {self.address}"
        )

    async def _async_window_expired(self) -> None:
        after = self._idle_after
        async with self._connect_lock:
            if self._stopping or self._idle_due_at is None:
                return  # new work cancelled it while this waited for the lock
            idle_s = (round(self._loop.time() - self._work_finished_at, 1)
                      if self._work_finished_at is not None else None)
            self._clear_window()
            # A release left for a read that never came is over: the window
            # had the link instead.
            self._release_after_read = False
            self.logs("link_window", state="expired", after=after, idle_s=idle_s)
            if self._work:
                # A maintenance read is running on the link: it lets go on its
                # way out (`tail="no_tail"` with no window left).
                self.logs("release_deferred", reason="a read is in flight")
                return
            if (self.connected and self._window_end_read_due()
                    and self._schedule_log_read("window_end")):
                # A push moved the bolt since the last answered page was
                # asked for: one 0x94 / 0x04 on this link, the last thing
                # before it lets go, brings its record for the Logbook row
                # (rework #62). Its end lets the link go (`no_tail`, no
                # window left). A Home Assistant auto-lock round that took
                # the link cancelled this window: its confirm's own 0x94 is
                # that page.
                return
            await self._async_release("window_expired")

    def _window_end_read_due(self) -> bool:
        """Rework #62: a push moved the bolt after the last answered page
        was asked for (`_bolt_push_utc` > `_page_asked_utc`), so the records
        of that change have not been read yet. Reads only."""
        pushed = self._bolt_push_utc
        asked = self._page_asked_utc
        return pushed is not None and (asked is None or pushed > asked)

    @callback
    def _halt_manager(self) -> None:
        """Teardown (`async_stop`): no timer of the manager's may fire later,
        and a late `_end_work` finishes nothing (`_stopping` is set first)."""
        self._clear_window()
        self._cancel_keepalive()
        self._cancel_unread_push_timer()
        self._work.clear()
        self._window_owed = False
        self._release_after_read = False
        self._release_by = None

    # ── The 6-minute read (owner, 2026-12-05) ─────────────────────────────

    @callback
    def _sync_unread_push_timer(self) -> None:
        """Arm or cancel the 6-minute read's timer. While a Wi-Fi push that
        moved the bolt has no read of its record (`_window_end_read_due`) and
        no timer runs, one is armed for `UNREAD_PUSH_READ_S` after that push;
        when nothing is unread, a running one is cancelled. Called when a push
        moved the bolt, after each answered page and at the publisher's
        attach; never before that attach (a read then would move the bookmark
        with nobody to write its rows). Nothing is saved for it: after a
        restart the restored times arm it again, at the attach."""
        if not self._window_end_read_due():
            self._cancel_unread_push_timer()
            return
        if (self._stopping or not self._publisher_attached
                or self._unread_push_timer is not None):
            return
        age = (datetime.now(timezone.utc) - self._bolt_push_utc).total_seconds()
        self._unread_push_timer = self._loop.call_later(
            max(0.0, UNREAD_PUSH_READ_S - age), self._unread_push_fired)

    @callback
    def _cancel_unread_push_timer(self) -> None:
        if self._unread_push_timer is not None:
            self._unread_push_timer.cancel()
            self._unread_push_timer = None

    @callback
    def _unread_push_fired(self) -> None:
        """6 minutes after a push with no read of its record: one `0x94` (or
        `0x04`), on the link if it is up, else by connecting for it; it lets
        the link go at its end (`unread_push_read`). A read that gives up is
        not asked again: the next push starts a new 6 minutes, and any
        connect brings the record as today."""
        self._unread_push_timer = None
        if self._stopping or not self._publisher_attached:
            return
        waited_s = self._unread_push_waited_s()
        if not self._window_end_read_due():
            self.logs("unread_push_read", state="not_needed", waited_s=waited_s)
            return
        started = self._schedule_log_read("unread_push")
        self.logs("unread_push_read", state="asked" if started else "not_started",
                  waited_s=waited_s)

    def _unread_push_waited_s(self) -> float | None:
        """Seconds since the Wi-Fi push that moved the bolt, one decimal,
        for `unread_push_read`."""
        pushed = self._bolt_push_utc
        return (round((datetime.now(timezone.utc) - pushed).total_seconds(), 1)
                if pushed is not None else None)

    # ── Reads that connect for themselves ─────────────────────────────────

    def _may_connect_to_read(self) -> bool:
        """Whether a read may bring the link up itself: not during teardown."""
        return not self._stopping

    async def _async_connect_to_read(self, trigger: str) -> bool:
        """Connect for a read if the link is down. Returns whether the link is
        up. A read is safe to repeat, and so is the connection that carries
        it; the release is the caller's `_end_work`, as for a command."""
        if self.connected:
            return True
        if not self._may_connect_to_read():
            return False
        # The burst's read waited out the hold before its connect
        # (`_burst_read_due`): an `open` it saw is handed on once.
        after_open = trigger == "burst" and self._burst_read_ended == "open"
        self._burst_read_ended = None
        try:
            await self._async_connect(fenced=True, after_open=after_open)
        except CONNECT_FAILURES as err:
            self.logs("read_connect_failed", trigger=trigger,
                      error=type(err).__name__, detail=str(err))
            return False
        return self.connected

    # ── Keepalive ─────────────────────────────────────────────────────────

    @callback
    def _cancel_keepalive(self) -> None:
        if self._keepalive_timer:
            self._keepalive_timer.cancel()
            self._keepalive_timer = None

    @callback
    def _schedule_keepalive(self) -> None:
        """Re-armed from the last write, not from a fixed tick.

        `max(0, INTERVAL - since_last_write)` means a real command defers the
        keepalive instead of stacking on top of it. `loop.call_later`, never
        `asyncio.sleep` in a task: a sleeping task that is cancelled at the
        wrong moment leaves the link to die quietly at the ~9.2 s mark.
        """
        self._cancel_keepalive()
        if self._stopping or not self.connected:
            return
        delay = max(0.0, KEEPALIVE_INTERVAL_S - (self._loop.time() - self._last_write))
        self._keepalive_timer = self._loop.call_later(delay, self._fire_keepalive)

    @callback
    def _fire_keepalive(self) -> None:
        self._keepalive_timer = None
        self.hass.async_create_background_task(
            self._async_keepalive(), f"lockly_gattspeed keepalive {self.address}"
        )

    async def _async_keepalive(self) -> None:
        """Four zero bytes. **Counted here, and deliberately not logged here.**

        At `KEEPALIVE_INTERVAL_S` this fires some 10,800 times a day on a
        link that stays up. A record per write is not a logs file. But silence
        is not acceptable either -- above the lock's idle timeout this write is
        the only thing holding the link up, which makes it the most likely
        thing to fail and the least likely to be noticed -- so a summary lands
        every `KEEPALIVE_SUMMARY_EVERY` writes with the interval actually
        achieved. It moves `_last_write` only: the window's clock is
        `_work_finished_at`.
        """
        if self._operation_lock.locked():
            # A command is traffic. It resets the lock's idle timer by itself,
            # and interleaving a write with an exchange risks a reply landing
            # in the wrong buffer.
            self._schedule_keepalive()
            return
        client = self._client
        if client is None or not self.connected:
            return
        try:
            await client.write_gatt_char(WRITE_UUID, bytes(4), response=False)
        except BLEAK_RETRY_EXCEPTIONS as err:
            self.logs("keepalive_failed", error=type(err).__name__, detail=str(err))
            return  # the disconnect callback owns what follows
        self.keepalives += 1
        self._last_write = self._loop.time()
        if self.keepalives - self._keepalives_at_last_summary >= KEEPALIVE_SUMMARY_EVERY:
            self._keepalives_at_last_summary = self.keepalives
            self.logs("keepalive_summary", keepalives=self.keepalives,
                      unsolicited=self.unsolicited)
        self._schedule_keepalive()
