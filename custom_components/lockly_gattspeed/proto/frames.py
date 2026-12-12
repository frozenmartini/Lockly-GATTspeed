"""Request frame construction, and the opcode allow-list.

**The allow-list is the only safety gate in this integration.** The transport
carries opaque encrypted bytes and can enforce nothing; the lock will happily
factory-reset itself if asked. `0x0F` (delete lock), `0x10` (factory reset)
and `0x1D` (reset BLE module) sit numerically adjacent to `0x11`, `0x12` and
`0x1E`, so an off-by-one in an opcode table is a factory reset on a front
door. Allow-list, never deny-list.

Frame layout, verified against `Cmd.addBleData`:

    [0..3]    A1 B2 C3 D4
    [4..5]    total frame length, LE16 -- counts the WHOLE frame
    [6..6+N)  AES-128-ECB ciphertext (the opcode lives inside it)
    [6+N]     metadata = (pad_bytes << 4) | encrypt_type
    [7+N]     CRC-8 over every preceding byte

**Outbound padding is bare zeros and carries no marker.** The pad length
travels out-of-band in the metadata byte's high nibble. Inbound padding is the
opposite -- self-describing via `0x0N`/`0xF0`, with no metadata byte on the
reply at all. That asymmetry is the easiest thing in this protocol to get
wrong, so the two directions live in different modules on purpose.
"""

from __future__ import annotations

from .errors import ProtoError

import time
from dataclasses import dataclass

from .caps import (
    ONE_SHOT_LOG_OPCODES,
    OP_ACCESS_LOG_PAGED,
    OP_MOTOR,
    OP_MOTOR_LEGACY,
    OP_SYNC_LOG,
    OP_SYNC_LOG_WIDE,
    Capabilities,
)
from .crypto import (
    BLOCK,
    MAGIC,
    aes_ecb_encrypt,
    crc8,
    derive_key,
    encrypt_master_code,
)

HEADER_LEN = 6
TRAILER_LEN = 2  # metadata byte + CRC

# OP_MOTOR, OP_MOTOR_LEGACY, OP_SYNC_LOG and OP_SYNC_LOG_WIDE come from caps,
# which the capability table needs them in; they stay frames attributes.
OP_STATUS = 0x1E
OP_ACCESS_LOG = OP_ACCESS_LOG_PAGED
OP_PUSH_SETTINGS = 0xA3
OP_POWER_SAVING = 0x9B

ALLOW: frozenset[int] = frozenset(
    {OP_STATUS, OP_MOTOR_LEGACY, OP_MOTOR, OP_ACCESS_LOG, OP_SYNC_LOG,
     OP_SYNC_LOG_WIDE, OP_PUSH_SETTINGS, OP_POWER_SAVING}
)
"""Every opcode this integration may ever put on the wire.

Eight. v1 was lock/unlock, status and battery; `0x94` was added for the
access log, which is a **read** -- it moves nothing and writes no lock
state. `0x04` and `0x78` are the same read on the older-command models
(2026-09-27, the Secure Plus family): the one-shot `SyncUnlockRecordCmd`,
which the app sends to every model without the paged log; `0x78` is its
form with 11-byte records on `isSupportLog120` firmware. `0x7C` is
deliberately still out: the app sends it only to `isSupportAccessUser`
models, none of which is served, its record layout differs from `0x94` in
the middle four bytes only, and a 0x7C page parsed as 0x94 (or the reverse)
produces plausible records with a wrong `pwdId` and no error anywhere.
`0x34` stays out because the research's own verdict is not to send it to a
front door.

**`0x1A` is out (rework #81, 2026-12-06).** The diagnostics read was admitted
as a pure read, and nothing ever sent it: no builder or decoder of it remains.

**`0x33` is out (rework #65, 2026-12-04).** It was admitted in its read form
only (`SetTimeZoneCmd` action `2`) from 2026-09-21, to learn the offset the
lock's stamps were in. Our own `0x1E` sets the lock's clock to Home
Assistant's local time, so the stamps are read in Home Assistant's zone and
the lock's offset is never asked.

**`0xA3` is the first write opcode here, admitted as a read and, since rework #39
(2026-11-22), as one narrow write.** `UserPushSettings163Cmd` carries a mode
byte: `0` writes one user's notification switches into the lock, `1` asks
what they are. The query hardcodes `1`. The set (`build_push_settings_set`)
is reached only by passing `set_bytes` to `build(0xA3, ...)`; it writes the
host's own switches (user 0, admin 0), refuses any byte that clears a bit the
app always writes as 1, and is sent only when the user taps *Turn them on for
me* on the repair notice. Admitted 2026-10-15 as a read on the owner's
instruction ("You can read the lock notification flags"): the app's
Notification page stores its switches in the lock, and with them off the
cloud's pushes stopped. The set was the owner's decision of 2026-11-22: the
integration offers to turn the switches on, and never turns one off.

**`0x9B` is the second: a read, and one write that can only set normal.**
`EnergySavingModeCmd` carries a flag byte (`1` set, `2` query) and a mode byte
(`0` normal, `1` scheduled, `2` Power Saver, `3` Max Power Saver). Exactly two
frames can be built (`POWER_SAVING_FRAMES`): the query, as the app sends it,
and the set to normal. Power Saver, Max Power Saver and a schedule cannot be
built. Admitted 2026-12-01 on the owner's word ("Remove 0x9b command from the
ban command to be sent", then "Build" on the repair plan): in Power Saver the
lock's Wi-Fi sleeps and in Max it is off, so its cloud notifications can stop;
the notifications notice names it and its fix sets normal. Both frames were
checked on a PGK728WRHK before they were admitted.
"""

