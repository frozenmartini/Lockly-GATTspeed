"""Domain constants, GATT handles and every timing this integration uses.

**The GATT UUIDs are written here, in the component itself**: it ships on its
own through HACS and cannot reach anything outside its own directory. It keeps
three conventions: subscribe once per connection, count keepalives on the link,
never log per keepalive.

Every timing below has a reason written next to it. None of them are round
numbers chosen for looking tidy.
"""

from __future__ import annotations

from typing import Any, Final

DOMAIN: Final = "lockly_gattspeed"

# ── Config entry keys ──────────────────────────────────────────────────────
CONF_MASTER_CODE: Final = "master_code"
CONF_LOCK_UUID: Final = "lock_uuid"
CONF_HOUSE_CODE: Final = "house_code"
CONF_LOCK_NAME: Final = "lock_name"
CONF_USER_NAMES: Final = "user_names"
"""The lock's people as read at sign-in: `[[user id, first, last], ...]`.

A hand-off, not a home. The config flow cannot reach the entry's names store
(it has no entry id yet), so it leaves the names here and setup moves them into
the store and deletes this key. It survives in the entry only between those two
moments."""

CONF_CREDENTIAL_NAMES: Final = "credential_names"
"""The lock's PINs, fingerprints, eBadges and RFID cards as read at sign-in
(rework #51, #54):
`[[kind, slot, alt_slot, first, last], ...]`. A hand-off like
`CONF_USER_NAMES`: setup moves it into the entry's `CredentialNames` store and
deletes the key."""

CONF_CLOUD_MODEL: Final = "cloud_model"
"""The model string the account holds for this lock (`mod`), e.g. PGK728WRHK."""
CONF_HUB_KIND: Final = "hub_kind"
"""Which hub the account says is attached: `cloud.HUB_*`. Only the fact; the
hub's serial is never stored."""
CONF_WIFI_SET_UP: Final = "wifi_set_up"
"""Whether the lock's own Wi-Fi is set up in the Lockly app. Only the fact;
the IoT client id it comes from is never stored.

These three are written at setup and refreshed by every later sign-in (reauth,
a names sync on the Logbook page). Nothing on the command path reads them. `wifi_set_up`
alone decides, each only when it is True, whether the Options offer *Cloud
Notifications*, whether the account's push listener starts and whether the
notification switches (`0xA3`) are checked."""
CONF_NAME_SHARED: Final = "name_shared"
"""Whether another lock of the account carries the same Lockly name. Written at
setup, reauth and names sync beside the three facts above."""
CONF_PROPERTY_ID: Final = "property_id"
"""The Lockly home the lock is in. Written at setup, reauth and names sync
beside the three facts above; it is the owner's, so never logged as a value."""
CONF_APP_NAME: Final = "app_name"
"""The lock's name in the Lockly app, written at setup and at every names sync
and reauth. An empty name is never stored. It feeds the card's title, the lock's
device and the Logbook device, and the link's name (`lock_name.py`). It is not
one of the lock facts: those are logged when they change, and a name is not."""

# The account email is Home Assistant's own CONF_EMAIL, stored in the entry.
# The typed password (CONF_PASSWORD) is never stored; its hash is.
CONF_PASSWORD_HASH: Final = "password_hash"
"""The Lockly password's lowercase SHA-256 hex, stored beside `CONF_EMAIL`.

What the app itself stores and re-sends to `login` when its token expires
(`lockly#016`), so a stored one signs in again with no form. Password-equivalent
for Lockly: redacted from diagnostics and never logged. Removed when the
server rejects it, which also raises the `login_rejected` Repairs issue.
"""
LOGIN_REJECTED_ISSUE: Final = "login_rejected"

# ── GATT ───────────────────────────────────────────────────────────────────
WRITE_UUID: Final = "0000fff1-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID: Final = "0000fff4-0000-1000-8000-00805f9b34fb"

CHUNK: Final = 20
"""Hardcoded in the app's BLE layer, and MTU 23 makes it the floor anyway."""

ADVERTISED_SERIES: Final = {
    124: "4H", 127: "YA",
    # The Secure Plus family (2026-09-27): deadbolts, then latches.
    2: "2B", 22: "5B", 86: "SB", 92: "VB",
    4: "2A", 21: "AA", 31: "7A", 85: "PA",
    # Six more Secure Plus types (2026-11): deadbolts 1, 34, 46, 72; latches 6, 18.
    1: "1B", 34: "4B", 46: "FB", 72: "LB",
    6: "1A", 18: "9A",
    # The Touch family (2026-09-27): Flex Touch, Access Touch, Access Touch Pro.
    55: "HB", 58: "JB", 89: "TB",
    # Model 7S and Model 6S (2026-09-27).
    39: "DB", 40: "CA",
    # Vision Elite (2026-09-27); the Vision Zeno advertises `PGK…`.
    80: "PB",
}
"""Served models the app expects to advertise as `LOCKLY` + a two-character
series code + the last six characters of the serial, rather than a `PGK…`
name (`DeviceManager.l()` builds the name that way for every serial not
starting `pgk`; the codes are `LockTypeCodeMap`). Read from the apps; of
these, only type 22's `LOCKLY5B…` has been seen on a lock. A type the map gives no code
(PGD728FC, 19) would advertise `LOCKLY` and six characters, which nothing
here can tell from another lock, so it is not served."""

