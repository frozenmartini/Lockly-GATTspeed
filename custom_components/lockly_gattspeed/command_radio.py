"""The Radio sensor's sentence: which radio carried a lock or unlock command,
what the command was, how it ended, and how long it took.

One line per command we send, written when the command ends (owner,
2026-11-17, rework #38, in place of the Hub sensor): the radio first, then the
command, then the time from the command being asked to the lock's answer.

    Proxy by the door · Unlock · 0.3 s
    Proxy by the door · Unlock refused · 1.2 s
    Proxy by the door · Lock jammed · 4.0 s
    Proxy by the door · Unlock, no answer · 60 s
    Unlock · could not connect · 60 s

Pure: no Home Assistant, no clock, no link. The caller says which radio (its
short name, already without an address), which command, the word the command
ended on, and the seconds; `line` turns that into the sensor's record, or
None when the command ends in a way that shows nothing (it was skipped,
replaced by a newer press, found the bolt already there, or the integration
was stopping).
"""

from __future__ import annotations

from typing import Any

SUCCESS = "success"
REFUSED = "refused"
JAMMED = "jammed"
NO_ANSWER = "no_answer"
COULD_NOT_CONNECT = "could_not_connect"

RESULTS: dict[str, str] = {
    # The lock answered success: the motor's own word, and an unlock press
    # that read the bolt unlocked after a frame with no readable answer.
    "accepted": SUCCESS,
    "unlocked_by_read": SUCCESS,
    # Connected, and the lock answered no.
    "rejected": REFUSED,
    "refused": REFUSED,
    "credentials_rejected": REFUSED,
    "credential": REFUSED,
    "credential_sign_in": REFUSED,
    # Connected, and a lock answered that it could not finish.
    "jammed": JAMMED,
    # The frame left and no readable answer came back.
    "unknown": NO_ANSWER,
    "no_answer": NO_ANSWER,
    # Nothing was sent.
    "expired": COULD_NOT_CONNECT,
    "not_sent": COULD_NOT_CONNECT,
    "failed": COULD_NOT_CONNECT,
}
"""The word a command ended on -> its result. A word not here shows nothing:
`skipped` and `skipped:<why>`, `replaced`, `unlocked` (the bolt found unlocked
by something else), `locked_since`, `stopping`, and `error` (an unexpected
failure, which the logs files already carry)."""

STATE_MAX = 255
"""Home Assistant's limit on a state's length."""


def seconds_text(seconds: float) -> str:
    """One decimal under 10 s (`0.3 s`), whole seconds from 10 s (`60 s`)."""
    tenths = round(max(seconds, 0.0), 1)
    if tenths < 10:
        return f"{tenths:.1f} s"
    return f"{round(seconds):d} s"


def line(radio: str | None, lock: bool, outcome: str | None,
         seconds: float) -> dict[str, Any] | None:
    """The sensor's record for one command, or None when it shows nothing.

    `radio` is the radio's short name, or None when the command never reached
    a radio; a command that could not connect names no radio whatever is
    passed. `lock` is the command (lock or unlock), `outcome` the word it
    ended on (`RESULTS`), `seconds` from the command being asked to the
    lock's answer, or to the end of trying."""
    result = RESULTS.get(outcome or "")
    if result is None:
        return None
    command = "Lock" if lock else "Unlock"
    when = seconds_text(seconds)
    if result == COULD_NOT_CONNECT:
        radio = None
    said = {
        SUCCESS: command,
        REFUSED: f"{command} refused",
        JAMMED: f"{command} jammed",
        NO_ANSWER: f"{command}, no answer",
        COULD_NOT_CONNECT: f"{command} · could not connect",
    }[result]
    parts = [radio] if radio else []
    parts += [said, when]
    return {
        "state": " · ".join(parts)[:STATE_MAX],
        "radio": radio or None,
        "command": "lock" if lock else "unlock",
        "result": result,
        "seconds": round(max(seconds, 0.0), 1),
    }