NEVER_SEND: dict[int, str] = {
    # -- destructive: irreversible, or bricks the lock --------------------
    0x08: "OTA version check -- the entry point to the OTA flow",
    0x0E: "OTA firmware image chunk",
    0x0F: "delete/unpair the lock",
    0x10: "factory reset and restart",
    0x1D: "reset the BLE module -- drops the link this integration holds",
    0x30: "dual-MCU OTA firmware chunk",
    0x3F: "firmware upgrade of the light module",
    0x6B: "select which MCU the next OTA targets -- arms the OTA path",
    # -- changes the master code: invalidates the derived AES key ---------
    0x01: "change master code (sub-command 01 or 04)",
    # -- deletes credentials: irreversible loss of user data --------------
    0x02: "delete a guest PIN (legacy form, sub-command 03)",
    0x16: "delete an enrolled fingerprint or card",
    0x37: "unpair a paired light",
    0x3E: "delete an enrolled credential (new form)",
    0x4D: "delete a credential by user number",
    0x80: "bulk-delete every RF credential",
    0x83: "replace the sub-administrator",
    0xA6: "delete a guest PIN (166 form)",
    # -- leaves the door open, or disables verification -------------------
    0x43: "welcome mode -- a scheduled unlocked window",
    0x46: "always-open mode",
    0x4F: "how many factors an unlock requires -- silent security downgrade",
    0x8B: "welcome mode (newer form)",
    0x8E: "multi-user / two-factor unlock policy",
    0x8F: "duress-code behaviour",
    # -- refused on other grounds -----------------------------------------
    0x39: "reads enrolled fingerprint templates off the lock in the clear",
    0x3A: "uploads a fingerprint template to the lock",
    0x49: "declares the mechanical lock type -- plausibly mis-drives the motor",
    0x98: "writes the household Wi-Fi SSID and passphrase into the lock",
}
"""Documentation and a test target, not a filter.

`build()` gates on `ALLOW`, so this dict changes nothing at runtime. It exists
so the test suite can assert that every one of these raises, and so the reason
each is dangerous is written down next to it.

**It is the full set from the research, not a sample.** Until 2026-09-20 this
dict held eight rows while `ble-opcode-table-reharvest.md` section 6 documented
every row below -- harmless while `ALLOW` was three read/motor opcodes, and
exactly the kind of gap that stops being harmless the first time somebody
widens the gate. Section 6 is the source; keep them in step, and prefer adding
a row here over trimming one.

**`0x10` is the row that matters, and it is easy to look past.** The project's
prose never-send list leads with `AT+SRESTART`, which is the loud name and the
wrong thing to guard: `windows` swept the whole APK on 2026-09-20 and found
that its sender, `ReStartCmd`, is **dead in this build**, that no literal
`AT+SRESTART` exists anywhere (it is concatenated at runtime from
`MessageManage.java:236` `AT = "AT+"`), and that a fifth verb `AT+SN` exists
with no caller. There is no `AT+` string in any of the 62 native libraries.

The command that actually factory-resets this lock is a framed binary opcode:
`0x10`, `ResetLockAndReStartCmd`, AES-encrypted with the master code, two real
callers. It is on this list and outside `ALLOW`, so it is unsendable twice
over -- but a reader should not come away thinking the AT verb was the danger.

`AT+SRESTART` is still absent from this dict because it is a raw ASCII string
rather than a framed command and cannot be expressed here at all. That remains
true and is now beside the point.

**`0x9B` (energy saving mode) is off this list by the owner's word of
2026-12-01**, to read and set the lock's Wi-Fi power saving mode. It is in
`ALLOW` with a builder that makes only the query and the set to normal.
"""

