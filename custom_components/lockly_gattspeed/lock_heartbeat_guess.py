"""The heartbeat's guessed beat: the timer that gives a connect run a beat no
radio heard (B1-52, B1-56, B1-58; the pause for a short run of fast copies,
Step BG's review).

One part of `Heartbeat` (`lock_heartbeat.py`), which takes `GuessMixin` in as
a base class. While at least one connect run listens (`guess_listen`), and
only then, a timer on Home Assistant's loop is set for the time the clock's
`next_guess` names; when it is due and no copy of that beat came, the runs get
a `Beat` with `guessed` true. Each beat number is given once. The clock is
told nothing, no other reader gets a guessed beat, and a guessed beat never
ends a silence.

`lock_heartbeat.py` binds `GUESS_KIND` and `GUESS_PAUSE_MARGIN_S` again; the
tests read `GUESS_KIND` there.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from homeassistant.components import bluetooth

from .lock_heartbeat_tracker import Beat, utc_ago

_LOGGER = logging.getLogger(f"{__package__}.lock_heartbeat")
"""The heartbeat's one logger, by name: the same one `lock_heartbeat.py` has,
so a line logged here is under the name it always had."""


GUESS_KIND = "guess"
"""A guessed beat's kind: no copy, the clock's guess (B1-56)."""

GUESS_PAUSE_MARGIN_S = 0.001
"""A millisecond past the end of a short run of fast copies
(`BeatClock.guess_paused_until`), the guess timer asks the clock for a guess
again: the clock's own test is strictly past three quarters of a beat (code
review of Step BG, 2026-10-22)."""


class GuessMixin:
    """The part of `Heartbeat` that runs the guess timer.

    `Heartbeat` takes it in as a base class; every method here is a method of
    the heartbeat, and all of its state is made in `Heartbeat.__init__`.

    State it writes: `_guess_timer`, `_guess_at`, `_guess_from`,
    `_guessed_upto` and `_guessed_n`; it adds each run's cost to `_guess_costs`
    (`Heartbeat._maybe_record` empties it).

    State it reads: `_cancel` (None while stopped), `_guess_listeners`, `hass`
    (its loop) and `tracker`.

    Host methods it calls: `_dispatch` and `_note_failure`
    (`lock_heartbeat.py`).

    Who calls in: `Heartbeat._dispatch` (a beat sets the timer again),
    `Heartbeat.released` and `Heartbeat.stop` (`_arm_guess`, `_cancel_guess`)."""

    def guess_listen(self, listener: Callable[[Beat], None]) -> Callable[[], None]:
        """`listener(beat)` with a guessed beat (`Beat.guessed`, B1-56) at each
        beat no radio heard, while the clock has a guess. The guess is the
        clock's own, from its timer; each beat number is given once, and never
        once a radio heard it. For a connect run only: nothing else reads the
        guess (B1-51). The timer runs while at least one listens; the
        returned undo takes it off, once, and the last one off cancels the
        timer."""
        self._guess_listeners.append(listener)
        removed = False

        def remove() -> None:
            nonlocal removed
            if removed:
                return
            removed = True
            self._guess_listeners.remove(listener)
            if not self._guess_listeners:
                self._cancel_guess()
        if len(self._guess_listeners) == 1:
            self._arm_guess()
        return remove

    # -- the guess (B1-56) ---------------------------------------------------

    def _cancel_guess(self) -> None:
        timer, self._guess_timer = self._guess_timer, None
        self._guess_at = None
        if timer is not None:
            timer.cancel()

    def _next_guess(self, after: float) -> tuple[float, int] | None:
        """The clock's next guess after `after` (`HeartbeatTracker.guess`),
        passing over a beat number already given. The clock's grid moves by
        microseconds when a packet closes, and `next_guess` is arithmetic on
        floats, so asking again after the last guess's own time can find that
        same beat again, a hair later or a hair earlier; giving it again would
        put the previous beat in place of the next one. The number is what a
        beat is, so the number is what is counted once (B1-56, B1-58)."""
        found = self.tracker.guess(after)
        for _ in range(4):
            if found is None or self._guessed_n is None or found[1] > self._guessed_n:
                break
            found = self.tracker.guess(found[0])
        return found

    def _arm_guess(self) -> None:
        """Set the timer for the clock's next guess after now and after the
        last one given; none while stopped, with no run listening, or with
        no guess (no anchor, after `gap`, past the hold); with the guess held
        back only for a short run of fast copies, a timer to ask again when
        that pause is over (`_arm_after_pause`). A beat re-arms it."""
        if self._cancel is None or not self._guess_listeners:
            self._cancel_guess()
            return
        try:
            now = bluetooth.MONOTONIC_TIME()
            after = now if self._guessed_upto is None else max(now, self._guessed_upto)
            found = self._next_guess(after)
            self._cancel_guess()
            if found is None:
                self._arm_after_pause(now)
                return
            self._guess_from, self._guess_at = after, found[0]
            self._guess_timer = self.hass.loop.call_later(max(0.0, found[0] - now),
                                                          self._on_guess)
        except Exception as err:  # noqa: BLE001 - the heartbeat must never fail the lock
            self._cancel_guess()
            self._note_failure(err)

    def _arm_after_pause(self, now: float) -> None:
        """No guess now. When the clock is holding it back only for a short run
        of fast copies (a proxy's split batch, which restarts nothing, BG-09),
        ask again when that run's pause is over: otherwise one such copy ended
        the guesses for the rest of a silence, since only a new beat set the
        timer again (code review of Step BG, 2026-10-22; before BG the clock
        held no guess back for a moment). A guess held back for any other
        reason (no grid, past the hold, a stretch that restarts the grid) sets
        no timer: a pause already over sets none either, so this cannot
        spin."""
        until = self.tracker.clock.guess_paused_until()
        if until is None or until <= now:
            return
        self._guess_timer = self.hass.loop.call_later(until - now + GUESS_PAUSE_MARGIN_S,
                                                      self._arm_guess)

    def _on_guess(self) -> None:
        """The timer's guess is due. Our link's own end is looked at first
        (a release lets the clock go, and there is no guess). Then the clock
        is asked again: a guess moved later is waited for, one already heard
        is passed over, and otherwise the runs get the guessed beat. The
        clock is told nothing."""
        self._guess_timer = None
        armed, after = self._guess_at, self._guess_from
        self._guess_at = None
        if self._cancel is None or not self._guess_listeners or armed is None or after is None:
            return
        started = time.perf_counter_ns()
        now = bluetooth.MONOTONIC_TIME()
        try:
            self._dispatch(self.tracker.release_check(now), rearm=False)
            found = self._next_guess(after)
            if found is not None and found[0] > armed + 1e-6:
                # The clock's grid moved later since the timer was set: wait
                # the difference, from the moment this timer was set for.
                self._guess_from, self._guess_at = after, found[0]
                self._guess_timer = self.hass.loop.call_later(found[0] - armed, self._on_guess)
                self._guess_costs.append(time.perf_counter_ns() - started)
                return
            if found is not None:
                at, n = found
                self._guessed_upto, self._guessed_n = at, n
                last = self.tracker.last
                if last is None or last.beat is None or last.beat < n:
                    self._give_guess(Beat(
                        stamp=at, utc=utc_ago(max(0.0, now - at)),
                        source="", radio="", rssi=None, kind=GUESS_KIND, beat=n, guessed=True))
        except Exception as err:  # noqa: BLE001 - the heartbeat must never fail the lock
            self._note_failure(err)
        self._guess_costs.append(time.perf_counter_ns() - started)
        self._arm_guess()

    def _give_guess(self, beat: Beat) -> None:
        for listener in list(self._guess_listeners):
            try:
                listener(beat)
            except Exception:  # noqa: BLE001 - one listener must not stop the rest
                _LOGGER.debug("A heartbeat guess listener failed", exc_info=True)
