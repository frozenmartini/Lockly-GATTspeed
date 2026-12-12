"""The repair notice for a lock whose Cloud Notifications stopped (rework #66).

Raised when three Wi-Fi pushes in a row that moved the bolt found no Cloud
Notifications push (`link_fcm`); cleared at the next one that pairs, and
taken away wherever the lock leaves its account's listener. Its fix flow is
`repairs.FcmMissingRepairFlow`: it asks, then checks the lock's subscription on
Lockly's push server (`fcm_hub.async_check_channel`), only on the person's
press. Not persistent: a restart or reload takes it away, and the count starts
again.
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN

FCM_MISSING_ISSUE = "fcm_missing"
"""The notice's translation key; its id is this plus `_` and the entry id."""


def fcm_issue_id(entry_id: str) -> str:
    """One notice per lock entry."""
    return f"{FCM_MISSING_ISSUE}_{entry_id}"


def _active(hass: HomeAssistant, iid: str) -> bool:
    """Whether the notice is up. A non-persistent notice from before a
    restart stays in the registry as an inactive record."""
    issue = ir.async_get(hass).async_get_issue(DOMAIN, iid)
    return issue is not None and getattr(issue, "active", True)


@callback
def async_raise_fcm_notice(hass: HomeAssistant, entry: Any, link: Any, changes: int) -> None:
    """Raise the notice unless it is up already."""
    iid = fcm_issue_id(entry.entry_id)
    if _active(hass, iid):
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        iid,
        config_entry_id=entry.entry_id,
        data={"entry_id": entry.entry_id},
        is_fixable=True,
        is_persistent=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=FCM_MISSING_ISSUE,
        translation_placeholders={"lock": str(link.name)},
    )
    link.logs("fcm_missing", state="raised", changes=changes)


@callback
def async_clear_fcm_notice(hass: HomeAssistant, entry: Any, link: Any) -> None:
    """A Cloud Notifications push paired again: the notice goes, if up."""
    iid = fcm_issue_id(entry.entry_id)
    if not _active(hass, iid):
        return
    ir.async_delete_issue(hass, DOMAIN, iid)
    link.logs("fcm_missing", state="cleared")


@callback
def async_delete_fcm_notice(hass: HomeAssistant, entry: Any, link: Any, why: str) -> None:
    """The lock left its account's listener (Cloud Notifications off, the
    sign-in gone, another account, unload): the notice goes, if up."""
    iid = fcm_issue_id(entry.entry_id)
    if ir.async_get(hass).async_get_issue(DOMAIN, iid) is None:
        return
    ir.async_delete_issue(hass, DOMAIN, iid)
    link.logs("fcm_missing", state="deleted", why=why)
