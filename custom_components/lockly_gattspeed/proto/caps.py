"""Per-model capability table.

The lock's own behaviour varies by model, and the app expresses that as a pile
of boolean predicates (`isSupport82Cmd()`, `isVision()`, ...) over a lock-type
number. That number arrives in **byte 18 of the decrypted status reply**, not
from the cloud record -- so the flow is always: read status once, learn the
type, then build commands for it.

Some predicates also depend on the lock's **main-board firmware**, which is
bytes 0-3 of the same reply. A row that depends on it is written here as a set
of rules and resolved against the version the lock reported, with the app's
own comparison (`version_at_least`). A lock below the version its model needs
is refused, not served with a guess.

Two rules govern this file, and both exist because only one lock model can
ever be tested in this house.

**Every row is labelled `VERIFIED` or `DERIVED`, and the second never reads as
the first.** `VERIFIED` means observed on real hardware. `DERIVED` means read
out of the decompiled application and believed, but never sent to a lock.

**An unknown lock type is refused, not defaulted.** A missing predicate must
never silently evaluate false: "not in the 82-command list" and "we have never
heard of this model" would then build different frames while looking
identical, and the difference is which opcode operates the motor. Refusing is
the only safe reading of absent evidence.
"""

from __future__ import annotations

from .battery import BatteryCurve
from .errors import ProtoError

from dataclasses import dataclass, replace
from enum import Enum


class Provenance(Enum):
    """How much a row is worth."""

    VERIFIED = "verified on hardware"
    DERIVED = "derived from the application"


OP_ACCESS_LOG_PAGED = 0x94
"""The paged access log (`Log148Cmd`), on `isSupport148Cmd` models."""

OP_SYNC_LOG = 0x04
"""The one-shot access log (`SyncUnlockRecordCmd`), 10-byte records."""

OP_SYNC_LOG_WIDE = 0x78
"""The same one-shot log with 11-byte records and a 2-byte slot, on
`isSupportLog120` firmware."""

ONE_SHOT_LOG_OPCODES = frozenset({OP_SYNC_LOG, OP_SYNC_LOG_WIDE})
"""The two forms of the one-shot log."""

OP_MOTOR = 0x52
"""Operate the bolt, on `isSupport82Cmd` models."""

OP_MOTOR_LEGACY = 0x22
"""Operate the bolt: the older command, on every other model."""


@dataclass(frozen=True)
class Capabilities:
    """What a lock model needs from the frame builders.

    Field names mirror the app's predicates so a claim here can be checked
    against the decompiled source without a translation step.
    """

    lock_type: int
    model: str
    provenance: Provenance

    supports_aes: bool
    """AES status command 0x1E rather than the legacy plaintext 0x09."""

    supports_82_cmd: bool
    """Motor command is 0x52 rather than 0x22. Also widens the slot field."""

    supports_timestamp: bool
    """Trailing 8-byte field is a little-endian millisecond timestamp rather
    than the nonce cached from the last status reply."""

    lithium_battery: bool
    """Battery is a plain percent at byte 7 rather than two LE u16 voltages."""

    battery_curve: BatteryCurve | None
    """For a lock that is not lithium: which table turns its voltages into a
    percent. None exactly when `lithium_battery` is true -- a row that says
    neither cannot report a level, and is refused below."""

    aes_encrypt_f0: bool
    """Decrypted replies may use a single trailing 0xF0 terminator, which must
    be checked before the 0x0N-marker rule."""

    wide_slot_field: bool
    """The 0x52 slot field is 2-byte LE where 0x22 carries 1 byte."""

    supports_500_group_password: bool
    """Motor reply code is 3 bytes (0A2202) rather than 2 (0A52 / 0A22).
    Changes where the payload starts, so it changes every parse."""

    supports_148_cmd: bool
    """Access log is the paged 0x94 with a split pwdId/relationUserId. False
    means the one-shot 0x04 (or 0x78) log -- **not** 0x7C, which the app sends
    only to `isSupportAccessUser` models, none of which is served here."""

    log_opcode: int | None = OP_ACCESS_LOG_PAGED
    """Which opcode reads this lock's activity log: 0x94, 0x04 or 0x78. None
    would mean no log at all; no served row says that."""

    firmware: str | None = None
    """The main-board version this row was resolved for, when the model's
    rules depend on it. None for a row that is the same on every firmware."""

    check_battery_flag: bool = False
    """`isSupportEleActive()`: status byte 4 bit 4 ("invalid voltage") means
    "check battery" on this model, and no level is shown. The app applies the
    bit only where this is true (`QueryLockStatusCmd.isNeedCheckBattery`,
    `:682-694`): on the lithium rows that have it (105) as well as the AA ones.
    The Secure Plus latches, Model 6S and the two Vision locks do not have it,
    so their level stands whatever the bit says."""

    supports_homekit: bool = False
    """`isSupportHomeKit()`: the model can be paired to Apple Home, and then
    marks every state change in its HomeKit Bluetooth advertisement. By model
    alone, no firmware gate and no server field (Lockly Home 1.5.7,
    `BluetoothBeanManager.java:1542`): types 102, 103, 104, 105, 109, 116, 117,
    127, 128 and 138. Whether a lock *is* paired is read from the advertisement
    itself (`homekit_trigger.py`)."""

    vision: bool = False
    """`isVision()`: a camera lock. On the older `0x22` command this changes
    two things (`NewUnlockCmd:73, :88`): the trailer is the time, not the
    nonce (`isSupportTimestamp = isHost && isVision`), and the encrypt-type
    nibble is 11, as on `0x52`. Nothing else we send or parse depends on it."""

    def __post_init__(self) -> None:
        if self.lithium_battery != (self.battery_curve is None):
            raise ValueError(
                f"{self.model}: a lithium lock has no battery curve, and every "
                "other lock needs one"
            )
        if self.supports_148_cmd != (self.log_opcode == OP_ACCESS_LOG_PAGED):
            raise ValueError(
                f"{self.model}: supports_148_cmd and log_opcode disagree"
            )
        if self.log_opcode not in (OP_ACCESS_LOG_PAGED, OP_SYNC_LOG, OP_SYNC_LOG_WIDE, None):
            raise ValueError(f"{self.model}: unknown log opcode 0x{self.log_opcode:02X}")

    @property
    def names_by_credential(self) -> bool:
        """A record's `pwd_id` is a credential's slot (a PIN, a fingerprint,
        an eBadge, an RFID card), named from the account's registry, not a person (rework
        #51). The app names by person only on an "access user" lock
        (`BluetoothBeanManager.isSupportAccessUser`, Lockly Home 1.5.7
        `:721-743`), which across this table is exactly the `0x52` rows, with
        no firmware gate on any of them
        (`research/access-user-flag-by-type-20261125.md`)."""
        return not self.supports_82_cmd

    @property
    def needs_nonce(self) -> bool:
        """The motor command carries the 8 bytes from the last status reply
        rather than the time. Every 0x22 row but the Vision ones, whose 0x22
        takes the time."""
        return not self.supports_timestamp

    def stale_nonce_possible(self, opcode: int) -> bool:
        """Could F3 on this request mean a stale status nonce rather than a
        wrong master code? Only on the older-command rows, and only for a
        request that carries the nonce: the one-shot log always does, the
        `0x22` motor does unless the row takes the time (Vision). 105's
        requests carry it too, but there F3 means a wrong master code."""
        if self.supports_82_cmd:
            return False
        if opcode in ONE_SHOT_LOG_OPCODES:
            return True
        return self.needs_nonce and opcode == self.motor_opcode()

    def encrypt_type(self, opcode: int) -> int:
        """Low nibble of the frame's metadata byte.

        Not a constant per model: the 0x52 family carries **11 (0x0B)** for a
        host, while everything else carries 5. Confirmed twice in source
        (`NewUnlockCmd`, `LockStatusAndReportCmd`) and twice on hardware.

        The app's own enumeration of `{1,2,3,4,5,7}` is documentation of six
        constants that nothing references; `7` is never emitted by any
        builder. Do not "restore" it.
        """
        if opcode == OP_MOTOR and self.supports_82_cmd:
            return ENCRYPT_TYPE_HOST_82
        if opcode == OP_MOTOR_LEGACY and self.vision:
            # `NewUnlockCmd:73`: `isVision() && isHost() ? 11 : getEncryptType()`.
            return ENCRYPT_TYPE_HOST_82
        return ENCRYPT_TYPE_HOST_AES

    def motor_opcode(self) -> int:
        """Which opcode operates the bolt on this model."""
        return OP_MOTOR if self.supports_82_cmd else OP_MOTOR_LEGACY

    def reply_code_len(self) -> int:
        """Reply cmd-type width in bytes, which sets where the payload starts.

        The frame header is `6 + len(reply_code)`. Most commands use a 2-byte
        code (0A || opcode); for the v1 set only 0x22 can widen, and only on
        500-group-password models.
        """
        return 3 if self.supports_500_group_password else 2


