"""The lock's own Wi-Fi pushes, heard and never answered: listen-only MQTT.

A lock or unlock done over Wi-Fi (the vendor's phone app) is taken from the
broker's `deviceStateCallback` push; everything Bluetooth-side is read from the
lock's `0x94` log. "The listening is free and not dangerous" (owner,
2026-09-22) -- so this module is built to be exactly that.

**It cannot publish and it never subscribes.** MQTT is hand-rolled so that is a
property of the code: there is no PUBLISH encoder in this file, no SUBSCRIBE
either, and `_send` refuses any packet type outside CONNECT, PUBACK, PINGREQ
and DISCONNECT. The broker delivers the account's own `user/<account>` reports
to every session on the account unasked, and that is all this hears; a report
about another device is noted by its shape only, and a session never asks for
anything else.

**Public since Step W2 (2026-10).** It ships with the integration and runs when
the *Wi-Fi push* option is on and the entry holds a stored login (`live_options.py`
decides; `push_hub.py` owns the account's one session and its task). The
broker is the vendor's own, named in `cloud_keys.py` (`broker_config`); the
account is the entry's stored login,
through the shared token cache (`token_cache.py`), so this module never sees a
password or a hash. A refused login stops the listener for good until the
integration is set up again: retrying a refused login is how an account gets
locked.

`StopListening` and `strip_bearer` are the public `cloud_util.py`'s,
imported, never defined here: the token cache's `NoStoredLogin` and
`LoginRejected` subclass that one `StopListening`, and the terminal catch in
`CloudPushListener.async_run` works only because it is the same class object.

Tokens: the vendor has **no refresh token and no refresh endpoint**; the app
"refreshes" by logging in again with the stored password, and the token's
lifetime is not knowable from the app. So a refused CONNECT (return code 4 or
5) logs in once more and retries, and an established session is kept until the
broker drops it.

Addresses (owner, 2026-10-19): the broker's host name is a load balancer with
several addresses. Since 2026-10-18 one of them demands a client certificate
(TLS alert `certificate_required`, which arrives with the first read after the
CONNECT); the others do not. We carry no client certificate, so an address that
answers that way is set aside for `AVOID_ADDRESS_S` and the next one is tried at
once, without the back-off (`push_address_skipped`). The addresses come from
the host name every time, never from a list kept here.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import socket
import ssl
import struct
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .cloud_keys import BROKER_CERT_PINS, BROKER_HOST, BROKER_PORT
from .cloud_util import StopListening, strip_bearer

PUSH_NAME = "deviceStateCallback"

KEEPALIVE_S = 60
"""MQTT keepalive. A PINGREQ goes out at half of it; silence past 1.5x it is a
dead session."""

BACKOFF_S = (5.0, 15.0, 60.0, 300.0)
"""Waits between failed sessions, the last one repeating."""

AVOID_ADDRESS_S = 3600.0
"""How long an address that demanded a client certificate is set aside."""

ADDRESS_TRIES = 3
"""Addresses tried in one connect before it counts as a failed session."""

_CERT_REQUIRED = "CERTIFICATE_REQUIRED"
"""In the reason of the TLS 1.3 alert an address sends when it wants a client
certificate (`TLSV13_ALERT_CERTIFICATE_REQUIRED`)."""

_avoided: dict[str, float] = {}
"""Address -> monotonic time it may be used again. One broker, so one table for
every listener in the process."""

CONNACK_REFUSED_AUTH = frozenset({4, 5})
"""Bad username/password, not authorised: the token has expired. Log in again."""

_CONNECT, _CONNACK, _PUBLISH, _PUBACK = 1, 2, 3, 4
_PINGREQ, _PINGRESP, _DISCONNECT = 12, 13, 14
_SENDABLE = frozenset({_CONNECT, _PUBACK, _PINGREQ, _DISCONNECT})
"""The whole outbound vocabulary. PUBLISH (3) and SUBSCRIBE (8) are absent on
purpose, and `_send` enforces it."""


_wall = time.time
"""Wall-clock seconds; a token's `iat`/`exp` are wall-clock too. A seam for tests."""