LOCAL_NAME_PREFIXES: Final = ("PGK", "PGD") + tuple(
    f"LOCKLY{code}" for code in ADVERTISED_SERIES.values()
)
"""What the advertisement actually carries.

`fff0` is **not** advertised and the manufacturer data is Apple/HomeKit, so
neither of Home Assistant's two narrow matcher types is available and the
local name is all there is. It is *shortened* -- `PGK` through an ESPHome raw
scan, longer through BlueZ, because BlueZ merges the scan response and the
raw API does not. Match on the prefix for that reason, never on the full name.
"""

# ── Timings ────────────────────────────────────────────────────────────────
KEEPALIVE_INTERVAL_S: Final = 8.0
"""Four zero bytes to `fff1`, against the lock's ~9.1-10.1 s idle death.

**8 s (owner, 2026-09-21), in place since.** A `keepalive_summary` shows the
interval achieved under Home Assistant's event loop (`loop.call_later`), and a
drop with no other cause is the margin being too thin.
"""

IDLE_WINDOW_S: Final = 60.0
"""The idle window: how long the link is kept after work ends with no more
work (owner's connection policy, 2026-10-12/13, § 1 *One owner, one timer*),
on a `0x52` lock and on a lock not yet identified. An older-command (`0x22`)
lock keeps `IDLE_WINDOW_OLDER_S` (owner, 2026-12-12).

Work -- a command and its confirm, a demand or door read -- finishes, and the
link stays up this long, timed from "work finished" (the
connection policy's amendment of 2026-11-02). New work cancels
the window and starts a fresh one when it ends; a keepalive write never
moves it; at expiry the link is let go. A drop ends it, and nothing
reconnects an idle link. Setup ends with no window (`no_tail`,
`link_manager.py`). When an Apple hub holds the pairing, a burst lets go at
once (§ 3); a lock paired to Home Assistant's own HomeKit Device starts no
hold (`link_burst.py`). Maintenance reads (the daily status, the no-contact
poll, the hardware auto-lock watch) neither start nor reset it. A constant,
not an option (K DECISIONS, call 4).
"""

IDLE_WINDOW_OLDER_S: Final = 0.0
"""The idle window on an older-command (`0x22`) lock: 0 s, the link let go the
moment our work finishes (owner, 2026-12-18, rework #118: "the idle windows
should be 'after finish home assistant commands'"; "The faster we let go, the
better."). The lock sends no broadcast while the link is up, and nothing comes
over the link unasked. It was 30 s (owner, 2026-12-12)."""

KEEPALIVE_SUMMARY_EVERY: Final = 60
"""Say something once every 60 keepalives -- five minutes, not five seconds.

A held link writes every `KEEPALIVE_INTERVAL_S`: some 10,800 a day at 8 s. A record
per write is not a logs file, it is a denial of service on the person reading
it. But a long quiet gap must still leave a trace, because above the lock's
idle timeout the keepalive is the only thing holding the link up, which makes
it the most likely thing to fail and the least likely to be noticed.
"""

REPLY_TIMEOUT_S: Final = 8.0
"""The app abandons a command after 8 s, so anything slower is already lost."""

STATUS_QUICK_TIMEOUT_S: Final = 2.5
"""How long a `0x1E` read after a door change, or in the confirm loop, waits.

Owner, 2026-09-22: "every one second until receive response". A status read
answers in 0.5-0.7 s (worst measured 0.73 s), and a dropped one has never been
answered late -- the count of replies arriving with nothing outstanding has
been zero in every run. So waiting the full `REPLY_TIMEOUT_S` for a read the
lock has dropped is 8 s of a blocked link for nothing: at the door on
2026-09-22 the first confirm read after 21 of 47 motor commands was dropped.
Motor commands and the multi-page `0x94` read keep the full 8 s.
"""

READ_BUSY_S: Final = 5.0
"""A read (any opcode but the motor's) the lock refuses with `F3`, `FA` or
`FF` within this long of our own motor frame, or of a push that moved the
bolt, is the lock still busy with that change, not a credential: logged
`read_busy_refused`, not counted by the hourly credential rule, and read again
(`read_policy`). Owner, 2026-10-26 (Step RT, RT-13): every credential refusal
this lock has answered was such a read, and two in an hour fetched the codes
from the cloud by themselves. Outside it every refusal counts as before; the
motor's own refusals always do.

The access-log read's tries and gaps, which replaced its one retry after
3 s, are `read_policy.READ_RETRY_GAPS_S`."""

POLL_INTERVAL_S: Final = 30.0
"""Status poll, and only while the link is up -- and only with no door contact.

Phase 11.1 (2026-09-21): when a door contact is configured the scheduled poll
is **off** while the link is held. The contact says when someone has certainly
operated the lock, and a read then is worth more than one every 30 s hoping to
land on the moment. The owner chose to run without any timer at all first, to
see what a contact-driven design misses; the unlock-that-never-opens-the-door
case is the one known to be uncovered.
"""

STATUS_REFRESH_S: Final = 86400.0
"""Our-command locks (`0x52`): read status (`0x1E`) again this long after the
last one (owner, 2026-10-07), connecting for it when the link is released. The
command and the door reads never need one; this keeps battery, the lock's own
auto-lock delay and the log read's nonce from going a day stale. Hub-attached
locks are treated as if they had none."""

STATUS_REFRESH_RETRY_S: Final = 3600.0
"""A daily status read that could not connect or got no answer is tried again
this much later, not a day later."""

CONF_REPORT_EPISODE: Final = "report_episode"
"""Options: the Report Log episode in progress, as its file's name without
`.jsonl` (`report_log.ReportLog.stem`). Set by the Report Log switch at its
switch-on and removed at its switch-off; setup resumes it, so a restart or an
Options save carries on the same file. Written by the switch with no reload: a
lock entry has no update listener."""

