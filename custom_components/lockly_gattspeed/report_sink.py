"""The Report Log, wired in: one person's sink per lock on the central logger.

The owner's design, 2026-10-07: everything the integration writes goes
through one central logger (`logs.LogHub`); a lock's *Report Log* switch
decides whether that lock's file gets it. This module is the piece between
the two:

- **`ReportSink`**, one per lock entry, registered with the hub. Each record
  from a front whose address is this lock's is offered to the person's file:
  only if `report_events.allowed` lets it in, and only masked
  (`report_mask.Masker`), with every field named like a secret dropped at
  any depth. The Paddock's, a Sidecar card's and the phone feed's fronts
  carry no lock address: they belong to the house or a board
  (`report_events.HOUSE_JOURNALS`), and every lock's file that is on takes
  their listed records (owner's rule, 2026-10-09).
- **The vocabulary** the masking uses, built from what this Home Assistant
  knows: every lock entry's title and name become that lock's label, the
  lock's roster names (the Lockly account's people), Home Assistant's
  people and users, and the Paddock's phones are masked to their first
  letter (a phone's name also in its object-id form).
- **The episode**: started and stopped by the switch, resumed by setup, its
  file's stem and the lock's label kept in the entry's options
  (`CONF_REPORT_EPISODE`, `CONF_REPORT_LABEL`), always merged into them, never
  written over them.
- **`report_started` / `report_resumed` / `report_stopped`**, the file's own
  records, through a front of the `report` journal, so they are refused
  secrets and masked like every other record.

Never fails a setup: whatever goes wrong here is said in Home Assistant's
log, and the lock carries on.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant, callback

from .activity import AUTO_UNLOCK_METHOD, AUTO_USER, HA_METHOD
from .const import (
    CONF_CLOUD_MODEL,
    CONF_DOOR_CONTACT,
    CONF_HUB_KIND,
    CONF_APP_NAME,
    CONF_LOCK_NAME,
    CONF_REPORT_EPISODE,
    CONF_REPORT_LABEL,
    CONF_WIFI_SET_UP,
    DOMAIN,
)
from .logs import _SECRET_KEYS, Logs, logs_hub
from .report_events import HOUSE_JOURNALS, allowed, dropped_fields
from .report_log import REPORTS_DIR, ReportLog, reports_folder, safe_label
from .report_mask import Masker, mask_entity_id, mask_name, slug, without

_LOGGER = logging.getLogger(__name__)

REPORT_FOLDER = f"{DOMAIN}/{REPORTS_DIR}"
"""The folder as the switch shows it: relative to the config folder, so the
attribute names no path of this machine's."""

FALLBACK_MODEL = "Lockly"
"""The label's model when neither the lock nor the account has named one."""

EXEMPT = frozenset({AUTO_USER, HA_METHOD, AUTO_UNLOCK_METHOD,
                    "Home App", "Home Key"})
"""The integration's own words, never masked even where they stand as a
`user` ("Auto") or match a name."""

HELD_MAX = 500
"""Records held at a resume until `report_resumed` is written: the oldest
beyond this are dropped and counted in the header (`held_dropped`)."""

REFUSED = _SECRET_KEYS | frozenset({"beacon", "beacon_uuid", "beacon_major", "beacon_minor",
                                    "phone_id"})
"""Fields never written to a person's file, at any depth: every secret the
central logger refuses (a phone's IRK among them), and a phone's beacon
and its own id, which identify the phone."""

REPORT_KEYS = (CONF_REPORT_EPISODE, CONF_REPORT_LABEL)
"""The Report Log's own option keys, left out of the options a report shows."""

_VERSION: str | None = None


