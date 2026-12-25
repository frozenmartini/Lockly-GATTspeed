"""The Sidecar's and the Paddock's pages of the config flow: their creation,
**Add Sidecar** and *Pair phone with Sidecar*.

Part of the config flow (`config_flow.py`), kept in a file of its own. It holds
what runs only where the development overlay is available (Step G): the two
steps that give the house a Paddock and the Sidecar card (created with its
first board), **Add Sidecar**, which puts another board on the card, and the
sub-entry flow that adds a phone to the Paddock from the Sidecar card. Each
Sidecar step refuses with `not_enabled` otherwise, before anything is
discovered, paired, shown, saved or started.

`SidecarSetupMixin` is a base class of `LocklyGattspeedConfigFlow`, not a flow of
its own: Home Assistant finds a step by its name on the flow it made, and
`async_step_sidecar` and `async_step_paddock` are found there. It uses only what
Home Assistant's `ConfigFlow` gives it, and none of the lock flow's own state.
`config_flow.py` binds `SidecarSetupMixin` (its base), `SidecarBoardFlow`,
`SidecarPhoneFlow` and `SUBENTRY_SIDECAR_PHONE`, which it lists as the Sidecar
card's sub-entry flows, and the two answers `_async_enabled` and `_enabled`,
which it reads too.
"""

from __future__ import annotations

import asyncio
import uuid
from types import MappingProxyType
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigFlowResult,
    ConfigSubentry,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector

from .paddock import (
    CONF_BEACON,
    CONF_BEACON_MAJOR,
    CONF_BEACON_MINOR,
    CONF_IRK,
    CONF_KIND,
    CONF_PHONE_ID,
    PADDOCK_KIND,
    PADDOCK_TITLE,
    PADDOCK_UNIQUE_ID,
    SUBENTRY_PHONE,
    irk_for_address,
    name_error,
    paddock_entry,
    parse_beacon_uuid,
    phones,
    tracked,
)
from .sidecar import Sidecar, SidecarError, find_sidecars
from .sidecar_card import (
    CONF_SIDECAR_SOURCE,
    ENROLL_DONE,
    ENROLL_GAP_S,
    ENROLL_WINDOW_S,
    SIDECAR_KIND,
    SIDECAR_TITLE,
    SIDECAR_UNIQUE_ID,
    SUBENTRY_BOARD,
    boards,
    card_boards,
    is_sidecar_entry,
)


NOT_ENABLED = "not_enabled"
"""The abort reason of every Paddock or Sidecar route in an installation without
the development overlay (`translations`: `config` and the Sidecar's *Pair phone
with Sidecar* carry it)."""


async def _async_enabled(hass: HomeAssistant) -> bool:
    """Whether the held-back features (the Paddock, the Sidecar's card and their
    phone flows) are available in this installation: the development overlay is
    present and valid. Awaits the loader's answer off the event loop first
    (`async_held_back_ready`), so a flow's first step never imports."""
    from . import async_held_back_ready  # noqa: PLC0415 -- the package's own, found at the call

    return await async_held_back_ready(hass)


def _enabled() -> bool:
    """The same answer, with nothing awaited: for a listing that cannot wait, and
    for the last check before a flow commits something. `False` while the loader
    has not answered, which fails closed."""
    from . import held_back_ready  # noqa: PLC0415 -- the package's own, found at the call

    return held_back_ready()


async def _async_refusal(flow: Any) -> Any:
    """`None` where the held-back features are available; otherwise the flow's
    own `not_enabled` abort, to be returned **before** anything is discovered,
    paired, shown, saved or started."""
    if await _async_enabled(flow.hass):
        return None
    return flow.async_abort(reason=NOT_ENABLED)


def _refusal(flow: Any) -> Any:
    """`_async_refusal` for the last step before a flow commits: the answer is
    already settled by the step that began it, so nothing is awaited."""
    if _enabled():
        return None
    return flow.async_abort(reason=NOT_ENABLED)


