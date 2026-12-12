"""What one motor attempt did, and the card's two transition words.

`MotorAttempt` is filled in by the motor (`link_motor.py`) and read by the loops over
it (`link_retry.py`, `link_hold.py`). It lives here, importing nothing of the
family, so any of them can import it without importing the connection object
itself.
"""

from __future__ import annotations

LOCKING = "locking"
UNLOCKING = "unlocking"


class MotorAttempt:
    """What one motor attempt did, for the row that reports it.

    Filled in by `_async_motor_once` as it goes and read by `_async_motor`
    after, so the logbook logs file describes *this* command and never a
    neighbour's: a queued auto-lock that skipped used to be written as
    `accepted` with the previous command's record number, and a command whose
    status read timed out as `unknown` (review, 2026-09-27).
    """

    __slots__ = ("seq", "sent", "ack_event_id", "skipped", "queued", "rank", "issued", "ended",
                 "held", "life_from", "loop", "radio")

    def __init__(self) -> None:
        self.seq: int | None = None
        self.sent = False
        """The frame left: every chunk's write returned (`on_written`). Set
        nowhere else (K3b, Part C, 2026-10-13): a refusal before the frame, a
        failed connect or a write that raised first is not sent."""
        self.ended: str | None = None
        """How a built frame's exchange ended short of an accepted ack:
        `no_ack`, `mismatch`, `unreadable`, `rejected`, `not_accepted`,
        `error`; None when accepted or never built."""
        self.ack_event_id: int | None = None
        self.skipped: str | None = None
        self.queued = None
        """Its spot in the command line (`link_queue.QueuedCommand`)."""
        self.rank = "automation"
        """`user` or `automation` (`command_log.rank_of`)."""
        self.issued = 0.0
        """Loop time the command was issued: its life counts from here."""
        self.life_from: float | None = None
        """An unlock attempt after the first: the loop time of the press, where
        its life counts from instead (RT-31). None: from `issued`."""
        self.held = False
        """An attempt of an unlock the loop holds Unlocking… for (`link_retry`,
        RT-39): its refusals and failures leave the card as it is, for the
        loop to show through the gap or take back at its end."""
        self.loop = False
        """A try of a loop that reports the whole command on the Radio
        sensor (an unlock press, Auto Unlock): the motor writes no line
        for it (`link_command_radio`)."""
        self.radio: str | None = None
        """The radio holding the link this try's frame was built on, kept
        by `_async_motor` as the try ends; None when no frame was built. A
        loop's line names it: the loop's own read may connect again through
        another radio before the line is written."""

