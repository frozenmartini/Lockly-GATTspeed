"""Parser for the 0x1E status reply.

Offsets are into the **decrypted, padding-stripped** payload: on lock type 105,
121 bytes on the wire are 9 of framing plus **112 of ciphertext**, and
stripping the inbound padding marker leaves **104 of payload**. The two numbers are easy to conflate
and this docstring did, giving 112 as the payload length; every offset below
indexes into the 104. Offsets are read from the application; the values at them
are confirmed against a real lock over 1,657 polls.

Two of these fields are why this integration is a rewrite rather than a port.
The battery offset and the door-sensor bit are both wrong in the fork's
upstream, and both were wrong in a way that looked plausible.
"""

from __future__ import annotations

from .caps import Capabilities, known_capabilities
from .errors import ProtoError

from dataclasses import dataclass, field

# Offsets into the decrypted, padding-stripped payload.
_FIRMWARE = slice(0, 4)
_FLAGS = 4
_BATTERY_PCT = 7
_BATTERY_FLAG = 8
# The same bytes on an AA lock: two LE u16 voltages (`proto/battery.py`).
_WAKEUP_VOLTAGE = slice(5, 7)
_START_VOLTAGE = slice(7, 9)
_CLOCK = slice(9, 15)
_AUTOLOCK_DELAY = slice(16, 18)
_LOCK_TYPE = 18
_NONCE = slice(19, 27)
_SOLAR_MV = slice(84, 86)
_BLE_VERSION = slice(86, 90)
_AUTOLOCK_CHECKS_SENSOR = 90

MIN_LEN = 27
"""The fields every model carries end with the nonce at byte 26. Shorter than
this is not a status reply, whatever the cmd type claimed. The app accepts 27
and reads the rest by length (`QueryLockStatusCmd.parseNewLockStatus`); the
older-command models are expected to answer shorter than 105's 104 bytes, and
this is their minimum."""

TAIL_LEN = 91
"""Where 105's tail fields end: solar voltage, the Bluetooth module version and
the auto-lock door-sensor flag. **The minimum for 105, every other `0x52` row
and an unknown type**, as it was before the older-command rows (review 2,
finding 4: relaxing it for every row let a truncated 105 reply parse). An
older-command row shorter than this reports the three tail fields as None."""

BATTERY_UNAVAILABLE = 0xF1
"""Byte 8. Checked **before** byte 7 -- when this is set the percent byte is
not a reading, and publishing it would show a confident wrong number."""

# Byte 4, the status bitfield.
_BIT_WIRED_SENSOR = 0
_BIT_BOLT = 1
_BIT_WIRELESS_SENSOR = 2
_BIT_INVALID_VOLTAGE = 4


class StatusParseError(ProtoError, ValueError):
    """The payload is not a status reply we can trust."""


def _decimal_pairs(data: bytes) -> str:
    """Each byte is its own **decimal** value, zero-padded to two digits.

    Correct for the clock (`26 09 14` -> "260914", year 2026) and for the lock
    type (0x69 -> 105). ⚠️ **Not** correct for the version fields, which look
    similar and are not -- see `_version`.
    """
    return "".join(f"{b:02d}" for b in data)