ENCRYPT_TYPE_HOST_AES = 5
"""`Cmd.getEncryptType()` for a host with AES -- 0x1E and ~120 other builders."""

ENCRYPT_TYPE_HOST_82 = 11
"""`NewUnlockCmd`: host on the 0x52 family. Guest is 12, long-term guest 13."""


# ── Firmware versions, compared the way the app compares them ──────────────


POWER_SAVING_MODELS: frozenset[str] = frozenset({
    "PGK7SWH", "PGK7SWHK", "PGK728WHK", "PGK728WRHK", "PGK6SWH", "PGK628WH",
    "PGD728FG25", "PGD238T", "PGD628FG25", "PGD7AWG25", "PGD7YWG25",
    "PGK728RWHK2", "PGS558", "PGD738", "PGD638",
})
"""The models the Lockly app shows its Battery Settings page to, where the
lock's Wi-Fi power saving mode (`0x9B`) is read and set
(`isSupportBatterySettings`, Lockly Home 1.5.7
`BluetoothBeanManager.java:1057-1062`). By model name alone; checked on a
PGK728WRHK, derived for the rest."""


def supports_power_saving(caps: "Capabilities | None") -> bool:
    """This lock has the app's power saving setting (`POWER_SAVING_MODELS`)."""
    return caps is not None and caps.model in POWER_SAVING_MODELS


def version_at_least(version: str | None, threshold: str) -> bool:
    """`HexUtils.a(threshold, version)`: is the lock's version at or above?

    Reproduced exactly, quirks included, because the gates below were written
    against this comparison and not against a semantic one:

    * equal strings are equal, whatever they contain;
    * **strings of different length never compare** -- `"1.9.38"` against
      `"1.09.38"` is false, not a numeric comparison;
    * otherwise dot-separated components are compared as integers, first
      difference wins;
    * anything non-numeric is false.

    A version that is unknown or garbled therefore fails every gate, which is
    the refusing direction.
    """
    if not version or not threshold:
        return False
    if version == threshold:
        return True
    if len(version) != len(threshold):
        return False
    try:
        have = [int(part) for part in version.split(".")]
        want = [int(part) for part in threshold.split(".")]
    except ValueError:
        return False
    for h, w in zip(have, want):
        if h != w:
            return h > w
    return False


