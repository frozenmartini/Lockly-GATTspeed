"""The names of a lock's PINs, fingerprints, eBadges and RFID cards, by slot
(rework #51; RFID cards rework #54).

On a lock that names by credential (`Capabilities.names_by_credential`: every
`0x22` lock) a record's `pwd_id` is not a person: it is the slot of the PIN,
fingerprint, eBadge or RFID card that opened the door, and each kind has its
own slots. The account's registry (`qrylknew`'s `usrarr`, read at every sign-in:
`cloud.parse_credentials`) labels each one, and the Lockly app names its
History rows from it. This store keeps those labels per config entry, beside
the people (`activity.UserNames`), under the same rules: filled at setup,
reauth and Options → Names; a fetch replaces every table at once; a failed or
empty fetch changes nothing; rows already on the Logbook keep the name they
were written with.

`name_for` is the one lookup. Slot 0 (the admin PIN) has no registry row: it
falls back to the people table's user 0, the account holder, as today.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .activity import CARD_TYPES, EBADGE_TYPES, FINGERPRINT_TYPES, PIN_TYPES, _whole
from .const import DOMAIN, STORAGE_VERSION

KINDS = ("pin", "fingerprint", "ebadge", "card")
"""The tables, one per kind: `cloud.CREDENTIAL_KINDS` (not imported, so this
module does not load the cloud's crypto; a test keeps the two equal)."""

_FINGERPRINT_AT_ZERO = 16
"""The slot a fingerprint or RFID card record logged at `pwd_id` 0 is looked
up at."""


class CredentialNames:
    """kind -> slot -> (first, last, a fingerprint's or card's second slot or
    None), persisted per config entry. Keys are strings on disk and ints in memory,
    as `UserNames`'."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}.credentials"
        )
        self.tables: dict[str, dict[int, tuple[str, str, int | None]]] = {
            kind: {} for kind in KINDS}

    async def async_load(self) -> None:
        data = await self._store.async_load()
        for kind in KINDS:
            for key, value in ((data or {}).get(kind) or {}).items():
                if not isinstance(value, dict) or not str(key).isdigit():
                    continue
                first = str(value.get("first") or "").strip()
                last = str(value.get("last") or "").strip()
                alt = value.get("alt")
                alt = alt if _whole(alt) else None
                if first or last:
                    self.tables[kind][int(key)] = (first, last, alt)

    async def async_replace(self, credentials: Iterable[Any]
                            ) -> tuple[dict[str, int], dict[str, list[int]]]:
        """The account's registry (`cloud.CloudCredential`s, or
        `(kind, slot, alt_slot, first, last)` rows) as every table at once:
        `(how many stored per kind, the slots dropped per kind)`. With nothing
        usable in it, nothing changes and empty counts come back."""
        fresh: dict[str, dict[int, tuple[str, str, int | None]]] = {k: {} for k in KINDS}
        for item in credentials:
            if hasattr(item, "kind"):
                row = (item.kind, item.slot, item.alt_slot, item.first, item.last)
            elif isinstance(item, (list, tuple)) and len(item) == 5:
                row = tuple(item)
            else:
                continue
            kind, slot, alt, first, last = row
            first, last = str(first or "").strip(), str(last or "").strip()
            if (kind not in fresh or not _whole(slot) or not 1 <= slot < 0xFFFF
                    or not (first or last)):
                continue
            fresh[kind].setdefault(slot, (first, last, alt if _whole(alt) else None))
        if not any(fresh.values()):
            return {}, {}
        dropped = {k: sorted(set(self.tables[k]) - set(fresh[k])) for k in KINDS}
        if fresh != self.tables:
            self.tables = fresh
            await self._async_save()
        return ({k: len(fresh[k]) for k in KINDS},
                {k: v for k, v in dropped.items() if v})

    async def _async_save(self) -> None:
        await self._store.async_save({
            kind: {str(slot): {"first": first, "last": last, "alt": alt}
                   for slot, (first, last, alt) in sorted(table.items())}
            for kind, table in self.tables.items()})

    def name_for(self, open_type: int | None, pwd_id: int | None) -> str | None:
        """The label for a record's slot: the first name, else the last. None
        for a one-time PIN (12), for a slot with no label, and for every type
        that is not a credential's (`activity.slot_name` then decides whether
        the people table names it: never for a card type, 33 and 57 included)."""
        if open_type is None or pwd_id is None:
            return None
        if open_type in PIN_TYPES:
            hit = self.tables["pin"].get(pwd_id)
        elif open_type in EBADGE_TYPES:
            hit = self.tables["ebadge"].get(pwd_id)
        elif open_type in FINGERPRINT_TYPES:
            hit = _by_either_slot(self.tables["fingerprint"], pwd_id)
        elif open_type in CARD_TYPES:
            hit = _by_either_slot(self.tables["card"], pwd_id)
        else:
            return None
        if hit is None:
            return None
        return hit[0] or hit[1] or None

    def labels(self) -> list[str]:
        """Every label `name_for` can give, each once, kind by kind and slot
        by slot: the names the "Last used by" sensor offers on such a lock."""
        out: list[str] = []
        for kind in KINDS:
            for _slot, (first, last, _alt) in sorted(self.tables[kind].items()):
                label = first or last
                if label and label not in out:
                    out.append(label)
        return out

    def to_log(self) -> dict[str, Any]:
        """Slots and name lengths per kind. Never a name."""
        return {kind: {str(slot): {"first": len(first), "last": len(last),
                                   **({"alt": alt} if alt is not None else {})}
                       for slot, (first, last, alt) in sorted(table.items())}
                for kind, table in self.tables.items()}


def _by_either_slot(table: dict[int, tuple[str, str, int | None]], pwd_id: int
                    ) -> tuple[str, str, int | None] | None:
    """A fingerprint's or an RFID card's row: at its slot, else at its second
    number. The app reads a record logged at 0 as 16 before the join, for both
    (Lockly Home 1.5.7, `UnlockRecordAdapter.B0`, then `UserManager.a0`)."""
    if pwd_id == 0:
        pwd_id = _FINGERPRINT_AT_ZERO
    return table.get(pwd_id) or next(
        (v for v in table.values() if v[2] is not None and v[2] == pwd_id), None)


def credential_rows(credentials: Iterable[Any] | None) -> list[list[Any]]:
    """`cloud.CloudCredential`s as the setup handoff's plain rows,
    `[kind, slot, alt_slot, first, last]`."""
    return [[c.kind, c.slot, c.alt_slot, c.first, c.last] for c in credentials or ()]
