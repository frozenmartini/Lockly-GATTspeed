"""What a config entry carries at runtime.

`entry.runtime_data` rather than `hass.data[DOMAIN][entry_id]`: the typed
alias below is what makes every platform's `entry.runtime_data.link` resolve
to a `LocklyLink` without a cast.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.config_entries import ConfigEntry

from .link import LocklyLink
from .logs import Logs


@dataclass
class LocklyGattspeedData:
    """Everything the platforms need from setup."""

    link: LocklyLink
    logs: Logs
    tokens: Any = None
    """The entry's `token_cache.CloudTokenCache`: one Lockly token, shared by
    every cloud caller and kept across restarts."""
    report: Any = None
    """The entry's `report_sink.ReportSink`: the lock's Report Log, which its
    switch starts and stops."""


type LocklyGattspeedConfigEntry = ConfigEntry[LocklyGattspeedData]
