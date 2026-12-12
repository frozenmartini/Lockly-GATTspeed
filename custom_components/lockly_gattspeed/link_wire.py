"""The wire: one frame out, one reply in, and what the reply means.

The lock's protocol has no correlation id. A reply belongs to the frame
before it only because nothing else was written in between, so there is one
exchange at a time, under the link's operation lock, and a notification that
arrives with no command outstanding is counted and dropped, never folded
into the next reply.

* `_notification` puts the 20-byte pieces back together on the reply's own
  length field, never on a pause;
* `_exchange` writes one frame and waits for one reply. It never writes a
  frame twice: a timeout is an unknown outcome, and whether the frame is
  tried again is its caller's rule (`link.py`, *the retry rule*);
* `_classify` reads the reply: an error code, a reply that belongs to
  another frame, or the answer. It counts a credential refusal over the hour
  (`credential_refusals.py`), marks the connection's nonce stale at an `F3`
  and raises the error its caller acts on. It sends nothing.

It is one part of `LocklyLink`, which takes it in as a base class; the
connection object is in `link.py`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from homeassistant.core import callback

from .const import CHUNK, REPLY_TIMEOUT_S, WRITE_UUID
from .credential_refusals import SIGN_IN, RefusalWindow, action_for
from .link_errors import (
    _LOGGER,
    CredentialError,
    LinkDroppedInFlight,
    LocklyError,
    NotConnected,
    PasswordRefused,
    ReplyMismatch,
    StaleNonceRefused,
    TransportRefused,
)
from .nonce_tally import NonceTally
from .proto import BOOTSTRAP, ReplyKind, classify, derive_key, frames


class WireMixin:
    """The exchange and the reply's reading.

    State it owns: `auth_failures`, `_nonce_tally` and `refusals` (it counts
    on both; setup hands in the `refusals` kept by address), all made by
    `_init_wire()` (one call in `LocklyLink.__init__`); the state it writes
    besides is made in `LocklyLink.__init__`.

    State it writes besides: `_in_flight`, `_last_write`, `_last_notify_at`,
    `unsolicited`, and `_status_this_connection` (cleared at an `F3` on a
    frame that carries the nonce, so the next such frame reads status first;
    the status read sets it, `link_status.py`). It fills and empties `_buf`
    and sets and clears `_reply`.

    State it reads and other parts write: `_client`, `connected`, `caps`,
    `_creds` (read, never logged), `_last_status_at` (the status read's, for
    the nonce's age), `_reauth_cb` and `_credential_cb` (set by setup through
    `link.py`), and `_loop`, `name` and `logs`, which every part uses.

    Host methods it calls: `_schedule_keepalive` (the manager's,
    `link_manager.py`) and `_read_busy_since` (`link_push.py`).
    """

    def _init_wire(self) -> None:
        """The state this part owns (one call in `LocklyLink.__init__`)."""
        self._nonce_tally = NonceTally()
        """The nonce-carrying frames answered and their `F3`s, since load
        (`nonce_tally.py`); written on `stale_nonce_or_credential` only."""
        self.auth_failures = 0
        self.refusals = RefusalWindow()
        """This lock's credential refusals over the hour (owner, 2026-10-24,
        `credential_refusals.py`). Setup hands in the one kept by address, so
        the count outlives a reload; a link made on its own (the config
        flow's proving connection) counts on its own and acts on nothing."""

    # ── The wire ───────────────────────────────────────────────────────────

    @callback
    def _notification(self, _char, data: bytearray) -> None:
        """Reassemble on the reply's **own length field**, never on a pause.

        Notifications arrive in 20-byte pieces; a 121-byte status reply takes
        seven of them. A quiet-period heuristic would truncate the moment the
        radio hiccuped mid-reply.
        """
        self._last_notify_at = self._loop.time()
        if not self._in_flight:
            # The protocol has no correlation id, so a stray notification
            # folded into a waiting buffer would be attributed to the wrong
            # command. Count it instead -- whether this lock ever pushes
            # unsolicited is still an open question, and the count is evidence
            # either way.
            self.unsolicited += 1
            self.logs("unsolicited_notification", bytes=len(data),
                      n=self.unsolicited,
                      note="no command outstanding; discarded")
            return
        self._buf.extend(data)
        if (len(self._buf) >= 6
                and len(self._buf) >= int.from_bytes(self._buf[4:6], "little")):
            self._reply.set()

    async def _exchange(self, frame: bytes, timeout: float | None = None, *,
                        on_written: Callable[[], None] | None = None) -> bytes:
        """Write one frame and wait for one reply. Caller holds the lock.

        `timeout` shortens the wait for reads that are safe to repeat; it can
        never lengthen it past `REPLY_TIMEOUT_S`. `on_written` is called once
        every chunk's write has returned -- a write with response, so the
        radio has the frame (the motor's `motor_written`, 2026-10-08).
        """
        client = self._client
        if client is None or not self.connected:
            raise NotConnected(f"{self.name} is not connected")
        self._buf.clear()
        self._reply.clear()
        self._in_flight = True
        try:
            for i in range(0, len(frame), CHUNK):
                await client.write_gatt_char(
                    WRITE_UUID, frame[i:i + CHUNK], response=True
                )
            self._last_write = self._loop.time()
            if on_written is not None:
                try:
                    on_written()
                except Exception:  # noqa: BLE001 - a logs record must never stop a frame
                    _LOGGER.debug("on_written failed", exc_info=True)
            wait = REPLY_TIMEOUT_S if timeout is None else min(timeout, REPLY_TIMEOUT_S)
            async with asyncio.timeout(wait):
                await self._reply.wait()
            if not self.connected:
                raise LinkDroppedInFlight("link dropped while a command was in flight")
            return bytes(self._buf)
        finally:
            self._in_flight = False
            self._last_write = self._loop.time()
            self._schedule_keepalive()

    def _classify(self, raw: bytes, expect: int):
        # BOOTSTRAP rather than repeating its two defaults here. Written out
        # a second time they would be a second place to keep in step, and the
        # bootstrap row exists precisely so there is one.
        caps = self.caps or BOOTSTRAP
        reply = classify(
            raw,
            expect,
            derive_key(self._creds.master_code, self._creds.uuid),
            aes_f0=caps.aes_encrypt_f0,
            code_len=caps.reply_code_len(),
        )
        nonce_bearing = self.caps is not None and caps.stale_nonce_possible(expect)
        if nonce_bearing and reply.kind is not ReplyKind.MISMATCH:
            # Answered: a reply that belongs to another frame is not this
            # frame's answer, so it is not counted (review 2026-11-21).
            self._nonce_tally.sent()
        if reply.kind is ReplyKind.ERROR:
            # A second F3 after a fresh nonce used to start the reauth (policy
            # § 4, 2026-10-13). Since 2026-10-24 F3 asks for nothing (owner:
            # "F3 shows nothing just like the app"): every F3 on a nonce-bearing
            # request is the stale nonce below.
            if reply.code == 0xF3 and nonce_bearing:
                # On an older-command row a request that carries the nonce
                # from the last status reply -- its 0x22 unless it takes the
                # time, its one-shot log always -- gets F3 for a stale one as
                # well as for a wrong master code, and the two cannot be told
                # apart here. Neither asks for a sign-in: a wrong master code
                # fails the 0x1E read that fetched the nonce, and that read
                # takes the credential path below, where F3 is counted and
                # shows nothing (owner, 2026-10-24). (Review 2026-09-27: keyed
                # on the request, so the Vision Elite's log reads take this
                # branch although its motor carries the time.)
                # The nonce's age, from the status read that issued it, and
                # the count since load (owner, 2026-11-19; `nonce_tally.py`):
                # seconds and counts only, never the nonce.
                age_s = (None if self._last_status_at is None
                         else self._loop.time() - self._last_status_at)
                self.logs("stale_nonce_or_credential", code="0xF3",
                          opcode=f"0x{expect:02X}",
                          **self._nonce_tally.refused(age_s),
                          note="refused; the next frame that carries the nonce "
                               "reads status first")
                message = ("the lock refused the frame: the one-time value "
                           "from its last status was not accepted, or the master "
                           "code is wrong")
                # The next frame on this link that carries the nonce reads
                # status (0x1E) first, so it carries a new one: each status
                # read issues a new nonce and cancels the one before. This
                # function sends nothing: a motor frame refused this way is
                # sent again at once by the press that asked (`link_retry.py`,
                # Step RT RT-33), and a read by its own read loop
                # (`read_policy.py`). No F3 asks for a sign-in (owner,
                # 2026-10-24).
                self._status_this_connection = False
                if expect == caps.motor_opcode():
                    raise StaleNonceRefused(message + "; the bolt did not move")
                raise LocklyError(message)
            if reply.credential_failure and expect in (frames.OP_PUSH_SETTINGS,
                                                       frames.OP_POWER_SAVING):
                # The notification-switches read or set (`0xA3`,
                # `link_push_switches`), or the power saving read or set
                # (`0x9B`, the same check; the same reasoning). A lock that does not know the opcode
                # answers `0xFA`, "unknown command" (`F3` and `FF` are the
                # other two of the set): a refusal of this one read, not a
                # stale master code -- the status read just before it was
                # accepted with the same one. Never a reauth prompt and never
                # a credential failure for a read nobody asked for (Step W2
                # review, 2026-10-17); the caller logs it as one record.
                self.logs("lock_error", code=f"0x{reply.code:02X}", message=reply.message)
                raise LocklyError(reply.message)
            if (reply.credential_failure
                    # No model yet (the bootstrap row): no motor frame either.
                    and (self.caps is None or expect != self.caps.motor_opcode())
                    and (busy := self._read_busy_since()) is not None):
                # A read refused as a credential within `READ_BUSY_S` of our
                # own motor frame or of a push that moved the bolt: the lock
                # busy with that change, not a wrong code (owner, 2026-10-26,
                # Step RT RT-13). Not counted by the hourly rule -- no
                # `refusals.note`, no action, no sign-in -- and read again by
                # the read loop that asked (`read_policy`). The motor's own
                # refusals are counted below, as always.
                self.logs("read_busy_refused", code=f"0x{reply.code:02X}",
                          opcode=f"0x{expect:02X}", **busy)
                raise TransportRefused(reply.message)
            if reply.credential_failure:
                # F3, FA or FF: counted over the hour for this lock, and only
                # the owner's rule acts on it (`credential_refusals`, owner
                # 2026-10-24; FA from 2026-12-05): F3 nothing, FA's and FF's
                # second a fetch of the codes, FA's third a notice and FF's
                # third the sign-in. A refusal is a
                # known outcome; whether the request is tried again is its
                # caller's rule, not this function's: a read refused outside
                # the busy band above is read again by its loop, and each
                # refusal is counted here (RT-18, owner 2026-10-27), and a
                # motor frame is tried again by the press or the spot that
                # sent it. The sign-in (FF's third count) ends a press's
                # attempts and a spot (`credentials_rejected`).
                code = reply.code
                self.auth_failures += 1
                count = self.refusals.note(code, self._loop.time())
                action = action_for(code, count)
                self.logs("credential_error", code=f"0x{code:02X}",
                          opcode=f"0x{expect:02X}", message=reply.message,
                          failures=self.auth_failures, in_hour=count,
                          action=action, reauth=action == SIGN_IN)
                if action is not None and self._credential_cb is not None:
                    try:
                        self._credential_cb(action)
                    except Exception as err:  # noqa: BLE001 - never in the way of the reply
                        self.logs("credential_action_failed", action=action,
                                  error=type(err).__name__)
                if action == SIGN_IN and self._reauth_cb:
                    self._reauth_cb()
                refused = (PasswordRefused(reply.message) if code == 0xFF
                           else CredentialError(reply.message))
                refused.sign_in = action == SIGN_IN
                raise refused
            if reply.unprovisioned:
                # The lock has no master code to check ours against: it has
                # been reset, or this is not the lock that was enrolled. Not a
                # credential error -- a reauth prompt would take the same
                # master code and get the same 0xFC back, forever -- and not
                # retryable either. Say what happened and stop.
                self.logs("lock_unprovisioned", code=f"0x{reply.code:02X}",
                          message=reply.message)
                raise LocklyError(reply.message)
            if reply.transport_failure:
                # The frame did not reach the lock intact. Logged apart from
                # `lock_error` because it says nothing about the command and
                # everything about the link -- a run of these is a radio
                # problem, not a lock refusing us.
                #
                # `TransportRefused` (Step RT, RT-15): a read loop tries the
                # read again (`read_policy`); every other caller sees the
                # `LocklyError` it is.
                self.logs("transport_error", code=f"0x{reply.code:02X}",
                          message=reply.message)
                raise TransportRefused(reply.message)
            self.logs("lock_error", code=f"0x{reply.code:02X}",
                      message=reply.message)
            raise LocklyError(reply.message)
        if reply.kind is ReplyKind.MISMATCH:
            # A well-formed ack for something else: the stream is
            # desynchronised. With no correlation id this check is the only
            # thing that notices.
            self.logs("reply_mismatch", expected=f"0x{expect:02X}",
                      got=f"0x{reply.opcode:02X}")
            raise ReplyMismatch(
                f"reply belongs to 0x{reply.opcode:02X}, not 0x{expect:02X}"
            )
        self.auth_failures = 0
        return reply