CONF_REPORT_LABEL: Final = "report_label"
"""Options: the lock's name in its Report Log files, its model and a number
(`PGK728WRHK_1`). Given at the first switch-on and kept for good, so every
file from one lock carries the same name."""

CONF_DOOR_CONTACT: Final = "door_contact"
"""Options: the entity id of a Home Assistant binary sensor on the door.

The lock's own door bits are unusable -- the wired bit reads 1 with nothing
fitted -- so the door state comes from Home Assistant, and any contact works.
"""

DOOR_CONTACT_DEVICE_CLASSES: Final = ("door", "opening", "garage_door")

CONF_PUSH: Final = "push"
"""Options: hear the lock's own Wi-Fi reports through the Lockly account
(`cloud_push.py`, public since Step W2). The lock tells the vendor's cloud when
it locks or unlocks and the listener only listens: it never sends a command and
never asks for anything. Needs a Lockly sign-in (stored, or with Remember off
the session kept for the push past its expiry, rework #113) and the entry's
`wifi_set_up` True; without both the option does nothing. Applied live, with no
reload (`_LiveOptions`). **Off by default** (owner, 2026-12-14: "Our integration
is local Bluetooth with cloud opt in"): the user turns it on."""
DEFAULT_PUSH: Final = False

CONF_LOGBOOK: Final = "logbook"
"""Options: keep this lock's history in Home Assistant's Logbook (rework #108).
Off, no Logbook entry is written and the Logbook sensor is unavailable; the
automation event and the phone notifications go on, and the names stay in use
(`logbook_eligibility.logbook_why`). Applied live, with no reload
(`_LiveOptions`)."""
DEFAULT_LOGBOOK: Final = True
SUBENTRY_LOGBOOK: Final = "logbook"
"""The legacy Logbook settings subentry type (rework #108). Only the lock's
setup reads it now: it removes one it finds, after moving the registry rows
onto the two `lock_component` subentries (`__init__.py`)."""

SUBENTRY_LOCK_COMPONENT: Final = "lock_component"
"""Each lock's two subentries, *Lock* and *Logbook*, with a gear each; the
type's header button is *Account settings* (`config_flow.LockComponentFlow`).
Which one a subentry is, is its unique ID, never its title (the user may
rename it)."""
LOCK_SETTINGS: Final = "lock_settings"
"""The unique ID of the Lock subentry: the lock's device and its entities,
and the gear with the lock's settings."""
LOGBOOK_SETTINGS: Final = "logbook_settings"
"""The unique ID of the Logbook subentry: the Logbook device and its sensor,
and the gear with the Logbook page."""


def component_subentry_id(entry: Any, unique_id: str) -> str | None:
    """The subentry ID of the lock's `lock_component` subentry with this
    unique ID, or None when the entry has none (the user deleted it, or the
    entry has not been set up since)."""
    for sub in getattr(entry, "subentries", {}).values():
        if sub.subentry_type == SUBENTRY_LOCK_COMPONENT and sub.unique_id == unique_id:
            return sub.subentry_id
    return None

CONF_AUTOLOCK_DELAY: Final = "autolock_delay"
"""Options: lock the door ourselves this many seconds after it closes.

**This is the one place this integration sends a motor command nobody asked
for**, and it exists on the owner's explicit instruction (2026-09-22), which
also amended the standing "no automatic re-locking" rule in `CLAUDE.md`. The
reason is not convenience: a command of our own is the only trigger that
guarantees a confirm `0x1E` and a log `0x94`, so a door visit that ends in one
cannot leave the lock entity stale. The evening of 2026-09-21 left it wrong for
26 minutes with nothing to catch it (`handoff/session16.md`).

Stored as a string so "off" is representable; `autolock_seconds` parses it.
Off by default. **Amended 2026-10-08 (owner, "Full retry, amend now"):** once
its delay has run it takes the command line's second spot and keeps it until a
read says locked, the door opens, the contact goes unavailable, an unlock is
sent, someone unlocks it without us (2026-10-09), a newer auto-lock replaces
it, or a lock ahead of it is accepted (2026-10-09: not just sent); after any
failure -- a sent lock with no answer included -- it is sent again on
`AUTOLOCK_BACKOFF_S` (`link_autolock.py`). It never reads first. It only ever
sends a lock. A jam ends it, with no round after (2026-10-24, "Lock jammed no
retry"; `autolock_left` `reason: jam`). The same spot is taken, as a
lock-retry spot, by a person's or an automation's lock that did not succeed
(`link_lockretry.py`, Step RT, 2026-10-27).
"""

CONF_PUSH_HEARD: Final = "push_heard"
"""Options, written by the link, never by the options flow: True once the
lock has sent a report over its Wi-Fi push that moved the bolt (rework #12), so push counts for
the Logbook from setup on after a restart (`logbook_eligibility`). Never
cleared."""

CONF_NOTIFY_PHONES: Final = "notify_phones"
"""A lock Option an earlier build wrote: the mobile app notify entities of
that lock's phone notification. No longer read (the phones are the
Paddock's, `notify_phones.py`); kept so diagnostics still redacts a leftover."""

CONF_AUTOLOCK_SPOT: Final = "autolock_spot"
"""Options, written by the link, never by the options flow: the auto-lock
waiting in its spot, kept across a restart (owner, 2026-10-08 evening, § 00.2
gap 7 A) -- `{id, since_utc, round, due_utc, notice}`. Cleared when the spot
leaves; at startup it comes back if the door is still shut and the setup read
did not find the bolt locked."""

