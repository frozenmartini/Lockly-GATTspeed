"""The few MCS and check-in messages Firebase Cloud Messaging's listener needs.

Google's push channel speaks MCS, a framing of protocol buffer messages over
one TLS socket, and its check-in call takes and returns one more protocol
buffer message. This module writes and reads exactly the fields the listener
uses, by hand, so the integration needs no `protobuf` package (rework #49).
The field numbers and wire types are those of the Chromium project's
`mcs.proto`, `checkin.proto` and `android_checkin.proto`, as the
firebase-messaging project (https://github.com/sdb9696/firebase-messaging)
ships them; the framing and the values written follow the firebase-messaging
project's client, under its MIT License (quoted in `fcm_client.py`).

The MCS message layouts carry this notice:

    Copyright 2013 The Chromium Authors. All rights reserved.
    Use of this source code is governed by a BSD-style license that can be
    found in the LICENSE file.

The two check-in message layouts carry this notice:

    Copyright 2014 The Chromium Authors. All rights reserved.
    Use of this source code is governed by a BSD-style license that can be
    found in the LICENSE file.

The LICENSE file those notices name is the Chromium project's
(https://chromium.googlesource.com/chromium/src/+/main/LICENSE):

    Redistribution and use in source and binary forms, with or without
    modification, are permitted provided that the following conditions are
    met:

       * Redistributions of source code must retain the above copyright
    notice, this list of conditions and the following disclaimer.
       * Redistributions in binary form must reproduce the above
    copyright notice, this list of conditions and the following disclaimer
    in the documentation and/or other materials provided with the
    distribution.
       * Neither the name of Google LLC nor the names of its
    contributors may be used to endorse or promote products derived from
    this software without specific prior written permission.

    THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
    "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
    LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR
    A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT
    OWNER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
    SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT
    LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
    DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY
    THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
    (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
    OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

Every message is written with its fields in ascending field number, and a
field the client sets is written even when it is zero or empty, which is what
`protobuf` itself writes. A reader skips every field it does not read, of wire
type 0, 1, 2 or 5; wire types 3, 4, 6 and 7 are groups or invalid, no field of
these messages uses them, and they raise `WireError`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass

MCS_VERSION = 41
TAG_HEARTBEAT_PING = 0
TAG_HEARTBEAT_ACK = 1
TAG_LOGIN_REQUEST = 2
TAG_LOGIN_RESPONSE = 3
TAG_CLOSE = 4
TAG_IQ_STANZA = 7
TAG_DATA_MESSAGE = 8
SELECTIVE_ACK_ID = 12

_OLD_SERVER_VERSION = 38
"""The one version below `MCS_VERSION` a server may still answer with."""

_VARINT_MAX_BYTES = 10

_WIRE_VARINT = 0
_WIRE_FIXED64 = 1
_WIRE_BYTES = 2
_WIRE_FIXED32 = 5


class WireError(ValueError):
    """Bytes that are not a packet or message of this protocol."""


# -- the primitives -----------------------------------------------------------


def encode_varint(value: int) -> bytes:
    """A non-negative int (a bool is 0 or 1) as a base-128 varint."""
    if not isinstance(value, int) or value < 0:
        raise WireError("a varint is a non-negative int")
    value = int(value)
    if value == 0:
        return b"\x00"
    out = bytearray()
    while value:
        byte = value & 0x7F
        value >>= 7
        if value:
            byte |= 0x80
        out.append(byte)
    return bytes(out)


def decode_varint(data: bytes, pos: int = 0) -> tuple[int, int]:
    """The varint at `pos`, and the position after it; at most 10 bytes."""
    value = 0
    shift = 0
    for _ in range(_VARINT_MAX_BYTES):
        if pos >= len(data):
            raise WireError("a varint ends early")
        byte = data[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, pos
        shift += 7
    raise WireError("a varint is longer than 10 bytes")


def _key(number: int, wire: int) -> bytes:
    return encode_varint(number << 3 | wire)


def put_varint(number: int, value: int) -> bytes:
    """Field `number` as a varint."""
    return _key(number, _WIRE_VARINT) + encode_varint(value)


def put_bytes(number: int, value: bytes | str) -> bytes:
    """Field `number` as length-delimited bytes (a str as UTF-8)."""
    if isinstance(value, str):
        value = value.encode("utf-8")
    return _key(number, _WIRE_BYTES) + encode_varint(len(value)) + bytes(value)


def put_fixed64(number: int, value: int) -> bytes:
    """Field `number` as 8 bytes little-endian."""
    return _key(number, _WIRE_FIXED64) + int(value).to_bytes(8, "little")


def fields(data: bytes) -> list[tuple[int, int, int | bytes]]:
    """Every field of a message, in order, as (number, wire type, value).

    Wire types 0 and 1 give an int, 2 bytes, 5 an int (4 bytes
    little-endian). Any other wire type raises `WireError`.
    """
    out: list[tuple[int, int, int | bytes]] = []
    pos = 0
    end = len(data)
    while pos < end:
        key, pos = decode_varint(data, pos)
        number, wire = key >> 3, key & 0x07
        value: int | bytes
        if wire == _WIRE_VARINT:
            value, pos = decode_varint(data, pos)
        elif wire == _WIRE_FIXED64:
            if pos + 8 > end:
                raise WireError("a fixed64 field ends early")
            value = int.from_bytes(data[pos : pos + 8], "little")
            pos += 8
        elif wire == _WIRE_BYTES:
            length, pos = decode_varint(data, pos)
            if pos + length > end:
                raise WireError("a length-delimited field ends early")
            value = bytes(data[pos : pos + length])
            pos += length
        elif wire == _WIRE_FIXED32:
            if pos + 4 > end:
                raise WireError("a fixed32 field ends early")
            value = int.from_bytes(data[pos : pos + 4], "little")
            pos += 4
        else:
            raise WireError(f"wire type {wire} is not read")
        out.append((number, wire, value))
    return out


def _signed(value: int, bits: int) -> int:
    """An int32 or int64 field read back as the signed value it holds."""
    value &= (1 << 64) - 1
    if value >= 1 << 63:
        value -= 1 << 64
    if bits == 32:
        value &= (1 << 32) - 1
        if value >= 1 << 31:
            value -= 1 << 32
    return value


def _text(value: bytes) -> str:
    try:
        return value.decode("utf-8")
    except UnicodeDecodeError as err:
        raise WireError("a string field is not UTF-8") from err


# -- packets ------------------------------------------------------------------


def packet(tag: int, payload: bytes, *, first: bool) -> bytes:
    """One MCS packet; the first of a connection leads with the version byte."""
    header = bytes((MCS_VERSION, tag)) if first else bytes((tag,))
    return header + encode_varint(len(payload)) + bytes(payload)


class PacketReader:
    """Reads the server's packets off a stream, one at a time."""

    def __init__(self, reader: asyncio.StreamReader, *, first: bool = True) -> None:
        self._reader = reader
        self._first = first

    async def read(self) -> tuple[int, bytes]:
        """The next packet as (tag, payload); any tag is returned.

        The first packet leads with the server's version byte: one below
        `MCS_VERSION` that is not 38 raises `WireError`. A stream that ends
        mid-packet raises `asyncio.IncompleteReadError` unchanged.
        """
        if self._first:
            head = await self._reader.readexactly(2)
            version, tag = head[0], head[1]
            if version < MCS_VERSION and version != _OLD_SERVER_VERSION:
                raise WireError(f"protocol version {version} is not supported")
            self._first = False
        else:
            tag = (await self._reader.readexactly(1))[0]
        length_bytes = bytearray()
        while True:
            byte = (await self._reader.readexactly(1))[0]
            length_bytes.append(byte)
            if not byte & 0x80:
                break
            if len(length_bytes) >= _VARINT_MAX_BYTES:
                raise WireError("a packet length is longer than 10 bytes")
        size, _ = decode_varint(bytes(length_bytes))
        payload = await self._reader.readexactly(size)
        return tag, payload


