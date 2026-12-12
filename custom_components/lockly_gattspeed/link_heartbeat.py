"""The lock's heartbeat, as the link holds it (Step W3, owner 2026-10-16).

The heartbeat itself is `lock_heartbeat.py`: every radio's copy of the lock's
advert as it arrives, one packet counted once, a silence written when it starts
and when it ends. This part of `LocklyLink` (taken in as a base class; the
connection object is in `link.py`) only makes it, starts it and stops it.
Setup starts it before the first connect, for every lock
(`__init__.py`); the entry's unload and `async_stop` stop it.

`heartbeat` is None until it is started. Tests may set it to a stand-in.

Starting it also registers the link's listener for the advert's record
(`link_advert.py`, Step C, AR-19), once per heartbeat object; stopping it
undoes that, so a heartbeat started again is registered again.

**Nothing here sends anything to the lock, connects, retries or reads the
lock.** The heartbeat hears what the radios receive.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .lock_heartbeat import Heartbeat


class HeartbeatMixin:
    """The link's heartbeat: made and started once, stopped at the end."""

    def _init_heartbeat(self) -> None:
        """The state this part owns (one call in `LocklyLink.__init__`)."""
        self.heartbeat: Heartbeat | None = None
        """The lock's heartbeat, or None before `start_heartbeat`."""
        self._advert_listened: tuple[Any, Callable[[], None]] | None = None
        """The heartbeat the advert's listener is on, and its undo
        (`link_heartbeat.py`)."""

    def start_heartbeat(self) -> Heartbeat:
        """Make the heartbeat if there is none, and start it. Twice is once."""
        heartbeat = self.heartbeat
        if heartbeat is None:
            heartbeat = Heartbeat(self.hass, self.address, self.logs, lambda: self.connected)
            self.heartbeat = heartbeat
        listened = self._advert_listened
        if listened is None or listened[0] is not heartbeat:
            self._advert_listened = (heartbeat, heartbeat.record_listen(self.advert_record_heard))
        heartbeat.start()
        return heartbeat

    def stop_heartbeat(self) -> None:
        """Stop the heartbeat; nothing if there is none. Twice is once."""
        listened = self._advert_listened
        if listened is not None:
            self._advert_listened = None
            listened[1]()
        heartbeat = self.heartbeat
        if heartbeat is not None:
            heartbeat.stop()