class UnknownLockType(ProtoError):
    """Raised for a lock type with no entry.

    Deliberately not a soft failure. The caller must surface this to the user
    as "this model is not supported yet" rather than proceeding on defaults --
    guessing `supports_82_cmd` wrong means sending 0x22 to a lock expecting
    0x52, or vice versa, which is a motor command built from the wrong table.
    """

    def __init__(self, lock_type: int, detail: str | None = None, *,
                 firmware: str | None = None) -> None:
        if detail is None:
            known = NOT_SERVED.get(lock_type)
            version = f"on firmware {firmware or 'unknown'}"
            detail = (f"lock type {lock_type} ({known[0]}) {version} is not served: {known[1]}"
                      if known else
                      f"lock type {lock_type} {version} is not in the capability table")
        super().__init__(
            detail + ". Supported: " + ", ".join(
                f"{t} ({_template(row).model})" for t, row in sorted(_TABLE.items())
            )
        )
        self.lock_type = lock_type


class UnsupportedFirmware(UnknownLockType):
    """The model is known, but not at the firmware the lock reported.

    Below the version the app itself requires for the AES `0x22` command a
    lock takes a different command (`0x07`, or an unencrypted frame), neither
    of which this integration builds. Updating the lock in the Lockly app is
    the way forward, and the message says so.
    """

    def __init__(self, lock_type: int, model: str, firmware: str | None,
                 needed: str) -> None:
        super().__init__(
            lock_type,
            f"lock type {lock_type} ({model}) on firmware "
            f"{firmware or 'unknown'} is not served; it needs {needed} "
            "(update the lock in the Lockly app)",
        )
        self.model = model
        self.firmware = firmware


@dataclass(frozen=True)
class FirmwareRules:
    """How one model's row changes with its main-board firmware.

    Written from `BluetoothBeanManager.isSupportNewLock`,
    `BluetoothBean.isSupportAesEncryptF0` and `isSupportLog120` (both apps,
    2026-09-27). A bound is inclusive at the bottom and exclusive at the top,
    as the app's `g0(version, min, max)` reads it.
    """

    template: Capabilities
    """The row with every firmware-independent field filled in. Its
    `aes_encrypt_f0` is the value **above** `f0_from`, and its `log_opcode`
    the value **outside** `wide_log`."""

    motor_from: str | None = None
    """The AES `0x22` command is taken from this version. None: always."""

    motor_until: str | None = None
    """...and only below this version. None: no upper bound."""

    f0_from: str | None = None
    """`0xF0` reply padding from this version; below it the `0x0N` rule.
    None: the template's value on every firmware."""

    wide_log: tuple[tuple[str, str | None], ...] = ()
    """Firmware windows `[from, until)` where the log is `0x78` with 11-byte
    records; `until` None means open-ended. Empty: never."""

    check_battery_from: str | None = None
    """`isSupportEleActive` from this version; below it the template's
    `check_battery_flag` (True) is False. None: the template's value always."""

    def resolve(self, firmware: str | None) -> Capabilities:
        t = self.template
        if self.motor_from and not version_at_least(firmware, self.motor_from):
            raise UnsupportedFirmware(t.lock_type, t.model, firmware,
                                      f"{self.motor_from} or later")
        if self.motor_until and version_at_least(firmware, self.motor_until):
            raise UnsupportedFirmware(t.lock_type, t.model, firmware,
                                      f"a version below {self.motor_until}")
        changes: dict[str, object] = {"firmware": firmware}
        if self.f0_from and not version_at_least(firmware, self.f0_from):
            changes["aes_encrypt_f0"] = False
        if self.check_battery_from and not version_at_least(firmware, self.check_battery_from):
            changes["check_battery_flag"] = False
        for lo, hi in self.wide_log:
            if version_at_least(firmware, lo) and (hi is None or not version_at_least(firmware, hi)):
                changes["log_opcode"] = OP_SYNC_LOG_WIDE
                break
        return replace(t, **changes)


PGK728WRHK = Capabilities(
    lock_type=105,
    model="PGK728WRHK",
    provenance=Provenance.VERIFIED,
    supports_aes=True,
    supports_82_cmd=True,
    supports_timestamp=True,
    lithium_battery=True,
    battery_curve=None,
    aes_encrypt_f0=True,
    wide_slot_field=True,
    supports_500_group_password=False,
    supports_148_cmd=True,
    check_battery_flag=True,
    supports_homekit=True,
    )
"""The only model anyone here can test.

`supports_timestamp` is true via `isSupport82Cmd() && !isPGI301()`, **not**
via `isHost() && isVision()` -- 105 is not in the `isVision()` list, despite
what `status-block-and-ack-field-maps.md` says. Same answer, different
dependency, and the difference matters the moment this table grows.

Because the timestamp branch applies, v1 needs no nonce at all: 0x1E has no
nonce field, and the motor commands take the timestamp.
"""


class BootstrapOnly(Exception):
    """Something asked the bootstrap row for a model-specific answer."""


@dataclass(frozen=True)
class _BootstrapCapabilities(Capabilities):
    """The framing facts every row shares -- for the **first status read only**.

    There is a chicken and egg here: the lock type arrives in byte 18 of a
    status reply, and a status reply has to be asked for before it can be
    read. This row is the smallest honest answer to that, and it is not a
    default -- `capabilities_for` still refuses an unknown type.

    It is safe for exactly one command because **0x1E is model-independent in
    every respect that reaches the wire**: `encrypt_type()` returns 5 for it on
    every row in the table, and `build_status` consults nothing else.

    Two fields do affect the *reply* parse, and neither can change the answer
    this read exists to get:

    * `aes_encrypt_f0` is the padding convention. Wrong in either direction it
      strips or leaves one byte at the **tail**, and every field the first
      read needs -- lock type at byte 18, firmware at bytes 0-3 -- sits far
      below it.
    * `reply_code_len()` is 2 here, which is correct for 0x1E on every model:
      only 0x22 widens, and only on 500-group-password models.

    The motor is the exact opposite -- which opcode moves the bolt is the
    model-specific fact -- so `motor_opcode()` refuses rather than guessing.
    """

    def motor_opcode(self) -> int:
        raise BootstrapOnly(
            "the bootstrap capabilities may only build a status read; the "
            "lock model is unknown until byte 18 of the reply has been parsed"
        )