AUTOLOCK_BACKOFF_S: Final = (5.0, 10.0, 20.0, 40.0, 80.0, 160.0, 320.0, 640.0,
                             1280.0, 2560.0, 5120.0)
"""The waits between the auto-lock's rounds (owner, 2026-10-08 evening, § 00.4):
5 s, doubling after every failed round, 11 waits, about 2 h 50 min in all. Each
wait counts from the end of the round before it. After the round that follows
the last wait fails, no further round is timed and no notice is shown (Step
JAM, owner 2026-10-27); the spot stays until one of its exits."""

LOCK_BACK: Final = "lock_back"
"""The `origin` of a spot that is Auto Unlock's lock-back (E5, owner,
2026-10-09; `link_lockback.py`), in its logs records and its saved copy. It
goes whether or not the Home Assistant auto-lock is switched on."""

LOCK_RETRY: Final = "lock_retry"
"""The `origin` of a spot that is a person's or an automation's lock that did
not succeed (Step RT, RT-20, owner 2026-10-26 (a); `link_lockretry.py`), in its
logs records and its saved copy. Like the lock-back it goes whether or not the
Home Assistant auto-lock is switched on, and with no door contact configured
the door is not one of its reasons (RT-21)."""

AUTOLOCK_READ_FRESH_S: Final = 5.0
"""A read of the bolt at most this old that says locked ends the auto-lock's
spot (owner, 2026-10-08 evening, § 00.2 gap 8). An Apple Home flip is not a
read."""

AUTOLOCK_HEARD_GAP_S: Final = 3.0
"""The lock "heard again after a silence" (owner, 2026-10-09, § 12.1, § 12.7):
no radio of Home Assistant's has heard it for this long, then one does. While
the auto-lock's spot waits, that makes one round go at once
(`link_autolock_reasons.py`). The hearing is the lock's heartbeat
(`lock_heartbeat.py`, Step W3): every radio of Home Assistant's, on every
lock."""

AUTOLOCK_HEARD_SAMPLE_S: Final = 1.0
"""How often the waiting spot looks at the lock's heartbeat, as the HomeKit
trigger samples (`homekit_trigger.SAMPLE_S`)."""

HEARTBEAT_SILENCE_BEATS: Final = 6
"""No packet for this many of the lock's beats is a silence: written when it
starts and when it ends (`heartbeat_silence`, `heartbeat_heard`), never per
beat. At the lock's 0.55 s beat that is about 3.3 s, close to the 3 s it was
before Step B1 counted silence in beats (B1-14). The beat is measured, so a
lock advertising at another rate is silent after six of its own beats."""

HEARTBEAT_CLOCK_RECORD_S: Final = 60.0
"""How often the heartbeat writes its `beat_clock` record: the clock's counts,
each radio's delay and spread, and the heartbeat's own time spent (B1-17).
Written from the heartbeat's own calls; no timer of its own."""

HEARTBEAT_STALL_S: Final = 0.25
"""A tick of the heartbeat's own timer that runs this late or more
writes one `heartbeat_stall`: Home Assistant's event loop was stopped for about
that long (B1 review finding 9, owner 2026-10-29). Half the lock's 0.55 s beat,
the tick's own spacing, so an ordinary busy loop writes none."""

CONF_APPLE_HOME_SHOWN: Final = "apple_home_shown"
"""Options, development builds only: what the Lock gear *shows* about Apple Home (owner, 2026-12-17: "Make apple home
not functional for now. Add a dev drop down override to choose apple home"; "Only display"). The Apple Home page's
picture, the menu row's status and the pages' timetables follow it; nothing the integration does reads it, and without
the development overlay it is ignored."""

APPLE_HOME_DETECTED: Final = "detected"

APPLE_HOME_SHOWN_CHOICES: Final = (APPLE_HOME_DETECTED, "not_paired", "home_assistant", "apple")

AUTOLOCK_OFF: Final = "off"

AUTOLOCK_CHOICES: Final = (
    AUTOLOCK_OFF, "0", "5", "10", "15", "20", "30", "45", "60", "90", "120",
    "180", "300",
)
"""`"0"` is "as soon as the door closes": the lock command starts at the close,
and the close is not read first -- the command's own confirm reads the log
(owner, 2026-10-03). There is no floor under it any more (owner's choice): the
1.5 s that used to give a bouncing contact's reopen time to cancel the timer
also put the command behind the close read and, after an unlock, behind the
home hub's connection. What still stops a lock into an open door is the check
made once the radio is ours, before any frame exists (`_autolock_recheck`).
"""


def autolock_seconds(value: str | None) -> float | None:
    """The configured delay in seconds, or None when off or unset."""
    if not value or value == AUTOLOCK_OFF:
        return None
    try:
        return max(float(value), 0.0)
    except (TypeError, ValueError):
        return None


AUTO_UNLOCK_CONNECT_S: Final = 60.0
"""Auto Unlock's connect press is work for this long with no unlock press
(owner, 2026-10-09, plan § 4; connection policy § 3 step 1, 2026-10-13): the
link is brought up and kept, nothing sent, and at the end the manager's
finish rule runs. Flat from the press: a door movement or a command does not
start it again. The same on every lock, Apple Home or not."""

