"""Which logs events may go into a person's Report Log.

An allow-list, by journal (owner, 2026-10-07): **an event reaches a
person's file only once it is listed here.** A new event, or an event of a
journal not listed, is refused.

**What is listed (owner, 2026-10-09):** *"All logs that's not for temporary
development is available at user side. It's mainly for them to send to us."*
Every event is here unless it is temporary development (a research
recorder, the push listener's raw document, a timing study, a one-off
migration). The test suite holds
that list, each event with its reason, and fails on any event that is in
neither (`test_report_events_classified`, outside this folder).

**Phones (decided under the same rule, 2026-10-09):** Auto Unlock's records
(its connect press's too), the Paddock's journal, a Sidecar card's and its
phone feed are listed too, each phone's name masked as a person's is
(`report_mask`). The Paddock, a Sidecar card and the phone feed belong to
the house or a board, not to one lock: `HOUSE_JOURNALS` names them, and
every lock's Report Log that is on takes their records.

Pure: no Home Assistant import and no relative import.
"""

from __future__ import annotations

from typing import Any, Mapping

CLOSED = "closed"
"""The summary record every journal ends with."""

REPORT_OWN = frozenset({"report_started", "report_resumed", "report_stopped"})
"""The Report Log's own records: at the top of each file and after a
restart (the model, firmware, hub kind, options and versions), and its last
line at the switch-off."""

LOCK_MODEL = frozenset({
    "model_identified", "unsupported_model", "status_sent", "status",
    "homekit_mode", "homekit_trigger_skipped",
})

COMMANDS = frozenset({
    "motor_sent", "motor_ack", "motor_no_ack", "motor_reply_mismatch",
    "motor_reply_unreadable", "motor_not_sent", "nonce_reused",
    "nonce_read_failed",
    "stale_nonce_or_credential", "confirm_log_record", "confirmed",
    "confirm_jammed", "command_unconfirmed",
    "confirm_fallback_read", "confirm_fallback_gave_up", "confirm_fallback_stopped",
    "confirm_read_failed", "confirm_read_timeout",
    "confirm_reconnected", "confirm_reconnect_failed",
    "credential_error", "credential_refetch", "credential_action_failed",
    "lock_unprovisioned", "lock_error", "transport_error", "read_busy_refused",
    "rejected_read_failed", "reply_mismatch", "motor_written",
    "jam_suspected", "jam_check", "jam_check_read", "jam_record_held", "jammed",
})

COMMAND_LINE = frozenset({
    "command_queued", "command_expired", "command_refused", "command_replaced",
    "command_skipped", "transition_at_press", "transition_at_press_cleared",
    "command_attempt", "command_radio",
})
"""The command line (2026-10-08): a command waiting for its spot or its
radio, and how it ended; Locking…/Unlocking… shown from the press. Step RT
(2026-10-27): each attempt of a person's or an automation's press
(`command_attempt`: the press's id, `n`, `outcome`, `next`, the gap).
Rework #38 (2026-11-17): the Radio sensor's line for each command
(`command_radio`: its result, seconds and radio name; a radio's name is kept
as written, `report_mask.py`)."""

LOCK_LOG = frozenset({
    "access_log_sent", "access_log_read", "access_log_backlog", "access_log_more_pages",
    "access_log_skipped", "access_log_deferred", "access_log_failed",
    "access_log_retry", "access_log_retry_dropped",
    "name_read", "unread_push_read",
    "activity", "bolt_changed", "status_refresh",
    "poll_timeout", "poll_failed", "poll_gave_up",
    "unsolicited_notification",
    "our_record_matched", "our_record_unmatched", "ack_counter_restarted",
    "waiting_restored",
    "row_namer_replaced",
    "advert_record", "advert_record_checked", "advert_record_off", "advert_record_unreadable",
})

