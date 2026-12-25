"""Lock activity: one record per access-log entry, and the cursor that says
which ones are new.

The lock's access log (`0x94`) is a ring of 13-byte records stamped by the
lock's clock, with no zone attached. Our own `0x1E` sets that clock to Home
Assistant's local time, so a stamp is read in Home Assistant's zone (rework
#65, 2026-12-04; the lock's own offset, `0x33`, is no longer asked).

The cursor persists the newest `event_id` seen: the dedupe key, never the
timestamp, which has run backwards on this hardware. A record is *anchored*
when its UTC conversion lands within a few minutes of a real UTC instant we
hold -- the door contact's transition, or one of our own commands. One whose
stamp lands neither near an anchor nor since the last read is `unverified`:
the lock's clock was off (another phone's app set it, or a battery change
reset it).

**The backlog before the first cursor is never converted and never fired**
(owner, 2026-09-21). It goes to diagnostics with its stamps as the lock wrote
them, marked lock-local.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from datetime import datetime, tzinfo
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN, STORAGE_VERSION
from .proto.access_log import NO_ACTOR, PWD_ID_NONE, AccessLogRecord


@dataclass(frozen=True)
class ActivityRecord:
    """One access-log entry, decoded, with its conversion and how sure it is."""

    event_id: int
    open_type: int
    event_name: str
    pwd_id: int
    relation_user_id: int
    when_lock: str | None
    """The stamp as the lock wrote it, naive ISO, or None if unparseable."""
    when_utc: str | None
    """UTC ISO, the stamp read in Home Assistant's zone, or None if
    `when_lock` is None."""
    frame: str
    """`anchored_door`, `anchored_command`, `current_offset` (stamped since
    the last read), `unverified` (files before rework #65 also hold
    `assumed_home_zone`) or `advert` (the lock's advert record, stamped when its
    copy was heard, or at the lock's earlier byte-1 change for the same
    action: Step C, rework #53)."""
    trigger: str
    """Which read found it: `contact`, `door_closed`, `bolt_changed`,
    `command`, `window_end` (the idle window's end after a push, rework
    #62), `name` (the read for a waiting name, `read_for_name`),
    `unread_push` (the 6-minute read of a push whose record no read has
    brought), `burst`, `relock_watch`, `homekit` (the lock's Apple
    Home broadcast, `homekit_trigger.py`), `confirm_fallback` (a read after a
    command's confirm gave up), `jam_check`, `nosensor_read`, `manual` (the
    default of `async_read_access_log` and `async_poll`), or `advert`
    (the advert's record, or the read it asked for: Step C)."""
    pulled_at: str

    def to_log(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_record(cls, rec: AccessLogRecord, *, zone: tzinfo,
                    frame: str, trigger: str, pulled_at: str) -> ActivityRecord:
        utc = rec.when_utc(zone)
        return cls(
            event_id=rec.event_id,
            open_type=rec.open_type,
            event_name=rec.name,
            pwd_id=rec.pwd_id,
            relation_user_id=rec.relation_user_id,
            when_lock=rec.when.isoformat() if rec.when else None,
            when_utc=utc.isoformat() if utc else None,
            frame=frame,
            trigger=trigger,
            pulled_at=pulled_at,
        )


@dataclass(frozen=True)
class FastChange:
    """One change from the fast side (rework #62, `link_console`): the
    lock's Wi-Fi push of someone else's action, or our own command confirmed
    by its push. It fires the automation event and writes no Logbook row.
    Decoded fields only."""

    locked: bool
    """Where the push put the bolt."""
    open_type: int
    """The record type the push carried (how it moved)."""
    at: datetime
    """The push's arrival, or our command's ack, in UTC (Home Assistant's
    clock)."""
    stamped_at: str
    """`push` (someone else's) or `ack` (ours)."""
    key: str
    """`push:<n>`, the event's `key` (`link_console._next_push_key`)."""
    pwd_id: int | None = None
    """0, the admin, for an app unlock or lock (ours, or not ours); the
    stored person's slot its Cloud Notifications push named (rework #49);
    else None."""
    name: str | None = None
    """Who, as the Cloud Notifications push wrote the person, set when the
    published change carries one (rework #49); else None."""
    kind: str | None = None
    """Ours only: which of our commands (`OUR_LOCK` ...)."""
    presser: str | None = None
    """Ours only: the Home Assistant person who pressed, if one did."""
    heard_name: str | None = None
    """A thumbturn, key, Home Key or lock-button change on a door with a
    GATTspeed Sidecar: the name of the phone heard at the door, as the
    Logbook entry shows it (one name, or initials for several), set when
    Dispatch has it
    (`dispatch.py`, the name heard at the door); else None."""
    heard_names: tuple[str, ...] = ()
    """Each person behind `heard_name`, loudest first (each name behind the
    initials); empty with no name."""


# ── Wording ───────────────────────────────────────────────────────────────
#
# The Logbook line is "Mary unlocked by PIN pad", or "unlocked by PIN pad 3"
# with no name. Three parts:
# the verb (what the bolt did), the operator (who or what), and a fallback
# to the event's own name when it is neither a lock nor an unlock. **Slot
# numbers only, never a code, never a name** -- names are cloud-side and a
# later step (Phase 11.6).
#
# Direction comes from the type sets below (`LOCKS_BOLT`, `UNLOCKS_BOLT`,
# read by `bolt_locked`), never from a word in the type's name: two of the
# nine types this lock emits had their vendor resource id inverted (41, 43),
# and a type that moves no bolt can still say "lock" ("lock_error"). The sets
# were taken from the app's rendered History and its log text.

_KEYPAD = {2, 3, 5, 9, 12, 13, 14, 21, 41, 47, 99, 100, 101, 105}
"""Codes and buttons at the door. 5 (`family_member_unlock`) is a family
member's PIN: the app words it "family members unlock" (Lockly Home 1.5.7
`UnlockRecordAdapter.v0`), and the Front Door's one 5 was a family member's
code (owner, 2026-11-25); it was in `_APP` until then."""
_FINGERPRINT = {11, 32, 56, 67, 77, 108}
_RFID = {10, 33, 57, 68, 69, 70}
_APP = {1, 25, 43, 54, 111, 112}
"""Records the Lockly app (and its staff app, 54, and web portal, 111/112) writes, and how
the lock logs our own Bluetooth commands. Not 13 (a code at the touchscreen) or 47 (the
Lockly-logo lock button): those are at the door (owner, 2026-11-05)."""
_FACE = {92}

# Rework #51: on a lock that names by credential (every `0x22` lock) these
# types' `pwd_id` is a credential's slot, not a person (`credential_names.py`).
PIN_TYPES = frozenset({3, 5, 13, 14, 24})
"""A PIN's records: 3 a temporary PIN, 5 a family member's, 13 a code at the
touchscreen, 14 the family PIN, 24 a long-term guest's or sub admin's (the
app names 3, 5, 13 and 14 from its PIN tables, Lockly Home 1.5.7
`LockLogFragment.z4`). Not 12, a one-time PIN, which the app leaves unnamed
(owner, 2026-11-25), not 74, which the app's Log hides, and not 2, the admin
PIN at slot 0, named from the people."""
FINGERPRINT_TYPES = frozenset(_FINGERPRINT)
EBADGE_TYPES = frozenset({63, 64})
CARD_TYPES = frozenset({10, 68, 69, 70})
"""The RFID card records the app names from the registry's `R` rows for the
lock's admin (rework #54; Lockly Home 1.5.7 `UnlockRecordAdapter.P0`), on
the three card locks of our types, 31, 85 and 86 (`isSupportFR`). Not 33, a
sub admin's card the app shows unnamed to the admin, nor 57, a staff card
from another table: both stay unnamed (`slot_name`)."""
CREDENTIAL_SLOT_TYPES = PIN_TYPES | FINGERPRINT_TYPES | EBADGE_TYPES | CARD_TYPES | {12}
"""The types whose `pwd_id` is a credential's slot on such a lock, looked up
in its labels (`CredentialNames.name_for`). On such a lock no type is named
from the people table at a slot other than 0 (`slot_name`)."""
_HOME_APP = {93, 94}
"""A Home app command through the hub (owner, 2026-11-05: "Home App")."""
_HOMEKEY_TAP = {106, 107}
"""A Home Key tap at the door (owner, 2026-11-05: "Home Key")."""
_ALEXA = {115, 116}
"""Alexa's unlock and lock (owner, 2026-12-11: "Remove voice. Just go with
Alexa and google."; both seen on the Front Door that day)."""
_GOOGLE = {113, 114}
"""Google's unlock and lock (Lockly Home 1.5.7's text; not seen on a lock)."""
_PORTAL = {111, 112}
"""Lockly's web portal: in `_APP` for the method, never credited as our
command (`OUR_COMMAND_TYPES`)."""

# Owner, 2026-12-11: "Yes plan to add all of them.
# The one we not sure just say ex lock/unlock z wave and wait for user to
# report."): every type whose app text moves the bolt has a method. Each set
# is named from Lockly Home 1.5.7's own text
# (`research/lockly-home-157-log-wording-20261211.md`), not seen on a lock.
# None of them names a person or waits for a name (`NAMED_BY_SLOT`).
_OAC = {15, 16, 17, 18, 20, 28, 29, 30, 31}
"""An offline access code: "Offline Access Code Users", "One-Time Access",
"OAC within Validity Period", "OAC with One-time Access"."""
_ZWAVE = {36, 58}
_EXIT_BUTTON = {60}
_MULTI_TIER = {53, 65, 66}
_TWIN_CREDENTIAL = {74, 75}
_SUB_ADMIN = {26, 27}
""""Unlocked by Sub Admin with Regular / Family User". 25 ("Unlocked by Sub
Admin", the app) and 24 (with the touchscreen, PIN pad) are not here."""
_DURESS = {73}
""""Unlocked during hostage incident". 9, "Access Code under duress", is PIN
pad."""
_KEYPAD_METHOD = _KEYPAD | {22, 23, 24, 44, 55}
"""PIN pad's types for the method only: 22, 23 and 24 (the app's "LOCKLY
Touch Screen", guests and sub admins), 55 ("staff (Access Code)") and 44
("Locked by keypad"). Not in `_KEYPAD`, so none of them names by its slot or
waits for a name."""
_FINGERPRINT_METHOD = _FINGERPRINT | {34, 35}
"""Fingerprint's types for the method only: 34 and 35 ("Unlocked by
Fingerprint by Temporary / OAC User", the app's family-mode screen)."""
_HAND = {4, 48, 49, 50, 80, 83}
LOCK_BUTTONS = frozenset({41, 47})
"""The lock buttons at the door: the touchscreen's (41) and the Lockly logo's (47, owner,
2026-11-05). In `_KEYPAD` ("locked by keypad"), no slot, named by the door's hearing."""


def hand_named_type(open_type: int | None) -> bool:
    """A type a hand-made row may be named for (Step N2-07, owner; Step W5;
    Step HK): the thumbturn (`_HAND`), the lock buttons (41, 47) and a
    Home Key tap (106, 107: the tapping phone is at the door). Never `_APP`,
    and never 93/94, a Home app command that can come from anywhere (owner,
    2026-11-05)."""
    return (open_type in _HAND or open_type in LOCK_BUTTONS
            or open_type in _HOMEKEY_TAP)
_AUTO = {42, 81}
EVENT_WORDS = {
    6: "lock clock updated",
    7: "lock alarm",
    59: "lock calibration",
    61: "wireless doorbell",
    97: "lock malfunction",
    118: "auto-lock skipped, door open",
    119: "electronic reverse lock on",
    120: "electronic reverse lock off",
    121: "welcome mode on",
    122: "auto-lock failed, door not closed",
    123: "disabled user refused",
    124: "door not fully closed",
}
"""Rows in words for types that move no bolt and name no person, in the
Lockly app's own words (Lockly Home 1.5.7; 6 "Update Lock Clock", 59 "Lock
calibration", 97 "Lock malfunction"). Without a word a type that moves no
bolt reads as its name ("update lock clock"); the row's verb comes only from
`bolt_locked` (owner, 2026-12-12), so none of these reads "locked by ...".
61 `wireless_doorbell_unlock` the app shows only as "Wireless Doorbell"."""
LOCKS_BOLT = frozenset({
    41, 42, 43, 44, 47, 48, 49, 58, 64, 80, 81, 94, 100, 101, 107, 112, 114, 116,
})
"""`open_type`s after which the bolt is thrown. 41 and 43 are locks on this
hardware whatever the vendor's resource strings say (see `OPEN_TYPES`).
100, 101, 112, 114 and 116 since 2026-12-11 (the app's "Locked via
...")."""

APP_LOCKS = frozenset({43})
"""Lock records a Bluetooth lock command writes, ours and the app's (43 on
this hardware). The lock writes one for a lock it could not finish too, so a
jam check takes the newest as the failed lock's own (`link_jam.py`). Not
112, the Portal's lock, which is Lockly's cloud (2026-12-11)."""

UNLOCKS_BOLT = frozenset({
    1, 2, 3, 4, 5, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 20, 21, 22, 23, 24,
    25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 50, 53, 54, 55, 56, 57,
    60, 63, 65, 66, 67, 68, 69, 70, 73, 74, 75, 83, 92, 93, 99, 105, 106,
    111, 113, 115,
})
"""`open_type`s after which the bolt is withdrawn. Door-state, alarm, jam,
doorbell and network records are in neither set on purpose: they say nothing
about the bolt, and guessing from a name ("open_close_door") would be wrong.
Since 2026-12-11: 34, 35, 53, 65, 66, 73, 74, 75, 99, 105, 111, 113 and
115 joined (the app's "Unlocked ..."), and 61, the wireless doorbell, left."""

OUR_COMMAND_TYPES = frozenset(_APP - _PORTAL)
"""The app types our own Bluetooth commands can be credited with: the app's,
less the Portal's (111, 112), which is Lockly's cloud, never us."""


METHOD_WORDS: dict[str, str] = {
    "keypad": "PIN pad",
    "fingerprint": "Fingerprint",
    "face": "Face ID",
    "card": "RFID card",
    "ebadge": "eBadge",
    "home_key": "Home Key",
    "lock_buttons": "touchscreen",
    "hand": "hand",
    "app": "Lockly app",
    "home_app": "Home App",
    "alexa": "Alexa",
    "google": "Google",
    "oac": "OAC",
    "zwave": "Z-Wave",
    "exit_button": "Exit Button",
    "multi_tier": "Multi-Tier Verification",
    "twin_credential": "Twin Credential",
    "sub_admin": "Sub Admin",
    "duress": "Duress",
    "ha_command": "Home Assistant",
    "hardware_autolock": "hardware",
    "ha_autolock": "Auto lock",
    "auto_unlock": "Auto Unlock",
    "auto_unlock_connect_press": "Auto Unlock connect press",
    "auto_unlock_press": "Auto Unlock press",
    "other": "other",
}
"""One word per How (`METHODS`, and the two Auto Unlock presses of the
Lockly Dispatch Automation trigger), the only place a word is written in
code (owner, 2026-12-11: "Use logbook lock method. Same variable."). Each is
used as written, in a sentence and in a picker alike ("unlocked by PIN
pad"). The Logbook keeps an `other` record's own type name; pickers say
"other". The saved ids never change."""

HA_METHOD = METHOD_WORDS["ha_command"]
"""The [method] when this integration sent the command (owner, 2026-09-23;
"Home Assistant" since 2026-12-11).

The lock logs our Bluetooth commands exactly as it logs the owner's phone app
-- `unlock_by_app` / `lock_by_app`, user id 0 -- so only our own acks can tell
them apart (`ActivityCursor.ours`, `LocklyLink.sent_by_us`). The user id 0 is
there only because Home Assistant signs in as the owner, so it is **not** the
[user]: that is the Home Assistant person who pressed, when one did, and
nobody when an automation did."""

AUTO_USER = "Auto"
"""The [user] of every auto-lock (owner, 2026-09-23): ours, "Auto locked by
Home Assistant", and the lock's own timer, "Auto locked by hardware". A
phone-proximity auto-lock is coming and reads the same way."""

OURS_KEEP = 64
"""How many of our own commands' record numbers are remembered, across restarts."""

OUR_LOCK, OUR_UNLOCK, OUR_AUTOLOCK = "lock", "unlock", "autolock"
"""What kind of our command made a record. `OUR_AUTOLOCK` is this
integration's door-contact auto-lock (§11.8): a lock like any other on the
lock, shown as "Auto locked by Home Assistant" in both `lock_log` and the
Logbook line (owner, 2026-09-23; 2026-12-11)."""
OUR_AUTO_UNLOCK = "auto_unlock"
"""Auto Unlock (owner, 2026-09-28; rebuilt 2026-10-03): an unlock like any
other on the lock, shown as "<phone> unlocked by Auto Unlock"."""

OUR_LOCK_BACK = "lock_back"
"""Auto Unlock's lock-back (owner, 2026-10-09, plan § 4, E5): a lock sent
through the Home Assistant auto-lock's spot after an Auto Unlock whose door
never opened, shown as "<phone> locked by Auto Unlock"."""

OUR_LOCK_RETRY = "lock_retry"
"""A round of the lock-retry spot (Step RT, RT-20, RT-26): a person's or an
automation's lock that did not succeed, sent again through the Home Assistant
auto-lock's spot, shown as "<who> locked by Home Assistant after <n> tries" --
<who> the person who pressed, nobody for an automation."""


class OurKind(str):
    """One of our kinds, carrying what a lock-retry round's row says beyond
    the kind: the tries so far, the press included, and who pressed. Equal to
    and hashed as its plain kind, so every set, comparison and logs record
    takes it as the kind; written to disk as the plain string, so a record
    first read after a restart names neither (as `pressed_by` does)."""

    def __new__(cls, kind: str, *, tries: int | None = None,
                by: str | None = None) -> "OurKind":
        obj = super().__new__(cls, kind)
        obj.tries = tries
        obj.by = by
        return obj


AUTO_UNLOCK_METHOD = METHOD_WORDS["auto_unlock"]
"""The [method] of an Auto Unlock and its lock-back; its [user] is the phone's name."""
_OUR_KINDS = frozenset({OUR_LOCK, OUR_UNLOCK, OUR_AUTOLOCK, OUR_AUTO_UNLOCK, OUR_LOCK_BACK,
                        OUR_LOCK_RETRY})
_OUR_UNLOCKS = frozenset({OUR_UNLOCK, OUR_AUTO_UNLOCK})

METHODS: tuple[str, ...] = (
    "keypad", "oac", "fingerprint", "card", "ebadge", "face", "multi_tier",
    "twin_credential", "duress", "sub_admin", "alexa", "google", "app", "hand",
    "exit_button", "lock_buttons", "hardware_autolock", "home_key", "home_app",
    "zwave", "ha_command", "ha_autolock", "auto_unlock", "other",
)
"""Every method a going out can have, in the order a page shows them."""

_OUR_METHODS = {
    OUR_LOCK: "ha_command", OUR_UNLOCK: "ha_command",
    OUR_AUTOLOCK: "ha_autolock", OUR_LOCK_RETRY: "ha_command",
    OUR_AUTO_UNLOCK: "auto_unlock", OUR_LOCK_BACK: "auto_unlock",
}

_TYPE_METHODS: tuple[tuple[str, frozenset[int]], ...] = (
    # The lock buttons (41, 47) are in `_KEYPAD` too: they come first.
    ("lock_buttons", frozenset(LOCK_BUTTONS)),
    ("keypad", frozenset(_KEYPAD_METHOD)),
    ("fingerprint", frozenset(_FINGERPRINT_METHOD)),
    ("card", frozenset(_RFID)),
    ("ebadge", frozenset(EBADGE_TYPES)),
    ("face", frozenset(_FACE)),
    ("oac", frozenset(_OAC)),
    ("alexa", frozenset(_ALEXA)),
    ("google", frozenset(_GOOGLE)),
    ("app", frozenset(_APP)),
    ("hand", frozenset(_HAND)),
    ("hardware_autolock", frozenset(_AUTO)),
    ("home_key", frozenset(_HOMEKEY_TAP)),
    ("home_app", frozenset(_HOME_APP)),
    ("zwave", frozenset(_ZWAVE)),
    ("exit_button", frozenset(_EXIT_BUTTON)),
    ("multi_tier", frozenset(_MULTI_TIER)),
    ("twin_credential", frozenset(_TWIN_CREDENTIAL)),
    ("sub_admin", frozenset(_SUB_ADMIN)),
    ("duress", frozenset(_DURESS)),
)


def method_of(open_type: int | None, kind: str | None = None) -> str:
    """The method of a lock or unlock: our own command by its kind, else by
    the record type. `other` is every type in no named set: a jam, a refused
    user, and the bolt-moving types no set holds."""
    if kind is not None and kind in _OUR_METHODS:
        return _OUR_METHODS[kind]
    for method, types in _TYPE_METHODS:
        if open_type in types:
            return method
    return "other"


def our_command_kind(open_type: int, event_id: int,
                     ours: Mapping[int, str]) -> str | None:
    """Which of our own Bluetooth commands made this record, or None.

    All three must hold: our command was matched to this log record number
    (`ours`, filled by `LocklyLink` when a read brings the record in,
    `our_records.match`); the record is an app lock/unlock, which is how the
    lock logs our commands; and it moved the bolt the way our command asked.
    An ack for a command that found the bolt already there repeats the
    *newest existing* record number -- someone else's touchscreen or
    thumb-turn record, in session 17 -- and the match never credits that.
    """
    kind = ours.get(event_id)
    if kind not in _OUR_KINDS or open_type not in OUR_COMMAND_TYPES:
        return None
    return kind if bolt_locked(open_type) is (kind not in _OUR_UNLOCKS) else None


def bolt_locked(open_type: int | None) -> bool | None:
    """True / False where a record's type moves the bolt; None where it does not.

    Since 2026-09-22 the `0x94` log is the only read after a command or a door
    change (owner), so this is where the lock entity's position comes from.
    """
    if open_type in LOCKS_BOLT:
        return True
    if open_type in UNLOCKS_BOLT:
        return False
    return None


HIDDEN_TYPES = frozenset({82, 108, 110, 117, 118, 123})
"""`open_type`s no user-facing output carries (owner, 2026-10-07, 8:30 PM PDT):
108 (`unlock_people_touch_fp`) and 110 (`lock_door_open`). Added by the owner,
2026-10-16: the built-in door sensor's 82 (`open_close_door`, the door opened;
its row read "unlocked by open close door") and 117 (`door_sensor_close`), and
118 ("auto-lock skipped, door open"). Added by the owner, 2026-11-12: 123
(`disabled_user_refused`, a disabled user tried to unlock and was refused;
its row named nobody). The Logbook row, the
Logbook sensor's attributes, the lock entity's activity attributes and the bus
event all leave them out. They are still parsed, still advance the cursor, and
still reach the diagnostic logs and the developer journal; neither moves the
bolt (they are in neither bolt set above), and the door sensor's are still
the lock's own door record in the logs files."""


def is_visible(act: ActivityRecord) -> bool:
    """Whether a user-facing output may carry this record."""
    return act.open_type not in HIDDEN_TYPES


NAMED_BY_SLOT = frozenset(
    _APP | (_KEYPAD - LOCK_BUTTONS) | _FINGERPRINT | _FACE
    | _RFID | {63, 64} | _ALEXA | _GOOGLE
)
"""`open_type`s whose record's `pwd_id` can be a person (Step W2, DECISIONS
W2-20): the app, keypad, fingerprint, face, RFID card and eBadge (63, 64),
and Alexa and Google (113-116; "voice" until 2026-12-11). The types given
a method that day (`_OAC`, `_KEYPAD_METHOD`, ...) are not here. The lock's
Wi-Fi push carries the type but no slot, so its fast event names no one but
by the Cloud Notifications push of the same
change (rework #49, `fcm_names`); the record's row says who (rework #62).

The rest name no one by a slot: the thumbturn and key
(`_HAND`, named by the phone the door's Sidecar hears), a Home Key tap (106,
107, named the same way), the lock buttons (41, 47, named the same way), the
lock's own auto-locks, jams, the Home app (93, 94) and the hidden types.
Those are the complement, not a second set."""


def is_named(open_type: Any) -> bool:
    """Whether a record of this type can name a person by its slot."""
    return open_type in NAMED_BY_SLOT


def fcm_names(open_type: Any) -> bool:
    """Whether the automation event of a push of this type waits for the name
    a Cloud Notifications push brings (rework #49): the types whose record
    names a person by its slot, less the app's. So: keypad codes (but not the
    lock buttons, 41 and 47), fingerprint, face, RFID card, eBadge (63, 64),
    Alexa and Google.

    The app types never wait: an app unlock (1) or lock (43) we did not send
    already fires as the admin, slot 0, and the others (25, 54, 111, 112)
    fire with no name, as rework #62 built."""
    return open_type in NAMED_BY_SLOT and open_type not in _APP


def last_visible(records: list[ActivityRecord]) -> ActivityRecord | None:
    """The newest record a user-facing output may carry, or None."""
    for act in reversed(records):
        if is_visible(act):
            return act
    return None


# The log's own no-operator types, four more seen with the "nobody" slot (4,
# 41, 42, 80), and the Lockly-logo lock button (47, never seen here, but at the
# door like 41: owner, 2026-11-05).
_NO_ACTOR_TYPES = NO_ACTOR | {4, 42, 80} | LOCK_BUTTONS
_PWD_ID_NONE = PWD_ID_NONE


def _has_actor(open_type: int, pwd_id: int) -> bool:
    return open_type not in _NO_ACTOR_TYPES and pwd_id not in (0, _PWD_ID_NONE)


def first_name(pwd_id: int, names: Mapping[int, str] | None) -> str | None:
    """The stored person's **first** name for a user id, if one is known.

    Deliberately **not** gated on `_has_actor`, which excludes `pwd_id == 0`
    because 0 was once assumed to mean "unset". It does not: 0 is the account
    owner, confirmed live 2026-09-22 against `acu/crdntl/list`, whose OWNER
    row is `userAcuId=0`. Only `0xFFFF` means no operator.

    `names` maps a user id to a **first name** (`UserNames.names`): the store
    keeps first and last apart, so a two-word first name from the cloud
    survives whole and a Logbook line still reads "Alex", not "Alex Smith".
    """
    if names is None or pwd_id == _PWD_ID_NONE:
        return None
    return (names.get(pwd_id) or "").strip() or None


def slot_name(open_type: int | None, pwd_id: int,
              names: Mapping[int, str] | None,
              credentials: Any = None) -> str | None:
    """The stored first name a record's slot gives (`first_name`), except for
    a door type (`hand_named_type`: the thumbturn and key, a Home Key tap, the
    lock buttons), which is never named by its slot: the door's hearing names
    it. Every one seen here logs nobody's slot (`0xFFFF`); a model that logs 0
    for one would otherwise name the account owner (owner, 2026-11-05).

    `credentials` is the lock's `CredentialNames` when it names by credential
    (`link.credential_names`, rework #51): a PIN, fingerprint, eBadge or RFID
    card type then takes its label from there. On such a lock the app reads no people
    table for any type (Lockly Home 1.5.7, every access-user read in
    `UnlockRecordAdapter` sits behind `F0()`), and its user 1 is not PIN 1 or
    fingerprint 1, so the people table names **slot 0 only**: the account
    holder, as the app names a record at "0". A fingerprint or an RFID card
    (logged at 0, it is slot 16), any other card type (33, 57: rework #54) and
    a one-time PIN (12) never fall back to it."""
    if hand_named_type(open_type):
        return None
    if credentials is not None:
        if open_type in CREDENTIAL_SLOT_TYPES:
            label = credentials.name_for(open_type, pwd_id)
            if label is not None or open_type in FINGERPRINT_TYPES or open_type == 12:
                return label
        if pwd_id != 0 or open_type in _RFID:
            return None
    return first_name(pwd_id, names)


def slot_key(open_type: int | None, pwd_id: int | None,
             credentials: Any = None) -> str | None:
    """Which slot a record's name comes from, as `<kind>_<key>`
    (`person_2`, `pin_3`, `fingerprint_1`, `ebadge_2`, `card_1`), or None
    where `slot_name` names nobody by a slot (rework #108). The same branches
    as `slot_name`, written twice, so a test walks both over every open type
    and holds them equal: a door type is None; on a lock
    that names by credential a credential type is its kind's table slot (a
    fingerprint or RFID card at its second number gives its row's slot, one
    at 0 is 16), a one-time PIN (12), a 33 or 57 card and any other slot but
    0 are None, and slot 0 is the account holder, `person_0`; elsewhere the
    record's slot is a person. Given whether or not the slot has a name."""
    if pwd_id is None or hand_named_type(open_type) or pwd_id == _PWD_ID_NONE:
        return None
    if credentials is not None:
        if open_type in CREDENTIAL_SLOT_TYPES:
            found = credentials.slot_for(open_type, pwd_id)
            if found is None:
                return None
            kind, key = found
            if (pwd_id != 0 or kind in ("fingerprint", "card")
                    or credentials.name_for(open_type, pwd_id) is not None):
                return f"{kind}_{key}"
            return "person_0"
        if pwd_id != 0 or open_type in _RFID:
            return None
    return f"person_{pwd_id}"


def record_slot(open_type: int | None, pwd_id: int | None, credentials: Any = None, *,
                ours: str | None = None) -> str | None:
    """The automation event's `slot` (rework #108): the slot its `user`
    comes from (`slot_key`), or None where `describe` does not name the
    record by its slot -- our own command, "Auto", a record that moves no
    bolt. Set whether or not the slot has a name."""
    if ours or open_type in _AUTO or (open_type in EVENT_WORDS) or bolt_locked(open_type) is None:
        return None
    return slot_key(open_type, pwd_id, credentials)


def parse_slot(slot: str | None) -> tuple[str, int] | None:
    """`pin_3` as `("pin", 3)`, `person_2` as `("people", 2)` (the
    `NameEdits` kind); None for anything else."""
    if not slot or "_" not in slot:
        return None
    kind, _, key = slot.rpartition("_")
    if not key.isdigit():
        return None
    kind = "people" if kind == "person" else kind
    if kind not in ("people", "pin", "fingerprint", "ebadge", "card"):
        return None
    return kind, int(key)


def _special_user(open_type: int | None, ours: str | None,
                  presser: str | None) -> tuple[bool, str | None]:
    """The [user] where it is not the record's own slot: `(decided, user)`.

    One place for the rules both `user_for` and `describe` follow, so the
    `user` attribute and the Logbook row cannot drift apart: "Auto" for our
    auto-lock and for the lock's own timer, and for our own command the Home
    Assistant person who pressed, or nobody.
    """
    if ours == OUR_AUTOLOCK or (not ours and open_type in _AUTO):
        return True, AUTO_USER
    if ours == OUR_LOCK_RETRY:
        # The person who pressed rides on the kind (`OurKind.by`): the round
        # itself is not a press.
        return True, getattr(ours, "by", None) or presser
    if ours:
        return True, presser
    return False, None


def _by_hearing(open_type: int | None, ours: str | None,
                heard_name: str | None) -> str | None:
    """The name the door's Sidecar heard for a row (Step W5), where it may be
    used: not our own command, a thumbturn, Home Key or lock-button
    type. Such a type is never named by its slot (`slot_name`), so this is
    its only name."""
    if heard_name and not ours and hand_named_type(open_type):
        return heard_name
    return None


def user_for(pwd_id: int, names: Mapping[int, str] | None, *,
             ours: str | None = None, presser: str | None = None,
             open_type: int | None = None,
             heard_name: str | None = None,
             credentials: Any = None) -> str | int | None:
    """The `user` attribute: `_special_user` where it decides; else the
    stored first name for a slot (`slot_name`: never a door type's), else the
    name the door's Sidecar heard for a
    thumbturn, Home Key or lock-button row (`heard_name`), else the slot
    number, else None where the lock names nobody (`0xFFFF`). A door type
    with no hearing is None, never its slot number: it is not named by its
    slot (owner, 2026-11-05), the owner's 0 included."""
    decided, user = _special_user(open_type, ours, presser)
    if decided:
        return user
    if (stored := slot_name(open_type, pwd_id, names, credentials)) is not None:
        return stored
    if (heard := _by_hearing(open_type, ours, heard_name)) is not None:
        return heard
    if pwd_id == _PWD_ID_NONE or hand_named_type(open_type):
        return None
    return pwd_id


_SLOT_METHODS = frozenset({"keypad", "fingerprint", "card", "ebadge", "app"})
"""The methods whose word takes the slot number where no name is known."""


def method_for(open_type: int, pwd_id: int, event_name: str, *,
               named: bool = False) -> str:
    """The [method]: how, never who. Its word is `METHOD_WORDS`'s, by the
    record's method (`method_of`); an `other` record keeps its type's own
    name.

    The slot number is kept only where no name is known ("PIN pad 5"); with
    a name it would say the same thing twice ("Mary unlocked by PIN pad").
    The lock's own timer reads "hardware", whose [user] is "Auto".
    """
    method = method_of(open_type)
    if method == "other":
        return event_name.replace("_", " ")
    word = METHOD_WORDS[method]
    # Only a type that names by its slot shows the number: 22-24, 44, 55, 34
    # and 35 took the PIN pad and Fingerprint methods for the word alone.
    if (method in _SLOT_METHODS and open_type in NAMED_BY_SLOT and not named
            and _has_actor(open_type, pwd_id)):
        return f"{word} {pwd_id}"
    return word


def describe(open_type: int, pwd_id: int, event_name: str,
             names: Mapping[int, str] | None = None, *,
             ours: str | None = None, presser: str | None = None,
             heard_name: str | None = None,
             credentials: Any = None) -> tuple[str | None, str]:
    """([user], the rest): `("Mary", "unlocked by PIN pad")`.

    Owner, 2026-09-23: "[user] locked/unlocked by [method]", no "was", and
    with no user just the rest -- "unlocked by hand", lower case even at
    the start. Never the lock's name: people name the lock and this device
    differently, and the row's own device says which lock it is.

    - our command: [user] is `presser` or nobody, [method] "Home Assistant";
    - our auto-lock: "Auto locked by Home Assistant"; the hardware timer:
      "Auto locked by hardware" -- never a person's name, which would invent
      an actor;
    - Auto Unlock's unlock and its lock-back: "<phone> unlocked by Auto
      Unlock", "<phone> locked by Auto Unlock";
    - a lock-retry round (Step RT): "<who> locked by Home Assistant after
      <n> tries", <who> the person who pressed or nobody (`OurKind`);
    - a record that moves no bolt is its type in words ("door jammed");
    - a thumbturn, Home Key or lock-button row is never named by its slot
      (`slot_name`); it takes the name the door's Sidecar heard, `heard_name`
      (Steps N2, W5, HK): "Dana unlocked by hand", "D & P locked by
      touchscreen". The method still says how;
    - a row from the lock's Wi-Fi push (Step W2) has no slot: `pwd_id` None
      reads as the lock's no-operator slot, so the row is the method alone
      ("unlocked by Fingerprint").
    """
    if pwd_id is None:
        pwd_id = _PWD_ID_NONE
    if not ours and open_type in EVENT_WORDS:
        return None, EVENT_WORDS[open_type]
    # The verb is the type's direction, as the bolt shown is, never a word
    # in its name (owner, 2026-12-12): "lock_error" moves no bolt, and read
    # by its name it was "locked by lock error".
    moved = bolt_locked(open_type)
    verb = None if moved is None else ("locked" if moved else "unlocked")
    decided, special = _special_user(open_type, ours, presser)
    if ours in (OUR_AUTO_UNLOCK, OUR_LOCK_BACK):
        default = "unlocked" if ours == OUR_AUTO_UNLOCK else "locked"
        return special, f"{verb or default} by {AUTO_UNLOCK_METHOD}"
    if ours == OUR_LOCK_RETRY:
        tries = getattr(ours, "tries", None)
        after = f" after {tries} {'try' if tries == 1 else 'tries'}" if tries else ""
        return special, f"{verb or 'locked'} by {HA_METHOD}{after}"
    if ours:
        return special, f"{verb or event_name.replace('_', ' ')} by {HA_METHOD}"
    if verb is None:
        return None, event_name.replace("_", " ")
    user = special if decided else slot_name(open_type, pwd_id, names, credentials)
    if user is None and not decided:
        user = _by_hearing(open_type, ours, heard_name)
    return user, f"{verb} by {method_for(open_type, pwd_id, event_name, named=bool(user))}"


def sentence(user: str | None, rest: str) -> str:
    """ "Mary unlocked by PIN pad", or "unlocked by hand"."""
    return f"{user} {rest}" if user else rest


def lock_log_for(open_type: int, pwd_id: int, event_name: str,
                 names: Mapping[int, str] | None = None, *,
                 ours: str | None = None, presser: str | None = None,
                 heard_name: str | None = None,
                 credentials: Any = None) -> str:
    """The `lock_log` attribute: the same sentence as the Activity row."""
    return sentence(*describe(open_type, pwd_id, event_name, names,
                              ours=ours, presser=presser, heard_name=heard_name,
                              credentials=credentials))


def record_wording(act: ActivityRecord, names: Mapping[int, str] | None, *,
                   ours: str | None, presser: str | None,
                   heard_name: str | None = None,
                   credentials: Any = None) -> dict[str, Any]:
    """A record's `lock_log`, `user` and `method`, in that order: the lock
    entity's attributes and the Logbook sensor's, worded one way.
    `heard_name` is the name the door's Sidecar heard for the row, once it
    has one (`link.row_name`)."""
    return {
        "lock_log": lock_log_for(act.open_type, act.pwd_id, act.event_name,
                                 names, ours=ours, presser=presser,
                                 heard_name=heard_name, credentials=credentials),
        "user": user_for(act.pwd_id, names, ours=ours, presser=presser,
                         open_type=act.open_type, heard_name=heard_name,
                         credentials=credentials),
        "method": act.event_name,
    }


MATCH_MIN_LEN = 2
"""A stored user name shorter than this never matches a phone's name: one
letter would match too much (the Report Log's `VOCAB_MIN_LEN`, for the same
reason)."""


def _fold(text: str) -> str:
    """`text` for matching: one Unicode form (an accent written as a separate
    mark is the same letter), any case, and the curly apostrophe as the
    straight one."""
    folded = unicodedata.normalize("NFC", unicodedata.normalize("NFC", text).casefold())
    return folded.replace("\u2019", "'")


def _words(folded: str) -> re.Pattern[str]:
    """`folded` (`_fold`) as whole words, any run of spaces between them. A
    hyphen or an apostrophe joined to a letter before the name, or a hyphen
    joined to one after it, makes it part of a longer name ("Anne-Marie",
    "O'Neil"); a possessive after it does not ("Dana's")."""
    body = r"\s+".join(re.escape(w) for w in folded.split())
    return re.compile(rf"(?<!\w)(?<!\w[-']){body}(?!\w)(?!-\w)")


def person_for(phone_name: str | None,
               user_names: Mapping[int, str] | None) -> tuple[str, int | None] | None:
    """The lock's stored user a Paddock phone's name names, as (the stored
    name, the user id), or None.

    A match is the stored name (`UserNames.names`: the first name, else the
    last) appearing in the phone's name as a whole word or words, any case:
    "dana iphone", "Dana's iPhone" and "Dana’s iPhone" all hold "Dana";
    "Danielle's iPad" does not hold "Dan", nor "Anne-Marie's iPhone" "Anne".
    A stored name shorter than `MATCH_MIN_LEN` never matches. Two users
    sharing the name give it with no id (which of them it was is not known),
    written as the lowest-numbered of them stored it. Two different
    names in one phone's name give None, unless one is part of the other
    ("Mary" inside "Mary Ann"): then the longer is the match."""
    if not phone_name or not user_names:
        return None
    text = _fold(phone_name)
    found: dict[str, tuple[str, set[int]]] = {}
    for user_id, name in sorted(user_names.items(), key=lambda item: int(item[0])):
        name = " ".join(str(name or "").split())
        if len(name) < MATCH_MIN_LEN or not _words(key := _fold(name)).search(text):
            continue
        _shown, ids = found.setdefault(key, (name, set()))
        ids.add(int(user_id))
    keys = [k for k in found
            if not any(o != k and _words(k).search(o) for o in found)]
    if len(keys) != 1:
        return None
    shown, ids = found[keys[0]]
    return shown, (next(iter(ids)) if len(ids) == 1 else None)


class UserNames:
    """user id -> (first name, last name), persisted per config entry.

    Filled from the account at sign-in -- setup, reauth, and a names sync on
    the lock's Logbook page. These are **Lockly's** names, as the last sync
    read them; the names the user typed on the Logbook page live beside them
    (`name_edits.NameEdits`, rework #108, owner 2026-12-13: "Rename in
    logbook, rename system wide"), and `names` gives the shown one: the
    user's, else Lockly's. `acu/crdntl/list`'s `userAcuId` is exactly the
    `pwd_id` the access log reports (confirmed live 2026-09-22): 0 the owner,
    1 a sub-admin, 2 onwards family. A fetch replaces the whole list with
    what the account returns, so an id the account no longer lists is
    dropped (owner, 2026-11-12: "I don't want stale user id to keep
    accumulating"), with the user's name for it; a failed fetch, or one with
    no person in it, changes nothing. Where a fetch brings a name that
    differs from the last one read, Lockly's newer name wins over the user's
    (owner, 2026-12-13: "So whichever the newest action win?" -- "Yes."). Rows
    already on the Logbook keep the name they were written with.

    Both names are stored; `names` hands out the first, which is all the
    `user` attribute and the Logbook show for now. On disk each id is
    `{"first", "last"}`; a value of any other shape is skipped. `people`
    stays Lockly's own, for whoever matches Lockly's text (`fcm_hub`).

    Keys are ints in memory and strings on disk, because JSON has no integer
    keys and a silent str/int mismatch would make every lookup miss.
    """

    def __init__(self, hass: HomeAssistant, entry_id: str, edits: Any = None) -> None:
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}.names"
        )
        self.people: dict[int, tuple[str, str]] = {}
        self.edits = edits
        self.last_renames: list[tuple[str, str]] = []
        """The shown names the last `async_replace` changed, (old, new)."""

    @property
    def lockly_names(self) -> dict[int, str]:
        """user id -> Lockly's first name, or the last where there is no first."""
        return {k: first or last for k, (first, last) in self.people.items()}

    @property
    def names(self) -> dict[int, str]:
        """user id -> the shown name: the user's (`NameEdits`), else Lockly's
        first name, else the last. An id only the user named (a slot the
        records used, then typed on the page) is in it too."""
        out = self.lockly_names
        if self.edits is not None:
            out.update(self.edits.items("people"))
        return out

    async def async_load(self) -> None:
        data = await self._store.async_load()
        for key, value in (data or {}).items():
            if not isinstance(value, dict):
                continue
            first = str(value.get("first") or "").strip()
            last = str(value.get("last") or "").strip()
            if first or last:
                self.people[int(key)] = (first, last)

    async def async_replace(self, people: Iterable[tuple[int, str, str]]
                            ) -> tuple[int, list[int]]:
        """The account's people, (user id, first, last), as the whole list:
        `(how many stored, the ids dropped)`. One with no name is skipped; with
        nobody left, nothing changes and `(0, [])` comes back. The user's name
        for an id goes where Lockly's `(first, last)` differs from the last
        read, is new, or is gone (rework #108); `last_renames` holds the shown
        names that changed."""
        fresh: dict[int, tuple[str, str]] = {}
        for user_id, first, last in people:
            first, last = first.strip(), last.strip()
            if first or last:
                fresh[int(user_id)] = (first, last)
        self.last_renames = []
        if not fresh:
            return 0, []
        dropped = sorted(set(self.people) - set(fresh))
        before = self.names
        if self.edits is not None:
            self.edits.drop("people", [k for k, v in fresh.items()
                                       if self.people.get(k) != v], removed=False)
            self.edits.drop("people", dropped, removed=True)
        if fresh != self.people:
            self.people = fresh
            await self._async_save()
        self.last_renames = _renamed(self.edits, "people", before, self.names, dropped)
        if self.edits is not None:
            await self.edits.async_save_if_changed()
        return len(fresh), dropped

    async def _async_save(self) -> None:
        await self._store.async_save({
            str(k): {"first": first, "last": last}
            for k, (first, last) in sorted(self.people.items())
        })

    def to_log(self) -> dict[str, Any]:
        """Ids and name **lengths**. A household's names are not logs-file
        material; which ids are mapped is the operable fact."""
        return {"ids": sorted(self.people), "lengths": {
            str(k): {"first": len(first), "last": len(last)}
            for k, (first, last) in sorted(self.people.items())}}


