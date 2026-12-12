"""The status read (`0x1E`): when it is made, and what it sets.

A status read is the one read of the bolt itself. It is safe to repeat, and
it is also how the lock learns the time (every `0x1E` carries Home
Assistant's local time, rework #65) and how an older-command (`0x22`) lock
hands out the nonce its next command carries. What is here:

* **the read** (`async_poll`, `_async_read_status`): the model learned from
  the reply, the bolt and everything that follows from it;
* **the poll's switch** (`_arm_poll`, `_disarm_poll`, `_scheduled_poll`): a
  lock with no door contact is read every `POLL_INTERVAL_S` while the link
  is up; with a contact, the contact drives the reads and there is no timer;
* **the daily read** on our-command (`0x52`) locks, a day after the last
  status read, connecting for itself and letting go (`_arm_status_refresh`
  to `_async_status_refresh`);
* **the daylight saving read**, at each change of Home Assistant's UTC
  offset (`_arm_dst`, `_dst_change_due`);
* **the nonce** for an older-command lock: read at connect
  (`_async_nonce_at_connect`), reused until an `F3`
  (`_async_fresh_nonce`).

**Nothing here sends a motor command.** Every frame built here is a status
read. It is one part of `LocklyLink`, which takes it in as a base class; the
connection object is in `link.py`.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from bleak_retry_connector import BLEAK_RETRY_EXCEPTIONS

from homeassistant.core import callback
from homeassistant.helpers.event import (
    async_track_point_in_utc_time,
    async_track_time_interval,
)

from . import clock
from .const import (
    POLL_INTERVAL_S,
    STATUS_QUICK_TIMEOUT_S,
    STATUS_REFRESH_RETRY_S,
    STATUS_REFRESH_S,
)
from .link_errors import (
    READ_FAILURES,
    CredentialError,
    LocklyError,
    NotConnected,
    NotSent,
    UnsupportedModel,
)
from .link_jam import JAM_CHECK
from .proto import (
    BOOTSTRAP,
    Capabilities,
    ProtoError,
    Status,
    UnknownLockType,
    capabilities_for,
    frames,
    parse_status,
)


NONCE_TRIGGERS: tuple[str, ...] = ("nonce", "command_nonce")
"""Status reads made for the nonce they carry: before a log read (`nonce`)
and before an older-command motor command (`command_nonce`). Their caller
reads the log next, so they schedule no log read of their own."""


class StatusMixin:
    """The status read, its timers and the nonce.

    State it writes: `status`, `caps` (the model, from the reply),
    `_last_status_at`, `_status_this_connection`, `_bolt_read_utc`,
    `assumed_locked` and `transition` (cleared by a read),
    `_refused_at_connect`, the timers `_cancel_poll`,
    `_status_refresh_timer`, `_status_refresh_task` and `_cancel_dst`
    (`async_stop` in `link.py` cancels them too), and `dst_next`.
    `_init_status()` (one call in `LocklyLink.__init__`) makes `dst_next`; the
    rest are made in `LocklyLink.__init__`.

    State it reads and other parts write: `connected`, `_operation_lock`,
    `_door_contact` (the door's), `_press_holds` (the command line's),
    `_creds` (read, never logged), `_buf` (its length only, in a record),
    `_stopping`, and `hass`, `address`, `name`, `_loop` and `logs`, which
    every part uses.

    Host methods it calls: `_exchange` and `_classify` (`link_wire.py`);
    `_fire` (`link.py`); `_recently_commanded` (`link_confirm.py`);
    `_settle_optimistic` (`link_apple_home.py`); `_autolock_read`
    (`link_autolock.py`); `_jam_bolt_read` (`link_jam.py`);
    `_resettle_radio` (`link_radios.py`); `_arm_relock_watch` and
    `_bolt_moved_uncommanded` (`link_relock.py`); `_begin_work`,
    `_end_work`, `_may_connect_to_read` and `_async_connect_to_read` (the
    manager's, `link_manager.py`); and `_async_check_push_switches`
    (`link_push_switches.py`).
    """

    def _init_status(self) -> None:
        """The state this part owns (one call in `LocklyLink.__init__`)."""
        self.dst_next: datetime | None = None
        """When it fires (UTC), or None for a zone with no change."""

    # ── The poll's switch ──────────────────────────────────────────────────

    @callback
    def _arm_poll(self) -> None:
        if self._cancel_poll or self._stopping:
            return
        if self._door_contact:
            # The contact drives the reads; no timer (Phase 11.1, owner).
            return
        self._cancel_poll = async_track_time_interval(
            self.hass,
            self._scheduled_poll,
            timedelta(seconds=POLL_INTERVAL_S),
            name=f"lockly_gattspeed poll {self.address}",
        )

    @callback
    def _disarm_poll(self) -> None:
        if self._cancel_poll:
            self._cancel_poll()
            self._cancel_poll = None

    # ── Status ─────────────────────────────────────────────────────────────

    async def async_poll(self, *, trigger: str = "manual", quick: bool = False) -> Status:
        """Read status once. Safe to repeat -- unlike a motor command.

        `trigger` is written into the `status` record: `setup`, `schedule`,
        `daily`, `dst_change` (the daylight saving `0x1E`, rework #65) or `manual`. It does
        not say so to the manager: the caller's work covers it.
        """
        if not self.connected:
            raise NotConnected(f"{self.name} is not connected")
        async with self._operation_lock:
            return await self._async_read_status(trigger=trigger, quick=quick)

    async def _async_read_status(self, trigger: str = "manual",
                                 quick: bool = False) -> Status:
        # BOOTSTRAP only until byte 18 names the model. It can build a
        # status read and nothing else -- its `motor_opcode()` refuses.
        caps = self.caps or BOOTSTRAP
        # The moment the request goes out; `status` is written at its end
        # (owner, 2026-10-25: the Lock beat page marks each read by its opcode).
        self.logs("status_sent", trigger=trigger, opcode=f"0x{frames.OP_STATUS:02X}")
        raw = await self._exchange(
            # Home Assistant's local time, not the process's: the lock takes
            # it as its clock, and its stamps are read in that zone (#65).
            frames.build(frames.OP_STATUS, caps, self._creds,
                         when=clock.home_now(self.hass).timetuple()),
            timeout=STATUS_QUICK_TIMEOUT_S if quick else None,
        )
        reply = self._classify(raw, frames.OP_STATUS)
        status = parse_status(reply.plain)

        if (self.caps is None or self.caps.lock_type != status.lock_type
                or (self.caps.firmware is not None
                    and self.caps.firmware != status.firmware)):
            # The row is chosen by byte 18, and for the older-command models
            # settled against bytes 0-3 too: which command the bolt takes and
            # how the log is laid out depend on the firmware there. A model
            # below the version the app itself requires is refused here, the
            # same way an unknown model is.
            try:
                self.caps = capabilities_for(status.lock_type, status.firmware)
            except UnknownLockType as err:
                # The old row must not survive the refusal: a later log read
                # would build from it -- for 21 and 40 possibly the wrong log
                # width (review, 2026-09-27). With no row, nothing but a
                # status read can run until the lock is identified again.
                self.caps = None
                self.logs("unsupported_model", lock_type=status.lock_type,
                          firmware=status.firmware)
                raise UnsupportedModel(str(err)) from err
            self.logs("model_identified", lock_type=self.caps.lock_type,
                      model=self.caps.model,
                      provenance=self.caps.provenance.value,
                      firmware=status.firmware,
                      motor_opcode=f"0x{self.caps.motor_opcode():02X}",
                      log_opcode=(f"0x{self.caps.log_opcode:02X}"
                                  if self.caps.log_opcode else None),
                      needs_nonce=self.caps.needs_nonce)

        previous = self.status
        self._status_this_connection = True
        now = self._loop.time()
        since = None if self._last_status_at is None else round(now - self._last_status_at, 1)
        self._last_status_at = now
        self._settle_optimistic(status.locked, "status")
        self._bolt_read_utc = datetime.now(timezone.utc)
        self.status = status
        self.assumed_locked = None
        if not (self._press_holds and status.locked):
            # A read finding the bolt still locked does not take back the
            # Unlocking… an unlock loop holds (RT-39); one finding it
            # unlocked does, as every read does.
            self.transition = None
        self._autolock_read(status.locked)
        self._jam_bolt_read(status.locked, "status")
        self._resettle_radio()
        # `from_confirm` is always false since the confirm moved to the 0x94
        # log (2026-09-22); kept so the record keeps its fields.
        # `nonce_changed` (owner, 2026-10-07): whether the 8 bytes differ from
        # the last read's -- a yes or no, never the bytes -- to learn how long
        # the lock keeps one. None on the first read of this run.
        self.logs("status", from_confirm=False, trigger=trigger,
                  nonce_changed=(None if previous is None
                                 else previous.nonce != status.nonce),
                  since_last_status_s=since, **status.to_log())
        self._arm_status_refresh(STATUS_REFRESH_S)
        self._fire()
        if (previous is not None and previous.locked != status.locked
                and not self._recently_commanded()):
            if trigger in NONCE_TRIGGERS or trigger == JAM_CHECK:
                # A read made for its nonce, right before a command or a log
                # read that will attribute the change itself (or the jam
                # check's, which reads the log itself): no log read is
                # scheduled, but the change is written down and an unlock
                # still arms the hardware auto-lock watch (review 2026-09-27:
                # the guard used to swallow both).
                self.logs("bolt_changed", locked=status.locked, source=trigger,
                          autolock_delay_s=status.autolock_delay_s)
                if not status.locked:
                    self._arm_relock_watch(status.autolock_delay_s, trigger)
            else:
                self._bolt_moved_uncommanded(status)
        return status

    @callback
    def _arm_status_refresh(self, delay_s: float, trigger: str = "daily") -> None:
        """Read status again `delay_s` from now, on our-command (`0x52`) locks.

        Re-armed by every status read, so it is always a day from the last
        one (owner, 2026-10-07). The older-command locks read status once on
        each connection already, before its first command or log read.
        `trigger` rides to the read: a failed daylight saving read retries as
        `dst_change` (rework #65).
        """
        if self._status_refresh_timer:
            self._status_refresh_timer.cancel()
            self._status_refresh_timer = None
        if self._stopping or self.caps is None or self.caps.motor_opcode() != frames.OP_MOTOR:
            return
        self._status_refresh_timer = self._loop.call_later(
            delay_s, self._status_refresh_due, trigger)

    @callback
    def _status_refresh_due(self, trigger: str = "daily") -> None:
        """The daily timer fired: its handle is spent."""
        self._status_refresh_timer = None
        self._start_status_refresh(trigger)

    @callback
    def _start_status_refresh(self, trigger: str) -> None:
        """Start the run, unless one is running. Leaves the daily timer alone:
        the daylight saving read starts here with that timer still armed, and
        every path of the run re-arms through `_arm_status_refresh`, which
        cancels it (review of #65: dropped uncancelled, it fired a day later
        beside the new one, so the lock was read twice a day)."""
        if self._stopping or (self._status_refresh_task is not None
                              and not self._status_refresh_task.done()):
            return
        self._status_refresh_task = self.hass.async_create_background_task(
            self._async_status_refresh(trigger),
            f"lockly_gattspeed status refresh {self.address}",
        )

    async def _async_status_refresh(self, trigger: str = "daily") -> None:
        """The daily status read: connect for it when released, then let go.

        A read only, safe to repeat. A success re-arms a day ahead through
        `_async_read_status`; anything else tries again in an hour, with the
        same `trigger`. Maintenance work (K DECISIONS, call 8): protected
        while it runs, it neither starts nor resets the idle window.

        Also the daylight saving read (`trigger` `dst_change`, rework #65). On
        an older-command (`0x22`) lock that one is never re-armed: its next
        connection reads status anyway, so `retry_in_s` is None.
        """
        retry = (STATUS_REFRESH_RETRY_S if self.caps is not None
                 and self.caps.motor_opcode() == frames.OP_MOTOR else None)
        self._begin_work("status_refresh", tail="no_tail")
        try:
            if not self.connected and not self._may_connect_to_read():
                self.logs("status_refresh", state="waiting", reason="busy",
                          trigger=trigger, retry_in_s=retry)
                self._arm_status_refresh(STATUS_REFRESH_RETRY_S, trigger)
                return
            if not await self._async_connect_to_read("status_refresh"):
                self.logs("status_refresh", state="no_link", trigger=trigger,
                          retry_in_s=retry)
                self._arm_status_refresh(STATUS_REFRESH_RETRY_S, trigger)
                return
            try:
                await self.async_poll(trigger=trigger)
            except TimeoutError:
                self.logs("status_refresh", state="no_answer", trigger=trigger,
                          retry_in_s=retry)
                self._arm_status_refresh(STATUS_REFRESH_RETRY_S, trigger)
            except READ_FAILURES as err:
                self.logs("status_refresh", state="failed", error=type(err).__name__,
                          trigger=trigger, retry_in_s=retry)
                self._arm_status_refresh(STATUS_REFRESH_RETRY_S, trigger)
            else:
                self.logs("status_refresh", state="read", trigger=trigger)
                # The notification switches, on the same link (rework #39):
                # a read that does not succeed does nothing, and never
                # re-arms the hourly retry. The daily read only.
                if trigger == "daily":
                    await self._async_check_push_switches("daily")
        finally:
            await self._end_work("status_refresh", tail="no_tail")

    @callback
    def _arm_dst(self, after: datetime) -> None:
        """Arm the daylight saving `0x1E` at Home Assistant's next UTC offset
        change after `after` (rework #65; owner, 2026-12-04).

        Computed, never stored: at every start and after each change. A zone
        changed in Settings is followed at the next start (owner).
        """
        if self._cancel_dst:
            self._cancel_dst()
            self._cancel_dst = None
        if self._stopping:
            return
        self.dst_next = clock.next_offset_change(clock.home_zone(self.hass), after)
        if self.dst_next is not None:
            self._cancel_dst = async_track_point_in_utc_time(
                self.hass, self._dst_change_due, self.dst_next)

    @callback
    def _dst_change_due(self, point: datetime) -> None:
        """Home Assistant's UTC offset just changed: give the lock the new hour.

        An our-command (`0x52`) lock: a `0x1E`, connecting for it (owner,
        2026-12-04: "Yes for 1e connection"). An older-command (`0x22`) lock
        reads status on every connection, so only a link already up gets one;
        with none, its next connection does it. The daily timer is left as it
        is: the run re-arms it on every path.
        """
        self._cancel_dst = None
        self._arm_dst(max(datetime.now(timezone.utc), point))
        dst_next = self.dst_next.isoformat() if self.dst_next else None
        caps = self.caps
        if self._stopping or caps is None:
            return
        if caps.motor_opcode() == frames.OP_MOTOR or self.connected:
            self.logs("status_refresh", state="due", trigger="dst_change",
                      dst_next=dst_next)
            self._start_status_refresh("dst_change")
        else:
            self.logs("status_refresh", state="not_needed", trigger="dst_change",
                      dst_next=dst_next)

    @callback
    def _scheduled_poll(self, _now) -> None:
        """Poll every `POLL_INTERVAL_S`, and only while the link is up."""
        if not self.connected or self._operation_lock.locked():
            return
        self.hass.async_create_background_task(
            self._async_poll_quietly(), f"lockly_gattspeed status {self.address}"
        )

    async def _async_poll_quietly(self, trigger: str = "schedule") -> None:
        """The no-contact poll: maintenance work (K DECISIONS, call 8), so it
        neither starts nor resets the idle window."""
        self._begin_work("poll", tail="no_tail")
        try:
            await self.async_poll(trigger=trigger)
        except TimeoutError:
            self.logs("poll_timeout", partial_bytes=len(self._buf))
        except READ_FAILURES as err:
            self.logs("poll_failed", error=type(err).__name__, detail=str(err))
        finally:
            # A read in flight blocks a release; its end runs the finish rule.
            await self._end_work("poll", tail="no_tail")

    async def _async_nonce_at_connect(self, trigger: str) -> None:
        """Read status as soon as a connection is up, so the frame finds the
        nonce ready (policy § 4 *Latency* 1-2, owner 2026-10-13). Called by
        the command line's connect (`command_nonce`) and Auto Unlock's
        connect press's (`connect_nonce`); every other connect is for a read
        that reads status itself.

        **Keyed on `caps.needs_nonce`, never on the opcode:** a `0x52` lock,
        or one whose model is not known yet, reads nothing here. A read
        already made on this connection is not repeated. It never fails the
        connect: a read that does not answer is written down, and the
        command reads before its frame as it always has."""
        caps = self.caps
        if caps is None or not caps.needs_nonce:
            return
        async with self._operation_lock:
            if not self.connected or self._stopping or self._status_this_connection:
                return
            try:
                await self._async_read_status(trigger=trigger, quick=True)
            except (CredentialError, UnsupportedModel) as err:
                # Refused, a known outcome: reauth (or the model's record) is
                # already written by the read. The command ends with it, one
                # read and one count, rather than reading again (owner,
                # 2026-10-18; `_async_reads_before_frame`).
                self._refused_at_connect = err
                self.logs("nonce_read_failed", error=type(err).__name__, model=caps.model,
                          at="connect", refused=True,
                          note="the command ends with this refusal; no second read")
            except Exception as err:  # noqa: BLE001 - the connect itself succeeded
                self.logs("nonce_read_failed", error=type(err).__name__, model=caps.model,
                          at="connect", note="nothing to send yet; the command reads "
                                             "status before its frame")

    async def _async_fresh_nonce(self, caps: Capabilities) -> bytes:
        """The 8 bytes the older command carries: the app's route (owner, 2026-10-07).

        One status read per connection: a link that has already read status
        since it came up reuses that nonce, as the app does on a warm link; a
        new connection, or one whose last nonce-bearing frame got F3, reads
        first. (Until 2026-10-07 every command read status first.) Since
        2026-10-13 that read is normally made at connect
        (`_async_nonce_at_connect`), so this finds it here. Nothing has
        been sent yet when this runs, so a failure here is a command that
        never went out -- `NotSent`, never an unknown outcome. Errors that
        already say what happened keep their type (review, 2026-09-27): a
        wrong master code, a dropped link, a model the read refused.

        The nonce is reused on the connection, by every command, Auto Unlock's
        unlock included (owner, 2026-11-20: the 45 s read before it was not
        proven, and removed): only an `F3` makes the next frame read first.
        """
        if self._status_this_connection and self.status is not None and self.status.nonce:
            self.logs("nonce_reused", model=caps.model)
            return self.status.nonce
        try:
            status = await self._async_read_status(trigger="command_nonce", quick=True)
        except (CredentialError, NotConnected, UnsupportedModel):
            raise
        except (TimeoutError, LocklyError, ProtoError, *BLEAK_RETRY_EXCEPTIONS) as err:
            self.logs("nonce_read_failed", error=type(err).__name__,
                      model=caps.model, note="nothing was sent")
            raise NotSent(
                f"{self.name} did not answer the status read the command needs "
                "first; nothing was sent"
            ) from err
        return status.nonce
