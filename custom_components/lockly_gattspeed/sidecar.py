"""The GATTspeed Sidecar: an ESPHome board that holds the lock's link for us.

A Sidecar runs `esphome/gattspeed-sidecar.yaml`: a `ble_client` and four
API actions, **not** a Bluetooth proxy. It carries bytes and nothing else --
the credentials, the frames and the encryption all stay in this integration.
This module finds such boards among Home Assistant's ESPHome entries and gives
the link family (`link_sidecar.py` connects through it) a client with the part of
bleak's surface it uses.

**The bytes travel on the ESPHome entry's own API client, never as Home
Assistant actions.** Home Assistant registers each board action as an
`esphome.*` service, and a service call is an event on the bus with its data,
which the recorder stores. Command frames must never reach the database, so
this calls `APIClient.execute_service` directly -- the same call Home
Assistant's ESPHome integration makes inside its own service handler.

**This reads another integration's runtime data** (`entry.runtime_data` of an
`esphome` entry: `client`, `services`, `available`, `device_info`). There is no
public API for it. Every access is guarded: anything missing means "no sidecar",
and the link falls back to Home Assistant's own radios.

Nothing here logs a byte of a frame or a reply. Counts only.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from bleak.exc import BleakError

SIDECAR_PREFIX = "sidecar:"
"""A sidecar's radio source: `sidecar:` + the board's MAC. Home Assistant's
scanner sources are bare MACs, so the prefix keeps the two apart."""

ESPHOME_DOMAIN = "esphome"
ACTIONS = ("lockly_connect", "lockly_write", "lockly_receive", "lockly_disconnect")
CARD_ACTIONS = ("lockly_status", "lockly_reboot",
                "lockly_cancel_result",
                "lockly_enroll_start", "lockly_enroll_wait", "lockly_enroll_cancel",
                "lockly_phones", "lockly_rssi")
"""Optional board actions: per-cancel diagnostics, and the card's signal as the
board hears it, a reboot, pairing a phone, and hearing the household's phones."""

RECEIVE_POLL_MS = 1000
"""How long one `lockly_receive` waits on the board for a notification. The
pump calls it back to back, so this bounds how late a dropped link is noticed,
not how late a reply arrives."""

ACTION_CALL_MS = 30_000
"""ESPHome 2026.9's API server drops an action call this long after it began
(`register_active_action_call`): an answer after it reaches no one. Every wait
the board is asked for fits inside it with room to answer."""

_BOARD_BUDGET_MS = ACTION_CALL_MS - 3_000
"""Hearing plus connecting, at most, in one `lockly_connect`."""

CONNECT_TIMEOUT_MS = 17_000
"""The budget for connecting, for a `connect` asked without one. Every turn of
the radio line asks for its own, and no caller in the link leaves it out
(`const.SIDECAR_TRY_MS` since Step W4).
Measured 2026-09-24: 7-9 s cold before the speed-ups, 0.2-2.1 s after."""

WRITE_TIMEOUT_S = 5.0
"""One `lockly_write` answer (code review 2026-09-24 #2). A write answers in
~0.1 s. The board never answers one whose link dropped mid-write -- ESPHome's
write action stops its chain on the disconnect -- so without a bound of its own
this waited the 30 s default with the operation lock held."""

CALL_SLACK_S = 10.0
"""On top of the board's own wait, for the API round trip."""

TURN_ANSWER_S = 1.0
"""On top of the board's own wait, for its answer to reach us, when the radio
line ends a Sidecar's turn (verification of step 2, 2026-10-08): a board that
has not answered by then is left -- told to let go -- and the next radio has
its turn, where `CALL_SLACK_S` alone kept the whole line waiting 10 s more.
A healthy board answers in about 0.1 s."""


class SidecarError(BleakError):
    """A sidecar action answered `success: false`, or not at all.

    A `BleakError`, so every path in the link family that recovers from a radio
    fault recovers from a sidecar fault the same way.

    `answered` says which: True is the board's own refusal ("lock not heard",
    "busy"), after which it holds nothing of ours. False is no answer -- a
    timeout or the API link failing -- after which it may."""

    def __init__(self, message: str, *, answered: bool = False,
                 result: Any = None) -> None:
        super().__init__(message)
        self.answered = answered
        self.result = result


NOT_THE_BOARDS_FAULT = ("lock not heard", "busy", "connected to a different address",
                        "aborted")
"""Refusals that say nothing about how well the board carries a connection:
the lock was not advertising (out of range, held by something else, being
serviced) or the board is busy with another job. The connect record does not
charge them to the board: a lock that is away for twenty reconnect attempts
would otherwise fill its twenty rows with failures and rank it out for good.
Home Assistant's radios are protected the same way -- they are candidates only
while they hear the lock."""