class CloudPushError(Exception):
    """A session could not be held. `reason` is a short, loggable slug."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True)
class PushConfig:
    """Which broker to reach. Never logged whole."""

    host: str
    port: int
    pins: frozenset[str]

    def __repr__(self) -> str:
        return (f"PushConfig(host=<{len(self.host)} chars>, "
                f"port={self.port}, pins={len(self.pins)})")

    __str__ = __repr__


def broker_config() -> PushConfig:
    """The vendor's broker, from the constants in `cloud_keys.py`. Nothing is
    read from a file, and nothing of the owner's is in it."""
    return PushConfig(host=BROKER_HOST, port=BROKER_PORT,
                      pins=frozenset(p.lower() for p in BROKER_CERT_PINS))


# ── MQTT 3.1.1: what a listener needs, and nothing that could publish ─────


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b, n = n % 128, n // 128
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _mqstr(s: str) -> bytes:
    b = s.encode("utf-8")
    return struct.pack(">H", len(b)) + b


def encode_connect(client_id: str, username: str, password: str,
                   keepalive: int = KEEPALIVE_S) -> bytes:
    flags = 0x02 | 0x80 | 0x40          # clean session, username, password
    body = (_mqstr("MQTT") + bytes([0x04, flags]) + struct.pack(">H", keepalive)
            + _mqstr(client_id) + _mqstr(username) + _mqstr(password))
    return bytes([_CONNECT << 4]) + _varint(len(body)) + body


def encode_puback(pid: int) -> bytes:
    return bytes([_PUBACK << 4, 2]) + struct.pack(">H", pid)


def encode_pingreq() -> bytes:
    return bytes([_PINGREQ << 4, 0])


def encode_disconnect() -> bytes:
    return bytes([_DISCONNECT << 4, 0])


def decode_publish(first: int, body: bytes) -> tuple[str, int, int | None, bytes]:
    qos = (first >> 1) & 0x03
    tlen = struct.unpack(">H", body[:2])[0]
    topic = body[2:2 + tlen].decode("utf-8", "replace")
    p = 2 + tlen
    pid = None
    if qos:
        pid = struct.unpack(">H", body[p:p + 2])[0]
        p += 2
    return topic, qos, pid, body[p:]


async def read_packet(reader: asyncio.StreamReader) -> tuple[int, bytes]:
    first = (await reader.readexactly(1))[0]
    mult, length = 1, 0
    while True:
        b = (await reader.readexactly(1))[0]
        length += (b & 0x7F) * mult
        if not b & 0x80:
            break
        mult *= 128
        if mult > 128 ** 3:
            raise CloudPushError("malformed_packet")
    return first, (await reader.readexactly(length) if length else b"")


def lock_states(doc: Any, device_id: str) -> list[tuple[bool, Any, int | None]]:
    """`(locked, eventCode, stamp_ms)` for every `lock` state in a push, for
    this lock: `stamp_ms` is Lockly's server time of the message, in ms (the
    same clock as FCM's `pushTimestamp`), or None."""
    out: list[tuple[bool, Any, int | None]] = []
    if not isinstance(doc, dict):
        return out
    header = doc.get("header") or {}
    if isinstance(header, dict) and header.get("name") not in (None, PUSH_NAME):
        return out
    stamp = header.get("timestamp") if isinstance(header, dict) else None
    stamp_ms = stamp if type(stamp) is int else None
    for item in (doc.get("payload") or {}).get("items") or []:
        if not isinstance(item, dict):
            continue
        if str(item.get("deviceId", "")).lower() != device_id.lower():
            continue
        for state in item.get("states") or []:
            if not isinstance(state, dict) or state.get("statusKey") != "lock":
                continue
            value = state.get("statusValue")
            if value in ("locked", "unlocked"):
                out.append((value == "locked",
                            (state.get("args") or {}).get("eventCode"), stamp_ms))
    return out


TOPIC_KINDS = frozenset({"user", "server", "device"})
"""Topic first segments written as themselves; anything else is "other". The
rest of a topic is never written: `user/<email>` carries the account address."""


