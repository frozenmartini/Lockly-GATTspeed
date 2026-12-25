"""The names the user typed on a lock's Logbook page, kept beside Lockly's
(rework #108).

Lockly's names stay in their own stores (`activity.UserNames`,
`credential_names.CredentialNames`), as the last sync read them. This store
holds what the user changed on top of them, per person (`people`, by user id)
and per credential slot (`pin`, `fingerprint`, `ebadge`, `card`, by the
table's own slot), and two lists that go with them:

- **seen**: the slots the lock's records used that had no name, so the page
  can offer an empty box for each (the lock keeps only a few records in
  memory, `link.activity`);
- **former**: every name a person or slot has shown before, newest last, at
  most `FORMER_MAX` each, so an automation or a phone list saved with an older
  name still matches that slot (`link.former_names`).

The shown name is the user's, else Lockly's. A sync drops the user's name
where Lockly's changed since the last sync, and drops a slot Lockly no longer
lists with its former names (the stores' `async_replace`). Nothing here is
ever written to the lock or to Lockly. `to_log` gives kinds, keys and lengths:
never a name.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN, STORAGE_VERSION

KINDS = ("people", "pin", "fingerprint", "ebadge", "card")
"""The people, then `credential_names.KINDS`."""

FORMER_MAX = 10
"""How many former names a person or slot keeps, the newest."""

SAVE_DELAY_S = 10.0
"""How long a noted seen slot waits before it is written."""


class NameEdits:
    """kind -> key -> the user's name, the seen slots and the former names,
    persisted per config entry as `<domain>.<entry_id>.renames`. Keys are
    strings on disk and ints in memory, as the other names stores'."""

    def __init__(self, hass: HomeAssistant, entry_id: str,
                 logs: Callable[..., Any] | None = None) -> None:
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}.renames")
        self._logs: Callable[..., Any] = logs or (lambda *_args, **_fields: None)
        self._names: dict[str, dict[int, str]] = {k: {} for k in KINDS}
        self._seen: dict[str, set[int]] = {k: set() for k in KINDS}
        self._former: dict[str, dict[int, list[str]]] = {k: {} for k in KINDS}
        self._dirty = False

    # ── Loading and saving ─────────────────────────────────────────────────

    async def async_load(self) -> None:
        data = await self._store.async_load()
        data = data if isinstance(data, dict) else {}
        for kind in KINDS:
            for key, name in _pairs(data.get(kind)):
                name = str(name or "").strip() if isinstance(name, str) else ""
                if name:
                    self._names[kind][key] = name
            seen = (data.get("seen") or {}) if isinstance(data.get("seen"), dict) else {}
            for key in seen.get(kind) or ():
                if _whole(key) and key >= 0:
                    self._seen[kind].add(key)
            former = data.get("former") if isinstance(data.get("former"), dict) else {}
            for key, names in _pairs(former.get(kind)):
                kept = [str(n).strip() for n in names or ()
                        if isinstance(n, str) and str(n).strip()] if isinstance(
                            names, list) else []
                if kept:
                    self._former[kind][key] = kept[-FORMER_MAX:]

    def _data(self) -> dict[str, Any]:
        return {
            **{kind: {str(k): v for k, v in sorted(self._names[kind].items())}
               for kind in KINDS},
            "seen": {kind: sorted(self._seen[kind]) for kind in KINDS},
            "former": {kind: {str(k): list(v) for k, v in sorted(self._former[kind].items())}
                       for kind in KINDS},
        }

    async def async_save(self) -> None:
        self._dirty = False
        await self._store.async_save(self._data())

    async def async_save_if_changed(self) -> None:
        """Written once, after a sync dropped or remembered anything."""
        if self._dirty:
            await self.async_save()

    # ── Reading ───────────────────────────────────────────────────────────

    def get(self, kind: str, key: int) -> str | None:
        return self._names.get(kind, {}).get(key)

    def items(self, kind: str) -> list[tuple[int, str]]:
        return sorted(self._names.get(kind, {}).items())

    def seen(self, kind: str) -> list[int]:
        return sorted(self._seen.get(kind, ()))

    def former(self, kind: str, key: int) -> list[str]:
        return list(self._former.get(kind, {}).get(key, ()))

    def all_names(self) -> list[str]:
        """Every name held here, typed or former: the Report Log masks them."""
        out: list[str] = []
        for kind in KINDS:
            out.extend(self._names[kind].values())
            for names in self._former[kind].values():
                out.extend(names)
        return out

    # ── Writing ───────────────────────────────────────────────────────────

    async def async_set(self, changes: dict[tuple[str, int], str | None],
                        shown: Callable[[str, int], str | None],
                        lockly: Callable[[str, int], str | None]
                        ) -> list[tuple[str, int, str | None, str | None]]:
        """The user's boxes: `(kind, key) -> text` (None or empty clears it;
        text equal to Lockly's name clears it too). `shown` and `lockly` give
        the shown name and Lockly's name now. Returns, for each name whose
        shown text changed, `(kind, key, old shown, new shown)`; one save."""
        out: list[tuple[str, int, str | None, str | None]] = []
        changed = cleared = 0
        for (kind, key), text in changes.items():
            if kind not in self._names:
                continue
            before = shown(kind, key)
            text = str(text or "").strip()
            if not text or text == (lockly(kind, key) or None):
                if self._names[kind].pop(key, None) is not None:
                    cleared += 1
            elif self._names[kind].get(key) != text:
                self._names[kind][key] = text
                changed += 1
            after = shown(kind, key)
            if before != after:
                self.add_former(kind, key, before, after)
                out.append((kind, key, before, after))
        if changed or cleared or out:
            await self.async_save()
            self._logs("names_edited", changed=changed, cleared=cleared,
                      kinds=sorted({kind for kind, _k, _o, _n in out}), shown=len(out))
        return out

    def drop(self, kind: str, keys: Iterable[int], *, removed: bool) -> None:
        """A sync's verdict on the user's names for these keys: Lockly's
        changed (`removed` False) or no longer lists them (`removed` True,
        their former names go too). Saved with the sync
        (`async_save_if_changed`)."""
        keys = list(keys)       # read twice below
        gone = [k for k in keys if self._names[kind].pop(k, None) is not None]
        if removed:
            for key in keys:
                if self._former[kind].pop(key, None) is not None:
                    self._dirty = True
        if gone:
            self._dirty = True
            self._logs("name_edits_dropped", kind=kind, keys=sorted(gone),
                      reason="lockly_removed" if removed else "lockly_changed")

    def add_former(self, kind: str, key: int, old: str | None, new: str | None) -> None:
        """`old` was shown for this slot, and `new` is now: `old` is kept as a
        former name (`new` is taken out, it is shown again)."""
        former = [n for n in self._former[kind].get(key, []) if n != new]
        if old and old != new:
            former = [n for n in former if n != old] + [old]
        former = former[-FORMER_MAX:]
        if former != self._former[kind].get(key, []):
            self._dirty = True
            if former:
                self._former[kind][key] = former
            else:
                self._former[kind].pop(key, None)
            self._logs("name_former_added", kind=kind, key=key, count=len(former))

    def note_seen(self, kind: str, key: int) -> bool:
        """A record used this slot and it has no name: kept, once, so the page
        offers a box for it. True when it is new."""
        if kind not in self._seen or key in self._seen[kind]:
            return False
        self._seen[kind].add(key)
        self._dirty = True      # written at unload if the timer has not run
        self._store.async_delay_save(self._data, SAVE_DELAY_S)
        self._logs("name_seen_noted", kind=kind, slot=key)
        return True

    # ── Logs ──────────────────────────────────────────────────────────────

    def to_log(self) -> dict[str, Any]:
        """Kinds, keys and name lengths. Never a name."""
        return {
            "edited": {kind: {str(k): len(v) for k, v in sorted(self._names[kind].items())}
                       for kind in KINDS if self._names[kind]},
            "seen": {kind: sorted(self._seen[kind]) for kind in KINDS if self._seen[kind]},
            "former": {kind: {str(k): len(v) for k, v in sorted(self._former[kind].items())}
                       for kind in KINDS if self._former[kind]},
        }


def _whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _pairs(table: Any) -> list[tuple[int, Any]]:
    """A `{"<key>": value}` table from disk as `(int key, value)`, skipping a
    key that is not a number."""
    if not isinstance(table, dict):
        return []
    # `isdecimal`, not `isdigit`: "²" passes `isdigit` and `int` refuses it.
    return [(int(k), v) for k, v in table.items() if str(k).isdecimal()]
