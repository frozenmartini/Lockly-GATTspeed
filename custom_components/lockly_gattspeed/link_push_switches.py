"""The lock's notification settings: read them, and correct them when asked.

A Wi-Fi lock tells the Lockly account about its changes only while its
notification switches are on (`0xA3`, the app's Notification page) and its
Wi-Fi is not put to sleep or off by power saving (`0x9B`, the app's Battery
Settings page, on the models in `POWER_SAVING_MODELS`). This part of the link
reads both on the same connection and hands what it read to `_LiveOptions`,
which raises or clears the repair notice (`push_notice.py`, `repairs.py`). It
writes only when a person taps *Correct the notification settings on the lock
for me* on that notice: the `0xA3` set turns switches on, never off (owner,
2026-11-22, rework #39: "Only notify them"), and the `0x9B` set can only set
normal (owner, 2026-12-01: "the offer to turn them on for me just set them to
enable cloud push notifications for me"). The cloud's copy of the mode is not
written (owner, 2026-12-01: the app reads the mode from the lock).

A read that does not succeed does nothing: no notice changes, nothing is
tried again (owner, 2026-11-22: "A3 basically just become a notification.
Fail A3 do nothing"). Nothing here changes how a command is confirmed or how
long a read waits.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .const import LOG_QUICK_TIMEOUT_S
from .link_errors import READ_FAILURES, LocklyError, NotConnected
from .proto import ProtoError, frames
from .proto.caps import supports_power_saving

SWITCH_NAMES: dict[str, str] = {
    "lock_activity": "Lock Activity",
    "own_lock_unlock": "Lock Activity of own",
    "homekit": "HomeKit Unlock Push Notifications",
}
"""The switches the notice names, in the Lockly app's own words, in the order
the app lists them."""

POWER_SAVING_NAMES: dict[int, str] = {
    1: "Scheduled power saving",
    2: "Power Saver",
    3: "Max Power Saver",
}
"""The `0x9B` modes other than normal (0), as the notice names them: the
Lockly app's words for 2 and 3, and for 1 (its *Custom*, a schedule) what it
does. A mode the app does not name reads "Power saving"."""


def power_saving_on(mode: int | None) -> str | None:
    """The name of a power saving mode that is on, or None for normal or not
    known."""
    if mode is None or mode == frames.POWER_SAVING_NORMAL:
        return None
    return POWER_SAVING_NAMES.get(mode, "Power saving")


CHECK_FAILURES: tuple[type[BaseException], ...] = (TimeoutError, *READ_FAILURES)

SET_ANSWER_UNREAD: tuple[type[BaseException], ...] = (LocklyError, ProtoError)
"""The set was answered, but with a refusal or in a layout the decoder does
not read. The read back still runs: it, not the set's own answer, says what
the lock now stores (D17). A set with no answer at all (a timeout, a link
lost: `NotConnected`) ends the tap with nothing more sent."""


def switches_off(flags: dict[str, Any], *, paired: bool) -> list[str]:
    """The app names of the switches the notice is about that `flags` reads
    off: *Lock Activity* and *Lock Activity of own* always, the HomeKit push
    switch only while the lock says it is paired to Apple Home."""
    keys = ["lock_activity", "own_lock_unlock"] + (["homekit"] if paired else [])
    return [SWITCH_NAMES[key] for key in keys if not flags.get(key)]


def wrong_settings(flags: dict[str, Any], *, paired: bool, mode: int | None) -> list[str]:
    """Only the settings that are wrong, each with its state, in the order the
    notice lists them: "Lock Activity is off", ..., then "Power Saver is on"
    (owner, 2026-12-01: "Only the one that's wrong setting will show", so a
    person who changes them in the app has the list of what to fix)."""
    wrong = [f"{name} is off" for name in switches_off(flags, paired=paired)]
    if (name := power_saving_on(mode)) is not None:
        wrong.append(f"{name} is on")
    return wrong


def _and(words: list[str]) -> str:
    """"A", "A and B", "A, B and C"."""
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def fix_words(flags: dict[str, Any], *, paired: bool, mode: int | None) -> str:
    """What the fix will turn on and off, as the second line of its menu row
    (owner, 2026-12-01: "second line just say what to turn on or off"):
    "Turns on Lock Activity and turns off Power Saver." Empty when nothing is
    wrong."""
    parts = []
    if off := switches_off(flags, paired=paired):
        parts.append("turns on " + _and(off))
    if (name := power_saving_on(mode)) is not None:
        parts.append("turns off " + name)
    if not parts:
        return ""
    sentence = " and ".join(parts)
    return sentence[0].upper() + sentence[1:] + "."


class PushSwitchesMixin:
    """The `0xA3` check and the one set (rework #39).

    State it owns, created by `_init_push_switches()` (one call in
    `LocklyLink.__init__`): `_push_switches_wanted`
    (a callable returning why no check is wanted, or None to check; set by
    `_LiveOptions`, None means "not wired": no check), `_on_push_switches_read`
    (called with the decoded switches and the trigger after every read that
    succeeded) and `_push_switches_running`; `_init_push_switches()` also
    makes `power_saving_mode` (the lock's last `0x9B` answer).

    State it reads: `caps`, `status`, `_status_this_connection`,
    `homekit_mode`, `_operation_lock`, `_stopping`, `connected`.
    """

    def _init_push_switches(self) -> None:
        """The state this part owns (one call in `LocklyLink.__init__`)."""
        self._push_switches_wanted: Callable[[], str | None] | None = None
        """Why no notification-switches check is wanted, or None to check
        (`link_push_switches.py`; set by `_LiveOptions`)."""
        self._on_push_switches_read: Callable[[dict[str, Any], str], None] | None = None
        """Told what each `0xA3` read found, with its trigger: the notice."""
        self._push_switches_running = False
        self.power_saving_mode: int | None = None
        """The lock's Wi-Fi power saving mode as its last `0x9B` answer said
        (0 normal, 1 scheduled, 2 Power Saver, 3 Max), or None before one has
        (`link_push_switches.py`). A read that fails leaves it as it was."""

    def set_push_switches_hooks(
        self, wanted: Callable[[], str | None] | None,
        on_read: Callable[[dict[str, Any], str], None] | None,
    ) -> None:
        """Who decides whether a check is wanted, and who is told what a read
        found (`_LiveOptions`)."""
        self._push_switches_wanted = wanted
        self._on_push_switches_read = on_read

    def _push_switches_skip_reason(self) -> str | None:
        wanted = self._push_switches_wanted
        if wanted is None:
            return "not_wired"
        caps = self.caps
        if caps is None:
            return "model_unknown"
        return wanted()

    async def _async_push_flags(self, trigger: str, *,
                                set_bytes: tuple[int, int] | None = None) -> dict[str, Any]:
        """One `0xA3` exchange, the query or (with `set_bytes`) the set, with a
        status read first only when this connection has none. The caller holds
        `_operation_lock`. Raises what the exchange raises.

        That status read has its own trigger, `push_switches`, not `nonce`:
        a `nonce` read is one a log read follows, so a bolt change it finds
        schedules no log read of its own. Nothing here reads the log, so a
        change this read finds has its record read as any other read's is."""
        caps = self.caps
        if (not self._status_this_connection or self.status is None
                or not self.status.nonce):
            await self._async_read_status(trigger="push_switches", quick=True)
        kwargs: dict[str, Any] = {"nonce": self.status.nonce}
        if set_bytes is not None:
            kwargs["set_bytes"] = set_bytes
        raw = await self._exchange(
            frames.build(frames.OP_PUSH_SETTINGS, caps, self._creds, **kwargs),
            timeout=LOG_QUICK_TIMEOUT_S)
        reply = self._classify(raw, frames.OP_PUSH_SETTINGS)
        flags = frames.decode_push_settings_reply(reply.plain)
        self.logs("notify_flags_read", trigger=trigger, **flags)
        return flags

    async def _async_power_saving(self, trigger: str, *,
                                  set_normal: bool = False) -> dict[str, Any]:
        """One `0x9B` exchange, the query or (`set_normal`) the set to normal,
        with a status read first only when this connection has none; the
        nonce is the one the `0xA3` frames carry. The caller holds
        `_operation_lock`. A query's mode becomes `power_saving_mode`. Raises
        what the exchange raises, and `LocklyError` for an answer that is not
        a success of this flag."""
        if (not self._status_this_connection or self.status is None
                or not self.status.nonce):
            await self._async_read_status(trigger="power_saving", quick=True)
        raw = await self._exchange(
            frames.build(frames.OP_POWER_SAVING, self.caps, self._creds,
                         nonce=self.status.nonce, set_normal=set_normal),
            timeout=None if set_normal else LOG_QUICK_TIMEOUT_S)
        reply = self._classify(raw, frames.OP_POWER_SAVING)
        answer = frames.decode_power_saving_reply(reply.plain)
        flag = (frames.POWER_SAVING_SET_NORMAL if set_normal else frames.POWER_SAVING_QUERY)[0]
        what = "set_normal" if set_normal else "query"
        self.logs("power_saving_read", trigger=trigger, what=what, **answer,
                  mode_means=power_saving_on(answer["mode"]) or "normal")
        if answer["result"] != "0x00" or answer["flag"] != flag:
            raise LocklyError(f"0x9B {what} answered result {answer['result']}, "
                              f"flag {answer['flag']}")
        if not set_normal:
            self.power_saving_mode = answer["mode"]
        return answer

    async def _async_read_power_saving(self, trigger: str) -> None:
        """The `0x9B` query inside a check, on models that have the setting.
        Never raises: a read that does not succeed is one
        `power_saving_read_failed` record, and the last answer stands."""
        if not supports_power_saving(self.caps):
            return
        try:
            await self._async_power_saving(trigger)
        except CHECK_FAILURES as err:
            self.logs("power_saving_read_failed", trigger=trigger,
                      error=type(err).__name__, detail=str(err)[:120])

    def _tell_push_switches(self, flags: dict[str, Any], trigger: str) -> None:
        hook = self._on_push_switches_read
        if hook is None:
            return
        try:
            hook(flags, trigger)
        except Exception as err:  # noqa: BLE001 - the notice never breaks the link
            self.logs("push_switches_notice_failed", error=type(err).__name__)

    async def _async_check_push_switches(self, trigger: str) -> None:
        """The check, on a link that is already up and inside its caller's
        work: `0xA3` read, then (on a model with the setting) the `0x9B`
        query, then the notice. Never raises: an `0xA3` read that did not
        succeed is one `notify_flags_read_failed` record and nothing else."""
        reason = self._push_switches_skip_reason()
        if reason is not None:
            self.logs("push_switches_check", state="skipped", trigger=trigger, reason=reason)
            return
        if self._push_switches_running:
            self.logs("push_switches_check", state="skipped", trigger=trigger,
                      reason="already_running")
            return
        self._push_switches_running = True
        try:
            try:
                async with self._operation_lock:
                    flags = await self._async_push_flags(trigger)
                    await self._async_read_power_saving(trigger)
            except CHECK_FAILURES as err:
                self.logs("notify_flags_read_failed", trigger=trigger,
                          error=type(err).__name__, detail=str(err)[:120])
                return
        finally:
            self._push_switches_running = False
        self._tell_push_switches(flags, trigger)

    async def async_check_push_switches(self, trigger: str) -> None:
        """The check on its own (`options`, `sign_in`, `paired`): connect for it
        when the link is down, then let go as a maintenance read does. Run as
        a background task; never raises."""
        reason = self._push_switches_skip_reason()
        if reason is not None:
            self.logs("push_switches_check", state="skipped", trigger=trigger, reason=reason)
            return
        if self._stopping:
            return
        self._begin_work("push_switches", tail="no_tail")
        try:
            if not await self._async_connect_to_read("push_switches"):
                return
            await self._async_check_push_switches(trigger)
        finally:
            await self._end_work("push_switches", tail="no_tail")

    async def async_turn_push_switches_on(self) -> tuple[str, list[str]]:
        """The repair's *Correct the notification settings on the lock for
        me*: one connection; the switches read and, on a model with the
        setting, the power saving mode read; the `0xA3` set only when a switch
        is off, and the `0x9B` set to normal only when power saving is on (or,
        when that read failed, was on at the last check); each read back
        (`after_set`). One frame of each set per tap; nothing is tried again.
        A set the lock answers with a refusal, or with an answer not in the
        read's layout, is still read back (`SET_ANSWER_UNREAD`). Returns the
        outcome (`fixed`, `still_wrong`, `unreachable` when nothing was sent,
        `not_confirmed` when a set went out but no read-back came) and the
        settings still wrong."""
        if self._stopping or self.caps is None:
            return "unreachable", []
        paired = self.homekit_mode
        sent = False
        self._begin_work("push_switches", tail="no_tail")
        try:
            if not await self._async_connect_to_read("push_switches"):
                self.logs("push_switches_set", result="unreachable")
                return "unreachable", []
            try:
                async with self._operation_lock:
                    before = await self._async_push_flags("before_set")
                    await self._async_read_power_saving("before_set")
                    mode_before = self.power_saving_mode
                    turned: list[str] = []
                    after = before
                    if switches_off(before, paired=paired):
                        first, second = frames.switches_on(before, homekit=paired)
                        turned = [SWITCH_NAMES[key] for key in SWITCH_NAMES
                                  if not before.get(key)
                                  and (key != "homekit" or paired)]
                        sent = True
                        try:
                            await self._async_push_flags("set", set_bytes=(first, second))
                        except NotConnected:
                            raise
                        except SET_ANSWER_UNREAD as err:
                            # Answered, but not readable as the switches: the
                            # read back below is the truth either way.
                            self.logs("notify_flags_read_failed", trigger="set",
                                      error=type(err).__name__, detail=str(err)[:120])
                        after = await self._async_push_flags("after_set")
                    if power_saving_on(mode_before) is not None:
                        sent = True
                        try:
                            await self._async_power_saving("set", set_normal=True)
                        except NotConnected:
                            raise
                        except SET_ANSWER_UNREAD as err:
                            self.logs("power_saving_read_failed", trigger="set",
                                      error=type(err).__name__, detail=str(err)[:120])
                        await self._async_power_saving("after_set")
                    wrong = wrong_settings(after, paired=paired, mode=self.power_saving_mode)
                    self.logs("push_switches_set",
                              result=("already_right" if not sent
                                      else "fixed" if not wrong else "still_wrong"),
                              turned_on=turned,
                              power_saving_before=power_saving_on(mode_before) or (
                                  "normal" if mode_before is not None else None),
                              still_wrong=wrong)
            except CHECK_FAILURES as err:
                self.logs("push_switches_set_failed", sent=sent,
                          error=type(err).__name__, detail=str(err)[:120])
                return ("not_confirmed" if sent else "unreachable"), []
        finally:
            await self._end_work("push_switches", tail="no_tail")
        self._tell_push_switches(after, "after_set")
        return ("fixed" if not wrong else "still_wrong"), wrong