def boards_fault(err: BaseException) -> bool:
    """Is this failed connect the board's to answer for in the connect record?
    Not an answered refusal in `NOT_THE_BOARDS_FAULT`; anything else -- no
    answer at all included -- is. One rule for real and test connects."""
    return not (getattr(err, "answered", False)
                and any(text in str(err) for text in NOT_THE_BOARDS_FAULT))


def response_body(result: Any) -> Any:
    """The JSON a board action answered with; `{}` when it sent none. Raises
    `ValueError` on a body that is not JSON."""
    return json.loads(getattr(result, "response_data", None) or b"{}")


def is_sidecar(source: str | None) -> bool:
    return bool(source) and source.startswith(SIDECAR_PREFIX)


@dataclass(frozen=True)
class Sidecar:
    """One ESPHome board carrying the four sidecar actions."""

    source: str
    name: str
    available: bool
    client: Any
    services: dict[str, Any]


def find_sidecars(hass: Any) -> list[Sidecar]:
    """Every loaded ESPHome entry whose device has all four sidecar actions."""
    found: list[Sidecar] = []
    for entry in hass.config_entries.async_entries(ESPHOME_DOMAIN):
        data = getattr(entry, "runtime_data", None)
        services = getattr(data, "services", None)
        if not isinstance(services, dict):
            continue
        by_name = {getattr(s, "name", None): s for s in services.values()}
        if not all(action in by_name for action in ACTIONS):
            continue
        info = getattr(data, "device_info", None)
        mac = str(getattr(info, "mac_address", "") or "").upper()
        if not mac:
            continue
        name = (getattr(info, "friendly_name", "") or getattr(info, "name", "")
                or entry.title)
        found.append(Sidecar(
            source=f"{SIDECAR_PREFIX}{mac}",
            name=str(name),
            available=bool(getattr(data, "available", False)),
            client=getattr(data, "client", None),
            services={a: by_name[a] for a in (*ACTIONS, *CARD_ACTIONS) if a in by_name},
        ))
    return found


def sidecar_for(hass: Any, source: str) -> Sidecar | None:
    """The sidecar named by `source`, if its board is loaded and answering."""
    for sidecar in find_sidecars(hass):
        if sidecar.source == source and sidecar.available and sidecar.client is not None:
            return sidecar
    return None


async def execute(sidecar: Sidecar, action: str, data: dict[str, Any], *,
                  want_data: bool = False, timeout: float = 30.0) -> Any:
    """One board action over the ESPHome entry's own API client.

    Raises `SidecarError`: `answered=True` when the board refused, False when
    it did not answer at all."""
    try:
        result = await sidecar.client.execute_service(
            sidecar.services[action], data,
            return_response=want_data, timeout=timeout)
    except BleakError:
        raise
    except Exception as err:  # noqa: BLE001 - the API client's own errors
        raise SidecarError(f"{action}: {type(err).__name__}: {err}") from err
    if result is None:
        raise SidecarError(f"{action}: no answer")
    if not getattr(result, "success", False):
        raise SidecarError(
            f"{action}: {getattr(result, 'error_message', '') or 'refused'}",
            answered=True, result=result)
    return result


