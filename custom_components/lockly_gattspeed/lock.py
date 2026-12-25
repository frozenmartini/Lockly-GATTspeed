"""The lock entity.

The whole state model in one place:

    press          -> LOCKING / UNLOCKING. An unlock that is tried again
                      keeps UNLOCKING from its first attempt until the
                      attempts end (Step RT, RT-39)
    ACK result=00  -> the **commanded** direction, optimistic; the confirm
                      starts
    no/bad ACK     -> the previous position back; `command_unconfirmed`
                      where the outcome is unknown
    0x94 record    -> the position that record's type says
                      (`activity.bolt_locked`)
    40 s, no record -> command_unconfirmed. The confirm sends nothing; a
                      lock press that was accepted takes the lock-retry spot
                      (Step RT, RT-27), and an unlock was already tried by
                      its press (`link_retry.py`).

`assumed_locked` only ever holds a commanded direction. An ACK means the
command was accepted, never that the bolt arrived -- reading a position out
of one is the bug that published UNLOCKED for a successful LOCK on a real
front door.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.lock import LockEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN, LOCK_SETTINGS, component_subentry_id
from .activity import ActivityRecord, is_visible, last_visible, record_wording
from .command_log import async_describe
from .entity import LocklyEntity
from .link import (
    LOCKING,
    UNLOCKING,
    CommandRejected,
    CredentialError,
    LocklyError,
    NotConnected,
)
from .link_retry import UnlockNotDone
from .models import LocklyGattspeedConfigEntry
from .proto import ProtoError

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LocklyGattspeedConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([LocklyLock(entry.runtime_data.link)],
                       config_subentry_id=component_subentry_id(entry, LOCK_SETTINGS))


class LocklyLock(LocklyEntity, LockEntity):
    """The bolt."""

    _attr_name = None

    def __init__(self, link) -> None:
        super().__init__(link)
        self._attr_unique_id = link.address
        self._kept: ActivityRecord | None = None
        """The newest record a person may see (never a hidden type). `link.activity`
        keeps only the last twenty records, so a long run of hidden ones could
        push the last visible one out of it; this is kept beside it."""

    @property
    def _last_visible(self) -> ActivityRecord | None:
        return last_visible(self._link.activity) or self._kept

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._kept = self._last_visible
        self.async_on_remove(self._link.add_activity_listener(self._on_record))

    @callback
    def _on_record(self, act: ActivityRecord) -> None:
        if is_visible(act):
            self._kept = act

    @property
    def is_locked(self) -> bool | None:
        """The assumed position wins only inside the confirm window.

        `assumed_locked` is the commanded direction -- set at an accepted
        ACK -- and cleared the moment a real
        position lands (a `0x94` record, a status read, a Wi-Fi push), so it
        can never outlive a reading of the bolt.
        """
        if self._link.assumed_locked is not None:
            return self._link.assumed_locked
        # Then the lock's own Apple Home announcement of a change (owner,
        # 2026-09-30): flipped at once, confirmed by the next read of the bolt.
        return self._link.locked_now

    @property
    def is_jammed(self) -> bool:
        """The last lock did not lock the bolt (Step JAM, `link_jam.py`):
        Home Assistant's own Jammed state, which reaches Apple Home through
        the HomeKit Bridge and can start a person's own automation."""
        return self._link.jammed

    @property
    def is_locking(self) -> bool:
        return self._link.transition == LOCKING

    @property
    def is_unlocking(self) -> bool:
        return self._link.transition == UNLOCKING

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """`command_unconfirmed` is the one that matters.

        It means a command was accepted and the bolt never confirmed within
        the budget. The confirm does not resolve that by itself, so it has to
        be visible; a lock press in that state is also handed to the
        lock-retry spot (`lock_retry` below), which sends a new lock.
        """
        attrs: dict[str, Any] = {"command_unconfirmed": self._link.unconfirmed}
        # A lock press that did not succeed, still trying in the auto-lock's
        # spot (Step RT, RT-20): `{id, since, round, by}`, absent otherwise.
        lock_retry = self._link.lock_retry
        if lock_retry is not None:
            attrs["lock_retry"] = lock_retry
        # Who and how, from the newest access-log record (owner, 2026-09-23).
        # `lock_log` is the same sentence as the Logbook row
        # (`activity.describe`); the entity sets no `changed_by`.
        # `user` is the stored name for the record's `pwd_id`, else the slot
        # number, else None where the lock names no one (0xFFFF); a door
        # type (thumbturn, key, Home Key, lock button) is never named by its
        # slot, only by the door's hearing, else None (`activity.user_for`);
        # "Auto" for either auto-lock; for our own command, the Home
        # Assistant person who pressed.
        # `method` is the record's type by name.
        last = self._last_visible
        if last is None:
            attrs.update(lock_log=None, user=None, method=None)
        else:
            # A thumbturn, Home Key or touchscreen-lock row named later from the phone
            # the door's Sidecar heard (Step W5): unnamed at the read, then the
            # name, written when it lands (`row_hold` tells the entities to
            # re-read). Only a row from a read record is named here.
            attrs.update(record_wording(
                last, self._link.user_names, ours=self._link.sent_by_us(last),
                presser=self._link.pressed_by(last.event_id),
                heard_name=self._link.row_name(last.event_id),
                credentials=self._link.credential_names))
        return attrs

    async def async_lock(self, **kwargs: Any) -> None:
        command = await self._command()
        await self._run(lambda: self._link.async_lock(
            pressed_by=self._presser_from(command), command=command))

    async def async_unlock(self, **kwargs: Any) -> None:
        command = await self._command()
        await self._run(lambda: self._link.async_unlock(
            pressed_by=self._presser_from(command), command=command))

    @staticmethod
    def _presser_from(command: dict[str, Any] | None) -> str | None:
        """The person who pressed, from the one user lookup `_command` made:
        a signed-in person's name, and nobody for an automation, a system
        user or an unknown route (review 2026-09-27: it was looked up twice)."""
        if command and command.get("method") == "ha_user":
            return command.get("user") or None
        return None

    async def _command(self) -> dict[str, Any] | None:
        """Who asked and by what route, for the logbook logs file.

        A record of the command, never a condition on it: whatever goes wrong
        here, the command still goes out, with `method: unknown`.
        """
        try:
            return await async_describe(getattr(self, "hass", None),
                                        getattr(self, "_context", None),
                                        self._link.origins)
        except Exception:  # noqa: BLE001 - a logs file must never stop the door
            _LOGGER.debug("could not describe the command's origin", exc_info=True)
            return None

    async def _run(self, action) -> None:
        """Translate link failures into something a user can act on.

        Every branch here reports. **None of them retries** -- trying again
        lives in the link (`link_retry.py`, the lock-retry spot), and this
        method exists partly so no future error handler is tempted to add a
        second retry at the entity layer where it would look harmless.
        """
        try:
            await action()
        except CredentialError as err:
            # A refusal, and a known outcome: the lock checked the frame's
            # codes and did not run the command. Whether anything more is
            # shown or a sign-in opened is the hourly rule's (owner,
            # 2026-10-24); this message only says the command did not run.
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="credentials_rejected",
                translation_placeholders={"error": str(err)},
            ) from err
        except NotConnected as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="not_connected",
                translation_placeholders={"error": str(err)},
            ) from err
        except CommandRejected as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="rejected",
                translation_placeholders={"error": str(err)},
            ) from err
        except UnlockNotDone as err:
            # The unlock's attempts ran out of the press's life (Step RT,
            # RT-31): the count and the last reason, so the person knows it
            # was tried and for how long.
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="unlock_not_done",
                translation_placeholders={
                    "seconds": f"{err.seconds:.0f}",
                    "tries": f"{err.tries} {'try' if err.tries == 1 else 'tries'}",
                    "error": err.reason,
                },
            ) from err
        except LocklyError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="command_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        except ProtoError as err:
            # The frame could not be built, so nothing was sent. A raw
            # traceback out of a service call is not a message.
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="not_sent",
                translation_placeholders={"error": str(err)},
            ) from err
        finally:
            self.async_write_ha_state()