AUTO_UNLOCK_LOCK_BACK_S: Final = 60.0
"""Auto Unlock's lock-back (owner, 2026-10-09, plan § 4, E5; `CLAUDE.md`
§ Safety, amended the same day): this long after the unlock press with no
door opening since, one lock goes to the Home Assistant auto-lock's spot,
which tries it again on its back-off until the bolt is known locked or an
exit. Never an unlock. The round connects cold if the idle window has closed."""


RELOCK_MARGIN_S: Final = 3.0
"""After any unlock: read the log this long after `autolock_delay_s` is up."""

RELOCK_WATCH_MAX: Final = 3
"""Reads after the relock time before giving up on the hardware auto-lock."""

RELOCK_WATCH_GAP_S: Final = 15.0
"""Gap between those reads. Then the door is simply unlocked, and says so."""

NOSENSOR_STEP_S: Final = 30.0
"""The no-sensor window (Step R, N03): after an unlock of ours on a lock with
no door contact (Apple Home or not), its log reads come this far apart."""

NOSENSOR_OFFSET_S: Final = 3.0
"""The first read is `NOSENSOR_STEP_S + NOSENSOR_OFFSET_S` after the frame
left, the k-th `NOSENSOR_STEP_S * k + NOSENSOR_OFFSET_S`."""

NOSENSOR_END_MARGIN_S: Final = 33.0
"""The last read is no later than the lock's own auto-lock delay plus this:
120 s gives reads at 33/63/93/123/153 s, 45 s at 33/63, 0 none."""

NOSENSOR_DELAY_MAX_S: Final = 64800.0
"""The longest hardware auto-lock delay the Lockly app lets a user set, 1080
minutes (owner, 2026-10-14, Step R P1). A larger delay read from the lock is
out of range: no window, one record saying so."""

ANCHOR_TOLERANCE_S: Final = 180
"""A record whose UTC instant lands within this of a door event or one of our
own commands is anchored: the lock's clock was where our last `0x1E` put it."""

OUR_RECORD_WINDOW_S: Final = 6.0
"""How far before its ack the record our own command made may be stamped
(`our_records.match`, rule 2): the window is `[ack - this, ack]`. Measured
over 104 commands (2026-10-14/15): the record's stamp minus the ack's arrival
was -1.97 … -5.01 s, whole-second stamps on a lock clock ~1 s behind ours.
The upper edge is the ack itself, which is what tells a burst of three
commands in five seconds apart. Used only when the ack's record number does
not name the record (a lock whose counters were split by a factory reset)."""

ACTIVITY_KEEP: Final = 20
"""Recent activity records kept in memory for diagnostics."""

STORAGE_VERSION: Final = 1

EVENT_TYPE: Final = "lockly_gattspeed_event"
"""One bus event per new access-log record, fired at the record's own UTC
instant when its frame is known (`time_fired`), so the Logbook places it where
it happened. Its `entity_id` and `device_id` name the Logbook
entity and device, and nothing of the lock's, so the line shows on the Logbook
device's page and not on the lock's (owner, 2026-09-23). For automations,
fired by the lock's Dispatch (`dispatch.py`): at the read or the push, or a
moment later where it waits for a name (on a door with a GATTspeed Sidecar,
the name heard at the door, owner 2026-12-10); the Logbook row is
`LOGBOOK_EVENT_TYPE` (Step N2-20).
"""

LOGBOOK_EVENT_TYPE: Final = "lockly_gattspeed_logbook"
"""The Logbook row for each record, the one `logbook.py` describes: the
automation event's data plus the row's final `user` and `message` and
`held_s`, at the same `time_fired`. Fired at once, except a thumbturn or
touchscreen-lock row on a door with a GATTspeed Sidecar, which may wait a
second or two for the name of the phone the door's Sidecar heard (`row_hold.py`;
owner 2026-10-15, Step W5)."""


def logbook_device_key(address: str) -> str:
    """The Logbook device's identifier: a second device under the same entry,
    so its Activity panel holds the lock's log alone (owner, 2026-09-23).

    The value still says `lock_log`, the device's first name, on purpose: an
    identifier is invisible, and changing it would leave the house's existing
    device behind, empty. The name the owner sees comes from `DeviceInfo`."""
    return f"{address}_lock_log"


def dispatch_device_key(address: str) -> str:
    """The identifier of the lock's Dispatch device, which earlier builds made
    beside the lock's and the Logbook's for the Dispatch switches. No longer
    made: the lock's setup removes what is left of it
    (`lock_name.retire_dispatch_device`)."""
    return f"{address}_dispatch"


def logbook_unique_id(address: str) -> str:
    """The Logbook sensor's unique id. The bus publisher looks the entity up
    by it to file each row under it, so the two must never drift apart."""
    return f"{address}_logbook"


def last_used_by_unique_id(address: str) -> str:
    """The "Last operator" sensor's unique id (it was "Last used by" until
    0.7.0; the id keeps that). Dispatch looks the entity up by it to name it
    in each record it hands to the automation editor's trigger
    (`automation_feed.py`), so the two must never drift apart."""
    return f"{address}_last_used_by"


AUTOMATION_STATE_SIGNAL: Final = f"{DOMAIN}_automation_state"
"""The first of the two signals a lock or unlock, or a phone's press, is sent
on (`automation_feed.py`): the "Last operator" sensor writes its state on
it."""

AUTOMATION_SIGNAL: Final = f"{DOMAIN}_automation"
"""The second signal, sent straight after the first in the same callback: the
trigger of the automation editor runs on it. A condition beside one of them
therefore always reads the use that started it."""