def describe_other(doc: Any, device_id: str) -> dict[str, Any]:
    """What a message the listener does not act on was, never what it said.

    Its header name and namespace (the message type), whether it names this
    lock, the `statusKey` names it carries for this lock (never their values),
    and how many items it has. Owner, 2026-09-27: a Lockly Home 1.7 Refresh
    from away reached the lock and this listener wrote nothing, because it
    kept only lock states; every other message has to leave a line.
    """
    if not isinstance(doc, dict):
        return {"shape": type(doc).__name__}
    header = doc.get("header") if isinstance(doc.get("header"), dict) else {}
    items = (doc.get("payload") or {}).get("items") if isinstance(doc.get("payload"), dict) else None
    items = items if isinstance(items, list) else []
    mine = [i for i in items if isinstance(i, dict)
            and str(i.get("deviceId", "")).lower() == device_id.lower()]
    keys = sorted({str(s.get("statusKey"))[:32] for i in mine for s in (i.get("states") or [])
                   if isinstance(s, dict) and s.get("statusKey") is not None})
    return {
        "name": str(header.get("name"))[:64] if header.get("name") is not None else None,
        "namespace": (str(header.get("namespace"))[:64]
                      if header.get("namespace") is not None else None),
        "request_id_chars": len(str(header.get("requestId") or "")),
        "items": len(items),
        "for_this_lock": bool(mine),
        "status_keys": keys,
    }


_MASKED_KEYS = ("mac", "uuid", "email", "token", "account", "password",
                "serial", "ssid", "ipaddr", "housecode", "mastercode", "secret", "key")
"""Key names (lower-cased, substring) whose values `push_raw` never writes.
`statusKey` is the one name kept: it is the field's label, not a secret."""
_KEPT_KEYS = frozenset({"statuskey", "eventcode"})
_MASKED_EXACT = frozenset({"ip"})
_UNMASKED_EXACT = frozenset({"requestid", "serverpublishedtime"})
"""Written as they came (owner, 2026-10-15: "log them. Don't mask"), to see
whether a push's request ids say who acted. Still masked when the value
carries this lock's uuid or an e-mail address."""
_HEXISH = re.compile(r"^[0-9A-Fa-f:\-]{12,}$")


def redacted(doc: Any, device_id: str, also: Any = ()) -> Any:
    """A push as it came, with every identifier taken out (owner, 2026-10-14:
    "just get a logger to record raw JSON from it").

    Kept: the structure, every key, and every value that names no one or
    nothing -- states, event codes, timestamps, numbers, user ids, and (owner,
    2026-10-15) the request ids and the server's publish time, unless one
    carries this lock's uuid or an e-mail address. Taken out,
    each replaced by a short description: this lock's id (`<this lock>`),
    another device's (`<other device>`), any value under a
    key naming an address, id or secret (`<masked N chars>`), an e-mail
    address, and any long hex-like string. The project's rule: decoded fields
    and counts, never the lock's uuid, the account or a key.

    `also`: the other locks of the account sharing the session
    (`push_hub.py`), each masked as `<other device>` wherever it appears, a
    request id included, so no sibling's id reaches this lock's logs file."""
    also = tuple(str(other).lower() for other in also if other)
    if isinstance(doc, dict):
        out = {}
        for key, value in doc.items():
            name = str(key).lower()
            if name == "deviceid":
                out[key] = ("<this lock>" if str(value).lower() == device_id.lower()
                            else "<other device>")
            elif name in _UNMASKED_EXACT and not isinstance(value, (dict, list)):
                text = str(value)
                out[key] = (f"<masked {len(text)} chars>"
                            if "@" in text or (device_id and device_id.lower() in text.lower())
                            or any(other in text.lower() for other in also)
                            else value)
            elif name in _MASKED_EXACT or (name not in _KEPT_KEYS
                                         and any(m in name for m in _MASKED_KEYS)):
                out[key] = f"<masked {len(str(value))} chars>"
            else:
                out[key] = redacted(value, device_id, also)
        return out
    if isinstance(doc, list):
        return [redacted(v, device_id, also) for v in doc]
    if isinstance(doc, str):
        if device_id and device_id.lower() in doc.lower():
            return "<this lock>"
        if any(other in doc.lower() for other in also):
            return "<other device>"
        if "@" in doc or _HEXISH.match(doc):
            return f"<masked {len(doc)} chars>"
        return doc[:200]
    return doc