CONNECTION = frozenset({
    "radios", "connected", "transport_connected", "disconnected",
    "link_window", "link_finish",
    "subscribe_failed", "first_write_failed", "cache_cleared", "advertisement_lost",
    "connect_dropped", "read_connect_failed", "motor_connect_failed",
    "radio_pin_unsupported", "radio_resettled", "radio_holder_disagrees",
    "keepalive_summary", "keepalive_failed",
    "link_released", "release_deferred",
    "radio_record_loaded", "disconnected_other",
    "sidecar_attempt_cancelled", "sidecar_cancel_result", "sidecar_dropped", "sidecar_lost", "sidecar_pump_failed",
})

CONNECT_LINE = frozenset({
    "connect_started", "connect_try_started", "connect_try", "connect_try_late", "connect_failed",
    "connect_abandoned", "connect_joined",
    "race_round", "radio_skipped", "radio_offline", "radio_online",
})
"""One connection to the lock at a time, and the radio line it goes round
(2026-10-08): every try, on which radio, and why that radio had the turn;
since Step MS-3 each round of the race on the beat, planned and ended (`race_round`),
and each radio a round did not ask (`radio_skipped`: `busy`, or `passed_over` when its
tier's cut had passed).
Since 2026-10-09 (§ 12.3) `connect_started` and `race_round` also carry
`resume_after` (the radio whose link dropped before a command's frame, masked
like every radio) and `connect_started` its run's `resume_of`."""

HEARTBEAT = frozenset({"heartbeat_silence", "heartbeat_heard", "heartbeat_poll_failed",
                       "heartbeat_stall", "beat_source", "beat_clock", "beat_anchor",
                       "beat_burst", "sidecar_flag_stale",
                       "sidecar_flag_late"})
"""The lock's heartbeat (Step W3, `lock_heartbeat.py`): a silence of the lock's
advertising starting and ending, and its own work that raised (a copy, its
tick or a timer: `heartbeat_poll_failed`). Since Step B1 (B1-27)
also its beat clock (`lock_beat.py`): where the copies come from at start, the
clock's counts and the heartbeat's cost every minute, a fresh anchor. Nothing
per beat. Since 2026-10-29 (B1 review finding 9) a tick of the heartbeat's own timer that ran late: Home Assistant
stalled (`heartbeat_stall`). Since Step SF (SF-23) a GATTspeed Sidecar's burst
flag record dropped as stale, from before or during our own link
(`sidecar_flag_stale`), and one older than the Apple Home trigger's burst
window, kept from the trigger (`sidecar_flag_late`, the Step SF review)."""

DOOR = frozenset({
    "door_contact", "door_close_read",
    "autolock_armed", "autolock_cancelled", "autolock_skipped",
    "autolock_firing", "autolock_failed", "autolock_watch",
    "autolock_waiting", "autolock_retry", "autolock_left",
    "autolock_rounds_ended",
    "autolock_saved", "autolock_save_failed", "autolock_restored",
    "autolock_callback", "autolock_heard_again",
    "lock_retry_waiting", "lock_retry_joined",
    "nosensor_window", "nosensor_read",
    "logbook_eligibility", "logbook_slot_failed",
})

APPLE_HOME = frozenset({
    "optimistic_state", "optimistic_skipped", "optimistic_counted",
    "optimistic_confirmed", "optimistic_corrected", "optimistic_kept",
    "optimistic_unsettled", "optimistic_superseded",
})

CLOUD_TOKEN = frozenset({
    "cloud_token_loaded", "cloud_token_refused",
    "cloud_login", "cloud_login_failed", "cloud_login_rejected", "cloud_login_skipped",
    # Rework #113: the session kept for the Wi-Fi push past its `exp`, and its
    # end (`state` and `why` only; no email, no token).
    "account_session",
})