CONTACT_READ_MIN_GAP_S: Final = 2.0
"""A contact that bounces must not become a burst of status reads.

Placeholder (§3.4 of the Phase 11 plan): refine from the logs files of the
first live run, not from reasoning.
"""

CONFIRM_TIMEOUT_S: Final = 40.0
"""Budget for watching the bolt reach the commanded position.

Raised from 30 s on 2026-09-23: five `0x94` reads at their worst (two 2.5 s
replies each, a 1 s gap between) plus the pause come to about 31 s, and this is
also the window in which `_recently_commanded` calls a bolt change ours. Since
the `0x94` confirm it also bounds the time spent waiting for a dropped link to
come back, which spends none of the five reads.

Reaching it publishes `command_unconfirmed`. It does **not** retry the motor
command and never triggers a re-lock.

Measured 2026-09-20 over six commands on a persistent subscription: the ACK
lands at ~1.8 s and the confirmed bolt at ~2.4 s median, worst observed 3.1 s,
with the first poll answering in five of six. The budget is wide because one
swallowed read costs a whole `REPLY_TIMEOUT_S` and there has to be room left
to actually see the bolt afterwards.
"""

JAM_OPEN_TYPES: Final = frozenset({37, 38})
"""`door_jammed`, and `door_jammed_sensor` ("Autolock is disabled due to the
door is open"). A record of either under the ack's id is not a confirmation."""

CONFIRM_FIRST_READ_DELAY_S: Final = 1.0
"""Motor ack -> this long -> the first confirming `0x94` read, on a lock whose
link is kept after the work (owner, 2026-10-14: the longer wait is the safer
one; 0.5 s only did better on the owner's lock because of Apple Home's own
read after every change). The same 1.0 s on every lock, Apple Home in use or
not (owner, 2026-10-26, Step RT RT-11: "Yes 1s everywhere"; the Apple Home
pause of its own went with Step BD, 2026-11-03).

Owner's flow, 2026-09-22: "command - 2s -> acknowledgement - 0.5s -> 94". A
read 0.2 s after the ack was dropped in 21 of the 43 commands where the motor
ran; 1.0 s gave 10 of 10 answered. 0.5 s was measured since (7 of 48 first
reads dropped, Oct 1 to 5) -- the retries below make a drop cost time, never
the result, and `confirm_read_timeout` with `attempt: 1` in the logs file
counts it.

Our own auto-lock waits the same pause as every other command (owner,
2026-10-05; it had 1 s of its own, and 22 of its 66 first reads from Oct 1 to
5 were dropped): this one. Its read goes on the command's own link.

The pause is the same whether or not the lock's Wi-Fi push is expected
(owner, 2026-11-22). A push that confirms the command inside it fires the
command's automation event; the pause still runs its full length, and one
`0x94` then brings the record for the Logbook row (rework #62)."""

BURST_PAIR_S: Final = 6.0
"""How far apart an Apple Home burst and a push may be and still be the same
change (rework #50, rule 9). Measured over 84 bursts with an Apple TV
(ALGORITHM § 5): 80 had a push, 66 of them first (63 within 1 s, the others
3.7, 4.1 and 4.4 s before), 14 after (0.1 to 2.9 s). A development number."""

BURST_PUSH_WAIT_S: Final = 1.0
"""How long the burst's `0x94` waits for the push on a lock paired to Home
Assistant's own HomeKit, where no hub takes the link (rework #50, ALGORITHM
§ 4.3): the push in, the read is cancelled; no push, it goes. On the Apple TV
figures (ALGORITHM § 5) a 1.0 s wait meets 72 of 80 pushes; no such lock has
been measured. A development number."""

FCM_MATCH_MS: Final = 300
"""How far apart, in milliseconds, Lockly's own time stamps on a Cloud
Notifications push and on the Wi-Fi push may be and still be the same change
(rework #49; the owner, 2026-11-26): within ±300 ms, the edge inside."""

FCM_PARTNER_S: Final = 2.0
"""How long a Cloud Notifications push that came first waits for its Wi-Fi
push, and how long a change waits for its Cloud Notifications push, before
either is let go (rework #49)."""

FCM_MISSING_CHANGES: Final = 3
"""Wi-Fi pushes that moved the bolt, in a row, whose Cloud Notifications
push never came within `FCM_PARTNER_S`, before the lock's repair notice
(rework #66; the owner, 2026-12-05: three, as the watcher)."""

NAME_READ_AFTER_S: Final = 0.5
"""The read after push: how long after the first of the pair (the Wi-Fi
push, Lockly's notification) the other may come before Home Assistant reads
the lock's log for the name: the name read (owner, 2026-12-05: "After 1s of
receiving either mqtt or fcm if the other one not coming connect read or ride
the connection to read."; rulebook § 2, *Two reads may connect for
themselves*). 0.5 s since rework #88 (owner, 2026-12-07: "Yes default to
0.5s"; the owner's own test, 2026-10-26: "At delay 0 it got F5 every read
command. But at 0.5 it has 100% success"). The same for every change,
whoever moved the bolt. A development install may set another number
(`LocklyLink.set_name_read_after_s`); every other install uses this."""

NAME_READ_AGAIN_S: Final = 1.0
"""The gap before the name read's second ask, after a first ask that did not
start or whose page held no record of the change's type (`dispatch.py`
`_ask_again`). Not the read after push: kept at 1.0 s when that went to 0.5 s
(rework #88), so the second read is not sent before the lock has written its
record."""