BOOTSTRAP = _BootstrapCapabilities(
    lock_type=-1,
    model="<unidentified>",
    provenance=Provenance.DERIVED,
    supports_aes=True,
    supports_82_cmd=False,
    supports_timestamp=False,
    lithium_battery=False,
    # Never used: the first read is only for byte 18, and the status parser
    # takes the battery branch from the lock type, not from this row.
    battery_curve=BatteryCurve.PGK,
    aes_encrypt_f0=True,
    wide_slot_field=False,
    supports_500_group_password=False,
    supports_148_cmd=False,
    # None, so `build()` refuses a log frame from this row as it refuses a
    # motor frame: the bootstrap row can build a status read and nothing else.
    log_opcode=None,
)
"""Use once, to ask an unidentified lock what it is. Never for anything else.

`lock_type=-1` is deliberately not a real type, so a row that leaked into a
comparison or a log is obvious rather than plausible.
"""


# 105's row on AA cells: the four rows below are the same as 105 but for the
# battery. For each of them both apps agree the type differs from 105 on no
# predicate that reaches the connect, 0x52, 0x1E, 0x94 or notification paths,
# with no firmware gate -- only on the battery inside 0x1E (`lithiumBattery`
# false, and the curve named here). Traced 2026-09-27, session 29. 124 and 127
# also differ in `isNeedReconnectBle`, which only makes the *app* resend a
# command after a timeout; GATTspeed never does.
#
# Each row is written out in full, never as a copy of 105's (owner, 2026-10-03,
# refactor sweep proto-2): a change made to 105 from a hardware finding must not
# reach a model nobody has tried.

PGK7SWHK = Capabilities(
    lock_type=103,
    model="PGK7SWHK",
    provenance=Provenance.DERIVED,
    supports_aes=True,
    supports_82_cmd=True,
    supports_timestamp=True,
    lithium_battery=False,
    battery_curve=BatteryCurve.PGK,
    aes_encrypt_f0=True,
    wide_slot_field=True,
    supports_500_group_password=False,
    supports_148_cmd=True,
    check_battery_flag=True,
    supports_homekit=True,
)
"""PIN Genie Pro Zeno Series (probable match). Never seen on a real lock."""

PGK728WHK = Capabilities(
    lock_type=104,
    model="PGK728WHK",
    provenance=Provenance.DERIVED,
    supports_aes=True,
    supports_82_cmd=True,
    supports_timestamp=True,
    lithium_battery=False,
    battery_curve=BatteryCurve.PGK,
    aes_encrypt_f0=True,
    wide_slot_field=True,
    supports_500_group_password=False,
    supports_148_cmd=True,
    check_battery_flag=True,
    supports_homekit=True,
)
"""Secure Pro Zeno Series. Never seen on a real lock."""

PGD728FG25 = Capabilities(
    lock_type=124,
    model="PGD728FG25",
    provenance=Provenance.DERIVED,
    supports_aes=True,
    supports_82_cmd=True,
    supports_timestamp=True,
    lithium_battery=False,
    battery_curve=BatteryCurve.PGK,
    aes_encrypt_f0=True,
    wide_slot_field=True,
    supports_500_group_password=False,
    supports_148_cmd=True,
    check_battery_flag=True,
    supports_homekit=False,
)
"""Secure Pro Deadbolt (2025), sold as PGD728WSNE1 / WMBE1. Never seen on a
real lock. No HomeKit, which changes only the app's reply clean-up."""

PGD628FG25 = Capabilities(
    lock_type=127,
    model="PGD628FG25",
    provenance=Provenance.DERIVED,
    supports_aes=True,
    supports_82_cmd=True,
    supports_timestamp=True,
    lithium_battery=False,
    battery_curve=BatteryCurve.S6,
    aes_encrypt_f0=True,
    wide_slot_field=True,
    supports_500_group_password=False,
    supports_148_cmd=True,
    check_battery_flag=True,
    supports_homekit=False,
)
"""Secure Pro Latch (2025), sold as PGD628WSNE1 / WMBE1. Never seen on a real
lock. The only 0x52 row on the s6 curve (`is6Model`).

`supports_homekit=False` is the owner's ruling of 2026-10-13: this product has
no HomeKit. The app's `isSupportHomeKit` list includes 127 anyway, but that
predicate says how the app talks to the lock (it trims the receive buffer), not
that the product has HomeKit; the generated table keeps the app's value and the
test corrects it from an explicit owner-corrections table."""

# 132 PGD7AWG25 and 133 PGD7YWG25 were served from 2026-09-27 and withdrawn the
# same day (owner): no product is confirmed for either, the Touch family on sale
# takes the older 0x22 command, and both are grouped with it. The apps give them
# 0x52; they return when a real lock says so.


# ── The Secure Plus family: the older 0x22 command ─────────────────────────