def _make_context() -> ssl.SSLContext:
    """No hostname check and no CA check: the broker's certificate has no SAN
    and a CN that does not match the host. The SHA-256 pin replaces both, and
    is checked before a single credential byte is sent."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx


def _pin_check(writer: asyncio.StreamWriter, pins: frozenset[str]) -> str | None:
    """Which pinned certificate the broker presented ("leaf" or "chain"), else
    None. A seam the tests replace with the fake broker."""
    obj = writer.get_extra_info("ssl_object")
    if obj is None:
        return None
    chain: list[bytes] = []
    getter = getattr(obj, "get_unverified_chain", None)
    if getter is not None:
        chain = [bytes(c) for c in (getter() or [])]
    if not chain:
        leaf = obj.getpeercert(binary_form=True)
        chain = [leaf] if leaf else []
    for i, der in enumerate(chain):
        if hashlib.sha256(der).hexdigest() in pins:
            return "leaf" if i == 0 else "chain"
    return None


async def _resolve(host: str, port: int) -> list[str]:
    """The host name's addresses, in the resolver's order. A seam for tests."""
    infos = await asyncio.get_running_loop().getaddrinfo(
        host, port, type=socket.SOCK_STREAM)
    out: list[str] = []
    for info in infos:
        addr = info[4][0]
        if addr not in out:
            out.append(addr)
    return out


async def _pick_address(host: str, port: int) -> str | None:
    """The first address not set aside; None (dial the name) when the lookup
    fails or every address is set aside."""
    try:
        addrs = await _resolve(host, port)
    except OSError:
        return None
    now = time.monotonic()
    for addr, until in list(_avoided.items()):
        if until <= now:
            del _avoided[addr]
    for addr in addrs:
        if addr not in _avoided:
            return addr
    return None


def _peer_address(writer: Any) -> str | None:
    peer = writer.get_extra_info("peername")
    return peer[0] if isinstance(peer, tuple) and peer else None


def _wants_certificate(err: BaseException) -> bool:
    return isinstance(err, ssl.SSLError) and (
        _CERT_REQUIRED in str(getattr(err, "reason", "") or "")
        or _CERT_REQUIRED in str(err).upper().replace(" ", "_"))


async def _open(host: str, port: int, context: ssl.SSLContext
                ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """TLS to the broker, at its first address not set aside; the host name is
    still the TLS server name. A function of its own so the tests can reach a
    plain local broker without teaching the module a no-TLS mode."""
    addr = await _pick_address(host, port)
    if addr is not None:
        try:
            return await asyncio.open_connection(addr, port, ssl=context,
                                                 server_hostname=host)
        except ssl.SSLError:
            raise
        except OSError:
            # That address is down: dial the name, which tries every address
            # in turn, as before the skip existed (review, 2026-10-19).
            pass
    return await asyncio.open_connection(host, port, ssl=context,
                                         server_hostname=host)


class CloudPushListener:
    """One standing session; every report it hears goes to `route`.

    `route(doc, payload_bytes)` is the account's router (`push_hub.py`): it
    hands each lock of the account its own `lock` states and writes the
    report's `push_raw`, and returns how many states it handed. `log(event,
    **fields)` is the integration's logs writer: decoded fields and counts
    only, never the account, the token or the topic.
    """

    def __init__(self, config: PushConfig, tokens: Any,
                 route: Callable[[Any, int], int],
                 log: Callable[..., None]) -> None:
        """`tokens` is a lock's token front (`token_cache.CloudTokenCache`):
        `email`, `expires_at`, `async_token()` and `async_renew(refused, why)`."""
        self._config = config
        self._tokens = tokens
        self._route = route
        self._log = log
        self._token: str | None = None
        self._context: ssl.SSLContext | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._stopping = False
        self.sessions = 0
        # When the held token expires: the records that name its life read it.
        # Logins are the cache's.
        self._token_exp: float | None = None
        self._last_address: str | None = None

    # ── lifecycle ─────────────────────────────────────────────────────────

    async def async_run(self) -> None:
        """Hold a session; on any failure wait `BACKOFF_S` and try again."""
        failures = 0
        while not self._stopping:
            try:
                await self._session()
                failures = 0          # a session that ended cleanly resets it
            except asyncio.CancelledError:
                raise
            except StopListening as err:
                # The stored login is gone or was refused: retrying would
                # repeat a refused login, which is how an account gets locked.
                self._log("push_stopped", reason=err.reason,
                          note="no retry until the integration is set up again")
                return
            except CloudPushError as err:
                failures += 1
                self._log_failed(err.reason, err.detail[:80], failures)
            except (OSError, EOFError, ssl.SSLError, asyncio.IncompleteReadError) as err:
                failures += 1
                self._log_failed("connection_lost", type(err).__name__, failures)
            except Exception as err:  # noqa: BLE001 - the loop must outlive any one failure
                # The login raises the cloud module's own errors, and a bad
                # account file raises ValueError: neither is a connection
                # error, and either one escaping here ended the task for good
                # with nothing to restart it (review, 2026-09-23).
                failures += 1
                self._log_failed("unexpected", type(err).__name__, failures)
            if self._stopping:
                return
            await asyncio.sleep(BACKOFF_S[min(max(failures, 1), len(BACKOFF_S)) - 1])

    def stop(self) -> None:
        """Stop after the current read; the task is cancelled by its owner."""
        self._stopping = True
        writer = self._writer
        if writer is not None:
            # The close is tried even when the DISCONNECT cannot be written
            # (Stage B step 10): a failed write left the transport open.
            try:
                self._send(writer, encode_disconnect())
            except (OSError, RuntimeError):
                pass
            finally:
                try:
                    writer.close()
                except (OSError, RuntimeError):
                    pass

    # ── one session ───────────────────────────────────────────────────────

    def _send(self, writer: asyncio.StreamWriter, packet: bytes) -> None:
        if (packet[0] >> 4) not in _SENDABLE:
            raise CloudPushError("refused_to_send", f"packet type {packet[0] >> 4}")
        writer.write(packet)

    async def _credentials(self, fresh: bool) -> tuple[str, str]:
        """The MQTT username and password: the email and a token.

        `fresh` after the broker refused the token held: the cache replaces it,
        or hands over a replacement another caller already fetched.
        """
        if fresh and self._token is not None:
            token = await self._tokens.async_renew(self._token, "refused_mqtt")
        else:
            token = await self._tokens.async_token()
        if token != self._token:
            self._token = token
            self._token_changed()
        email = self._tokens.email
        if not email:
            raise CloudPushError("no_email")
        return email.lower(), strip_bearer(token)

    # ── the token's life ──────────────────────────────────────────────────

    def _log_failed(self, reason: str, detail: str, failures: int) -> None:
        self._log("push_session_failed", reason=reason, detail=detail,
                  retry_in_s=BACKOFF_S[min(failures, len(BACKOFF_S)) - 1],
                  token_expires_in_s=self._expires_in())

    def _expires_in(self) -> int | None:
        """Seconds until the held token's `exp`; negative once past it."""
        if self._token_exp is None:
            return None
        return round(self._token_exp - _wall())

    def _token_changed(self) -> None:
        self._token_exp = self._tokens.expires_at

    async def _connect(self, fresh: bool) -> tuple[asyncio.StreamReader,
                                                   asyncio.StreamWriter, str]:
        username, token = await self._credentials(fresh)
        if self._context is None:
            self._context = _make_context()
        for attempt in range(1, ADDRESS_TRIES + 1):
            try:
                return await self._connect_once(username, token)
            except ssl.SSLError as err:
                addr = self._last_address
                if not _wants_certificate(err) or addr is None:
                    raise
                _avoided[addr] = time.monotonic() + AVOID_ADDRESS_S
                self._log("push_address_skipped", address=addr,
                          reason="certificate_required", attempt=attempt,
                          avoid_s=round(AVOID_ADDRESS_S),
                          note="this address wants a client certificate; trying the next")
        raise CloudPushError("certificate_required", f"{ADDRESS_TRIES} addresses")

    async def _connect_once(self, username: str, token: str
                            ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter, str]:
        cfg = self._config
        self._last_address = None
        try:
            reader, writer = await _open(cfg.host, cfg.port, self._context)
        except OSError as err:
            raise CloudPushError("connect_failed", type(err).__name__) from err
        # Until it is returned the writer is this call's alone: `_session`
        # takes it only from the return. Any way out before that -- a refusal,
        # a failed read or drain, a cancellation -- closes it here, and the
        # error that ended the connect is still the one raised (Stage B step
        # 10: a local writer used to be left open on every path but the
        # three explicit refusals).
        try:
            self._last_address = _peer_address(writer)
            pin = _pin_check(writer, cfg.pins)
            if pin is None:
                raise CloudPushError("pin_mismatch")
            self._send(writer, encode_connect(f"hagsp-{uuid.uuid4().hex[:12]}",
                                              username, token))
            await writer.drain()
            first, body = await asyncio.wait_for(read_packet(reader), 15)
            if first >> 4 != _CONNACK or len(body) < 2:
                raise CloudPushError("no_connack")
            if body[1] != 0:
                if body[1] in CONNACK_REFUSED_AUTH:
                    raise _Refused(body[1])
                raise CloudPushError("connack_refused", str(body[1]))
        except BaseException:
            try:
                writer.close()
            except Exception:  # noqa: BLE001 - the error in flight is the one raised
                pass
            raise
        return reader, writer, pin

    async def _session(self) -> None:
        relogged = False
        try:
            reader, writer, pin = await self._connect(fresh=False)
        except _Refused as err:
            relogged = True
            self._log("push_refused", code=err.code,
                      token_expires_in_s=self._expires_in())
            try:
                reader, writer, pin = await self._connect(fresh=True)
            except _Refused as err:
                raise CloudPushError("connack_refused", str(err.code)) from None
        # From `_connect`'s return the writer is this session's: everything
        # from here on is inside the `try`, so a failure before `_listen` (a
        # log front that raises) closes it too (Stage B step 10 verification,
        # F1: it was left open behind `self._writer`).
        try:
            self._writer = writer
            self.sessions += 1
            # Negative `token_expires_in_s` means the broker let a session in
            # on a token already past its `exp`.
            self._log("push_connected", pin=pin, relogged=relogged,
                      session=self.sessions, token_expires_in_s=self._expires_in(),
                      note="listen-only: nothing is published")
            await self._listen(reader, writer)
        finally:
            self._writer = None
            try:
                writer.close()
            except (OSError, RuntimeError):
                pass

    async def _listen(self, reader: asyncio.StreamReader,
                      writer: asyncio.StreamWriter) -> None:
        loop = asyncio.get_running_loop()
        last_heard = loop.time()
        while not self._stopping:
            try:
                first, body = await asyncio.wait_for(read_packet(reader),
                                                     KEEPALIVE_S / 2)
            except TimeoutError:
                if loop.time() - last_heard > KEEPALIVE_S * 1.5:
                    raise CloudPushError("broker_silent",
                                         f"{KEEPALIVE_S * 1.5:.0f}s") from None
                self._send(writer, encode_pingreq())
                await writer.drain()
                continue
            last_heard = loop.time()
            kind = first >> 4
            if kind == _PUBLISH:
                topic, qos, pid, payload = decode_publish(first, body)
                if qos and pid is not None:
                    self._send(writer, encode_puback(pid))
                    await writer.drain()
                self._handle(topic, payload)
            elif kind == _PINGRESP:
                continue
        # stopping: `stop` already sent the DISCONNECT

    def _handle(self, topic: str, payload: bytes) -> None:
        kind = topic.split("/", 1)[0]
        if kind != "user":
            self._log("push_other", topic_kind=kind if kind in TOPIC_KINDS else "other",
                      payload_bytes=len(payload))
            return
        try:
            doc = json.loads(payload)
        except ValueError:
            self._log("push_unparsed", payload_bytes=len(payload))
            return
        self._route(doc, len(payload))


class _Refused(Exception):
    def __init__(self, code: int) -> None:
        super().__init__(code)
        self.code = code