# Payload field constants.
TRANSPORT_DIRECT_BLE = 0x00
TRANSPORT_HUB = 0x01

ROLE_HOST = 0x02

ACTION_UNLOCK = 0x01
ACTION_LOCK = 0x02


class OpcodeNotAllowed(ProtoError):
    """Refused by the allow-list. Never downgrade this to a warning."""

    def __init__(self, opcode: int) -> None:
        why = NEVER_SEND.get(opcode)
        detail = f" -- this opcode is {why}" if why else ""
        super().__init__(
            f"opcode 0x{opcode:02X} is not in the allow-list{detail}. "
            "Allowed: " + ", ".join(f"0x{o:02X}" for o in sorted(ALLOW))
        )
        self.opcode = opcode


class FieldError(ProtoError, ValueError):
    """A payload field is missing or the wrong width.

    Raised loudly and on purpose. The application *silently skips* a null or
    empty field, which shortens the frame by that field's width and leaves
    every later field misaligned. The lock then answers with an opaque `F3` or
    `FA` that reads like a credential problem, and the real cause -- one
    absent field -- is invisible. Every field here is mandatory.
    """


@dataclass(frozen=True)
class Creds:
    """Credentials fetched once from the cloud at config-flow time.

    Cacheable indefinitely: there is no TTL, no freshness check and no token
    on the command path. The only invalidator is the master code changing on
    the lock, which surfaces as F3/FA/FF.

    `__repr__` is redacted, and a dataclass's `__str__` defers to `__repr__`,
    so neither a bare print nor an f-string can leak these.
    """

    master_code: str
    uuid: bytes
    house_code: str = ""

    def __repr__(self) -> str:
        return (
            f"Creds(master_code=<{len(self.master_code)} digits>, "
            f"uuid=<{len(self.uuid)} bytes>, "
            f"house_code=<{len(self.house_code)} chars>)"
        )

    def to_log(self) -> dict[str, object]:
        return {
            "master_code_digits": len(self.master_code),
            "uuid_len": len(self.uuid),
            "house_code_len": len(self.house_code),
        }


def _field(value: bytes, name: str, width: int | None = None) -> bytes:
    if not value:
        raise FieldError(
            f"field {name!r} is empty; the app would silently drop it and "
            "shorten the frame, which the lock reports as an opaque F3/FA"
        )
    if width is not None and len(value) != width:
        raise FieldError(f"field {name!r} must be {width} bytes, got {len(value)}")
    return value


def _digit_bytes(code: str, name: str) -> bytes:
    """One byte per decimal digit, as the access code is carried."""
    if not code.isdigit():
        raise FieldError(f"{name} must be decimal digits")
    return bytes(int(c) for c in code)


def pad_len(payload_len: int) -> int:
    """Zero bytes appended to reach a block boundary.

    `(16 - n % 16) % 16` -- the outer modulo matters: an already-aligned
    payload gets **no** padding at all, not a full dummy block.
    """
    return (BLOCK - payload_len % BLOCK) % BLOCK


def _seal(caps: Capabilities, creds: Creds, opcode: int,
          fields: list[tuple[str, bytes]]) -> bytes:
    """A builder's last step: `assemble` with this lock's key and the
    opcode's encrypt type."""
    return assemble(fields, derive_key(creds.master_code, creds.uuid),
                    caps.encrypt_type(opcode))


def _log_command(caps: Capabilities) -> str:
    """How a row reads its log, for a refusal's message."""
    return f"0x{caps.log_opcode:02X}" if caps.log_opcode is not None else "no command"


def assemble(fields: list[tuple[str, bytes]], key: bytes, encrypt_type: int) -> bytes:
    """Concatenate, pad, encrypt, frame, checksum."""
    # The allow-list gates the opcode the *caller asked for*. This checks the
    # opcode that is actually about to be encrypted, which is the one the lock
    # will act on. Without it the gate and the wire can disagree, and the gate
    # is the only safety mechanism this integration has.
    if not fields or fields[0][0] != "opcode" or len(fields[0][1]) != 1:
        raise FieldError("the first payload field must be a one-byte 'opcode'")
    emitted = fields[0][1][0]
    if emitted not in ALLOW:
        raise OpcodeNotAllowed(emitted)

    payload = b"".join(_field(v, n) for n, v in fields)
    pad = pad_len(len(payload))
    if not 0 <= pad <= 0x0F or not 0 <= encrypt_type <= 0x0F:
        # Both halves share one byte; either overflowing would silently
        # corrupt the other's nibble.
        raise FieldError(
            f"metadata byte would overflow: pad={pad}, encrypt_type={encrypt_type}"
        )

    ciphertext = aes_ecb_encrypt(key, payload + bytes(pad))
    total = len(ciphertext) + HEADER_LEN + TRAILER_LEN

    frame = bytearray(MAGIC)
    frame += total.to_bytes(2, "little")
    frame += ciphertext
    frame.append((pad << 4) | encrypt_type)
    frame.append(crc8(bytes(frame)))
    return bytes(frame)