# The Secure Plus, Touch, Vision Elite and Model 7S / 6S rows: the older `0x22`
# command with the status nonce, each written out in full (owner, 2026-10-03,
# refactor sweep proto-2: no row is built by a helper).
#
# Traced through both apps 2026-09-27 (`research/older-0x22-command.md`).
# Every one of these: AES status `0x1E` with the same layout as 105 up to
# the battery bytes; motor `0x22` with a **1-byte** slot and the 8-byte
# nonce from the last status reply as its trailer, encrypt type 5; the
# same 4-byte motor ack; the one-shot `0x04` log with 10-byte records
# (`0x78`, 11-byte, where `isSupportLog120`); `isSupportAccessUser` false,
# `isSupportHomeKit` false, `isNeedReconnectBle` false, `isVision` false
# (true on Vision Elite, which carries the time in place of the nonce).
# **The frame these rows build is the one the `dev/lockly` fork sends
# through a hub, which a Secure Plus Latch PGD628FN accepted on hardware
# (unlock, firmware 4.03.15).** Only the source byte differs: the fork
# sends `01` (hub), we send `00` (direct Bluetooth), which is what the app
# itself sends over its own Bluetooth link.
#
# **The Secure Plus family is `VERIFIED` (owner, 2026-12-07):** deadbolts 1, 2,
# 22, 34, 46, 72, 86, 92 and latches 4, 6, 18, 21, 31, 85, the types the Secure
# family sweep (rework #42, Step B) put on one command. The hardware behind it
# is two models: type 22 (`PGD728FN`) driven over a direct link in this house
# since 2026-11-19, firmware 1.05.13, with a Secure Link Wi-Fi hub paired, and
# type 21 (`PGD628FN`) unlocked through a hub by the fork, firmware 4.03.15. The
# other twelve share their frame and are labelled by the owner's decision, not
# by a run of their own. `PGD728FC` (19) is skipped and stays refused. The
# Touch, Model 7S / 6S and Vision Elite rows below are still `DERIVED`.
#
# These are hub locks: a Secure Link hub reaches them over Bluetooth too,
# and a held GATT link takes the lock away from it. Our link is let go after
# its idle window (connection policy § 1), so the hub reaches the lock between
# our commands.

# Deadbolts: `is7Model`, the s7 curve fed the start voltage. Types 2, 22, 86, 92,
# and (2026-11) 1, 34, 46, 72.
PGD728F = FirmwareRules(
    Capabilities(
        lock_type=2,
        model="PGD728F",
        provenance=Provenance.VERIFIED,
        supports_aes=True,
        supports_82_cmd=False,
        supports_timestamp=False,
        lithium_battery=False,
        battery_curve=BatteryCurve.S7,
        aes_encrypt_f0=True,
        wide_slot_field=False,
        supports_500_group_password=False,
        supports_148_cmd=False,
        log_opcode=OP_SYNC_LOG,
        vision=False,
        check_battery_flag=True,
    ),
    motor_from="1.01.51",
    f0_from="1.01.71",
    check_battery_from="1.01.49",
)
"""Secure Plus Deadbolt. `0x22` from 1.01.51 (`support_V1_01_51`; AES itself
from 1.00.80), `0xF0` padding from 1.01.71 (`support728F_V1_01_71`)."""

PGD728FN = FirmwareRules(
    Capabilities(
        lock_type=22,
        model="PGD728FN",
        provenance=Provenance.VERIFIED,
        supports_aes=True,
        supports_82_cmd=False,
        supports_timestamp=False,
        lithium_battery=False,
        battery_curve=BatteryCurve.S7,
        aes_encrypt_f0=True,
        wide_slot_field=False,
        supports_500_group_password=False,
        supports_148_cmd=False,
        log_opcode=OP_SYNC_LOG,
        vision=False,
        check_battery_flag=True,
    ),
    motor_from="1.01.51",
    check_battery_from="1.01.49",
)
"""Secure Plus Deadbolt, the current edition. `0x22` from 1.01.51
(`support728FN_V1_01_51`); `0xF0` from 1.00.80, so always where served. The
fork's MQTT commands were verified on this model behind a PGH260 hub."""

PGD728FNC = FirmwareRules(
    Capabilities(
        lock_type=86,
        model="PGD728FNC",
        provenance=Provenance.VERIFIED,
        supports_aes=True,
        supports_82_cmd=False,
        supports_timestamp=False,
        lithium_battery=False,
        battery_curve=BatteryCurve.S7,
        aes_encrypt_f0=True,
        wide_slot_field=False,
        supports_500_group_password=False,
        supports_148_cmd=False,
        log_opcode=OP_SYNC_LOG,
        vision=False,
        check_battery_flag=True,
    ),
)
"""Secure Plus Deadbolt with Card Access, current edition. No gates."""

PGD728FNG3 = FirmwareRules(
    Capabilities(
        lock_type=92,
        model="PGD728FNG3",
        provenance=Provenance.VERIFIED,
        supports_aes=True,
        supports_82_cmd=False,
        supports_timestamp=False,
        lithium_battery=False,
        battery_curve=BatteryCurve.S7,
        aes_encrypt_f0=True,
        wide_slot_field=False,
        supports_500_group_password=False,
        supports_148_cmd=False,
        log_opcode=OP_SYNC_LOG,
        vision=False,
        check_battery_flag=True,
    ),
)
"""Secure Plus Deadbolt, G3 edition. No gates."""

PGD728 = FirmwareRules(
    Capabilities(
        lock_type=1,
        model="PGD728",
        provenance=Provenance.VERIFIED,
        supports_aes=True,
        supports_82_cmd=False,
        supports_timestamp=False,
        lithium_battery=False,
        battery_curve=BatteryCurve.S7,
        aes_encrypt_f0=True,
        wide_slot_field=False,
        supports_500_group_password=False,
        supports_148_cmd=False,
        log_opcode=OP_SYNC_LOG,
        vision=False,
        check_battery_flag=True,
    ),
    motor_from="1.09.38",
    f0_from="1.09.45",
    check_battery_from="1.09.35",
)
"""Secure Plus Deadbolt, first edition. `0x22` from 1.09.38 (`support728_V1_09_38`;
AES from 1.09.01), `0xF0` padding from 1.09.45, the check-battery bit from
1.09.35; the same gates as Model 7S. Advertises `LOCKLY1B…`."""

PGD728N = FirmwareRules(
    Capabilities(
        lock_type=34,
        model="PGD728N",
        provenance=Provenance.VERIFIED,
        supports_aes=True,
        supports_82_cmd=False,
        supports_timestamp=False,
        lithium_battery=False,
        battery_curve=BatteryCurve.S7,
        aes_encrypt_f0=True,
        wide_slot_field=False,
        supports_500_group_password=False,
        supports_148_cmd=False,
        log_opcode=OP_SYNC_LOG,
        vision=False,
        check_battery_flag=True,
    ),
    motor_from="1.09.38",
    f0_from="1.09.45",
    check_battery_from="1.09.35",
)
"""Secure Plus Deadbolt, the N edition. `0x22` from 1.09.38, `0xF0` padding from
1.09.45, the check-battery bit from 1.09.35; the same gates as Model 7S.
Advertises `LOCKLY4B…`."""

