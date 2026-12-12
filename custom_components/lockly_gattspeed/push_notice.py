"""The repair notice for a lock's notification settings (rework #39; power
saving added 2026-12-01): raised and cleared from each check. Its fix flow is
`repairs.py`.

A Wi-Fi lock tells the Lockly account about its changes only while its
notification switches are on and power saving does not put its Wi-Fi to sleep
or off. When a check (`link_push_switches.py`) finds *Lock Activity*, *Lock
Activity of own* or, on a lock paired to Apple Home, the HomeKit push switch
off, or power saving on, one notice per lock lists only those settings, each
with its state (owner, 2026-12-01: "Only the one that's wrong setting will
show", so that a person who changes them in the app has the list). The notice
only tells (owner, 2026-11-22: "Leave user push switch alone. Don't turn off
for them. Only notify them.").
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN
from .link_push_switches import fix_words, wrong_settings

PUSH_SWITCHES_ISSUE = "push_switches_off"
"""The notice's translation key; its id is this plus the entry id. Kept from
rework #39, when it named only switches that were off, so a notice already
raised (or ignored) keeps its id."""


def push_issue_id(entry_id: str) -> str:
    """One notice per lock entry."""
    return f"{PUSH_SWITCHES_ISSUE}_{entry_id}"


def off_words(off: list[str]) -> str:
    """The settings as one plain phrase: "A", "A and B", "A, B and C"."""
    if len(off) <= 1:
        return "".join(off)
    return ", ".join(off[:-1]) + " and " + off[-1]


@callback
def async_update_push_notice(hass: HomeAssistant, entry: Any, link: Any,
                             flags: dict[str, Any], trigger: str) -> None:
    """Raise or clear the notice from one check's switches and the lock's
    power saving mode as last read (`link.power_saving_mode`)."""
    iid = push_issue_id(entry.entry_id)
    wrong = wrong_settings(flags, paired=link.homekit_mode,
                           mode=link.power_saving_mode)
    registry = ir.async_get(hass)
    link.push_notice_wrong = wrong
    link.push_notice_fix = fix_words(flags, paired=link.homekit_mode,
                                     mode=link.power_saving_mode)
    if wrong:
        ir.async_create_issue(
            hass,
            DOMAIN,
            iid,
            config_entry_id=entry.entry_id,
            data={"entry_id": entry.entry_id},
            is_fixable=True,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=PUSH_SWITCHES_ISSUE,
            translation_placeholders={"name": str(link.name), "settings": off_words(wrong)},
        )
        link.logs("push_switches_notice", state="raised", trigger=trigger, wrong=wrong)
    elif registry.async_get_issue(DOMAIN, iid) is not None:
        ir.async_delete_issue(hass, DOMAIN, iid)
        link.logs("push_switches_notice", state="cleared", trigger=trigger)


@callback
def async_delete_push_notice(hass: HomeAssistant, entry: Any, link: Any, why: str) -> None:
    """Take the notice away (push switched off, sign-in gone, unload)."""
    iid = push_issue_id(entry.entry_id)
    link.push_notice_wrong = []
    link.push_notice_fix = ""
    if ir.async_get(hass).async_get_issue(DOMAIN, iid) is None:
        return
    ir.async_delete_issue(hass, DOMAIN, iid)
    link.logs("push_switches_notice", state="deleted", why=why)