def _preamble(creds: Creds, opcode: int) -> list[tuple[str, bytes]]:
    """Opcode, master-code length, obfuscated master code.

    `mcLen` counts **digits**, which is also the byte width of the field that
    follows it -- the lock uses it to find where the next field starts.
    """
    enc_mc = encrypt_master_code(creds.master_code, creds.uuid)
    fields = [("opcode", bytes((opcode,)))]
    fields += [
        ("mc_len", bytes((len(creds.master_code),))),
        ("enc_master_code", enc_mc),
    ]
    return fields


def build_status(caps: Capabilities, creds: Creds, when: time.struct_time | None = None,
                 hub: bool = False) -> bytes:
    """0x1E -- query lock status.

    Five fields, and **no nonce and no millisecond timestamp**: the only
    time-like field is a wall-clock date. The lock takes it as its clock, so the
    link always passes `when`: Home Assistant's local time (rework #65). The
    `time.localtime()` fallback is the process's zone, for the tools only.
    """
    if OP_STATUS not in ALLOW:  # pragma: no cover - structural guard
        raise OpcodeNotAllowed(OP_STATUS)
    t = when or time.localtime()
    # Plain binary, not BCD: decimal 25 travels as 0x19. The app converts
    # deliberately, so a BCD reading here would be off by a lot on most dates.
    stamp = bytes((t.tm_year % 100, t.tm_mon, t.tm_mday,
                   t.tm_hour, t.tm_min, t.tm_sec))
    fields = _preamble(creds, OP_STATUS)
    fields += [
        ("datetime", _field(stamp, "datetime", 6)),
        ("transport", bytes((TRANSPORT_HUB if hub else TRANSPORT_DIRECT_BLE,))),
    ]
    return _seal(caps, creds, OP_STATUS, fields)


HOST_USER_ID = 0
"""The slot field's value for a host, and the only value proven on hardware.

`isOwner()` is defined as `userId == 0 && adminId == 0`, and nothing in the
application ever assigns a host a non-zero user id. **Sending 1 instead makes
the lock compare the access code against a different credential and reject it
with `FF`** -- which reads as "wrong password" and sends you looking in the
wrong place entirely.
"""


def build_motor(caps: Capabilities, creds: Creds, *, lock: bool, access_code: str,
                user_id: int = HOST_USER_ID, now_ms: int | None = None,
                hub: bool = False, nonce: bytes | None = None) -> bytes:
    """0x52 (or the older 0x22) -- operate the bolt.

    Field 4 is the **requester role**, not the action -- it is 0x02 for a host
    and 0x03 for a long-term guest or staff, and it does not change between
    locking and unlocking. The action is field 7. The app's own name for
    field 4 is `unLockType`, which is why this is worth spelling out.

    The two opcodes build the same frame but for two fields: the slot is one
    byte on 0x22 and two on 0x52, and the last eight bytes are the `nonce`
    from the lock's most recent status reply on a `needs_nonce` model and the
    time on the rest. `nonce` is required on the first kind and refused on
    the second, so a caller cannot get the trailer wrong quietly. Read the
    status **immediately before** building: the app sends whatever it stored
    last, and a stale value is answered with `0xF3`.
    """
    opcode = caps.motor_opcode()
    if opcode not in ALLOW:  # pragma: no cover - structural guard
        raise OpcodeNotAllowed(opcode)

    if not 0 <= user_id <= 0xFFFF:
        raise FieldError(f"user_id {user_id} does not fit in the 2-byte slot field")
    if caps.needs_nonce and nonce is None:
        raise FieldError(
            f"lock type {caps.lock_type} ({caps.model}) takes the nonce from its "
            "last status reply in the 0x22 trailer; none was given"
        )
    if not caps.needs_nonce and nonce is not None:
        raise FieldError(
            f"lock type {caps.lock_type} ({caps.model}) takes the time in its "
            "motor trailer; a nonce was given, which would be sent as neither"
        )

    ms = now_ms if now_ms is not None else int(time.time() * 1000)
    fields = _preamble(creds, opcode)
    fields.append(("requester_role", bytes((ROLE_HOST,))))
    fields.append(("access_code", _digit_bytes(access_code, "access_code")))

    if caps.wide_slot_field:
        # The cloud access-user id, not the password slot: isSupportAccessUser()
        # is true for this model, which selects getUserId() over getPwdIdInt().
        fields.append(("user_id", user_id.to_bytes(2, "little")))
    else:
        if not 0 <= user_id <= 0xFF:
            raise FieldError(
                f"pwd_id {user_id} exceeds 255; the legacy 0x22 slot is one byte "
                "and the app misaligns the frame above that"
            )
        fields.append(("pwd_id", bytes((user_id,))))

    fields.append(("action", bytes((ACTION_LOCK if lock else ACTION_UNLOCK,))))
    fields.append(("transport", bytes((TRANSPORT_HUB if hub else TRANSPORT_DIRECT_BLE,))))

    if caps.supports_timestamp:
        # 8 bytes, little-endian: milliseconds since the Unix epoch, this
        # model's motor trailer.
        fields.append(("timestamp", ms.to_bytes(8, "little")))
    else:
        # The 8 bytes at 19..26 of the last 0x1E reply, exactly as received.
        # `_field` refuses an empty or short value rather than shortening the
        # frame the way the app does when it has never read a status.
        fields.append(("nonce", _field(nonce, "nonce", 8)))  # type: ignore[arg-type]

    return _seal(caps, creds, opcode, fields)