def _read_version() -> str | None:
    """Blocking: the integration's version from its manifest."""
    try:
        manifest = json.loads(
            (Path(__file__).parent / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    version = manifest.get("version") if isinstance(manifest, dict) else None
    return version if isinstance(version, str) else None


async def async_integration_version(hass: HomeAssistant) -> str | None:
    """The manifest's version, read once, off the event loop."""
    global _VERSION
    if _VERSION is None:
        _VERSION = await hass.async_add_executor_job(_read_version)
    return _VERSION


def ha_version() -> str | None:
    """Home Assistant's own version, where its constants carry one."""
    from homeassistant import const as ha_const

    version = getattr(ha_const, "__version__", None)
    return version if isinstance(version, str) else None


def _address_key(address: Any) -> str | None:
    return address.upper() if isinstance(address, str) and address else None


def phone_names(hass: HomeAssistant) -> list[str]:
    """Every Paddock phone's name, for the vocabulary."""
    from .paddock import is_paddock, phones

    try:
        entries = hass.config_entries.async_entries(DOMAIN)
    except Exception:  # noqa: BLE001 - a vocabulary never breaks a record
        return []
    names: list[str] = []
    for entry in entries:
        try:
            if is_paddock(entry):
                names += [s.title for s in phones(entry)
                          if isinstance(getattr(s, "title", None), str)]
        except Exception:  # noqa: BLE001
            continue
    return names


def lock_entries(hass: HomeAssistant) -> list[Any]:
    """Every lock entry of this integration: not the Paddock, not a Sidecar."""
    from .paddock import is_paddock
    from .sidecar_card import is_sidecar_entry

    try:
        entries = hass.config_entries.async_entries(DOMAIN)
    except Exception:  # noqa: BLE001 - a vocabulary never breaks a record
        return []
    return [e for e in entries
            if not is_paddock(e) and not is_sidecar_entry(e)
            and CONF_ADDRESS in getattr(e, "data", {})]


def label_model(link: Any, entry: Any) -> str:
    """The model a label is made from: the lock's own (`caps.model`), else
    the account's, else `FALLBACK_MODEL`; cleaned for a file name."""
    caps = getattr(link, "caps", None) if link is not None else None
    model = getattr(caps, "model", None) or entry.data.get(CONF_CLOUD_MODEL)
    if not isinstance(model, str) or not model.strip():
        model = FALLBACK_MODEL
    return safe_label(model)


def new_label(hass: HomeAssistant, entry: Any, model: str) -> str:
    """`<model>_<n>`, always numbered: the lowest n no other lock entry's
    stored label of that model already holds."""
    taken = re.compile(re.escape(model) + r"_([0-9]+)")
    used = set()
    for other in lock_entries(hass):
        if getattr(other, "entry_id", None) == entry.entry_id:
            continue
        match = taken.fullmatch(str(other.options.get(CONF_REPORT_LABEL) or ""))
        if match:
            used.add(int(match.group(1)))
    number = 1
    while number in used:
        number += 1
    return f"{model}_{number}"


def report_options(options: Any) -> dict[str, Any]:
    """The lock's options for a report's first line: plain values as they
    are, the door contact's entity id masked (its domain kept), anything else
    by its type's name. The Report Log's own keys are left out."""
    shown: dict[str, Any] = {}
    for key, value in dict(options or {}).items():
        if key in REPORT_KEYS:
            continue
        if key == CONF_DOOR_CONTACT:
            shown[key] = mask_entity_id(value) if isinstance(value, str) and value else value
        elif value is None or isinstance(value, (bool, int, float, str)):
            shown[key] = value
        else:
            shown[key] = type(value).__name__
    return shown


class ReportSink:
    """One lock's Report Log on the central logger.

    `note` takes the records of every front whose address is this lock's
    while an episode is open; `async_start`, `async_stop` and
    `async_setup` (a resume) run the episode; `async_detach` lets the file
    go at an unload and leaves the episode in the options for the next
    setup.
    """

    def __init__(self, hass: HomeAssistant, entry: Any) -> None:
        self.hass = hass
        self.entry = entry
        self.address: str = entry.data[CONF_ADDRESS]
        self._key = _address_key(self.address)
        self.link: Any = None
        """The lock's link, once setup has made it: its model, firmware and
        roster names."""
        self.report = ReportLog(hass, reports_folder(hass, DOMAIN),
                                entry.options.get(CONF_REPORT_LABEL) or FALLBACK_MODEL)
        self.logs = Logs(hass, kind=f"report-{self.address.replace(':', '')}",
                         journal="report", address=self.address)
        self._people: frozenset[str] = frozenset()
        self._masker_key: Any = None
        self._masker = Masker(exempt=EXEMPT)
        self._registered = False
        self._detached = False
        self._ending = False
        self._listeners: list[Callable[[], None]] = []
        self.report.on_failed = self._check_failed
        self._header_due = False
        """A resumed episode whose `report_resumed` waits for the link to know
        the lock (2026-10-08): its model, firmware and provenance were null
        when it was written at the resume, before the link had connected."""
        self._held: deque[tuple[str, str, str, dict[str, Any]]] = deque(maxlen=HELD_MAX)
        self._held_dropped = 0
        self._episode_lock = asyncio.Lock()
        """One switch-on or switch-off at a time: the check, the file and the
        options write are one step, so two turn-ons at once make one file and
        a turn-off landing during a turn-on ends what it started (R56-2)."""

    # ── The sink ──────────────────────────────────────────────────────────

    def attach(self, _front: Logs) -> None:
        """Nothing per front: the person's file is per lock."""

    def takes(self, front: Logs) -> bool:
        """This lock's own fronts, and the house's and the boards'."""
        key = _address_key(front.address)
        return key == self._key or (key is None and front.journal in HOUSE_JOURNALS)

    @callback
    def note(self, front: Logs, event: str, t: str, fields: dict[str, Any]) -> None:
        if not self.report.active or not self.takes(front):
            return
        journal = front.journal
        if not journal or not allowed(journal, event, fields):
            return
        if self._header_due and front is not self.logs:
            # Held until `report_resumed` is written, so it stays the first
            # line after a restart.
            if len(self._held) == self._held.maxlen:
                self._held_dropped += 1
            self._held.append((journal, event, t, dict(fields)))
            return
        self.report.note(journal, event, t, self._masked(journal, event, fields))

    def _masked(self, journal: str, event: str, fields: dict[str, Any]) -> Any:
        """A record as a person's file takes it: refused fields dropped at
        any depth, then masked."""
        return self.masker().record(without(fields, REFUSED | dropped_fields(journal, event)))

    async def async_link_ready(self) -> None:
        """The link knows the lock: write a resumed episode's `report_resumed`
        now, with the lock's model, type, firmware and provenance, then the
        records held since the resume, in order. Never raises."""
        if not self._header_due:
            return
        self._header_due = False
        # Never raises: it runs inside the lock's setup, and a diagnostics
        # header must not fail the lock (review 2026-10-08, finding 5). The
        # records held for it are written whatever became of it.
        try:
            header = await self._async_header()
            if self._held_dropped:
                header["held_dropped"] = self._held_dropped
            self.logs("report_resumed", **header)
        except Exception:  # noqa: BLE001 - a report never fails the lock
            _LOGGER.debug("Report Log header not written", exc_info=True)
        held, self._held_dropped = list(self._held), 0
        self._held.clear()
        try:
            if not self.report.active:
                return
            for journal, event, t, fields in held:
                self.report.note(journal, event, t, self._masked(journal, event, fields))
        except Exception:  # noqa: BLE001 - a report never fails the lock
            _LOGGER.debug("Report Log held records not written", exc_info=True)

    async def async_flush(self, front: Logs | None = None, *,
                          executor: bool = False) -> None:
        """At Home Assistant's stop (every writer) or a front's own flush."""
        if front is None or self.takes(front):
            await self.report.async_flush(executor=executor)

    async def async_close_front(self, front: Logs) -> None:
        """A front of this lock, or of the house, closing: its last records
        go to the file now."""
        if self.takes(front):
            await self.report.async_flush()

    # ── The masking ───────────────────────────────────────────────────────

    def masker(self) -> Masker:
        """The masking for this record, rebuilt only when the words change."""
        vocab, exempt = self.vocabulary()
        slugs = {s: mask_name(s) for name in phone_names(self.hass)
                 if name not in exempt and (s := slug(name))}
        key = (tuple(sorted(vocab.items())), exempt, tuple(sorted(slugs.items())))
        if key != self._masker_key:
            self._masker = Masker(vocab, exempt, slugs)
            self._masker_key = key
        return self._masker

    def vocabulary(self) -> tuple[dict[str, str], frozenset[str]]:
        """word -> what it becomes, and the words never masked.

        People first (Home Assistant's, the Paddock's phones, then the
        lock's roster), each to its first letter; then every lock's title
        and name to that lock's label, which win over a person of the same
        name. Model names are exempt, so a lock named after its model still
        shows its model."""
        vocab: dict[str, str] = {}
        exempt = set(EXEMPT)
        for name in self._people:
            vocab[name] = mask_name(name)
        for name in phone_names(self.hass):
            vocab[name] = mask_name(name)
        store = getattr(self.link, "user_names_store", None) if self.link else None
        for first, last in dict(getattr(store, "people", None) or {}).values():
            for name in (first, last, f"{first} {last}".strip()):
                if name:
                    vocab[name] = mask_name(name)
        # The labels of the lock's PINs, fingerprints, eBadges and RFID cards
        # (rework #51, #54).
        creds = getattr(self.link, "credential_names_store", None) if self.link else None
        for table in dict(getattr(creds, "tables", None) or {}).values():
            for first, last, _alt in table.values():
                for name in (first, last, f"{first} {last}".strip()):
                    if name:
                        vocab[name] = mask_name(name)
        # The names typed on the lock's Logbook page, and every name a slot
        # showed before (rework #108).
        edits = getattr(self.link, "name_edits", None) if self.link else None
        all_names = getattr(edits, "all_names", None)
        for name in (all_names() if callable(all_names) else ()):
            if name:
                vocab[name] = mask_name(name)
        caps = getattr(self.link, "caps", None) if self.link else None
        if isinstance(getattr(caps, "model", None), str):
            exempt.add(caps.model)
        for other in lock_entries(self.hass):
            label = other.options.get(CONF_REPORT_LABEL)
            model = other.data.get(CONF_CLOUD_MODEL)
            if isinstance(model, str) and model:
                exempt.add(model)
            for word in (getattr(other, "title", None), other.data.get(CONF_LOCK_NAME),
                         other.data.get(CONF_APP_NAME)):
                if isinstance(word, str) and word.strip():
                    vocab[word] = label if isinstance(label, str) and label else mask_name(word)
        # This lock's own names, whatever Home Assistant lists: the link's
        # errors carry its name ("Front Door is not connected"), which a card
        # renamed by hand does not change (nothing reloads), so after such a
        # rename that name is no entry's title (leak scan, 2026-10-07). A
        # names sync renames the link to the app name (`lock_name.py`), which
        # is in `CONF_APP_NAME` from that moment.
        own_label = self.label
        for word in (getattr(self.entry, "title", None),
                     self.entry.data.get(CONF_LOCK_NAME),
                     self.entry.data.get(CONF_APP_NAME),
                     getattr(self.link, "name", None) if self.link else None):
            if isinstance(word, str) and word.strip():
                vocab[word] = own_label or mask_name(word)
        return vocab, frozenset(exempt)

    async def async_refresh_people(self) -> None:
        """Home Assistant's people and users, for the vocabulary. Read at each
        start and resume; a failure leaves the last ones in place."""
        names: set[str] = set()
        auth = getattr(self.hass, "auth", None)
        if auth is not None:
            try:
                for user in await auth.async_get_users():
                    if user.name and not user.system_generated:
                        names.add(user.name)
            except Exception:  # noqa: BLE001 - a vocabulary never breaks a report
                _LOGGER.debug("Report Log: could not read the users", exc_info=True)
        async_all = getattr(getattr(self.hass, "states", None), "async_all", None)
        if callable(async_all):
            try:
                for state in async_all("person"):
                    name = state.attributes.get("friendly_name")
                    if isinstance(name, str) and name:
                        names.add(name)
            except Exception:  # noqa: BLE001
                _LOGGER.debug("Report Log: could not read the people", exc_info=True)
        self._people = frozenset(names)

    # ── The episode ───────────────────────────────────────────────────────

    @callback
    def add_listener(self, update: Callable[[], None]) -> Callable[[], None]:
        """Call `update` when the episode ends by itself (the switch's state);
        returns the call that removes it."""
        self._listeners.append(update)
        return lambda: self._listeners.remove(update) if update in self._listeners else None

    @callback
    def _check_failed(self) -> None:
        """A file that stopped taking lines ends its episode, once: the
        switch shows off rather than on and writing nothing (owner,
        2026-10-08)."""
        if self.report.failed and not self._ending and not self._detached:
            self._ending = True
            self.hass.async_create_task(
                self._async_end_failed(), "lockly_gattspeed report log failed")

    async def _async_end_failed(self) -> None:
        try:
            async with self._episode_lock:
                if not self.report.failed or self._detached:
                    return
                _LOGGER.warning("Report Log for %s stopped: its file could not be written",
                                self.label or "a lock")
                try:
                    await self.report.async_stop()
                finally:
                    self._drop_episode()
        finally:
            self._ending = False

    @callback
    def _drop_episode(self) -> None:
        """Take the episode out of the options, merged; the switch shows off."""
        if CONF_REPORT_EPISODE in self.entry.options:
            self.hass.config_entries.async_update_entry(
                self.entry, options={k: v for k, v in self.entry.options.items()
                                     if k != CONF_REPORT_EPISODE})
        for update in list(self._listeners):
            try:
                update()
            except Exception:  # noqa: BLE001 - a report never breaks the lock
                _LOGGER.debug("Report Log listener failed", exc_info=True)

    @property
    def episode(self) -> str | None:
        """The episode the options carry: on, as the switch shows it."""
        stem = self.entry.options.get(CONF_REPORT_EPISODE)
        return stem if isinstance(stem, str) and stem else None

    @property
    def label(self) -> str | None:
        label = self.entry.options.get(CONF_REPORT_LABEL)
        return label if isinstance(label, str) and label else None

    async def async_setup(self) -> None:
        """At setup, before its first record: join the hub, and carry on an
        episode the options hold. Never raises."""
        if not self._registered:
            logs_hub(self.hass).add_sink(self)
            self._registered = True
        stem = self.episode
        if stem is None:
            return
        try:
            await self.async_refresh_people()
            await async_integration_version(self.hass)  # the header, read now
            await self.report.async_resume(stem)
        except Exception as err:  # noqa: BLE001 - a report never fails the lock
            # The episode ends, so the switch shows off: on and writing
            # nothing would lose the person's next reproduction (owner,
            # 2026-10-08). Turning it on again starts a new file,
            # or says why it cannot.
            _LOGGER.warning("Report Log for %s could not carry on, so it was "
                            "switched off: %s: %s",
                            self.label or "a lock", type(err).__name__, err)
            self._drop_episode()
            return
        # `report_resumed` waits for the link (`async_link_ready`): written
        # here it carried null `lock_type`, `firmware` and `provenance`.
        self._header_due = True

    async def async_start(self) -> str:
        """The switch on: a label if the lock has none yet, a new file, and
        both kept in the options, merged into them. Already writing one, it
        carries on in it: a second turn-on (an automation, a double tap, two
        at once) must not cut the capture in two."""
        async with self._episode_lock:
            stem = self.episode
            if self._detached:
                # Queued behind a switch-off while the lock unloaded: the
                # sink is off the hub, so a file opened now would capture
                # nothing. The switch comes back off (owner, 2026-10-08).
                return stem
            if stem is not None and self.report.active:
                return stem
            label = self.label
            if label is None:
                # Claimed in the options before the first await: another
                # lock of the same model switched on in the same call picks
                # its number from what the others hold (R56-1).
                label = new_label(self.hass, self.entry,
                                  label_model(self.link, self.entry))
                self.hass.config_entries.async_update_entry(
                    self.entry, options={**self.entry.options,
                                         CONF_REPORT_LABEL: label})
            self.report.label = safe_label(label)
            await self.async_refresh_people()
            # Read before the file goes live, so `report_started` follows the
            # attach with no await between: no live record lands ahead of the
            # file's first line.
            await async_integration_version(self.hass)
            stem = await self.report.async_start()
            self.hass.config_entries.async_update_entry(
                self.entry, options={**self.entry.options,
                                     CONF_REPORT_LABEL: label,
                                     CONF_REPORT_EPISODE: stem})
            self.logs("report_started", **await self._async_header())
            return stem

    async def async_stop(self) -> None:
        """The switch off: the last line, the file let go, the episode taken
        out of the options. The label stays, for good. After a turn-on still
        under way, never during it."""
        async with self._episode_lock:
            if self.report.active:
                self.logs("report_stopped", label=self.label)
            try:
                await self.report.async_stop()
            finally:
                if CONF_REPORT_EPISODE in self.entry.options:
                    self.hass.config_entries.async_update_entry(
                        self.entry, options={k: v for k, v in self.entry.options.items()
                                             if k != CONF_REPORT_EPISODE})

    async def async_detach(self) -> None:
        """An unload or a failed setup: leave the hub and let the file go,
        keeping the episode in the options for the next setup. Once."""
        if self._detached:
            return
        # Set first, so a switch-on still queued finds it and opens nothing;
        # the work then waits for a switch action under way.
        self._detached = True
        async with self._episode_lock:
            try:
                # A setup that failed before the link knew the lock: the
                # header with what is known, then what was held.
                await self.async_link_ready()
            except Exception:  # noqa: BLE001
                _LOGGER.debug("Report Log header not written", exc_info=True)
            try:
                if self.logs.written or self.logs._buf:
                    await self.logs.async_close(outcome="unloaded")
            except Exception:  # noqa: BLE001
                _LOGGER.debug("Report Log front did not close", exc_info=True)
            if self._registered:
                logs_hub(self.hass).remove_sink(self)
            await self.report.async_close()

    async def _async_header(self) -> dict[str, Any]:
        """What a report's first line says about the lock and the install."""
        link = self.link
        caps = getattr(link, "caps", None) if link is not None else None
        status = getattr(link, "status", None) if link is not None else None
        data = self.entry.data
        provenance = getattr(caps, "provenance", None)
        return {
            "label": self.label,
            "version": await async_integration_version(self.hass),
            "ha_version": ha_version(),
            "model": getattr(caps, "model", None) or data.get(CONF_CLOUD_MODEL),
            "lock_type": getattr(caps, "lock_type", None),
            "firmware": getattr(status, "firmware", None),
            "provenance": getattr(provenance, "value", provenance),
            "hub_kind": data.get(CONF_HUB_KIND),
            "wifi_set_up": data.get(CONF_WIFI_SET_UP),
            "options": report_options(self.entry.options),
        }


async def async_report_ready(hass: HomeAssistant, entry: Any) -> ReportSink:
    """A lock's Report Log, ready before its setup writes a record: on the
    hub, and carrying on the episode its options hold. Never raises."""
    sink = ReportSink(hass, entry)
    await sink.async_setup()
    return sink
