"""Per radio, the lock's recent signal: what the radio race's floor and its
ranking read (Step MS-3, MS3-08, MS3-22).

**What it is.** Each closed packet of the lock's (`lock_beat.Packet`, given by
`Heartbeat.packet_listen`) names every radio that heard that beat, with its
signal. This keeps, per radio, the signals of the lock's last `beats` beat
numbers, counted back from the newest beat noted, and says two things about
each radio:

- `median_dbm(label)`: the median of its signals over that window, or None
  with fewer than `min_signals` of them (a radio heard that seldom does not
  clear the floor; it may still fill an empty place);
- `beats_heard(label)`: how many of those beats it heard.

Radios are known here by the heartbeat's label (`HeartbeatTracker.label`);
`Heartbeat.source_of(label)` maps a label to the radio's scanner source.

Pure: nothing here reads a clock, imports Home Assistant, subscribes to
anything or talks to a radio. The window is counted in the lock's beat
numbers, which only grow (a silence moves them on by the beats it lasted), so
a radio that stopped hearing the lock drops out of the window by itself.
"""

from __future__ import annotations

from statistics import median
from typing import Any

DEFAULT_BEATS = 20
"""The window, in beats (MS3-22: about 11 s at the lock's 0.55 s beat).
`const.RACE_SIGNAL_BEATS` is the value the link passes."""

MIN_SIGNALS = 3
"""Signals needed in the window for a median (MS3-22)."""


class RadioSignals:
    """The last `beats` beats' signals of the lock, per radio label."""

    def __init__(self, beats: int = DEFAULT_BEATS, *, min_signals: int = MIN_SIGNALS) -> None:
        if beats < 1:
            raise ValueError("beats must be at least 1")
        self.beats = int(beats)
        self.min_signals = int(min_signals)
        self._heard: dict[str, dict[int, int | None]] = {}
        """Per label, beat number to signal (None: heard with no signal)."""
        self._newest: int | None = None

    # -- feeding ----------------------------------------------------------------

    def note(self, packet: Any) -> None:
        """One closed packet: each radio in `packet.radios` heard its beat with
        that signal. A second packet with the same beat number replaces that beat's entries
        for the radios it names."""
        beat = int(packet.beat)
        if self._newest is None or beat > self._newest:
            self._newest = beat
        if beat <= self._newest - self.beats:
            return  # older than the window already
        for label, rssi in dict(packet.radios).items():
            self._heard.setdefault(label, {})[beat] = rssi if isinstance(rssi, int) else None
        self._trim()

    def forget_before(self, beat: int) -> None:
        """Drop every entry for a beat number below `beat`."""
        for label in list(self._heard):
            kept = {n: r for n, r in self._heard[label].items() if n >= beat}
            if kept:
                self._heard[label] = kept
            else:
                del self._heard[label]

    # -- reading ------------------------------------------------------------------

    def labels(self) -> list[str]:
        """Every radio with a beat in the window, sorted."""
        return sorted(label for label in self._heard if self._window(label))

    def beats_heard(self, label: str) -> int:
        """Beats in the window this radio heard."""
        return len(self._window(label))

    def median_dbm(self, label: str) -> float | None:
        """The median of the radio's signals in the window; None with fewer
        than `min_signals` signals."""
        signals = [r for r in self._window(label).values() if r is not None]
        if len(signals) < self.min_signals:
            return None
        return float(median(signals))

    # -- inside -------------------------------------------------------------------

    def _floor(self) -> int | None:
        return None if self._newest is None else self._newest - self.beats + 1

    def _window(self, label: str) -> dict[int, int | None]:
        heard = self._heard.get(label)
        low = self._floor()
        if not heard or low is None:
            return {}
        return {n: r for n, r in heard.items() if n >= low}

    def _trim(self) -> None:
        low = self._floor()
        if low is not None:
            self.forget_before(low)