def _beacon_number_fields(major: int | None, minor: int | None) -> dict[Any, Any]:
    """An iBeacon's major and minor, each optional: empty matches any value.
    Suggested, not defaults, so a cleared box stays cleared."""
    number = vol.All(vol.Coerce(int), vol.Range(min=0, max=65535))
    return {
        vol.Optional(CONF_BEACON_MAJOR, description={"suggested_value": major}): number,
        vol.Optional(CONF_BEACON_MINOR, description={"suggested_value": minor}): number,
    }


SUBENTRY_SIDECAR_PHONE = "sidecar_phone"
"""*Pair phone with Sidecar* (*Add phone* until 2026-12-14) on the Sidecar card. It
files the phone into the Paddock, so it never creates a sub-entry of this type:
the flow ends by saying where the phone went."""
BOARD = "board"
"""The board field: the board to put on the card (its source), or the board
to pair a phone through (its sub-entry id)."""


def _board_label(board: Sidecar) -> str:
    """A board in a list, with "(not answering right now)" while offline."""
    return board.name if board.available else f"{board.name} (not answering right now)"


def _boards_form(boards_: dict[str, Sidecar]) -> vol.Schema:
    """The form that picks a board to put on the card."""
    return vol.Schema({
        vol.Required(BOARD): vol.In({source: _board_label(board)
                                     for source, board in boards_.items()}),
    })


def _boards_not_on_card(hass: HomeAssistant) -> dict[str, Sidecar]:
    """Boards with the Sidecar firmware that are not on the Sidecar card yet.
    A board with an old card of its own counts as not on it: adding it moves
    its entities to the Sidecar card."""
    taken = {board.data.get(CONF_SIDECAR_SOURCE) for board in boards(hass)}
    return {s.source: s for s in find_sidecars(hass) if s.source not in taken}


class SidecarBoardFlow(ConfigSubentryFlow):
    """**Add Sidecar** on the Sidecar card: puts another board on the card,
    as a sub-entry (`SUBENTRY_BOARD`). The board is picked from those with
    the Sidecar firmware that are not on the card yet; Home Assistant refuses
    a second board with the same source (`already_configured`). The card
    reloads with it (`sidecar_card._async_boards_changed`)."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        if (refused := await _async_refusal(self)) is not None:
            return refused
        found = _boards_not_on_card(self.hass)
        if not found:
            return self.async_abort(reason="no_sidecars")
        if user_input is not None and user_input.get(BOARD) in found:
            if (refused := _refusal(self)) is not None:
                return refused
            board = found[user_input[BOARD]]
            return self.async_create_entry(
                title=board.name, data={CONF_SIDECAR_SOURCE: board.source},
                unique_id=board.source)
        return self.async_show_form(step_id="user", data_schema=_boards_form(found))
WHICH = "which"
"""The "which phone is this?" field of a Sidecar's *Pair phone with Sidecar*."""
WHICH_NEW = "new"
"""Its first choice: a new phone."""

ENROLL_FAILED_REASONS = {
    "no_irk": "no_irk",
    "failed": "pairing_failed",
    "timed_out": "timed_out",
    "cancelled": "timed_out",
    "board_offline": "board_offline",
}


def _beacon_taken(others: list[Any], uuid_: bytes, major: int | None,
                  minor: int | None) -> bool:
    """One of `others` (the Paddock's phones) already answers to this beacon.
    Two phones may share a UUID only when their major and minor tell them
    apart."""
    for other in others:
        if other.data.get(CONF_BEACON) != uuid_.hex():
            continue
        theirs = (other.data.get(CONF_BEACON_MAJOR), other.data.get(CONF_BEACON_MINOR))
        if all(a is None or b is None or a == b for a, b in zip((major, minor), theirs)):
            return True
    return False


