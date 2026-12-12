"""The lock's heartbeat: when, and by which radio, the lock was last heard
advertising (Step W3, owner 2026-10-16), on the lock's own beat since the
real-time reading (owner 2026-10-20: "read the lock signal close to real
time"; B1-01).

**What it is.** Every lock has one, from setup on, whatever its model and
options (`link_heartbeat.py` starts it before the first connect). It hears
every copy of the lock's advertisement that each of Home Assistant's radios
receives -- every radio, connectable or not, local adapter or Bluetooth proxy
-- and gives them to the lock's beat clock (`lock_beat.py`), which decides
which copies are one packet and when the lock sent it. The newest packet is
kept in memory: `last`, a `Beat`. Whoever needs to know "was the lock heard,
and when" asks it: the radio line's hand-on (`link_radio_line.py`), the Home
Assistant auto-lock's "heard again after a silence"
(`link_autolock_reasons.py`), and the development overlay's lock sensors.

**How a copy is heard (B1-01).** Home Assistant's Bluetooth library calls back
for every advertisement of one address, from every radio that hears it, even
when its contents did not change
(`async_register_advertisement_callback`, habluetooth 7.1 and later). The
heartbeat subscribes once for the lock's address; each call is one copy: the
radio, the moment Home Assistant received it, its signal. Nothing is polled.
Where the library has no such call (Home Assistant before 2026.10), or
Bluetooth is not set up, the heartbeat does not start: one `beat_source`
record with `source` `none` and one warning in the Home Assistant log say so.

**One packet, counted once, at its first copy.** The clock matches each copy,
less its radio's learned delay, to the nearest beat of the lock's measured
rhythm; the first copy of a beat gives the `Beat` at once, and the radios'
later copies join that packet (`packet_listen` gets it whole). A copy that
fits no beat makes none. The lock's encrypted HomeKit message (`0x11`), sent
around a bolt change, is set aside: it is never a beat and never ends a
silence.

**What is written: only a change, and the cost once a minute.** Nothing is
written per beat. A silence -- `HEARTBEAT_SILENCE_BEATS` beats with no packet
-- is written when it starts (`heartbeat_silence`) and when the next beat ends
it (`heartbeat_heard`). The clock's fresh anchors (`beat_anchor`) are written
as they happen; its counts, each radio's delay and the heartbeat's own time
spent every `HEARTBEAT_CLOCK_RECORD_S` (`beat_clock`). A copy, a tick or a
timer that raises is written once (`heartbeat_poll_failed`) and then quietly.

**A Home Assistant stall told from a quiet lock (B1 review finding 9, owner
2026-10-29).** The heartbeat's own timer -- the tick -- is due at a known
time, and runs late only when Home Assistant's event loop was stopped.
The silence records carry `tick_late_s`, the timer's largest lateness since
the last beat (an overdue tick included): near 0, Home Assistant was running
and the lock went quiet; near the silence's length, Home Assistant stalled.
`beat_clock` carries the minute's largest (`tick_late_ms_max`), and a tick
`HEARTBEAT_STALL_S` or more late writes one `heartbeat_stall`, so a stall too
short to be a silence is still dated. Measured on the heartbeat's own timer;
nothing is asked of anything.

**Our own link ending lets the clock go (B1-50 i, B1-51).** When our link to
the lock ends -- the link's own disconnect, which the tracker sees as the
link's `connected` going from true to false at the next copy, tick or guess,
or a try's client let go after it had connected (`released`, called by the
connect) -- the clock's `gap` is called once: the lock's rhythm restarts
after a connection, and the guess never puts it back. Someone else's link
calls nothing.

**The guessed beat (B1-52, B1-56).** While a connect run listens
(`guess_listen`), and only then, a timer on Home Assistant's loop gives it a
guessed beat at each time the clock's `next_guess` names with no copy of that
beat heard: a `Beat` with `guessed` true, stamped with the guess. Only while
the clock has an anchor inside its hold; never after `gap` until a fresh
anchor. The timer is armed when the first run listens and at every beat, and
cancelled when the last one stops. A guessed beat is never given to the
clock, to `listen` or to any other reader, and never ends a silence. Its time
is the clock's: `bluetooth.MONOTONIC_TIME`, the epoch of `time.monotonic`,
which the radio line's graces are counted on.

**Every copy goes on to the Apple Home trigger (Step BD, BD-20; owner
2026-10-23: "the push feeds the trigger, but the burst logic does not
move").** After the clock has it, each radio's copy -- a `0x11` notice
included, which the clock sets aside -- is handed to the lock's HomeKit
trigger (`homekit_trigger.feed`, `via` `push`), dated to its arrival. A
lock with no trigger running takes nothing; the hand-on never raises, and
its cost is the copy's own in `beat_clock`. The trigger is the
only one fed this way: nothing else hands it the lock's advertisement.

**A copy's lock record goes on to whoever listens (Step C, AR-17).** Right
after the Apple Home trigger, a copy whose manufacturer data has Lockly's
company id (`advert_record.COMPANY_ID`) is handed to each `record_listen`
listener as `(bytes, radio, rssi, utc)`: each radio's copy. The heartbeat
reads nothing in it and writes nothing about it; a listener that raises
stops nothing. With no listener, or no such key, nothing else is done.

**A GATTspeed Sidecar's answers** come through `sidecar_answer` (B1-39), from
whoever holds the Sidecar's answers. An answer `by: advert` is a copy to the
clock, of the kind the line names (Step SF, SF-22: `gsn` a regular advert,
`encrypted` a notice set aside, none the unknown kind); its `gsn` goes to the
Apple Home trigger's counter entrance (SF-26). An answer `by: beat` or `by:
phone` is the board's own timer: the heartbeat uses neither (a board's timer
replies are labelled `beat` or `phone`). An answer `by:
flag` is the board's own record of one of its burst runs turning on or off
(SF-20, SF-23): it sets or ends a held run in the clock's `BurstFlags`
(`beat_burst by=board`), unless our link came up at or after the change or
holds the lock now, when it is stale (`sidecar_flag_stale`) and dropped.
Every answer that carries the lock's signal also goes to `sidecar_listen`'s
listeners (BG-13) with the line's `kind`, `gsn` and `flag` (`SidecarLine`).

**The two burst flags (Step BF, BF-10 to BF-18).** The clock's `BurstFlags`
judges every Home Assistant radio's copy, per radio and per advert kind:
regular adverts (`gsn`) and encrypted notices (`encrypted`). Three gaps back
to back under half a beat turn a radio's run on; the run ends when more than
three quarters of a beat passes after its last copy, by a copy that late or
by the heartbeat's burst timer (`beat_burst lift=time`), and every run of
both kinds ends when our link comes up (`link_up`, `lift= connected`). A
Sidecar's runs are the board's (SF-20, SF-21): set from its `by: flag`
records, held until the board's off, its next advert answer (`lift=advert`),
its record saying the kind is off (`lift=flags`), our link or a stop; never
counted from its lines and never ended by our timer. `gsn_burst()`
reads the flag exact by time (a held run on whatever its
age); `burst_listen`'s listeners get every change (`lock_beat.BurstChange`,
`by` `clock` or `board`); each change is one `beat_burst` record. The grid's
own fast-stretch handling (BG-09) is untouched: it decides the grid, not the
flag.

**Never written:** payload bytes, any address. A radio is named by its short
name, and a name that still carries an address is `radio`. (A radio's source,
which can be its address, is kept in memory to tell radios apart, and is never
put in a record.)

**Where each part lives.** The kinds, `Beat`, `Prediction` and
`HeartbeatTracker` are in `lock_heartbeat_tracker.py`; the Sidecar's answers
(`sidecar_listen`, `sidecar_answer`) are in `lock_heartbeat_sidecar.py`; the
guess timer (`guess_listen` and the timer behind it) is in
`lock_heartbeat_guess.py`. This file keeps the subscription, the tick and the
burst timer, and binds every public name of the three again.

Nothing here sends anything to the lock, connects, retries or reads the lock:
it hears what the radios already received.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any

import habluetooth
from homeassistant.components import bluetooth

from .const import HEARTBEAT_CLOCK_RECORD_S, HEARTBEAT_STALL_S
from . import advert_record
from . import homekit_trigger
from .lock_beat import BEAT_S_DEFAULT, GSN, BurstChange, Packet

# Every public name of the three part files is bound here again:
# `lock_heartbeat.X` reads as it did before the file was split, so no reader
# (the link, Paddock, the overlay, the tests) has to know which part holds a
# name. `APPLE_MFR_ID` is `homekit_adv`'s, read here by the overlay's pages.
from .homekit_adv import APPLE_MFR_ID  # noqa: F401
from .lock_heartbeat_guess import GUESS_KIND, GUESS_PAUSE_MARGIN_S, GuessMixin  # noqa: F401
from .lock_heartbeat_sidecar import (  # noqa: F401
    SIDECAR_KINDS,
    SidecarAnswersMixin,
    SidecarLine,
)
from .lock_heartbeat_tracker import (  # noqa: F401
    BEAT,
    BURST,
    BURST_KIND,
    OTHER_KIND,
    PACKET,
    REGULAR_KIND,
    SILENCE,
    Beat,
    HeartbeatTracker,
    Prediction,
    advert_kind,
    radio_name,
    utc_ago,
)

_LOGGER = logging.getLogger(__name__)
BURST_TIMER_MARGIN_S = 0.001
"""A millisecond past the earliest moment a burst run ends by time
(`BurstFlags.next_expiry`, Step BF, BF-12), the burst timer asks the flags to
expire: a timer landing on the exact instant could find the gap a float's
width short of three quarters of a beat and re-arm at no delay. The reading
`gsn_burst()` is exact by time either way."""


class Heartbeat(SidecarAnswersMixin, GuessMixin):
    """One lock's heartbeat: the subscription, the clock, and who listens.

    `logs` is the lock's own logs front (the `link` journal); `connected` says
    whether our own link holds the lock, for the silence records."""

    def __init__(self, hass: Any, address: str, logs: Callable[..., None],
                 connected: Callable[[], bool | None]) -> None:
        self.hass = hass
        self.address = address.upper()
        self._logs = logs
        self.tracker = HeartbeatTracker(log=logs, connected=connected, overdue=self._overdue)
        self._listeners: list[Callable[[Beat], None]] = []
        self._silence_listeners: list[Callable[[bool, float], None]] = []
        self._packet_listeners: list[Callable[[Packet], None]] = []
        self._guess_listeners: list[Callable[[Beat], None]] = []
        self._sidecar_listeners: list[Callable[[str, float, int, str, SidecarLine], None]] = []
        self._burst_listeners: list[Callable[[BurstChange], None]] = []
        self._record_listeners: list[Callable[[bytes, str, int | None, datetime], None]] = []
        self._link_up_at: float | None = None
        """The clock's time of the last `link_up()` (SF-23): a board's flag
        record changed at or before it is stale."""
        self._sidecar_flags_stale = 0
        """Board flag records dropped as stale (SF-23), since this heartbeat was made."""
        self._sidecar_flags_late = 0
        """Board flag records older than the Apple Home trigger's burst window
        when they arrived (the Step SF review): the run is set, the trigger
        is told nothing."""
        self._sidecar_flags_bad = 0
        """Board flag records dropped as malformed, since this heartbeat was made."""
        self._burst_timer: Any = None
        """The burst flags' timer (BF-12): set while a run is on, at the
        earliest moment one ends by time; one handle, kept while it is set for
        an earlier moment than a new one, re-armed when it fires, cancelled in
        `stop()`."""
        self._burst_at: float | None = None
        """When `_burst_timer` is set for, on the clock's time."""
        self._cancel: Callable[[], None] | None = None
        self._tick: Any = None
        self._due: float | None = None
        """When the tick is due, on the clock's time."""
        self._late_max: float | None = None
        """The timer's largest lateness since the last `beat_clock`."""
        self._due_recorded: float | None = None
        """The due time of an overdue timer a `beat_clock` already counted."""
        self._guess_timer: Any = None
        """The guess's timer: set only while a run listens and a guess is due."""
        self._guess_at: float | None = None
        """The guess the timer is set for, on the clock's time."""
        self._guess_from: float | None = None
        """What the timer's guess was asked after (`next_guess(after)`)."""
        self._guessed_upto: float | None = None
        """The last guess given (or found already heard): the next is later."""
        self._guessed_n: int | None = None
        """Its beat number: a guess is given once per number (`_next_guess`)."""
        self._guess_costs: list[int] = []
        self._failed = False
        self.source: str | None = None
        """`callback` once started (B1-01); None if it never started."""
        self._costs: list[int] = []
        self._tick_costs: list[int] = []
        self._radios_read: set[str] = set()
        self._record_at: float | None = None

    # -- what it offers ------------------------------------------------------

    @property
    def last(self) -> Beat | None:
        """The newest packet counted, or None before any."""
        return self.tracker.last

    @property
    def running(self) -> bool:
        return self._cancel is not None

    def silent_for(self, now: float | None = None) -> float | None:
        """Seconds since the last beat, on the radios' clock; None before any."""
        return self.tracker.silent_for(bluetooth.MONOTONIC_TIME() if now is None else now)

    def listen(self, listener: Callable[[Beat], None]) -> Callable[[], None]:
        """`listener(beat)` per counted packet, at its first copy, in the
        event loop -- never per copy, never per burst. The returned undo takes
        it off, once."""
        return self._add(self._listeners, listener)

    def silence_listen(self, listener: Callable[[bool, float], None]) -> Callable[[], None]:
        """`listener(True, seconds)` when a silence starts and
        `listener(False, seconds)` when the next beat ends it."""
        return self._add(self._silence_listeners, listener)

    def packet_listen(self, listener: Callable[[Packet], None]) -> Callable[[], None]:
        """`listener(packet)` when a packet closes: every radio that heard it
        with its signal (`lock_beat.Packet`). Same undo, same isolation."""
        return self._add(self._packet_listeners, listener)

    def released(self) -> None:
        """A link of ours to the lock just ended outside the link's own
        `connected` -- a try's client let go after it had connected (a late
        or discarded try, B1-50 i): the clock lets go of its anchor, once.
        The link's own disconnect needs no call: the tracker sees it. Nothing
        while stopped; never raises."""
        if self._cancel is None:
            return
        started = time.perf_counter_ns()
        now = bluetooth.MONOTONIC_TIME()
        try:
            self._dispatch(self.tracker.release(now), rearm=False)
        except Exception as err:  # noqa: BLE001 - the heartbeat must never fail the lock
            self._note_failure(err)
        self._arm_guess()
        self._spent(started, now, None)

    def predict(self, after: float) -> Prediction | None:
        """The clock's next beat strictly after `after` (on
        `bluetooth.MONOTONIC_TIME`'s clock), with the grid's doubt and the
        beat's length (MS3-32), the doubt grown to that beat
        (`BeatClock.phase_sigma_at`): `HeartbeatTracker.guess`, which already gives
        none with no grid, after `gap`, past the hold or in the lock's fast
        stretch. None as well while the heartbeat is stopped (its grid is not
        being kept). Reads only: no event, no state change, no timer -- the
        guess timer is `guess_listen`'s and is not touched."""
        if self._cancel is None:
            return None
        found = self.tracker.guess(after)
        if found is None:
            return None
        clock = self.tracker.clock
        at, beat = found
        # The doubt at the predicted beat, grown from the last timed one
        # (code review of Step MS-3, finding 5): the lead and the guard read
        # what the grid's time is worth there.
        sigma = clock.phase_sigma_at(at)
        if sigma is None:
            return None
        interval = clock.interval_s() or clock.settings.beat_s_default
        return Prediction(at=at, beat=beat, sigma_s=sigma, interval_s=interval)

    def burst_listen(self, listener: Callable[[BurstChange], None]) -> Callable[[], None]:
        """`listener(change)` with the `lock_beat.BurstChange` for every
        change of a burst flag's run (Step BF, BF-18): one radio's run of one
        advert kind (`gsn` or `encrypted`) turned on or ended, in the event
        loop. Same undo, same isolation as `silence_listen`: a listener that
        raises stops nothing."""
        return self._add(self._burst_listeners, listener)

    def record_listen(self, listener: Callable[[bytes, str, int | None, datetime], None]
                      ) -> Callable[[], None]:
        """`listener(data, radio, rssi, utc)` with the bytes under Lockly's
        company id (`advert_record.COMPANY_ID`) of every copy that has that
        key (Step C, AR-17): each radio's copy; `radio` is the radio's name,
        `utc` when the copy arrived. In the event loop. Same undo, same isolation as
        `silence_listen`: a listener that raises stops nothing."""
        return self._add(self._record_listeners, listener)

    def gsn_burst(self) -> bool:
        """Whether the GSN burst flag is on now (Step BF, BF-10, BF-12): some
        radio's regular adverts (`0x06`, or a Sidecar's answers) came three
        times back to back less than half a beat apart, and its last one is
        less than three quarters of a beat old. Exact by time: a run the
        timer has not yet written off reads as off once that old. Reads
        only; False while stopped. A Sidecar's held run comes on the board's
        own line (the Step SF review)."""
        return self._burst_on(GSN)

    def beat_s(self) -> float:
        """The beat the burst flags are judged by (`BeatClock.beat_s`: the
        measured interval, else the clock's default), in seconds. The line's
        round-1 wait after an open waits one of these (BF-21). Reads only."""
        return self.tracker.clock.beat_s()

    def _burst_on(self, kind: str) -> bool:
        if self._cancel is None:
            return False
        clock = self.tracker.clock
        return clock.bursts.on(kind, bluetooth.MONOTONIC_TIME(), clock.beat_s())

    def link_up(self) -> None:
        """Our link to the lock came up (BF-12: *"If lock connect during
        that burst, flag lifted too"*): every burst run of both kinds ends
        at once (`beat_burst lift=connected`), and the listeners hear it.
        Called by the connect at `connected`. Nothing while stopped; never
        raises."""
        if self._cancel is None:
            return
        started = time.perf_counter_ns()
        now = bluetooth.MONOTONIC_TIME()
        self._link_up_at = now   # SF-23: a board's record from before this is stale
        try:
            self._dispatch(self.tracker.link_up(now), rearm=False)
        except Exception as err:  # noqa: BLE001 - the heartbeat must never fail the lock
            self._note_failure(err)
        self._spent(started, now, None)

    def source_of(self, label: str) -> str | None:
        """The scanner source of the radio the heartbeat names `label` (its
        `HeartbeatTracker.label`), None for a name it has never given. A
        Sidecar's label maps to its `sidecar <name>` key. Reads only."""
        return self.tracker._sources.get(label)

    @staticmethod
    def _add(listeners: list, listener: Callable) -> Callable[[], None]:
        listeners.append(listener)
        removed = False

        def remove() -> None:
            nonlocal removed
            if not removed:
                removed = True
                listeners.remove(listener)
        return remove

    # -- running it ----------------------------------------------------------

    def start(self) -> None:
        """Subscribe to the lock's copies. With no per-advertisement callback
        to register (Home Assistant before 2026.10, or Bluetooth not set up)
        the heartbeat does not start: one `beat_source` with `source` `none`
        and one warning, and `running` stays False; a later call asks again,
        and says so again if there is still none. Once started, twice is
        once. It never raises (setup must not fail for it)."""
        if self._cancel is not None:
            return
        now = bluetooth.MONOTONIC_TIME()
        self._record_at = now
        unsubscribe = None
        try:
            register = getattr(habluetooth.get_manager(), "async_register_advertisement_callback", None)
            if callable(register):
                unsubscribe = register(self._on_advert, self.address)
        except Exception:  # noqa: BLE001 - no manager, or no such call
            _LOGGER.debug("No per-advertisement callback for the heartbeat", exc_info=True)
            unsubscribe = None
        if unsubscribe is None:
            _LOGGER.warning(
                "Home Assistant's Bluetooth gave no per-advertisement callback; the lock's "
                "heartbeat needs Home Assistant 2026.10 or later, with Bluetooth set up")
            self._logs("beat_source", source="none", library=getattr(habluetooth, "__version__", None))
            return
        self.source = "callback"
        self._cancel = self._stop_callback(unsubscribe)
        self.tracker.start(now)
        self._logs("beat_source", source="callback", library=getattr(habluetooth, "__version__", None))
        self._arm_tick()

    def stop(self) -> None:
        """The subscription stops, and the tick; twice is once.
        `last` stays as it was. A burst run that is on ends first
        (`beat_burst lift=stopped`), and the listeners hear it."""
        if self._cancel is not None:
            try:
                self._dispatch(self.tracker.stopped(bluetooth.MONOTONIC_TIME()), rearm=False)
            except Exception as err:  # noqa: BLE001 - the heartbeat must never fail the lock
                self._note_failure(err)
        cancel, self._cancel = self._cancel, None
        if cancel is not None:
            cancel()
        self._due = self._due_recorded = self._late_max = None
        self.tracker.forget_late()
        self._cancel_guess()
        self._cancel_burst()

    def _stop_callback(self, unsubscribe: Callable[[], None]) -> Callable[[], None]:
        def cancel() -> None:
            tick, self._tick = self._tick, None
            if tick is not None:
                tick.cancel()
            unsubscribe()
        return cancel

    def _on_advert(self, info: Any) -> None:
        """One radio's copy (the library calls this in the event loop, once per
        radio per packet). Kept small: the copy to the clock, the events out,
        then the copy to the Apple Home trigger (BD-20) and its record to
        the record listeners (AR-17), all inside the copy's cost."""
        if self._cancel is None:
            return            # stopped; a call already on its way does nothing
        started = time.perf_counter_ns()
        name = "radio"
        try:
            key = info.source
            name = self.tracker.known(key)
            if name is None:
                name = self._scanner_name(key)
            self._dispatch(self.tracker.copy(key, name, info.time, info.rssi,
                                             advert_kind(info.manufacturer_data)))
        except Exception as err:  # noqa: BLE001 - a copy must never fail the lock
            self._note_failure(err)
        try:
            # The callback carries no UTC per copy: now, less how long ago
            # the copy arrived on the radios' clock.
            homekit_trigger.feed(self.address, via="push", source=info.source, rssi=info.rssi,
                                 manufacturer_data=info.manufacturer_data or {}, now=info.time,
                                 utc=utc_ago(max(0.0, bluetooth.MONOTONIC_TIME() - info.time)))
        except Exception:  # noqa: BLE001 - the trigger must never fail the lock
            _LOGGER.debug("A copy could not be handed to the HomeKit trigger", exc_info=True)
        if self._record_listeners:
            try:
                self._hand_record(info.manufacturer_data, name, info.rssi,
                                  lambda: utc_ago(max(0.0, bluetooth.MONOTONIC_TIME() - info.time)))
            except Exception:  # noqa: BLE001 - a listener must never fail the lock
                _LOGGER.debug("A copy's record could not be handed on", exc_info=True)
        self._spent(started, info.time, getattr(info, "source", None))

    def _hand_record(self, manufacturer_data: Mapping[int, bytes] | None, radio: str,
                     rssi: int | None, utc: Callable[[], datetime]) -> None:
        """A copy's bytes under Lockly's company id to each `record_listen`
        listener (AR-17), when one listens and the copy has the key. `utc`
        gives the copy's time, asked only then."""
        if not self._record_listeners or not manufacturer_data \
                or advert_record.COMPANY_ID not in manufacturer_data:
            return
        data = manufacturer_data[advert_record.COMPANY_ID]
        when = utc()
        for listener in list(self._record_listeners):
            try:
                listener(data, radio, rssi, when)
            except Exception:  # noqa: BLE001 - one listener must not stop the rest
                _LOGGER.debug("A heartbeat record listener failed", exc_info=True)

    def _scanner_name(self, source: str) -> str:
        """The radio's name, asked once per radio."""
        for scanner in bluetooth.async_current_scanners(self.hass):
            if getattr(scanner, "source", None) == source:
                return radio_name(getattr(scanner, "name", None))
        return "radio"

    def _arm_tick(self) -> None:
        """The tick: half a beat after the last packet (or the last tick) the
        clock is told the time, so a silence is seen to begin."""
        if self._cancel is None:
            return
        if self._tick is not None:
            self._tick.cancel()
            # An overdue tick cancelled by a copy run first after a stall: its
            # lateness is the stall's (the records before this read it as
            # `overdue`), so it counts for the minute and the stall record.
            late = self._overdue()
            if late:
                self._late_seen(late, self._due, beat=False)
        try:
            delay = (self.tracker.clock.interval_s() or BEAT_S_DEFAULT) / 2
            self._tick = self.hass.loop.call_later(delay, self._on_tick)
            self._due = bluetooth.MONOTONIC_TIME() + delay
        except Exception as err:  # noqa: BLE001 - the heartbeat must never fail the lock
            self._tick = None
            self._due = None
            self._note_failure(err)

    def _on_tick(self) -> None:
        self._tick = None
        if self._cancel is None:
            return
        started = time.perf_counter_ns()
        now = bluetooth.MONOTONIC_TIME()
        late = self._late_at(now)
        if late is not None:
            self._late_seen(late, self._due)
        self._due = None
        try:
            self._dispatch(self.tracker.tick(now), rearm=False)
        except Exception as err:  # noqa: BLE001 - the heartbeat must never fail the lock
            self._note_failure(err)
        self._tick_costs.append(time.perf_counter_ns() - started)
        self._maybe_record(now)
        self._arm_tick()

    def _overdue(self) -> float | None:
        """How late the pending tick is now; 0 on time, None with
        none pending (`tick_late_s`)."""
        return self._late_at(bluetooth.MONOTONIC_TIME())

    def _late_at(self, now: float) -> float | None:
        """How late the pending tick is at `now`; None with none."""
        return None if self._due is None else max(0.0, now - self._due)

    def _late_seen(self, late_s: float, due: float | None, *, beat: bool = True) -> None:
        """The timer due at `due` ran `late_s` late: for the minute's record
        (unless a `beat_clock` already counted it while it was overdue), a
        stall record from `HEARTBEAT_STALL_S`, and (`beat`) the silence
        records. Never raises: the tick runs and is re-armed all the same."""
        if beat:
            self.tracker.note_late(late_s)
        if due is None or due != self._due_recorded:
            self._late_max = late_s if self._late_max is None else max(self._late_max, late_s)
        if late_s >= HEARTBEAT_STALL_S:
            last = self.tracker.last
            try:
                self._logs("heartbeat_stall", source=self.source, late_s=round(late_s, 3),
                           beat=None if last is None else last.beat)
            except Exception:  # noqa: BLE001 - a record must never stop the tick
                _LOGGER.debug("The heartbeat_stall record failed", exc_info=True)

    def _note_failure(self, err: Exception) -> None:
        if self._failed:
            _LOGGER.debug("The heartbeat failed again", exc_info=True)
            return
        self._failed = True
        self._logs("heartbeat_poll_failed", error=type(err).__name__)

    def _dispatch(self, happened: list[tuple[str, Any]], rearm: bool = True) -> None:
        new_beat = False
        for what, value in happened:
            if what == BEAT:
                listeners, new_beat = self._listeners, True
            elif what == PACKET:
                listeners = self._packet_listeners
            elif what == BURST:
                listeners = self._burst_listeners
            else:
                listeners = self._silence_listeners
            for listener in list(listeners):
                try:
                    if what == SILENCE:
                        listener(*value)
                    else:
                        listener(value)
                except Exception:  # noqa: BLE001 - one listener must not stop the rest
                    _LOGGER.debug("A heartbeat listener failed", exc_info=True)
        if new_beat and rearm:
            self._arm_tick()   # half a beat after each packet
        if new_beat and self._guess_listeners:
            self._arm_guess()   # the next guess is after this beat
        self._arm_burst()   # BF-12: at the earliest moment a run ends by time

    # -- the burst flags' timer (Step BF, BF-12) ------------------------------

    def _arm_burst(self) -> None:
        """One timer at the earliest moment a burst run that is on ends by
        time (`BurstFlags.next_expiry`, plus `BURST_TIMER_MARGIN_S`); none
        while no run is on, and none while stopped. Every copy of a burst
        moves that moment later, so a timer already set for an earlier moment
        is left alone: it fires, finds the run not yet ended, and sets the
        next one (`_on_burst`). Only a moment earlier than the timer's, or no
        timer, sets one. One clock decides when it is due: the loop's.
        `call_later` waits the loop's time, so the timer cannot fire before
        its moment, and `_on_burst` judges the runs at that moment at the
        earliest instead of trusting another reading of `MONOTONIC_TIME`,
        which may be coarse and read a few milliseconds behind."""
        if self._cancel is None:
            self._cancel_burst()
            return
        clock = self.tracker.clock
        at = clock.bursts.next_expiry(clock.beat_s())
        if at is None:
            self._cancel_burst()
            return
        at += BURST_TIMER_MARGIN_S
        if self._burst_timer is not None and self._burst_at is not None and self._burst_at <= at:
            return
        self._cancel_burst()
        try:
            delay = max(0.0, at - bluetooth.MONOTONIC_TIME())
            self._burst_timer = self.hass.loop.call_later(delay, self._on_burst)
            self._burst_at = at
        except Exception as err:  # noqa: BLE001 - the heartbeat must never fail the lock
            self._burst_timer = self._burst_at = None
            self._note_failure(err)

    def _cancel_burst(self) -> None:
        timer, self._burst_timer = self._burst_timer, None
        self._burst_at = None
        if timer is not None:
            timer.cancel()

    def _on_burst(self) -> None:
        at = self._burst_at
        self._burst_timer = self._burst_at = None
        if self._cancel is None:
            return
        now = bluetooth.MONOTONIC_TIME()
        if at is not None:
            now = max(now, at)   # the loop's clock says its moment has come
        try:
            self._dispatch(self.tracker.expire_bursts(now), rearm=False)   # re-arms
        except Exception as err:  # noqa: BLE001 - the heartbeat must never fail the lock
            self._note_failure(err)
        # Not counted in `_tick_costs`: those are the silence tick's (`beat_clock`
        # `ticks`, `tick_us_*`), and this timer is not that tick.

    # -- the cost (B1-17) ----------------------------------------------------

    def _spent(self, started: int, now: float | None, radio: str | None) -> None:
        self._costs.append(time.perf_counter_ns() - started)
        if radio is not None:
            self._radios_read.add(radio)
        if now is not None:
            self._maybe_record(now)

    def _maybe_record(self, now: float) -> None:
        if self._record_at is None:
            self._record_at = now
            return
        if now - self._record_at < HEARTBEAT_CLOCK_RECORD_S:
            return
        self._record_at = now
        costs, self._costs = sorted(self._costs), []
        ticks, self._tick_costs = sorted(self._tick_costs), []
        guesses, self._guess_costs = self._guess_costs, []
        radios_read, self._radios_read = len(self._radios_read), set()
        late_max, self._late_max = self._late_max, None
        overdue = self._overdue()
        if overdue:
            # A tick a stall held back and not yet run (a copy that made no
            # beat ran first): its lateness is this minute's, not the next's.
            late_max = overdue if late_max is None else max(late_max, overdue)
            self._due_recorded = self._due
        stats = self.tracker.clock.stats()

        def pct(values: list[int], q: float) -> float | None:
            if not values:
                return None
            return round(values[min(len(values) - 1, int(q * len(values)))] / 1000, 1)

        self._logs("beat_clock", source=self.source, interval_ms=stats["interval_ms"],
                   radios=stats["radios"], matched=stats["matched"],
                   unmatched=stats["unmatched"], folded=stats["folded"],
                   packets=stats["packets"],
                   beats_skipped=stats["beats_skipped"], bursts=stats["bursts"],
                   handler_calls=len(costs), handler_us_p50=pct(costs, 0.5),
                   handler_us_p99=pct(costs, 0.99),
                   handler_ms=round((sum(costs) + sum(ticks) + sum(guesses)) / 1e6, 2),
                   ticks=len(ticks), tick_us_p99=pct(ticks, 0.99), radios_read=radios_read,
                   phase_sigma_ms=stats["phase_sigma_ms"], order=stats["order"],
                   sidecar_flags_stale=self._sidecar_flags_stale,
                   sidecar_flags_late=self._sidecar_flags_late,
                   sidecar_flags_bad=self._sidecar_flags_bad,
                   tick_late_ms_max=None if late_max is None else round(late_max * 1000, 1))
