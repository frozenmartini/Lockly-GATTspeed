"""The names of a lock's PINs, fingerprints, eBadges and RFID cards, by slot
(rework #51; RFID cards rework #54).

On a lock that names by credential (`Capabilities.names_by_credential`: every
`0x22` lock) a record's `pwd_id` is not a person: it is the slot of the PIN,
fingerprint, eBadge or RFID card that opened the door, and each kind has its
own slots. The account's registry (`qrylknew`'s `usrarr`, read at every sign-in:
`cloud.parse_credentials`) labels each one, and the Lockly app names its
History rows from it. This store keeps those labels per config entry, beside
the people (`activity.UserNames`), under the same rules: filled at setup,
reauth and a names sync on the lock's Logbook page; a fetch replaces every
table at once; a failed or empty fetch changes nothing; rows already on the
Logbook keep the name they were written with. These are **Lockly's** labels;
the names the user typed on the Logbook page live beside them
(`name_edits.NameEdits`, rework #108), and `name_for` and `labels` give the
shown one, under the people's rule (`UserNames.async_replace`).

`name_for` is the one lookup. Slot 0 (the admin PIN) has no registry row: it
falls back to the people table's user 0, the account holder, as today.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .activity import (
    CARD_TYPES,
    EBADGE_TYPES,
    FINGERPRINT_TYPES,
    PIN_TYPES,
    _renamed,
    _whole,
)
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

    def __init__(self, hass: HomeAssistant, entry_id: str, edits: Any = None) -> None:
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}.credentials"
        )
        self.tables: dict[str, dict[int, tuple[str, str, int | None]]] = {
            kind: {} for kind in KINDS}
        self.edits = edits
        self.last_renames: list[tuple[str, str]] = []
        """The shown names the last `async_replace` changed, (old, new)."""

    async def async_load(self) -> None:
        data = await self._store.async_load()
        for kind in KINDS:
            for key, value in ((data or {}).get(kind) or {}).items():
                if not isinstance(value, dict) or not str(key).isdecimal():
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
        self.last_renames = []
        if not any(fresh.values()):
            return {}, {}
        dropped = {k: sorted(set(self.tables[k]) - set(fresh[k])) for k in KINDS}
        before = {k: self.shown(k) for k in KINDS}
        if self.edits is not None:
            # Rework #108: Lockly's newer label wins over the user's; a slot
            # Lockly no longer lists goes with the user's name for it.
            for kind in KINDS:
                self.edits.drop(kind, [s for s, (first, last, _alt) in fresh[kind].items()
                                       if self.tables[kind].get(s, (None, None))[:2]
                                       != (first, last)], removed=False)
                self.edits.drop(kind, dropped[kind], removed=True)
        if fresh != self.tables:
            self.tables = fresh
            await self._async_save()
        for kind in KINDS:
            self.last_renames += _renamed(self.edits, kind, before[kind],
                                          self.shown(kind), dropped[kind])
        if self.edits is not None:
            await self.edits.async_save_if_changed()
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
        found = self.slot_for(open_type, pwd_id)
        if found is None:
            return None
        return self.shown_name(*found)

    def slot_for(self, open_type: int | None, pwd_id: int | None
                 ) -> tuple[str, int] | None:
        """`(kind, the table's own slot)` a record's slot is looked up at: a
        fingerprint or an RFID card found at its second number gives its row's
        slot, and one logged at 0 is read as 16 (rework #108: the user's name
        lands where the lookup lands). None for a type that is not a
        credential's, and for a one-time PIN (12)."""
        if open_type is None or pwd_id is None:
            return None
        if open_type in PIN_TYPES:
            return "pin", pwd_id
        if open_type in EBADGE_TYPES:
            return "ebadge", pwd_id
        for kind, types in (("fingerprint", FINGERPRINT_TYPES), ("card", CARD_TYPES)):
            if open_type in types:
                slot, _row = _by_either_slot(self.tables[kind], pwd_id)
                return kind, slot
        return None

    def lockly_label(self, kind: str, slot: int) -> str | None:
        """Lockly's label for a table slot: the first name, else the last."""
        hit = self.tables.get(kind, {}).get(slot)
        return (hit[0] or hit[1] or None) if hit is not None else None

    def shown_name(self, kind: str, slot: int) -> str | None:
        """The user's name for a table slot (`NameEdits`), else Lockly's."""
        typed = self.edits.get(kind, slot) if self.edits is not None else None
        return typed or self.lockly_label(kind, slot)

    def shown(self, kind: str) -> dict[int, str]:
        """slot -> the shown name, for every slot of a kind Lockly lists or
        the user named."""
        slots = set(self.tables.get(kind, {}))
        if self.edits is not None:
            slots |= {slot for slot, _name in self.edits.items(kind)}
        return {slot: name for slot in sorted(slots)
                if (name := self.shown_name(kind, slot))}

    def labels(self) -> list[str]:
        """Every name `name_for` can give, each once, kind by kind and slot
        by slot: the names the "Last operator" sensor offers on such a lock.
        The user's names (rework #108) are in it, for a slot Lockly lists and
        for one the records used with no name."""
        out: list[str] = []
        for kind in KINDS:
            for label in self.shown(kind).values():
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
                    ) -> tuple[int, tuple[str, str, int | None] | None]:
    """A fingerprint's or an RFID card's `(slot, row)`: at its slot, else at
    its second number (the row's own slot then); with no row, the slot looked
    up and None. The app reads a record logged at 0 as 16 before the join, for
    both (Lockly Home 1.5.7, `UnlockRecordAdapter.B0`, then `UserManager.a0`)."""
    if pwd_id == 0:
        pwd_id = _FINGERPRINT_AT_ZERO
    if (row := table.get(pwd_id)) is not None:
        return pwd_id, row
    return next(((slot, v) for slot, v in table.items()
                 if v[2] is not None and v[2] == pwd_id), (pwd_id, None))


def credential_rows(credentials: Iterable[Any] | None) -> list[list[Any]]:
    """`cloud.CloudCredential`s as the setup handoff's plain rows,
    `[kind, slot, alt_slot, first, last]`."""
    return [[c.kind, c.slot, c.alt_slot, c.first, c.last] for c in credentials or ()]
