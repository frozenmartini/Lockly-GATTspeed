"""One listen-only connection to Google's push server, and the supervisor that replaces it.

Firebase Cloud Messaging delivers a push over one TLS socket to Google's MCS
server. `FcmClient` is one such connection: it logs in with Google's pair,
answers the server's heartbeats, sends its own after a silence, decrypts each
data message and hands it on, then acknowledges it. It sends only a login,
heartbeats and acknowledgements. A connection that ends is not reopened by the
client: `FcmSupervisor` starts a new client after its wait.

The connection is adapted from the firebase-messaging project's client, and
the supervisor from rework #49's bench watcher, which wrapped that client. The
firebase-messaging project (https://github.com/sdb9696/firebase-messaging)
carries this notice:

    MIT License

    Copyright (c) 2017 Matthieu Lemoine
    Copyright (c) 2023 Steven Beth

    Permission is hereby granted, free of charge, to any person obtaining a copy
    of this software and associated documentation files (the "Software"), to deal
    in the Software without restriction, including without limitation the rights
    to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
    copies of the Software, and to permit persons to whom the Software is
    furnished to do so, subject to the following conditions:

    The above copyright notice and this permission notice shall be included in all
    copies or substantial portions of the Software.

    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
    IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
    FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
    AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
    LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
    OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
    SOFTWARE.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
import itertools
import json
import logging
import ssl
import time
from typing import Any

from . import fcm_crypto, fcm_wire

_LOGGER = logging.getLogger(__name__)

_LOGINS = itertools.count(1)
"""Every client's number, across every supervisor in this process: a
listener stopped and started again never repeats a number, so a count kept
across the restart can tell (`FcmSupervisor.login_generation`, rework #66)."""

MCS_HOST = "mtalk.google.com"
MCS_PORT = 5228
CHROME_VERSION = "94.0.4606.51"
"""The login's id, as the firebase-messaging project sends it."""

SERVER_HEARTBEAT_MS = 10_000
"""The heartbeat interval the login asks of the server."""

CLIENT_HEARTBEAT_S = 20.0
"""Silence from the server for this long: send a heartbeat ping."""

HEARTBEAT_ACK_S = 5.0
"""After that ping, nothing from the server for this long ends the connection."""

MONITOR_S = 1.0
"""How often the client checks for that silence."""

TICK_S = 1.0
"""How often the supervisor looks at its client."""

STALE_S = 60.0
"""Logged in, but nothing from the server for this long: replace the client."""

NOT_UP_S = 240.0
"""Not logged in for this long: replace the client."""

BACKOFF_FIRST_S = 5.0
"""The first wait before a new client; it doubles after each client."""

BACKOFF_MAX_S = 300.0
"""The longest wait before a new client."""

STABLE_S = 600.0
"""A client that ran this long sets the wait back to the first one."""

ALIVE_S = 1800.0
"""How often the supervisor writes its counts."""

# Every one is read at its use, never bound as a default, so a test shrinks it.


@dataclass(frozen=True, repr=False)
class Credentials:
    """Google's pair and the web-push keys: what listening and decrypting need. Never printed."""

    android_id: int
    security_token: int
    private_b64: str
    secret_b64: str

    def __repr__(self) -> str:
        return "Credentials(<hidden>)"


OnPush = Callable[[dict[str, Any] | None, str, str, int | None], None]
"""(payload: the decrypted JSON object or None, decrypt: "ok" or "failed",
persistent id, sent: the server's send time in ms or None)."""

Connect = Callable[[str, int], Awaitable[tuple[asyncio.StreamReader, asyncio.StreamWriter]]]


async def _open(host: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """TLS to Google's push server. The context is built in the executor, as
    the firebase-messaging project builds it, because building it blocks."""
    loop = asyncio.get_running_loop()
    context = await loop.run_in_executor(None, ssl.create_default_context)
    return await asyncio.open_connection(host, port, ssl=context)


class _SendFailed(Exception):
    """A write to the socket raised; carries the class name of what it raised."""

    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.name = name


class FcmClient:
    """One connection to Google's push server, from connect to its end."""

    def __init__(
        self,
        credentials: Credentials,
        on_push: OnPush,
        log: Callable[..., None],
        persistent_ids: list[str],
        *,
        connect: Connect | None = None,
        down_since: float | None = None,
    ) -> None:
        self._credentials = credentials
        self._on_push = on_push
        self._log = log
        self._pids = persistent_ids
        self._connect = connect if connect is not None else _open
        self._down_since = down_since
        self.logged_in = False
        self.last_server_msg: float | None = None
        self.up_since: float | None = None
        self.pushes = 0
        self.pings_out = 0
        self.acks_in = 0
        self._received = 0
        self._reported = -1
        self._writer: asyncio.StreamWriter | None = None
        self._task: asyncio.Task[Any] | None = None
        self._tasks: tuple[asyncio.Task[Any], ...] = ()
        self._closing = False

    async def run(self) -> str:
        """One connection. Returns its `fcm_disconnect` reason; raises only `CancelledError`."""
        self._task = asyncio.current_task()
        try:
            if self._closing:
                raise asyncio.CancelledError
            reason, error = await self._connection()
        except asyncio.CancelledError:
            if not self._closing:
                self._end_tasks()
                self._close_writer()
                raise
            reason, error = "closed", None
        self._end_tasks()
        self._close_writer()
        up_s = None
        if self.up_since is not None:
            up_s = round(time.monotonic() - self.up_since, 1)
        if error is None:
            self._log("fcm_disconnect", reason=reason, was_logged_in=self.logged_in, up_s=up_s)
        else:
            self._log(
                "fcm_disconnect",
                reason=reason,
                was_logged_in=self.logged_in,
                up_s=up_s,
                error=error,
            )
        return reason

    def close(self) -> None:
        """End `run()` with "closed", a connect or a read that hangs included. Idempotent."""
        if self._closing:
            return
        self._closing = True
        self._close_writer()
        task = self._task
        if task is not None and not task.done():
            task.cancel()

    # -- the connection --------------------------------------------------------

    async def _connection(self) -> tuple[str, str | None]:
        try:
            reader, self._writer = await self._connect(MCS_HOST, MCS_PORT)
        except Exception as err:  # noqa: BLE001 - run() never raises but CancelledError
            return "connect_failed", type(err).__name__
        creds = self._credentials
        request = fcm_wire.login_request(
            android_id=creds.android_id,
            security_token=creds.security_token,
            chrome_version=CHROME_VERSION,
            persistent_ids=list(self._pids),
            heartbeat_ms=SERVER_HEARTBEAT_MS,
        )
        try:
            await self._send(fcm_wire.TAG_LOGIN_REQUEST, request, first=True)
        except _SendFailed as err:
            return "send_error", err.name
        reading = asyncio.create_task(self._read_loop(reader))
        monitor = asyncio.create_task(self._monitor())
        self._tasks = (reading, monitor)
        done, _ = await asyncio.wait(self._tasks, return_when=asyncio.FIRST_COMPLETED)
        return (reading if reading in done else monitor).result()

    def _end_tasks(self) -> None:
        for task in self._tasks:
            task.cancel()

    def _close_writer(self) -> None:
        writer = self._writer
        if writer is None:
            return
        try:
            writer.close()
        except Exception:  # noqa: BLE001 - closing is best effort
            pass

    async def _send(self, tag: int, payload: bytes, *, first: bool = False) -> None:
        writer = self._writer
        try:
            writer.write(fcm_wire.packet(tag, payload, first=first))
            await writer.drain()
        except Exception as err:  # noqa: BLE001 - every failed write is a send_error
            raise _SendFailed(type(err).__name__) from None

    def _stream_id(self) -> int | None:
        """The received count, only when it moved since it was last reported."""
        if self._reported == self._received:
            return None
        self._reported = self._received
        return self._received

    async def _read_loop(self, reader: asyncio.StreamReader) -> tuple[str, str | None]:
        packets = fcm_wire.PacketReader(reader)
        while True:
            try:
                tag, payload = await packets.read()
            except (asyncio.IncompleteReadError, EOFError, OSError) as err:
                return "read_error", type(err).__name__
            except Exception as err:  # noqa: BLE001 - a packet that cannot be read
                return "message_error", type(err).__name__
            self.last_server_msg = time.monotonic()
            self._received += 1
            try:
                end = await self._handle(tag, payload)
            except _SendFailed as err:
                return "send_error", err.name
            except Exception as err:  # noqa: BLE001 - a packet that cannot be read
                return "message_error", type(err).__name__
            if end is not None:
                return end, None

    async def _handle(self, tag: int, payload: bytes) -> str | None:
        """Act on one packet; returns the reason when it ends the connection."""
        if tag == fcm_wire.TAG_LOGIN_RESPONSE:
            result = fcm_wire.login_response(payload)
            if result.refused:
                self._log(
                    "fcm_login_refused",
                    code=result.error_code,
                    message_len=len(result.error_message or ""),
                )
                return "login_refused"
            now = time.monotonic()
            self.logged_in = True
            self.up_since = now
            self._pids.clear()
            downtime_s = None
            if self._down_since is not None:
                downtime_s = round(now - self._down_since, 1)
            skew = None
            if result.server_timestamp:
                skew = round(time.time() * 1000 - result.server_timestamp)
            self._log(
                "fcm_connected",
                downtime_s=downtime_s,
                server_heartbeat_ms=result.heartbeat_ms,
                server_clock_skew_ms=skew,
            )
        elif tag == fcm_wire.TAG_HEARTBEAT_PING:
            await self._send(fcm_wire.TAG_HEARTBEAT_ACK, fcm_wire.heartbeat_ack(self._stream_id()))
        elif tag == fcm_wire.TAG_HEARTBEAT_ACK:
            self.acks_in += 1
        elif tag == fcm_wire.TAG_DATA_MESSAGE:
            await self._data_message(fcm_wire.data_message(payload))
        elif tag == fcm_wire.TAG_CLOSE:
            return "server_close"
        return None

    async def _data_message(self, msg: fcm_wire.DataMessage) -> None:
        """Hand a push on, then acknowledge it, whatever the decrypt or the hand-on did."""
        app_data = msg.app_data
        if app_data.get("message_type") != "deleted_messages":
            decrypt = "failed"
            payload: dict[str, Any] | None = None
            if "crypto-key" in app_data and "encryption" in app_data and msg.raw_data:
                try:
                    plain = fcm_crypto.decrypt(
                        msg.raw_data,
                        dh_b64=fcm_crypto.header_value(app_data["crypto-key"], "dh"),
                        salt_b64=fcm_crypto.header_value(app_data["encryption"], "salt"),
                        private_b64=self._credentials.private_b64,
                        secret_b64=self._credentials.secret_b64,
                    )
                except fcm_crypto.DecryptError:
                    pass
                else:
                    decrypt = "ok"
                    try:
                        value = json.loads(plain)
                    except ValueError:
                        value = None
                    if isinstance(value, dict):
                        payload = value
            try:
                self._on_push(payload, decrypt, msg.persistent_id, msg.sent)
            except Exception as err:  # noqa: BLE001 - the push is acked all the same
                _LOGGER.warning("Cloud Notifications push not handed on: %s", type(err).__name__)
            self.pushes += 1
        self._pids.append(msg.persistent_id)
        await self._send(fcm_wire.TAG_IQ_STANZA, fcm_wire.selective_ack([msg.persistent_id]))

    async def _monitor(self) -> tuple[str, str | None]:
        """Ping after a silence; end the connection if nothing follows the ping."""
        while True:
            await asyncio.sleep(MONITOR_S)
            if not self.logged_in or self.last_server_msg is None:
                continue
            if time.monotonic() - self.last_server_msg <= CLIENT_HEARTBEAT_S:
                continue
            received = self._received
            try:
                await self._send(fcm_wire.TAG_HEARTBEAT_PING, fcm_wire.heartbeat_ping(self._stream_id()))
            except _SendFailed as err:
                return "send_error", err.name
            self.pings_out += 1
            await asyncio.sleep(HEARTBEAT_ACK_S)
            if self._received == received:
                return "no_heartbeat_ack", None


class FcmSupervisor:
    """One `FcmClient` at a time, replaced when it ends, goes quiet or never logs in.

    It owns the list of persistent ids received since the last good login and
    the time the last logged-in client went down, and hands both to each new
    client. Between clients it waits: 5 s at first, doubling to 300 s, and back
    to 5 s after a client that ran 600 s.
    """

    def __init__(
        self,
        credentials: Credentials,
        on_push: OnPush,
        log: Callable[..., None],
        *,
        connect: Connect | None = None,
    ) -> None:
        self._credentials = credentials
        self._on_push = on_push
        self._log = log
        self._connect = connect
        self._pids: list[str] = []
        self._down_since: float | None = None
        self._client: FcmClient | None = None
        self._stop = asyncio.Event()
        self._last_alive = 0.0
        self._done_counts = (0, 0, 0)
        self._alive_counts = (0, 0, 0)
        self._ends = 0
        self._login_no = 0
        """The current client's number (`_LOGINS`): each client logs in at
        most once, so it numbers the logins (`login_generation`, rework #66)."""

    @property
    def logged_in(self) -> bool:
        """The current client's `logged_in`; False between clients."""
        client = self._client
        return client is not None and client.logged_in

    @property
    def login_generation(self) -> int | None:
        """Which login is up: the current client's number while it is logged
        in, else None. A drop and a new login give a new number, so a count
        kept across them can tell (rework #66)."""
        return self._login_no if self.logged_in else None

    def stop(self) -> None:
        """End `run()` soon, closing the current client. Idempotent."""
        self._stop.set()

    async def run(self) -> None:
        """Run clients until `stop()`; raises only `CancelledError`."""
        self._last_alive = time.monotonic()
        wait = BACKOFF_FIRST_S
        while not self._stop.is_set():
            client = FcmClient(
                self._credentials,
                self._on_push,
                self._log,
                self._pids,
                connect=self._connect,
                down_since=self._down_since,
            )
            self._client = client
            self._login_no = next(_LOGINS)
            task = asyncio.create_task(client.run())
            started = time.monotonic()
            try:
                try:
                    why = await self._watch(client, task)
                except Exception as err:  # noqa: BLE001 - run() never raises but CancelledError
                    _LOGGER.warning("Cloud Notifications listener error: %s", type(err).__name__)
                    why = "ended"
                if not task.done():
                    client.close()
                await task
            except asyncio.CancelledError:
                task.cancel()
                self._client = None
                raise
            self._client = None
            self._done_counts = self._counts(client)
            if client.logged_in:
                self._down_since = time.monotonic()
            if why is None:
                return
            ran = time.monotonic() - started
            if ran >= STABLE_S:
                wait = BACKOFF_FIRST_S
            self._ends += 1
            self._log("fcm_client_end", why=why, ran_s=round(ran, 1), wait_s=wait)
            try:
                await asyncio.wait_for(self._stop.wait(), wait)
            except TimeoutError:
                pass
            wait = min(wait * 2, BACKOFF_MAX_S)

    async def _watch(self, client: FcmClient, task: asyncio.Task[str]) -> str | None:
        """Why this client should be replaced; None when `stop()` was called."""
        not_up_since = time.monotonic()
        while True:
            try:
                await asyncio.wait_for(self._stop.wait(), TICK_S)
            except TimeoutError:
                pass
            else:
                return None
            now = time.monotonic()
            if task.done():
                return "ended"
            if client.logged_in:
                not_up_since = now
                if client.last_server_msg is not None and now - client.last_server_msg > STALE_S:
                    return "stale"
            elif now - not_up_since > NOT_UP_S:
                return "not_logged_in"
            if now - self._last_alive >= ALIVE_S:
                self._last_alive = now
                self._alive(client, now)

    def _counts(self, client: FcmClient) -> tuple[int, int, int]:
        done = self._done_counts
        return (
            done[0] + client.pushes,
            done[1] + client.pings_out,
            done[2] + client.acks_in,
        )

    def _alive(self, client: FcmClient, now: float) -> None:
        """The supervisor's counts since its last `fcm_alive`."""
        counts = self._counts(client)
        last = self._alive_counts
        self._alive_counts = counts
        ends, self._ends = self._ends, 0
        up_s = None
        if client.logged_in and client.up_since is not None:
            up_s = round(now - client.up_since, 1)
        self._log(
            "fcm_alive",
            logged_in=client.logged_in,
            up_s=up_s,
            pushes=counts[0] - last[0],
            pings_out=counts[1] - last[1],
            acks_in=counts[2] - last[2],
            ends=ends,
        )
