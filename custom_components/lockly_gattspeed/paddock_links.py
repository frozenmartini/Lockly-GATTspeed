"""Which radio is busy with a lock, for the Paddock (Step B2-1).

A radio holding the lock's link, or trying to connect to it, hears the
phones less well: a proxy scans less while it holds a connection, and the
GATTspeed Sidecar stops scanning while it connects. The Paddock's readings
of the phones are taken through those same radios, so it marks each radio
with what it is doing with the lock:

- `holding`: a lock's link is up through this radio;
- `connecting`: a try of a connect is out on this radio;
- `released`: for `RELEASED_S` after it stopped holding (the lock advertises
  fast for a while after a let-go);
- `idle`: none of these.

**Where it comes from.** The lock links' own state, read ten times a second
from three read-only properties of each link: `connected`, `carrier_source`
(the radio carrying the link) and `trying_sources` (every radio with a try of
the lock out, the winner included until the link is connected). The link also
has a `connecting` property; the watch does not read it. Nothing here
connects, reads the lock, or changes what a link does; the link family never
imports the Paddock. The link tells its listeners when it connects and is let
go, but not when a connect starts, so this reads it on the Paddock's 0.1 s
tick rather than waiting to be told.

**What it changes.** Nothing a verdict reads, and nothing a Sidecar's feed
tells: a blank is a blank on every radio, holding or not (LO-63). Every
change of a radio's state is one `paddock_radio_link` record.

A failure is counted and said at most once a minute; a sample never raises.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .const import DOMAIN
from .sidecar import is_sidecar

RELEASED_S = 12.0
"""How long a radio is marked `released` after it stopped holding a lock's
link (owner, 2026-10-28: "then released for 12s. Not 15s."). A mark in the
logs files only: nothing decides on it."""

ERROR_EVERY_S = 60.0
"""A failure of the sample is said at most this often."""


class _Radio:
    """One radio's state, and when it began, on the radios' clock."""

    __slots__ = ("state", "since", "released_at")

    def __init__(self, state: str, since: float | None) -> None:
        self.state = state
        self.since = since
        self.released_at: float | None = None


class LinkWatch:
    """Every lock link's radios, sampled on the Paddock's 0.1 s tick.

    `log(event, **fields)` writes the Paddock's records; `name_of(source)`
    gives a radio's name for them, never an address.
    `follow(hass)` finds the lock links (on every pass, so a reloaded lock's
    new link is read within a second); `sample(now)` reads them."""

    def __init__(self, log: Callable[..., None],
                 name_of: Callable[[str], str | None]) -> None:
        self._log = log
        self._name_of = name_of
        self._links: dict[str, Any] = {}
        """Lock entry id -> its link, as the last `follow` found it."""
        self._radios: dict[str, _Radio] = {}
        """Radio source -> its state. A radio no link has named is idle."""
        self._errors = 0
        self._error_at: float | None = None
        self._last_now: float | None = None
        """The last sample's time: `state` and a failure in `follow` read it."""

    # -- the links ----------------------------------------------------------

    def follow(self, hass: Any) -> None:
        """Every loaded lock's link, found again: a lock reloaded has a new
        link, and one unloaded has none. Never raises."""
        try:
            from .paddock import is_lock

            links: dict[str, Any] = {}
            for entry in hass.config_entries.async_entries(DOMAIN):
                if not is_lock(entry):
                    continue
                link = getattr(getattr(entry, "runtime_data", None), "link", None)
                if link is not None:
                    links[entry.entry_id] = link
            self._links = links
        except Exception as err:  # noqa: BLE001 - a lookup never stops the pass
            self._failed(err, self._last_now)

    def lock_addresses(self) -> set[str]:
        """The followed locks' addresses, upper-cased. The Paddock's pass
        uses them to pass a lock over: a lock is never a phone."""
        return {str(getattr(link, "address", "")).upper()
                for link in list(self._links.values())}

    # -- the sample ---------------------------------------------------------

    def sample(self, now: float) -> None:
        """Read every followed link and move each radio's state. Never
        raises: a failure is counted and said at most once a minute."""
        self._last_now = now
        try:
            holding: set[str] = set()
            trying: set[str] = set()
            for link in list(self._links.values()):
                if getattr(link, "connected", False):
                    carrier = getattr(link, "carrier_source", None)
                    if carrier:
                        holding.add(carrier)
                trying.update(s for s in (getattr(link, "trying_sources", None) or ())
                              if s)
            for source in holding | trying | set(self._radios):
                self._step(source, now, source in holding, source in trying)
        except Exception as err:  # noqa: BLE001 - the tick goes on
            self._failed(err, now)

    def _step(self, source: str, now: float, holds: bool, tries: bool) -> None:
        radio = self._radios.get(source)
        if radio is None:
            radio = self._radios[source] = _Radio("idle", None)
        was = radio.state
        if holds:
            state = "holding"
        elif tries:
            state = "connecting"
        elif (was == "holding" or (radio.released_at is not None
                                   and now - radio.released_at < RELEASED_S)):
            state = "released"
        else:
            state = "idle"
        if state == was:
            return
        if was == "holding":
            radio.released_at = now
        elif state == "idle":
            radio.released_at = None
        since_s = None if radio.since is None else round(now - radio.since, 2)
        radio.state, radio.since = state, now
        self._log("paddock_radio_link", radio=self._name(source), state=state, was=was,
                  kind="sidecar" if is_sidecar(source) else "ha", since_s=since_s)

    def _name(self, source: str) -> str:
        try:
            name = self._name_of(source)
        except Exception:  # noqa: BLE001 - a name never stops a record
            name = None
        if isinstance(name, str) and name:
            return name
        return "sidecar" if is_sidecar(source) else "radio"

    # -- what it gives --------------------------------------------------------

    def state(self, source: str, now: float | None = None) -> tuple[str, float | None]:
        """A radio's state and how long it has been in it (to `now`, else to
        the last sample), by its source (`sidecar:<address>` for a Sidecar).
        A radio never seen is `idle`, for an unknown time."""
        radio = self._radios.get(source)
        if radio is None:
            return "idle", None
        now = self._last_now if now is None else now
        if radio.since is None or now is None:
            return radio.state, None
        return radio.state, round(max(0.0, now - radio.since), 2)

    def close(self) -> None:
        """Stop: the followed links are let go of. Never raises."""
        self._links = {}

    # -- failures ---------------------------------------------------------------

    def _failed(self, err: BaseException, now: float | None) -> None:
        self._errors += 1
        if now is None:
            return
        if self._error_at is None or now - self._error_at >= ERROR_EVERY_S:
            self._error_at = now
            try:
                self._log("paddock_radio_link_error", error=type(err).__name__,
                          errors=self._errors)
            except Exception:  # noqa: BLE001 - a record never stops the tick
                pass
            self._errors = 0
