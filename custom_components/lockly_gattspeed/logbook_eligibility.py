"""Which locks have a Logbook (owner, 2026-10-12, Q-C; push, 2026-11-13).

A lock has a **source** when it has a **configured** door contact, **or** is
handled as an Apple Home lock, **or** has push notifications on that have
reached us, **or** its advert record is heard (rework #64). Without any of
them, the lock's log is read too rarely to keep up ("it could be days",
owner 2026-10-07).

Two things follow the source, each by its own question (rework #63; owner,
2026-11-30: "Follows the sources"):

* the **automation event** (`lockly_gattspeed_event`): `event_eligible`;
* the **Logbook** -- its rows, the Logbook sensor and its device:
  `logbook_eligible`. The same answer, except for a Logbook the user has
  switched off on the lock's Logbook page (`CONF_LOGBOOK`, rework #108; owner,
  2026-12-13): `off`, and the event is left alone.

*Configured*, not *answering*: a contact that is temporarily unavailable still
qualifies, because it is still the contact the lock's reads follow.

*Push* (rework #12, folded into #50; owner, 2026-11-13: "Yes count push",
2026-11-16: "Push definitely should count"): the push listener was started
(`push_wanted`, as the *Wi-Fi push* option and the listener's own start
decide), and the lock has sent at least one report that moved the bolt
(`push_heard`), which shows the app's notifications are on. It stays while
push is on, whether or not reports keep coming. The report is remembered
across a restart (`CONF_PUSH_HEARD`), so the Logbook is there at setup and
does not wait for the lock's next report.

*The advert record* (rework #64; owner, 2026-11-30: "Yes advert count as main
source. It comes automatically and not optional as door sensor"): a readable
record of the lock's own log was heard in its advertisement since the start
(`AdvertMixin.advert_source`), and no page that switched the advert off for
disagreeing with the lock's log has had its own records taken yet. Nothing is kept across a restart: the advert
repeats, so the first copy comes soon after a start.

The predicate reads the link's facts directly, so it is right at any moment;
the hooks below only tell whoever listens that it may have changed. The
places that change a fact call `LogbookEligibility.changed()`:
`DoorMixin.change_door_contact` (a contact set, swapped or removed in
Options), `AppleHomeMixin._set_homekit_paired` (the HomeKit trigger, the
setup's prime, the forget), `PushMixin.set_push_wanted` (the listener started
or the option switched off), `PushMixin._note_push_heard` (the first
report) and `AdvertMixin` (the first readable advert record, and the advert
switched off, once the page that did it has been taken). Apple Home use, the first report and the first advert record
normally arrive after the
platforms are set up, so the Logbook sensor is created later through this,
not only at setup.

What stays whatever the answer is: reads, the cursor, the bolt's state, the
Report Log, diagnostics, and the developer journal.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

WHY_CONTACT = "contact"
WHY_APPLE_HOME = "apple_home"
WHY_PUSH = "push"
WHY_ADVERT = "advert"
WHY_NONE = "none"
WHY_OFF = "off"
"""The user switched the lock's Logbook off (`CONF_LOGBOOK`, rework #108)."""


def source_why(link: Any) -> str:
    """The lock's source: `contact`, `apple_home`, `push`, `advert` or `none`,
    in that order of precedence."""
    if getattr(link, "door_contact", None) is not None:
        return WHY_CONTACT
    if getattr(link, "homekit_mode", False):
        return WHY_APPLE_HOME
    if getattr(link, "push_wanted", False) and getattr(link, "push_heard", False):
        return WHY_PUSH
    if getattr(link, "advert_source", False):
        return WHY_ADVERT
    return WHY_NONE


def event_eligible(link: Any) -> bool:
    """Whether this lock fires the automation event right now: it has a
    source. Never asks about the Logbook (rework #63)."""
    return source_why(link) != WHY_NONE


def logbook_why(link: Any) -> str:
    """Why this lock has a Logbook: `off` when the user switched it off on
    the Logbook page (rework #108; the event is left alone, `event_eligible`),
    else its source, or `none`."""
    if not getattr(link, "logbook_on", True):
        return WHY_OFF
    return source_why(link)


def logbook_eligible(link: Any) -> bool:
    """Whether this lock has a Logbook right now: its rows, the Logbook
    sensor and its device."""
    return logbook_why(link) not in (WHY_NONE, WHY_OFF)


class LogbookEligibility:
    """The link's eligibility, told to its listeners when it changes.

    One per link (`link.eligibility`). Listeners are called as `cb(eligible)`
    only when the answer flips; the `logbook_eligibility` logs record is
    written when the answer or its reason changes, and once at `start`.
    """

    def __init__(self, link: Any) -> None:
        self._link = link
        self._listeners: list[Callable[[bool], None]] = []
        self._seen: tuple[bool, str] | None = None

    @property
    def eligible(self) -> bool:
        return logbook_eligible(self._link)

    @property
    def why(self) -> str:
        return logbook_why(self._link)

    def start(self) -> None:
        """The setup's first answer, written down once."""
        self.changed()

    def subscribe(self, cb: Callable[[bool], None]) -> Callable[[], None]:
        """Listen for a flip. The caller reconciles after subscribing: the
        answer may already have changed before there was anyone to tell."""
        self._listeners.append(cb)

        def remove() -> None:
            if cb in self._listeners:
                self._listeners.remove(cb)

        return remove

    def changed(self) -> None:
        """A fact may have changed: write it down and tell the listeners
        if the answer flipped. Safe to call at any time and as often as asked."""
        eligible, why = self.eligible, self.why
        seen, self._seen = self._seen, (eligible, why)
        if seen == (eligible, why):
            return
        self._link.logs("logbook_eligibility", eligible=eligible, why=why)
        if seen is not None and seen[0] == eligible:
            return
        for cb in list(self._listeners):
            cb(eligible)