# -- what the client writes ---------------------------------------------------


def login_request(
    *,
    android_id: int,
    security_token: int,
    chrome_version: str,
    persistent_ids: Sequence[str],
    heartbeat_ms: int = 10_000,
) -> bytes:
    """A `LoginRequest` payload."""
    setting = put_bytes(1, "new_vc") + put_bytes(2, "1")
    heartbeat_stat = put_bytes(1, "") + put_varint(2, 1) + put_varint(3, heartbeat_ms)
    return b"".join(
        (
            put_bytes(1, chrome_version),
            put_bytes(2, "mcs.android.com"),
            put_bytes(3, str(android_id)),
            put_bytes(4, str(android_id)),
            put_bytes(5, str(security_token)),
            put_bytes(6, f"android-{int(android_id):x}"),
            put_bytes(8, setting),
            *(put_bytes(10, pid) for pid in persistent_ids),
            put_varint(12, 0),
            put_bytes(13, heartbeat_stat),
            put_varint(14, 1),
            put_varint(16, 2),
            put_varint(17, 1),
        )
    )


def heartbeat_ping(last_stream_id: int | None = None) -> bytes:
    """A `HeartbeatPing` payload; field 2 only when a stream id is given."""
    return b"" if last_stream_id is None else put_varint(2, last_stream_id)


