"""The Radio sensor's line: one per lock or unlock command we send, written
when the command ends (rework #38, owner 2026-11-17). One part of
`LocklyLink`.

Three places say a command ended:

- **`_async_motor`'s `finally`** (`link_motor.py`), where every command try ends: a
  lock press's tries, the Home Assistant auto-lock, each lock-retry round and
  the lock-back. Skipped for a try that belongs to a loop (`attempt.loop`),
  which reports the whole command itself;
- **the unlock press's loop** (`link_retry.py`): one line at its end, with
  the total time;
- **Auto Unlock's loop** (`link_hold.py`): one line when its attempts end.

The radio named is the one holding the link the last frame was built on,
kept on the attempt by the motor (`attempt.radio`), never the link's radio at
the loop's end: a loop's read after a frame with no answer may connect again
through another radio first.

Reads, setup connections and the Auto Unlock connect press make no line. The
line itself is `command_radio.line`; this only keeps it, writes its record
and tells the entities. It never raises into its caller: it sits in the
motor's `finally`.
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import callback

from .command_radio import line
from .link_errors import _LOGGER
from .lock_heartbeat import radio_name


class CommandRadioMixin:
    """The last command's line, for the Radio sensor: `self.command_radio`,
    set up by `_init_command_radio()`, one call in `LocklyLink.__init__`."""

    def _init_command_radio(self) -> None:
        """The state this part owns (one call in `LocklyLink.__init__`)."""
        self.command_radio: dict[str, Any] | None = None
        """The Radio sensor's record (`command_radio.line`): `state`, `radio`,
        `command`, `result`, `seconds`, of the last lock or unlock command we
        sent (`link_command_radio.py`). None until the first command of the
        run; the sensor shows its restored line until then."""

    @callback
    def _note_command_radio(self, lock: bool, outcome: str | None, seconds: float, *,
                            radio: str | None, command_id: str | None) -> None:
        """A command ended on `outcome` after `seconds`: keep its line, write
        its record, tell the entities. `radio`: the radio holding the link its
        last frame was built on (`attempt.radio`, kept by the motor as the try
        ended), or None when no frame was built. A command whose end shows
        nothing (`line` says None) changes nothing."""
        try:
            record = line(radio_name(radio) if radio else None, lock, outcome, seconds)
            if record is None:
                return
            self.command_radio = record
            self.logs("command_radio", command_id=command_id, action=record["command"],
                      result=record["result"], seconds=record["seconds"],
                      radio=record["radio"])
            self._fire()
        except Exception:  # noqa: BLE001 - a sensor line must never stop the door
            _LOGGER.debug("%s: Radio line not written", self.name, exc_info=True)