def build_sync_log(caps: Capabilities, creds: Creds, *, nonce: bytes) -> bytes:
    """0x04 (or 0x78) -- read the whole activity log in one reply.

    A read. It moves nothing and writes no lock state.

    The older-command models have no paged log; `SyncUnlockRecordCmd` asks
    once and the lock answers with every record it holds, 10 bytes each (11
    on `0x78` firmware). The request is the shortest in the protocol: the
    preamble and the 8-byte nonce from the last status reply
    (`HexUtils.c("4", mcLen, encMC, nonce)`). Which of the two opcodes is
    sent is a fact about the model and its firmware (`caps.log_opcode`), and
    asking for the other one is refused rather than substituted: the two
    record widths differ by a byte in the middle, so the wrong parser reads
    every record after the first one wrong without an error.
    """
    opcode = caps.log_opcode
    if opcode not in ONE_SHOT_LOG_OPCODES:
        raise FieldError(
            f"lock type {caps.lock_type} ({caps.model}) reads its log with "
            + _log_command(caps)
            + ", not the one-shot 0x04/0x78"
        )
    if opcode not in ALLOW:  # pragma: no cover - structural guard
        raise OpcodeNotAllowed(opcode)
    fields = _preamble(creds, opcode)
    fields.append(("nonce", _field(nonce, "nonce", 8)))
    return _seal(caps, creds, opcode, fields)


DATE_UNLIMITED = b"\xff\xff\xff"
"""`yyMMdd` sentinel meaning "no lower/upper bound" -- `PagingLogCmd.java:32`."""

DATETIME_UNLIMITED = b"\xff\xff\xff\xff\xff"
"""`yyMMddHHmm` sentinel, the same idea five bytes wide -- `:31`."""


def _log_window(when: time.struct_time | None) -> tuple[bytes, bytes]:
    """One window bound as the (3-byte date, 5-byte datetime) pair it travels as.

    The request carries the *same* bound twice, at two resolutions, from the
    same source value -- `getDate` formats `yyMMdd` and `getDateTime` formats
    `yyMMddHHmm` from one millisecond argument (`PagingLogCmd.java:110-116`).
    They are redundant to each other and which one the firmware honours is not
    readable from the application, so both are always sent.
    """
    if when is None:
        return DATE_UNLIMITED, DATETIME_UNLIMITED
    yy, mm, dd = when.tm_year % 100, when.tm_mon, when.tm_mday
    # Plain binary, exactly as `build_status` -- decimal 25 travels as 0x19.
    return (bytes((yy, mm, dd)),
            bytes((yy, mm, dd, when.tm_hour, when.tm_min)))


