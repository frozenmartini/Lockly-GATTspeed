"""Battery level for the AA models, which report two voltages instead of a percent.

A lithium lock (type 105) works out its own percent and sends it at byte 7 of
the status reply. An AA lock sends two voltages instead, and the app turns one
of them into a percent with a table of thresholds. Which voltage, and which
table, depends on the model family.

The two voltages, both little-endian 16-bit, in hundredths of a volt (the unit
is inferred from the app's own comparisons, not measured):

* bytes 5-6, `wakeup`: measured when the lock wakes, with no load.
* bytes 7-8, `start`: measured when the motor starts, under load.

The thresholds below are the app's shipped defaults, the same in Lockly 3.3.4
and Lockly Home 1.5.7. The app can replace them from its remote configuration;
in September 2026 it did not replace these, so they are what the app shows.

Two things the app does that this module does not:

* Lockly Home adds a ceiling: 100 % at a `start` voltage of 512 or more on the
  PGK models. The table already reads 100 above 502, so leaving it out changes
  nothing. (The older Lockly 3.3.4 app has no ceiling value, reads it as 0, and
  shows 100 % whatever the voltage; that app sends these models to Home.)
* The app holds back a rise of 10-19 points between readings, to stop the gauge
  bouncing up after the motor stops. That needs the previous reading, which a
  pure decoder does not have; the caller can add it if the gauge proves jumpy.
"""

from __future__ import annotations

from enum import Enum

MIN_PLAUSIBLE = 10
"""A voltage at or below this is not a reading. The app uses the same test
before it stores a level (`wakeupVoltage > 10 && startVoltage > 10`)."""


class BatteryCurve(Enum):
    """Which table turns a voltage into a percent, and which voltage it uses."""

    PGK = "pgk"
    """`pgk_power_threshold`, fed the `start` voltage. Types 102, 103, 104,
    124, 132, 133 (`isSupportPGKBattery()`)."""

    S6 = "s6"
    """`s6_power_threshold`, fed the `wakeup` voltage. The 6-series latches
    (`is6Model()`): 127, the Secure Plus latches 4, 6, 18, 21, 31, 85, and
    the Model 6S latch, 40."""

    S7 = "s7"
    """`s7_power_threshold`, fed the `start` voltage. The 7-series deadbolts
    (`is7Model()`) that are not PGK: the Secure Plus deadbolts 1, 2, 22, 34,
    46, 72, 86, 92 (72 as Lockly Home reads it; Lockly 3.3.4 uses its 798
    table for that type), and the Model 7S deadbolt, 39.
    The same shape as PGK with different numbers; the app's extra 100 %
    ceiling at `start >= power110` (500) changes nothing, since the table is
    already 100 above 476, and its hold on a rising reading is not copied
    (see above)."""

    Y7 = "7y"
    """`7y_power_threshold`, fed the `start` voltage. The Touch family
    (`isNoScreen()`): Flex Touch 55, Access Touch 58, Access Touch Pro 89.
    `get7YPower` is the PGK/s7 shape with `power0` as its lowest test."""

    def percent(self, wakeup: int, start: int) -> int | None:
        """The level the app's table gives, or None when there is no reading."""
        volts = wakeup if self is BatteryCurve.S6 else start
        if volts <= MIN_PLAUSIBLE:
            return None
        if self is BatteryCurve.PGK:
            return _descending(_PGK, volts)
        if self is BatteryCurve.S7:
            return _descending(_S7, volts)
        if self is BatteryCurve.Y7:
            return _descending(_Y7, volts)
        return _ascending(_S6, volts)


# (percent, threshold) pairs, highest first. From the app's remote-config defaults.
_PGK = (
    (100, 502), (90, 492), (80, 482), (70, 472), (60, 462), (50, 452),
    (40, 442), (30, 432), (20, 422), (10, 402), (5, 382),
)
_S7 = (
    (100, 476), (90, 453), (80, 434), (70, 425), (60, 421), (50, 414),
    (40, 403), (30, 393), (20, 383), (10, 376), (5, 371),
)
_Y7 = (
    (100, 486), (90, 463), (80, 444), (70, 435), (60, 431), (50, 424),
    (40, 413), (30, 403), (20, 393), (10, 386), (5, 381),
)
_S6 = (
    (100, 600), (90, 573), (80, 550), (70, 535), (60, 524), (50, 516),
    (40, 505), (30, 493), (20, 472), (10, 439), (0, 383),
)


def _descending(table: tuple[tuple[int, int], ...], volts: int) -> int:
    """`getPgkPower`, `get7sPower` and `get7YPower`: the first level whose
    threshold the voltage is above. The last pair is the 5 % step: `power5`
    on PGK and s7, `power0` on 7Y (`return i > power0 ? 5 : 0`)."""
    for level, threshold in table:
        if volts > threshold:
            return level
    return 0


def _ascending(table: tuple[tuple[int, int], ...], volts: int) -> int:
    """`get6sAnd8sPower`: the lowest level whose threshold the voltage does not
    exceed, reported as that level; above the 90 % threshold it is 100.

    The app walks up from `power0` (0 %) to `power90` (90 %); `power100` is not
    used by the table itself, only by a ceiling that gives the same answer."""
    for level, threshold in reversed(table[1:]):
        if volts <= threshold:
            return level
    return 100