EVENT_NAME_LIMIT_S: Final = 4.0
"""The longest the automation event of a change that names a person waits
for its name, from the push's arrival; past it the event fires once with no
name (owner, 2026-12-05: "automation event if not coming fast then no point
in coming at all"; the 4 s agreed). Every lock (`dispatch.py`)."""

HEARD_MARGIN_S: Final = 0.01
"""On a door with a GATTspeed Sidecar, a thumbturn, key, Home Key or
lock-button use waits for the name of the phone heard at the door, until the
moment the namer gives (`paddock_names.NAME_AFTER_S` after the lock's move,
0.5 s after a push), then this much more (`dispatch.py`, the name heard at
the door). It covers the namer's clock, Bluetooth's coarse monotonic clock,
which moves in 4 ms steps and can read up to about 6 ms behind the timer's own
(measured on the owner's box): with no margin the namer can still answer
"wait" and the name is lost. A reading is in the Paddock's memory the instant
it arrives, so there is nothing else to wait for (owner, 2026-12-10: 0.1 s
cut to 0.01 s). Too short shows as `dispatch_heard` `still_waiting`."""

PHONE_NAME_LIMIT_S: Final = 30.0
"""The longest the phone notification of such a change waits for its name,
from the push's arrival (owner, 2026-12-05: "Phone push notifications can be
more lenient."). A development install may set another number
(`LocklyLink.set_phone_name_limit_s`); every other install uses this."""

UNREAD_PUSH_READ_S: Final = 360.0
"""How long after a Wi-Fi push that moved the bolt Home Assistant waits for
some read to bring its record before it connects for one `0x94`, then lets
go: the 6-minute read (owner, 2026-12-05: "Slow wait for 6 mins before read.
... If no door open, cold connect read 6mins after.")."""

ACK_TIMES_KEEP: Final = 16
"""How many of our own acks to remember by record number, for stamping their
Logbook lines at the ack (`LocklyLink.ack_time_for`). A record found later than
that many commands is stamped at the lock's clock like any other."""

CONFIRM_READ_TRIES: Final = 5
"""Confirming `0x94` reads per command: the first after the pause, then one a
`CONFIRM_POLL_GAP_S` after each that was dropped or did not yet hold the
record the ack named. Reads only -- these reads send no motor frame."""

LOG_QUICK_TIMEOUT_S: Final = 2.5
"""How long a confirming or door-change `0x94` read waits for its reply
before it counts as dropped and is asked again.
Same reasoning as `STATUS_QUICK_TIMEOUT_S`: a dropped read has never been
answered late."""

CONFIRM_FALLBACK_AT_S: Final = (1.0, 3.0, 5.0, 10.0, 15.0)
"""When a command's confirm gives up, the lock's log is read again at these
times after it -- one read each, stopping at the first that answers (owner,
2026-10-07). Every lock, Apple Home or not: Apple's home hub can hold the lock
for ~8-10 s after a change, so the last try at 15 s comes once it is free.
Reads only -- these reads send no motor frame."""

CONFIRM_POLL_GAP_S: Final = 1.0
"""Wait between confirming reads -- **after** the first one, never before it.

Poll from t=0. A fixed sleep followed by a single read can return the position
from *before* the command and log it as the outcome; that is how an earlier
bench produced a bolt figure that had to be withdrawn.
"""

RADIO_LINE_S: Final = 60.0
"""How long a connect with no command waiting goes round the radio line --
setup, a read that connects for itself, the hold's reconnect -- counted from
its start. The command's life (`COMMAND_LIFE_S`), the only number the owner
gave the line; a command waiting extends it to its own end."""

SIDECAR_TRY_MS: Final = 1500
"""How long a GATTspeed Sidecar tries to connect when the radio line asks it,
in ms: the board's own bound, sent as `timeout_ms` (owner, 2026-10-16, Step W4,
W4-12: "5s bound on sidecar is too long. Not hearing phone for 5s will fail
every crossing"; shown the table, the owner chose 1.5 s). The board hears no
phone while it dials (esp-idf #6688), and the phones are what the door's
crossings are judged on, so a Sidecar that is getting nowhere gives up after
1.5 s, answers "not connected" and hears the phones again, while the other
radios in the line carry on. A link that comes up inside it is the try
connecting (`link_sidecar.py`)."""

# ── The radio race on the lock's beat (Step MS-3, owner 2026-10-23) ──────────
# `link_radio_line.py` builds `race_plan.RaceConsts` from these every round.

RACE_SIZE: Final = 3
"""How many of Home Assistant's radios race for the link in one round: "the
best three radios connect at once" (owner, 2026-10-23; the stock-proxy trial:
three at once won 45/45)."""

RACE_FLOOR_DBM: Final = -100
"""The floor a radio must clear to race: its median signal of the lock over
the recent beats (owner, 2026-10-23: "1 -100"; "The one that's so so far away
but just happens to hear the lock recently shouldn't be in the race"). A radio
below it may still fill an empty place (MS3-09)."""

RACE_SIGNAL_BEATS: Final = 20
"""The window the floor and the ranking read, in the lock's beats: about 11 s
at the 0.55 s beat (MS3-22, PROPOSED). At least `radio_signals.MIN_SIGNALS`
signals in it make a median."""

SIDECAR_ADVERTS: Final = 2
"""The adverts the lock's own door Sidecar has to itself in a round: `N` and
`N+1` (owner, 2026-10-23: "we predict sidecar to success in connection with 2
adverts")."""

