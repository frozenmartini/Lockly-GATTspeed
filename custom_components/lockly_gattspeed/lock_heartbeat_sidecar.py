"""A GATTspeed Sidecar's answers to the lock's heartbeat (B1-39; Step BG,
BG-13; Step SF, SF-20 to SF-27).

One part of `Heartbeat` (`lock_heartbeat.py`), which takes
`SidecarAnswersMixin` in as a base class. Whoever holds a Sidecar's answers
calls `sidecar_answer` with each one that carries the lock's signal:

* `by: advert` is a copy to the clock, like any radio's, and its `gsn` goes
  to the Apple Home trigger's counter entrance;
* `by: beat` and `by: phone` are the board's own timer replies: the heartbeat
  uses neither;
* `by: flag` is the board's record of one of its burst runs turning on or
  off: a held run in the clock's `BurstFlags` is set or ended from it, unless
  the record is stale;
* every answer goes first to `sidecar_listen`'s listeners, with the rest of
  the line as a `SidecarLine`.

`lock_heartbeat.py`'s own docstring tells the whole of it. Nothing here sends
anything to the lock or to the board: it hears what the board already sent.
`lock_heartbeat.py` binds `SidecarLine` and `SIDECAR_KINDS` again for the code
and the tests that read them there.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from homeassistant.components import bluetooth

from . import homekit_trigger
from .lock_beat import ENCRYPTED, GSN
from .lock_heartbeat_tracker import (
    BURST,
    BURST_KIND,
    OTHER_KIND,
    REGULAR_KIND,
    radio_name,
    utc_ago,
)

_LOGGER = logging.getLogger(f"{__package__}.lock_heartbeat")
"""The heartbeat's one logger, by name: the same one `lock_heartbeat.py` has,
so a line logged here is under the name it always had."""


@dataclass(frozen=True)
class SidecarLine:
    """What a GATTspeed Sidecar's answer said beyond its signal (Step SF,
    SF-25), handed to `sidecar_listen`'s listeners as their fifth argument:
    `kind` the advert kind the board heard (`"gsn"`, `"encrypted"`, None for
    an advert of any other kind), `gsn` the lock's counter on a
    regular advert, `flag` the board's burst-run record on a `by: flag`
    answer (the dict as it came). All None on an answer that carried none."""

    kind: str | None = None
    gsn: int | None = None
    flag: dict | None = None


SIDECAR_KINDS = {GSN: REGULAR_KIND, ENCRYPTED: BURST_KIND}
"""A Sidecar line's `kind` to the copy's kind (SF-22): `gsn` is a regular
advert, `encrypted` a notice the clock sets aside; anything else is
`OTHER_KIND`."""


class SidecarAnswersMixin:
    """The part of `Heartbeat` that takes a GATTspeed Sidecar's answers.

    `Heartbeat` takes it in as a base class; every method here is a method of
    the heartbeat, and all of its state is made in `Heartbeat.__init__`.

    State it writes: the counts `_sidecar_flags_stale`, `_sidecar_flags_late`
    and `_sidecar_flags_bad` (`beat_clock` carries them).

    State it reads: `_cancel` (None while stopped), `_sidecar_listeners`,
    `_link_up_at`, `_logs`, `address` and `tracker`.

    Host methods it calls: `_add`, `_dispatch`, `_note_failure` and `_spent`
    (`lock_heartbeat.py`)."""

    def sidecar_listen(self, listener: Callable[[str, float, int, str, SidecarLine], None]
                       ) -> Callable[[], None]:
        """`listener(name, t, rssi, by, line)` for every GATTspeed Sidecar
        answer that carries the lock's signal, whatever `by` says (BG-13): the
        board's short name, the answer's arrival on `bluetooth.MONOTONIC_TIME`'s
        clock, the lock's signal there, the board's `by`, and the rest of the
        line as a `SidecarLine` (`kind`, `gsn`, `flag`; Step SF, SF-25). Called
        before the heartbeat uses the answer; a listener that raises stops
        nothing. `stop()` leaves the listener in place; the returned undo takes
        it off, once."""
        return self._add(self._sidecar_listeners, listener)

    def sidecar_answer(self, radio: str, rssi: int | None, *, by: str,
                       t: float | None = None, kind: str | None = None,
                       gsn: int | None = None, flag: dict | None = None) -> None:
        """A GATTspeed Sidecar's answer carrying the lock's signal (B1-39):
        `radio` the board's name, `rssi` the lock's signal there, `by` why the
        board sent it, `t` when the answer arrived on
        `bluetooth.MONOTONIC_TIME`'s clock (now when not given); since Step SF
        `kind` the advert kind the board heard (`"gsn"` / `"encrypted"` / None),
        `gsn` the lock's counter on it, and `flag` the board's burst-run record
        on a `by: flag` answer.

        Every answer with a signal goes first to the `sidecar_listen`
        listeners, whatever `by` says (BG-13: the copies logs file), with the
        line's `kind`, `gsn` and `flag` as a `SidecarLine` (SF-25). Then:

        - `by: advert` -- the board has just heard the lock: a copy to the
          clock, like any radio's, of the kind the line names (SF-22: a `gsn`
          line is a regular advert, an `encrypted` line a notice the clock
          sets aside, no kind the unknown kind). It ends the board's held
          burst runs (SF-24: the board answers an advert only outside every
          flag). A `gsn` on the line goes to the Apple Home trigger's counter
          entrance (SF-26).
        - `by: flag` with a record -- the board's own burst run of one kind
          turned on or off (SF-20, SF-23): a held run in the clock's flags is
          set or ended from it (`beat_burst by=board`), unless it is stale
          (`_sidecar_flag`); a `gsn` on it goes to the counter entrance, and
          an encrypted run turning on is a burst heard (SF-27).
        - `by: phone` or `by: beat` -- the board's own timer: the board heard
          nothing new of the lock at that moment, so the line is no copy and
          no guess: ignored (a board's timer replies are labelled `phone` or
          `beat`; the heartbeat uses neither), as is any other `by`.

        Nothing while stopped; never raises."""
        if self._cancel is None:
            return
        signal = isinstance(rssi, int) and not isinstance(rssi, bool)
        record = flag if by == "flag" and isinstance(flag, Mapping) else None
        if (by != "advert" and record is None
                and not (signal and self._sidecar_listeners)):
            return
        started = time.perf_counter_ns()
        now = bluetooth.MONOTONIC_TIME() if t is None else t
        try:
            name = radio_name(radio)
            if signal:
                line = SidecarLine(kind=kind, gsn=gsn, flag=flag)
                for listener in list(self._sidecar_listeners):
                    try:
                        listener(name, now, rssi, by, line)
                    except Exception:  # noqa: BLE001 - one listener must not stop the rest
                        _LOGGER.debug("A heartbeat Sidecar listener failed", exc_info=True)
            if by == "advert" and signal:
                # An advert with no signal is no copy (the Step SF review).
                self._dispatch(self.tracker.copy(f"sidecar {name}", name, now, rssi,
                                                 SIDECAR_KINDS.get(kind, OTHER_KIND), sidecar=True))
                if gsn is not None:
                    self._hand_on("feed_counter", now, gsn=gsn, source=name, via="sidecar",
                                  rssi=rssi)
            elif record is not None:
                self._sidecar_flag(name, now, record)
        except Exception as err:  # noqa: BLE001 - the heartbeat must never fail the lock
            self._note_failure(err)
        self._spent(started, now, f"sidecar {radio}")

    def _sidecar_flag(self, name: str, now: float, record: Mapping[str, Any]) -> None:
        """A board's `by: flag` record at `now` (SF-23: *"drops a board's off
        or on after `link_up` as stale"*). Malformed (`kind` not `gsn` /
        `encrypted`, `on` not a bool, `age_ms` not a number): dropped and
        counted, no record. Stale: the change (`now` less `age_ms`) at or
        before the last `link_up()` (`reason=link_up`), or our link holding
        the lock now (`reason=connected`): dropped, one `sidecar_flag_stale`,
        counted. Else the tracker sets or ends the board's held run, the
        listeners hear each change. A record older than the trigger's burst
        window (`homekit_trigger.BURST_WINDOW_S`) stops there: one
        `sidecar_flag_late`, counted (the Step SF review). Otherwise a GSN
        record's `gsn` goes to the trigger's counter entrance with no signal
        (SF-26; an encrypted record's is the counter from before its burst),
        and an encrypted run turning on -- a change, not a repeat -- is
        a burst heard (SF-27) only when it turns the system's encrypted flag
        on: with any radio's encrypted run still on (a proxy's, hci0's, or
        the board's own re-raise after its lull) it is the same burst
        (session 160, the owner)."""
        kind, on, age_ms = record.get("kind"), record.get("on"), record.get("age_ms")
        if (kind not in (GSN, ENCRYPTED) or not isinstance(on, bool)
                or not isinstance(age_ms, (int, float)) or isinstance(age_ms, bool)):
            self._sidecar_flags_bad += 1
            return
        reason = None
        if self._link_up_at is not None and now - age_ms / 1000 <= self._link_up_at:
            reason = "link_up"
        elif self.tracker._link() is True:
            reason = "connected"
        if reason is not None:
            self._sidecar_flags_stale += 1
            self._logs("sidecar_flag_stale", radio=name, kind=kind, on=on, age_ms=age_ms,
                       reason=reason)
            return
        # The system's encrypted flag before the record (session 160, the
        # owner: the flag lifts only when every radio's run has lifted): a
        # board's own off and on inside one burst is not a new burst.
        clock = self.tracker.clock
        was_on = clock.bursts.on(ENCRYPTED, now, clock.beat_s())
        happened = self.tracker.sidecar_flag(f"sidecar {name}", name, now, record)
        self._dispatch(happened)
        if age_ms / 1000 > homekit_trigger.BURST_WINDOW_S:
            # Queued on the board past the trigger's own burst window (a Home
            # Assistant restart, a feed gap): the run is set, but the change
            # is no news to the trigger (the Step SF review).
            self._sidecar_flags_late += 1
            self._logs("sidecar_flag_late", radio=name, kind=kind, on=on, age_ms=age_ms)
            return
        gsn = record.get("gsn")
        # A GSN record's counter only (the Step SF review): an encrypted
        # record carries the counter from before its burst, which the board's
        # advert answers already gave. An int only (R1): a board's text or
        # boolean here would become the trigger's baseline.
        if kind == GSN and isinstance(gsn, int) and not isinstance(gsn, bool):
            self._hand_on("feed_counter", now, gsn=gsn, source=name, via="sidecar", rssi=None)
        if kind == ENCRYPTED and on and not was_on and any(
                what == BURST and value.on and value.flag_kind == ENCRYPTED
                for what, value in happened):
            self._hand_on("feed_burst_flag", now, source=name, via="sidecar")

    def _hand_on(self, entrance: str, now: float, **kw: Any) -> None:
        """A board's GSN (`feed_counter`, SF-26) or encrypted flag turning on
        (`feed_burst_flag`, SF-27: *"As a burst heard"*) to the Apple Home
        trigger, dated to `now`; the shape of `_on_advert`'s hand-on: never
        raises."""
        try:
            getattr(homekit_trigger, entrance)(
                self.address, now=now, utc=utc_ago(max(0.0, bluetooth.MONOTONIC_TIME() - now)),
                **kw)
        except Exception:  # noqa: BLE001 - the trigger must never fail the lock
            _LOGGER.debug("A Sidecar's line could not be handed to the HomeKit trigger (%s)",
                          entrance, exc_info=True)
