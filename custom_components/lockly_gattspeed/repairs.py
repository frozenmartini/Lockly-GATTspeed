"""The fix flow of the notification settings' notice (rework #39; power
saving added 2026-12-01; the notice itself is `push_notice.py`).

Its fix offers two rows: *Correct the notification settings on the lock for
me* turns the switches that are off on and sets power saving to normal, each
read back (owner, 2026-12-01: "the fix is button correct the notification
settings on the lock for me"); *I'll change them in the Lockly app* clears the
notice at once, and the next check raises it again if anything is still wrong.
Nothing here moves the push option or writes the cloud.

The missed-notification notice's fix (rework #66, `fcm_notice.py`) is
`FcmMissingRepairFlow`: it asks first, and only on the person's press checks
the lock's subscription on Lockly's push server; a subscription that is gone is
added back only on a second press. Opening the notice sends nothing.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.repairs import RepairsFlow, RepairsFlowResult
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from . import fcm_hub
from .account import ACCOUNT_ISSUE_PREFIX
from .account_repair import AccountSignInRepairFlow
from .fcm_notice import FCM_MISSING_ISSUE
from .push_notice import off_words


class _EntryRepairFlow(RepairsFlow):
    """A fix flow for one lock entry's notice: the entry, its link, and
    whether the lock is not set up."""

    def __init__(self, entry: Any) -> None:
        super().__init__()
        self.entry = entry

    def _link(self) -> Any:
        data = getattr(self.entry, "runtime_data", None)
        return getattr(data, "link", None)

    def _not_loaded(self) -> bool:
        return self.entry.state is not ConfigEntryState.LOADED or self._link() is None


class PushSwitchesRepairFlow(_EntryRepairFlow):
    """The notice's fix: correct the settings, or leave them to the person."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> RepairsFlowResult:
        # Home Assistant hands the init step `{"issue_id": ...}`: ignored.
        if self._not_loaded():
            return self.async_abort(reason="not_loaded")
        return self.async_show_menu(
            step_id="init",
            menu_options=["turn_on", "myself"],
            description_placeholders={
                "settings": off_words(list(getattr(self._link(), "push_notice_wrong", []))),
                # The first row's second line: what the tap turns on and off.
                "fix": str(getattr(self._link(), "push_notice_fix", ""))},
        )

    async def async_step_turn_on(self, user_input: dict[str, Any] | None = None) -> RepairsFlowResult:
        """One connection: read, the sets that are needed, read back. All
        right ends the flow (Home Assistant deletes the notice); anything
        else aborts, which keeps it."""
        link = self._link()
        if self._not_loaded():
            return self.async_abort(reason="not_loaded")
        outcome, wrong = await link.async_turn_push_switches_on()
        if outcome == "fixed":
            return self.async_create_entry(data={})
        if outcome == "still_wrong":
            return self.async_abort(reason="still_wrong",
                                    description_placeholders={"settings": off_words(wrong)})
        if outcome == "not_confirmed":
            return self.async_abort(reason="not_confirmed")
        return self.async_abort(reason="unreachable")

    async def async_step_myself(self, user_input: dict[str, Any] | None = None) -> RepairsFlowResult:
        """The person will do it: the notice goes at once (owner, 2026-11-22:
        "When user tap I'll do it myself. Notice clear right away. Detect
        again next A3")."""
        link = self._link()
        if link is not None:
            link.push_notice_wrong = []
            link.push_notice_fix = ""
            link.logs("push_switches_notice", state="dismissed")
        return self.async_create_entry(data={})


class FcmMissingRepairFlow(_EntryRepairFlow):
    """The missed-notification notice's fix (rework #66; the owner's flow,
    2026-12-05): ask, check the subscription, then subscribe again or say the
    server seems to work. Forms only; every Lockly call is on a press."""

    def _words(self) -> dict[str, str]:
        link = self._link()
        return {"lock": str(getattr(link, "name", None) or self.entry.title)}

    def _outcome(self, press: str, outcome: str, count: int | None) -> None:
        """`fcm_channel_check`: which press, its outcome slug and a count."""
        link = self._link()
        if link is not None:
            link.logs("fcm_channel_check", step=press, outcome=outcome, channel_count=count)

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> RepairsFlowResult:
        # Home Assistant hands the init step `{"issue_id": ...}`: never a
        # press. Opening the notice shows the question and sends nothing.
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input: dict[str, Any] | None = None) -> RepairsFlowResult:
        if self._not_loaded():
            return self.async_abort(reason="not_loaded")
        if user_input is None:
            return self.async_show_form(step_id="confirm", description_placeholders=self._words())
        outcome, count = await fcm_hub.async_check_channel(self.hass, self.entry)
        self._outcome(press="check", outcome=outcome, count=count)
        if outcome == "missing":
            return await self.async_step_subscribe()
        if outcome == "present":
            return await self.async_step_server_ok()
        return self._failed(outcome)

    async def async_step_subscribe(self, user_input: dict[str, Any] | None = None) -> RepairsFlowResult:
        if self._not_loaded():
            return self.async_abort(reason="not_loaded")
        if user_input is None:
            return self.async_show_form(step_id="subscribe", description_placeholders=self._words())
        outcome, count = await fcm_hub.async_add_channel(self.hass, self.entry)
        self._outcome(press="subscribe", outcome=outcome, count=count)
        if outcome == "added":
            # Ends the flow: Home Assistant deletes the notice.
            return self.async_create_entry(data={})
        return self._failed(outcome)

    async def async_step_server_ok(self, user_input: dict[str, Any] | None = None) -> RepairsFlowResult:
        if user_input is None:
            return self.async_show_form(step_id="server_ok", description_placeholders=self._words())
        # OK: the notice goes; three more misses raise it again (owner, D4b).
        return self.async_create_entry(data={})

    def _failed(self, outcome: str) -> RepairsFlowResult:
        """An abort keeps the notice."""
        reason = outcome if outcome in ("not_in_hub", "not_added") else "unreachable"
        return self.async_abort(reason=reason, description_placeholders=self._words())


async def async_create_fix_flow(hass: HomeAssistant, issue_id: str,
                                data: dict[str, Any] | None) -> RepairsFlow:
    """Home Assistant's entry point for a fixable issue of this domain."""
    if issue_id.startswith(ACCOUNT_ISSUE_PREFIX):
        return AccountSignInRepairFlow(issue_id.removeprefix(ACCOUNT_ISSUE_PREFIX))
    entry_id = (data or {}).get("entry_id")
    entry = hass.config_entries.async_get_entry(entry_id) if entry_id else None
    if entry is None:
        return _GoneFlow()
    if issue_id.startswith(f"{FCM_MISSING_ISSUE}_"):
        return FcmMissingRepairFlow(entry)
    return PushSwitchesRepairFlow(entry)


class _GoneFlow(RepairsFlow):
    """The notice's lock entry is gone: nothing to fix."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> RepairsFlowResult:
        return self.async_abort(reason="not_loaded")