PGD728FNP = FirmwareRules(
    Capabilities(
        lock_type=46,
        model="PGD728FNP",
        provenance=Provenance.VERIFIED,
        supports_aes=True,
        supports_82_cmd=False,
        supports_timestamp=False,
        lithium_battery=False,
        battery_curve=BatteryCurve.S7,
        aes_encrypt_f0=True,
        wide_slot_field=False,
        supports_500_group_password=False,
        supports_148_cmd=False,
        log_opcode=OP_SYNC_LOG,
        vision=False,
        check_battery_flag=True,
    ),
    motor_from="1.01.51",
    check_battery_from="1.01.49",
)
"""Secure Plus Deadbolt, the FNP edition. `0x22` from 1.01.51 (AES from 1.00.80);
`0xF0` from 1.00.80, so always where served; the check-battery bit from
1.01.49; the same gates as type 22. Advertises `LOCKLYFB…`."""

PGD728FNPU = FirmwareRules(
    Capabilities(
        lock_type=72,
        model="PGD728FNPU",
        provenance=Provenance.VERIFIED,
        supports_aes=True,
        supports_82_cmd=False,
        supports_timestamp=False,
        lithium_battery=False,
        battery_curve=BatteryCurve.S7,
        aes_encrypt_f0=True,
        wide_slot_field=False,
        supports_500_group_password=False,
        supports_148_cmd=False,
        log_opcode=OP_SYNC_LOG,
        vision=False,
        check_battery_flag=True,
    ),
    motor_from="1.00.01",
)
"""Secure Plus Deadbolt, the FNPU edition. `0x22` from 1.00.01; AES and `0xF0`
from 1.00.01, so always where served. The two Lockly apps disagree on its
battery table: Lockly 3.3.4 reads it with the 798 table (`isSupportEB`),
Lockly Home with the 7-series table. This row follows Lockly Home (the
owner's rule of 2026-11-19), so `S7`. Advertises `LOCKLYLB…`."""

# Latches: `is6Model`, the s6 curve fed the wake-up voltage. Types 4, 21, 31, 85,
# and (2026-11) 6, 18.
PGD628F = FirmwareRules(
    Capabilities(
        lock_type=4,
        model="PGD628F",
        provenance=Provenance.VERIFIED,
        supports_aes=True,
        supports_82_cmd=False,
        supports_timestamp=False,
        lithium_battery=False,
        battery_curve=BatteryCurve.S6,
        aes_encrypt_f0=True,
        wide_slot_field=False,
        supports_500_group_password=False,
        supports_148_cmd=False,
        log_opcode=OP_SYNC_LOG,
        vision=False,
        check_battery_flag=False,
    ),
    motor_from="4.03.01",
    motor_until="8.00.00",
)
"""Secure Plus Latch. `0x22` at 4.03.01 up to but not including 8.00.00
(`support_V4_03_01 && !support_V8_00_00`, as the app reads it); `0xF0` from
1.02.17, so always where served."""

PGD628FN = FirmwareRules(
    Capabilities(
        lock_type=21,
        model="PGD628FN",
        provenance=Provenance.VERIFIED,
        supports_aes=True,
        supports_82_cmd=False,
        supports_timestamp=False,
        lithium_battery=False,
        battery_curve=BatteryCurve.S6,
        aes_encrypt_f0=True,
        wide_slot_field=False,
        supports_500_group_password=False,
        supports_148_cmd=False,
        log_opcode=OP_SYNC_LOG,
        vision=False,
        check_battery_flag=False,
    ),
    motor_from="0.00.14",
    wide_log=(("4.03.10", "8.00.00"),),
)
"""Secure Plus Latch, the current edition. `0x22` from 0.00.14
(`support_V0_00_14`); `0xF0` always; the log is `0x78` with 11-byte records
at 4.03.10 up to 8.00.00 (`DeviceVersionManager.c0`), `0x04` otherwise. The
fork's unlock was verified on this model at 4.03.15 behind a PGH220 hub."""

PGD628FC = FirmwareRules(
    Capabilities(
        lock_type=31,
        model="PGD628FC",
        provenance=Provenance.VERIFIED,
        supports_aes=True,
        supports_82_cmd=False,
        supports_timestamp=False,
        lithium_battery=False,
        battery_curve=BatteryCurve.S6,
        aes_encrypt_f0=True,
        wide_slot_field=False,
        supports_500_group_password=False,
        supports_148_cmd=False,
        log_opcode=OP_SYNC_LOG,
        vision=False,
        check_battery_flag=False,
    ),
    motor_from="0.00.21",
)
"""Secure Plus Latch with Card Access. The app takes `0x22` from 0.00.20, but
0.00.20 itself is sent unencrypted (AES from 0.00.21, `support628FC_V0_00_21`),
so the served range starts at 0.00.21; `0xF0` from the same version."""

PGD628FNC = FirmwareRules(
    Capabilities(
        lock_type=85,
        model="PGD628FNC",
        provenance=Provenance.VERIFIED,
        supports_aes=True,
        supports_82_cmd=False,
        supports_timestamp=False,
        lithium_battery=False,
        battery_curve=BatteryCurve.S6,
        aes_encrypt_f0=True,
        wide_slot_field=False,
        supports_500_group_password=False,
        supports_148_cmd=False,
        log_opcode=OP_SYNC_LOG,
        vision=False,
        check_battery_flag=False,
    ),
)
"""Secure Plus Latch with Card Access, current edition. No gates."""

