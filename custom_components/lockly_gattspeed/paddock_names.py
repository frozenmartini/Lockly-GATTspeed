"""A name for a hand-made lock row, from what the door's Sidecar heard.

The lock records nobody for the thumbturn, a key from outside, a Home Key
tap or a lock button (the touchscreen's, the Lockly logo's), so their rows
read "unlocked by thumbturn", "unlocked by Home Key" or "locked by keypad".
The owner's rule (2026-10-16, Step W5): the row is named by the phone the
door's GATTspeed Sidecar heard strongest round the lock's move, the same for
an unlock and a lock. Crossings name nothing.

- **The moment** is the lock's own stamp for a record read from the lock, or
  the read itself when that came first: the move cannot be later than the
  read that brought it, so a lock whose clock runs ahead is caught (the
  owner, 2026-10-25). For a push row (which carries no stamp of the
  lock's) it is the push's arrival less `PUSH_STAMP_LAG_S`.
- **The name's moment** is `NAME_AFTER_S` after the move; the row waits
  until then. **The window is set by the door's state at that moment**
  (rework #21, owner 2026-11-17): the door open then, from `NAME_OPEN_BEFORE_S`
  before its opening to the moment (`by` `door_open`); not open, the last
  `NAME_LAST_S` up to the moment (`by` `last_10_s`).
- **A phone counts when it was at the door:** the at-door tracker's test
  (`paddock_at_door.test`) over that window -- its loudest Sidecar reading
  at or above its own learned door best at that Sidecar less D, the crossing
  gate's own test and number (`door_best_db_in_force`, the dev number
  `lout_door_best_db`). A phone with no learned door best there does not
  count. The radio behind the door is not read.
- **The person, not the phone** (the owner, 2026-10-25, Step PN): a phone
  whose Paddock name holds one of the lock's stored user names as a whole
  word ("Dana's iPhone" and user 3 "Dana") is shown by that name
  (`person_for`); else by its Paddock name. Phones shown by the same
  stored name count as one, at the louder phone's reading.
- **Everyone who passed is named** (rework #21): one, its name; several,
  the initials of all, loudest first ("D & P"); none, no name.

`name_row` is pure and synchronous: it is handed the readings, the Sidecar's
door and both clocks' values, and decides. It sends, reads and schedules
nothing, and never touches the lock, a radio or a board. `HearingNamer` binds
it to one lock and the Paddock's recorder, whose memory of the readings it
reads (`RING_S`), and carries the Paddock's pass to the lock's held rows.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, timedelta, timezone
from typing import Any

from . import paddock_at_door
from .activity import _fold, bolt_locked, hand_named_type, person_for
from .paddock_crossings import RING_S
from .paddock_gates import GateSettings, door_best_db_in_force
from .paddock_readings import rounded
from .row_hold import Answer

NOT_APPLICABLE = "not_applicable"
WAIT = "wait"
NAME = "name"

NAME_AFTER_S = 2.0
"""The name's moment: this long after the lock's move (the owner,
2026-10-16). The row waits until then, and the door's state then sets the
window."""
NAME_OPEN_BEFORE_S = GateSettings.before_s
"""The door open at the moment: the window starts this long before its
opening, the door crossing gate's own `before_s` (rework #21)."""
NAME_LAST_S = GateSettings.before_s
"""The door not open at the moment: the window is the last this-long up
to it (rework #21, the owner's B)."""
BY_DOOR_OPEN = "door_open"
BY_LAST_10_S = "last_10_s"
PUSH_STAMP_LAG_S = 1.5
"""A push row has no stamp of the lock's, only when the push arrived here;
the lock's move is taken to be this long before that. It is the median time
between the lock's stamp and the push's arrival over the 43 hand-made pushes
of 2026-10-17 to 10-24."""


def initials(names: Sequence[str], everyone: Iterable[str]) -> str:
    """ "D & P"; two letters for a name whose first letter another of the
    Paddock's phones shares ("Da & De")."""
    firsts: dict[str, int] = {}
    for name in {n.strip() for n in everyone if n and n.strip()}:
        key = name[0].casefold()
        firsts[key] = firsts.get(key, 0) + 1
    out = []
    for name in names:
        name = name.strip()
        if not name:
            continue
        shared = firsts.get(name[0].casefold(), 0) > 1
        out.append(name[:2] if shared else name[:1])
    return " & ".join(out)