LIFECYCLE = frozenset({
    "setup", "setup_failed", "setup_failed_protocol", "setup_failed_other",
    "teardown_failed", "link_stopped", "options_applied", "lock_components_reconciled",
    "account_login", "user_names_loaded", "user_names_fetched",
    "credential_names_loaded", "credential_names_fetched",
    "name_edits_loaded", "names_edited", "name_edits_dropped", "name_seen_noted",
    "name_former_added", "phone_people_renamed", "phone_people_not_renamed",
})

SIGN_IN = frozenset({
    "signin_attempt", "fetched", "rejected", "failed", "empty_account",
    "reauth_fetched", "codes_unchanged", "lock_route_changed", "lock_not_found",
    "roster_unreadable", "unavailable", "stored_login_rejected", "login_stored",
    "user_names_fetched", "account_login_shared", "lock_named",
    "credential_names_fetched", "credentials_unreadable",
    "names_sync_skipped", "phone_people_renamed", "phone_people_not_renamed",
})
"""The setup, reauth and names-sync sign-in flows."""

WHO_SENT = frozenset({
    "command", "command_result", "command_confirmed", "command_unconfirmed",
    "logbook", "activity_hidden", "lock_retry",
    "row_held", "row_named", "row_flushed", "row_namer_failed",
})
"""Today's `logbook-*` file: who sent each command and by what route, and
each Logbook row (names masked), and `activity_hidden` for a record of a
type no user-facing output carries (`activity.HIDDEN_TYPES`). Step N, N2, W5: a
hand-made row held for the name of the phone the door's Sidecar heard
(`row_held`), the hearing window and phones that named it (`row_named`, phones
and `user` masked as people's names are), a row released unnamed
(`row_flushed`), and a namer that threw (`row_namer_failed`). Every row is a
record's (rework #62): the lock's Wi-Fi push writes none."""

HKTRIGGER = frozenset({
    "hkt_started", "hkt_failed", "hkt_baseline", "hkt_rebaseline", "hkt_paired",
    "hkt_burst", "hkt_step",
    "hkt_fire", "hkt_fire_failed", "hkt_fire_skipped",
    "hkt_backoff", "hkt_summary", "hkt_record",
    "hkt_result",
    "hkt_count_failed", "hkt_burst_failed", "hkt_burst_hook_failed", "hkt_copy_hook_failed",
})

AUTO = frozenset({
    "auto_unlock_connect", "auto_unlock_flow",
    "auto_unlock_firing", "auto_unlock_skipped", "auto_unlock_failed",
    "auto_unlock_attempt", "auto_unlock_read_failed", "auto_unlock_error",
})
"""Auto Unlock's flow (owner, 2026-10-09, plan § 4): its connect press's work,
its attempts (2026-10-13: each one's outcome and what follows it), and where
it ended, by the phone that pressed (its name masked). `auto_gattspeed` was
the connect press's record until 2026-10-09."""

PADDOCK = frozenset({
    "paddock_setup", "paddock_setup_failed", "paddock_listen_failed",
    "paddock_listen_recovered", "paddock_door_opened", "paddock_door_unavailable",
    "paddock_copies_minute", "paddock_copies_error", "paddock_tick_error",
    "paddock_radio_link", "paddock_radio_link_error",
    "paddock_door_back", "paddock_meter_retired",
    "phone_home", "phone_away", "phone_restored", "phase_changed",
    "home_set_changed",
    "crossing", "crossing_held", "crossing_hold_released", "crossing_superseded",
    "crossing_verdict", "crossing_verdict_agreed", "crossing_verdict_ignored",
    "crossing_lock_followed", "crossing_recorder_failed",
    "let_go",
    "door_best_learned", "door_best_forgotten", "door_best_loaded",
    "door_best_save_failed",
    # Step A (RA-35): the Learned Away Radio, one name a line.
    "away_radio_noted",
    "away_radio_learned",
    "away_radio_loaded",
    "away_radio_forgotten",
    "away_radio_save_failed",
    "press_tuning_changed", "press_tuning_refused",
    "gate_tuning_changed", "gate_tuning_refused",
    "arrival_connect_pressed", "arrival_connect_gate", "arrival_unlock_pressed",
    "arrival_unlock_disarmed", "arrival_unlock_done", "arrival_unlock_dropped",
    "arrival_unlock_door_opened",
    "arrival_slow_line_close", "arrival_slow_line_stopped",
    "arrival_presses_failed", "arrival_presses_rearmed",
    "arrival_presses_admitted", "arrival_presses_refused", "arrival_controls",
    "auto_press", "auto_switch", "auto_failed",
    "in_score_score", "in_score_cleared", "in_score_no_flip", "in_score_not_counted",
    "sidecar_door_paddock_reload", "paddock_feed_late_reload",
})
"""The Paddock: who is home, each door crossing and its verdict, the
arrival presses. Phones by their masked names. The `sidecar_door_paddock_reload` of a removed Sidecar card
(its own journal is closed by then) and of a lock set up or removed is written here."""

