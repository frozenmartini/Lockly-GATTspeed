"""Which radio carries the link -- decided here, not by signal strength.

**Why this module exists.** Home Assistant replaces bleak's client with
habluetooth's `HaBleakClientWrapper`, and that wrapper routes every connect
itself: it takes only the **address** from the `BLEDevice` it is handed, ranks
every connectable scanner that can hear it by RSSI -- less penalties for
connections in progress, earlier failures and a last free slot -- and connects
through the winner. Which scanner's `BLEDevice` we pass changes nothing.

The wrapper has one seam for choosing: `_async_get_best_available_backend_and_device`,
which picks the scanner. The subclass built here overrides only that.

**Every connect goes round the radio line** (owner, 2026-10-08 evening,
`link_radio_line.py`): each radio in it is asked in turn, pinned here --
`routed_client_class(radio, exclude=every other radio)` -- so the wrapper
routes the turn through that radio whenever it can hear the lock and has a
slot, whatever the signal says. When it cannot -- offline, rebooting, deaf to
the lock, or full -- the client falls back to the wrapper's own choice among
the radios not excluded; every other radio being excluded, that finds nothing
and the turn fails, and the line's next turn is the way out. The tail of the
line is Home Assistant's own choice: `routed_client_class(None, exclude=…)`,
its ranking unchanged over the radios not yet asked.

Either way the client records the route it actually took (`Route`), so the
link can say which radio it is on instead of guessing, and every attempt
(`Attempt`), so a failed connect can be charged to the radios that carried it
(`attempts_of`).

**This leans on a private method of habluetooth.** There is no public way to
choose the radio. `pin_supported()` checks the seam is still there, and the
link says so loudly if a Home Assistant update ever removes it, rather than
silently going back to routing by signal.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any

from .const import PROXY_CUT_FROM

_SEAM = "_async_get_best_available_backend_and_device"
_BACKEND_FOR = "_async_get_backend_for_ble_device"


@dataclass(frozen=True)
class Route:
    """The radio one connect attempt actually went through."""

    source: str
    name: str
    kind: str | None = field(default=None, compare=False, kw_only=True)
    """`local` (Home Assistant's own adapter or a USB dongle) or `proxy` (an
    ESPHome Bluetooth proxy): see `radio_kind`. None for a GATTspeed Sidecar,
    which is not one of Home Assistant's radios."""


def _mac(value: Any) -> str:
    """A MAC address as twelve upper-case hex digits, separators dropped."""
    return re.sub(r"[^0-9A-F]", "", str(value or "").upper())


def _release(version: Any) -> tuple[int, int, int] | None:
    """`2026.10.0` as `(2026, 10, 0)`, and a beta, release candidate or dev
    build as the release it leads to: `2026.10.0b1`, `2026.10.0rc1` and
    `2026.10.0-dev` are `(2026, 10, 0)` (Step W4, W4-05). The owner: "all
    proxy with esphome 2026.10 beta" -- the fix a cut needs (esphome#19859) is
    in 2026.10.0b1 and in `dev`, so such a proxy is cut like 2026.10.0.
    `2026.9.1` reads as itself, older than 2026.10.0; anything else it cannot
    read (`""`, `unknown`) is None."""
    found = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:b\d+|rc\d+|-dev)?",
                         str(version or "").strip())
    return tuple(int(part) for part in found.groups()) if found else None  # type: ignore[return-value]


def proxy_cuts(hass: Any, source: str | None, cut_from: str = PROXY_CUT_FROM) -> bool:
    """Can a try through this ESPHome proxy be cut from Home Assistant's side?

    Only from ESPHome `cut_from` (2026.10.0) on, where the proxy really ends a
    connect it is told to give up (esphome#19859). On 2026.9.1 the disconnect
    is only scheduled on the board and repeated cuts jam it (esphome#19858),
    so its try is left to run out (owner, 2026-10-08 evening: the house's
    proxies stay as they are until 2026.10.0).

    The proxy is found the way `sidecar.find_sidecars` finds a board: each
    loaded ESPHome entry's `device_info`, matched on its
    `bluetooth_mac_address` (the remote scanner's source), read for
    `esphome_version`. A beta or dev build of 2026.10.0 or later counts as
    that release (`_release`, Step W4). Unknown, unreadable, or a version that
    cannot be read is **not** cuttable. Never raises."""
    want = _mac(source)
    need = _release(cut_from)
    if not want or need is None:
        return False
    try:
        entries = list(hass.config_entries.async_entries("esphome"))
    except Exception:  # noqa: BLE001 - unknown is "not cuttable"
        return False
    for entry in entries:
        info = getattr(getattr(entry, "runtime_data", None), "device_info", None)
        if info is None or _mac(getattr(info, "bluetooth_mac_address", "")) != want:
            continue
        have = _release(getattr(info, "esphome_version", None))
        return have is not None and have >= need
    return False


