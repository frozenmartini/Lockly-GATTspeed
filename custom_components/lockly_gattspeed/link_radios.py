"""Which radio carried the link: the device and the client class a route
needs, and who really carried a connection (attribution).

The lock can be reached through Home Assistant's own adapter, through an
ESPHome Bluetooth proxy, or through a GATTspeed Sidecar. Which one carries a
connect is decided by the radio line (`link_radio_line.py`); this file holds
what a route needs, who really carried a connection, and the roster of radios
setup logs. It is one part of `LocklyLink`, which takes it in as a base class;
the connection object itself is in `link.py`, the motor in `link_motor.py`
and the Sidecar's connect in `link_sidecar.py`.
"""

from __future__ import annotations

from bleak.backends.device import BLEDevice
from bleak_retry_connector import BleakClientWithServiceCache

from habluetooth import get_manager

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import callback

from .link_errors import _LOGGER
from .routing import Route, pin_supported, radio_kind, routed_client_class
from .sidecar import find_sidecars, is_sidecar


class _RadioWatch:
    """Availability records only, independent of routing and connection state.

    Core's Bluetooth facade does not export scanner-registration tracking:
    its habluetooth manager does. ESPHome's runtime device subscription is
    the same availability notification its entities use. Config-entry changes
    let a later-loaded or reloaded board acquire a fresh subscription.
    """

    def __init__(self, hass, logs) -> None:
        self.hass = hass
        self.logs = logs
        self.online: dict[str, bool] = {}
        self.boards: dict[str, tuple[object, object, str]] = {}
        self.cancels = []
        self.active = True

    def start(self, manager) -> None:
        for scanner in bluetooth.async_current_scanners(self.hass):
            self.online[scanner.source] = True
        self.cancels.append(manager.async_register_scanner_registration_callback(
            self.scanner_changed, None))
        # No initial online/offline records: these are a baseline, not changes.
        self.sync_boards(initial=True)
        from homeassistant.config_entries import SIGNAL_CONFIG_ENTRY_CHANGED
        from homeassistant.helpers.dispatcher import async_dispatcher_connect

        self.cancels.append(async_dispatcher_connect(
            self.hass, SIGNAL_CONFIG_ENTRY_CHANGED, self.entry_changed))

    def stop(self) -> None:
        self.active = False
        cancels, self.cancels = self.cancels, []
        cancels.extend(binding[1] for binding in self.boards.values())
        self.boards.clear()
        for cancel in cancels:
            try:
                cancel()
            except Exception:  # noqa: BLE001 - never obstruct the link's unload
                _LOGGER.debug("Radio availability subscription not released", exc_info=True)

    def changed(self, source, kind, name, online, *, previous=False) -> None:
        if not self.active or self.online.get(source, previous) == online:
            return
        self.online[source] = online
        try:
            if online:
                self.logs("radio_online", source=source, kind=kind, name=name)
            else:
                self.logs("radio_offline", source=source, kind=kind, name=name)
        except Exception:  # noqa: BLE001 - an observer cannot affect radio state
            _LOGGER.debug("Radio availability record not written", exc_info=True)

    @callback
    def scanner_changed(self, change) -> None:
        if not self.active:
            return
        try:
            event = change.event.value
            if event not in ("added", "removed"):
                return
            scanner = change.scanner
            self.changed(scanner.source, radio_kind(scanner), scanner.name,
                         event == "added", previous=event == "removed")
        except Exception:  # noqa: BLE001 - no exception reaches the manager
            _LOGGER.debug("Radio registration could not be observed", exc_info=True)

    @callback
    def entry_changed(self, change, entry) -> None:
        if not self.active or entry.domain != "esphome":
            return
        self.sync_boards()

    def sync_boards(self, *, initial=False) -> None:
        """Rebind to each loaded board's runtime object, without an API call."""
        try:
            sidecars = {board.source: board for board in find_sidecars(self.hass)}
            runtimes = {}
            for entry in self.hass.config_entries.async_entries("esphome"):
                # An unloaded entry can briefly retain its runtime data. Home
                # Assistant's state is an Enum that never equals the string
                # "loaded" (house check, 2026-10-11: no board was ever watched).
                if getattr(entry, "state", ConfigEntryState.LOADED) is not ConfigEntryState.LOADED:
                    continue
                data = getattr(entry, "runtime_data", None)
                mac = str(getattr(getattr(data, "device_info", None), "mac_address", "") or "").upper()
                source = f"sidecar:{mac}"
                if source in sidecars and callable(getattr(data, "async_subscribe_device_updated", None)):
                    runtimes[source] = data
            for source, (data, cancel, name) in list(self.boards.items()):
                if runtimes.get(source) is data:
                    continue
                del self.boards[source]
                try:
                    cancel()
                except Exception:  # noqa: BLE001 - continue releasing other boards
                    _LOGGER.debug("Sidecar availability subscription not released", exc_info=True)
                if source not in runtimes:
                    self.changed(source, "sidecar", name, False)
            for source, data in runtimes.items():
                board = sidecars[source]
                if initial:
                    self.online[source] = board.available
                if source not in self.boards:
                    @callback
                    def updated(source=source, data=data, name=board.name):
                        if self.active and self.boards.get(source, (None,))[0] is data:
                            self.changed(source, "sidecar", name, bool(data.available))

                    cancel = data.async_subscribe_device_updated(updated)
                    self.boards[source] = data, cancel, board.name
                self.changed(source, "sidecar", board.name, board.available)
        except Exception:  # noqa: BLE001 - another integration's runtime is optional
            _LOGGER.debug("Sidecar availability could not be observed", exc_info=True)