def build_access_log(caps: Capabilities, creds: Creds, *, nonce: bytes,
                     cursor: int = 1,
                     start: time.struct_time | None = None,
                     end: time.struct_time | None = None) -> bytes:
    """0x94 -- read one page of the access log.

    A read. It moves nothing and writes no lock state.

    **The cursor sits in the middle of the frame, between the two date fields
    and the two datetime fields.** That ordering is not a mistake and not
    negotiable: `HexUtils.c` silently skips empty arguments, so a builder that
    omits an unused window rather than sending the `FF` sentinels shifts the
    cursor two bytes left and every later field with it. The lock answers that
    with an opaque `F3`/`FA` that reads like a credential problem. `_field`
    refuses an empty field for the same reason.

    `cursor` is a **1-based ordinal into the matching set**, not a page number
    -- the app advances it to `curSum + 1`, where `curSum` is the cumulative
    record count from the reply header (`RxLog124CmdDataSource.java:37,60`).

    `nonce` is the 8 bytes cached from the most recent `0x1E` status reply.
    There is no other source: nothing else on this lock refreshes it, and it
    has no expiry, no consumed flag and no invalidation anywhere.
    """
    if OP_ACCESS_LOG not in ALLOW:  # pragma: no cover - structural guard
        raise OpcodeNotAllowed(OP_ACCESS_LOG)
    if not caps.supports_148_cmd:
        # Refuse rather than substitute. The older-command models read their
        # log with the one-shot 0x04/0x78 (`build_sync_log`); 0x7C, the other
        # paged form, is outside ALLOW and its record layout differs from
        # this one only in the middle four bytes, so the wrong parser reads
        # cleanly into wrong answers.
        raise FieldError(
            f"lock type {caps.lock_type} ({caps.model}) does not use 0x94 for "
            f"its access log; it reads it with "
            + _log_command(caps)
        )
    if not 0 < cursor <= 0xFFFF:
        raise FieldError(
            f"cursor {cursor} is out of range; it is a 1-based LE u16 ordinal"
        )

    start_date, start_dt = _log_window(start)
    end_date, end_dt = _log_window(end)

    fields = _preamble(creds, OP_ACCESS_LOG)
    fields += [
        ("start_date", _field(start_date, "start_date", 3)),
        ("end_date", _field(end_date, "end_date", 3)),
        ("cursor", cursor.to_bytes(2, "little")),
        ("start_datetime", _field(start_dt, "start_datetime", 5)),
        ("end_datetime", _field(end_dt, "end_datetime", 5)),
        ("nonce", _field(nonce, "nonce")),
    ]
    return _seal(caps, creds, OP_ACCESS_LOG, fields)


PUSH_QUERY_MODE = 0x01
"""`UserPushSettings163Cmd.QUERY_MODE`."""

PUSH_SET_MODE = 0x00
"""`UserPushSettings163Cmd.SET_MODE`: writes the two switch bytes."""

PUSH_QUERY_FIRST = 0xFE
PUSH_QUERY_SECOND = 0xF0
"""The two switch bytes the app's `queryData` carries: all switches false,
with the bits its `BitByte` constructors always write as 1 (byte 1 bits 1-7,
byte 2 bits 4-7). Sent exactly as the app sends them; the lock reads its own."""


def build_push_settings_query(caps: Capabilities, creds: Creds, *,
                              nonce: bytes) -> bytes:
    """0xA3 mode 1 -- ask the lock for the host's notification switches.

    **A read.** The mode byte is fixed at `PUSH_QUERY_MODE` and this function
    takes no parameter that could change it or the two switch bytes.
    `build(0xA3, ...)` reaches it whenever no `set_bytes` is passed.

    Eight fields, as `UserPushSettings163Cmd.getData` builds them
    (`HexUtils.d("A3", mcLen, encMC, mode, userId, first, second, nonce)`):
    `userId` is the user id then the admin id, two bytes little-endian each,
    `0` and `0` for a host (`HOST_USER_ID`, `isOwner()`). `nonce` is the 8
    bytes from the most recent `0x1E` reply (`LockerConfig.K(uuid)`).
    """
    if OP_PUSH_SETTINGS not in ALLOW:  # pragma: no cover - structural guard
        raise OpcodeNotAllowed(OP_PUSH_SETTINGS)
    fields = _preamble(creds, OP_PUSH_SETTINGS)
    fields += [
        ("mode", bytes((PUSH_QUERY_MODE,))),
        ("user_id", HOST_USER_ID.to_bytes(2, "little")),
        ("admin_id", HOST_USER_ID.to_bytes(2, "little")),
        ("first", bytes((PUSH_QUERY_FIRST,))),
        ("second", bytes((PUSH_QUERY_SECOND,))),
        ("nonce", _field(nonce, "nonce")),
    ]
    # Belt and braces: only an edit to the constant can fire this,
    # and it is the difference between reading the switches and rewriting them.
    if fields[-6][1] != b"\x01" or PUSH_QUERY_MODE != 0x01:
        raise FieldError("0xA3 may only be built as a query (mode 1)")
    return _seal(caps, creds, OP_PUSH_SETTINGS, fields)


PUSH_FIRST_FILLER = 0xFE
PUSH_SECOND_FILLER = 0xF0
"""The bits the app's `BitByte` constructors always write as 1 (byte 1 bits
1-7, byte 2 bits 4-7). The lock does not store them (it reads back `0x03` /
`0x0D`), so a set writes them as 1, exactly as the app does."""