@dataclass(frozen=True)
class Attempt:
    """One connect attempt: the radio it went through, and when."""

    source: str
    started: float
    """`time.monotonic()` at the routing decision that began it."""


def radio_kind(scanner: Any) -> str:
    """`proxy` for one of habluetooth's remote scanners (an ESPHome Bluetooth
    proxy), `local` otherwise (the host's own adapter, a USB dongle).

    The two are left differently when a turn ends (`link_connect.py`): a
    local try is cancelled, which BlueZ turns into a clean cancel of the
    pending connect; a proxy's is cut only from ESPHome 2026.10.0 on
    (`proxy_cuts`), because 2026.9.1 only schedules that disconnect and
    repeated cuts jam the board (esphome#19858). Read from the class
    hierarchy by name, so the real habluetooth and the test stand-in answer
    alike without importing either here.
    """
    for cls in type(scanner).__mro__:
        if cls.__name__ == "BaseHaRemoteScanner":
            return "proxy"
    return "local"


class _Excluding:
    """The manager as the wrapper's ranking sees it, minus some radios.

    Home Assistant's own pick among the radios that are left (owner,
    2026-10-08: "straight to Home Assistant's own pick") -- its ranking
    runs unchanged over a smaller list. Everything but the one lookup is the
    real manager's."""

    def __init__(self, manager: Any, exclude: frozenset[str]) -> None:
        self._manager = manager
        self._exclude = exclude

    def async_scanner_devices_by_address(self, address: str, connectable: bool) -> Any:
        return [d for d in self._manager.async_scanner_devices_by_address(address, connectable)
                if d.scanner.source not in self._exclude]

    def __getattr__(self, name: str) -> Any:
        return getattr(self._manager, name)


def attempts_of(err: BaseException | None) -> list[Attempt] | None:
    """The attempts a routed client made before `err`, or None when no routed
    client was involved. `establish_connection` raises its own error from the
    last attempt's, so the list is looked for down the cause chain."""
    seen = 0
    while err is not None and seen < 8:
        found = getattr(err, "lockly_attempts", None)
        if found is not None:
            return list(found)
        err = err.__cause__ or err.__context__
        seen += 1
    return None


def _wrapper_base() -> type:
    """The class Home Assistant would have connected with, if it is a wrapper.

    That is `bleak_retry_connector.BleakClientWithServiceCache`, **looked up
    now**: Home Assistant swaps it for habluetooth's service-cache wrapper when
    bluetooth starts, and `establish_connection` checks `isinstance` against
    that same module attribute before clearing a stale services cache.
    Subclassing the bare wrapper would silently lose that recovery.
    """
    import bleak_retry_connector
    from habluetooth import HaBleakClientWrapper

    patched = bleak_retry_connector.BleakClientWithServiceCache
    if isinstance(patched, type) and issubclass(patched, HaBleakClientWrapper):
        return patched
    return HaBleakClientWrapper


def pin_supported(base: type | None = None) -> bool:
    """Does this habluetooth still have the seam the pin overrides?"""
    base = base or _wrapper_base()
    return callable(getattr(base, _SEAM, None)) and callable(
        getattr(base, _BACKEND_FOR, None)
    )


_CLASSES: dict[tuple[type, str | None, frozenset[str]], type] = {}


