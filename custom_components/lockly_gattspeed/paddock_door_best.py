"""How loud each phone reads at each door's Sidecar when it comes in:
learned, never set (Step AP, owner 2026-11-01). Pure: no Home Assistant, no
clock of its own.

**What it is for.** A board on a door hears a phone very differently from
one house to the next -- the board's place, the door, the pocket the phone is
in. A fixed level would fit one house. What is learned instead is this
phone's own reading at this board at the moment it came in through the door,
and the unlock press then fires a set margin under it.

**How it is learned.** At an arrival -- the phone stepping in, its door's own
board hearing it, the door opening -- the presses take the strongest `max3`
that board read of the phone within `DOOR_BEST_WINDOW_S` either side of the
opening, and hand it here (`note`). Nothing else teaches: never a phone that
was home, never another door's board.

**The result.** Per phone per board: the last `DOOR_BEST_KEEP` arrivals'
bests, oldest first, each with its UTC time. The learned best is their
median, used once at least `DOOR_BEST_MIN` are kept; below that, None: the
phone gets no connect press and no unlock press at that board (RB-11, RC-14),
and its L out crossing gate there never opens (RA-12). A moved board or a
changed carry is followed within a week or so of arrivals as the old ones age
out.

The best is kept per `phone_id`, and a phone added to the Paddock gets a new
one, even under an old phone's name: a replaced phone learns from nothing.

Storage keys phones by `phone_id` and boards by source, as the presses do;
the records name a phone by its Paddock name, and one with no name (removed
from the Paddock) as `unnamed phone N`. No key, no phone address and no
`phone_id` is ever written to a logs file.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from statistics import median as _median
from typing import Any

from .paddock_readings import rounded

DOOR_BEST_KEEP = 8
"""Arrivals remembered per phone per board; the oldest drops off."""

DOOR_BEST_MIN = 2
"""The fewest arrivals kept before the learned best is used (owner: "until a
phone has a couple of arrivals at that door, today's 12 dB climb stays").
The climb fallback that quote names is gone: below this count there is no
press at all (module docstring). Adjustable in development as `door_best_min` (`paddock_press_tuning`)."""

DOOR_BEST_WINDOW_S = 5.0
"""Either side of the door's opening: the readings an arrival's best is the
strongest of. The presses' window; one number, kept here."""


def _at(value: Any) -> str:
    """A UTC time as written in storage: ISO text."""
    iso = getattr(value, "isoformat", None)
    return iso() if callable(iso) else str(value)


class DoorBestLearner:
    """Every phone's learned best at every door board.

    `log(event, **fields)` writes the logs records; `on_change()` is called
    after every arrival learned and at `forget()`, so the Paddock can keep
    it and save it. `names` maps `phone_id` to the Paddock's name, for the
    records; `note` keeps it current. `tuning`, when set, is the Paddock's
    `PressTuning`: `door_best_min` is read from it at each question."""

    def __init__(self, log: Callable[..., None],
                 saved: dict[str, Any] | None = None,
                 on_change: Callable[[], None] | None = None,
                 names: dict[str, str] | None = None) -> None:
        self._log = log
        self.on_change = on_change
        self.names: dict[str, str] = dict(names or {})
        self.tuning: Any = None
        self._kept: dict[str, dict[str, deque[tuple[str, float]]]] = {}
        for phone_id, boards in saved.items() if isinstance(saved, dict) else ():
            if not isinstance(phone_id, str) or not isinstance(boards, dict):
                continue
            for board, arrivals in boards.items():
                if not isinstance(board, str) or not isinstance(arrivals, list):
                    continue
                kept = [(a[0], float(a[1])) for a in arrivals
                        if isinstance(a, (list, tuple)) and len(a) == 2
                        and isinstance(a[0], str)
                        and isinstance(a[1], (int, float)) and not isinstance(a[1], bool)]
                if kept:
                    self._kept.setdefault(phone_id, {})[board] = deque(
                        kept, maxlen=DOOR_BEST_KEEP)

    # ── Asked ─────────────────────────────────────────────────────────────

    def min_count(self) -> int:
        """Arrivals needed before the best is used: `door_best_min` from the
        tuning when it is set, else `DOOR_BEST_MIN`."""
        # Imported here: `paddock_press_tuning` imports this module's constants.
        from .paddock_press_tuning import number_in_force
        return int(number_in_force(self.tuning, "door_best_min"))

    def _queue(self, phone_id: str, board: str) -> deque[tuple[str, float]] | None:
        return (self._kept.get(phone_id) or {}).get(board)

    def count(self, phone_id: str, board: str) -> int:
        kept = self._queue(phone_id, board)
        return 0 if kept is None else len(kept)

    def arrivals(self, phone_id: str, board: str) -> list[tuple[str, float]]:
        """The kept `(at UTC, best)` arrivals, oldest first, newest last."""
        kept = self._queue(phone_id, board)
        return [] if kept is None else list(kept)

    def median(self, phone_id: str, board: str) -> float | None:
        """The median of what is kept, used or not; None with nothing kept."""
        kept = self._queue(phone_id, board)
        return None if not kept else float(_median(b for _at, b in kept))

    def best(self, phone_id: str, board: str) -> float | None:
        """The learned best: the median once `min_count()` arrivals are kept,
        else None (the presses' fallback applies)."""
        if self.count(phone_id, board) < self.min_count():
            return None
        return self.median(phone_id, board)

    def _name(self, phone_id: str) -> str:
        """The phone as the records name it: its Paddock name. A phone with
        none (removed from the Paddock, its arrivals still kept) is
        `unnamed phone N`, N counting the unnamed phones in `phone_id`
        order, so two never share a name and the id is never written."""
        if name := self.names.get(phone_id):
            return name
        unnamed = sorted({p for p in self._kept if not self.names.get(p)} | {phone_id})
        return f"unnamed phone {unnamed.index(phone_id) + 1}"

    def as_record(self) -> dict[str, dict[str, dict[str, Any]]]:
        """Per phone (by its Paddock name) per board: `median`, `count` and
        `arrivals` (`[at, best]`, oldest first)."""
        return {self._name(pid): {board: {"median": rounded(self.median(pid, board)),
                                          "count": len(kept),
                                          "arrivals": [[at, rounded(b)] for at, b in kept]}
                                  for board, kept in sorted(boards.items())}
                for pid, boards in sorted(self._kept.items())}

    def to_dict(self) -> dict[str, dict[str, list[list[Any]]]]:
        """What is kept across a reload and a restart: per `phone_id` per
        board, the arrivals in order (the oldest first, so they age out as
        they would have)."""
        return {pid: {board: [[at, b] for at, b in kept]
                      for board, kept in sorted(boards.items())}
                for pid, boards in sorted(self._kept.items())}

    def _changed(self) -> None:
        if self.on_change is not None:
            self.on_change()

    def forget(self) -> None:
        """Every phone's arrivals dropped: each learns afresh. Logged as
        `door_best_forgotten` with what was learned."""
        self._log("door_best_forgotten", phones=self.as_record())
        self._kept.clear()
        self._changed()

    # ── Fed ───────────────────────────────────────────────────────────────

    def note(self, phone_id: str, phone_name: str, board: str, best: float,
             at_utc: Any) -> float | None:
        """One arrival: `best` is the strongest `max3` the door's own board
        read of the phone within `DOOR_BEST_WINDOW_S` of the opening, at
        `at_utc`. Kept, logged as `door_best_learned`, and told. Returns the
        learned best now (None below `min_count()`)."""
        if phone_name:
            self.names[phone_id] = phone_name
        kept = self._kept.setdefault(phone_id, {}).setdefault(
            board, deque(maxlen=DOOR_BEST_KEEP))
        was = self.median(phone_id, board)
        kept.append((_at(at_utc), float(best)))
        now = self.median(phone_id, board)
        used = len(kept) >= self.min_count()
        self._log("door_best_learned", phone=self._name(phone_id), board=board,
                  best=rounded(float(best)), median=rounded(now),
                  count=len(kept), was=rounded(was), used=used)
        self._changed()
        return now if used else None
