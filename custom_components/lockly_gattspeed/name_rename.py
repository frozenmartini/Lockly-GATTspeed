"""A rename reaches the phones' lists (rework #108).

Owner, 2026-12-13: "Yes. Rename in logbook, rename system wide." Everything
that reads a lock's names (new Logbook entries, the automation event, the
phone notification's text, the "Last operator" sensor) follows a rename by
itself, because it asks the names stores. Each phone's *Only these people*
list is stored text in the Paddock's phone sub-entries
(`notify_phones.CONF_NOTIFY`, `PEOPLE`), one flat list for every lock, so it
is rewritten here: the old text is replaced by the new, or, when another
person or slot on a loaded lock still shows the old text, the new is added
beside it. An automation's saved *Who* is the user's own configuration and is
never rewritten; it keeps matching by the slot's former names
(`link.former_names`).

The write never reloads the Paddock: a `notify`-only change is left out of
what its update listener compares (`paddock._entry_shape`), and an unloaded
Paddock has no listener.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any

from .const import DOMAIN
from .notify_phones import CONF_KIND, CONF_NOTIFY, PADDOCK_KIND, PEOPLE, SUBENTRY_PHONE


def is_lock(entry: Any) -> bool:
    """A lock's entry: `paddock_kinds.is_lock`'s test, inline so this public
    module imports nothing of the Paddock's (as `account._is_lock`)."""
    return (entry.data.get(CONF_KIND) is None
            and getattr(entry, "source", None) != "ignore")


def is_paddock(entry: Any) -> bool:
    return entry.data.get(CONF_KIND) == PADDOCK_KIND


def shown_names(hass: Any) -> set[str]:
    """Every name a loaded lock shows now: its people and its credentials'
    labels, the set the phone form offers (`PaddockPhoneFlow._people`)."""
    out: set[str] = set()
    for entry in hass.config_entries.async_entries(DOMAIN):
        if not is_lock(entry):
            continue
        link = getattr(getattr(entry, "runtime_data", None), "link", None)
        if link is None:
            continue
        out.update(str(n) for n in (getattr(link, "user_names", None) or {}).values() if n)
        credentials = getattr(link, "credential_names", None)
        if credentials is not None:
            out.update(credentials.labels())
    return out


def async_apply_renames(hass: Any, changes: Iterable[tuple[str | None, str | None]],
                        logs: Callable[..., Any]) -> int:
    """Rewrite every phone's *Only these people* list for these shown-name
    changes, `(old, new)`, from any lock. Returns how many phones were
    written. Counts only in the logs file, never a name."""
    pairs = [(old, new) for old, new in changes if old and new and old != new]
    if not pairs:
        return 0
    paddock = next((e for e in hass.config_entries.async_entries(DOMAIN) if is_paddock(e)),
                   None)
    if paddock is None:
        logs("phone_people_not_renamed", reason="no_paddock", renames=len(pairs))
        return 0
    shown = shown_names(hass)
    written = 0
    for sub in list((getattr(paddock, "subentries", None) or {}).values()):
        if getattr(sub, "subentry_type", None) != SUBENTRY_PHONE:
            continue
        notify = sub.data.get(CONF_NOTIFY)
        if not isinstance(notify, Mapping):
            continue
        people = notify.get(PEOPLE)
        if not isinstance(people, list) or not people:
            continue
        new_people = _renamed(people, pairs, shown)
        if new_people != people:
            hass.config_entries.async_update_subentry(
                paddock, sub, data={**sub.data, CONF_NOTIFY: {**notify, PEOPLE: new_people}})
            written += 1
    logs("phone_people_renamed", phones=written, renames=len(pairs))
    return written


def _renamed(people: list[Any], pairs: list[tuple[str, str]], shown: set[str]) -> list[Any]:
    """One phone's list after the renames, every entry read once against the
    list as it was (a name one slot just took is not renamed again, and a
    swap stays a swap): the old text replaced in place, or kept with the new
    added after it when a slot this batch did not rename to it still shows
    it. Duplicates are dropped."""
    mapping: dict[str, str] = {}
    for old, new in pairs:
        mapping.setdefault(old, new)
    # A name shown now only because this batch renamed a slot to it says
    # nothing about the slot the list meant.
    still = shown - {new for _old, new in pairs}
    out: list[Any] = []
    for name in people:
        new = mapping.get(name) if isinstance(name, str) else None
        if (new is None or name in still) and name not in out:
            out.append(name)
        if new is not None and new not in out:
            out.append(new)
    return out