def routed_client_class(preferred_source: str | None,
                        base: type | None = None, *,
                        exclude: frozenset[str] = frozenset()) -> type:
    """A client class that records its route, and honours `preferred_source`.

    `preferred_source=None` is Home Assistant's own choice, only recorded.
    **Every turn of the radio line is a client
    of this class** (owner, 2026-10-08 evening, `link_radio_line.py`): one
    `establish_connection` with `max_attempts=1`, pinned to its radio with
    every other radio in `exclude`, so the wrapper cannot route it elsewhere;
    the line's tail is `preferred_source=None` with the radios already asked
    in `exclude`, Home Assistant's own ranking over what is left. The pin
    itself is unchanged: a radio that can hear the lock and has a slot is
    routed to whatever the signals say. One class per (base, source,
    exclude), so repeated connects do not mint a new type each time.

    A client of this class takes one more keyword, `lockly_try`: an object
    whose `routed(route)` is called at every routing decision, so the link
    knows which radio a try is on while it is still running.
    """
    base = base or _wrapper_base()
    exclude = frozenset(exclude)
    key = (base, preferred_source, exclude)
    if key in _CLASSES:
        return _CLASSES[key]

    class RoutedClient(base):  # type: ignore[misc, valid-type]
        lockly_preferred_source = preferred_source

        lockly_exclude = exclude

        def __init__(self, address_or_ble_device: Any, *args: Any,
                     **kwargs: Any) -> None:
            self.lockly_try = kwargs.pop("lockly_try", None)
            super().__init__(address_or_ble_device, *args, **kwargs)
            self.lockly_address: str = str(
                getattr(address_or_ble_device, "address", address_or_ble_device)
            )
            self.lockly_route: Route | None = None
            """Rewritten on every attempt: `establish_connection` reuses one
            client across retries, so after a success this is the attempt
            that succeeded."""
            self.lockly_attempt_started: float | None = None
            """When the latest attempt began (`time.monotonic()`)."""
            self.lockly_attempts: list[Attempt] = []
            """Every attempt, in order: the last one is the one that won, or
            the last that failed. Attached to an error this client raises, so
            a failed connect can be charged to the radios that carried it."""

        def _async_get_best_available_backend_and_device(self, manager: Any) -> Any:
            chosen = self.lockly_preferred_source
            self.lockly_attempt_started = time.monotonic()
            if chosen and chosen in self.lockly_exclude:
                chosen = None
            if self.lockly_exclude:
                manager = _Excluding(manager, self.lockly_exclude)
            if chosen:
                for device in manager.async_scanner_devices_by_address(
                    self.lockly_address, True
                ):
                    if device.scanner.source != chosen:
                        continue
                    backend = getattr(self, _BACKEND_FOR)(
                        manager, device.scanner, device.ble_device
                    )
                    if backend is not None:
                        self.lockly_route = Route(
                            backend.scanner.source, backend.scanner.name,
                            kind=radio_kind(backend.scanner),
                        )
                        self._lockly_attempted()
                        return backend
                    break
            # Raises BleakError when nothing can connect at all, exactly as
            # it would have without us; establish_connection retries that.
            self.lockly_route = None
            backend = super()._async_get_best_available_backend_and_device(manager)
            self.lockly_route = Route(
                backend.scanner.source, backend.scanner.name,
                kind=radio_kind(backend.scanner),
            )
            self._lockly_attempted()
            return backend

        def _lockly_attempted(self) -> None:
            route = self.lockly_route
            if route is not None and self.lockly_attempt_started is not None:
                self.lockly_attempts.append(
                    Attempt(route.source, self.lockly_attempt_started))
            if route is not None and self.lockly_try is not None:
                try:
                    self.lockly_try.routed(route)
                except Exception:  # noqa: BLE001 - a record must never stop a connect
                    pass

        async def connect(self, *args: Any, **kwargs: Any) -> Any:
            try:
                return await super().connect(*args, **kwargs)
            except Exception as err:  # noqa: BLE001 - re-raised, never swallowed
                try:
                    err.lockly_attempts = list(self.lockly_attempts)  # type: ignore[attr-defined]
                except AttributeError:
                    pass
                raise

    RoutedClient.__name__ = RoutedClient.__qualname__ = "LocklyRoutedClient"
    _CLASSES[key] = RoutedClient
    return RoutedClient