SIDECAR_CARD = frozenset({
    "sidecar_setup", "sidecar_status", "sidecar_status_unavailable", "sidecar_role",
    "sidecar_locks", "sidecar_locks_refused", "sidecar_reboot_requested",
    "sidecar_reboot_sent", "sidecar_reboot_refused", "sidecar_enroll_started",
    "sidecar_enroll_result", "sidecar_enroll_refused", "sidecar_enroll_cancelled",
    "sidecar_phone_added", "sidecar_phone_refused", "sidecar_phones_sent",
    "sidecar_phones_forgotten", "sidecar_phones_unavailable",
    "sidecar_feed_timer_share",
    "sidecar_feed_paddock_reload", "sidecar_auto_unlock",
    "sidecar_door_paddock_reload",
    "sidecar_door", "sidecar_lock_here",
    "sidecar_old_card_refused", "sidecar_boards_reload",
})
"""A GATTspeed Sidecar's card: the board's status and role, its locks, its
phone pairing (the phone's name masked; never its key or address), and the
Sidecar card's boards added or deleted, or an old card refused."""

CARDS = frozenset({
    "feed_sensor_renamed", "feed_sensor_rename_failed",
})
"""The feed sensors made before the owner's names, renamed once
(`paddock_feed._rename_earlier`), or a rename that failed."""

PHONE_FEED = frozenset({"phone_reading", "phone_window"})
"""Each phone's signal at a Sidecar, by its masked name."""

