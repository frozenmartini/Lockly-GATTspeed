"""Reading the sentence of Lockly's phone notification (rework #49).

The sentence is the text of the notification Lockly sends to a phone. It is
read as registered in English. It names the lock by that lock's name in the
Lockly app. The direction of the bolt, the person and the method are taken
from it (the method as a `dispatch` method id, plan 2026-12-11, 4.1); any
other sentence is not parsed.

Three functions, all pure (standard library only, no logging):

- ``which_lock`` says which lock a notification is about, by name only.
- ``parse`` reads the direction, the person and the method out of the sentence.
- ``slot_of`` turns a person's name into that person's stored slot.

The shapes ``parse`` reads, where ``<lock>`` is the lock's name and
``<person>`` the person's name as Lockly wrote it (comparisons are exact,
case included; nothing is lower-cased):

    <lock> is locked
    <lock> is auto-locked
    <lock> is unlocked
    <lock> is locked manually
    <lock> is unlocked manually
    <lock> is locked by <person>
    <lock> is unlocked by <person>
    <lock> is locked by <person> with <method>
    <lock> is unlocked by <person> with <method>

and, under a title that is the lock's name itself, ``Unlocked by eBadge`` and
``Locked by eBadge``. ``the admin`` and ``the administrator`` are persons like
any other in ``parse``; ``slot_of`` gives them slot 0.

``<lock> is unlocked via Alexa`` (and ``via Google``) is left unread on
purpose: Alexa's and Google's records wait for the person's name, which the
lock's own record gives, and a sentence read as "no person" would send them
unnamed.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

LOCKLY_TITLE = "LOCKLY"
"""The title of every notification but the eBadge's on a hub lock (whose title is the lock's name)."""

ADMINS = ("the admin", "the administrator")

WITH_METHODS = {"Visage": "face"}
"""The method after `` with ``, as a method id. Only "Visage" has been seen
(`docs/FCM/`); another word is added when it is seen."""
OTHER = "other"


def which_lock(title: str, body: str, names: Iterable[str]) -> str | None:
    """The name of the lock a notification is about, or None.

    Under the ``LOCKLY`` title it is the longest non-empty name in ``names``
    that the body begins with, followed by ``" is "``; the longest wins, so a
    name that itself holds ``" is "`` is still found. A title that is itself
    one of the non-empty names gives that name (the eBadge shape). Anything
    else gives None.
    """
    names = [n for n in names if n]
    if title == LOCKLY_TITLE:
        best: str | None = None
        for n in names:
            if body.startswith(n + " is ") and (best is None or len(n) > len(best)):
                best = n
        return best
    if title in names:
        return title
    return None


def parse(title: str, body: str, name: str) -> tuple[bool, str | None, str] | None:
    """``(locked, person, method)`` read from a notification about ``name``,
    or None.

    ``person`` is the text as Lockly wrote it, ``the admin`` and
    ``the administrator`` included, with a trailing `` with <method>`` cut off
    at its last `` with ``; it is None when the sentence names nobody.
    ``method`` is a method id: ``hand`` for "locked manually" and "unlocked
    manually", ``hardware_autolock`` for "auto-locked", the word after the
    last `` with `` by ``WITH_METHODS`` ("Visage" is ``face``), ``ebadge``
    for the eBadge shape, and ``other`` for anything else. None is returned
    for any sentence that is not one of the shapes in the module docstring.
    """
    if title == LOCKLY_TITLE:
        prefix = name + " is "
        if not body.startswith(prefix):
            return None
        rest = body[len(prefix):]
        if rest == "locked":
            return (True, None, OTHER)
        if rest == "auto-locked":
            return (True, None, "hardware_autolock")
        if rest == "locked manually":
            return (True, None, "hand")
        if rest == "unlocked":
            return (False, None, OTHER)
        if rest == "unlocked manually":
            return (False, None, "hand")
        if rest.startswith("locked by "):
            locked, who = True, rest[len("locked by "):]
        elif rest.startswith("unlocked by "):
            locked, who = False, rest[len("unlocked by "):]
        else:
            return None
        head, sep, method = who.rpartition(" with ")
        person = head if sep else who
        if not person:
            return None
        return (locked, person, WITH_METHODS.get(method, OTHER) if sep else OTHER)
    if title == name:
        if body == "Unlocked by eBadge":
            return (False, None, "ebadge")
        if body == "Locked by eBadge":
            return (True, None, "ebadge")
        return None
    return None


def _collapsed(text: str) -> str:
    """``text`` with each run of whitespace made one space and the ends stripped."""
    return " ".join(text.split())


def slot_of(person: str, people: Mapping[int, tuple[str, str]]) -> int | None:
    """The stored slot of ``person``, or None.

    ``the admin`` and ``the administrator`` are slot 0. Otherwise it is the one
    slot whose first name, a space and last name, with whitespace collapsed
    and the ends stripped, equals ``person`` collapsed the same way. No match,
    or more than one, gives None.
    """
    if person in ADMINS:
        return 0
    wanted = _collapsed(person)
    found = [
        slot
        for slot, (first, last) in people.items()
        if _collapsed(f"{first} {last}") == wanted
    ]
    return found[0] if len(found) == 1 else None