class RadiosMixin:
    """Which radio carries the link.

    **It never sends a frame.** Everything here chooses or records a
    radio; the bytes are built in `link_motor.py` and go out in
    `link_wire.py`. `_client_class` says once when
    the routing seam is gone (`radio_pin_unsupported`).

    State it owns: `_selected`, `_attributed`, `_route`, `_pin_warned`,
    `_disagreed` and `radio`. `_init_radios()` (one call in `LocklyLink.__init__`) makes
    `_route`, `_pin_warned` and `_disagreed`, and `_carrier_source`, which the
    connect writes and the let-go clears (`carrier_source`); the rest are made
    in `LocklyLink.__init__`.

    State it reads and other parts write: `radio_record` (mutated by
    `_record_connect`), `rssi`, `_stopping`, `connected`,
    `_operation_lock`, the motor's `_motor_pending`, `unconfirmed`,
    `transition` and `_confirming` property, and `name`; and `hass`, `address`
    and `logs`, which every part uses.

    Host methods it calls: `_cancel_window` (the manager's).

    Called from `_async_connect`, `async_start` (`radio_roster`),
    `_async_read_status` (`_resettle_radio`), the Sidecar
    (`_record_connect`), always through `self` or the instance.
    """

    def _init_radios(self) -> None:
        """The state this part owns (one call in `LocklyLink.__init__`)."""
        self._route: Route | None = None
        """The radio the last successful connect actually went through, as
        recorded by the client that chose it (`routing.py`). None when the
        client could not say -- a habluetooth without the seam."""
        self._disagreed: tuple[Route, str] | None = None
        """The route and the other radio whose slot named the lock, as last
        said by `radio_holder_disagrees`: said once per link, not per poll."""
        self._pin_warned = False
        """`radio_pin_unsupported` is said once per link."""
        self._carrier_source: str | None = None
        """The source the `connected` record named, for `carrier_source`:
        written at the connect (`link_connect.py`), cleared when the link is
        let go."""

    def _watch_radios(self):
        """Subscribe to availability facts only; a failed observer is inert."""
        watch = _RadioWatch(self.hass, self.logs)
        try:
            watch.start(get_manager())
        except Exception:  # noqa: BLE001 - logging cannot stop setup
            watch.stop()
            _LOGGER.debug("Radio availability observer unavailable", exc_info=True)
        return watch.stop

    def _proxy_slot_freed(self, source: str | None, kind: str | None) -> bool | None:
        """This proxy's allocation snapshot, from the same map as `_holder`.

        No source entry, an unreported table (zero slots), or a read failure
        is unknown. An empty reported table is a free slot. No waiting or
        inference from another radio's table.
        """
        if not source or kind != "proxy":
            return None
        try:
            for allocation in get_manager().async_current_allocations() or ():
                if allocation.source == source:
                    if allocation.slots <= 0 or allocation.allocated is None:
                        return None
                    return not any(held.upper() == self.address.upper()
                                   for held in allocation.allocated)
        except Exception:  # noqa: BLE001 - diagnostic only
            pass
        return None

    def radio_roster(self) -> list[dict[str, object]]:
        """Every scanner Home Assistant has, and what each makes of this lock.

        Written at setup, because "why is my proxy never used?" is otherwise a
        question no artefact on the box can answer. It distinguishes the three
        ways a radio is left out of the radio line, which look identical from
        the UI: **not registered at all** (absent here), **registered but not
        connectable** (`connectable: false`, so it can never carry a link), and
        **registered and connectable but deaf to this lock** (`rssi: null`).

        `source` is an adapter MAC for a local radio. It is already in every
        `connected` record for the same reason -- this is the developer logs
        file on a developer's own box -- and it is deliberately still absent
        from `diagnostics.py`, which people paste into public issues.
        """
        heard = {
            device.scanner.source: device.advertisement.rssi
            for device in bluetooth.async_scanner_devices_by_address(
                self.hass, self.address, connectable=True
            )
        }
        return [
            {
                "name": scanner.name,
                "source": scanner.source,
                "connectable": scanner.connectable,
                "rssi": heard.get(scanner.source),
            }
            for scanner in bluetooth.async_current_scanners(self.hass)
        ]

    def _record_connect(self, source: str | None, seconds: float | None) -> None:
        """One connect for the record; never lets the record stop a connect."""
        if not source:
            return
        try:
            self.radio_record.add(source, seconds)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("%s: radio record not written", self.name, exc_info=True)

    def _ble_device(self) -> BLEDevice | None:
        """The `BLEDevice` to connect with.

        ⚠️ **Handing over a scanner's device does not choose the route.**
        Inside Home Assistant the client wrapper keeps only the address and
        routes by signal (found 2026-09-22). The pin is `routing.py`'s client
        class; this only supplies a device to start from.

        A plain pass-through: the radio is chosen in `_client_class` -- by the
        radio line's pinned tries, and by Home Assistant's own scoring
        (connection slots and failure history, which we do not know) for the
        line's tail.
        """
        device = bluetooth.async_ble_device_from_address(
            self.hass, self.address, connectable=True
        )
        # Authoritative about routing in a way `_selected` is not: this is what
        # we *handed over*, whatever the scanner records looked like at the
        # time. `_selected` can come back empty -- it did, live, on 2026-09-21
        # -- and a migration decision must not rest on that.
        self._selected = self._scanner_of(device) if device is not None else (None, None)
        return device

    def _scanner_of(self, device: BLEDevice) -> tuple[str | None, str | None]:
        """The radio owning this exact `BLEDevice`, by identity.

        `async_ble_device_from_address` hands back a device with no route
        attached, so the owner has to be found. **By identity, never by
        address**: every scanner that can hear the lock keeps its own object
        for it, and matching on address would just pick whichever scanner
        enumerates first. Which object is handed over does *not* decide the
        route -- Home Assistant's client takes only the address and ranks the
        radios itself; `routing.py` is what pins one, and records the route
        each attempt actually took.

        `is` holds on both paths. bleak reuses its `BLEDevice` across
        advertisements rather than replacing it -- `create_or_update_device`
        mutates the one in `seen_devices` -- and habluetooth's remote scanners
        keep theirs in `_previous_service_info`.

        This is the fallback, not the authority. It reports the radio Home
        Assistant *selected*, which is what we asked for and not necessarily
        what ended up holding the link; `_holder()` asks the radios themselves.
        """
        for candidate in bluetooth.async_scanner_devices_by_address(
            self.hass, self.address, connectable=True
        ):
            if candidate.ble_device is device:
                return candidate.scanner.source, candidate.scanner.name
        return None, None

    def _holder(self, prefer: str | None = None) -> tuple[str | None, str | None]:
        """The radio whose connection slot actually holds this lock.

        **This is the authority, and the reason it exists is a defect.** Until
        2026-09-21 the radio was reported from `async_last_service_info` -- the
        scanner that last *heard* an advertisement -- on the reasoning that it
        is the same entry automatic routing picks from, so it must name the
        path chosen. It does not. The logs file said `hci0` while the proxy's
        own slot table held the lock, and the owner saw the discrepancy in Home
        Assistant before any artefact here did.

        Every radio reports which addresses occupy its connection slots, and
        both kinds reach the same map keyed by source:

        * an ESPHome proxy pushes its connections-free message, which
          `bleak_esphome.connect` wires straight to `async_on_allocation_changed`
        * a local adapter goes through `BleakSlotManager.get_allocations()`,
          whose `allocated` is `address_from_path()` over the adapter's
          currently connected D-Bus paths

        Both render the address the same way -- upper case, colon separated --
        so the comparison needs no normalising; it is done anyway because that
        is a claim about two other projects' formatting.

        Silence is **unknown, not absent**. A local adapter only reports at all
        once Home Assistant has registered a slot count for it, and a proxy's
        first push can land after the connection does, so `None` here means ask
        again later rather than "no radio holds it".

        Not exported by `homeassistant.components.bluetooth`, hence the
        `habluetooth` import; `get_manager` is public there.

        More than one radio can name the lock: with the radio line's tries out
        side by side, a try still running holds a slot for the same address.
        `prefer` -- the radio whose try connected -- is answered when its slot
        names the lock, wherever it sits in the list; otherwise the first.
        """
        try:
            allocations = get_manager().async_current_allocations()
        except RuntimeError:
            # No manager: the bluetooth integration is not up. Nothing to ask.
            return None, None
        if not allocations:
            return None, None
        wanted = self.address.upper()
        holders = [allocation.source for allocation in allocations
                   if any(held.upper() == wanted
                          for held in allocation.allocated or ())]
        if not holders:
            return None, None
        source = prefer if prefer in holders else holders[0]
        scanner = bluetooth.async_scanner_by_source(self.hass, source)
        return source, scanner.name if scanner is not None else source

    def _attribute_radio(self) -> tuple[str | None, str]:
        """Settle which radio carries the link, and say how sure that is.

        The route -- the radio whose try connected -- is the carrier whenever
        the client recorded it, and `allocated` when that radio's own slot
        names the lock. A slot table naming only another radio is a try still
        running there, not the carrier: the route is kept and the disagreement
        said once per link (`radio_holder_disagrees`). Until 2026-10-10 the
        holder won outright, and a late try's slot named the wrong radio
        (2026-10-09 9:11 PM PDT, the radio line's three tries side by side).
        With no route the holder answers, then the selected radio; on a
        single-radio install they always agree -- which is why the old code
        looked correct for months.

        A link through a GATTspeed Sidecar is the exception: we connected
        through the board ourselves, and it is not one of Home Assistant's
        radios, so no slot table will ever name it. The holder is not asked
        at all -- a radio's slot report still naming the lock from a link it
        held earlier would otherwise be taken as the carrier, and settled.
        """
        if self._on_sidecar():
            source, name = self._route.source, self._route.name
            attribution = "routed"
            self.radio = name
            self._attributed = attribution
            return source, attribution
        route = self._route
        source, name = self._holder(route.source if route is not None else None)
        if source is not None and route is not None and source != route.source:
            if self._disagreed != (route, source):
                self._disagreed = (route, source)
                self.logs("radio_holder_disagrees", source=route.source,
                          radio=route.name, holder=source, holder_radio=name)
            source, name = route.source, route.name
            attribution = "routed"
        elif source is not None:
            attribution = "allocated"
        elif route is not None:
            # What the client connected through, recorded as it chose. Not a
            # slot table, but not a guess either: this is the scanner whose
            # backend carried the connect.
            source, name = self._route.source, self._route.name
            attribution = "routed"
        else:
            source, name = self._selected
            attribution = "selected" if source is not None else "unknown"
        if source is not None:
            self.radio = name
        self._attributed = attribution
        return source, attribution

    def _client_class(self) -> type:
        """The client to connect with: one that records its route.

        Home Assistant's own wrapper routes by signal strength and ignores
        which scanner's device it is handed -- see `routing.py`. Without the
        seam the pin overrides, the connect still works, routed by signal the
        old way, and that is said out loud rather than left to look pinned.
        The radio line pins each of its tries itself (`link_radio_line.py`);
        this class is only Home Assistant's own choice, recorded.
        """
        detail = "the wrapper has no seam to choose a radio"
        try:
            if pin_supported():
                return routed_client_class(None)
        except ImportError as err:
            detail = f"habluetooth would not import: {err}"
        if not self._pin_warned:
            self._pin_warned = True
            self.logs("radio_pin_unsupported", detail=detail,
                      note="routing by signal strength")
        return BleakClientWithServiceCache

    def _on_sidecar(self) -> bool:
        """Whether the current link was made through a GATTspeed Sidecar."""
        return self._route is not None and is_sidecar(self._route.source)

    def _take_route(self, route: Route | None) -> None:
        """Adopt the route the client actually took."""
        self._route = route
        # A new link: its disagreement is said again, even through an equal
        # route (review, 2026-10-10).
        self._disagreed = None
        if route is None:
            return
        self._selected = (route.source, route.name)

    def _reachability(self) -> str:
        """Explain *why* an address is unreachable, when core can tell us.

        Guarded: this diagnostic API is newer than the rest of what this
        integration touches, and a missing symbol must degrade to a plain
        message rather than take the whole component down at import time.
        """
        try:
            from homeassistant.components.bluetooth import (  # noqa: PLC0415
                BluetoothReachabilityIntent,
                async_address_reachability_diagnostics,
            )
        except ImportError:
            return "no connectable adapter or proxy has seen it recently"
        try:
            return str(
                async_address_reachability_diagnostics(
                    self.hass, self.address, BluetoothReachabilityIntent.CONNECTION
                )
            )
        except Exception as err:  # noqa: BLE001 - diagnostics must never raise
            return f"reachability diagnostics unavailable ({err})"

    def _last_seen(self) -> tuple[int | None, str | None]:
        """Signal, and the radio that **heard** it, from the last advertisement.

        `self.rssi` is fed by the advertisement callback, and **a held
        connection stops the lock advertising** -- so at the moment a
        connection succeeds it is usually `None`, which is exactly when the
        number is worth having. `async_last_service_info` keeps the most
        recent connectable advertisement whether or not one arrived just now.

        ⚠️ **The second value is the radio that last heard the lock, and that
        is all it is.** It was logged as the radio carrying the link until
        2026-09-21, which was wrong and stayed wrong for as long as there was
        only one radio to be wrong about; `_holder()` carries that question
        now and this is kept as `heard_by`, beside it, because the pair
        disagreeing is itself worth seeing in the logs file.

        Local only. `diagnostics.py` builds an explicit allow-list and does not
        include this, so an adapter MAC never reaches a pasted dump.
        """
        info = bluetooth.async_last_service_info(
            self.hass, self.address, connectable=True
        )
        if info is None:
            return self.rssi, None
        return info.rssi, info.source

    def _carrier_now(self) -> dict[str, str | None]:
        """The radio carrying the link now, for a command's records: `source`
        and `kind` (`local`, `proxy`, `sidecar`; null when unknown)."""
        route = self._route
        if route is None:
            return {"source": self._selected[0], "kind": None}
        kind = "sidecar" if is_sidecar(route.source) else route.kind
        return {"source": route.source, "kind": kind}

    # ── The link's state, read from outside (Step B2-1, B21-20) ────────────
    # Read-only and without side effects: the Paddock reads these ten times
    # a second to know which radio is busy with this lock. Nothing here
    # connects, writes a record or settles a radio (`_attribute_radio` is
    # never called from them).

    @property
    def connecting(self) -> bool:
        """Whether a connect is in progress (`_connect_run`)."""
        return self._connect_run is not None

    @property
    def carrier_source(self) -> str | None:
        """The radio carrying the link: the source the `connected` record
        named (`_attribute_radio`, stored when it was written), a Sidecar's
        as `sidecar:<address>`. None while the link is not connected, and
        cleared when it is let go."""
        if not self.connected:
            return None
        return self._carrier_source

    @property
    def trying_sources(self) -> frozenset[str]:
        """The radios still out on a try of this lock: the current run's
        running tries, the run's winner while it is still in transport (it
        won, but the first write and subscribe have not finished and the link
        is not yet `connected`), the run's late links, a late link parked for
        the next run, and any try left running past an earlier connect
        (`_lingering`), as `_busy` counts them. Empty with none of these."""
        sources = {tr.source for tr in list(self._lingering.values()) if tr.source}
        parked = self._late_parked
        if parked is not None and parked[0].source:
            sources.add(parked[0].source)
        run = self._connect_run
        if run is not None:
            sources.update(tr.source for tr in list(run.tries)
                           if tr.running and tr.source)
            sources.update(tr.source for tr, _client in list(run.late) if tr.source)
            winner = run.winner
            if winner is not None and winner.source and not self.connected:
                sources.add(winner.source)
        return frozenset(sources)

    def _sidecar_counts(self) -> dict[str, object] | None:
        """The Sidecar pump's counts, when the link is a Sidecar's."""
        counts = getattr(self._client, "counts", None)
        if not self._on_sidecar() or not callable(counts):
            return None
        try:
            return counts()
        except Exception:  # noqa: BLE001 - counts only, never in the way
            return None

    def _carrier_signal(self, source: str | None) -> tuple[int | None, float | None]:
        """The carrying radio's own last reading of the lock, and its age.

        From that radio's own record of the lock -- its advertisement and its
        `discovered_device_timestamps` stamp -- so `connected.rssi` is the
        signal on the path that holds the link. A GATTspeed Sidecar is not one
        of Home Assistant's radios: None. Unknown is None too."""
        if not source or is_sidecar(source):
            return None, None
        try:
            for device in bluetooth.async_scanner_devices_by_address(
                    self.hass, self.address, connectable=True):
                if device.scanner.source != source:
                    continue
                stamps = getattr(device.scanner, "discovered_device_timestamps", None) or {}
                stamp = stamps.get(self.address)
                age = (round(bluetooth.MONOTONIC_TIME() - stamp, 2)
                       if isinstance(stamp, (int, float)) else None)
                return getattr(device.advertisement, "rssi", None), age
        except Exception:  # noqa: BLE001 - a record must never stop a connect
            pass
        return None, None

    def _resettle_radio(self) -> None:
        """Ask the holder again, but only while we are still guessing.

        A proxy's first slot report can land after its connection does, and a
        local adapter reports nothing at all until Home Assistant has given it
        a slot count -- so the attribution at connect time may be the fallback
        when the authority was merely late. Polling is the cheapest place to
        catch up: it already runs, and the lookup is a dict scan.

        It stops as soon as the holder answers. A live GATT link cannot move
        between radios, so a settled answer cannot go stale while it lasts,
        and re-asking forever would only invite a late allocation for some
        *other* address to be read as a change here. A GATTspeed Sidecar link
        is settled from its connect (`_attribute_radio`), so it is never asked.
        Nor does it ever swap the radio whose try connected for one whose late
        try still holds a slot: `_attribute_radio` keeps the route.
        """
        if self._attributed == "allocated" or self._on_sidecar():
            return
        was = self._attributed
        source, attribution = self._attribute_radio()
        if attribution != was:
            self.logs("radio_resettled", source=source, attribution=attribution)