class SidecarPhoneFlow(ConfigSubentryFlow):
    """*Pair phone with Sidecar* on a GATTspeed Sidecar's row, the one way to add a phone
    to the Paddock (owner, 2026-11-17, #30). Its first page asks which kind
    of phone: "Merge into the other add phone add flow. Options to choose
    Apple device or android in front page."

    **Apple device** (owner, 2026-09-28): the whole flow, from pairing the
    phone with the board to the phone being in the Paddock. One naming step,
    asked once before pairing and never again after it, with the same check
    against the Paddock's names. Name the phone; the board advertises under a
    fresh name for two minutes; the person taps it in the iPhone's Settings
    -> Bluetooth and pairs; the board hands back the phone's IRK and keeps
    nothing. The key must resolve the address the phone paired from, or it
    is refused. It is never shown, and never logged.

    **Android** (owner, 2026-09-28 -- not tested on a phone: this house has
    no Android): by the iBeacon the Home Assistant Companion app's BLE
    Transmitter sends. The board is not asked anything.

    **Which board** (owner, 2026-12-20): the flow is one button on the
    Sidecar card. With several boards, the Apple path asks first which board
    the phone pairs through; with one it takes that board. The Android path
    needs no board.

    Either way the phone is filed in the Paddock. Removing a phone is Home
    Assistant's own **Delete** on its row; a phone's key or beacon cannot be
    changed: delete the phone and add it again.

    **Which phone is this?** (owner, 2026-12-12): when the Paddock already
    lists phones with no key (added with *Add phone* on its row, for their
    notifications), the naming page asks first whether this is one of them.
    The key or beacon is then saved onto that phone, keeping its name and its
    notification rules, and no phone is added. "A new phone" is today's."""

    def __init__(self) -> None:
        self._name = ""
        self._picked: str | None = None
        """The key-less phone picked at "which phone is this?", by its
        sub-entry id; None for a new phone."""
        self._advertised = ""
        self._task: asyncio.Task | None = None
        self._result: dict[str, Any] = {}
        self._board: str | None = None
        """The board picked to pair through, by its sub-entry id; None until
        one is (the Apple path) or for the Android path."""

    def _cards(self) -> dict[str, Any]:
        """The card's boards' cards (`SidecarCard`), by sub-entry id, in the
        card's order."""
        entry = self._get_entry()
        if not is_sidecar_entry(entry):
            return {}
        return {board.subentry_id: card for board in card_boards(entry)
                if (card := board.runtime_data) is not None}

    def _card(self) -> Any:
        """The board's card the phone pairs through: the one picked, else the
        card's only board's; None with several and none picked."""
        cards = self._cards()
        if self._board is not None:
            return cards.get(self._board)
        return next(iter(cards.values())) if len(cards) == 1 else None

    def _logs(self) -> Any:
        """Where this flow's records go: the board's logs file; with no
        board picked among several (an Android phone), the Paddock's; with
        neither, nowhere."""
        if (card := self._card()) is not None:
            return card.logs
        logs = getattr(getattr(self._paddock(), "runtime_data", None), "logs", None)
        return logs if logs is not None else (lambda *_args, **_fields: None)

    def _paddock(self) -> Any:
        return paddock_entry(self.hass)

    @staticmethod
    def _keyless(paddock: Any) -> list[Any]:
        """The Paddock's phones with no key: the ones "which phone is this?"
        offers."""
        return [p for p in phones(paddock) if not tracked(p)]

    @staticmethod
    def _which_field(keyless: list[Any], shown: dict[str, Any]) -> dict[Any, Any]:
        """The "which phone is this?" field, first on the form; none with no
        key-less phone."""
        if not keyless:
            return {}
        return {vol.Required(WHICH, default=shown.get(WHICH, WHICH_NEW)): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[selector.SelectOptionDict(value=WHICH_NEW, label="A new phone"),
                         *(selector.SelectOptionDict(value=p.subentry_id, label=p.title)
                           for p in keyless)],
                mode=selector.SelectSelectorMode.LIST))}

    def _picked_phone(self, paddock: Any) -> Any:
        """The phone picked, read again from the Paddock: None when it is gone
        or has a key by now."""
        sub = (getattr(paddock, "subentries", None) or {}).get(self._picked)
        return None if sub is None or tracked(sub) else sub

    def _picked_changed(self) -> SubentryFlowResult:
        self._logs()("sidecar_phone_refused", reason="picked_changed")
        return self.async_abort(reason="phone_changed")

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """The first page: an Apple device or an Android phone."""
        if (refused := await _async_refusal(self)) is not None:
            return refused
        if self._paddock() is None:
            return self.async_abort(reason="no_paddock")
        return self.async_show_menu(step_id="user", menu_options=["apple", "android"])

    async def async_step_apple(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Name the phone, then pair it through the board."""
        # First of everything: the board's pairing window is opened below.
        if (refused := await _async_refusal(self)) is not None:
            return refused
        paddock_entry = self._paddock()
        if paddock_entry is None:
            return self.async_abort(reason="no_paddock")
        if self._board is None and len(cards := self._cards()) > 1:
            if not any(c.online for c in cards.values()):
                return self.async_abort(reason="board_offline")
            return await self.async_step_board()
        card = self._card()
        if card is None or not card.online:
            return self.async_abort(reason="board_offline")
        if not card.can("lockly_enroll_start"):
            return self.async_abort(reason="needs_reflash")
        errors: dict[str, str] = {}
        keyless = self._keyless(paddock_entry)
        if user_input is not None:
            picked = user_input.get(WHICH, WHICH_NEW)
            if picked != WHICH_NEW:
                self._picked = picked
                if (sub := self._picked_phone(paddock_entry)) is None:
                    return self._picked_changed()
                name, error = sub.title, None
            else:
                self._picked = None
                name = str(user_input.get(CONF_NAME) or "").strip()
                error = name_error(name, [p.title for p in phones(paddock_entry)])
            if error is None:
                try:
                    self._advertised = await card.async_enroll_start()
                except SidecarError as err:
                    return self.async_abort(
                        reason="board_busy" if "busy" in str(err) else "pairing_not_started",
                        description_placeholders={"error": str(err)})
                self._name = name
                return await self.async_step_pairing()
            errors[CONF_NAME] = error
        shown = user_input or {}
        name_key = vol.Optional if keyless else vol.Required
        return self.async_show_form(
            step_id="apple",
            data_schema=vol.Schema({
                **self._which_field(keyless, shown),
                name_key(CONF_NAME, default=shown.get(CONF_NAME, "")): str}),
            errors=errors,
            description_placeholders={"minutes": str(ENROLL_WINDOW_S // 60)},
        )

    async def async_step_board(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Which board the Apple device pairs through, when the card has more
        than one. An offline one is listed as not answering."""
        if (refused := await _async_refusal(self)) is not None:
            return refused
        cards = self._cards()
        if user_input is not None and user_input.get(BOARD) in cards:
            self._board = user_input[BOARD]
            return await self.async_step_apple()
        return self.async_show_form(
            step_id="board",
            data_schema=vol.Schema({vol.Required(BOARD): vol.In({
                subentry_id: card.name if card.online
                else f"{card.name} (not answering right now)"
                for subentry_id, card in cards.items()})}))

    async def async_step_android(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """An Android phone, by the iBeacon its Companion app sends, filed in
        the Paddock as a paired phone is (`async_step_finish`)."""
        if (refused := await _async_refusal(self)) is not None:
            return refused
        paddock_entry = self._paddock()
        if paddock_entry is None:
            return self.async_abort(reason="no_paddock")
        errors: dict[str, str] = {}
        keyless = self._keyless(paddock_entry)
        if user_input is not None:
            others = phones(paddock_entry)
            picked = user_input.get(WHICH, WHICH_NEW)
            sub = None
            if picked != WHICH_NEW:
                self._picked = picked
                if (sub := self._picked_phone(paddock_entry)) is None:
                    return self._picked_changed()
                name = sub.title
            else:
                self._picked = None
                name = str(user_input.get(CONF_NAME) or "").strip()
                if (error := name_error(name, [p.title for p in others])) is not None:
                    errors[CONF_NAME] = error
            uuid_ = parse_beacon_uuid(user_input[CONF_BEACON])
            major = user_input.get(CONF_BEACON_MAJOR)
            minor = user_input.get(CONF_BEACON_MINOR)
            if uuid_ is None:
                errors[CONF_BEACON] = "beacon_not_valid"
            elif _beacon_taken(others, uuid_, major, minor):
                errors[CONF_BEACON] = "beacon_taken"
            if not errors:
                if (refused := _refusal(self)) is not None:
                    return refused
                beacon: dict[str, Any] = {CONF_BEACON: uuid_.hex()}
                for key, value in ((CONF_BEACON_MAJOR, major), (CONF_BEACON_MINOR, minor)):
                    if value is not None:
                        beacon[key] = value
                if sub is not None:
                    # Saved onto the phone picked: its name, id and rules kept.
                    self.hass.config_entries.async_update_subentry(
                        paddock_entry, sub, data={**sub.data, **beacon})
                    self._logs()("sidecar_phone_added", phone=name, joined=True)
                    return self.async_abort(reason="android_phone_added",
                                            description_placeholders={"name": name})
                data = {**beacon, CONF_PHONE_ID: uuid.uuid4().hex}
                self.hass.config_entries.async_add_subentry(paddock_entry, ConfigSubentry(
                    data=MappingProxyType(data), subentry_type=SUBENTRY_PHONE,
                    title=name, unique_id=None))
                self._logs()("sidecar_phone_added", phone=name)
                return self.async_abort(reason="android_phone_added",
                                        description_placeholders={"name": name})
        shown = user_input or {}
        return self.async_show_form(
            step_id="android",
            # The name and the two numbers are kept on a retry; the UUID never is.
            data_schema=vol.Schema({
                **self._which_field(keyless, shown),
                (vol.Optional if keyless else vol.Required)(
                    CONF_NAME, default=shown.get(CONF_NAME, "")): str,
                vol.Required(CONF_BEACON): str,
                **_beacon_number_fields(shown.get(CONF_BEACON_MAJOR),
                                        shown.get(CONF_BEACON_MINOR)),
            }),
            errors=errors,
        )

    async def async_step_pairing(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        if (refused := await _async_refusal(self)) is not None:
            return refused
        if self._task is None:
            self._task = self.hass.async_create_task(self._async_wait())
        if not self._task.done():
            return self.async_show_progress(
                step_id="pairing", progress_action="pairing", progress_task=self._task,
                description_placeholders={"board": self._advertised,
                                          "minutes": str(ENROLL_WINDOW_S // 60)})
        return self.async_show_progress_done(next_step_id="finish")

    async def _async_wait(self) -> None:
        """Ask the board until the window has an answer. A board that stops
        answering for longer than the window is told to close it."""
        if not _enabled():
            # The step that started this settled the answer; nothing asks the
            # board for anything where it is no.
            self._result = {"state": NOT_ENABLED}
            return
        card = self._card()
        if card is None:
            # The board's card went between the pages: the card is reloading
            # (a board added or deleted) or the board was deleted.
            self._result = {"state": "board_offline"}
            return
        loop = asyncio.get_running_loop()
        deadline = loop.time() + ENROLL_WINDOW_S + 15
        while loop.time() < deadline:
            body = await card.async_enroll_wait()
            if body.get("state") in (*ENROLL_DONE, "board_offline"):
                self._result = body
                return
            await asyncio.sleep(ENROLL_GAP_S)
        await card.async_enroll_cancel()
        self._result = {"state": "timed_out"}

    async def async_step_finish(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        if (refused := await _async_refusal(self)) is not None:
            self._result = {}
            return refused
        result, self._result = self._result, {}
        card = self._card()
        state = result.get("state")
        if state != "captured":
            return self.async_abort(
                reason=ENROLL_FAILED_REASONS.get(state, "pairing_failed"),
                description_placeholders={
                    "board": self._advertised,
                    "reason": f"0x{int(result.get('fail_reason') or 0):02X}"})
        key = irk_for_address(str(result.get("irk") or ""), str(result.get("address") or ""))
        if key is None:
            if card is not None:
                card.logs("sidecar_phone_refused", reason="key_does_not_match_the_phone")
            return self.async_abort(reason="irk_mismatch")
        paddock_entry = self._paddock()
        if paddock_entry is None:
            return self.async_abort(reason="no_paddock")
        if (refused := _refusal(self)) is not None:
            return refused
        for existing in phones(paddock_entry):
            if existing.data.get(CONF_IRK) == key.hex():
                if card is not None:
                    card.logs("sidecar_phone_refused", reason="already_in_paddock")
                return self.async_abort(reason="already_in_paddock",
                                        description_placeholders={"name": existing.title})
        if self._picked is not None:
            # "Which phone is this?" picked a phone already on the list: the
            # key is saved onto it, its name, id and rules kept.
            sub = self._picked_phone(paddock_entry)
            if sub is None:
                return self._picked_changed()
            self.hass.config_entries.async_update_subentry(
                paddock_entry, sub, data={**sub.data, CONF_IRK: key.hex()})
            if card is not None:
                card.logs("sidecar_phone_added", phone=sub.title, joined=True)
            return self.async_abort(reason="phone_added",
                                    description_placeholders={"name": sub.title})
        self.hass.config_entries.async_add_subentry(paddock_entry, ConfigSubentry(
            data=MappingProxyType({CONF_IRK: key.hex(), CONF_PHONE_ID: uuid.uuid4().hex}),
            subentry_type=SUBENTRY_PHONE, title=self._name, unique_id=None))
        if card is not None:
            card.logs("sidecar_phone_added", phone=self._name)
        return self.async_abort(reason="phone_added",
                                description_placeholders={"name": self._name})

    @callback
    def async_remove(self) -> None:
        """Closed before the end: the board's window closes too, rather than
        leaving it open for anyone nearby."""
        if self._task is not None and not self._task.done() and (card := self._card()):
            self.hass.async_create_task(card.async_enroll_cancel())


class SidecarSetupMixin:
    """The config flow's two creation steps beside a lock's: a Paddock
    (`async_step_paddock`, on every install) and the Sidecar card
    (`async_step_sidecar`, held back without the development overlay), with
    the list of boards not on the card yet (`_new_sidecars`). A base class of
    `LocklyGattspeedConfigFlow`; the menu of its `user` step offers them, and
    Home Assistant reaches each by its step name. They call only
    `ConfigFlow`'s own `hass`, `_async_current_ids`, `async_set_unique_id`,
    `_abort_if_unique_id_configured`, `async_create_entry`, `async_abort` and
    `async_show_form`."""

    def _new_sidecars(self) -> dict[str, Sidecar]:
        """Boards with the Sidecar firmware that are not on the Sidecar card."""
        return _boards_not_on_card(self.hass)

    def _sidecar_exists(self) -> bool:
        """The house has its Sidecar card, disabled or ignored too."""
        return SIDECAR_UNIQUE_ID in self._async_current_ids()

    async def async_step_sidecar(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Create the house's one Sidecar card with its first board (owner,
        2026-12-20). Refused while the card exists: the next board is
        added with **Add Sidecar** on it."""
        if (refused := await _async_refusal(self)) is not None:
            return refused
        if self._sidecar_exists():
            return self.async_abort(reason="sidecar_exists")
        found = self._new_sidecars()
        if not found:
            return self.async_abort(reason="no_sidecars")
        if user_input is not None and user_input.get(BOARD) in found:
            board = found[user_input[BOARD]]
            await self.async_set_unique_id(SIDECAR_UNIQUE_ID)
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=SIDECAR_TITLE, data={CONF_KIND: SIDECAR_KIND},
                subentries=[{"subentry_type": SUBENTRY_BOARD, "title": board.name,
                             "data": {CONF_SIDECAR_SOURCE: board.source},
                             "unique_id": board.source}])
        return self.async_show_form(step_id="sidecar", data_schema=_boards_form(found))

    async def async_step_paddock(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Set up the house's Paddock, on every install.

        One per house, refused while one exists, disabled or ignored too:
        phones are added to it afterwards, as sub-entries, with **Add phone**
        on the Paddock's row. Without the development overlay it is the list
        of the home's phones, for their notifications.
        """
        if PADDOCK_UNIQUE_ID in self._async_current_ids():
            return self.async_abort(reason="paddock_exists")
        if user_input is None:
            return self.async_show_form(step_id="paddock")
        await self.async_set_unique_id(PADDOCK_UNIQUE_ID)
        return self.async_create_entry(
            title=PADDOCK_TITLE, data={CONF_KIND: PADDOCK_KIND})
