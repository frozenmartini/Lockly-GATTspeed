"""JSONL logs files for the component -- a deliverable, not scaffolding.

The owner's standing instruction, 2026-09-19:

    "logs are very important for integration development. so whenever you have
    the chance to build watcher and keep logs files just do it for everything."

The reason is specific to this device rather than general good practice. There
is no vendor documentation, the lock is on a front door, and the interesting
events -- a drop, an unsolicited notification, an `0xF1` battery flag, a reply
belonging to the wrong command -- are rare and unrepeatable on demand. One
printed to a log buffer and rolled away is a finding lost, and the next chance
to see it may be days off.

Three things this module exists to get right:

**It writes off the event loop.** Records are buffered and flushed from an
executor job. A synchronous `open().write()` in a callback would block the
loop on every keepalive summary. `JsonlWriter` opens the file there once and
keeps it open, so even the last batch at a Core stop opens nothing on the loop.

**It refuses to write a secret, structurally.** `_SECRET_KEYS` is a deny-list
applied to every field name before serialisation. The redaction rule is not
relaxed in logs, it is strictest there, and a deny-list beside the writer
catches a careless call site that a code review would not.

**It survives an integration update.** The directory is
`<config>/lockly_gattspeed/logs/`, beside the config rather than inside the
component, because HACS replaces the component directory wholesale.

**The developer logs files are not written here.** Their sink -- which
directory, which journals, the file names, the continuation rule -- lives in
the private development overlay, the package `_dev` a development install
places beside the component, found through `overlay.dev()` by
`async_logs_ready`. A published install has no overlay: its fronts carry no
developer writer and nothing is written for developers, whatever marker is
left in the slot. The shared writer (`JsonlWriter`), the hub and the fronts
stay here, because the Report Log uses them on every install.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
import weakref
from collections import deque
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType
from typing import Any

from homeassistant.core import HomeAssistant, callback

_LOGGER = logging.getLogger(__name__)


# No module-level relative import, on purpose: this module is loaded **by
# path** in one test, to exercise it behind a two-symbol Home Assistant stub,
# and a relative import would drag in the package `__init__` and with it the
# whole of Home Assistant. The one it makes, of `overlay`, is inside the
# function that looks for the development overlay (`_discover_overlay`), and
# loaded by path it fails there as "no overlay".
#
# The development install marker (`.dev-install`) is read nowhere in the public
# component: its name, its reader and its switch test are the overlay's
# (`_dev/marker.py`, Stage B step 13).


FLUSH_DELAY_S = 2.0
"""Coalesce bursts. A motor command writes five records in three seconds."""

MAX_BUFFER = 2000
"""Drop oldest beyond this, so a stuck executor cannot grow without bound."""

MAX_BYTES = 8 * 1024 * 1024
"""Roll to a new file past this. At the cadences this component uses -- a
keepalive summary every five minutes, a poll every thirty seconds -- that is
months, not days."""

_SECRET_KEYS = frozenset(
    {
        "access_code",
        "beacon",
        "clientId",
        "clientid",
        "creds",
        "email",
        "frame",
        "hex",
        "house_code",
        "hubid",
        "iotdm",
        "irk",
        "irk_hex",
        "key",
        "master_code",
        "mc",
        "nonce",
        "password",
        "password_hash",
        "plain",
        "plaintext",
        "token",
        "uuid",
    }
)
"""Never serialised, whatever a call site passes.

