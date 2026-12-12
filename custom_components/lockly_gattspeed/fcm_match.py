"""Which Wi-Fi push and which Cloud Notifications push are one change (rework #49).

Both pushes of one change carry Lockly's own time stamp, in milliseconds, and
the way the bolt went. `same_change` finds, among the pushes of the other kind
still unpaired, the oldest one that moved the bolt the same way with a stamp
close enough. It is used both ways round: a Wi-Fi push looks among the Cloud
Notifications pushes that came first, and a Cloud Notifications push among the
changes the Wi-Fi push brought.

Pure: the standard library only, no Home Assistant and nothing of the
integration's own. The window is given by the caller, so the console's own
number is the one used.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any


def same_change(locked: bool, stamp_ms: int, others: Iterable[Mapping[str, Any]],
                window_ms: int) -> Mapping[str, Any] | None:
    """The first item of `others` (oldest first, newest last) not yet paired
    (its `fcm` None or absent), moving the bolt the same way (`locked`), whose
    `stamp_ms` is within `window_ms` of `stamp_ms`, the edge inside; else
    None. `others` is not changed."""
    for item in others:
        if item.get("fcm") is not None:
            continue
        if item["locked"] is not locked:
            continue
        if abs(stamp_ms - item["stamp_ms"]) <= window_ms:
            return item
    return None
