"""Each phone's Learned Away Radio: the inside radio that hears the phone
most strongly just before it goes away, learned, never set (Step A, RA-30).
Pure: no Home Assistant, no clock of its own.

**What it is for.** When a phone walks out, the inside radio nearest the way
out is the last to lose it, so its let-go is the slowest. That radio lets go
at a smaller fall than the others (`paddock_crossings`, RA-34). Which radio
it is differs from one house to the next and from one phone to the next, so
it is learned per phone, never named.

**How it is learned.** At each change of the phone to away (`note`), the
recorder hands each inside radio's highest `max3` of the 10 s before it, the
door's Sidecar left out. The strongest of them is noted. A radio that is the
strongest on `AWAY_RADIO_RUN` aways in a row becomes the phone's Learned Away
Radio, and another radio replaces it only by being the strongest on as many
aways in a row. An away with no reading at all (the silence away: nothing
heard the phone for minutes) notes nothing: it neither counts nor breaks a
run. Nothing is learned at the start: each phone's first aways teach it.

**The key.** A radio is its stage name. A renamed radio is a new radio and is
learned again; two radios of one name are one.

Storage keys phones by `phone_id`; the records name a phone by its Paddock
name, and one with no name (removed from the Paddock) as `unnamed phone N`.
No key, no phone address and no `phone_id` is ever written to a logs file.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .paddock_connect_gates import is_number
from .paddock_readings import rounded

AWAY_RADIO_RUN = 3
"""Aways in a row a radio must be the strongest on to become the phone's
Learned Away Radio, or to replace the one learned (owner: "3 aways in a
row")."""


def _radio(value: Any) -> str | None:
    """A saved radio name, or None for nothing or anything that is not one."""
    return value if isinstance(value, str) and value else None


class AwayRadioLearner:
    """Every phone's Learned Away Radio, its candidate and the candidate's run.

    `log(event, **fields)` writes the logs records; `on_change()` is called
    after every away noted and at `forget()`, so the Paddock can keep it and
    save it. `names` maps `phone_id` to the Paddock's name, for the records;
    `note` keeps it current."""

    def __init__(self, log: Callable[..., None],
                 saved: dict[str, Any] | None = None,
                 on_change: Callable[[], None] | None = None,
                 names: dict[str, str] | None = None) -> None:
        self._log = log
        self.on_change = on_change
        self.names: dict[str, str] = dict(names or {})
        self._kept: dict[str, dict[str, Any]] = {}
        for phone_id, kept in saved.items() if isinstance(saved, dict) else ():
            if not isinstance(phone_id, str) or not isinstance(kept, dict):
                continue
            run = kept.get("run")
            if not (isinstance(run, int) and not isinstance(run, bool) and run >= 0):
                continue
            learned, candidate = _radio(kept.get("learned")), _radio(kept.get("candidate"))
            if candidate is None:
                run = 0
            if learned is None and candidate is None:
                continue
            self._kept[phone_id] = {"learned": learned, "candidate": candidate, "run": run}

    # ── Asked ─────────────────────────────────────────────────────────────

    def _state(self, phone_id: str) -> dict[str, Any]:
        return self._kept.get(phone_id) or {"learned": None, "candidate": None, "run": 0}

    def radio_of(self, phone_id: str) -> str | None:
        """The phone's Learned Away Radio, or None while none is learned."""
        return self._state(phone_id)["learned"]

    def view(self, phone_id: str) -> dict[str, Any]:
        """For the page, read only: the learned `radio` (or None), the
        `candidate` the last aways were strongest at, its `run` of aways in
        a row, and the run a radio `needs` (`AWAY_RADIO_RUN`)."""
        state = self._state(phone_id)
        return {"radio": state["learned"], "candidate": state["candidate"],
                "run": state["run"], "needs": AWAY_RADIO_RUN}

    def _name(self, phone_id: str) -> str:
        """The phone as the records name it: its Paddock name. A phone with
        none (removed from the Paddock, its learning still kept) is
        `unnamed phone N`, N counting the unnamed phones in `phone_id`
        order, so two never share a name and the id is never written."""
        if name := self.names.get(phone_id):
            return name
        unnamed = sorted({p for p in self._kept if not self.names.get(p)} | {phone_id})
        return f"unnamed phone {unnamed.index(phone_id) + 1}"

    def as_record(self) -> dict[str, dict[str, Any]]:
        """Per phone (by its Paddock name): `radio` (the learned one, or
        None), `candidate` and `run`."""
        return {self._name(pid): {"radio": kept["learned"], "candidate": kept["candidate"],
                                  "run": kept["run"]}
                for pid, kept in sorted(self._kept.items())}

    def to_dict(self) -> dict[str, dict[str, Any]]:
        """What is kept across a reload and a restart: per `phone_id`, the
        `learned` radio, the `candidate` and its `run`."""
        return {pid: dict(kept) for pid, kept in sorted(self._kept.items())}

    def _changed(self) -> None:
        if self.on_change is not None:
            self.on_change()

    def forget(self) -> None:
        """Every phone's learning dropped: each learns afresh from its next
        aways. Logged as `away_radio_forgotten` with what was learned."""
        self._log("away_radio_forgotten", phones=self.as_record())
        self._kept.clear()
        self._changed()

    # ── Fed ───────────────────────────────────────────────────────────────

    def note(self, phone_id: str, phone_name: str, strongest: dict[str, float],
             at_utc: Any) -> None:
        """One away of the phone: `strongest` is each inside radio's highest
        `max3` in the 10 s before it, in the stage's order. With none,
        nothing happens. Else the strongest radio (a tie: the first of them
        in that order) is noted (`away_radio_noted`); the strongest on
        `AWAY_RADIO_RUN` aways in a row becomes the learned one
        (`away_radio_learned`). `at_utc` is the away's time; the records
        carry their own."""
        top = {radio: float(v) for radio, v in (strongest or {}).items()
               if isinstance(radio, str) and radio and is_number(v)}
        if not top:
            return
        if phone_name:
            self.names[phone_id] = phone_name
        radio = max(top, key=top.get)
        kept = self._kept.setdefault(phone_id, {"learned": None, "candidate": None, "run": 0})
        if radio == kept["candidate"]:
            kept["run"] += 1
        else:
            kept["candidate"], kept["run"] = radio, 1
        was = kept["learned"]
        if kept["run"] >= AWAY_RADIO_RUN and radio != was:
            kept["learned"] = radio
        name = self._name(phone_id)
        self._log("away_radio_noted", phone=name, radio=radio, max3=rounded(top[radio]),
                  run=kept["run"], learned=kept["learned"])
        if kept["learned"] != was:
            self._log("away_radio_learned", phone=name, radio=kept["learned"], was=was)
        self._changed()