PGD628 = FirmwareRules(
    Capabilities(
        lock_type=6,
        model="PGD628",
        provenance=Provenance.VERIFIED,
        supports_aes=True,
        supports_82_cmd=False,
        supports_timestamp=False,
        lithium_battery=False,
        battery_curve=BatteryCurve.S6,
        aes_encrypt_f0=True,
        wide_slot_field=False,
        supports_500_group_password=False,
        supports_148_cmd=False,
        log_opcode=OP_SYNC_LOG,
        vision=False,
        check_battery_flag=False,
    ),
    motor_from="1.00.92",
    f0_from="1.00.96",
)
"""Secure Plus Latch, first edition. `0x22` from 1.00.92 (`support628_V1_00_92`;
AES from 1.00.60), `0xF0` padding from 1.00.96. The log is `0x04` on every
firmware: the apps give this type no `isSupportLog120` window, unlike Model
6S. Advertises `LOCKLY1A…`."""

PGD628A = FirmwareRules(
    Capabilities(
        lock_type=18,
        model="PGD628A",
        provenance=Provenance.VERIFIED,
        supports_aes=True,
        supports_82_cmd=False,
        supports_timestamp=False,
        lithium_battery=False,
        battery_curve=BatteryCurve.S6,
        aes_encrypt_f0=True,
        wide_slot_field=False,
        supports_500_group_password=False,
        supports_148_cmd=False,
        log_opcode=OP_SYNC_LOG,
        vision=False,
        check_battery_flag=False,
    ),
    motor_from="1.00.92",
)
"""Secure Plus Latch, the A edition. `0x22` from 1.00.92 (AES from 1.00.60),
`0xF0` padding on every firmware. The log is `0x04` on every firmware.
Advertises `LOCKLY9A…`."""


# The Touch family (owner, 2026-09-27): the same row shape, no gates on any of
# them, the 7Y battery curve (`isNoScreen`). 89's `isPairsSensor` changes only
# how the app reads the door bits of the motor ack, which set nothing here.
PGD7Y = FirmwareRules(
    Capabilities(
        lock_type=55,
        model="PGD7Y",
        provenance=Provenance.DERIVED,
        supports_aes=True,
        supports_82_cmd=False,
        supports_timestamp=False,
        lithium_battery=False,
        battery_curve=BatteryCurve.Y7,
        aes_encrypt_f0=True,
        wide_slot_field=False,
        supports_500_group_password=False,
        supports_148_cmd=False,
        log_opcode=OP_SYNC_LOG,
        vision=False,
        check_battery_flag=True,
    ),
)
"""Flex Touch. Bluetooth only. Advertises `LOCKLYHB…`."""

PGD7A = FirmwareRules(
    Capabilities(
        lock_type=58,
        model="PGD7A",
        provenance=Provenance.DERIVED,
        supports_aes=True,
        supports_82_cmd=False,
        supports_timestamp=False,
        lithium_battery=False,
        battery_curve=BatteryCurve.Y7,
        aes_encrypt_f0=True,
        wide_slot_field=False,
        supports_500_group_password=False,
        supports_148_cmd=False,
        log_opcode=OP_SYNC_LOG,
        vision=False,
        check_battery_flag=True,
    ),
)
"""Access Touch, and the Flex Touch Pro Retrofit (`PGD7AW`), which is this
lock sold with a Secure Link hub in the box (owner). Advertises `LOCKLYJB…`."""

PGD7YW = FirmwareRules(
    Capabilities(
        lock_type=89,
        model="PGD7YW",
        provenance=Provenance.DERIVED,
        supports_aes=True,
        supports_82_cmd=False,
        supports_timestamp=False,
        lithium_battery=False,
        battery_curve=BatteryCurve.Y7,
        aes_encrypt_f0=True,
        wide_slot_field=False,
        supports_500_group_password=False,
        supports_148_cmd=False,
        log_opcode=OP_SYNC_LOG,
        vision=False,
        check_battery_flag=True,
    ),
)
"""Access Touch Pro; Lockly Home calls the same type `PGD7YFNB`. Takes the
Secure Link hub. Advertises `LOCKLYTB…`."""


# The Vision camera locks (owner, 2026-09-27: "we don't need to touch their
# Wi-Fi route at all; go straight to their Bluetooth"). Their hub reaches the
# lock over its own radio (RF), not Bluetooth, and carries the same frames; we
# take the Bluetooth path alone. The owner: the hub's RF and our Bluetooth do
# not hold each other -- only a Secure Link hub contends with us, because it
# too is a Bluetooth central.
PGD798NV = FirmwareRules(
    Capabilities(
        lock_type=80,
        model="PGD798NV",
        provenance=Provenance.DERIVED,
        supports_aes=True,
        supports_82_cmd=False,
        # A Vision (camera) lock's 0x22 carries the time, every other one the
        # nonce (`isSupportTimestamp = (isHost && isVision) || ...`).
        supports_timestamp=True,
        lithium_battery=True,
        battery_curve=None,
        aes_encrypt_f0=True,
        wide_slot_field=False,
        supports_500_group_password=False,
        supports_148_cmd=False,
        log_opcode=OP_SYNC_LOG,
        vision=True,
        check_battery_flag=False,
    ),
)
"""Vision Elite. The Vision form of `0x22`: the time in the trailer and
encrypt type 11, a 1-byte slot; lithium, `0x04` log, no gates in either app.
The daily-report `0x34` the app also uses on it stays out of ALLOW. No Apple
Home. Advertises `LOCKLYPB…`."""

PGK798HK = Capabilities(
    lock_type=117,
    model="PGK798HK",
    provenance=Provenance.DERIVED,
    supports_aes=True,
    supports_82_cmd=True,
    supports_timestamp=True,
    lithium_battery=True,
    battery_curve=None,
    aes_encrypt_f0=True,
    wide_slot_field=True,
    supports_500_group_password=False,
    supports_148_cmd=True,
    check_battery_flag=False,
    supports_homekit=True,
    vision=True,
)
"""Vision Zeno Series. Written out in full like the AA rows (proto-2). As
105's row -- `0x52`, `0x94`, lithium, the timestamp --
with `isVision` and `isSupportEB` true, which change only the app's screen,
and without `isSupportEleActive`, so the check-battery bit is ignored. Apple Home over Bluetooth competes for its one link, as on 105.
Advertises `PGK…`."""


