"""The connection object -- the one thing that owns the GATT link.

**There is no coordinator here, and that is the load-bearing decision.** Every
Home Assistant Bluetooth coordinator is advertisement-clocked, and a connected
peripheral largely stops advertising; the active-poll debouncer also has a 10 s
cooldown, well above this lock's keepalive budget. `yalexs_ble` is the only
core integration that holds a GATT link continuously with a keepalive and it
has no `coordinator.py` at all. This file is shaped like that one.

Five conventions come from three earlier tools in this project that each grew
their own version of this logic. They are not restated here as advice; they
are implemented below and each has a comment where it lands:

* subscribe once per connection, never per command
* the link owns the keepalive count; callers take a delta
* never log per keepalive -- a held link writes ~10,800 times a day at 8 s
* a long quiet gap must still leave a trace
* the bolt is confirmed by polling, never by sleeping

And one rule that outranks all of them: **a command that did not succeed may
be tried again; each command is judged by its risk** (owner, 2026-10-24: "if
it's not success then you can try"; Step RT, `plans/rt-build-20261026/`).
`_async_motor_once` (`link_motor.py`) sends **one frame per call** and has no
loop; what tries again is the caller, in its own module, and never an `except`
handler:

* a person's or an automation's **unlock** tries again inside the press, for
  the press's 60 s life, reading first after a frame that got no answer
  (`link_retry.py`);
* a person's or an automation's **lock** makes its first try inside the press
  and, if that does not succeed, hands over to the lock-retry spot, the Home
  Assistant auto-lock's rounds and back-off (`link_lockretry.py`);
* the Home Assistant auto-lock sends a new lock after its back-off while its
  spot stands (2026-10-08, `link_autolock.py`);
* Auto Unlock tries again inside its flow's window after an attempt that sent
  nothing or was refused, and after a read saying still locked when a frame
  got no answer (2026-10-13, `link_hold.py`: `_async_auto_unlock_attempt`,
  looped by `_async_auto_unlock_attempts`).

**A jam is not tried again, by anything** (owner, 2026-10-24: "Lock jammed no
retry"), and once the lock's refusals have opened the sign-in nothing is
sent until the person signs in.
Re-establishing a dropped link is not retrying a command, and waiting in the
command line is not either: only a command whose frame was never built waits
(`link_queue.py`).

`LocklyLink` is one class, assembled from this file and the `link_*.py` files beside it. Every
name other modules import from `.link` is still importable from here. The parts:

* `link_errors.py`     -- the exceptions, `READ_FAILURES`, `CONNECT_FAILURES`, the logger
* `link_wire.py`       -- the wire: one frame out, one reply in, and what the reply means
                          (`_notification`, `_exchange`, `_classify`; never writes a frame twice)
* `link_status.py`     -- the status read (0x1E): the read, the poll's switch, the daily read,
                          the daylight saving read, and an older lock's nonce (no motor command)
* `link_confirm.py`    -- the confirm: after an accepted command, the lock's log read for it, its
                          verdict, and the confirm fallback's reads (never sends a motor frame)
* `link_motor.py`      -- the motor: one lock or unlock frame per call, built, sent and its ack
                          read (`_async_motor`, `_async_motor_once`; never sends a frame twice)
* `link_attempt.py`    -- `LOCKING`, `UNLOCKING` and `MotorAttempt`: what one motor attempt did
* `link_apple_home.py` -- Apple Home's optimistic state from a burst, and the paired flag
* `link_burst.py`      -- the burst hold: let the link go at a burst, wait out Apple's turn (a silence, then a counter past x), connect back
* `link_relock.py`     -- the hardware auto-lock watch (observes only)
* `link_nosensor.py`   -- the no-sensor window: log reads after an unlock of ours, no contact (observes only)
* `link_door.py`       -- the door contact and the door-close read
* `link_autolock.py`   -- the Home Assistant auto-lock: spot 2 after the close, its rounds and back-off
* `link_autolock_reasons.py` -- the auto-lock ended by a burst, called back by its read, tried when heard
* `link_manager.py`    -- the connection manager: one owner, one timer (the idle window, keepalive, the finish rule)
* `link_hold.py`       -- Auto Unlock's flow: the connect press (work for 60 s), the unlock press, E5
* `link_lockback.py`   -- Auto Unlock's lock-back (E5): one lock handed to the auto-lock's spot
* `link_lockretry.py`  -- a person's or an automation's lock that did not succeed: the lock-retry
                          spot (the auto-lock's rounds, taken by the press)
* `link_retry.py`      -- a person's or an automation's press tries again: the unlock's attempts
                          inside the press, and the lock press's hand-over to the spot
* `link_jam.py`        -- a jam: `failure_0x01` or a door opened on a bolt held locked; the
                          check (0x1E, then the log) and the lock entity's Jammed
* `link_command_radio.py` -- the Radio sensor's line: one per lock or unlock command, written when
                          it ends (the motor's `finally`, the unlock press's loop, Auto Unlock's)
* `link_activity.py`   -- the lock's access log (0x94): when to read it, the records, who did what
* `link_radios.py`     -- what a route needs, who carried the link (attribution)
* `link_sidecar.py`    -- a GATTspeed Sidecar's turn in the radio line: one connect of the board's own bound
* `link_connect.py`    -- the connect: one run at a time, shared; a record per try; leaving a
                          try safely; the first write and the subscribe
* `link_radio_line.py` -- the radio line: who connects and when -- rounds on the lock's beat:
                          the door's Sidecar first, then the best three of Home Assistant's
                          radios at once, one quiet advert, the next round
* `link_queue.py`      -- the command line: two spots (a person's or an automation's command;
                          the auto-lock behind it), the priority and a 60 s life -- only
                          before a frame is built
* `link_push.py`       -- the Wi-Fi push: whether it is live, and our own command confirmed by
                          its push (sends nothing; the push's
                          own one read, as before)
* `link_console.py`    -- the live state console: the one place that writes a change's
                          automation event and Logbook row, whichever source brought it
                          first, and hands it to everyone who listens (sends nothing)
* `link_heartbeat.py`  -- the lock's heartbeat (`lock_heartbeat.py`): made, started before the
                          first connect, stopped (hears what the radios receive)
* `link_advert.py`     -- an older lock's advert record: the next record taken live (a lock only
                          an optimistic mark), byte 1 shows the bolt (rework #53), any other
                          asks for one log read (sends nothing)
* `link_push_switches.py` -- the notification switches (`0xA3`): the check at setup, daily and on
                          request, and the one set the repair notice's "Turn them on for me" sends
* `link_fcm.py`        -- the Cloud Notifications push: paired with its Wi-Fi push for the
                          person's name (rework #49), and the missed-notification count: three
                          Wi-Fi pushes in a row with no partner raise the repair notice (rework #66)
* `link_ours.py`       -- our own commands' records: an accepted ack's record matched and credited
                          (who pressed, the command id), and the commands still waiting saved
                          through a restart with the console's two times (sends nothing)

This file keeps what the parts share and what touches the radio and the bolt: `__init__` (the state
every part shares -- each part makes its own state in its `_init_<name>()`, which `__init__` calls),
start and stop, the disconnect (`_disconnected`), the bolt's position (`_set_bolt`) and the Logbook
row, and the lock and unlock that start a press (`async_lock`, `async_unlock`). The motor command
(`_async_motor`, `_async_motor_once`) is in `link_motor.py`, the wire in `link_wire.py`, the status
read in `link_status.py` and the confirm in `link_confirm.py`; the connect is `link_connect.py`'s
and the keepalive `link_manager.py`'s.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace as dataclass_replace
from typing import Any
from datetime import datetime, timezone

from bleak_retry_connector import (  # noqa: F401 -- establish_connection re-exported for tests
    BLEAK_RETRY_EXCEPTIONS,
    BleakClientWithServiceCache,
    establish_connection,
)

from homeassistant.components import bluetooth
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback

from .activity import (
    ActivityCursor,
    ActivityRecord,
)
from .const import (  # noqa: F401 -- CONFIRM_READ_TRIES, JAM_OPEN_TYPES: read by tests as link_module.X; REPLY_TIMEOUT_S: also by teeth mode
    CONFIRM_READ_TRIES,
    JAM_OPEN_TYPES,
    REPLY_TIMEOUT_S,
)
from .our_records import JamFound, PendingCommand
from .link_errors import (  # noqa: F401 -- re-exported for the family's importers and tests
    READ_FAILURES,
    _LOGGER,
    CommandExpired,
    CommandRejected,
    CommandReplaced,
    CredentialError,
    LinkDroppedInFlight,
    LockJammed,
    LocklyError,
    NotConnected,
    NotSent,
    PasswordRefused,
    ReplyMismatch,
    SpotLeft,
    StaleNonceRefused,
    TransportRefused,
    UnsupportedModel,
)
from .link_attempt import LOCKING, UNLOCKING, MotorAttempt  # noqa: F401 -- re-exported for the family's importers and tests
from .link_apple_home import AppleHomeMixin
from .link_relock import RelockWatchMixin
from .link_nosensor import NoSensorMixin
from .link_door import DoorMixin
from .link_autolock import AutolockMixin
from .link_autolock_reasons import AutolockReasonsMixin
from .link_hold import HoldMixin
from .link_manager import NO_TAIL, ManagerMixin
from .link_lockback import LockBackMixin
from .link_push import PushMixin
from .link_console import ConsoleMixin
from .link_heartbeat import HeartbeatMixin
from .link_advert import AdvertMixin
from .link_activity import ActivityMixin
from .link_radios import RadiosMixin
from .link_sidecar import SidecarLinkMixin
from .link_connect import ConnectMixin, ConnectRun, TryRecord  # noqa: F401 -- re-exported for the family's importers and tests
from .link_radio_line import RadioLineMixin
from .link_queue import QueueMixin, QueuedCommand  # noqa: F401 -- re-exported for the family's importers and tests
from .link_retry import RetryMixin
from .link_jam import JamMixin
from .link_command_radio import CommandRadioMixin
from .link_push_switches import PushSwitchesMixin
from .link_fcm import FcmMixin
from .link_wire import WireMixin
from .link_status import StatusMixin
from .link_confirm import ConfirmMixin
from .link_ours import OursMixin
from .link_motor import MotorMixin
from .link_burst import BurstHoldMixin
from .logbook_eligibility import LogbookEligibility
from .logs import Logs
from .radio_record import RadioRecord
from .routing import Route  # noqa: F401 -- read by tests as link_module.Route
from .proto import (  # noqa: F401 -- capabilities_for, frames, parse_status: read by tests as link_module.X
    Capabilities,
    Creds,
    Status,
    capabilities_for,
    frames,
    parse_status,
)


def _no_log(*_args: Any, **_fields: Any) -> None:
    """The logbook logs writer before setup hands one over."""


class LocklyLink(
    AppleHomeMixin, RelockWatchMixin, DoorMixin, AutolockMixin, AutolockReasonsMixin, LockBackMixin,
    ManagerMixin, BurstHoldMixin, HoldMixin, ActivityMixin, RadiosMixin, SidecarLinkMixin, ConnectMixin,
    RadioLineMixin, QueueMixin, NoSensorMixin, PushMixin, ConsoleMixin, HeartbeatMixin, RetryMixin,
    JamMixin,
    CommandRadioMixin, AdvertMixin, PushSwitchesMixin, FcmMixin,
    WireMixin,
    StatusMixin,
    ConfirmMixin,
    OursMixin,
    MotorMixin,
):
    """One lock, one GATT link with one owner (the manager), one command in flight at a time."""

    def __init__(
        self,
        hass: HomeAssistant,
        address: str,
        name: str,
        creds: Creds,
        logs: Logs,
        radio_record: RadioRecord | None = None,
    ) -> None:
        self.hass = hass
        self.address = address
        self.name = name
        self.logs = logs
        self._creds = creds
        self.radio_record = radio_record if radio_record is not None else RadioRecord()
        """How fast each radio has connected to this lock (`radio_record.py`):
        written on every connect."""
        self._effective_command_at: float | None = None
        """Loop time of the last motor command that could have moved the bolt:
        one in flight, or one the lock accepted. The HomeKit trigger takes the
        next counter step as that command's own. A refused or unanswered
        command moved nothing, so it must not claim the step -- and must not
        hide an earlier command's claim either: it puts `_effective_before`
        back."""
        self._effective_before: float | None = None
        """What `_effective_command_at` held before the command in flight: put
        back when that command moved nothing."""

        self._selected: tuple[str | None, str | None] = (None, None)
        """The radio `_ble_device()` last handed over, as (source, name).

        Written on every call, and the try loop (`link_connect.py`) calls it
        once per try -- so after a connection succeeds this holds the path the
        *successful* try used, not the first one tried. (`establish_connection`
        does not re-enter it through `ble_device_callback`: bleak-retry-connector
        4.7.1 accepts that argument and never calls it.)
        """

        self._attributed = "unknown"
        """How `self.radio` was arrived at: allocated, routed, selected, or
        unknown."""

        self._init_radios()   # `link_radios.py`



        # Published state. Entities read these; nothing else writes them.
        self.caps: Capabilities | None = None
        self.status: Status | None = None
        self.rssi: int | None = None
        self.radio: str | None = None
        """Home Assistant's name for the adapter or proxy carrying the link.

        Set when a connection is established, and re-settled on each poll only
        for as long as the answer is still the weaker one -- a radio cannot
        hand a live GATT link to another radio, so once the holder has named
        itself there is nothing left to learn until the next connection.
        """
        self._init_command_radio()   # `link_command_radio.py`
        self.connected = False
        self.unconfirmed = False
        self.transition: str | None = None
        self.assumed_locked: bool | None = None
        """Set from the **commanded** direction on a successful ACK and held
        until a status read lands. An ACK says the command was accepted, never
        that the bolt arrived -- but the user pressed a button and deserves to
        see it move, so the optimism is bounded by the confirm window."""

        self.keepalives = 0
        """The link's own traffic count. Callers take a delta across whatever
        window they care about rather than keeping a private tally -- that is
        precisely how three code paths here ended up with three notions of
        this number."""
        self._status_this_connection = False
        """A status read has answered since the current connection came up. An
        older-command (`0x22`) lock's command and one-shot log read reuse that
        read's nonce, as the app does on a warm link (owner, 2026-10-07;
        the log read since 2026-11-20)."""
        self._init_wire()   # `link_wire.py`
        self._refused_at_connect: CredentialError | UnsupportedModel | None = None
        """The connect's own status read was refused on this connection (the
        codes, or a model we cannot run): the command waiting for it ends with
        that refusal instead of reading again (owner, 2026-10-18). Cleared at
        every new connection and when the command takes it."""
        self._keepalives_at_connect = 0
        """`keepalives` when the current connection came up, so a release can
        report what *this* connection wrote. On demand the cumulative count
        said 495 on every release for an hour, which is the number from the
        held session before the switch went off and not evidence of anything."""

        self._connected_at: float | None = None
        """Loop time the current link was published."""
        self._last_notify_at: float | None = None
        """Loop time of the last notification on this link (any), or None."""
        self._last_ack_at: float | None = None
        """Loop time of the last motor ack on this link, or None."""

        self._client: BleakClientWithServiceCache | None = None
        self._connect_run: ConnectRun | None = None
        """The connect in progress (`link_connect.py`): what a command waits on."""
        self._link_place: Any = None  # where the link up stood in its line (§ 12.3)
        self._lingering: dict[str, TryRecord] = {}
        """Proxy tries left running past their connect, by radio: that radio
        gets no second connect until its try ends (the 2026.9.1 rule)."""
        self._late_parked: tuple[TryRecord, Any, asyncio.TimerHandle] | None = None
        """A late link kept between two runs of a waiting command
        (`link_connect._park_late`)."""
        self._link_changed = asyncio.Event()
        """Set, and replaced, whenever a connect starts or ends, the link comes
        up or goes down, or a queued command is replaced: what the command
        queue waits on (`_link_changed_now`)."""
        self._command_connect_task: asyncio.Task | None = None
        """A connect a queued command started (`link_queue.py`), owned by the
        link so a replaced command leaving does not take it with it."""
        self._queued = None
        """Spot 1 of the command line (`link_queue.py`): a person's or an
        automation's command whose frame has not been built yet, or None."""
        self._autolock_waiting = None
        """Spot 2 of the command line: the Home Assistant auto-lock waiting
        behind spot 1, its frame not built yet, or None."""
        self._last_sent: tuple[int, bool, str | None, float] | None = None
        """The newest motor frame sent: (sequence number, lock, command id,
        loop time). With its confirm or confirm fallback still running it is
        "just sent", and the same command is skipped (`_just_sent`)."""
        self._connect_lock = asyncio.Lock()
        self._operation_lock = asyncio.Lock()
        self._loop = hass.loop

        self._buf = bytearray()
        self._reply = asyncio.Event()
        self._in_flight = False
        self.unsolicited = 0

        self._last_write = 0.0
        self._init_manager()   # `link_manager.py`
        self._cancel_poll: CALLBACK_TYPE | None = None
        self._door_contact: str | None = None
        self.eligibility = LogbookEligibility(self)
        """Whether this lock has a Logbook (`logbook_eligibility.py`)."""
        self._init_door()   # `link_door.py`
        self.door_open: bool | None = None
        """The contact's last known state; None = unknown/unavailable/no contact."""
        self._init_apple_home()   # `link_apple_home.py`
        self.optimistic_locked: bool | None = None
        """The bolt's position as the lock's Apple Home announcement implies
        it (owner, 2026-09-30, Step 2 of `plans/sidecar-hearing.md`): each
        burst flips the position held, chaining from one to the next. Kept
        apart from `status`, which only a read writes; cleared by any read
        of the bolt, whose word wins. The lock entity shows this when set;
        our auto-lock decides on it."""
        self._optimistic_at: float | None = None
        self._flips = 0
        """Flips announced so far: a read that began at `_flips` == n can
        settle only a flip numbered n or lower (review 2026-10-01 #1)."""
        self._read_began_at_flip: int | None = None
        """`_flips` when the log read whose page is being processed began."""
        self._bolt_read_utc: datetime | None = None
        """When the bolt's position was last read (a log page answered, a
        record, a push, a status): a burst heard before that, allowing for
        the notice's lag behind the bolt, announces a change the read
        already saw."""
        self._advert_lock_utc: datetime | None = None
        """When an advert lock record last set the bolt (Step C, AR-35):
        not a read; `bolt_unconfirmed` while no read is newer."""
        self._init_advert()   # `link_advert.py`
        self._init_heartbeat()   # `link_heartbeat.py`
        # ── Activity (Phase 11.3) ──
        self._cursor: ActivityCursor | None = None
        self._init_activity()   # `link_activity.py`
        self.activity: list[ActivityRecord] = []
        """The newest `ACTIVITY_KEEP` records, oldest first. A list, trimmed: the
        structural rule forbids queues in this module, and this is not one."""
        self.last_log_read: dict | None = None
        self._activity_listeners: list[Callable[[ActivityRecord], None]] = []
        self._log_read_pending = False
        self._log_read_trigger: str | None = None
        """The trigger of the log read pending now (`_log_read_pending`)."""
        self._log_read_deferred: str | None = None
        self._log_read_deferred_skipped: Callable[[], None] | None = None
        self._log_read_deferred_n: int | None = None
        """A log read asked for while a command was being confirmed; it runs
        when the confirm ends, so the two never share the link."""
        self._autolock_delay: float | None = None
        self._autolock_timer: asyncio.TimerHandle | None = None
        self._autolock_task: asyncio.Task | None = None
        self._autolock_spot = None
        """The auto-lock waiting in spot 2 (`link_autolock.AutolockSpot`)."""
        self._init_lockretry()   # `link_lockretry.py`
        self.jammed = False
        """The lock entity's Jammed (Step JAM, `link_jam.py`): the last lock did
        not lock the bolt. In memory only: the setup's `0x1E` reads the bolt."""
        self._jam_check: str | None = None
        """The running jam check's trigger (`ack`, `door`, `record`), or None."""
        self._jam_task: asyncio.Task | None = None
        self._init_jam()   # `link_jam.py`
        self._autolock_armed_utc: datetime | None = None
        """The close that armed the delay (unlocks since it cancel it)."""
        self._autolock_callback = None
        """A burst's call-back (`link_autolock_reasons.AutolockCallback`)."""
        self._autolock_flip_distrusted: int | None = None   # `_flips` of a flip whose read failed
        self._init_autolock()   # `link_autolock.py`
        self._init_hold()   # `link_hold.py`
        self._close_read_to_autolock = False
        """The close's read was left to our auto-lock's confirm (`link_door.py`)."""
        self._last_confirm_seq = 0
        """The command number the last confirm was started for."""
        self._unlock_waiting = False
        """An Auto Unlock is waiting for the radio: a Sidecar connect stops
        after its current attempt and lets Home Assistant's radios try."""
        self._unlock_sidecar: str | None = None
        """The door's Sidecar for an Auto Unlock's own connect."""
        self._last_door_event: tuple[float, datetime] | None = None
        """(loop time, UTC instant) of the last contact transition."""
        self._last_command_at: tuple[float, datetime] | None = None
        self._confirm_fallback_task: asyncio.Task | None = None
        """The log reads after a confirm that gave up (`_async_confirm_fallback`)."""
        self._confirm_fallback_seq: int | None = None
        """The command `_confirm_fallback_task` reads for."""
        self._relock_task: asyncio.Task | None = None
        self._init_relock()   # `link_relock.py`
        self._relock_armed_record: int | None = None
        """The log number of the last unlock record of ours the watch was
        armed for (`_set_bolt`): once per matched record, never the ack number."""
        self._init_push()   # `link_push.py`
        self._push_ack_seq: int | None = None
        """The command whose frame left and whose motor exchange has not
        ended: a push now is kept for its ack (`link_push`)."""
        self._settled_seq: set[int] = set()
        """Commands confirmed by their push: the log confirm and the fallback
        write nothing again for them (the last `ACK_TIMES_KEEP`)."""
        self._init_console()   # `link_console.py`
        self._bolt_push_utc: datetime | None = None
        """When the last push that moved a known bolt arrived, on Home
        Assistant's clock (`link_console.apply_push`, rework #62): a page
        asked for before it is stale, and a record of it fires no second
        event."""
        self._page_asked_utc: datetime | None = None
        """When the last answered page was asked for (`link_console._take_records`;
        never the advert's record). The window's end asks one `0x94` when a
        push moved the bolt after it (`window_end`)."""
        self.dispatch: Any = None
        """The lock's `dispatch.Dispatch`, set at setup straight after the
        link is made: it fires the automation event and notifies the phones
        (`link_console._hand_change`). Nothing here reads, sends or schedules
        anything on the lock."""
        self._fcm_changes: list[dict[str, Any]] = []
        """The Wi-Fi pushes that moved the bolt and carried Lockly's stamp,
        newest last (`link_console.apply_push`, rework #49): each `{locked,
        stamp_ms, arrived, fcm, key}`. `fcm` is None, or the paired Cloud
        Notifications push's `(slot, name)` (`(None, None)` for one that named
        nobody); `key` the key of the change handed to Dispatch for it
        (`push:<n>`), or None. One older than `FCM_PARTNER_S` whose event
        Dispatch does not hold is dropped; at most 8 such are kept; one
        whose event is held for its name is never dropped."""
        self._init_fcm()   # `link_fcm.py`
        self._fcm_early: list[dict[str, Any]] = []
        """Cloud Notifications pushes that found no Wi-Fi push yet
        (`link_fcm.apply_fcm`, rework #49): each `{locked, stamp_ms,
        arrived, person, timer, read_timer}`, `person` its `(slot, name)`,
        `timer` the `FCM_PARTNER_S` handle that lets it go and `read_timer`
        the read after push's handle (`name_read_after_s`) that may ask the
        name read (`link_fcm._fcm_read_for_name`); taken out when matched."""
        self._publisher_attached = False
        """Setup has attached the entry's publisher
        (`link_console.attach_publisher`): from then the 6-minute read may
        run."""
        self._init_nosensor()   # `link_nosensor.py`
        self._status_refresh_timer: asyncio.TimerHandle | None = None
        """The daily status read's timer (`STATUS_REFRESH_S`), our-command locks only."""
        self._status_refresh_task: asyncio.Task | None = None
        self._last_status_at: float | None = None
        """Loop time of the last successful status read, for `since_last_status_s`."""
        self._cancel_dst: CALLBACK_TYPE | None = None
        """The daylight saving timer (rework #65): a `0x1E` when Home
        Assistant's UTC offset changes. In memory only."""
        self._init_status()   # `link_status.py`
        self._init_push_switches()   # `link_push_switches.py`
        self.push_notice_wrong: list[str] = []
        """The settings the notice says are wrong, each with its state ("Lock
        Activity is off", "Power Saver is on"; `push_notice.py`), for its fix
        flow's page; empty while there is no notice."""
        self.push_notice_fix: str = ""
        """What the notice's fix turns on and off ("Turns on Lock Activity and
        turns off Power Saver."), the second line of its first menu row."""
        self._cancel_advert: CALLBACK_TYPE | None = None
        self._cancel_unavailable: CALLBACK_TYPE | None = None
        self._cancel_radio_watch: CALLBACK_TYPE | None = None

        self._listeners: list[Callable[[], None]] = []
        self._stopping = False
        # The manager's: work running now, by name (`link_manager.py`).
        self._work: dict[str, int] = {}
        # Work by the policy ended while other work ran: the finish owes a
        # window whatever the last work's own tail (Step K review R P3-1).
        self._window_owed = False
        self._last_run: Any = None
        """What is kept of the connect run that ended last
        (`link_connect.RunEnded`, written by `_end_run`): the connect press's
        failure record reads its rounds and radios."""
        self._autolock_release_on = False
        """The development overlay's *Release after the auto-lock read*
        switch (`link_manager.set_autolock_release_dev`, plan B DO-1); off in
        every install."""
        self._release_after_read = False
        """An auto-lock round's release left for its push read: the next
        `push` read that succeeds ends `no_tail` (`link_activity`). Ended by
        any other work starting, a drop, the read given up, the window
        running out."""
        self._init_burst_hold()   # the burst hold's state (`link_burst.py`)
        self._init_radio_line()   # `link_radio_line.py`
        self._motor_pending = 0
        """Commands between their entry and their end. The manager never
        lets go under one: see `_async_motor`."""
        self._init_queue()   # `link_queue.py`
        self._press_holds = 0
        """Unlock loops holding Unlocking… (`link_queue._press_hold_begin`)."""
        self._confirm_task: asyncio.Task | None = None
        self._init_confirm()   # `link_confirm.py`
        self._command_seq = 0
        self._confirmed_seq = -1
        """The newest command sequence already confirmed. `_recently_commanded`
        reads it so a confirmed command stops shadowing the door's own reads."""
        self._log_retry_timer: asyncio.TimerHandle | None = None
        self._log_retry_trigger: str | None = None
        """The one delayed retry of a failed access-log read, if armed."""
        self._ack_event: tuple[int, int] | None = None
        """(command sequence, the motor ack's `event_id`) -- the record number
        the ack carried. A hint only: on a lock whose counters a factory reset
        has split it is not the record's own number (`our_records`)."""
        self._our_pending: list[PendingCommand] = []
        """Our accepted commands not yet matched to the record they made,
        oldest first (`our_records.PendingCommand`); `_match_our_records`
        credits them as reads bring records in. In memory only: a record first
        read after a restart is credited to nobody."""
        self._our_matched: dict[int, int] = {}
        """command sequence -> the log number of the record matched to it."""
        self._our_jammed: dict[int, JamFound] = {}
        """command sequence -> a jam record found for it by time (rule 4,
        N1-21). Never a credit: no `ours`, no Logbook row."""
        self._ack_times: dict[int, datetime] = {}
        """log record number -> when its command's motor ack arrived, for our
        own commands, filled at the match. The Logbook line for that record is
        stamped here, not at the lock's clock (owner, 2026-09-23): see
        `ack_time_for`."""
        self._init_ours()   # `link_ours.py`
        # ── The logbook logs file (owner, 2026-09-26) ──
        self.logbook: Callable[..., None] = _no_log
        """Who asked for each command, and every Logbook row, with the
        command's id: `logbook-*.jsonl`. Set by setup; a no-op otherwise."""
        self.raw_log: Callable[..., None] = _no_log
        """Every `0x94` / `0x04` / `0x78` reply body, whole, one file a month:
        `rawlog-*-<YYYYmm>.jsonl`. Development installs only. Set by setup;
        a no-op otherwise."""
        self.origins = None
        """`command_log.CommandOrigins`, set by setup, read by the lock entity."""
        self._command_by_seq: dict[int, str] = {}
        """command sequence -> its `command_id`, for the confirm's verdict."""
        self._last_page_types: dict[int, int] = {}
        """`event_id -> open_type` from the newest `0x94` page read."""
        self._reauth_cb: Callable[[], None] | None = None
        self._credential_cb: Callable[[str], None] | None = None

    # ── Subscription ───────────────────────────────────────────────────────

    @callback
    def register_callback(self, listener: Callable[[], None]) -> CALLBACK_TYPE:
        """Entity-level subscription. There is no coordinator to do this."""
        self._listeners.append(listener)

        @callback
        def _unregister() -> None:
            self._listeners.remove(listener)

        return _unregister

    def set_reauth_callback(self, cb: Callable[[], None]) -> None:
        self._reauth_cb = cb

    def set_credential_callback(self, cb: Callable[[str], None]) -> None:
        """`cb(action)` when a refusal leads to one (`credential_refusals`):
        a notice, a fetch of the codes, or the sign-in's words."""
        self._credential_cb = cb

    @callback
    def _fire(self) -> None:
        for listener in list(self._listeners):
            listener()

    # ── Lifecycle ──────────────────────────────────────────────────────────

    async def async_start(self) -> None:
        """Connect, learn the model, and read status -- as one
        piece of work, `setup`, on the setup connection; then the link is let
        go, with no idle window, Apple Home or not (owner, 2026-10-17: no
        keepalive after an integration or Home Assistant restart).

        Raises rather than degrading: a lock that cannot be reached at setup
        is `ConfigEntryNotReady`, not an entity that exists and does nothing.
        A setup that fails or is cancelled keeps its exception and ends its
        work with no finish rule: `async_stop` follows it (`__init__.py`,
        `config_flow.py`) and tears down. No move onto the chosen radio after
        the reads (K DECISIONS, call 2): the next work picks its radio
        through the radio line.
        """
        self._cancel_radio_watch = self._watch_radios()
        self._begin_work("setup")
        try:
            await self._async_connect(purpose="setup")
            await self.async_poll(trigger="setup")
            await self._async_check_push_switches("setup")
        except BaseException:
            self._drop_work("setup")
            raise

        self._cancel_advert = bluetooth.async_register_callback(
            self.hass,
            self._advertisement,
            {"address": self.address, "connectable": True},
            bluetooth.BluetoothScanningMode.PASSIVE,
        )
        self._cancel_unavailable = bluetooth.async_track_unavailable(
            self.hass, self._unavailable, self.address, connectable=True
        )
        self.logs("radios", radios=self.radio_roster())
        self._arm_poll()
        self._arm_dst(datetime.now(timezone.utc))
        await self._end_work("setup", tail=NO_TAIL)

    # ── The bolt's position, and the Logbook row ───────────────────────────

    def _logbook_write(self, event: str, **fields: Any) -> None:
        """One logbook logs record, which can never stop or alter a command:
        these calls sit in the motor path and its `finally`."""
        try:
            self.logbook(event, **fields)
        except Exception:  # noqa: BLE001 - a logs file must never stop the door
            _LOGGER.debug("logbook logs record %s not written", event, exc_info=True)

    @callback
    def _set_bolt(self, locked: bool, *, source: str, record: int | None = None) -> None:
        """The bolt's position, from a log record or the lock's own push.

        Only `locked` changes: every other field of the last status stands.
        With no status yet there is nothing to amend, and `assumed_locked` --
        which may only ever hold a commanded direction
        (`TestNoBoltPositionFromAnAck`) -- is left alone.

        **Every unlock arms the relock watch** (owner, 2026-09-23), whoever
        made it: our own command, a keypad or key found in the log, or the
        phone app arriving by push. It used to be armed for someone else's
        unlock only, so the lock's own auto-lock after *our* unlock went
        unread -- 13:19:54 PDT that day, shown 3 min 49 s late by push.
        Armed on the change to unlocked, so a push repeating a snapshot does
        not push the watch back -- **except for our own unlock, which arms it
        once per matched record whatever the bolt was already marked**
        (`record`: the log number of the record of ours that set it, with
        `source` `command`; it was the ack's number before Step N). Live
        2026-09-27 17:01 PDT: an arrival turned GATTspeed on half a second
        after an automation's unlock, the connect's own `0x1E` landed after
        the ack and marked the bolt unlocked first, the confirm found no
        change, and the hardware auto-lock at 17:03:32 went unshown until a
        push at 17:12:15.

        **An advert record (`source` `advert`, Step C, AR-35) is shown at
        once, not a read:** it never stamps `_bolt_read_utc`. A lock is an
        optimistic mark (`_advert_lock_utc`, `bolt_unconfirmed`) that does
        not end the auto-lock's spot (`_autolock_read`); an unlock clears
        the mark, arms the relock watch as any unlock does, and keeps a
        standing jam (`_jam_bolt_read`). Every other source clears the mark.
        """
        if not (self._press_holds and locked):
            # As a status read: a push or record saying locked does not take
            # back the Unlocking… an unlock loop holds in its gap (RT-39).
            self.transition = None
        if not (source == "advert" and locked):
            self._settle_optimistic(locked, source)
        if source == "advert":
            self._advert_lock_utc = datetime.now(timezone.utc) if locked else None
        else:
            self._bolt_read_utc = datetime.now(timezone.utc)
            self._advert_lock_utc = None
        if self.status is not None:
            moved = self.status.locked is not locked
            if moved:
                self.status = dataclass_replace(self.status, locked=locked)
            ours = record if source == "command" else None
            if not locked and (moved or (ours is not None
                                         and ours != self._relock_armed_record
                                         and not self._relock_armed_by_push(ours))):
                if ours is not None:
                    self._relock_armed_record = ours
                self._arm_relock_watch(self.status.autolock_delay_s, source)
            self.assumed_locked = None
        if not (source == "advert" and locked):
            self._autolock_read(locked)
        self._jam_bolt_read(locked, source)

    # ── Dropping the transport, and stopping ──────────────────────────────

    async def _async_drop_transport(self, why: str, *,
                                    wake_reply: bool = False) -> tuple[bool, bool]:
        """Let go of the client: no keepalive, not connected, then disconnect.
        `wake_reply` also wakes a reply being waited for. Returns whether there
        was a client, and whether the link was connected."""
        self._cancel_keepalive()
        self._cancel_window("dropped")
        client, self._client = self._client, None
        was_connected, self.connected = self.connected, False
        if wake_reply:
            self._reply.set()
        if client:
            try:
                await client.disconnect()
            except BLEAK_RETRY_EXCEPTIONS as err:
                _LOGGER.debug("%s: %s: %s", self.name, why, err)
        return bool(client), was_connected

    async def async_stop(self) -> None:
        """Tear down in the order that cannot leave a timer behind."""
        self._stopping = True
        self.stop_heartbeat()   # the heartbeat (`link_heartbeat.py`)
        for cancel in (self._cancel_poll, self._cancel_advert,
                       self._cancel_unavailable, self._cancel_radio_watch,
                       self._cancel_dst):
            if cancel:
                cancel()
        self._cancel_poll = self._cancel_advert = self._cancel_unavailable = None
        self._cancel_radio_watch = None
        self._cancel_dst = None
        self._halt_manager()
        self._halt_burst_hold()
        self._cancel_optimistic_timer()
        if self._log_retry_timer:
            self._log_retry_timer.cancel()
            self._log_retry_timer = None
        self._halt_flow()
        self._fcm_halt()   # the waits for a name, the early pushes (`link_fcm`)
        # Before the task list below, and unconditionally: a timer left armed
        # through teardown fires a motor command at a lock this object no
        # longer owns. The waiting spot stays saved, for the next start.
        self._autolock_halt()
        self._nosensor_halt()
        # A connect this object does not own (a read's) stops asking radios.
        self._line_stopping()
        if self._status_refresh_timer:
            self._status_refresh_timer.cancel()
            self._status_refresh_timer = None
        for task in (self._confirm_task, self._relock_task,
                     self._autolock_task, self._status_refresh_task,
                     self._confirm_fallback_task, self._command_connect_task,
                     self._jam_task):
            if task and not task.done():
                task.cancel()
        # The changes still waiting for a record are saved first, and the
        # save waited for, so the next start takes them back (rework #50,
        # `link_ours._async_save_waiting`). Then each command still
        # waiting is retired here, once (N1-15). Nothing is sent or scheduled.
        await self._async_save_waiting()
        for pending_seq in dict.fromkeys(e.seq for e in self._our_pending):
            self._give_up_our_record(pending_seq, "restart", "restart")
        await self._async_drop_transport("disconnect on teardown")
        await self._async_nosensor_reaped()
        self.logs("link_stopped", keepalives=self.keepalives,
                  unsolicited=self.unsolicited)

    # ── Connection ─────────────────────────────────────────────────────────
    # `_async_connect` and the radio line: `link_connect.py`,
    # `link_radio_line.py`.

    @callback
    def _disconnected(self, client: BleakClientWithServiceCache) -> None:
        """Bleak's disconnect callback. Cheap, and never blocking.

        Only the link's own client takes the link down (2026-10-08): with a
        try left running on a proxy (`link_connect.py`), the disconnect of a
        late client we let go is not the live link's, and marking the link
        down for it would end a window under a working link. Home
        Assistant's wrapper and the Sidecar's client both pass themselves.

        **A drop ends the window, and nothing reconnects an idle link**
        (policy § 1): the next work connects cold."""
        if self._client is not None and client is not self._client:
            self.logs("disconnected_other",
                      source=getattr(getattr(client, "lockly_route", None), "source", None))
            return
        self.connected = False
        self._client = None
        self._cancel_keepalive()
        self._cancel_window("dropped")
        if not self.burst_hold_active:
            # A drop ends a release left for a read still to come. The
            # burst's own release does not: on an Apple Home lock the
            # burst's read runs on the reconnect at the open, and lets go
            # after it (plan B DO-1).
            self._release_after_read = False
        self._reply.set()  # unblock anything waiting on a reply that will never come
        self.logs("disconnected", keepalives=self.keepalives,
                  in_flight=self._in_flight)
        self._link_changed_now()
        self._fire()

    # ── Advertisement, purely as a liveness signal ─────────────────────────

    @callback
    def _advertisement(
        self,
        info: bluetooth.BluetoothServiceInfoBleak,
        _change: bluetooth.BluetoothChange,
    ) -> None:
        """PASSIVE. The lock pushes nothing; this is RSSI and a heartbeat.

        It starts nothing: released is the resting state, and the lock
        advertises several times a second while released.
        """
        self.rssi = info.rssi
        self._fire()

    @callback
    def _unavailable(self, _info: bluetooth.BluetoothServiceInfoBleak) -> None:
        """Only meaningful while the link is **down**.

        A held connection stops the peripheral advertising, so this fires
        during completely healthy operation. Treating it as "the lock is gone"
        would mark a working front door unavailable every time it worked.
        """
        if self.connected:
            return
        self.rssi = None
        self.logs("advertisement_lost", note="link is down and the lock is quiet")
        self._fire()

    # ── The motor ──────────────────────────────────────────────────────────

    async def async_lock(self, pressed_by: str | None = None,
                         command: dict[str, Any] | None = None) -> None:
        """A person's or an automation's lock: the first try inside the
        press, then the lock-retry spot (`link_retry.py`, Step RT)."""
        await self._async_lock_press(pressed_by=pressed_by, command=command)

    async def async_unlock(self, pressed_by: str | None = None,
                           command: dict[str, Any] | None = None) -> None:
        """A person's or an automation's unlock: tried again inside the
        press's life (`link_retry.py`, Step RT)."""
        await self._async_unlock_attempts(pressed_by=pressed_by, command=command)

