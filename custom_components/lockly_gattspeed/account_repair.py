"""Repair a Lockly account sign-in without selecting a lock."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components.repairs import RepairsFlow, RepairsFlowResult
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD

from .account_signin import AccountMismatch, AccountStorageError, SignInChanged, active_accounts, async_sign_in
from .cloud import CloudAuthError, CloudError


class AccountSignInRepairFlow(RepairsFlow):
    def __init__(self, account_id: str) -> None:
        self.account_id = account_id

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> RepairsFlowResult:
        manager = active_accounts(self.hass)
        if manager is None or self.account_id not in manager.records:
            return self.async_abort(reason="account_unavailable")
        errors = {}
        if user_input is not None and CONF_EMAIL in user_input:
            try:
                await async_sign_in(
                    self.hass, self.account_id, user_input[CONF_EMAIL], user_input[CONF_PASSWORD],
                    revision=self._revision,
                )
            except AccountMismatch:
                errors["base"] = "account_mismatch"
            except SignInChanged:
                errors["base"] = "account_changed"
            except AccountStorageError:
                errors["base"] = "account_storage"
            except CloudAuthError:
                errors["base"] = "cloud_auth"
            except (CloudError, TimeoutError, OSError):
                errors["base"] = "cloud_unreachable"
            else:
                return self.async_create_entry(data={})
        if (record := manager.records.get(self.account_id)) is None:
            return self.async_abort(reason="account_unavailable")
        self._revision = manager.revision(self.account_id)
        return self.async_show_form(
            step_id="init", errors=errors,
            data_schema=vol.Schema({vol.Required(CONF_EMAIL): str, vol.Required(CONF_PASSWORD): str}),
            description_placeholders={"reason": record.get("reason", "")},
        )
