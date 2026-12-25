"""The Paddock and the locks: a phone's press at a door, and the locks' log
records.

`_act_at_door` takes a phone's press by signal at a door's board (Auto
Unlock's connect, or its unlock) to the lock on that board's card, after the
Auto Unlock guard and the controller have judged it once more.
`_follow_lock_records` hands each loaded lock's decoded log records to the
crossing recorder, gives each lock's link the namer for its hand-made rows,
and tells the Paddock when a lock's bolt goes from locked to unlocked.

Moved here from `paddock.py` word for word (rework #89). The link family never
imports the Paddock: this module reaches each lock through its config entry.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN
from .logs import Logs
from .paddock_doors import _door_card_of
from .paddock_kinds import is_lock

if TYPE_CHECKING:
    from .paddock import Phone


def door_lock(hass: HomeAssistant, board: str) -> tuple[str | None, Any]:
    """A door board's canonical source, and the lock on that board's card
    (its *Lock*, `watched()`), or None for either: the lock a press at that
    board would act on. One helper for `_act_at_door` and the presses'
    hand-over to the automation trigger (`paddock._press_handover`, plan
    2026-12-11, 2.3)."""
    from .auto_unlock_guard import canonical_source

    source = canonical_source(board)
    if source is None:
        return None, None
    card = _door_card_of(hass, source)
    data = getattr(card, "runtime_data", None) if card is not None else None
    watched = getattr(data, "watched", None)
    return source, (watched() if callable(watched) else None)


@callback
def _act_at_door(hass: HomeAssistant, logs: Logs, phone: Phone, action: str,
                 board: str, controller: Any = None, presses: Any = None) -> None:
    """A phone's press by signal at a door board, its switch on (owner,
    2026-10-03): `connect` is Auto Unlock's first step, holding the door
    lock's link (owner, 2026-10-09), `unlock` starts one Auto Unlock -- its
    attempts are the link's (2026-10-13). The lock is the card's
    (*Lock*).

    `presses` (the phone's `ArrivalPresses`) hears how an unlock ended
    through `unlock_done(board, outcome)` -- `unlocked` or `stop:not_locked`
    uses the phone's pass (one unlock per connect press), a refusal here or
    any other stop leaves it -- and its Auto Unlock switch is
    asked before each retry (`still_wanted`). Closing its controller also
    stops retries: after a Paddock reload this switch belongs to the old
    runtime and cannot report a change to the replacement switch.

    Step G: `board` must be the board's canonical source; the press is
    judged again by the one predicate (`auto_unlock_guard.auto_unlock_reason`)
    with the lock it would act on, and by the controller's admission for
    that very lock, right before the link is asked -- a refusal is
    `sent: False` with `why` the reason, and nothing is scheduled. Both link
    methods are named the board. `sent: True` means dispatched to the link,
    whose own records say what it did: never that the bolt moved."""
    from .auto_unlock_guard import auto_unlock_reason

    def ended(outcome: str) -> None:
        if action == "unlock" and presses is not None:
            presses.unlock_done(board, outcome)

    source, lock = door_lock(hass, board)
    if source is None:
        logs("auto_press", phone=phone.name, action=action, board=board, sent=False,
             why="not_a_source")
        ended("stop:not_a_source")
        return
    entry = hass.config_entries.async_get_entry(lock.entry_id) if lock is not None else None
    link = getattr(getattr(entry, "runtime_data", None), "link", None)
    if link is None:
        why = "no_lock" if lock is None else "lock_not_loaded"
        logs("auto_press", phone=phone.name, action=action, board=board, sent=False, why=why)
        ended(f"stop:{why}")
        return
    reason = auto_unlock_reason(hass, lock.address, source)
    if reason is None and controller is not None:
        reason = controller.dispatch_reason(source, lock.entry_id)
    if reason is not None:
        logs("auto_press", phone=phone.name, action=action, board=board, lock=lock.title,
             sent=False, why=reason)
        ended(f"stop:{reason}")
        return
    logs("auto_press", phone=phone.name, action=action, board=board, lock=lock.title,
         sent=True, outcome="dispatched")
    if action == "connect":
        job = link.async_auto_unlock_connect(phone.name, sidecar=source)
    else:
        job = link.async_auto_unlock(
            phone.name, sidecar=source, on_result=ended,
            still_wanted=(lambda: bool(presses.auto_unlock)
                          and (controller is None or not controller.closed))
                         if presses is not None else None)
    hass.async_create_background_task(job, f"lockly_gattspeed auto {action} {phone.name}")


def _follow_lock_records(hass: HomeAssistant, crossings: Any, logs: Logs,
                         on_unlock: Callable[[str], None] | None = None
                         ) -> tuple[Callable[[], None], Callable[[], None]]:
    """Every loaded lock's decoded log records go to the recorder, reduced to
    what may be written: who and how, never a code.

    Returns `follow`, to be called at setup and then on every pass, and
    `unfollow` for the unload. `follow` registers on any lock link it has not
    seen: the locks set up alongside the Paddock, so at its setup a lock is
    usually still connecting and has no link to follow yet (2026-09-28, the
    first two records on the house had no lock-log hint for that reason), and
    a lock reloaded later has a new link. Each registration is logged once as
    `crossing_lock_followed`.

    **The namer seam (Steps N2, W5).** Beside each registration the lock's link
    is handed a `paddock_names.HearingNamer` for its hand-made rows (thumbturn,
    key, Home Key tap and the lock buttons: `activity.hand_named_type`; `set_row_namer`),
    taken back at `unfollow` and when the lock's link is replaced. Every
    `follow` (the Paddock's pass) tells that lock's held rows to look again:
    whether their hearing window has closed is checked there, with no timer of
    their own. The link family never imports the Paddock.

    **The bolt's unlock (owner, 2026-11-16).** With `on_unlock`, each lock's
    link is also listened to (`register_callback`, the entities' own
    subscription): when the bolt it shows goes from locked to unlocked, by
    whatever told the link (a push, a read, an Apple Home announcement, our
    own command), `on_unlock(lock id)` is called once. The first look at a
    link tells nothing: when it unlocked is not known. Nothing is read from
    or sent to the lock.
    """
    from homeassistant.components import bluetooth

    from .activity import bolt_locked, describe
    from .paddock_names import HearingNamer

    followed: dict[str, tuple[Any, Callable[[], None], Any]] = {}

    def _give_namer(link: Any, lock_id: str) -> Any:
        if not hasattr(link, "set_row_namer"):
            return None
        namer = HearingNamer(lock_id, crossings, bluetooth.MONOTONIC_TIME,
                             user_names=lambda: getattr(link, "user_names", None) or {})
        link.set_row_namer(namer)
        return namer

    def _take_namer(link: Any, namer: Any) -> None:
        if namer is None:
            return
        try:
            if getattr(link, "_row_namer", None) is namer:
                link.set_row_namer(None)
        finally:
            namer.close()

    shown: dict[str, bool | None] = {}
    read: dict[str, bool | None] = {}

    def _bolt(link: Any, lock_id: str, first: bool = False) -> None:
        try:
            # The bolt shown is the lock entity's own rule (`lock.py`
            # `is_locked`): the commanded direction while one is assumed,
            # else the last reading. Keep the two the same.
            assumed = getattr(link, "assumed_locked", None)
            now_read = getattr(link, "locked_now", None)
            locked = assumed if assumed is not None else now_read
            before, read_before = shown.get(lock_id), read.get(lock_id)
            shown[lock_id], read[lock_id] = locked, now_read
            # Our accepted unlock, or the bolt as read moving to unlocked. An
            # accepted lock that did not land -- the assumed lock falling back
            # to a reading that never said locked -- is no unlock (review
            # 2026-11-17 #4).
            moved = assumed is False or (read_before is not False and now_read is False)
            if (not first and before is True and locked is False and moved
                    and on_unlock is not None):
                on_unlock(lock_id)
        except Exception as err:  # noqa: BLE001 - never the link's problem
            logs("crossing_recorder_failed", where="bolt", error=type(err).__name__)

    def _listen(link: Any, lock_id: str) -> Callable[[], None]:
        cancel = link.add_activity_listener(
            lambda act, link=link, lock_id=lock_id: _record(act, link, lock_id))
        if on_unlock is None or not hasattr(link, "register_callback"):
            return cancel
        shown.pop(lock_id, None)
        read.pop(lock_id, None)
        _bolt(link, lock_id, first=True)
        cancel_bolt = link.register_callback(lambda: _bolt(link, lock_id))

        def cancel_both() -> None:
            cancel()
            cancel_bolt()
        return cancel_both

    def _record(act: Any, link: Any, lock_id: str) -> None:
        try:
            ours = link.sent_by_us(act)
            user, method = describe(act.open_type, act.pwd_id, act.event_name,
                                    link.user_names, ours=ours,
                                    presser=link.pressed_by(act.event_id),
                                    credentials=getattr(link, "credential_names", None))
            crossings.activity(lock_id, {
                "event_id": act.event_id, "open_type": act.open_type,
                "when_utc": act.when_utc, "pulled_at": act.pulled_at,
                "user": user, "method": method, "ours": ours,
                "moves_bolt": bolt_locked(act.open_type) is not None,
                "unlocks": bolt_locked(act.open_type) is False})
        except Exception as err:  # noqa: BLE001 - never the link's problem
            logs("crossing_recorder_failed", where="record", error=type(err).__name__)

    def follow() -> None:
        for entry in hass.config_entries.async_entries(DOMAIN):
            if not is_lock(entry):
                continue
            link = getattr(getattr(entry, "runtime_data", None), "link", None)
            if link is None or not hasattr(link, "add_activity_listener"):
                continue
            known = followed.get(entry.entry_id)
            if known is not None and known[0] is link:
                continue
            if known is not None:
                known[1]()  # the lock was reloaded: the old link is gone
                _take_namer(known[0], known[2])
            cancel = _listen(link, entry.entry_id)
            followed[entry.entry_id] = (link, cancel, _give_namer(link, entry.entry_id))
            logs("crossing_lock_followed", lock=entry.title,
                 reloaded=known is not None)
        # The Paddock's pass: held rows check whether their hearing window
        # has closed (N2-16, W5).
        for _link, _cancel, namer in list(followed.values()):
            if namer is not None:
                namer.notify("pass")

    def unfollow() -> None:
        for link, cancel, namer in followed.values():
            cancel()
            _take_namer(link, namer)
        followed.clear()

    return follow, unfollow