def heartbeat_ack(last_stream_id: int | None = None) -> bytes:
    """A `HeartbeatAck` payload: the same bytes as `heartbeat_ping`."""
    return heartbeat_ping(last_stream_id)


def selective_ack(persistent_ids: Sequence[str]) -> bytes:
    """The `IqStanza` payload that acks the given messages: SET, id "", extension 12."""
    ack = b"".join(put_bytes(1, pid) for pid in persistent_ids)
    extension = put_varint(1, SELECTIVE_ACK_ID) + put_bytes(2, ack)
    return put_varint(2, 1) + put_bytes(3, "") + put_bytes(7, extension)


def checkin_request(
    *,
    chrome_version: str,
    android_id: int | None = None,
    security_token: int | None = None,
) -> bytes:
    """An `AndroidCheckinRequest` payload; the ids only when both are given."""
    stored = bool(android_id and security_token)
    chrome_build = put_varint(1, 3) + put_bytes(2, chrome_version) + put_varint(3, 1)
    checkin = put_varint(12, 3) + put_bytes(13, chrome_build)
    parts = []
    if stored:
        parts.append(put_varint(2, int(android_id)))
    parts.append(put_bytes(4, checkin))
    if stored:
        parts.append(put_fixed64(13, int(security_token)))
    parts.append(put_varint(14, 3))
    parts.append(put_varint(22, 0))
    return b"".join(parts)


# -- what the client reads ----------------------------------------------------


@dataclass(frozen=True)
class LoginResult:
    """What a `LoginResponse` says."""

    refused: bool
    error_code: int | None
    error_message: str | None
    heartbeat_ms: int | None
    server_timestamp: int | None


def login_response(payload: bytes) -> LoginResult:
    """Read a `LoginResponse`: its error, heartbeat interval and server time."""
    refused = False
    error_code: int | None = None
    error_message: str | None = None
    heartbeat_ms: int | None = None
    server_timestamp: int | None = None
    for number, wire, value in fields(payload):
        if number == 3 and wire == _WIRE_BYTES:
            refused = True
            for inner, inner_wire, inner_value in fields(value):
                if inner == 1 and inner_wire == _WIRE_VARINT:
                    error_code = _signed(inner_value, 32)
                elif inner == 2 and inner_wire == _WIRE_BYTES:
                    error_message = _text(inner_value)
        elif number == 7 and wire == _WIRE_BYTES:
            for inner, inner_wire, inner_value in fields(value):
                if inner == 3 and inner_wire == _WIRE_VARINT:
                    heartbeat_ms = _signed(inner_value, 32)
        elif number == 8 and wire == _WIRE_VARINT:
            server_timestamp = _signed(value, 64)
    return LoginResult(
        refused=refused,
        error_code=error_code,
        error_message=error_message,
        heartbeat_ms=heartbeat_ms,
        server_timestamp=server_timestamp,
    )


@dataclass(frozen=True, repr=False)
class DataMessage:
    """What a `DataMessageStanza` carries. Never printed: it is a push."""

    persistent_id: str
    app_data: dict[str, str]
    raw_data: bytes
    sent: int | None


def data_message(payload: bytes) -> DataMessage:
    """Read a `DataMessageStanza`: its id, app data, raw data and sent time."""
    persistent_id = ""
    app_data: dict[str, str] = {}
    raw_data = b""
    sent: int | None = None
    for number, wire, value in fields(payload):
        if number == 7 and wire == _WIRE_BYTES:
            key = ""
            text = ""
            for inner, inner_wire, inner_value in fields(value):
                if inner == 1 and inner_wire == _WIRE_BYTES:
                    key = _text(inner_value)
                elif inner == 2 and inner_wire == _WIRE_BYTES:
                    text = _text(inner_value)
            app_data[key] = text
        elif number == 9 and wire == _WIRE_BYTES:
            persistent_id = _text(value)
        elif number == 18 and wire == _WIRE_VARINT:
            sent = _signed(value, 64) or None
        elif number == 21 and wire == _WIRE_BYTES:
            raw_data = value
    return DataMessage(
        persistent_id=persistent_id, app_data=app_data, raw_data=raw_data, sent=sent
    )


def checkin_response(payload: bytes) -> tuple[int, int]:
    """Read an `AndroidCheckinResponse`: (android id, security token)."""
    android_id: int | None = None
    security_token: int | None = None
    for number, wire, value in fields(payload):
        if number == 7 and wire == _WIRE_FIXED64:
            android_id = value
        elif number == 8 and wire == _WIRE_FIXED64:
            security_token = value
    if android_id is None or security_token is None:
        raise WireError("a check-in response without its android id or security token")
    return android_id, security_token
