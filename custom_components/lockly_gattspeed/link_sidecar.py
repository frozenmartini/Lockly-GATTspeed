"""A GATTspeed Sidecar's turn in the radio line.

A Sidecar is an ESP32 board at the door that connects to the lock only when
asked and carries the bytes. Since the owner's design of 2026-10-08 evening it
is one radio in the radio line (`link_radio_line.py`): one `lockly_connect`
per turn, asked to connect at once. Since Step MS-3 its turn is the round's
first tier, timed to the lock's beat: the board's own bound (`timeout_ms`) is
read from the round -- its request leaves `LEAD_SIDECAR_S` before advert `N`
and the bound ends the attempt just before `N+2` (MS3-24) -- or is
`SIDECAR_TRY_MS` with no prediction. This file asks it and lets go of a board
that was asked and never answered. It is one part of `LocklyLink`, which takes
it in as a base class.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable

from bleak_retry_connector import BLEAK_RETRY_EXCEPTIONS

from homeassistant.components import bluetooth
from homeassistant.core import callback

from .const import SIDECAR_TRY_MS
from .link_connect import ConnectRun, TryRecord, _retrieve
from .link_errors import _LOGGER, NotConnected
from .sidecar import (
    SidecarClient,
    boards_fault,
    sidecar_for,
)


class SidecarLinkMixin:
    """A GATTspeed Sidecar's turn in the radio line.

    **It never sends a frame**, and **it writes no attribute** of the link:
    a turn hands back the connected board's client, or raises, and the radio
    line decides what happens next. It gives the `SidecarClient`
    `self._disconnected` (in `link.py`) as the board's disconnect callback,
    with `self.logs`, and one more, told when the connection through the
    board ends, which asks the board's card to read its counters
    (`_sidecar_link_ended`, rework #26).

    It writes one field of the try it starts, `answer_by` (a board that has
    not answered by then is cut, `_sidecar_turn_over`).

    State it reads and other parts write: `name`; and `hass`, `address` and
    `logs`, which every part uses. Since Step W4 it reads nothing of Apple
    Home use or of an Auto Unlock waiting: the board is asked the same on
    every lock. Since Step MS-3 it reads no pick: a board that refuses or
    goes unanswered is its own `connect_try` and the round's outcome, and
    nothing is "said" about a fallback (MS3-34).

    Host methods it calls: `_record_connect` (the radios', `link_radios.py`),
    `_line_bound` (`link_radio_line.py`) and `_disconnected` (`link.py`).

    Called from the radio line (`_start_sidecar_turn`,
    `_sidecar_member_problem`, `_sidecar_turn_over`), always through `self`.
    """

    def _sidecar_member_problem(self, source: str) -> tuple[str, str] | None:
        """Why a Sidecar is not in the radio line, or None when it is: not
        loaded or not answering, or at a door with no lock (owner,
        2026-10-04). Whether its card last said it heard the lock is not
        asked (Step W4, W4-01): that would be a hearing check before a
        connect, and the board is asked at once at its turn."""
        from .sidecar_card import sidecar_serves_no_lock

        if sidecar_for(self.hass, source) is None:
            return "sidecar_unavailable", "not loaded or not answering"
        if sidecar_serves_no_lock(self.hass, source):
            # A board at a door with no lock carries no lock's link, even one
            # still pinned to it: the board refuses the connect itself, and
            # this keeps it out of the line before it is asked.
            return "sidecar_serves_no_lock", "the Sidecar serves no lock"
        return None

    def _start_sidecar_turn(self, run: ConnectRun, source: str, name: str | None,
                            why: str, *, timeout_ms: int | None = None) -> TryRecord:
        """Start the board's turn: one `lockly_connect`, its own record.

        `timeout_ms` is the board's own bound for this attempt: read from the
        round's beat by the line (the time to the Sidecar tier's cut, MS3-24),
        or `SIDECAR_TRY_MS` when None (no prediction). The board's answer is
        due by `answer_by`: that bound and `TURN_ANSWER_S` for the answer to
        reach us (`SidecarClient.turn_s`). An online board that has not
        answered by then is cut -- so told to let go -- rather than holding
        the try for the call's own slack (verification of step 2, finding 3)."""
        tr = TryRecord(run, len(run.tries) + 1, why, source, "sidecar", name)
        run.tries.append(tr)
        plan = self._sidecar_turn_plan(source, timeout_ms)
        client, timeout_ms = plan
        if client is not None:
            tr.answer_by = self._loop.time() + client.turn_s(timeout_ms)
        tr.task = asyncio.ensure_future(self._async_sidecar_turn(tr, plan))
        tr.task.add_done_callback(_retrieve)
        return tr

    def _sidecar_turn_plan(
            self, source: str, timeout_ms: int | None = None) -> tuple[SidecarClient | None, int]:
        """A turn's client (None: the board is not there) and how long the
        board may try to connect, in ms: `timeout_ms` as the round read it
        from the beat (MS3-24), else `SIDECAR_TRY_MS` (1.5 s, the owner's
        number, Step W4).

        Why so short: the board hears no phone while it dials, and the
        phones are what the door's crossings are judged on. So a Sidecar
        that is getting nowhere gives up at the beat the race's requests are
        made for (or after 1.5 s) and hears the phones again, while the other
        radios carry on. It is asked to connect at once, with no wait to hear
        the lock first (`hear_ms` 0, `SidecarClient.connect`), the same on
        every lock."""
        sidecar = sidecar_for(self.hass, source)
        client = (None if sidecar is None else
                  SidecarClient(sidecar, self.address, self._disconnected, self.logs,
                                on_end=self._sidecar_link_ended(source)))
        bound = SIDECAR_TRY_MS if timeout_ms is None else timeout_ms
        return client, max(1, int(bound))

    def _sidecar_link_ended(self, source: str) -> Callable[[], None]:
        """What the board's client calls when a connection to the lock
        through it ends, a failed connect included: the board's card reads
        its counters (`sidecar_card.sidecar_link_ended`, rework #26). Never
        raises."""
        hass = self.hass

        def _ended() -> None:
            from .sidecar_card import sidecar_link_ended

            sidecar_link_ended(hass, source)

        return _ended

    def _sidecar_turn_over(self, tr: TryRecord) -> None:
        """The line ended a Sidecar's turn the board never answered: the
        board's failing, as an unanswered call always was
        (`sidecar.boards_fault`), so charged to it. Nothing else is said: the
        try's own `cut` record (`ended_by: unanswered`) and the round's
        outcome carry it (MS3-34)."""
        self._record_connect(tr.source, None)

    async def _async_sidecar_turn(
            self, tr: TryRecord,
            plan: tuple[SidecarClient | None, int] | None = None) -> SidecarClient:
        """One `lockly_connect`: the board is asked to connect at once and
        has `timeout_ms` (its own bound: to the round's cut, or
        `SIDECAR_TRY_MS`) to do it, then ends the attempt itself ("not
        connected").

        A `success` answer at any time inside that bound is this try
        connecting, and the radio line takes it as the win even if the race's
        requests have already left (Step W4, W4-11; MS3-11).

        The board hears no phone from the moment it starts the attempt until
        the link is open (esp-idf #6688). So on every lock it is asked to end
        a cut attempt in its Bluetooth stack (F3, firmware 2026.10.1.1 on),
        and it hears the phones again at once (Step W4, W4-09).

        Charged to the record only when the failure is the board's
        (`_sidecar_at_fault`). An unanswered call is not a refusal: the board
        had the request and may have connected after we stopped waiting,
        holding the lock's one link, so it is told to let go (code review
        2026-09-24 #9)."""
        client, timeout_ms = plan or self._sidecar_turn_plan(tr.source or "")
        if client is None:
            raise NotConnected("sidecar_unavailable: not loaded or not answering")
        started = time.monotonic()
        try:
            client.cancel_context = (tr.run.connect_id, tr.n)
            await client.connect(timeout_ms=timeout_ms, cancel=True)
        except BLEAK_RETRY_EXCEPTIONS as err:
            # Charged to the board only outside a declared silence of the
            # heartbeat: a silent lock says nothing about the radio (W4-06);
            # the line writes the try `uncharged: silent`.
            if self._sidecar_at_fault(err, started) and not tr.run.silent:
                self._record_connect(tr.source, None)
                try:
                    err.lockly_charged = True  # type: ignore[attr-defined]
                except AttributeError:
                    pass
            if not getattr(err, "answered", False):
                await self._async_release_sidecar(client)
            elif str(err).endswith("not connected"):
                # The board started connecting and the lock did not answer
                # within its bound: it cancelled. The other radios in the
                # line carry on.
                self.logs("sidecar_attempt_cancelled", attempt=tr.n,
                          seconds=round(time.monotonic() - started, 2),
                          budget_left_s=round(max(0.0, self._line_bound(tr.run)
                                                  - self._loop.time()), 1),
                          handed_to="next_radio")
            raise
        except asyncio.CancelledError:
            # The turn was left -- another radio won, or the connect is being
            # torn down: the release runs on its own.
            self._release_sidecar_soon(client)
            raise
        return client

    def _sidecar_at_fault(self, err: BaseException, started: float) -> bool:
        """Is this failed Sidecar connect the board's, for Automatic's record?
        `sidecar.boards_fault`, and one more: 'lock not heard' is the board's
        failing when one of Home Assistant's radios heard the lock while the
        board listened (owner, 2026-09-29). One rule for real and test
        connects."""
        if boards_fault(err):
            return True
        return "lock not heard" in str(err) and self._ha_heard_since(started)

    def _ha_heard_since(self, since: float) -> bool:
        """Did one of Home Assistant's radios hear the lock at or after
        `since` (`time.monotonic()`)? Unknown is no."""
        info = bluetooth.async_last_service_info(self.hass, self.address,
                                                 connectable=True)
        heard_at = getattr(info, "time", None)
        return isinstance(heard_at, (int, float)) and heard_at >= since

    @callback
    def _release_sidecar_soon(self, client: SidecarClient) -> None:
        """`_async_release_sidecar` on its own task, not awaited."""
        self.hass.async_create_background_task(
            self._async_release_sidecar(client),
            f"lockly_gattspeed sidecar release {self.address}")

    async def _async_release_sidecar(self, client: SidecarClient) -> None:
        """Ask the board to let go after a connect that got no answer, or a
        try that was cut (another radio won, or the connect ended). It never
        became our link, so no disconnected callback fires. A connect still
        pending on the board is ended in its Bluetooth stack on every lock,
        so the board hears the phones again at once (Step W4, W4-09)."""
        try:
            await client.disconnect(cancel=True)
        except BLEAK_RETRY_EXCEPTIONS as err:
            _LOGGER.debug("%s: releasing an unanswered sidecar connect: %s",
                          self.name, err)