class SidecarClient:
    """The part of a bleak client the link family uses, over a Sidecar.

    `start_notify` starts a pump: `lockly_receive` back to back, each
    notification handed to the callback in order. The pump is also how a
    dropped link is noticed: the board says `connected: false`, or stops
    answering, and the disconnected callback runs once -- as bleak's does.

    Every call names this client's lock. A board holding another lock answers
    as if disconnected and leaves that link alone.
    """

    def __init__(self, sidecar: Sidecar, address: str,
                 disconnected_callback: Callable[[Any], None] | None = None,
                 logs: Callable[..., None] | None = None,
                 on_end: Callable[[], None] | None = None) -> None:
        self.sidecar = sidecar
        self.address = address
        self._on_disconnect = disconnected_callback
        self._logs = logs or (lambda *_a, **_k: None)
        self._on_end = on_end
        """Told when a connection to the lock through this board has ended:
        a failed connect, a disconnect, or the link lost (rework #26: the
        card reads the board's counters then). Its owner's; this module does
        not import the card."""
        self._end_told = False
        """Whether `on_end` has been told of this connect attempt's end: once
        per attempt, so a failed connect the link then lets go (`disconnect`,
        the radio line's release of an unanswered or cut try) is one end, not
        two (review of Plan B, 2026-11-17)."""
        self._connected = False
        self._pump: asyncio.Task | None = None
        self._callback: Callable[[Any, bytearray], None] | None = None
        self._write_lock = asyncio.Lock()
        """One `lockly_write` at a time (code review 2026-09-24 #6). ESPHome's
        write action keeps one set of arguments -- the API call id among them
        -- so a second write arriving before the first's GATT answer takes it
        over, and the first call is never answered."""
        self.mtu_size: int | None = None
        """Unknown from here. The board negotiates it (512 on the bench)."""
        # The pump's counts (2026-10-08), for a motor command that gets no
        # reply: what came back from the board while it waited. Counts only.
        self.receives = 0
        """`lockly_receive` calls the board answered."""
        self.notifications = 0
        """Notifications handed on to the link."""
        self.dropped = 0
        """The board's own `dropped` counts, summed."""
        self.last_answer_at: float | None = None
        """Loop time of the last answered `lockly_receive`."""

        self.cancel_context: tuple[str | None, int | None] = (None, None)
        """The radio line's existing connect and try IDs, for records only."""
        self._cancel_jobs: set[asyncio.Task] = set()

    def _cancel_task(self, coroutine: Any) -> asyncio.Task:
        task = asyncio.get_running_loop().create_task(coroutine)
        self._cancel_jobs.add(task)
        task.add_done_callback(self._cancel_jobs.discard)
        return task

    def _cancel_report(self, result: Any) -> None:
        # Capture identity now: a later turn cannot relabel this result.
        context = getattr(self, "cancel_context", (None, None))
        self._cancel_task(self._report_cancel(result, context))

    async def _report_cancel(self, result: Any, context: tuple) -> None:
        outcome, milliseconds = "unknown", None
        try:
            body = response_body(result)
            token = body.get("cancel_id") if isinstance(body, dict) else None
            if type(token) is int and token > 0:
                # Each query answers immediately. Poll only this token,
                # off the connect path, through the board's 500 ms
                # diagnostic limit (network time is additional).
                for poll in range(11):
                    body = response_body(await self._call(
                        "lockly_cancel_result", {"address": self.address, "cancel_id": token},
                        want_data=True))
                    if (not isinstance(body, dict) or body.get("cancel_id") != token
                            or body.get("cancel") != "pending"):
                        break
                    if poll < 10:
                        await asyncio.sleep(0.05)
                if (isinstance(body, dict) and body.get("cancel_id") == token
                        and body.get("cancel") in ("ok", "late", "none")
                        and type(body.get("cancel_ms")) is int and body["cancel_ms"] >= 0):
                    outcome, milliseconds = body["cancel"], body["cancel_ms"]
        except Exception:  # noqa: BLE001 - an unavailable diagnostic is unknown
            pass
        try:
            self._logs("sidecar_cancel_result", connect_id=context[0],
                       **{"try": context[1], "cancel": outcome, "cancel_ms": milliseconds})
        except Exception:  # noqa: BLE001 - logging never decides a connect
            pass

    @property
    def is_connected(self) -> bool:
        return self._connected

    async def _call(self, action: str, data: dict[str, Any], *,
                    want_data: bool = False, timeout: float = 30.0) -> Any:
        return await execute(self.sidecar, action, data,
                             want_data=want_data, timeout=timeout)

    @staticmethod
    def _wait_ms(timeout_ms: int | None) -> int:
        """The connect's wait as the board is asked it, in ms: the connect's
        own (Step W4), within `_BOARD_BUDGET_MS`. It is the board's whole
        wait too.

        No wait to hear the lock first is asked for: every `lockly_connect`
        is sent `hear_ms` 0, which the board does not read. It connects as
        soon as it is asked; only a board that has heard no advert of the lock
        since its boot waits for one, no longer than the connect's own wait."""
        return min(CONNECT_TIMEOUT_MS if timeout_ms is None else timeout_ms,
                   _BOARD_BUDGET_MS)

    def turn_s(self, timeout_ms: int) -> float:
        """By when this board's answer is due, counted from the ask: its own
        wait for `connect(timeout_ms)`, and `TURN_ANSWER_S` for the answer
        to reach us. A board that has not answered by then is cut."""
        return self._wait_ms(timeout_ms) / 1000 + TURN_ANSWER_S

    async def connect(self, timeout_ms: int | None = None, *,
                      cancel: bool = False) -> None:
        """Ask the board to connect at once: `timeout_ms` bounds its try,
        after which it answers "not connected". It is sent `hear_ms` 0, no
        wait to hear the lock first (Step W4; `_wait_ms` says what the board
        makes of it). `cancel` asks the board to end an attempt the
        lock does not answer in its Bluetooth stack, so it hears the phones
        again at once (2026-10-01; on every lock since Step W4)."""
        timeout_ms = self._wait_ms(timeout_ms)
        # The board answers within its own wait, and nothing can answer once
        # ESPHome has dropped the call. A test connect holds the link's
        # connect lock, so a longer wait here is a command kept waiting.
        wait_s = timeout_ms / 1000
        self._end_told = False   # a new attempt: its end is told once
        try:
            await self._call("lockly_connect",
                             {"address": self.address, "timeout_ms": timeout_ms,
                              "hear_ms": 0, "cancel": bool(cancel)},
                             want_data=bool(cancel), timeout=wait_s + CALL_SLACK_S)
        except BaseException as err:
            if (cancel and isinstance(err, SidecarError) and err.answered
                    and str(err).endswith(": not connected")):
                self._cancel_report(err.result)
            self._ended()
            raise
        self._connected = True

    async def write_gatt_char(self, _uuid: Any, data: bytes | bytearray,
                              response: bool = True) -> None:
        """One chunk. The board writes with a response whatever `response`
        says -- the characteristic allows it, and it is the safer of the two.

        Serialised, and bounded by `WRITE_TIMEOUT_S`: see both constants."""
        async with self._write_lock:
            if not self._connected:
                raise SidecarError("lockly_write: not connected")
            try:
                await self._call("lockly_write", {"address": self.address,
                                                  "data": list(bytes(data))},
                                 timeout=WRITE_TIMEOUT_S)
            except SidecarError:
                self._lost("write failed")
                raise

    async def start_notify(self, _uuid: Any,
                           callback: Callable[[Any, bytearray], None]) -> None:
        self._callback = callback
        self._pump = asyncio.get_running_loop().create_task(self._run_pump())

    async def _run_pump(self) -> None:
        try:
            while self._connected:
                result = await self._call(
                    "lockly_receive",
                    {"address": self.address, "timeout_ms": RECEIVE_POLL_MS},
                    want_data=True,
                    timeout=RECEIVE_POLL_MS / 1000 + CALL_SLACK_S)
                if not self._connected:
                    # Lost while this receive was out (a failed write): the
                    # link has moved on, and its next client must not be fed
                    # this one's notifications (code review 2026-09-24 #8).
                    return
                body = response_body(result)
                items = body.get("notifications") or []
                self.receives += 1
                self.last_answer_at = asyncio.get_running_loop().time()
                self.notifications += len(items)
                if body.get("dropped"):
                    self.dropped += int(body["dropped"])
                    self._logs("sidecar_dropped", notifications=int(body["dropped"]))
                for item in items:
                    if self._callback is not None:
                        self._callback(None, bytearray.fromhex(item))
                if body.get("connected") is False:
                    self._lost("board reports the lock disconnected")
                    return
        except asyncio.CancelledError:
            raise
        except Exception as err:  # noqa: BLE001 - a dead pump is a dead link
            self._logs("sidecar_pump_failed", error=type(err).__name__, detail=str(err))
            self._lost("receive failed")

    def _lost(self, why: str) -> None:
        """The link is gone. Tell the owner once, as bleak would, and stop the
        pump: nothing it collects from here on belongs to a live link."""
        if not self._connected:
            return
        self._connected = False
        pump = self._pump
        if pump is not None and pump is not asyncio.current_task():
            pump.cancel()
        self._logs("sidecar_lost", reason=why)
        if self._on_disconnect is not None:
            self._on_disconnect(self)
        self._ended()

    def _ended(self) -> None:
        """Tell the owner a connection through this board has ended
        (`on_end`), once per connect attempt (`_end_told`). Never raises: the
        owner's failing is not the link's."""
        if self._on_end is None or self._end_told:
            return
        self._end_told = True
        try:
            self._on_end()
        except Exception:  # noqa: BLE001 - the card is not the link's to break
            pass

    def counts(self) -> dict[str, Any]:
        """The pump's counts now: `receives`, `notifications`, `dropped` and
        `last_answer_at`."""
        return {"receives": self.receives, "notifications": self.notifications,
                "dropped": self.dropped, "last_answer_at": self.last_answer_at}

    async def disconnect(self, *, cancel: bool = False) -> bool:
        """`cancel`: a connect still pending on the board is ended in its
        stack rather than left to drop when the lock answers (Apple Home
        locks, 2026-10-01)."""
        pump, self._pump = self._pump, None
        current = asyncio.current_task()
        if pump is not None and pump is not current:
            pump.cancel()
            try:
                await pump
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        was = self._connected
        self._connected = False
        try:
            result = await self._call("lockly_disconnect",
                                      {"address": self.address, "timeout_ms": 5000,
                                       "cancel": bool(cancel)},
                                      want_data=bool(cancel), timeout=5 + CALL_SLACK_S)
        except SidecarError as err:
            if cancel:
                self._cancel_report(err.result)
            raise
        else:
            if cancel:
                self._cancel_report(result)
        finally:
            if was and self._on_disconnect is not None:
                self._on_disconnect(self)
            self._ended()
        return True
