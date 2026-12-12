"""Connecting: one connect at a time, a record of each try, and the link it
brings up (owner, 2026-10-08).

Until 2026-10-08 one `establish_connection` call made every try of a connect:
up to four, twenty seconds each, the radio chosen again inside the library and
nothing written down until the whole connect ended. A radio the person picked
was pinned for all four, so a pick that would not connect cost 40 s before
the third try landed on it anyway (7:50 AM that day). Now:

* **A connect is a run** (`ConnectRun`, `connect_started` to its end): every
  record of it carries `connect_id`, and every try in it is its own
  `establish_connection` with `max_attempts=1`, or one Sidecar `lockly_connect`
  -- each with its own record (`connect_try`).
* **The tries are the radio line's turns** (`link_radio_line.py`, the owner's
  design of 2026-10-08 evening, hand-on of Step W4): every radio in the line
  is asked in order, each as the lock's advert hands the turn on, round again
  until the run's bound.
* **One connection to the lock at a time, shared** (§ 00.2 gap 9): a command
  or a read joins the run under way, whatever radio it is going through.
* **Leaving a try never hammers a proxy** (the owner's 2026.9.1 rule). On the
  host's adapter, a USB dongle or a proxy on ESPHome 2026.10.0 or later the
  try's task is cancelled, which ends the pending connect cleanly; a Sidecar
  is told to let go. On an older ESPHome proxy nothing is cut from Home
  Assistant's side: 2026.9.1 only schedules that disconnect and repeated cuts
  jam the board (esphome#19858). Its try runs out on the board; inside the run
  it can still win, and once the run is over a link it brings up late is used
  if a command is still waiting, and let go at once otherwise. That board gets
  no second connect until its try has ended.

It is one part of `LocklyLink`, which takes it in as a base class: the connect
itself (`_async_connect`), the run's records, and the tries' ends. The line --
which radio, when -- is `link_radio_line.py`; the Sidecar's turn is
`link_sidecar.py`.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from contextlib import suppress
from functools import partial
from typing import Any, NamedTuple

from bleak.exc import BleakCharacteristicNotFoundError
from bleak_retry_connector import (
    BLEAK_RETRY_EXCEPTIONS,
    BleakClientWithServiceCache,
    close_stale_connections_by_address,
    establish_connection,
)

from homeassistant.components import bluetooth
from homeassistant.core import callback

from .const import LATE_LINK_PARK_S, NOTIFY_UUID, RACE_SIGNAL_BEATS, WRITE_UUID
from .link_errors import _LOGGER, NotConnected
from .radio_signals import RadioSignals
from .routing import Route, attempts_of, proxy_cuts, radio_kind
from .sidecar import is_sidecar


class TryRecord:
    """One try of a connect: one radio's turn in the radio line.

    The radio is the one the try was routed through, as the client reports it
    (`routed`); until then -- and for a client without the routing seam --
    the radio the try was meant for, if any. A Sidecar's try is the one
    `lockly_connect` of its turn (`kind` `sidecar`)."""

    __slots__ = ("run", "n", "route", "task", "source", "name", "kind",
                 "started", "ended", "outcome", "left", "lingers", "won",
                 "heard_age_s", "round", "answer_by",
                 "tier", "target_beat", "lead_s", "cut_at", "uncharged", "key",
                 "device")

    def __init__(self, run: ConnectRun, n: int, route: str,
                 source: str | None, kind: str | None, name: str | None) -> None:
        self.run = run
        self.n = n
        self.route = route
        """Why this radio was asked: `sidecar` (the lock's own door board),
        `unlock` (Auto Unlock's board), `race` (one of the best three),
        `fill` (an empty place filled from below the floor, MS3-09) or `ha`
        (Home Assistant's own choice, with no routing seam or no radio
        known)."""
        self.task: asyncio.Task | None = None
        self.source = source
        self.name = name
        self.kind = kind
        self.started = time.monotonic()
        self.ended: float | None = None
        self.outcome: str | None = None
        self.left = False
        """No longer waited for, but still running (an older proxy's try)."""
        self.lingers = False
        """Left running past the end of its connect (`_lingering`)."""
        self.won = False
        self.heard_age_s: float | None = None
        self.round = 1
        self.answer_by: float | None = None
        """Loop time by which the try's answer is due -- a Sidecar's only:
        the board's own bound (its `timeout_ms`, read from the beat or
        `SIDECAR_TRY_MS`) and `TURN_ANSWER_S` for its answer
        (`SidecarClient.turn_s`); a board that has not answered by then is
        cut (`_sidecar_turn_over`). None for every other try, which runs to
        the library's own end or the round's cut."""
        self.tier: str | None = None
        """The round's tier this try was asked in (Step MS-3): `sidecar`,
        `race` or `fill`. Set when the try is asked."""
        self.target_beat: int | None = None
        """The predicted advert the request was meant for (None with no
        prediction); `lead_s` how long before it the request left; `cut_at`
        when the round cuts it, on `time.monotonic()` (MS3-17)."""
        self.lead_s: float | None = None
        self.cut_at: float | None = None
        self.uncharged: str | None = None
        """Why a failure of this try was charged to nobody: `silent` (the
        heartbeat was in a declared silence -- a silent lock says nothing
        about the radio). None when charged, or not failed."""
        self.key: str | None = None
        """Its place in its run's line (`Member.key`), set when it is asked."""
        self.device: str | None = None
        """Whose `BLEDevice` the try was handed (`_try_device`): `own`, the
        radio's own copy, or `ha`, Home Assistant's. None for a Sidecar's."""

    def routed(self, route: Route) -> None:
        """Called by the routed client at each routing decision: the radio
        the try really went through. The turn's label stays the line's."""
        self.source, self.name = route.source, route.name
        if route.kind is not None:
            self.kind = route.kind

    @property
    def running(self) -> bool:
        return self.task is not None and not self.task.done()


class ConnectRun:
    """One connect, from `connect_started` to its end: every record of it
    carries `connect_id`."""

    def __init__(self, purpose: str, fenced: bool) -> None:
        self.connect_id = f"c-{uuid.uuid4().hex[:8]}"
        self.purpose = purpose
        self.fenced = fenced
        self.started = time.monotonic()
        self.loop_started: float = 0.0
        """The run's start on the event loop's clock, which the line's bound
        is counted on (`_new_run` sets it)."""
        self.tries: list[TryRecord] = []
        self.phase = "wait"
        """`wait` (made, the line not yet entered), `line` (the radio line),
        `transport` (up; first write and subscribe), `done`."""
        self.command_waiting = asyncio.Event()
        """A command waits on this run (spot 1 or 2 of the command line): a
        late link is used for it."""
        self.for_command: str | None = None
        """The command whose own connect this is, if any."""
        self.wake = asyncio.Event()
        """Wakes the line: a late link handed back (`late`), a beat of the
        lock's heartbeat, a silence starting or ending."""
        self.last_beat: Any = None
        """The newest beat of the lock's heartbeat since this run began
        (`lock_heartbeat.Beat`: a packet the beat clock matched; its `stamp`
        is the packet's own time on the radios' monotonic clock, never later
        than its first copy came), or None. With no prediction the line sends
        a tier at the first beat stamped from its earliest moment (MS3-06)."""
        self.silent = False
        """The heartbeat is in a declared silence (`HEARTBEAT_SILENCE_BEATS`
        beats without a packet): a try that fails now is charged to nobody."""
        self._heartbeat_unsubs: list[Any] = []
        """Undo for the heartbeat listeners this run holds (`_new_run` adds
        them, `_end_run` removes them)."""
        self.late: list[tuple[TryRecord, Any]] = []
        """Lingering tries of earlier runs that came up while a command waits
        on this one: the link, taken as this run's winner."""
        self.winner: TryRecord | None = None
        self.rounds = 0
        """Rounds of the radio line planned so far (`race_round`)."""
        self.fail_reason: str | None = None
        """Why the run failed: `bound` (the line went round to its end) or
        `no_radio` (nothing to ask); None is an error."""
        self.resume: Any = None
        """Where a waiting command's link dropped before its frame
        (`link_radio_line.LinePlace`): this run's line carries on from the
        radio after it (owner, 2026-10-09, § 12.3). None: from the front."""
        self.place: Any = None
        """Where this run's winner stood in its line (`LinePlace`)."""
        self.abandoned: str | None = None
        """Why the connect is no longer wanted (teardown)."""
        self.open_at: float | None = None
        """The loop time of the open (`_burst_open_at`) when the connect
        waited out a burst hold that ended `open` (BF-21): the line plans
        round 1 on the GSN burst flag, waiting for it up to one beat after
        the open. None for every other run (a joiner, a `resume`, an
        `expired`)."""
        self.open_wait_s: float | None = None
        """Loop seconds from the open to round 1's plan (0.0: the flag was on
        at the first look), written on round 1's `race_round` (BF-24); None
        on every other run."""
        self.finished = asyncio.Event()
        self.error: BaseException | None = None


class RunEnded(NamedTuple):
    """What the link keeps of the run that ended last (`_last_run`): its
    `purpose`, the `rounds` of the radio line planned, the `radios` asked
    (their sources, sorted) and when it ended (`ended_at`, the loop's clock).
    Read by the connect press's failure record (`link_hold`); the run itself,
    with its tries and their tasks, is let go."""

    purpose: str
    rounds: int
    radios: tuple[str, ...]
    ended_at: float


PRESS_RACE = "press_race"
"""A connect `purpose`, development only (owner, 2026-11-08, plan B DO-2;
the overlay's *Connect press without Sidecar* switch): Auto Unlock's warm-up
connect as a race of Home Assistant's radios. Its rounds have no Sidecar tier,
as the radio line's `TEST_RACE`, and there are at most `PRESS_RACE_ROUNDS` of
them (`link_radio_line.py`) while no command waits on the run. A command
joining it (the unlock press) lifts both: the Sidecar tier and the bound come
back as for any waiting command. Off, what every install does, the warm-up
connects as `background`."""


class ConnectMixin:
    """The connect: one run at a time, its tries, and the link it brings up.

    **It never sends a motor frame.** `_async_connect` hands the link a
    connected client (first write and subscribe done) or raises. It writes
    `_connect_run` (the run in progress, read by the command queue and the
    manager), `_lingering` (older proxies' tries left running after their run,
    by radio), `_last_run` (`RunEnded`: what is kept of the run that ended
    last), `_client`, `connected`, `_link_place` (where that link stood in its
    radio line, § 12.3) and the link's per-connection state.

    State it reads and other parts write: `_stopping`, `_motor_pending`,
    `_queued`, `_autolock_waiting`, `radio_record` (through
    `_record_connect`), `heartbeat`, and `hass`, `address`, `name`, `logs`.
    It keeps `_radio_signals` (`radio_signals.RadioSignals`, the lock's
    recent signal per radio for the race's floor, Step MS-3), fed from the
    heartbeat's packets from the first run on and let go at `_line_stopping`.

    Host methods it calls: `_async_radio_line` and `_line_route`
    (`link_radio_line.py`),
    `_take_route`, `_record_connect`, `_client_class`, `_ble_device`,
    `_attribute_radio`, `_last_seen`, `_carrier_signal`, `_reachability`
    (`link_radios.py`), `_schedule_keepalive` (`link_manager.py`), and
    `_disconnected` and `_fire` (`link.py`), `_notification` (`link_wire.py`) and
    `_async_nonce_at_connect` (`link_status.py`).
    """

    # ── The connect ────────────────────────────────────────────────────────

    async def _async_connect(self, purpose: str = "command", *,
                             fenced: bool = False, after_open: bool = False) -> None:
        """`purpose` names the work: `command`, `setup`, `background` (Auto
        Unlock's warm-up) or a read's. Commands are the default.

        `fenced`: a read, or Auto Unlock's warm-up, connecting for itself.

        `after_open`: the burst's read, which waited out a hold that ended
        `open` before it got here; its round 1 is planned on the GSN burst
        flag as if this connect had waited it out.

        **One connection to the lock at a time, shared** (owner, 2026-10-08
        evening, § 00.2 gap 9): a connect already under way is joined, whatever
        radio it is going through, and its link is used as it is."""
        # the burst hold (`link_burst.py`): the first wait
        ended = await self._burst_hold_wait(purpose, fenced)
        if ended is None and after_open:
            ended = "open"
        joined = self._connect_run
        if joined is not None and joined.phase != "done":
            self.logs("connect_joined", connect_id=joined.connect_id, joiner=purpose,
                      purpose=joined.purpose)
            await joined.finished.wait()
            if self._client and self._client.is_connected:
                return
            raise NotConnected(f"{self.name}: the connect it joined did not come up")
        async with self._connect_lock:
            if self._client and self._client.is_connected:
                return
            # The second wait (review 2026-11-03 #2): a burst that came while
            # this connect was queued on the lock started a hold the first
            # wait never saw, and the burst's release found nothing to let go.
            # Waiting here, the lock held, no link of ours comes up during the
            # hold; work queued behind waits too, for at most the limit.
            ended = await self._burst_hold_wait(purpose, fenced) or ended

            run = self._new_run(purpose, fenced)
            if ended == "open":
                # Round 1 on the GSN burst flag (BF-21): the hold this connect
                # waited out (the last wait that waited) ended at the open.
                run.open_at = self._burst_open_at
            try:
                # `started` is the whole connect, every round of the radio
                # line included; the carrier's own time is from its winning
                # try's start (`transport_started`).
                started = time.monotonic()
                # Before any radio is asked: a zombie local link keeps the lock
                # from advertising, so no radio would find it free to connect
                # to (#12).
                if not run.late:
                    await close_stale_connections_by_address(self.address)
                # The radio line (`link_radio_line.py`, owner 2026-10-08
                # evening; Step MS-3): rounds on the lock's beat -- the door's
                # Sidecar first, then the best three radios at once -- round
                # again until the bound.
                client = await self._async_radio_line(run, purpose)
                transport_started = run.winner.started if run.winner else started
                route = self._line_route(run, client)
                run.phase = "transport"

                # From here until it is published, the client is ours alone: a task
                # cancelled in these waits (an unload cancelling a read that connects
                # for itself) would leave it connected, holding the lock's one link
                # until the lock's idle timer (review, 2026-10-07).
                try:
                    transport_up = time.monotonic()
                    # A connect `async_stop` did not own -- a read that connects for
                    # itself -- can come up after the stop. Kept, it reads over the
                    # stopped link, is never let go (the manager finishes nothing
                    # once `_stopping` is set) and holds the lock's one link against
                    # the reloaded entry; booked, it writes into the record the unload
                    # just saved.
                    await self._async_drop_if_unwanted(client, "transport_up")
                    self._take_route(route)
                    took: float | None = None
                    attempts = getattr(client, "lockly_attempts", None)
                    if route is not None:
                        took = transport_up - transport_started
                        if isinstance(attempts, list) and attempts:
                            # Each attempt is the radio that carried it: the winner is
                            # timed from its own start, and every attempt before it
                            # failed on its own radio -- whichever radio that was, a
                            # pick passed over included.
                            took = transport_up - attempts[-1].started
                            for failed in attempts[:-1]:
                                self._record_connect(failed.source, None)
                    # The carrier's time is booked once the link can hold a session --
                    # after the first write and the subscribe -- and a failure of
                    # either is the carrier's failure: a radio that brings the
                    # transport up fast and then loses it is not fast.
                    carrier = route.source if route is not None else None
                    self._buf.clear()
                    self._in_flight = False

                    # The lock's idle timer starts at the connection, not at our first
                    # command, and only a write to `fff1` resets it (~9-10 s). On
                    # 2026-09-21 two setups in a row lost the link 8.8 s and 9.7 s
                    # after the proxy reported it connected, with the notify
                    # subscription's descriptor write still unanswered -- the first
                    # supervision-timeout drops (reason 0x08) in every proxy log we
                    # hold. Whatever stalled between the transport and the subscribe,
                    # a keepalive written first buys the subscribe a fresh window. It
                    # is the same four zero bytes the hold writes all day; the lock
                    # ignores its content.
                    try:
                        await client.write_gatt_char(WRITE_UUID, bytes(4), response=False)
                    except BLEAK_RETRY_EXCEPTIONS as err:
                        self.logs("first_write_failed", error=type(err).__name__,
                                  detail=str(err),
                                  seconds=round(time.monotonic() - transport_up, 2))
                        self._record_connect(carrier, None)
                        await self._async_discard(client, err, carrier)
                        raise NotConnected(f"first write failed: {err}") from err
                    self.logs("transport_connected",
                              seconds=round(transport_up - transport_started, 2),
                              first_write_ms=round((time.monotonic() - transport_up) * 1000),
                              # `mtu_size` warns on BlueZ when the MTU was never
                              # read; the private field is None then, which is
                              # what the record should say.
                              mtu=getattr(client, "_mtu_size", None))

                    # Once per connection. Never per command: a CCCD write per
                    # exchange inflated every timing on the bench and manufactured an
                    # 8 s timeout that looked exactly like a hardware quirk.
                    try:
                        await client.start_notify(NOTIFY_UUID, self._notification)
                    except BLEAK_RETRY_EXCEPTIONS as err:
                        # A connection with no way to hear a reply is not a link.
                        # Publishing it as one -- which this once did, by setting
                        # `connected` above this call -- let the reconnect loop exit
                        # with entities available, no keepalive armed and every poll
                        # doomed to time out until the lock's idle timer dropped the
                        # link. Give the transport back and let the caller's retry
                        # path start over from a fresh connection.
                        #
                        # Raised as `NotConnected`, not the bleak error: setup maps
                        # that to `ConfigEntryNotReady` and retries. The raw error
                        # fell through to the catch-all and failed the entry for
                        # good -- twice, on 2026-09-21, for a transient radio fault.
                        self.logs("subscribe_failed", error=type(err).__name__,
                                  detail=str(err),
                                  seconds=round(time.monotonic() - transport_up, 2))
                        self._record_connect(carrier, None)
                        await self._async_discard(client, err, carrier)
                        raise NotConnected(f"subscribe failed: {err}") from err

                    # Again: the first write and the subscribe are waits too.
                    await self._async_drop_if_unwanted(client, "subscribed")
                except asyncio.CancelledError:
                    self.logs("connect_dropped", stage="cancelled", reason="cancelled")
                    await asyncio.shield(self._async_discard(client))
                    raise
                if took is not None:
                    self._record_connect(carrier, round(took, 2))
                self._client = client
                self.connected = True
                self._heartbeat_link_up()
                self._link_place = run.place
                self._status_this_connection = False
                self._refused_at_connect = None
                self._keepalives_at_connect = self.keepalives
                self._connected_at = self._loop.time()
                self._last_notify_at = self._last_ack_at = None
                self._last_write = self._loop.time()
                self._schedule_keepalive()
                heard_rssi, heard_by = self._last_seen()
                source, attribution = self._attribute_radio()
                self._carrier_source = source  # read by `carrier_source` (B21-20)
                # The carrier's own last reading of the lock, not the radio that
                # last heard it (2026-10-08: -91 logged, a proxy's, for a link a
                # nearer radio carried at about -71). That pair is kept beside it as
                # `heard_by` / `heard_rssi`.
                rssi, rssi_age = self._carrier_signal(source)
                self.logs("connected", seconds=round(time.monotonic() - started, 2),
                          rssi=rssi, rssi_age_s=rssi_age, source=source,
                          attribution=attribution, heard_by=heard_by,
                          heard_rssi=heard_rssi,
                          connect_id=run.connect_id, purpose=purpose)
                self._fire()
            except asyncio.CancelledError as err:
                self.logs("connect_abandoned", connect_id=run.connect_id,
                          reason=run.abandoned or ("stopping" if self._stopping
                                                   else "cancelled"),
                          seconds=round(time.monotonic() - run.started, 2),
                          tries=len(run.tries))
                self._end_run(run, err)
                raise
            except BaseException as err:
                self.logs("connect_failed", connect_id=run.connect_id, purpose=purpose,
                          seconds=round(time.monotonic() - run.started, 2),
                          tries=len(run.tries), error=type(err).__name__,
                          detail=str(err)[:200],
                          reason=run.fail_reason or "error")
                self._end_run(run, err)
                raise
            self._end_run(run, None)
        if purpose in ("background", PRESS_RACE):
            # Auto Unlock's connect press (policy § 4 *Latency* 2, owner
            # 2026-10-13), as `background` or, with the development switch,
            # as `PRESS_RACE` (plan B DO-2): an older-command lock reads
            # status now, so the unlock press finds the nonce ready. Outside
            # the connect lock; the read takes the operation lock like any
            # other.
            await self._async_nonce_at_connect("connect_nonce")

    async def _async_drop_if_unwanted(self, client: Any, stage: str) -> None:
        """Give back a connect that came up when it was no longer wanted, and
        say so: after `async_stop`."""
        if not self._stopping:
            return
        reason = "stopping"
        self.logs("connect_dropped", stage=stage, reason=reason)
        run = self._connect_run
        if run is not None and run.abandoned is None:
            # Given back, not failed (`connect_abandoned`).
            run.abandoned = reason
        if run is not None and reason == "stopping":
            # The run's own record says why too (`connect_failed reason:
            # stopping`), as when the line sees the stop first (review of
            # the fixes, 2026-10-08, finding 1).
            run.fail_reason = "stopping"
        await self._async_discard(client)
        raise NotConnected(f"connect not wanted: {reason}")

    async def _async_discard(self, client: BleakClientWithServiceCache,
                             err: BaseException | None = None,
                             source: str | None = None) -> None:
        """Drop a connection that never became a usable link.

        It had connected to the lock, so its end is a release of ours: the
        lock's beat clock lets go once the disconnect is done (B1-50 i,
        `_heartbeat_released`).

        The lock's service list is kept, unless the error says our
        characteristic is not in it: only that means the stored list no
        longer matches the lock. Clearing it clears Home Assistant's copy
        and the proxy's own, and with neither a proxy must look the list up
        again over the air, which takes longer than a race try is given.
        Clearing it after every failed subscribe (2026-09-20 to 2026-10-25)
        left two proxies unable to link: every failure seen was a GATT 133,
        never a missing characteristic.
        """
        if isinstance(err, BleakCharacteristicNotFoundError):
            clear = getattr(client, "clear_cache", None)
            if clear is not None:
                self.logs("cache_cleared", reason=type(err).__name__, source=source)
                try:
                    await clear()
                except BLEAK_RETRY_EXCEPTIONS as clear_err:
                    _LOGGER.debug("%s: clearing the services cache: %s", self.name, clear_err)
        try:
            await client.disconnect()
        except BLEAK_RETRY_EXCEPTIONS as err:
            _LOGGER.debug("%s: discarding a half-made connection: %s", self.name, err)
        finally:
            self._heartbeat_released()


    # ── The run ────────────────────────────────────────────────────────────

    def _new_run(self, purpose: str, fenced: bool) -> ConnectRun:
        run = ConnectRun(purpose, fenced)
        run.loop_started = self._loop.time()
        waiting = self._queued or self._autolock_waiting
        if waiting is not None:
            run.command_waiting.set()
            if purpose == "command":
                run.for_command = waiting.command_id
        run.resume = self._take_line_place()
        self._take_parked_late(run)
        self._listen_for_the_run(run)
        self._connect_run = run
        self._link_changed_now()
        self.logs("connect_started", connect_id=run.connect_id, purpose=purpose,
                  fenced=fenced, homekit_mode=self.homekit_mode,
                  command_waiting=self._queued is not None,
                  candidates=self._candidates(),
                  bound_s=round(self._line_bound(run) - run.loop_started, 2),
                  resume_after=getattr(run.resume, "source", None),
                  resume_of=getattr(run.resume, "connect_id", None))
        return run

    def _listen_for_the_run(self, run: ConnectRun) -> None:
        """The run hears the lock's heartbeat for its life (Step W4): each
        beat is kept as `run.last_beat` and wakes the line, which with no
        prediction sends a tier at a beat stamped from its earliest moment
        (MS3-06); a silence starting or ending sets `run.silent` and wakes it
        too. With no heartbeat on the link (None: a test without one -- setup
        and the config flow's proving link both start theirs before the first
        connect) the run behaves as with no beats and no silence -- the first
        tier is asked, nothing follows a beat, and the run's bound ends it. A
        run that starts inside a declared silence begins silent.

        **The guessed beat (B1-52, B1-56):** the run also takes the clock's
        guessed beats (`guess_listen`, a `Beat` with `guessed` true) the same
        way: kept as `run.last_beat`, waking the line, which takes it as it
        takes a heard one. Only a run listens for them, so a guess only paces
        a run already going and never starts one. A heard beat with the
        number of the last guess given to this run was that guess, and does
        not wake the line a second time, unless it is stamped later than
        the guess (B1-61): then it reaches the line, which acts on it only
        past its own thresholds.

        **The GSN burst flag (Step BF, BF-21):** the run also holds a burst
        listener (`burst_listen`): the GSN flag coming on wakes the line,
        which plans round 1 after an open on it.

        **The race's signals (Step MS-3, MS3-08/22):** the first run also
        subscribes the link's `_radio_signals` to the heartbeat's closed
        packets (`packet_listen`), and that subscription outlives the run --
        the floor and the ranking read the lock's last `RACE_SIGNAL_BEATS`
        beats, so the window must be filling between connects, not only
        during one. `_line_stopping` lets it go. (Not at the link's start:
        setup's own connect finds the window empty either way -- the
        heartbeat starts with it.)"""
        heartbeat = self.heartbeat
        if heartbeat is None:
            return
        self._subscribe_radio_signals(heartbeat)
        guessed: list[int | None] = [None]
        """The beat number of the last guess given to this run."""
        guessed_stamp: list[float] = [0.0]
        """That guess's stamp."""

        @callback
        def beat(value: Any) -> None:
            n = getattr(value, "beat", None)
            if n is not None and n == guessed[0] and not (
                    getattr(value, "stamp", 0.0) > guessed_stamp[0]):
                # The guess already stood for this beat. A heard copy stamped
                # later than the guess still reaches the line (B1-61): the
                # line's own thresholds stop it acting twice.
                return
            run.last_beat = value
            run.wake.set()

        @callback
        def guess(value: Any) -> None:
            guessed[0] = getattr(value, "beat", None)
            guessed_stamp[0] = getattr(value, "stamp", 0.0)
            run.last_beat = value
            run.wake.set()

        @callback
        def silence(started: bool, _seconds: float) -> None:
            run.silent = bool(started)
            run.wake.set()

        @callback
        def burst(change: Any) -> None:
            # The GSN burst flag coming on wakes the line: round 1 after an
            # open waits for it (BF-21). Every other change is not the line's.
            if getattr(change, "flag_kind", None) == "gsn" and getattr(change, "on", False):
                run.wake.set()

        try:
            # Each undo is kept as it is taken, so a raise in the second
            # listen still lets `_unlisten_for_the_run` remove the first.
            run._heartbeat_unsubs.append(heartbeat.listen(beat))
            run._heartbeat_unsubs.append(heartbeat.silence_listen(silence))
            run._heartbeat_unsubs.append(heartbeat.guess_listen(guess))
            run._heartbeat_unsubs.append(heartbeat.burst_listen(burst))
            run.silent = bool(heartbeat.tracker.silent)
        except Exception:  # noqa: BLE001 - the heartbeat must never stop a connect
            self._unlisten_for_the_run(run)

    def _subscribe_radio_signals(self, heartbeat: Any) -> None:
        """Once per link: `_radio_signals` hears every closed packet of the
        heartbeat from now until `_unsubscribe_radio_signals`. Never once the
        link is stopping: `_line_stopping` has let the window go, and a
        connect that starts after the unload (a read that waited for the
        connect lock) would leave it on the stopped heartbeat for good."""
        if self._stopping:
            return
        if self._radio_signals_unsub is not None:
            return
        signals = self._radio_signals
        if signals is None:
            signals = self._radio_signals = RadioSignals(RACE_SIGNAL_BEATS)
        try:
            self._radio_signals_unsub = heartbeat.packet_listen(signals.note)
        except Exception:  # noqa: BLE001 - the heartbeat must never stop a connect
            self._radio_signals_unsub = None

    def _unsubscribe_radio_signals(self) -> None:
        unsub, self._radio_signals_unsub = self._radio_signals_unsub, None
        if unsub is not None:
            try:
                unsub()
            except Exception:  # noqa: BLE001 - an undo must never stop the teardown
                pass

    @staticmethod
    def _unlisten_for_the_run(run: ConnectRun) -> None:
        unsubs, run._heartbeat_unsubs = run._heartbeat_unsubs, []
        for unsub in unsubs:
            try:
                unsub()
            except Exception:  # noqa: BLE001 - an undo must never stop the end of a run
                pass

    def _end_run(self, run: ConnectRun, error: BaseException | None) -> None:
        """The connect is over: leave what is still running, stop hearing the
        heartbeat, wake its waiters."""
        if self._connect_run is run:
            self._connect_run = None
        self._last_run = RunEnded(run.purpose, run.rounds,
                                  tuple(sorted({t.source for t in run.tries
                                                if t.source is not None})),
                                  self._loop.time())
        run.phase = "done"
        run.error = error
        self._unlisten_for_the_run(run)
        for tr in run.tries:
            if tr.running and not tr.won:
                self._leave_try(tr, "connect_over")
        for tr, client in run.late:
            # Handed back for this run and never taken: let go.
            self._let_go(client)
        run.late.clear()
        run.finished.set()
        self._link_changed_now()

    def _candidates(self) -> list[dict[str, Any]]:
        """Home Assistant's connectable radios holding a record of the lock:
        name, kind, signal, and how long ago each last heard it."""
        try:
            ages = self._heard_ages()
            return [{"source": d.scanner.source, "name": d.scanner.name,
                     "kind": radio_kind(d.scanner),
                     "rssi": getattr(d.advertisement, "rssi", None),
                     "heard_age_s": ages.get(d.scanner.source)}
                    for d in bluetooth.async_scanner_devices_by_address(
                        self.hass, self.address, connectable=True)]
        except Exception:  # noqa: BLE001 - a record must never stop a connect
            return []

    def _heard_ages(self) -> dict[str, float | None]:
        """Each radio's own last hearing of the lock, in seconds ago.

        From the scanners' own stamps (`discovered_device_timestamps`), the
        radios' unfiltered view -- never from our advertisement callback,
        which hears only the radio Home Assistant chose for the address."""
        out: dict[str, float | None] = {}
        now = bluetooth.MONOTONIC_TIME()
        for source, stamp in self._heard_stamps().items():
            out[source] = round(now - stamp, 2) if stamp is not None else None
        return out

    def _heard_stamps(self) -> dict[str, float | None]:
        """Each radio's own stamp of its last hearing of the lock
        (`MONOTONIC_TIME`), or None. The radio line lists them for its
        records and to know every radio there is (`homekit_trigger.py`
        samples them alike); it asks no radio on them since Step W4."""
        out: dict[str, float | None] = {}
        try:
            for device in bluetooth.async_scanner_devices_by_address(
                    self.hass, self.address, connectable=True):
                stamps = getattr(device.scanner, "discovered_device_timestamps", None) or {}
                stamp = stamps.get(self.address)
                out[device.scanner.source] = (
                    stamp if isinstance(stamp, (int, float)) else None)
        except Exception:  # noqa: BLE001 - a record must never stop a connect
            pass
        return out

    # ── The tries ──────────────────────────────────────────────────────────

    def _start_try(self, run: ConnectRun, cls: type, route: str,
                   source: str | None, recorded: bool) -> TryRecord:
        """Start one try over Home Assistant's radios: its own
        `establish_connection`, `max_attempts=1`, through `cls` (the turn's
        routed client), meant for `source` (None: Home Assistant's choice).

        No `ble_device_callback`: bleak-retry-connector 4.7.1 accepts it and
        never calls it, and nothing here relies on it. The device is resolved
        here, once per try, which also keeps `_selected` right for the
        try under way; a try meant for a radio gets that radio's own device
        (`_try_device`). No timeout of ours inside the library:
        the try runs to the library's own end, and is ended early only at a
        win, at the round's cut (Step MS-3) or the run's end -- by a cancel
        where the radio can be cut and by leaving it where it cannot."""
        name = kind = None
        if source is not None:
            scanner = bluetooth.async_scanner_by_source(self.hass, source)
            if scanner is not None:
                name, kind = scanner.name, radio_kind(scanner)
        device, whose = self._try_device(source)
        if device is None:
            raise NotConnected(f"{self.address} is not reachable: " + self._reachability())
        tr = TryRecord(run, len(run.tries) + 1, route, source, kind, name)
        tr.device = whose
        tr.heard_age_s = self._heard_ages().get(source) if source else None
        run.tries.append(tr)
        kwargs = {"lockly_try": tr} if recorded else {}
        tr.task = asyncio.ensure_future(establish_connection(
            cls, device, self.name, partial(self._try_disconnected, tr),
            max_attempts=1, use_services_cache=True, **kwargs))
        tr.task.add_done_callback(_retrieve)
        return tr

    def _try_device(self, source: str | None) -> tuple[Any, str]:
        """The `BLEDevice` a try is handed, and whose it is (owner, 2026-10-25:
        "each proxy try handed its own radio's device";
        `plans/race-length-and-devices-20261026.md` Part 3).

        The device does not route (`_ble_device`); the routed client does. It
        decides the cache check: bleak-retry-connector asks BlueZ about a
        device with a BlueZ path, so a proxy's try handed hci0's device found
        no copy there and looked the lock's services up again on the board
        ("without cache"). So a try meant for a radio gets that radio's own
        copy (`own`), and `_selected` names it. No source (Home Assistant's
        choice), or the radio no longer hears the lock: Home Assistant's
        device, as before (`ha`)."""
        if source is not None:
            for candidate in bluetooth.async_scanner_devices_by_address(
                self.hass, self.address, connectable=True
            ):
                if candidate.scanner.source == source:
                    self._selected = (source, candidate.scanner.name)
                    return candidate.ble_device, "own"
        return self._ble_device(), "ha"

    @callback
    def _try_disconnected(self, tr: TryRecord, client: Any) -> None:
        """A try's client lost its link. Only the link's own client, or the
        winner on its way to becoming it, is the link going down."""
        if client is self._client or (tr.won and self._client is None):
            self._disconnected(client)
            return
        self.logs("disconnected_other", source=tr.source, connect_id=tr.run.connect_id,
                  **{"try": tr.n})

    def _cuttable(self, tr: TryRecord) -> bool:
        """Can this try be ended from Home Assistant's side? The host's
        adapter or a USB dongle, a Sidecar (told to let go), and a proxy on
        ESPHome `PROXY_CUT_FROM` or later, betas and dev builds of it
        included (`routing.proxy_cuts`). An older proxy, or a radio not known
        yet, is not. A cut comes at a win, at the round's cut (Step MS-3:
        the Sidecar's and the race's, just before an advert), at the run's
        end, or for a Sidecar unanswered at its bound."""
        if tr.kind in ("local", "sidecar"):
            return True
        return tr.kind == "proxy" and proxy_cuts(self.hass, tr.source)

    def _log_try(self, tr: TryRecord, outcome: str, err: BaseException | None = None,
                 *, charged: bool = False, ended_by: str | None = None,
                 **fields: Any) -> None:
        """One `connect_try` record: the try's own end, as its outcome
        (`connected`, `failed`, `cut`, `left_running`). `tier`, `target_beat`
        and `lead_s` are the round's (Step MS-3, MS3-17); a `cut` says
        `ended_by` (`sidecar_cut`, `race_cut`, `won`, `connect_over`,
        `unanswered`); a `connected` try carries `landed_beat` in `fields`;
        `uncharged` why a failure went on nobody's record."""
        tr.outcome = outcome
        tr.ended = time.monotonic()
        ages = self._heard_ages()
        others = [a for s, a in ages.items() if s != tr.source and a is not None]
        self.logs("connect_try", connect_id=tr.run.connect_id, **{"try": tr.n},
                  source=tr.source, radio=tr.name, kind=tr.kind, route=tr.route,
                  started_s=round(tr.started - tr.run.started, 2),
                  seconds=round(tr.ended - tr.started, 2), outcome=outcome,
                  error=type(err).__name__ if err is not None else None,
                  detail=str(err)[:200] if err is not None else None,
                  ended_by=ended_by, heard_age_s=tr.heard_age_s,
                  others_freshest_s=min(others) if others else None,
                  charged=charged, uncharged=tr.uncharged, round=tr.round,
                  tier=tr.tier, target_beat=tr.target_beat, lead_s=tr.lead_s,
                  cut=self._cuttable(tr), **fields)

    def _charge_failed_try(self, tr: TryRecord, err: BaseException) -> bool:
        """A try that failed on its own goes into the record at its own end,
        against the radio that carried it. Returns whether one was charged.
        A Sidecar's turn charges itself (`_sidecar_at_fault`)."""
        if tr.kind == "sidecar":
            return bool(getattr(err, "lockly_charged", False))
        attempts = attempts_of(err)
        if attempts:
            for attempt in attempts:
                self._record_connect(attempt.source, None)
            return True
        if attempts is None and tr.source and not is_sidecar(tr.source):
            # No routed client to say: the radio it was meant for.
            self._record_connect(tr.source, None)
            return True
        return False

    def _leave_try(self, tr: TryRecord, why: str, *, charged: bool = False) -> None:
        """Stop waiting for a try: another try won (`won`), the run is over
        (`connect_over`), the round cut it (`sidecar_cut`, `race_cut`: just
        before an advert, Step MS-3, never charged), or a Sidecar's board has
        not answered by its bound (`unanswered`). Where it can be cut it is
        cancelled, `ended_by` saying which -- a Sidecar's turn then tells the
        board to let go; on an older proxy, or a radio not yet known, it is
        left to run out on the board (the 2026.9.1 rule) and stays a candidate
        until its run ends (`busy` next round); after the run it lingers, and
        a link it brings up is used for a waiting command or let go."""
        if not tr.running or tr.outcome == "cut":
            # Over, or cut already and still unwinding its cancel: a second
            # cancel would abort the library's own cleanup of the pending
            # connect, and write a second `cut` (radio review, finding 1).
            return
        if not tr.left:
            if self._cuttable(tr):
                tr.task.cancel()  # type: ignore[union-attr]
                self._log_try(tr, "cut", ended_by=why, charged=charged)
                tr.task.add_done_callback(partial(self._cut_try_done, tr))  # type: ignore[union-attr]
                return
            tr.left = True
            self._log_try(tr, "left_running", ended_by=why)
        if why in ("connect_over", "won") and not tr.lingers:
            self._linger(tr)

    def _release_finished_try(self, tr: TryRecord) -> None:
        """A try that connected in the same wake as the run's winner: its
        client is nobody's, so it is let go at once (`connect_try_late`
        `discarded`).

        Tries overlap (the race's three leave together, Step MS-3), so two can
        finish before the line looks. The line takes the first it reaches, and
        `_leave_try` acts only on a try still running -- this one would stay
        connected, holding the lock's one link. A try that failed, was cut or
        was already written up is left alone. It connects, reads and sends
        nothing: it lets go of a client this run made."""
        task = tr.task
        if (task is None or not task.done() or task.cancelled() or tr.won
                or tr.outcome not in (None, "left_running")
                or task.exception() is not None):
            return
        self._discard_late(tr, task.result())

    def _linger(self, tr: TryRecord) -> None:
        """An older proxy's try outlives its connect: until it ends, the radio
        it runs on gets no second connect (`_busy` asks the try itself, which
        the library can route again on a transient error)."""
        tr.lingers = True
        self._lingering[_linger_key(tr)] = tr
        tr.task.add_done_callback(partial(self._late_try_done, tr))  # type: ignore[union-attr]

    def _late_try_done(self, tr: TryRecord, task: asyncio.Future) -> None:
        """A lingering try ended. A link it brought up is the waiting
        command's when a run with one is going round the line (owner,
        2026-10-08 evening, § 00.2 gap 2); otherwise it is let go at once."""
        # Forgotten by the try itself, not by its key now: `routed` may have
        # moved it to another radio since it lingered (verification of step
        # 2, finding 2), and a stale entry kept its first radio busy for good.
        for key in [k for k, t in self._lingering.items() if t is tr]:
            del self._lingering[key]
        self._link_changed_now()
        if task.cancelled():
            return
        err = task.exception()
        seconds = round(time.monotonic() - tr.started, 2)
        quiet = self._stopping  # nothing is written once the link is stopping
        if err is not None:
            if quiet:
                return
            self.logs("connect_try_late", connect_id=tr.run.connect_id, **{"try": tr.n},
                      source=tr.source, radio=tr.name, seconds=seconds, outcome="failed",
                      error=type(err).__name__,
                      slot_freed=self._proxy_slot_freed(tr.source, tr.kind))
            return
        client = task.result()
        if client is self._client:  # pragma: no cover - a winner is never left
            return
        run = self._connect_run
        if not quiet and not self.burst_hold_active \
                and (self._queued or self._autolock_waiting) is not None:
            if run is not None and run.phase in ("wait", "line"):
                # Taken by the line as its winner (`connect_try_late` `used`).
                run.command_waiting.set()
                run.late.append((tr, client))
                run.wake.set()
                return
            if run is None:
                # Between two runs of a waiting command (the pause after a
                # failed one): kept for the next, which takes it before it
                # asks any radio (radio review, finding 3).
                self._park_late(tr, client)
                return
        self._discard_late(tr, client)

    def _cut_try_done(self, tr: TryRecord, task: asyncio.Future) -> None:
        """Observe a cut proxy task's end. Never release, retry or wait for it.

        A task's end is the weaker confirmation; its allocation snapshot says
        whether the proxy's slot has also cleared at this instant.
        """
        if self._stopping or tr.kind != "proxy":
            return
        if task.cancelled():
            outcome, error = "cancelled", "CancelledError"
        else:
            err = task.exception()
            outcome = "failed" if err is not None else "connected"
            error = type(err).__name__ if err is not None else None
        self.logs("connect_try_late", connect_id=tr.run.connect_id, **{"try": tr.n},
                  source=tr.source, radio=tr.name, kind=tr.kind, round=tr.round,
                  seconds=round(time.monotonic() - tr.started, 2),
                  outcome=outcome, error=error, ended_by="us",
                  slot_freed=self._proxy_slot_freed(tr.source, tr.kind))

    def _discard_late(self, tr: TryRecord, client: Any) -> None:
        """Let go of a late link no command takes (`connect_try_late`
        `discarded`)."""
        if not self._stopping:
            self.logs("connect_try_late", connect_id=tr.run.connect_id, **{"try": tr.n},
                      source=tr.source, radio=tr.name,
                      seconds=round(time.monotonic() - tr.started, 2),
                      outcome="discarded",
                      slot_freed=self._proxy_slot_freed(tr.source, tr.kind))
        self._let_go(client)

    def _park_late(self, tr: TryRecord, client: Any) -> None:
        """Keep a late link for the waiting command's next run
        (`_take_parked_late`), for `LATE_LINK_PARK_S` at most."""
        self._drop_parked_late()
        timer = self._loop.call_later(LATE_LINK_PARK_S, self._drop_parked_late)
        self._late_parked = (tr, client, timer)
        # The command waiting out its pause starts its run now.
        self._link_changed_now()

    def _take_parked_late(self, run: ConnectRun) -> None:
        """A new run takes the parked late link as its winner when a command
        waits on it; otherwise the link is let go."""
        parked, self._late_parked = self._late_parked, None
        if parked is None:
            return
        tr, client, timer = parked
        timer.cancel()
        if run.command_waiting.is_set():
            run.late.append((tr, client))
        else:
            self._discard_late(tr, client)

    @callback
    def _drop_parked_late(self) -> None:
        """Let go of the parked late link, if any: its pause ran out with
        no run, or the link is stopping."""
        parked, self._late_parked = self._late_parked, None
        if parked is not None:
            tr, client, timer = parked
            timer.cancel()
            self._discard_late(tr, client)

    @callback
    def _let_go(self, client: Any) -> None:
        """Disconnect a client that is not the link, on its own task: a try's
        client that connected (a late or discarded try). Its end is a release
        of ours, so the lock's beat clock lets go once it is done (B1-50 i)."""

        async def _let_go() -> None:
            try:
                with suppress(*BLEAK_RETRY_EXCEPTIONS):
                    await client.disconnect()
            finally:
                self._heartbeat_released()

        self.hass.async_create_background_task(
            _let_go(), f"lockly_gattspeed late try release {self.address}")

    @callback
    def _heartbeat_released(self) -> None:
        """A client of ours that had connected to the lock let it go: the
        heartbeat's `released` (`gap`, once). The link's own disconnect is
        not this: the heartbeat sees `connected` go false itself. Never
        raises; nothing with no heartbeat."""
        heartbeat = self.heartbeat
        if heartbeat is not None:
            try:
                heartbeat.released()
            except Exception:  # noqa: BLE001 - the heartbeat must never stop a release
                _LOGGER.debug("%s: heartbeat release failed", self.name, exc_info=True)

    @callback
    def _heartbeat_link_up(self) -> None:
        """The link is up (`connected`): the heartbeat's `link_up` lifts
        every burst flag (BF-12, BF-23). Never raises, never fails the
        connect; nothing with no heartbeat."""
        heartbeat = self.heartbeat
        if heartbeat is not None:
            try:
                heartbeat.link_up()
            except Exception:  # noqa: BLE001 - the heartbeat must never stop a connect
                _LOGGER.debug("%s: heartbeat link_up failed", self.name, exc_info=True)

    @callback
    def _link_changed_now(self) -> None:
        """Wake everything waiting on the link's state (the command queue)."""
        event, self._link_changed = self._link_changed, asyncio.Event()
        event.set()


def _linger_key(tr: TryRecord) -> str:
    """`_lingering`'s key: the radio, or -- for a try whose radio was never
    known (no routing seam) -- one of its own, marked `?`."""
    return tr.source or f"?{tr.run.connect_id}:{tr.n}"


def _retrieve(task: asyncio.Future) -> None:
    """A try's error is read where it is handled; one left behind is not an
    unobserved crash."""
    if not task.cancelled():
        task.exception()


__all__ = ["ConnectMixin", "ConnectRun", "TryRecord"]