def check_push_set_bytes(first: int, second: int) -> None:
    """The only shapes the app writes; anything else is refused before a frame.

    Byte 1 is `FE` (own off) or `FF` (own on); byte 2 has bits 4-7 set.
    """
    if not (isinstance(first, int) and isinstance(second, int)):
        raise FieldError("0xA3 set bytes must be integers")
    if first not in (PUSH_FIRST_FILLER, PUSH_FIRST_FILLER | 0x01):
        raise FieldError(f"0xA3 set byte 1 must be FE or FF, not 0x{first:02X}")
    if not 0 <= second <= 0xFF or second & PUSH_SECOND_FILLER != PUSH_SECOND_FILLER:
        raise FieldError(f"0xA3 set byte 2 must have bits 4-7 set, not 0x{second:02X}")


def build_push_settings_set(caps: Capabilities, creds: Creds, *,
                            nonce: bytes, first: int, second: int) -> bytes:
    """0xA3 mode 0 -- write the host's own notification switches.

    The query's eight fields with the mode and the two switch bytes changed,
    as the app's `UserPushSettings163Cmd.getData` builds them for a set. User
    and admin are `HOST_USER_ID` (0), so only the host's own switches can be
    written. `first` and `second` must pass `check_push_set_bytes`; the caller
    builds them with `switches_on`, which only ever turns switches on.
    """
    if OP_PUSH_SETTINGS not in ALLOW:  # pragma: no cover - structural guard
        raise OpcodeNotAllowed(OP_PUSH_SETTINGS)
    check_push_set_bytes(first, second)
    fields = _preamble(creds, OP_PUSH_SETTINGS)
    fields += [
        ("mode", bytes((PUSH_SET_MODE,))),
        ("user_id", HOST_USER_ID.to_bytes(2, "little")),
        ("admin_id", HOST_USER_ID.to_bytes(2, "little")),
        ("first", bytes((first,))),
        ("second", bytes((second,))),
        ("nonce", _field(nonce, "nonce")),
    ]
    # Belt and braces, mirroring the query's guard: the mode is a literal, and
    # the user written to is the host and nobody else.
    if fields[-6][1] != b"\x00" or PUSH_SET_MODE != 0x00 or HOST_USER_ID != 0:
        raise FieldError("0xA3 set may only be built for the host (mode 0, user 0)")
    return _seal(caps, creds, OP_PUSH_SETTINGS, fields)


def build_push_settings(caps: Capabilities, creds: Creds, *, nonce: bytes,
                        set_bytes: tuple[int, int] | None = None) -> bytes:
    """The one builder registered for 0xA3: the query, or the set when
    `set_bytes=(first, second)` is passed."""
    if set_bytes is None:
        return build_push_settings_query(caps, creds, nonce=nonce)
    first, second = set_bytes
    return build_push_settings_set(caps, creds, nonce=nonce,
                                   first=first, second=second)


def switches_on(flags: dict[str, object], *, homekit: bool) -> tuple[int, int]:
    """The two bytes that turn *own* and *Lock Activity* on (and HomeKit when
    `homekit`), keeping every other named bit as the lock read it.

    `flags` is a `decode_push_settings_reply` result. The HomeKit bit is never
    turned off: with `homekit` False it keeps its read value. Filler bits are
    written as 1, as the app writes them.
    """
    first = PUSH_FIRST_FILLER | 0x01
    second = PUSH_SECOND_FILLER | 0x01
    if flags.get("door_sensor"):
        second |= 0x02
    if flags.get("fingerprint_error"):
        second |= 0x04
    if homekit or flags.get("homekit"):
        second |= 0x08
    return first, second


def decode_push_settings_reply(plain: bytes) -> dict[str, object]:
    """The 0xA3 reply as `UserPushSettings163Cmd.parseCmd` reads it.

    Result, mode, user id and admin id (2 bytes LE each), then the two switch
    bytes: byte 1 bit 0 "own lock/unlock"; byte 2 bit 0 lock activity, bit 1
    door sensor, bit 2 fingerprint error, bit 3 HomeKit. The two bytes are
    also returned whole, so bits the app does not name are kept.
    """
    if len(plain) < 8:
        raise FieldError(f"0xA3 reply is {len(plain)} bytes, expected 8")
    first, second = plain[6], plain[7]
    return {
        "result": f"0x{plain[0]:02X}",
        "mode": plain[1],
        "user_id": int.from_bytes(plain[2:4], "little"),
        "admin_id": int.from_bytes(plain[4:6], "little"),
        "first_byte": f"0x{first:02X}",
        "second_byte": f"0x{second:02X}",
        "own_lock_unlock": bool(first & 0x01),
        "lock_activity": bool(second & 0x01),
        "door_sensor": bool(second & 0x02),
        "fingerprint_error": bool(second & 0x04),
        "homekit": bool(second & 0x08),
        "extra_bytes": len(plain) - 8,
    }