RACE_ADVERTS: Final = 5
"""The adverts the race has: `N+2` to `N+6` with a Sidecar, `N` to `N+4`
without. 3 at first (owner, 2026-10-23: "giving proxies just 3 adverts instead
of 5"); 5 since 2026-12-12, the value tuned in testing."""

QUIET_ADVERTS: Final = 1
"""The adverts nobody is asked for after the race's cut, in every house
(owner, 2026-10-23: "One quiet beat, both houses"): the clearing beat for the
cancels, and the beat the Sidecar hears phones on again."""

LEAD_SIDECAR_S: Final = 0.48
"""How long before its advert a connect request leaves for the Sidecar: the
transit (Home Assistant to the board, 10-70 ms) plus an ESP32 initiator's
ready-up. Provisional (owner, 2026-10-23: "Take the proposed leads"); tuned
from `landed_beat` in the logs files (MS3-04); 0.48, 0.40 and 0.40 for the three
leads since 2026-12-12, the values tuned in testing."""

LEAD_PROXY_S: Final = 0.40
"""The same lead for an ESPHome Bluetooth proxy (MS3-20)."""

LEAD_LOCAL_S: Final = 0.40
"""The same lead for the host's own adapter or a USB dongle: no Wi-Fi in
between (MS3-20)."""

BEAT_CUT_MARGIN_S: Final = 0.10
"""A cut lands this long before the advert the next tier wants (owner,
2026-10-23: "Cuts land just before an advert on purpose"): Wi-Fi plus the
in-stack cancel, ~24 ms measured (MS3-23, PROPOSED)."""

SIGMA_GUARD: Final = 2.0
"""A request leaves this many of the clock's `σ` earlier than its lead says
(owner, 2026-10-23: "2σ"; MS3-21, PROPOSED)."""

SIGMA_LEAD_SHARE: Final = 0.5
"""A `σ` above this share of a lead the round uses counts as no prediction
for the round (owner, 2026-10-23: "about half the lead"; MS3-21, PROPOSED;
the whole round, owner at P1, MS3-46)."""

SIDECAR_GRACE_S: Final = 0.7
"""With no prediction, how long the Sidecar is asked alone before the race's
requests go (owner, 2026-10-23: "The grace is 0.7s but sidecar cut is 1.5s
still"; 0.15 s plus one beat)."""

RACE_CUT_S: Final = 5.0
"""With no prediction, how long after its start the race is cut (owner,
2026-10-23: "With 5s if no connection we already know that they all fail")."""

ROUND_WAIT_S: Final = 0.5
"""With no prediction, the wait after a round's cut before the next round
(the plan's 0.5 s; on the beat the quiet advert takes its place)."""

LINK_LANDING_S: Final = 0.07
"""A link comes up this long after the advert it was made on: the research
doc's assumed delay, used to count `landed_beat` from the target (MS3-35,
PROPOSED)."""

LINE_LOOK_S: Final = 0.5
"""The radio line's look-round pace: how long the loop sleeps when nothing is
due sooner (MS3-26)."""

PROXY_CUT_FROM: Final = "2026.10.0"
"""The first ESPHome release whose Bluetooth proxy really ends a connect
Home Assistant gives up on (esphome#19859). An older proxy only schedules the
disconnect, and cuts jam the board (esphome#19858), so its try is never cut
(`routing.proxy_cuts`). A version that cannot be read or ordered counts as
older."""

COMMAND_LIFE_S: Final = 60.0
"""How long a command waits in the command line for its frame to go out,
counted from its own issue (owner, 2026-10-08 evening, `link_queue.py`). A
command that replaces another gets a life of its own, never the rest of the
one it replaced. One that runs out sends nothing: Locking…/Unlocking… is
taken back and the caller is told. For the Home Assistant auto-lock it bounds
one round."""

UNLOCK_RETRY_GAPS_S: Final = (1.0, 2.0, 4.0, 8.0)
"""The gaps between a person's or an automation's unlock attempts
(`link_retry.py`, Step RT, RT-32): after a refusal, a frame not sent, or a
read saying the bolt did not move, counted from the attempt's end; the last
repeats. After a `0x22` stale-nonce `F3` the gap is 0 (the next attempt reads
`0x1E` first, RT-33). A gap that would end at or past the press's life
(`COMMAND_LIFE_S`) is not begun. The numbers are the planner's, under the
owner's 60 s ("a few times")."""

COMMAND_CONNECT_GAP_S: Final = 1.0
"""The pause before a waiting command starts another connect after the one
it started failed (`link_queue.py`). Not a rule of the owner's: a guard on a
loop, so a lock no radio hears -- a connect that fails at once -- is not
asked for again and again, as fast as the loop turns, for the command's
whole life. The radio line waits for a radio to hear the lock; this is left
for a connect that fails before the line starts -- no radio holding a record
of the lock at all."""

LATE_LINK_PARK_S: Final = 3.0
"""How long a late link (an older proxy's try that came up after its run)
is kept for a waiting command between two of its runs -- the pause above --
before it is let go (`link_connect._park_late`, radio review of 2026-10-08,
finding 3). A guard, not a rule of the owner's: the next run normally takes
it at once."""

PHONE_MS_DEFAULT: Final = 550
"""One beat of this lock, in milliseconds, until the beat clock has measured
the interval (and for a lock never heard).

The Sidecar answers a phone that was heard, when nothing is waiting on it, one
beat after the lock's last advert. Home Assistant sends the interval it has
measured with every ask (`phone_ms`); this is what it sends before that, and
what a board uses when an ask carries none. 550 is this lock's beat as
measured on the bench; no per-model value is kept until a second model has
been measured.
"""
