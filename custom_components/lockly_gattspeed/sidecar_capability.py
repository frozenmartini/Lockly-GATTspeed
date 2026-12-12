"""What a GATTspeed Sidecar has said it is, on its current connection.

Auto Unlock may only run through a Sidecar that is online, serves the lock,
and has said -- on the connection it has now -- that it is a lock board on
firmware new enough to be trusted with it (release cut, Step G; owner,
2026-10-11: guardrails, not separation). This file keeps that evidence and
the rules it is judged by. It asks the board nothing: the card's existing
exchanges (`lockly_rssi` every second; `lockly_status` once per board
connection and after each connection to the lock through the board, rework
#26) bring the role and the version, and the card hands them here.

**Evidence lives and dies with the connection.** The board's ESPHome runtime,
its API client and its `device_info` are the connection's identity -- Home
Assistant keeps the first two across a reconnect but makes a new
`device_info` at every connect (`entry_data.py`, `async_on_connect`), so a
reconnect nobody watched is still visible from memory (review fix P3-3,
2026-10-13). A new object for any of the three, the board reported
unavailable, a required action gone from the board, or the card's unload
starts a new *generation*, and everything learned on the old one is cleared. A reply asked for on an old generation is dropped
when it lands. Within one generation every field has a request revision, so
an older reply cannot overwrite a newer observation or an invalidation
(CONTRACT § 3). The saved `board_role` option is a display and configuration
hint and is never evidence.

Nothing here is a timeout, a retry or a board round trip: a reader of this
record reads memory.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .sidecar import ACTIONS, ESPHOME_DOMAIN, SIDECAR_PREFIX

ROLE_LOCK = "lock"
"""The role of a board that serves a lock, as it says it in `lockly_rssi`."""

MIN_VERSION = (2026, 11, 17, 1)
"""The oldest Sidecar firmware Auto Unlock accepts: the first told its lock
with its phones (`lockly_phones`' `lock`, rework #26, 2026-11-17). A board not
yet reflashed is refused, with no fallback (the owner's decision 5)."""

REQUIRED_ACTIONS = (*ACTIONS, "lockly_rssi", "lockly_status")
"""The board actions a Sidecar must carry to be admitted: the four of the
link, and the two that bring the evidence."""

_VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+")
"""Exactly four dot-separated ASCII decimal components, nothing else: no
sign, no whitespace, no suffix. `str.isdigit` is wider (Unicode digits), so a
character class is used."""

NOT_ENABLED = "not_enabled"
NO_SIDECAR = "no_sidecar"
SIDECAR_OFFLINE = "sidecar_offline"
ROLE_UNKNOWN = "sidecar_role_unknown"
WRONG_ROLE = "sidecar_wrong_role"
VERSION_UNKNOWN = "sidecar_version_unknown"
VERSION_INVALID = "sidecar_version_invalid"
VERSION_OLD = "sidecar_version_old"

REASONS = (NOT_ENABLED, NO_SIDECAR, SIDECAR_OFFLINE, ROLE_UNKNOWN, WRONG_ROLE,
           VERSION_UNKNOWN, VERSION_INVALID, VERSION_OLD)
"""Every reason `auto_unlock_reason` can give, in its order of precedence."""


def parse_version(value: Any) -> tuple[int, int, int, int] | None:
    """`"2026.10.4.2"` as `(2026, 10, 4, 2)`; None for anything that is not a
    string of exactly four dot-separated decimal components. Compared as
    numbers, never as text: `.10` is newer than `.2`."""
    if not isinstance(value, str) or _VERSION.fullmatch(value) is None:
        return None
    a, b, c, d = (int(part) for part in value.split("."))
    return a, b, c, d


def version_reason(value: Any) -> str | None:
    """Why a firmware version is not accepted, or None when it is: absent
    (`sidecar_version_unknown`), not a proper version
    (`sidecar_version_invalid`), or older than `MIN_VERSION`
    (`sidecar_version_old`)."""
    if value is None:
        return VERSION_UNKNOWN
    parsed = parse_version(value)
    if parsed is None:
        return VERSION_INVALID
    if parsed < MIN_VERSION:
        return VERSION_OLD
    return None


def role_reason(role: Any) -> str | None:
    """Why a role is not accepted, or None when it is `lock`: no explicit role
    on this connection (`sidecar_role_unknown`; a board too old to say is
    unknown, never `lock`) or another role (`sidecar_wrong_role`)."""
    if role is None:
        return ROLE_UNKNOWN
    if role != ROLE_LOCK:
        return WRONG_ROLE
    return None


def canonical_source(source: Any) -> str | None:
    """A board's source as `sidecar:<MAC>`: a `sidecar:` name as it is;
    anything else None."""
    if not isinstance(source, str) or not source:
        return None
    return source if source.startswith(SIDECAR_PREFIX) else None


# ── The connection, read now ───────────────────────────────────────────────


@dataclass(frozen=True)
class Runtime:
    """The ESPHome runtime of one board, as it is in memory at this moment."""

    data: Any
    """The ESPHome entry's `runtime_data`: kept across reconnects."""
    client: Any
    """Its API client; None while the board is not connected."""
    available: bool
    actions: frozenset[str]
    """The board's actions, by name."""
    device_info: Any = None
    """The runtime's `device_info` object: Home Assistant makes a new one at
    every connect, so its identity tells one connection from the next even
    when `data` and `client` are the same objects (review fix P3-3)."""

    @property
    def identity(self) -> tuple[Any, Any, Any]:
        """The three objects that are this connection."""
        return self.data, self.client, self.device_info

    @property
    def online(self) -> bool:
        return self.available and self.client is not None

    @property
    def complete(self) -> bool:
        """Every action Auto Unlock's admission requires is on the board."""
        return all(action in self.actions for action in REQUIRED_ACTIONS)

    @property
    def usable(self) -> bool:
        return self.online and self.complete


def esphome_runtime(hass: Any, source: str) -> Runtime | None:
    """The loaded ESPHome entry's runtime for the board at `source`, read
    from Home Assistant's memory now; None when there is none. Never asks
    the board anything, and never raises: a runtime that cannot be read is
    no runtime.

    Bound to the real `ConfigEntryState.LOADED` Enum (house check,
    2026-10-11: a string never equals it). An entry that reports no state at
    all is taken as loaded, as `_RadioWatch` does."""
    from homeassistant.config_entries import ConfigEntryState

    try:
        for entry in hass.config_entries.async_entries(ESPHOME_DOMAIN):
            if getattr(entry, "state", ConfigEntryState.LOADED) is not ConfigEntryState.LOADED:
                continue
            data = getattr(entry, "runtime_data", None)
            info = getattr(data, "device_info", None)
            mac = str(getattr(info, "mac_address", "") or "").upper()
            if not mac or f"{SIDECAR_PREFIX}{mac}" != source:
                continue
            services = getattr(data, "services", None)
            if not isinstance(services, dict):
                continue
            names = frozenset(str(getattr(s, "name", "")) for s in services.values())
            return Runtime(data=data, client=getattr(data, "client", None),
                           available=bool(getattr(data, "available", False)),
                           actions=names, device_info=info)
    except Exception:  # noqa: BLE001 - another integration's runtime is optional
        return None
    return None


# ── The evidence ───────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Token:
    """A request's place: the generation it was asked in and its revision on
    its field. Taken before the exchange's await, judged when the reply
    lands."""

    field: str
    generation: int
    rev: int


class SidecarEvidence:
    """What one board has said on its current connection: the explicit role
    and the firmware version, each with the generation and revision that
    produced it. Begins unknown, and begins unknown again at every new
    generation."""

    FIELDS = ("role", "version")

    def __init__(self) -> None:
        self.generation = 0
        """Counts up at every new binding; 0 is "never bound"."""
        self._bound: tuple[Any, Any, Any] | None = None
        """`Runtime.identity` -- `(runtime data, client, device_info)` -- the
        current generation belongs to; None while the board is not usable."""
        self.role: str | None = None
        self.version: str | None = None
        self.cleared_by: str | None = None
        """Why the last clearing happened (`offline`, `rebound`, `unloaded`,
        …), for the record; None while never cleared."""
        self._issued = {field: 0 for field in self.FIELDS}
        self._applied = {field: 0 for field in self.FIELDS}

    # -- the connection --

    @property
    def bound(self) -> bool:
        return self._bound is not None

    @staticmethod
    def _same(a: tuple[Any, Any, Any], b: tuple[Any, Any, Any]) -> bool:
        return all(x is y for x, y in zip(a, b, strict=True))

    def bound_to(self, runtime: Runtime | None) -> bool:
        """Whether this generation is the connection `runtime` describes:
        the same runtime object, client and `device_info`, and the runtime
        usable now. A board that is not usable, or whose runtime, client or
        `device_info` is not the one the evidence was collected on, is not
        -- a reconnect gives it a new `device_info` (P3-3)."""
        if runtime is None or self._bound is None or not runtime.usable:
            return False
        return self._same(self._bound, runtime.identity)

    def bind(self, runtime: Runtime | None, reason: str = "rebound") -> bool:
        """Bind the evidence to the connection `runtime` describes, or to
        none when it is not usable. A change of connection -- a different
        runtime, client or `device_info`, usable to not, or back -- starts a
        new generation and clears everything; the same connection changes
        nothing. Returns whether a new generation started."""
        target = runtime.identity if runtime is not None and runtime.usable else None
        if self._bound is not None and target is not None:
            if self._same(self._bound, target):
                return False
        elif self._bound is None and target is None:
            return False
        self._clear(reason if target is None else "rebound")
        self._bound = target
        return True

    def invalidate(self, reason: str) -> None:
        """Forget everything and start a new generation: the board went
        offline, its runtime was replaced, a required action is gone, or the
        card is unloading. Outstanding requests become superseded."""
        self._clear(reason)
        self._bound = None

    def _clear(self, reason: str) -> None:
        self.generation += 1
        self.role = None
        self.version = None
        self.cleared_by = reason
        for field in self.FIELDS:
            # Every request already issued is older than this clearing.
            self._applied[field] = self._issued[field]

    # -- the exchanges --

    def request(self, field: str) -> Token:
        """A place for a request about `field`, taken before its await."""
        if field not in self._issued:
            raise ValueError(field)
        self._issued[field] += 1
        return Token(field, self.generation, self._issued[field])

    def apply(self, token: Token, value: Any) -> bool:
        """The reply to `token`: keep `value` as the field's observation when
        the token is current -- its generation is this one and no newer reply
        or clearing has landed on its field since -- else drop it. A value
        that is not a non-empty string is kept as None: the field is unknown
        until a valid reply replaces it (CONTRACT § 3). Returns whether the
        observation changed."""
        if token.generation != self.generation or token.rev <= self._applied[token.field]:
            return False
        self._applied[token.field] = token.rev
        value = value if isinstance(value, str) and value else None
        if getattr(self, token.field) == value:
            return False
        setattr(self, token.field, value)
        return True

    # -- the verdict --

    def reason(self) -> str | None:
        """Why this evidence does not admit Auto Unlock, or None when it does:
        the role first, then the version (CONTRACT § 1, orders 4 and 5)."""
        if not self.bound:
            return ROLE_UNKNOWN
        return role_reason(self.role) or version_reason(self.version)


# ── Watching the connection ────────────────────────────────────────────────


class RuntimeWatch:
    """Tells its owner when a board's ESPHome connection may have changed:
    the entry loaded, unloaded or replaced (Home Assistant's config-entry
    signal) and the device's availability (ESPHome's own subscription, the
    one its entities use). `_RadioWatch` in `link_radios.py` is the local
    example; this one serves one board and decides nothing itself -- the
    owner re-reads the runtime on every call. A failed subscription is
    reported to the owner once and the watch stays inert: admission reads the
    runtime live, so a missing notification delays a record, never grants
    anything."""

    def __init__(self, hass: Any, source: str, on_change: Callable[[], None]) -> None:
        self.hass = hass
        self.source = source
        self.on_change = on_change
        self.active = False
        self._data: Any = None
        self._cancel_device: Callable[[], None] | None = None
        self._cancel_entries: Callable[[], None] | None = None

    def start(self) -> str | None:
        """Subscribe. Returns None, or the name of the exception class that
        stopped the subscription to entry changes (the device subscription is
        made at each rebind)."""
        self.active = True
        problem: str | None = None
        try:
            from homeassistant.config_entries import SIGNAL_CONFIG_ENTRY_CHANGED
            from homeassistant.helpers.dispatcher import async_dispatcher_connect

            self._cancel_entries = async_dispatcher_connect(
                self.hass, SIGNAL_CONFIG_ENTRY_CHANGED, self._entry_changed)
        except Exception as err:  # noqa: BLE001 - never obstructs the card's setup
            problem = type(err).__name__
        self.rebind()
        return problem

    def stop(self) -> None:
        self.active = False
        cancels = [c for c in (self._cancel_device, self._cancel_entries) if c is not None]
        self._cancel_device = self._cancel_entries = None
        self._data = None
        for cancel in cancels:
            try:
                cancel()
            except Exception:  # noqa: BLE001 - never obstructs the card's unload
                pass

    def _entry_changed(self, _change: Any, entry: Any) -> None:
        if not self.active or getattr(entry, "domain", None) != ESPHOME_DOMAIN:
            return
        self.rebind()

    def rebind(self) -> None:
        """Subscribe to the runtime the board has now, dropping the old one's
        subscription when it was replaced, and tell the owner. Never raises."""
        if not self.active:
            return
        try:
            runtime = esphome_runtime(self.hass, self.source)
            data = runtime.data if runtime is not None else None
            subscribe = getattr(data, "async_subscribe_device_updated", None)
            if data is not self._data or (self._cancel_device is None and callable(subscribe)):
                if self._cancel_device is not None:
                    cancel, self._cancel_device = self._cancel_device, None
                    try:
                        cancel()
                    except Exception:  # noqa: BLE001 - go on releasing
                        pass
                self._data = data
                if data is not None and callable(subscribe):
                    self._cancel_device = subscribe(self._device_updated(data))
        except Exception:  # noqa: BLE001 - another integration's runtime is optional
            pass
        self._tell()

    def _device_updated(self, data: Any) -> Callable[[], None]:
        def updated(*_args: Any) -> None:
            # A callback of a runtime this watch has let go of is inert.
            if self.active and self._data is data:
                self._tell()
        return updated

    def _tell(self) -> None:
        try:
            self.on_change()
        except Exception:  # noqa: BLE001 - an observer cannot reach the caller
            pass