POWER_SAVING_QUERY = (0x02, 0x02)
"""`(flag, mode)` of the query: flag 2 asks, and the mode byte is the `2` the
app's own query carries; the lock answers with its own mode."""
POWER_SAVING_SET_NORMAL = (0x01, 0x00)
"""`(flag, mode)` of the set to normal: flag 1 writes, mode 0 is normal."""
POWER_SAVING_FRAMES = frozenset({POWER_SAVING_QUERY, POWER_SAVING_SET_NORMAL})
"""The only two `0x9B` frames that can be built."""
POWER_SAVING_NORMAL = 0x00


def build_power_saving(caps: Capabilities, creds: Creds, *, nonce: bytes,
                       set_normal: bool = False) -> bytes:
    """0x9B -- ask the lock its Wi-Fi power saving mode, or (`set_normal`)
    set it to normal.

    Three fields after the preamble, as the app's `EnergySavingModeCmd`
    builds them: flag, mode, nonce. No parameter can choose another mode: the
    pair comes from `POWER_SAVING_FRAMES`, and anything else is refused.
    """
    if OP_POWER_SAVING not in ALLOW:  # pragma: no cover - structural guard
        raise OpcodeNotAllowed(OP_POWER_SAVING)
    flag, mode = POWER_SAVING_SET_NORMAL if set_normal is True else POWER_SAVING_QUERY
    if (flag, mode) not in POWER_SAVING_FRAMES:  # pragma: no cover - structural guard
        raise FieldError(f"0x9B may not be built with flag {flag} and mode {mode}")
    fields = _preamble(creds, OP_POWER_SAVING)
    fields += [
        ("flag", bytes((flag,))),
        ("mode", bytes((mode,))),
        ("nonce", _field(nonce, "nonce")),
    ]
    if (fields[-3][1][0], fields[-2][1][0]) not in POWER_SAVING_FRAMES:  # pragma: no cover
        raise FieldError("0x9B may only be built as the query or the set to normal")
    return _seal(caps, creds, OP_POWER_SAVING, fields)


def decode_power_saving_reply(plain: bytes) -> dict[str, object]:
    """The 0x9B reply: `[result][flag][mode]`, then padding (zeros on a
    PGK728WRHK) or a schedule's bytes. Result 0 is success."""
    if len(plain) < 3:
        raise FieldError(f"0x9B reply is {len(plain)} bytes, expected at least 3")
    return {
        "result": f"0x{plain[0]:02X}",
        "flag": plain[1],
        "mode": plain[2],
        "extra_bytes": len(plain) - 3,
    }


_BUILDERS = {
    OP_STATUS: build_status,
    OP_MOTOR: build_motor,
    OP_MOTOR_LEGACY: build_motor,
    OP_ACCESS_LOG: build_access_log,
    OP_SYNC_LOG: build_sync_log,
    OP_SYNC_LOG_WIDE: build_sync_log,
    OP_PUSH_SETTINGS: build_push_settings,
    OP_POWER_SAVING: build_power_saving,
}


def build(opcode: int, caps: Capabilities, *args, **kwargs) -> bytes:
    """The only entry point. Checks the allow-list **before** the table.

    Order matters: looking the builder up first would turn a forbidden opcode
    into a KeyError, which reads like a missing feature rather than a refused
    command.

    A motor opcode that disagrees with the model is **refused, not
    substituted**. `build_motor` picks its own opcode from the capability
    table, so asking for 0x22 on a 0x52 model used to return a 0x52 frame
    without saying so -- the allow-list had checked one byte and the wire
    carried another.
    """
    if opcode not in ALLOW:
        raise OpcodeNotAllowed(opcode)
    builder = _BUILDERS[opcode]
    if builder is build_motor and opcode != caps.motor_opcode():
        raise FieldError(
            f"0x{opcode:02X} was requested, but lock type {caps.lock_type} "
            f"({caps.model}) operates its motor with 0x{caps.motor_opcode():02X}. "
            "Refusing rather than silently building a different opcode."
        )
    if builder is build_sync_log and opcode != caps.log_opcode:
        # The same rule for the two log widths: 0x04 asked of a 0x78 model
        # (or the reverse) is refused, never built as the other one.
        raise FieldError(
            f"0x{opcode:02X} was requested, but lock type {caps.lock_type} "
            f"({caps.model}) reads its log with "
            + _log_command(caps)
            + ". Refusing rather than silently building a different opcode."
        )
    return builder(caps, *args, **kwargs)