def _version(data: bytes) -> str:
    """A 4-byte version field: `b[3].b[2].b[1]`, as **hex digit pairs**.

    The application parses the decrypted reply as a hex *string* and slices
    characters out of it, so a version component is the two hex characters
    themselves -- BCD in practice -- and not the byte's decimal value. It also
    reads them **backwards** and drops `b[0]` entirely
    (`ble-opcode-table-reharvest.md`, `QueryLockStatusCmd:169-171`).

    Proved against the vendor app's own About page, 2026-09-21. Four of the
    five versions it publishes are in this reply and each appears at exactly
    one offset under this rendering and none under any other:

        bytes  0-3   1.00.91   "Front Panel Version"   (main board)
        bytes 68-71  1.00.76   "Back Panel Version"    (sub board)
        bytes 76-79  2.02.72   "Wi-Fi Version"
        bytes 86-89  1.14.28   "Bluetooth Version"

    The fifth -- the app's headline "Version 1.14.31" -- is not in this reply
    under any offset, so it is not ours to report and is not guessed at here.

    ⚠️ This shipped as `_decimal_pairs` until 2026-09-21 and put "001450001"
    on the device page where the app says 1.00.91. The unit fixture had been
    built from the same misreading, so it agreed; the golden frame from the
    real lock was never checked against a published number. Non-BCD nibbles
    would surface as hex letters, which is the honest failure.
    """
    return f"{data[3]:x}.{data[2]:02x}.{data[1]:02x}"


def _le16(data: bytes) -> int:
    return int.from_bytes(data, "little")


@dataclass(frozen=True)
class Status:
    """A decoded 0x1E reply.

    `to_log()` is the only representation that may be written to a logs file
    or a diagnostics dump; the nonce never appears in either.
    """

    firmware: str
    locked: bool
    battery_percent: int | None
    battery_unavailable: bool
    """Lithium: byte 8 is `0xF1`, or the check-battery bit on a row that has
    it. AA: that bit on a row that has it, or the voltage the table uses is
    not a plausible reading. Either way `battery_percent` is None."""
    invalid_voltage: bool
    lock_clock: str
    autolock_delay_s: int
    lock_type: int
    solar_mv: int | None
    ble_version: str | None
    autolock_checks_door_sensor: bool | None
    """The three tail fields: None on a reply shorter than `TAIL_LEN`."""

    wired_sensor_bit: bool
    wireless_sensor_bit: bool
    """Both door-sensor bits are parsed and **neither is exposed as an entity
    on lock type 105.** Bit 0 is the door once the lock's built-in sensor is
    fitted (1 = open, 0 = closed, checked on hardware 2026-10-15); with no
    sensor fitted it always reads 1. Neither is used (owner, 2026-10-16: the
    lock's door sensor is taken only from the cloud's push, and only if that
    push is live and consistent, which it was not). Bit 2 is unverified on
    this hardware. Kept for diagnostics."""

    wakeup_voltage: int | None = None
    start_voltage: int | None = None
    """AA locks only, in the lock's unit (hundredths of a volt, inferred).
    None on a lithium lock, where these bytes carry the percent instead."""

    nonce: bytes = field(repr=False, default=b"")
    """Cached for models that need it in later commands. Never logged, never
    included in `to_log()`, excluded from `repr`. Lock type 105 takes the
    timestamp branch and never uses this."""

    def to_log(self) -> dict[str, object]:
        """Safe-by-construction projection for logs and diagnostics."""
        return {
            "firmware": self.firmware,
            "locked": self.locked,
            "battery_percent": self.battery_percent,
            "battery_unavailable": self.battery_unavailable,
            "wakeup_voltage": self.wakeup_voltage,
            "start_voltage": self.start_voltage,
            "invalid_voltage": self.invalid_voltage,
            "lock_clock": self.lock_clock,
            "autolock_delay_s": self.autolock_delay_s,
            "lock_type": self.lock_type,
            "solar_mv": self.solar_mv,
            "ble_version": self.ble_version,
            "autolock_checks_door_sensor": self.autolock_checks_door_sensor,
            "wired_sensor_bit": self.wired_sensor_bit,
            "wireless_sensor_bit": self.wireless_sensor_bit,
            "nonce_len": len(self.nonce),
        }

    def __str__(self) -> str:  # never let a bare print leak the nonce
        return f"Status({self.to_log()})"