Byte **counts** and decoded fields are the contract; `*_len`, `*_bytes` and
`*_digits` names pass through untouched, which is why the deny-list can be
exact-match rather than a substring scan.
"""


ALARM_LEVEL = "alarm"
"""The `level` a record carries when its event is an error (owner, 2026-10-09,
plan § 12.4: *"yes all alarm should be raised inside the logs. Both dev logs
and user report function logs."*). An ordinary record has no `level` at all."""

ALARM_EVENTS = frozenset({
    # What the development watcher (`watch_component.py`) has always called an alarm: the
    # auto-lock's and Auto Unlock's failures, the motor path's, the confirm's
    # jam, a model or credential the lock refused, and a failed setup.
    "autolock_failed", "autolock_save_failed", "autolock_rounds_ended",
    "command_expired", "command_unconfirmed", "confirm_jammed",
    "auto_unlock_failed", "auto_unlock_error", "auto_unlock_read_failed",
    "unsupported_model",
    "motor_reply_mismatch", "motor_no_ack", "motor_reply_unreadable",
    "motor_connect_failed", "credential_error", "credential_action_failed",
    "setup_failed", "setup_failed_protocol", "setup_failed_other",
    # Plan § 12.4's list, which the watcher still had as `warn` or `note`.
    "confirm_read_timeout", "confirm_read_failed", "confirm_reconnect_failed",
    "access_log_failed", "poll_timeout", "poll_failed", "poll_gave_up",
    "keepalive_failed",
    "reply_mismatch", "lock_error", "transport_error", "subscribe_failed",
    "first_write_failed", "teardown_failed",
    # Step RT (RT-13): a read refused inside the busy band, read again.
    "read_busy_refused",
    # A welcome-mode refusal's follow-up read failed; the refusal stands.
    "rejected_read_failed",
    "push_session_failed",
    # Step N2: our own code raised while the Paddock's namer was asked or a
    # held Logbook row was fired.
    "row_namer_failed",
    # Every other event whose meaning is a read, a call or a save that failed,
    # or a lock that said no (owner, 2026-10-09: "Make it alarm on every
    # error").
    "read_connect_failed", "nonce_read_failed", "notify_flags_read_failed",
    "power_saving_read_failed", "push_switches_set_failed", "push_switches_notice_failed",
    "stale_nonce_or_credential", "lock_unprovisioned", "confirm_fallback_gave_up",
    "sidecar_pump_failed", "sidecar_dropped",
    "sidecar_enroll_refused", "sidecar_locks_refused",
    "sidecar_phone_refused", "sidecar_reboot_refused",
    "hkt_failed", "hkt_fire_failed", "hkt_burst_failed", "hkt_burst_hook_failed",
    "hkt_copy_hook_failed",
    "hkt_count_failed",
    "hk_watch_failed",
    "cloud_login_failed", "cloud_login_rejected", "stored_login_rejected",
    "lock_not_found", "roster_unreadable", "credentials_unreadable", "empty_account",
    "paddock_setup_failed", "paddock_listen_failed", "arrival_presses_failed",
    "auto_failed", "crossing_recorder_failed",
    # Step RS (RS-23): a gate or a hook failed on the 0.1 s tick (once a minute
    # per place); the In score judges there, as the recorder does at the pass.
    "paddock_tick_error",
    "door_best_save_failed", "away_radio_save_failed",
    "feed_sensor_rename_failed", "logbook_slot_failed",
    # Step W3: the lock heartbeat's copy, tick or timer raised (written once).
    "heartbeat_poll_failed",
    # Rework #49: Google refused the stored pair at the Cloud Notifications
    # listener's login.
    "fcm_login_refused",
})
"""Events that are an error whatever their fields say: the one list, kept
here because `Logs.__call__` is where every record passes -- the developer
files and the Report Log both take their records from it -- and this module
has no module-level relative import (see the note after the imports). The suite holds it
against plan § 12.4's events and the names the component writes."""

ALARM_WHEN: dict[str, tuple[str, frozenset[Any]]] = {
    # Step JAM (2026-10-27): the entity shows Jammed; a read of the check
    # that got no answer.
    "jammed": ("state", frozenset({"set"})),
    # Our lock answered `failure_0x01`. A door opening on a bolt held locked
    # is only a reason to check: the check's verdict (`jammed`) says if it was.
    "jam_suspected": ("trigger", frozenset({"ack"})),
    "jam_check_read": ("result", frozenset({"failed", "not_connected"})),
    # The second FF's fetch of the codes failed (owner, 2026-10-24): the saved
    # login refused, the server out of reach, its record unusable, or a raise.
    "credential_refetch": ("outcome", frozenset({
        "login_refused", "unreachable", "fetched_unusable", "failed"})),
    "autolock_callback": ("reason", frozenset({"read_failed"})),
    "auto_unlock_connect": ("link", frozenset({"connect_failed"})),
    # Session 160: the burst hold's restore of our link could not connect.
    "burst_restore": ("state", frozenset({"failed"})),
    "autolock_watch": ("state", frozenset({"read_timeout", "read_failed", "gave_up"})),
    "nosensor_read": ("outcome", frozenset({"read_timeout", "read_failed", "connect_failed"})),
    "command_result": ("outcome", frozenset({
        "rejected", "credentials_rejected", "not_sent", "unknown", "failed", "error",
        "expired"})),
    "sidecar_enroll_result": ("state", frozenset({"failed", "timed_out", "no_irk"})),
    # A radio's own try that errored, inside its run or after it; one cut at
    # its turn's end, left running or let go is the radio line at work.
    "connect_try": ("outcome", frozenset({"failed"})),
    "connect_try_late": ("outcome", frozenset({"failed"})),
    "status_refresh": ("state", frozenset({"no_answer", "failed"})),
    "confirm_fallback_read": ("result", frozenset({"timeout", "failed"})),
    "sidecar_lost": ("reason", frozenset({"write failed", "receive failed"})),
    "sidecar_status_unavailable": ("reason", frozenset({"status_failed"})),
    "sidecar_phones_unavailable": ("reason", frozenset({"failed"})),
    "autolock_left": ("reason", frozenset({"credentials_rejected"})),
    "push_stopped": ("reason", frozenset({"login_rejected"})),
    # Step G: the card's watch of its board could not subscribe, or a
    # subscriber to its Auto Unlock eligibility raised.
    "sidecar_auto_unlock": ("problem", frozenset({"watch_failed", "observer_failed"})),
    # Rework #49: a Google or Lockly call of the Cloud Notifications listener
    # that failed; a push that would not decrypt.
    "fcm_register": ("result", frozenset({"failed"})),
    "fcm_push": ("decrypt", frozenset({"failed"})),
    # Rework #84: the heartbeat did not start (Bluetooth would not register
    # the per-advertisement callback: not set up).
    "beat_source": ("source", frozenset({"none"})),
    # Rework #108 (review r108, finding 9): a names sync's update of another
    # lock raised; the sync went on without it.
    "names_sync_skipped": ("reason", frozenset({"failed"})),
}
"""event -> (field, values): an error only when the field has one of these
values. The hardware auto-lock watch's failed reads, a
command that did not work, a board enrolment that captured nothing, a radio's
try that errored, a read that got no answer or failed, a Sidecar link lost to
a failed call, a call to the board that failed, an auto-lock that left
because the lock refused the credentials, a push listener stopped by a
refused login, a Cloud Notifications call that failed or a push that
would not decrypt, and a heartbeat that did not start (owner, 2026-10-09:
"Make it alarm on every error"). One field per event: every error value
found so far is told by one field."""

ALARM_NOT_WHEN: dict[str, tuple[str, frozenset[Any]]] = {
    "connect_failed": ("reason", frozenset({"stopping"})),
    # The setup's reconcile of the lock's Lock and Logbook subentries: an
    # error when its registry moves raised, which the record says with an
    # `error` field; without one it is the ordinary record of what moved.
    "lock_components_reconciled": ("error", frozenset({None})),
}
"""event -> (field, values): an error except when the field has one of these
(None: the record has no such field). A connect that failed because the link
is unloading is the ordinary end of a reload, not an error (the watcher's
rule, kept)."""

SIGN_IN_JOURNALS = frozenset({"cloud-enrolment", "cloud-names"})
SIGN_IN_ALARMS = frozenset({"failed", "rejected", "unavailable"})
"""The sign-in flows write the plain words `failed` (the call raised),
`rejected` (the email and password were refused) and `unavailable` (the key
material went away). They are errors in those two journals and nowhere else."""


def is_alarm(event: str, fields: dict[str, Any], journal: str | None = None) -> bool:
    """Whether this record is an error, from its event, its fields and its
    front's journal. Pure, and cheap enough to ask of every record."""
    if event in ALARM_EVENTS:
        return True
    rule = ALARM_NOT_WHEN.get(event)
    if rule is not None:
        return fields.get(rule[0]) not in rule[1]
    rule = ALARM_WHEN.get(event)
    if rule is not None:
        return fields.get(rule[0]) in rule[1]
    return event in SIGN_IN_ALARMS and journal in SIGN_IN_JOURNALS


def utcnow_ms() -> str:
    """UTC with milliseconds, as every other logs file in this project."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def sanitise(fields: dict[str, Any]) -> dict[str, Any]:
    """Drop any field named after a secret, and say that one was dropped.

    Silently discarding would hide a call site that needs fixing; the
    `redacted` list names the keys without their values.
    """
    clean = {k: v for k, v in fields.items() if k not in _SECRET_KEYS}
    if len(clean) != len(fields):
        clean["redacted"] = sorted(set(fields) - set(clean))
    return clean




RollRule = Callable[[Path, int], "Path | None"]
"""Given the file being written and its size now, the file to go on in, or
`None` to stay. Called in the executor, before a batch is written."""


class _OpenFile:
    """The writer's file handle, kept apart from the writer so that a writer
    nobody closed still lets its handle go when it is collected
    (`weakref.finalize` must not hold the writer itself)."""

    __slots__ = ("fh", "ident")

    def __init__(self) -> None:
        self.fh: Any = None
        self.ident: tuple[int, int] | None = None

    def close(self) -> None:
        """Let the handle go. Never raises: after a failed write the handle
        still holds the batch and its close writes it again, failing the same
        way (a full disk); the descriptor is released all the same."""
        fh, self.fh, self.ident = self.fh, None, None
        if fh is not None:
            try:
                fh.close()
            except OSError:
                pass


class JsonlWriter:
    """One JSONL file: lines buffered on the loop, written off it.

    **The file is opened once, in the executor, at the first flush, and kept
    open** (append mode) until `async_close`. Every batch is flushed to the
    file as it is written, so a reader -- a watcher, a test -- sees each line
    as soon as the batch lands.

    That is what makes the last batch at a Core stop cheap. Home Assistant
    closes its executor in the last stage of stopping, so the final flush runs
    on the loop; with the handle already open it is one write to it, with no
    `open`, `mkdir` or `stat` on the loop, which Home Assistant's blocking-call
    detector reported at every stop while this reopened the file per batch.
    **One case still opens on the loop:** a file whose very first write falls
    at shutdown has no handle yet, and there is no executor left to open one.

    Each executor flush also checks the file is still the one held: deleted
    or replaced, it is opened again under the same name, as the per-batch
    open used to do. `roll` decides when to go on in a new file.

    A disabled writer is a working no-op, never `None`.
    """

    def __init__(self, hass: HomeAssistant, path: Path, *,
                 roll: RollRule | None = None, enabled: bool = True,
                 on_error: Callable[[], None] | None = None) -> None:
        self.hass = hass
        self.enabled = enabled
        self.on_error = on_error
        """Called on the loop when a failed write turns the writer off."""
        self.path = path
        self.roll = roll
        self._buf: deque[str] = deque(maxlen=MAX_BUFFER)
        self._flush_scheduled = False
        self._timer: Any = None
        self._closed = False
        self._released = False
        self.written = 0
        self.dropped = 0
        self._file = _OpenFile()
        self._lock = threading.Lock()
        self._in_flight = 0
        self._idle: asyncio.Event | None = None
        self._finalizer = weakref.finalize(self, self._file.close)

    @property
    def closed(self) -> bool:
        """`async_close` has run: nothing more is taken."""
        return self._closed

    @property
    def is_open(self) -> bool:
        """Whether a file handle is held right now."""
        return self._file.fh is not None

    @callback
    def append(self, line: str) -> None:
        """Queue one line (no newline). Safe from any thread the loop owns."""
        if not self.enabled or self._closed:
            return
        if len(self._buf) == MAX_BUFFER:
            self.dropped += 1
        self._buf.append(line)
        self._schedule_flush()

    @callback
    def _schedule_flush(self) -> None:
        if self._flush_scheduled:
            return
        self._flush_scheduled = True
        self._timer = self.hass.loop.call_later(FLUSH_DELAY_S, self._fire_flush)

    @callback
    def _fire_flush(self) -> None:
        self._flush_scheduled = False
        self.hass.async_create_background_task(
            self.async_flush(), f"lockly_gattspeed logs flush {self.path.name}",
            eager_start=False,
        )

    async def async_flush(self, *, executor: bool = False) -> None:
        """Write what is buffered. Never raises, and never loses the batch at
        a Home Assistant shutdown.

        `executor=True` sends the batch to the executor even while Home
        Assistant is stopping: the hub's flush at the stop event, when the
        executor is still open (`LogHub`). A refused job still falls back to
        the loop.

        Normally the write goes to an executor job so the loop is not blocked.
        Home Assistant closes its executor in the last stage of stopping, and
        a flush that reaches it after that (the two-second timer firing late,
        or a final flush from an unload) gets `RuntimeError: cannot schedule
        new futures after shutdown`: the batch had already been taken out of
        the buffer, so it was lost, with a traceback in the Core log
        (2026-10-05 7:31 PM PDT). So once Home Assistant is stopping, or the
        executor refuses the job, the batch is written on the loop, to the
        handle already open (`_write_at_stop`).
        """
        if not self._buf:
            return
        if not self.enabled:
            # Turned off by a failed write while this batch was queued: a
            # writer that is off writes nothing more.
            self._buf.clear()
            return
        batch = "\n".join(self._buf) + "\n"
        self._buf.clear()
        try:
            if not executor and getattr(self.hass, "is_stopping", False):
                self._write_at_stop(batch)
                return
            try:
                await self._in_executor(self._write, batch)
            except RuntimeError as err:
                # Only the executor refusing the job (closed at shutdown) is
                # retried on the loop. Any other RuntimeError came from inside
                # the write itself, and writing again would double the batch.
                if "shutdown" not in str(err).lower():
                    _LOGGER.warning("could not write %s: %s", self.path, err)
                    return
                self._write_at_stop(batch)
        except OSError as err:
            # Never let a full disk or a read-only mount take the lock with
            # it. The integration's job is the door, not the logs file.
            _LOGGER.warning("could not write %s: %s", self.path, err)
            self.enabled = False
            if self.on_error is not None:
                try:
                    self.on_error()
                except Exception:  # noqa: BLE001 - the logs never break the lock
                    _LOGGER.debug("on_error failed for %s", self.path, exc_info=True)
        except ValueError as err:
            # A text the handle could not take (an encoding error, a handle
            # closed under it). This batch is lost, said in the Core log; the
            # writer stays on for the next one.
            _LOGGER.warning("could not write %s: %s", self.path, err)

    async def async_open(self) -> None:
        """Open the file now, in the executor, rather than at the first flush.

        For a writer whose first record may fall at a Core stop, when no
        executor is left and the first open would run on the loop. Never
        raises: an `OSError` turns the writer off, as a failed flush does.
        """
        if not self.enabled or self._closed:
            return
        try:
            await self._in_executor(self._open_now)
        except OSError as err:
            _LOGGER.warning("could not open %s: %s", self.path, err)
            self.enabled = False
        except RuntimeError:
            pass  # the executor is closed (a stop): the first write opens it

    async def _in_executor(self, fn: Callable[..., Any], *args: Any) -> Any:
        """An executor job of this writer's, counted, so `async_close` can
        wait for it on the loop rather than take the thread lock behind it."""
        self._in_flight += 1
        try:
            return await self.hass.async_add_executor_job(fn, *args)
        finally:
            self._in_flight -= 1
            if not self._in_flight and self._idle is not None:
                self._idle.set()

    def _open_now(self) -> None:
        """Executor: hold the handle, unless the writer closed meanwhile."""
        with self._lock:
            if not self._released:
                self._release_on_error(self._open_current)

    def _write(self, batch: str) -> None:
        """Executor: make sure the right file is open, then append."""
        with self._lock:
            self._release_on_error(self._open_current)
            self._release_on_error(self._append, batch)
            if self._released:  # a flush still running when the writer closed
                self._file.close()

    def _release_on_error(self, fn: Callable[..., Any], *args: Any) -> None:
        """Run `fn`; on an `OSError` let the handle go before raising it. The
        writer is turned off by its caller, and an off writer must not keep a
        descriptor until its unload."""
        try:
            fn(*args)
        except OSError:
            self._file.close()
            raise

    def _write_at_stop(self, batch: str) -> None:
        """On the loop, at a Core stop: append to the handle already open.

        No `stat`, no roll and no reopen here -- they are blocking calls, and
        a stale or oversized file is the next start's business. Only a file
        never written before has no handle; that one is opened here, on the
        loop, because nothing else is left to open it.
        """
        with self._lock:
            if self._file.fh is None:
                self._release_on_error(self._open_current)
            self._release_on_error(self._append, batch)
            if self._released:
                self._file.close()

    def _open_current(self) -> None:
        """Blocking. Hold an open handle on the file this batch belongs in."""
        file = self._file
        try:
            st = os.stat(self.path)
        except FileNotFoundError:
            st = None
        if file.fh is not None and (st is None or (st.st_dev, st.st_ino) != file.ident):
            file.close()  # deleted or replaced: start it again under its name
        if st is not None and self.roll is not None:
            if (new := self.roll(self.path, st.st_size)) is not None:
                file.close()
                self.path = new
        if file.fh is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # A lone surrogate (a `\ud800` escape decoded by `json.loads`)
            # has no UTF-8 form: it is written escaped, as `json.dumps` would
            # have written it, so a line written as it is (the Report Log's
            # `ensure_ascii=False`) cannot fail the batch. ASCII lines, every
            # developer file's, are unchanged.
            file.fh = self.path.open("a", encoding="utf-8", errors="backslashreplace")
            opened = os.fstat(file.fh.fileno())
            file.ident = (opened.st_dev, opened.st_ino)

    def _append(self, batch: str) -> None:
        self._file.fh.write(batch)
        self._file.fh.flush()
        self.written += batch.count("\n")

    async def async_close(self) -> None:
        """Flush everything, then let the file handle go."""
        if self._closed:
            return
        # Nothing may be scheduled after the last write: drop the pending
        # timer. Its flush would only find an empty buffer, or a closed
        # executor.
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        self._flush_scheduled = True  # no new timer from here on
        # A line queued while the executor is writing the batch lands in the
        # buffer with no timer to flush it any more, so flush until nothing is
        # left before the file is called closed (review 2026-10-06).
        #
        # A job already in the executor (the timer's flush, an open) holds
        # the thread lock while it writes: wait for it here, on the loop, so
        # the lock taken below is never contended and the loop never blocks
        # behind a write. No await comes between the
        # last check and `_closed`, so no record can land in between.
        while self._buf or self._in_flight:
            if self._in_flight:
                if self._idle is None or self._idle.is_set():
                    self._idle = asyncio.Event()
                await self._idle.wait()
                continue
            await self.async_flush()
            if not self.enabled:
                self._buf.clear()
        self._closed = True
        with self._lock:
            self._released = True
            self._finalizer()


# ── The central logger ──────────────────────────────────────────────────────
#
# Every record the integration writes goes through one place (owner,
# 2026-10-07): a `Logs` front stamps it and refuses its secrets, and the
# `LogHub` hands it to every sink: the developer logs files (the development
# overlay's sink, on a development install only), and one person's Report Log
# per lock (`report_sink.ReportSink`).

_DOMAIN = "lockly_gattspeed"
"""The integration's domain, repeated here: `logs.py` has no module-level relative
imports. The development overlay's sink reads it from here."""

HUB_KEY = f"{_DOMAIN}.logs"
"""Where the one `LogHub` per Home Assistant lives in `hass.data`."""

EVENT_HOMEASSISTANT_STOP = "homeassistant_stop"
EVENT_HOMEASSISTANT_FINAL_WRITE = "homeassistant_final_write"
"""Home Assistant's stop and final-write events, by value: `homeassistant.const`
is not imported here, because `logs.py` loads behind a two-symbol stub in one
test. The executor is still open at both; it is closed only after them."""

_UNDISCOVERED = object()
"""A hub that has not looked for the development overlay yet. Distinct from
`None`, the kept answer "there is none"."""

OVERLAY_HOOK = "async_logs"
"""The development overlay's optional logs hook, by name.

`async_logs(hass, hub)`, awaited by `async_logs_ready`, gives the hub its
developer sink (or sets the one it has from the marker as it reads now). An
overlay without it, or no overlay, leaves the fronts with no developer
writer."""


def _discover_overlay() -> ModuleType | None:
    """Blocking (an import): the development overlay, or `None`.

    Runs in the executor, once per hub (`LogHub._async_overlay`): the first
    `overlay.dev()` imports the package. `dev` is looked up here, at the call,
    never bound at import, and `logs.py` loaded by path, with no package, has
    no `overlay` to import: that is "no overlay", not an error."""
    try:
        from .overlay import dev  # noqa: PLC0415 -- optional, found at call time
    except ImportError:
        return None
    return dev()

class LogHub:
    """One per Home Assistant (`hass.data[HUB_KEY]`): every front's records
    reach every sink through `note`, each sink inside its own `try`, so a sink
    can never break the integration -- the integration's job is the door.

    Built by `async_logs_ready`, which has it flush every writer at Home
    Assistant's stop and final-write events, while the executor is still open,
    and lets the development overlay, when there is one, give it the developer
    sink.
    """

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.sinks: list[Any] = []
        self.dev: Any = None
        """The developer sink, closed after every other sink (`async_close_front`).
        Set by the development overlay's `async_logs` hook; `None` without one.
        Typed loosely: its class is the overlay's, never imported here."""
        self.sink_failures = 0
        self._warned: set[int] = set()
        self._fronts: weakref.WeakSet[Logs] = weakref.WeakSet()
        self._stop_listening = False
        self._overlay: Any = _UNDISCOVERED
        """This hub's answer to "is there a development overlay": the package,
        `None`, or not looked for yet. Kept apart from `dev`, the sink."""
        self._overlay_task: asyncio.Task[Any] | None = None
        self._overlay_warned = False
        """One line per hub for the overlay's logs hooks, apart from
        `sink_failures` and `_warned`, which count sinks."""

    def add_sink(self, sink: Any) -> None:
        """A new sink, given every front already open."""
        self.sinks.append(sink)
        for front in list(self._fronts):
            if not front.closed:
                self._guard(sink, "attach", sink.attach, front)

    def remove_sink(self, sink: Any) -> None:
        """A sink leaves (a lock's Report Log at its unload); absent is fine."""
        if sink in self.sinks:
            self.sinks.remove(sink)

    def attach(self, front: Logs) -> None:
        self._fronts.add(front)
        for sink in list(self.sinks):
            self._guard(sink, "attach", sink.attach, front)

    @callback
    def note(self, front: Logs, event: str, t: str, fields: dict[str, Any]) -> None:
        """One record, already sanitised and stamped, to every sink."""
        for sink in list(self.sinks):
            self._guard(sink, "note", sink.note, front, event, t, fields)

    async def async_flush(self, front: Logs | None = None, *,
                          executor: bool = False) -> None:
        """Flush one front's writers, or every writer."""
        for sink in list(self.sinks):
            try:
                await sink.async_flush(front, executor=executor)
            except Exception as err:  # noqa: BLE001 - a sink never breaks us
                self._failed(sink, "flush", err)

    async def async_close_front(self, front: Logs) -> None:
        """Close one front in every sink, **the developer sink last**.

        The other sinks' closes may wait on the executor (the Report Log
        flushes), and the front still takes records meanwhile. The developer
        writer, once sealed, takes none, so it must seal after every other
        wait, with no await between its seal and the front's."""
        sinks = [s for s in self.sinks if s is not self.dev]
        if self.dev is not None and self.dev in self.sinks:
            sinks.append(self.dev)
        for sink in sinks:
            try:
                await sink.async_close_front(front)
            except Exception as err:  # noqa: BLE001
                self._failed(sink, "close", err)

    def _guard(self, sink: Any, where: str, fn: Callable[..., Any], *args: Any) -> None:
        try:
            fn(*args)
        except Exception as err:  # noqa: BLE001 - a sink never breaks us
            self._failed(sink, where, err)

    def _failed(self, sink: Any, where: str, err: Exception) -> None:
        """Counted every time, said once per sink: a sink failing on every
        record must not fill Home Assistant's log."""
        self.sink_failures += 1
        if id(sink) not in self._warned:
            self._warned.add(id(sink))
            _LOGGER.warning("logs sink %s failed in %s: %s: %s",
                            type(sink).__name__, where, type(err).__name__, err)

    async def _async_overlay(self) -> ModuleType | None:
        """The development overlay, looked for once per hub, off the loop.

        The first call starts one executor job (`_discover_overlay`) in a task
        of the hub's own; a call made while it runs waits for that same task,
        and every later one has the kept answer with no executor job. The task
        is shielded: a caller cancelled while waiting is cancelled alone, and
        the answer is still kept. A job that failed (an executor refusing it)
        or a task that was cancelled keeps nothing, and the next call looks
        again."""
        if self._overlay is not _UNDISCOVERED:
            return self._overlay
        task = self._overlay_task
        if task is None or task.done():
            task = self._overlay_task = asyncio.Task(
                self._async_discover(), loop=asyncio.get_running_loop(),
                name="lockly_gattspeed logs overlay", eager_start=True)
        return await asyncio.shield(task)

    async def _async_discover(self) -> ModuleType | None:
        try:
            module = await self.hass.async_add_executor_job(_discover_overlay)
        except Exception as err:  # noqa: BLE001 - the overlay never fails a setup
            self._overlay_failed(err)
            return None
        self._overlay = module
        return module

    def _overlay_failed(self, err: Exception) -> None:
        """The development overlay's logs hook could not be used. Said once
        per hub, in one fixed line naming the exception's class at most: never
        its message, a traceback, a path or the marker's lines."""
        if self._overlay_warned:
            return
        self._overlay_warned = True
        _LOGGER.warning("Development logs not attached: %s", type(err).__name__)

    @callback
    def listen_for_stop(self) -> None:
        """Flush every writer at the stop and the final-write events, through
        the executor, which Home Assistant closes only after both. Once."""
        if self._stop_listening:
            return
        self._stop_listening = True

        @callback
        def _at_stop(_event: Any) -> None:
            self.hass.async_create_task(
                self.async_flush(executor=True), "lockly_gattspeed logs flush at stop")

        try:
            for event_type in (EVENT_HOMEASSISTANT_STOP, EVENT_HOMEASSISTANT_FINAL_WRITE):
                self.hass.bus.async_listen(event_type, _at_stop)
        except Exception as err:  # noqa: BLE001 - logs never fail a setup
            _LOGGER.warning("logs: could not listen for the stop: %s", err)


def logs_hub(hass: HomeAssistant) -> LogHub:
    """This Home Assistant's hub, made now if there is none yet. A hub made
    here, before `async_logs_ready`, has no sink: its fronts write nothing.
    A `hass` with no `data` (a bare test stand-in) gets a hub of its own."""
    data = getattr(hass, "data", None)
    if not isinstance(data, dict):
        return LogHub(hass)
    hub = data.get(HUB_KEY)
    if hub is None:
        hub = data[HUB_KEY] = LogHub(hass)
    return hub


async def async_logs_ready(hass: HomeAssistant) -> LogHub:
    """This Home Assistant's hub, ready for fronts: called before a front is
    made, by every setup that makes one.

    1. The hub flushes every writer at the stop and final-write events (once).
       That comes first, so a Report Log is flushed whatever follows.
    2. The development overlay is looked for, once per hub, in the executor
       (`LogHub._async_overlay`).
    3. If it has an `async_logs` hook, it is awaited: it reads the install
       marker off the loop and gives the hub its developer sink, or sets the
       one it has from the marker as it reads now (every ready call reads it
       again; files already open keep their place).

    No overlay, or one without the hook: the hub as it is, silently. A hook
    that raises an ordinary exception, or is not an awaitable function: the
    hub as it is, and one line per hub (`_overlay_failed`). A cancellation, or
    any other `BaseException`, is not caught.
    """
    hub = logs_hub(hass)
    hub.listen_for_stop()
    module = await hub._async_overlay()
    if module is None:
        return hub
    try:
        hook = getattr(module, OVERLAY_HOOK, None)
        if hook is not None:
            await hook(hass, hub)
    except Exception as err:  # noqa: BLE001 - the overlay never fails a setup
        hub._overlay_failed(err)
    return hub


class Logs:
    """A front on the central logger: one journal of one lock (or of the
    Paddock, a Sidecar, a flow).

    `Logs(hass, kind=..., journal=..., address=...)` joins this Home
    Assistant's hub (`async_logs_ready` first). `kind` is the developer
    file's name stem, as before; `journal` is the family (`link`, `logbook`,
    `rawlog`, `hktrigger`, `homekit`, `config-flow`, `cloud-enrolment`,
    `cloud-names`, `report`, `paddock`, `sidecar`, `phonefeed`); `address` is the lock's
    Bluetooth address for a lock's fronts and a flow's, `None` for the rest.

    `__call__` refuses secrets once (`sanitise`), stamps one `t` and hands
    the record to the hub. `enabled`, `path`, `_buf`, `written` and
    `dropped` read through to the front's developer writer, and are empty
    (`False`, `None`, nothing, 0, 0) when it has none.

    A disabled instance is a working no-op rather than `None`, so no call site
    has to test before logging.
    """

    def __init__(self, hass: HomeAssistant, *, kind: str = "",
                 journal: str | None = None, address: str | None = None) -> None:
        self.hass = hass
        self.kind = kind
        self.journal = journal
        self.address = address
        self.dev_writer: JsonlWriter | None = None
        self._closing = False  # `async_close` has begun: a second call returns
        self._closed = False   # it has finished: nothing more is taken
        self.hub = logs_hub(hass)
        self.hub.attach(self)

    @property
    def closed(self) -> bool:
        """`async_close` has begun, so no new sink attaches to this front.
        Records are still taken until its flush is done."""
        return self._closing or self._closed

    @property
    def enabled(self) -> bool:
        return self.dev_writer is not None and self.dev_writer.enabled

    @property
    def path(self) -> Path | None:
        return None if self.dev_writer is None else self.dev_writer.path

    @property
    def _buf(self) -> deque[str]:
        return deque() if self.dev_writer is None else self.dev_writer._buf

    @property
    def written(self) -> int:
        return 0 if self.dev_writer is None else self.dev_writer.written

    @property
    def dropped(self) -> int:
        return 0 if self.dev_writer is None else self.dev_writer.dropped

    @callback
    def __call__(self, event: str, **fields: Any) -> None:
        """Queue one record. Safe from any thread the loop owns."""
        if self._closed:
            return
        clean = sanitise(fields)
        if is_alarm(event, clean, self.journal):
            # An error says so in the record itself (owner, 2026-10-09, plan
            # § 12.4), here, once, so the developer files and a person's Report
            # Log both carry it and no call site names its own.
            clean = {"level": ALARM_LEVEL, **{k: v for k, v in clean.items() if k != "level"}}
        self.hub.note(self, event, utcnow_ms(), clean)

    async def async_flush(self) -> None:
        """Write what this front's sinks hold."""
        await self.hub.async_flush(self)

    async def async_close(self, **summary: Any) -> None:
        """Write a summary record, flush, and let the file go.

        Every long-running tool in this project ends with one; a logs file
        that just stops gives no way to tell a clean shutdown from a kill.
        """
        if self._closing or self._closed:
            return
        self._closing = True
        self(
            "closed",
            records_written=self.written + len(self._buf),
            records_dropped=self.dropped,
            **summary,
        )
        # Sealed only after the flush: the unload closes a lock's front while
        # its push listener and HomeKit trigger can still log through it, and
        # a record logged while the executor writes the last batch must still
        # reach the writer, which flushes until its buffer is empty (review
        # 2026-10-06 finding 5; R12-1, 2026-10-07).
        await self.hub.async_close_front(self)
        self._closed = True