# Model 7S and Model 6S (owner, 2026-09-27): the 728 / 628 lines' "S" editions,
# gated like the Secure Plus rows.
PGD7S = FirmwareRules(
    Capabilities(
        lock_type=39,
        model="PGD7S",
        provenance=Provenance.DERIVED,
        supports_aes=True,
        supports_82_cmd=False,
        supports_timestamp=False,
        lithium_battery=False,
        battery_curve=BatteryCurve.S7,
        aes_encrypt_f0=True,
        wide_slot_field=False,
        supports_500_group_password=False,
        supports_148_cmd=False,
        log_opcode=OP_SYNC_LOG,
        vision=False,
        check_battery_flag=True,
    ),
    motor_from="1.09.38",
    f0_from="1.09.45",
    check_battery_from="1.09.35",
)
"""Model 7S, deadbolt. `0x22` from 1.09.38 (`support728_V1_09_38`; AES from
1.09.01), `0xF0` padding from 1.09.45. Advertises `LOCKLYDB…`."""

PGD6S = FirmwareRules(
    Capabilities(
        lock_type=40,
        model="PGD6S",
        provenance=Provenance.DERIVED,
        supports_aes=True,
        supports_82_cmd=False,
        supports_timestamp=False,
        lithium_battery=False,
        battery_curve=BatteryCurve.S6,
        aes_encrypt_f0=True,
        wide_slot_field=False,
        supports_500_group_password=False,
        supports_148_cmd=False,
        log_opcode=OP_SYNC_LOG,
        vision=False,
        check_battery_flag=False,
    ),
    motor_from="1.00.92",
    f0_from="1.00.96",
    wide_log=(("3.03.01", "4.00.00"), ("4.00.05", None)),
)
"""Model 6S, latch. `0x22` from 1.00.92 (`support628_V1_00_92`; AES from
1.00.60), `0xF0` from 1.00.96; the log is `0x78` at 3.03.01 up to 4.00.00 and
again from 4.00.05 (`isSupportLog120`), `0x04` otherwise. Advertises
`LOCKLYCA…`."""


NOT_SERVED: dict[int, tuple[str, str]] = {
    15: ("PGD628FS", "it operates its motor with 0x07, which GATTspeed does not build"),
    16: ("PGD728FS", "it operates its motor with 0x07, which GATTspeed does not build"),
    41: ("PGD728FA01", "it operates its motor with 0x07, which GATTspeed does not build"),
    42: ("PGD628FA01", "it operates its motor with 0x07, which GATTspeed does not build"),
    19: ("PGD728FC", "the app gives it no Bluetooth series code, so it cannot be discovered"),
    129: ("PGD728FN21", "its motor frame has its own layout and a 3-byte reply code"),
    108: ("PGD728FN25", "no product is confirmed for this type"),
    125: ("PGD728FNG25", "no product is confirmed for this type"),
    132: ("PGD7AWG25", "no product is confirmed for this type"),
    133: ("PGD7YWG25", "no product is confirmed for this type"),
}
"""Types that were looked at and deliberately left out, with the reason a
person sees. Documentation for the refusal message; `capabilities_for`
refuses these exactly as it refuses a type it has never heard of."""


_TABLE: dict[int, Capabilities | FirmwareRules] = {
    (row.template if isinstance(row, FirmwareRules) else row).lock_type: row
    for row in (PGK728WRHK, PGK7SWHK, PGK728WHK, PGD728FG25, PGD628FG25,
                PGD728F, PGD728FN, PGD728FNC, PGD728FNG3,
                PGD728, PGD728N, PGD728FNP, PGD728FNPU,
                PGD628F, PGD628FN, PGD628FC, PGD628FNC,
                PGD628, PGD628A,
                PGD7Y, PGD7A, PGD7YW, PGD7S, PGD6S,
                PGD798NV, PGK798HK)
}


def _template(row: Capabilities | FirmwareRules) -> Capabilities:
    return row.template if isinstance(row, FirmwareRules) else row


# This table is known to be incomplete: it covers twenty-six models out of a space
# of dozens, one verified. A row is added only when both apps' predicates have
# been evaluated for that lock type and traced through every path GATTspeed
# uses; the `DERIVED` rows say so on themselves. Every other type is refused by
# `capabilities_for` rather than guessed.


def capabilities_for(lock_type: int, firmware: str | None = None) -> Capabilities:
    """Look up a model, or refuse. Never returns a default.

    `firmware` is the main-board version from the status reply. A model
    whose row depends on it is resolved against it, and refused below the
    version the app itself requires; a model with no such dependency ignores
    it.
    """
    try:
        row = _TABLE[lock_type]
    except KeyError:
        raise UnknownLockType(lock_type, firmware=firmware) from None
    if isinstance(row, FirmwareRules):
        return row.resolve(firmware)
    return row


def known_capabilities(lock_type: int) -> Capabilities | None:
    """The row for a type, or None -- for readers that must not refuse, such as
    the status parser working out which battery field to read. For a
    firmware-dependent model this is the template: right for the battery,
    not resolved for anything that depends on the version."""
    row = _TABLE.get(lock_type)
    return None if row is None else _template(row)


def firmware_rules(lock_type: int) -> FirmwareRules | None:
    """The firmware rules for a type, or None when its row has none."""
    row = _TABLE.get(lock_type)
    return row if isinstance(row, FirmwareRules) else None


def supported_lock_types() -> tuple[int, ...]:
    return tuple(sorted(_TABLE))