def _renamed(edits: Any, kind: str, before: Mapping[int, str], after: Mapping[int, str],
             removed: Iterable[int]) -> list[tuple[str, str]]:
    """The shown names a sync changed, `(old, new)`, each old one kept as a
    former name of its slot (`NameEdits.add_former`). A slot that went has
    no former names; a slot shown for the first time has none to keep."""
    out: list[tuple[str, str]] = []
    gone = set(removed)
    for key, old in before.items():
        new = after.get(key)
        if key in gone or old == new:
            continue
        if edits is not None:
            edits.add_former(kind, key, old, new)
        if old and new:
            out.append((old, new))
    return out


WAITING_COMMAND_FIELDS = ("kind", "ack_number", "ack_utc", "cursor_at_send",
                          "command_id", "pressed_by", "written")
"""What the cursor saves of one of our accepted commands still waiting for its
record (rework #50, LC-50), and nothing else: never a frame, a nonce or a
credential. Times are ISO strings in UTC. A store saved before rework #62 also
holds `confirmed_utc`, and a `pushes` list beside the commands: both are
ignored at the load."""


def _whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _iso(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


def saved_waiting_command(item: Any) -> dict[str, Any] | None:
    """One saved command as `WAITING_COMMAND_FIELDS` holds it, or None when
    the entry is malformed (a field missing or of the wrong kind): such an
    entry is dropped, never raised."""
    if not isinstance(item, Mapping) or any(k not in item for k in WAITING_COMMAND_FIELDS):
        return None
    # The kind is checked to be text before the set lookup: a list or a
    # mapping there (a damaged store) would raise instead of being dropped.
    ok = (isinstance(item["kind"], str) and item["kind"] in _OUR_KINDS
          and _whole(item["ack_number"]) and _iso(item["ack_utc"])
          and (item["cursor_at_send"] is None or _whole(item["cursor_at_send"]))
          and (item["command_id"] is None or isinstance(item["command_id"], str))
          and (item["pressed_by"] is None or isinstance(item["pressed_by"], str))
          and isinstance(item["written"], bool))
    if not ok:
        return None
    out = {k: item[k] for k in WAITING_COMMAND_FIELDS}
    out["kind"] = str(out["kind"])
    return out


def _clean_waiting(value: Any) -> dict[str, list[dict[str, Any]]]:
    """The `waiting` key as saved: the commands, each entry checked; a store
    with no key, or a key of the wrong shape, is empty. A `pushes` list saved
    before rework #62 is read and ignored."""
    value = value if isinstance(value, Mapping) else {}
    commands = value.get("commands")
    return {
        "commands": [c for c in (saved_waiting_command(i) for i in commands) if c is not None]
        if isinstance(commands, list) else [],
    }


def _iso_or_none(at: datetime | None) -> str | None:
    return None if at is None else at.isoformat()


def _saved_utc(value: Any) -> datetime | None:
    """A time saved as an ISO string with its UTC offset, or None when it is
    missing or malformed (a time with no offset could not be compared with
    Home Assistant's clock, so it is dropped too)."""
    if not isinstance(value, str):
        return None
    try:
        at = datetime.fromisoformat(value)
    except ValueError:
        return None
    return at if at.tzinfo is not None else None


class ActivityCursor:
    """The persisted watermark: the newest `event_id` seen. A store written
    before rework #65 also holds `offset_minutes`: it is not read, and goes at
    the next write."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}.activity"
        )
        self.event_id: int | None = None
        self.ours: dict[int, str] = {}
        """Log record number -> the kind of our command that made it, for the
        last `OURS_KEEP` commands matched to a record (`our_records.match`).
        Persisted, so a record read after a restart is still credited to Home
        Assistant. Keyed by the record's own number, never the ack's: the two
        differ on a lock whose counters a factory reset has split."""
        self.last_ack_number: int | None = None
        """The record number the last accepted motor ack carried
        (`our_records.classify_ack`, rule 0): an ack equal to it is a repeat
        and made no record; one below it is a counter restart. Persisted
        beside `ours` so the rule survives a restart."""
        self.waiting: dict[str, list[dict[str, Any]]] = {"commands": []}
        """Our accepted commands still waiting for their record, saved through
        a restart (rework #50, LC-50; rework #62): `commands`, a list of
        plain dicts (`WAITING_COMMAND_FIELDS`). The link fills it; the cursor
        only loads and writes it."""
        self.bolt_push_utc: datetime | None = None
        self.page_asked_utc: datetime | None = None
        """The console's two times (`link._bolt_push_utc`,
        `link._page_asked_utc`), saved through a restart (review 2026-11-27,
        finding 2) so that the record of a change a push showed before the
        restart fires no second automation event after it. The link sets
        them; the cursor only loads and writes them."""

    @property
    def loaded(self) -> bool:
        return self.event_id is not None

    async def async_load(self) -> None:
        data = await self._store.async_load()
        # A body that is not a mapping (a damaged store) loads as empty.
        if isinstance(data, Mapping) and data:
            self.event_id = data.get("event_id")
            ours = data.get("ours") or {}
            if not isinstance(ours, Mapping):
                ours = {}
            # Text only before the set lookup, and a key of decimal digits
            # only (`isdigit` passes "²", which `int` refuses): a damaged
            # entry is dropped, never raised.
            self.ours = {int(k): str(v) for k, v in ours.items()
                         if str(k).isdecimal() and isinstance(v, str) and v in _OUR_KINDS}
            last = data.get("last_ack_number")
            self.last_ack_number = last if isinstance(last, int) and not isinstance(last, bool) else None
            self.waiting = _clean_waiting(data.get("waiting"))
            times = data.get("console_times")
            times = times if isinstance(times, Mapping) else {}
            self.bolt_push_utc = _saved_utc(times.get("bolt_push_utc"))
            self.page_asked_utc = _saved_utc(times.get("page_asked_utc"))

    async def async_save(self, event_id: int) -> None:
        self.event_id = event_id
        await self.async_write()

    def note_ours(self, event_id: int, kind: str) -> None:
        """Remember, in memory and at once, that our command of this kind made
        the record with this log number. `async_write` persists it; the two
        are split so the note exists before anything can read the record,
        whatever the save does."""
        self.ours[event_id] = kind
        for old in sorted(self.ours)[:-OURS_KEEP]:
            del self.ours[old]

    async def async_write(self) -> None:
        waiting = _clean_waiting(self.waiting)
        await self._store.async_save({
            "event_id": self.event_id,
            "ours": {str(k): v for k, v in sorted(self.ours.items())},
            # Left out until an ack has been seen: a store with no key loads
            # as None, so the shape before Step N stands until then.
            **({"last_ack_number": self.last_ack_number}
               if self.last_ack_number is not None else {}),
            # Left out while nothing waits, so the store's shape before
            # rework #50 stands until a command is waiting (LC-50).
            **({"waiting": waiting} if waiting["commands"] else {}),
            # Left out until a push has moved the bolt or a page was answered,
            # so the store's shape before stands until then.
            **({"console_times": {
                "bolt_push_utc": _iso_or_none(self.bolt_push_utc),
                "page_asked_utc": _iso_or_none(self.page_asked_utc)}}
               if self.bolt_push_utc is not None or self.page_asked_utc is not None else {}),
        })

    def to_log(self) -> dict[str, Any]:
        return {"event_id": self.event_id}