def _parse_utc(value: str | None) -> datetime | None:
    """An ISO time as an aware datetime in UTC (naive taken as UTC, any other
    offset converted, so every time the namer logs is UTC); None when absent
    or unreadable."""
    if not value:
        return None
    try:
        when = datetime.fromisoformat(value)
    except ValueError:
        return None
    if when.tzinfo is None:
        return when.replace(tzinfo=timezone.utc)
    return when.astimezone(timezone.utc)


def _utc(when: datetime) -> str:
    return when.astimezone(timezone.utc).isoformat(timespec="milliseconds")


def name_row(*, open_type: int | None, when_utc: str | None,
             frame: str | None, ours: str | None, slot_named: bool, door: Any,
             door_readings: Callable[[str], Sequence[tuple[float, float | None]]],
             door_best: Callable[[str], float | None], door_best_db: float,
             phones: Mapping[str, str], phone_names: Iterable[str],
             wall_now: datetime, mono_now: float, pulled_at: str | None = None,
             user_names: Mapping[int, str] | None = None,
             door_open_at: Callable[[float], float | None] | None = None) -> Answer:
    """Which name a record's row carries, or whether to wait for one.

    The record's own fields: its type, slot, stamp (`when_utc`), frame,
    whether it is our own command's (`ours`) and whether its slot already
    names someone (`slot_named`). `door` is the lock's Sidecar door
    (`CrossingRecorder.door_for_lock`), None when it has none.
    `door_readings(phone_id)` gives that door's Sidecar readings of a phone as
    `(time, value)` on the radios' clock, and `door_best(phone_id)` the
    phone's learned door best at that Sidecar (None with none); a phone
    counts when its loudest in the window is at or above that less
    `door_best_db` (D). `door_open_at(t)` is the door's opening if it stood
    open at `t` on the radios' clock, else None (`CrossingRecorder.
    door_open_at`); none given, the door is never open. `phones` is the tracked phones, id
    -> name; `phone_names` every phone's name, for initials. `wall_now` (UTC)
    and `mono_now` (the radios' clock) are read together by the caller.
    `user_names` is the lock's stored user names (user id -> name), which a
    phone's name is matched to (`person_for`); none, every phone is shown by
    its Paddock name."""
    if not hand_named_type(open_type):
        return Answer(NOT_APPLICABLE, reason="type")
    if ours:
        return Answer(NOT_APPLICABLE, reason="ours")
    if slot_named:
        return Answer(NOT_APPLICABLE, reason="slot_named")
    if bolt_locked(open_type) is None:
        return Answer(NOT_APPLICABLE, reason="type")
    stamp = None if frame == "unverified" else _parse_utc(when_utc)
    if stamp is None:
        return Answer(NAME, name=None, reason="no_stamp")
    if door is None:
        return Answer(NOT_APPLICABLE, reason="no_sidecar")

    if frame == "push":
        anchor, placed = stamp - timedelta(seconds=PUSH_STAMP_LAG_S), "push"
    else:
        # The earlier of the stamp and the read (`pulled_at`): a lock whose
        # clock runs ahead stamps the move after the read that brought it.
        read = _parse_utc(pulled_at)
        anchor, placed = (read, "read") if read is not None and read < stamp else (stamp, "stamp")
    a = mono_now - (wall_now - anchor).total_seconds()
    w1 = a + NAME_AFTER_S
    # The door's state at the moment (or now, while the row still waits).
    opened = None if door_open_at is None else door_open_at(min(w1, mono_now))
    if opened is not None:
        w0, by = opened - NAME_OPEN_BEFORE_S, BY_DOOR_OPEN
    else:
        w0, by = w1 - NAME_LAST_S, BY_LAST_10_S
    window: dict[str, Any] = {
        "anchor_at": _utc(anchor),
        "start": _utc(anchor + timedelta(seconds=w0 - a)),
        "end": _utc(anchor + timedelta(seconds=NAME_AFTER_S)),
        "by": by,
    }
    where = {"door": getattr(door, "name", None), "anchor": placed}
    if w0 < mono_now - RING_S:
        return Answer(NAME, name=None, reason="older_than_ring", window=window, **where)

    door_rows = 0
    heard: list[tuple[float, dict[str, Any]]] = []
    for pid, phone in phones.items():
        rows = [(t, v) for t, v in door_readings(pid) if w0 <= t <= w1]
        door_rows += len(rows)
        if paddock_at_door.loudest(rows, w0, w1) is None:
            continue                    # not heard at the Sidecar in the window: left out
        learned = door_best(pid)
        test = paddock_at_door.test(rows, w0, w1, learned, door_best_db)
        best = test["peak"]
        line = test["line"]
        candidate = test["passed"]
        person = person_for(phone, user_names)
        heard.append((best, {"phone": phone, "door_db": rounded(best),
                             "best_db": rounded(learned), "line_db": rounded(line),
                             "candidate": candidate,
                             "user_id": None if person is None else person[1],
                             "_shown": phone if person is None else person[0],
                             "_key": ("phone", pid) if person is None
                             else ("user", _fold(person[0]))}))
    window["door_rows"] = door_rows
    window["door_best_db"] = door_best_db
    heard.sort(key=lambda h: -h[0])     # loudest at the Sidecar first
    # Phones shown by the same stored name are one candidate, at the louder
    # phone's reading (the first, loudest first).
    candidates: list[tuple[float, str, int | None]] = []
    seen: set[tuple[str, str]] = set()
    for best, p in heard:
        key = p.pop("_key")
        shown = p.pop("_shown")
        if p["candidate"] and key not in seen:
            seen.add(key)
            candidates.append((best, shown, p["user_id"]))
    log = {"window": window, "phones": [p for _b, p in heard], **where}

    if mono_now < w1:
        return Answer(WAIT, until=anchor + timedelta(seconds=NAME_AFTER_S),
                      reason="window_open", **log)
    if not candidates:
        return Answer(NAME, name=None, reason="not_at_door" if heard else "no_phone", **log)
    if len(candidates) == 1:
        return Answer(NAME, name=candidates[0][1], user_id=candidates[0][2],
                      names=(candidates[0][1],), **log)
    # Everyone who passed (rework #21): the 6 dB rule went.
    everyone = [person[0] if (person := person_for(n, user_names)) else n for n in phone_names]
    shown = [name for _b, name, _u in candidates]
    return Answer(NAME, name=initials(shown, everyone), names=tuple(shown),
                  reason="several", **log)


