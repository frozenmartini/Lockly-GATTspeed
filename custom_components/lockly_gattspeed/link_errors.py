"""The link family's exceptions, its two failure tuples and its one logger.

Everything the files that make up `LocklyLink` raise on purpose lives here, so
any of them can import it without importing the connection object itself.
`READ_FAILURES` and `CONNECT_FAILURES` are the tuples every `except` block in
the family catches, and `_LOGGER` is the one logger they all write to.
"""

from __future__ import annotations

import logging

from bleak_retry_connector import BLEAK_RETRY_EXCEPTIONS

from .proto import ProtoError

# Named ".link", not after this file: one logger for the whole family, so the
# Core log and the tests see the same name as before the split.
_LOGGER = logging.getLogger(f"{__package__}.link")


class LocklyError(Exception):
    """Base for everything this module raises at a caller."""


class NotConnected(LocklyError):
    """The link is down, and could not be brought up: nothing was sent.

    A command waits for the link in the command line (owner, 2026-10-08,
    `link_queue.py`) for its life, `COMMAND_LIFE_S` from its own issue, and
    no longer: a lock command held for later is a front door operating at a
    time nobody asked for. A connect that fails within that life is followed
    by another; the life running out raises `CommandExpired`, one of these.
    """


class CommandExpired(NotConnected):
    """A command's life (`COMMAND_LIFE_S`) ran out before its frame was
    built (owner, 2026-10-08 evening): nothing was sent. A `NotConnected`, so
    the person sees the message a command that could not reach the lock has
    always given; it is not ended quietly."""


class SpotLeft(Exception):
    """The Home Assistant auto-lock's spot in the command line was ended
    before its frame was built (owner, 2026-10-08 evening): any of the spot's
    exits -- an unlock sent, a lock ahead of it accepted (one frame for both),
    the door opening, an unlock made elsewhere. Nothing was sent for it. Not a `LocklyError`: the motor catches it and the auto-lock ends as
    skipped, with `reason`."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class CommandReplaced(Exception):
    """A newer command took this one's spot in the command line while it
    waited for the link (owner, 2026-10-08; by the priority since that
    evening). Its frame was never built: nothing was sent, and the newer
    command goes instead. Not a `LocklyError`: the motor
    catches it and the press ends quietly."""


class LinkDroppedInFlight(NotConnected):
    """The link dropped after a frame was written and before its reply came.

    Still a `NotConnected` for every caller that only needs to know the link
    is down. The distinction matters to exactly one of them: a motor command
    whose frame has already gone out has an **unknown** outcome, not a refused
    one, and has to be published as such.
    """


class CommandRejected(LocklyError):
    """The lock ACKed with `result=0x02` -- refused, bolt did not move.

    Welcome mode is the known cause. The position is nonetheless treated as
    unknown and read once: this is a refusal, not a report.
    """


class LockJammed(LocklyError):
    """The lock answered our lock with `failure_0x01`: the bolt did not lock
    (Step JAM, owner 2026-10-27: *"The failure_0x01 is what we have to
    read."*). Nothing sends the lock again; the link reads the bolt and shows
    Jammed (`link_jam.py`)."""


class CredentialError(LocklyError):
    """F3 / FA / FF: the lock refused the frame's credentials. Not proof the
    codes changed (a damaged frame earns the same byte); what follows is the
    owner's hourly rule (`credential_refusals`, 2026-10-24)."""

    sign_in: bool = False
    """This refusal opened the sign-in (the third `FF` inside the hour)."""


class PasswordRefused(CredentialError):
    """FF, "wrong password": the lock checked the credential in our frame and
    the check failed. Both vendor apps read it as the access code (the house
    code) and, for the owner, fetch it again before asking anything. Here
    (owner, 2026-10-24) the first in an hour does nothing more, the second
    fetches the codes with the saved login, the third opens the sign-in.
    Still a refusal with a known outcome; counted by the hourly rule, and
    tried again like any refusal until the third in an hour opens the sign-in
    (RT-18, RT-30: a read by its loop, a motor frame by the press or the
    spot)."""


class UnsupportedModel(LocklyError):
    """The status reply named a lock type with no capability table row."""


class NotSent(NotConnected):
    """The status read an older-command motor command needs first did not
    answer, so no frame went out. A refusal with a known outcome, reported
    like any other "could not be reached" (review, 2026-09-27)."""


class StaleNonceRefused(CommandRejected):
    """F3 on a `0x22` that carried the status nonce: the lock refused the
    frame before its motor ran -- a stale nonce, or a wrong master code, which
    the reply cannot tell apart. The bolt did not move (review, 2026-09-27)."""


class TransportRefused(LocklyError):
    """The lock answered, but not with the request's reply, for a reason the
    next read may not meet: `F5`, the frame did not reach the lock intact
    (`transport_error`), or a read refused as a credential inside
    `READ_BUSY_S` of our own motor frame or of a push that moved the bolt
    (`read_busy_refused`). A read loop reads it as "try again"
    (`read_policy`); a `LocklyError`, so every other caller sees what it saw
    before."""


class ReplyMismatch(LocklyError):
    """A well-formed reply for a *different* command: the stream is
    desynchronised. With no correlation id in the protocol, the outstanding
    command's outcome is unknown from here."""


READ_FAILURES: tuple[type[BaseException], ...] = (
    LocklyError, ProtoError, *BLEAK_RETRY_EXCEPTIONS,
)
"""Everything a status read can raise that means "ask again later".

A read is safe to repeat, so every background poller treats each of these
the same way: record it and carry on. `LocklyError` is the lock refusing or
the link being down, `ProtoError` a reply that would not parse, and bleak's
set a write that failed -- which on a held link is followed by the disconnect
callback that owns recovery. Three pollers once caught three different
subsets of this, and whatever a poller missed killed its task with a
traceback in the Home Assistant log and nothing in the logs file.
"""

CONNECT_FAILURES: tuple[type[BaseException], ...] = (NotConnected, *BLEAK_RETRY_EXCEPTIONS)
"""Everything a connect can raise that means the radio did not get the lock."""
