"""Whether Auto Unlock may run now, through this Sidecar, for this lock.

One predicate, `auto_unlock_reason`, read by both of the link's Auto Unlock
entry points (the connect press and the unlock press) before any effect, and
by the Paddock before it hands a board's readings to the arrival presses
(release cut, Step G). It reads Home Assistant's memory once and asks the
board nothing: no query, no wait, no new timeout, no recheck inside a
command. Its answer is a bounded reason code, or None when every test passed.

The order of the tests, and the one reason each gives (CONTRACT § 1):

1. the development overlay is not usable here       -> `not_enabled`
2. no Sidecar was named                              -> `no_sidecar`
3. the name is not a Sidecar's, its card is missing,
   disabled, not loaded or duplicated, the board is
   offline or lacks a required action, or the card
   does not serve this lock                          -> `sidecar_offline`
4. no explicit role on this connection / not `lock`  -> `sidecar_role_unknown` /
                                                        `sidecar_wrong_role`
5. no version / malformed / below the minimum        -> `sidecar_version_unknown` /
                                                        `sidecar_version_invalid` /
                                                        `sidecar_version_old`

Test 3 goes through `sidecar_card.sidecars_serving`, the shared answer to
"which Sidecars may carry this lock?", unchanged: manual commands, the
auto-lock and the radio line are its other clients and get no Auto Unlock
rule from here. Tests 4 and 5 read the card's evidence
(`sidecar_capability.SidecarEvidence`), which must belong to the connection
the board has *now*: an offline, replaced or action-less runtime is read live
here even before its notification callback has run.

The overlay is read through the package's own `held_back_ready`, found at
the call: this module never imports the loader and never starts discovery.
The card lookups are imported inside the function too, so the link family can
import this module at load without a cycle.

A refusal here never cancels or alters a flow, a queued press or an owed
lock-back that was admitted earlier; it only stops a new one starting.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .sidecar_capability import (
    NO_SIDECAR,
    NOT_ENABLED,
    ROLE_UNKNOWN,
    SIDECAR_OFFLINE,
    canonical_source,
    esphome_runtime,
)

LISTENERS_KEY = "lockly_gattspeed_auto_unlock_listeners"
"""`hass.data` slot for the eligibility subscribers (the Paddock's)."""


def auto_unlock_reason(hass: Any, address: str | None, source: Any) -> str | None:
    """Why Auto Unlock must not run through `source` for the lock at
    `address` now, or None when it may. Synchronous, in-memory, never raises
    and never asks a board anything."""
    from . import held_back_ready  # noqa: PLC0415 -- the package's own, found at the call

    if not held_back_ready():
        return NOT_ENABLED
    if not source:
        return NO_SIDECAR
    canonical = canonical_source(source)
    if canonical is None or not address:
        return SIDECAR_OFFLINE
    try:
        return _reason_for(hass, str(address), canonical)
    except Exception:  # noqa: BLE001 - a lookup that fails admits nothing
        return SIDECAR_OFFLINE


def _reason_for(hass: Any, address: str, source: str) -> str | None:
    from .sidecar_card import sidecars_serving  # noqa: PLC0415 -- acyclic: resolved at the call

    card = _card_for(hass, source)
    if card is None:
        return SIDECAR_OFFLINE
    runtime = esphome_runtime(hass, source)
    if runtime is None or not runtime.usable:
        return SIDECAR_OFFLINE
    if source not in sidecars_serving(hass, address):
        return SIDECAR_OFFLINE
    evidence = getattr(card, "evidence", None)
    if evidence is None or not evidence.bound_to(runtime):
        # Evidence from another connection, or none yet: this one is unknown
        # until the card has collected fresh proof on it.
        return ROLE_UNKNOWN
    return evidence.reason()


def _card_for(hass: Any, source: str) -> Any:
    """The one enabled, loaded Sidecar card whose source is `source`, with
    its runtime object; None when there is none, more than one, or the card
    is disabled, unloaded, closed or not the card of that entry."""
    from homeassistant.config_entries import ConfigEntryState  # noqa: PLC0415

    from .const import DOMAIN  # noqa: PLC0415
    from .sidecar_card import CONF_SIDECAR_SOURCE, SidecarCard, is_sidecar_entry  # noqa: PLC0415

    owners = [entry for entry in hass.config_entries.async_entries(DOMAIN)
              if is_sidecar_entry(entry)
              and canonical_source(entry.data.get(CONF_SIDECAR_SOURCE)) == source]
    if len(owners) != 1:
        return None
    entry = owners[0]
    if getattr(entry, "disabled_by", None):
        return None
    state = getattr(entry, "state", None)
    if state is not None and state is not ConfigEntryState.LOADED:
        return None
    card = getattr(entry, "runtime_data", None)
    if (not isinstance(card, SidecarCard) or card.entry is not entry
            or card.source != source or card.closed):
        return None
    return card


def card_auto_unlock_reason(hass: Any, source: Any) -> str | None:
    """A Sidecar card's own eligibility: `auto_unlock_reason` for the lock
    the card has selected (`SidecarCard.watched`, the first lock at its door
    -- the one the Paddock's presses act on). A card with no lock selected
    is `sidecar_offline`. The same predicate, never a second policy."""
    from . import held_back_ready  # noqa: PLC0415

    if not held_back_ready():
        return NOT_ENABLED
    if not source:
        return NO_SIDECAR
    canonical = canonical_source(source)
    if canonical is None:
        return SIDECAR_OFFLINE
    try:
        card = _card_for(hass, canonical)
        watched = card.watched() if card is not None else None
    except Exception:  # noqa: BLE001
        return SIDECAR_OFFLINE
    if watched is None or not watched.address:
        return SIDECAR_OFFLINE
    return auto_unlock_reason(hass, watched.address, canonical)


def evidence_generation(hass: Any, source: Any) -> int:
    """The generation of the evidence a Sidecar card holds now: a reading or
    a press that was made under an older one belongs to a connection that is
    gone. 0 for no card, or a card that has never been bound to a
    connection."""
    canonical = canonical_source(source)
    if canonical is None:
        return 0
    try:
        card = _card_for(hass, canonical)
    except Exception:  # noqa: BLE001
        return 0
    evidence = getattr(card, "evidence", None)
    return int(getattr(evidence, "generation", 0) or 0)


# ── Telling the Paddock ────────────────────────────────────────────────────

Listener = Callable[[str, "str | None", int], None]
"""`(source, reason, generation)`: a Sidecar card's eligibility for its
watched lock changed (`reason` None is eligible), or its evidence moved to a
new generation. Called on the event loop, after the change is in memory."""


def subscribe(hass: Any, listener: Listener) -> Callable[[], None]:
    """Hear every Sidecar card's eligibility changes: a card that loads after
    the subscriber, one that goes away (`sidecar_offline` at its unload),
    and every change in between. Returns the unsubscribe. The first call for
    a card comes when its evidence is first judged at its setup; a subscriber
    that wants the state now reads `card_auto_unlock_reason`."""
    listeners: list[Listener] = hass.data.setdefault(LISTENERS_KEY, [])
    listeners.append(listener)

    def unsubscribe() -> None:
        try:
            listeners.remove(listener)
        except ValueError:
            pass

    return unsubscribe


def notify(hass: Any, source: str, reason: str | None, generation: int) -> list[str]:
    """Tell every subscriber. Each in its own `try`: an observer that raises
    changes nothing about the admission already decided, and the others are
    still told. Returns the class names of the exceptions raised, for the
    caller's record."""
    failed: list[str] = []
    for listener in list(hass.data.get(LISTENERS_KEY, ())):
        try:
            listener(source, reason, generation)
        except Exception as err:  # noqa: BLE001 - an observer cannot reach the card
            failed.append(type(err).__name__)
    return failed