class HearingNamer:
    """One lock's namer, handed to its link by the Paddock (`set_row_namer`).

    Called with a record and two facts only the lock side knows: whether the
    record is our own command's and whether its slot already names someone.
    Synchronous and side-effect free: it reads the recorder's memory of the
    readings and both clocks, and decides. `mono` is the radios' clock (the
    one the readings are stamped with). The Paddock calls `notify` on every
    pass, and `close` when it stops following the lock; whoever `listen`s
    (the lock's held rows) looks again then. `user_names` gives the lock's
    shown names, read at every ask so a names sync or a rename on the
    Logbook page counts at once
    (the Paddock hands over the link's, `link.user_names`)."""

    def __init__(self, lock_id: str, recorder: Any, mono: Callable[[], float],
                 phone_names: Callable[[], Iterable[str]] | None = None,
                 user_names: Callable[[], Mapping[int, str]] | None = None) -> None:
        self.lock_id = lock_id
        self._recorder = recorder
        self._mono = mono
        self._phone_names = phone_names or (lambda: recorder.phone_names)
        self._user_names = user_names or (lambda: {})
        self._listeners: list[Callable[[str], None]] = []

    def __call__(self, act: Any, *, ours: str | None, slot_named: bool) -> Answer:
        rec = self._recorder
        door = rec.door_for_lock(self.lock_id)
        wall_now, mono_now = rec.wall(), self._mono()
        best_of = getattr(rec, "door_best_of", None)

        def door_best(pid: str) -> float | None:
            # The crossing gate's own lookup (Step A, RA-40), at the door's
            # Sidecar; one that fails is no best, as at the crossing.
            if best_of is None or door is None:
                return None
            try:
                return best_of(pid, door.source)
            except Exception:  # noqa: BLE001 - no best: the phone does not count
                return None

        return name_row(
            open_type=act.open_type, when_utc=act.when_utc,
            frame=act.frame, ours=ours, slot_named=slot_named, door=door,
            door_readings=lambda pid: rec.door_readings(pid, door),
            door_open_at=None if door is None else (lambda t: rec.door_open_at(door.door, t)),
            door_best=door_best,
            door_best_db=door_best_db_in_force(getattr(rec, "tuning", None)),
            phones=rec.phones,
            phone_names=list(self._phone_names()), wall_now=wall_now, mono_now=mono_now,
            pulled_at=act.pulled_at, user_names=dict(self._user_names()))

    def listen(self, cb: Callable[[str], None]) -> Callable[[], None]:
        self._listeners.append(cb)

        def remove() -> None:
            if cb in self._listeners:
                self._listeners.remove(cb)

        return remove

    def notify(self, why: str) -> None:
        for cb in list(self._listeners):
            cb(why)

    def close(self) -> None:
        """The Paddock no longer follows this lock: held rows go unnamed."""
        self.notify("unfollow")
        self._listeners.clear()
