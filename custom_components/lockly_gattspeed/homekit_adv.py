"""The Apple HomeKit Bluetooth advertisement, parsed.

Pure: nothing from Home Assistant, nothing that logs. Shared by the HomeKit
read trigger (`homekit_trigger.py`, shipped) and the development recorder
(`homekit_watch.py` in the private development overlay, `_dev`), which no
published install has -- so the trigger must never import the recorder.

Two advertisements (HomeKit ADK, `HAPBLEAccessoryServer+Advertising.c`, HAP R14
section 7.4.2), both Apple manufacturer data: **regular, type `0x06`**, in the
clear, carrying the global state number that steps at every state change; and
**encrypted notice, type `0x11`**, broadcast for a few seconds after a change.
Identifiers are returned as short one-way tags, never as bytes; the one
exception is `device_id`, which Home Assistant's own HomeKit Controller needs
to be matched against, and which is never logged or recorded.
"""

from __future__ import annotations

import hashlib
from typing import Any

APPLE_MFR_ID = 76
HK_REGULAR = 0x06
HK_ENCRYPTED = 0x11
DOOR_LOCK = 6
"""The HomeKit accessory category of a door lock."""

REGULAR_MIN = 15
"""Type, length byte, flags, id 6, category 2, counter 2, configuration, version."""
ENCRYPTED_MIN = 8
"""Type, length byte and the 6-byte advertising id; the rest is ciphertext."""

STALE_STEP = 32767
"""A counter "step" larger than this is a copy from behind, not a change: the
counter only rises, and a real change moves it by a few."""

ENCRYPTED_KEEP = 32
"""How many recent encrypted notices are remembered per advertiser. A burst is
3-5; each carries a fresh counter, so a real one is never among the last 32."""

def tag(raw: bytes) -> str:
    """A short one-way label for an identifier: equal in, equal out."""
    return hashlib.sha256(raw).hexdigest()[:8]


def parse_homekit(apple: bytes | None) -> dict[str, Any] | None:
    """The readable fields of an Apple manufacturer payload, or None if empty.

    `apple` is Home Assistant's `manufacturer_data[76]`: the company id is
    already stripped, so byte 0 is the Apple message type.
    """
    if not apple:
        return None
    kind = apple[0]
    if kind == HK_REGULAR:
        if len(apple) < REGULAR_MIN:
            return {"kind": "regular", "short_bytes": len(apple)}
        return {
            "kind": "regular",
            "paired": not apple[2] & 0x01,
            "status_flags": apple[2],
            "dev_tag": tag(bytes(apple[3:9])),
            "category": int.from_bytes(apple[9:11], "little"),
            "gsn": int.from_bytes(apple[11:13], "little"),
            "cn": apple[13],
            "cv": apple[14],
            "setup_hash": len(apple) >= REGULAR_MIN + 4,
        }
    if kind == HK_ENCRYPTED:
        if len(apple) < ENCRYPTED_MIN:
            return {"kind": "encrypted", "short_bytes": len(apple)}
        return {
            "kind": "encrypted",
            "adv_tag": tag(bytes(apple[2:8])),
            "payload_tag": tag(bytes(apple[8:])),
            "payload_bytes": len(apple) - ENCRYPTED_MIN,
        }
    return {"kind": f"apple_0x{kind:02x}"}


def device_id(apple: bytes | None) -> str | None:
    """The accessory's HomeKit device id, from a regular advertisement of full
    length (bytes 3 to 8), as six lower-case hex pairs joined by colons: the form
    Home Assistant's HomeKit Controller keys a pairing by (`normalize_hkid`
    lower-cases what aiohomekit reads from these same bytes). None for
    anything else. It is the lock's identity, like its MAC: never put it in a
    record, a log line or a test name (Step BN, BN-21)."""
    if not apple or apple[0] != HK_REGULAR or len(apple) < REGULAR_MIN:
        return None
    return ":".join(f"{b:02x}" for b in apple[3:9])


def gsn_step(old: int | None, new: int) -> int | None:
    """How far the counter moved. It wraps from 65535 to 1, never to 0."""
    if old is None:
        return None
    return new - old if new >= old else (65535 - old) + new


def step_is_ahead(step: int | None) -> bool:
    """Whether a `gsn_step` is the counter moving on: past the old value, by no
    more than `STALE_STEP`. The one spelling of "past x" for the burst hold,
    the trigger's restart check and the recorder."""
    return step is not None and 0 < step <= STALE_STEP


def step_is_behind(step: int | None) -> bool:
    """Whether a `gsn_step` is a copy from behind (or the counter restarting
    lower): larger than `STALE_STEP`. Not the inverse of `step_is_ahead`: a
    step of 0 is the same counter again, neither."""
    return step is not None and step > STALE_STEP