PUSH = frozenset({
    "cloud_push", "push_connected", "push_session_failed", "push_refused",
    "push_address_skipped",
    "push_stopped",
    "push_other", "push_unparsed", "push_state", "push_hub",
    "notify_flags_read", "notify_flags_read_failed",
    "power_saving_read", "power_saving_read_failed",
    "push_switches_check", "push_switches_notice", "push_switches_notice_failed",
    "push_switches_set", "push_switches_set_failed",
    "push_action", "push_for_older_command", "push_heard_saved",
    "fcm_hub", "fcm_register", "fcm_connected", "fcm_disconnect", "fcm_login_refused",
    "fcm_client_end", "fcm_alive", "fcm_push", "fcm_dropped", "fcm_unparsed",
    "fcm_paired", "fcm_name_wait", "dispatch", "dispatch_heard", "dispatch_device_retired",
    "lock_events_retired", "fcm_missing", "fcm_channel_check",
})
"""The Wi-Fi push (public since Step W2, 2026-10): the listener's session
(`cloud_push.py`: connected, refused, failed, stopped, the token's life,
a message it did not act on; `push_hub.py`: a lock joining or leaving the
account's one session), the bolt state a push set (`push_state`),
the `0xA3` read of the lock's notification switches (at setup, daily and on
the rework #39 triggers), their check, the repair notice and its one set,
someone else's push and whether it fired the automation event
(`push_action`, rework #62: a push writes no Logbook row), and a push taken
by an older command of ours still
waiting (`push_for_older_command`: a sequence number and a kind), and the lock's
first report kept so push counts for the Logbook after a restart
(`push_heard_saved`, rework #12). Every field is a
count, a slug or a UTC stamp, except `push_address_skipped`'s `address`: the
vendor's broker address (the Report Log masks an IPv4 one; the broker
has had IPv4 addresses only). `push_raw` is not listed: it is the whole
redacted vendor document, written to the link logs file only. The Cloud
Notifications listener (rework #49: its hub joining and leaving, its
registration's steps, its connection, and each push it heard, dropped or
could not read) writes the `fcm_*` events, every field a count, a slug or a
class name; the console writes `fcm_paired` (a Cloud Notifications push
joined with the Wi-Fi push of the same change); rework #66 writes
`fcm_missing` (the missed-notification notice raised, cleared or deleted) and
`fcm_channel_check` (its fix's check or subscribe: an outcome slug and a
count); the lock's Dispatch
(`dispatch.py`, rework #69 and #70) writes `fcm_name_wait` (how long the
automation event or the phone notification waited for the person's name, and
how the wait ended),
`dispatch` (one going out: the method, whether the event fired, whether a
phone was notified and how many phones were held back by which rule, whether
it was handed to the automation editor, counts only), `dispatch_heard` (how a
thumbturn, key, Home Key or lock-button use's wait for the name heard at the
door ended: a result slug and its time, never the name; 2026-12-10). The
lock's setup writes `dispatch_device_retired` (what was left of the Dispatch device removed:
counts, or an error class name) and `lock_events_retired` (the
lock's old event entity removed, or an error class name). No name, text or entity id is in any of
them."""

HOUSE_JOURNALS = frozenset({"paddock", "sidecar", "phonefeed"})
"""Journals of the house or a board, with no lock's address: every lock's
Report Log that is on takes their listed records."""

DROPPED_EVENT_FIELDS: dict[str, frozenset[str]] = {
    "notify_flags_read": frozenset({"user_id", "admin_id"}),
}
"""event -> fields left out of that one event's record, in every journal that
takes it (Step W2, 2026-10): the lock's `0xA3` reply carries the account's
user and admin ids, which are not a person's business."""

LINK = (LOCK_MODEL | COMMANDS | COMMAND_LINE | LOCK_LOG | CONNECTION | CONNECT_LINE
        | DOOR | APPLE_HOME | CLOUD_TOKEN | LIFECYCLE | AUTO | PUSH | HEARTBEAT | {CLOSED})
"""The lock's own journal. A setup's proving connection writes the same
events into `config-flow`, so that journal takes the same list."""

REPORT_EVENTS: dict[str, frozenset[str]] = {
    "link": LINK,
    "logbook": WHO_SENT | {CLOSED},
    "hktrigger": HKTRIGGER | {CLOSED},
    "config-flow": LINK,
    "cloud-enrolment": SIGN_IN | {CLOSED},
    "cloud-names": SIGN_IN | {CLOSED},
    "report": REPORT_OWN,
    "paddock": PADDOCK | CARDS | {CLOSED},
    "sidecar": SIDECAR_CARD | CARDS | {CLOSED},
    "phonefeed": PHONE_FEED | {CLOSED},
}
"""journal -> the events of it a person's file takes."""


def allowed(journal: str, event: str, fields: Mapping[str, Any] | None = None) -> bool:
    """Whether this record may go into a person's Report Log.

    By journal and event alone. `fields` is taken and not read: a Sidecar's
    radio fallback was refused by its reason until the owner's 2026-10-09
    rule, and the callers still pass the record."""
    return event in REPORT_EVENTS.get(journal, ())


def dropped_fields(journal: str, event: str | None = None) -> frozenset[str]:
    """The fields a person's file leaves out of `event`'s record, in any
    `journal` (no journal drops a field of its own)."""
    return DROPPED_EVENT_FIELDS.get(event, frozenset())