def parse_status(plain: bytes, caps: Capabilities | None = None) -> Status:
    """Decode a decrypted, padding-stripped 0x1E payload.

    The battery bytes mean different things by model, and the model is byte 18
    of this same reply, so the row is looked up from it unless `caps` is given.
    A type with no row is read the lithium way, as it always was; such a lock
    is refused as soon as the caller asks for its capabilities.
    """
    if len(plain) < MIN_LEN:
        raise StatusParseError(
            f"status payload is {len(plain)} bytes, need at least {MIN_LEN}"
        )
    if caps is None:
        caps = known_capabilities(plain[_LOCK_TYPE])
    if (caps is None or caps.supports_82_cmd) and len(plain) < TAIL_LEN:
        # The `0x52` rows answer the full reply on hardware (105: 104 bytes,
        # 1,657 polls); a shorter one is a truncation, not a variant.
        raise StatusParseError(
            f"status payload is {len(plain)} bytes, need at least {TAIL_LEN} on "
            f"lock type {plain[_LOCK_TYPE]}"
        )

    flags = plain[_FLAGS]
    # Byte 4 bit 4 is the app's "check battery" signal -- but only on the
    # models with `isSupportEleActive` (`QueryLockStatusCmd.isNeedCheckBattery`,
    # `:682-694`): 105 and its AA siblings, the Secure Plus deadbolts from a
    # firmware, the Touch family; not the latches, Model 6S or the Vision
    # locks, where the level stands whatever the bit says. On a lithium row
    # it joins the 0xF1 flag; on an AA row it blanks the table's answer.
    check_battery = (caps is not None and caps.check_battery_flag
                     and bool((flags >> _BIT_INVALID_VOLTAGE) & 1))
    wakeup = start = None
    if caps is not None and caps.battery_curve is not None:
        wakeup = _le16(plain[_WAKEUP_VOLTAGE])
        start = _le16(plain[_START_VOLTAGE])
        percent = caps.battery_curve.percent(wakeup, start)
        # 103/104 add `startVoltage == 0` (`isSupportVoltageZero`), which the
        # plausibility floor in `battery.py` already covers.
        if check_battery:
            percent = None
        unavailable = percent is None
    else:
        unavailable = plain[_BATTERY_FLAG] == BATTERY_UNAVAILABLE or check_battery
        percent = None if unavailable else plain[_BATTERY_PCT]

    has_tail = len(plain) >= TAIL_LEN
    return Status(
        firmware=_version(plain[_FIRMWARE]),
        # bit 1: 1 means UNLOCKED. Cross-checked on hardware, where the app's
        # own A1/A3 status bytes track it: 0xA1 LOCKED, 0xA3 UNLOCKED.
        locked=not (flags >> _BIT_BOLT) & 1,
        battery_percent=percent,
        battery_unavailable=unavailable,
        wakeup_voltage=wakeup,
        start_voltage=start,
        invalid_voltage=bool((flags >> _BIT_INVALID_VOLTAGE) & 1),
        lock_clock=_decimal_pairs(plain[_CLOCK]),
        # The app calls this `autoUnLockTime`. It is the auto-**LOCK** delay.
        # The name is a trap and has already cost someone a wrong entity.
        autolock_delay_s=_le16(plain[_AUTOLOCK_DELAY]),
        # Plain integer, not decimal-pair encoded: 0x69 is 105.
        lock_type=plain[_LOCK_TYPE],
        solar_mv=_le16(plain[_SOLAR_MV]) if has_tail else None,
        # Bytes 27..30 hold *a* BLE module version. It is not this one, and
        # upstream reads that one. The real version is at 86..89.
        ble_version=_version(plain[_BLE_VERSION]) if has_tail else None,
        autolock_checks_door_sensor=(bool(plain[_AUTOLOCK_CHECKS_SENSOR])
                                     if has_tail else None),
        wired_sensor_bit=bool((flags >> _BIT_WIRED_SENSOR) & 1),
        wireless_sensor_bit=bool((flags >> _BIT_WIRELESS_SENSOR) & 1),
        nonce=bytes(plain[_NONCE]),
    )
