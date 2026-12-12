"""The Report Log: the file a person turns on to send us logs.

One capture per switch-on of a lock's *Report Log* switch (owner,
2026-10-07). An **episode** is that capture: it starts at the switch-on,
carries on in the same file across a Home Assistant restart or an Options
save, and ends at the switch-off.

- **Names.** `<folder>/report-<label>-<UTC YYYYmmddTHHMMSSZ>.jsonl`, where
  the folder is `<config>/lockly_gattspeed/reports` (beside the config, so an
  update of the integration does not delete it) and the label is the lock's
  model with its number (`PGK728WRHK_1`). The name without `.jsonl` is the
  episode's **stem**: the switch keeps it, and `async_resume` takes it back.
  The name is reserved with `O_CREAT | O_EXCL`, so two episodes started in
  one second take `-2`, `-3`, ... and never share a file.
- **Parts.** Past 8 MB a file goes on in `<stem>_p2.jsonl`, then `_p3`, ...
  A resume appends to the latest part.
- **Lines.** `{"t", "journal", "event", ...fields}`, one JSON object a line.
  This module writes what it is given: the allow-list (`report_events.py`)
  and the masking (`report_mask.py`) are the caller's, and secrets were
  refused before either, at the central logger (`logs.py`).
- **README.txt** beside the files says all this in plain words. It is
  written again at every start and resume, so it follows the integration's
  version.

Every file operation runs in the executor; the writer is `logs.JsonlWriter`,
whose handle is opened there at the start and kept open.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant, callback

from .logs import MAX_BYTES, JsonlWriter

REPORTS_DIR = "reports"
"""The folder's name inside `<config>/lockly_gattspeed/`."""

PART_BYTES = MAX_BYTES
"""A file goes on in its next part once it has reached this size."""

README_NAME = "README.txt"

ISSUES_URL = "https://github.com/frozenmartini/Lockly-GATTspeed/issues"

MAX_SAME_SECOND = 1000
"""How many episodes one second may hold before a start gives up."""

_LABEL_UNSAFE = re.compile(r"[^A-Za-z0-9_-]+")
_STEM = re.compile(r"report-[A-Za-z0-9_-]+")
_FIXED = ("t", "journal", "event")

README_TEXT = f"""\
Lockly GATTspeed: Report Log files
==================================

What these files are
--------------------
Each file here is one capture from a lock's "Report Log" switch, on the
lock's page in Home Assistant. Turning the switch on starts a new file, and
turning it off ends it. A Home Assistant restart while the switch is on
carries on in the same file. A file that grows past 8 MB goes on in a second
part, ending "_p2", then "_p3", and so on.

A file's name is report-<lock>-<time>.jsonl: the lock as its model and a
number (for example PGK728WRHK_1), and the time the switch was turned on, in
UTC.

Nothing is sent anywhere. The files stay on your Home Assistant until you
delete them.

What each line holds
--------------------
One record a line, in JSON. Every line starts with:

  "t"        when it happened, in UTC, to the millisecond
  "journal"  which part of the integration wrote it (below)
  "event"    what happened

and then that event's own fields.

The journals
------------
  report           the start of each capture and each carry-on after a
                   restart (the lock's model, firmware, hub, options and
                   versions), and its end at the switch-off
  link             the lock's connection, its status, the commands sent and
                   how the lock answered, the door and the auto-lock
  logbook          who or what sent each lock or unlock (a dashboard, an
                   automation, Apple Home, ...), and the Logbook rows
  hktrigger        locks that can pair with Apple Home, paired or not: the
                   lock's Apple Home broadcast and the reads it set off
  config-flow      setup and Options: the test connection to the lock
  cloud-enrolment  signing in to the Lockly account at setup: what it
                   found, never the codes
  cloud-names      reading the names of the lock's users from the Lockly
                   account
  paddock          who is home: each phone coming and going, each door
                   crossing and how it was judged, the arrival presses
                   (Auto Unlock and its connect press). It belongs to the house,
                   so every lock's file that is on takes it
  sidecar          a GATTspeed Sidecar board: its status, its locks, and
                   adding a phone to it. Every lock's file takes it
  phonefeed        each phone's signal at a Sidecar board, every second
                   while it hears the phone. Every lock's file takes it

What is hidden
--------------
  - People's names keep their first letter, and every other letter becomes
    x: "Mary" is written "Mxxx". So do your phones' names.
  - Home Assistant entity ids keep their kind and hide the rest the same
    way: binary_sensor.bedroom_door is written binary_sensor.bxxxxxx_dxxx.
  - Bluetooth addresses, the lock's and the radios', keep their first two
    and last two characters: AC:xx:xx:xx:xx:1E.
  - The lock is named by its model and a number, never by the name you gave
    it.
  - Network addresses in error messages: an IP address keeps its first
    number (192.x.x.x), a home host name its ending (mxxxxx.local), an
    e-mail address its first letters (jxxx@exxxxxx.cxx).
  - Codes, keys, passwords and tokens are never written at all, nor a
    phone's identity key (IRK) or beacon ID.

What is not hidden
------------------
  - The times the door was used: the file is a timeline. With the Paddock
    set up, so are the times each phone came and went.
  - The names you gave your Bluetooth radios (for example "Kitchen proxy").

GitHub issues are public. Read the file before you post it if either of
these matters to you.

How to use it
-------------
  1. Turn the lock's Report Log switch on.
  2. Use the lock until the problem happens.
  3. Turn the switch off.
  4. Open an issue at {ISSUES_URL}
     say what happened and when, and attach the file (every part, if it has
     more than one).
"""


def reports_folder(hass: HomeAssistant, domain: str = "lockly_gattspeed") -> Path:
    """`<config>/lockly_gattspeed/reports`: a string join, no I/O."""
    return Path(hass.config.path(domain, REPORTS_DIR))


def safe_label(label: str) -> str:
    """The label as it may stand in a file name: letters, digits, `_` and
    `-` only, so no label can reach outside the folder."""
    return _LABEL_UNSAFE.sub("_", label).strip("_") or "lock"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _part_number(stem: str, name: str) -> int | None:
    """1 for `<stem>.jsonl`, N for `<stem>_pN.jsonl`, `None` for anything
    else -- including another episode whose stem starts with this one."""
    match = re.fullmatch(re.escape(stem) + r"(?:_p([0-9]+))?\.jsonl", name)
    if match is None:
        return None
    return int(match.group(1)) if match.group(1) else 1


def _part_path(folder: Path, stem: str, number: int) -> Path:
    return folder / (f"{stem}.jsonl" if number == 1 else f"{stem}_p{number}.jsonl")


def _parts(folder: Path, stem: str) -> list[int]:
    """Blocking. The part numbers of this episode on disk, in order."""
    try:
        names = os.listdir(folder)
    except FileNotFoundError:
        return []
    return sorted(n for name in names if (n := _part_number(stem, name)) is not None)


def _write_readme(folder: Path) -> None:
    """Blocking. README.txt beside the files, written again every time."""
    (folder / README_NAME).write_text(README_TEXT, encoding="utf-8")


def _reserve(folder: Path, base: str) -> str:
    """Blocking. The first free stem from `base`, `base-2`, `base-3`, ...,
    its file created with `O_CREAT | O_EXCL` so no other start can take it.
    A stem with any part on disk is passed over, even if its first part is
    gone."""
    folder.mkdir(parents=True, exist_ok=True)
    _write_readme(folder)
    for n in range(1, MAX_SAME_SECOND + 1):
        stem = base if n == 1 else f"{base}-{n}"
        if _parts(folder, stem):
            continue
        try:
            fd = os.open(_part_path(folder, stem, 1),
                         os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            continue
        os.close(fd)
        return stem
    raise FileExistsError(f"no free report name for {base}")


def _latest_part(folder: Path, stem: str) -> Path:
    """Blocking. The episode's latest part, for a resume. A file deleted by
    hand is started again under its first name."""
    folder.mkdir(parents=True, exist_ok=True)
    _write_readme(folder)
    parts = _parts(folder, stem)
    return _part_path(folder, stem, parts[-1] if parts else 1)


def roll_parts(path: Path, size: int) -> Path | None:
    """The Report Log's roll: at `PART_BYTES`, go on in the next part
    (`<stem>_p2.jsonl`, `_p3`, ...), passing over any part already there.
    Called by the writer in the executor."""
    if size < PART_BYTES:
        return None
    match = re.fullmatch(r"(.+?)(?:_p([0-9]+))?", path.stem)
    stem, number = match.group(1), int(match.group(2) or 1)
    candidate = _part_path(path.parent, stem, number + 1)
    while candidate.exists():
        number += 1
        candidate = _part_path(path.parent, stem, number + 1)
    return candidate


class ReportLog:
    """One lock's Report Log.

    `async_start()` begins an episode and returns its stem;
    `async_resume(stem)` re-attaches to one (after a restart or a reload);
    `async_stop()` ends it; `async_close()` lets the file go without ending
    it, for an unload. `note()` writes one line while an episode is open.

    `stem` is the episode's, kept from start or resume until `async_stop`
    (an `async_close` keeps it); `active` is whether lines are being written
    now; `path` is the part being written, or the last one written.
    """

    def __init__(self, hass: HomeAssistant, folder: Path | str, label: str, *,
                 clock: Callable[[], datetime] = _utc_now) -> None:
        self.hass = hass
        self.folder = Path(folder)
        self.label = safe_label(label)
        self._clock = clock
        self._writer: JsonlWriter | None = None
        self._stem: str | None = None
        self._path: Path | None = None
        self._lock = asyncio.Lock()
        self.on_failed: Callable[[], None] | None = None
        """Called on the loop when the episode's file stops taking lines."""

    @property
    def stem(self) -> str | None:
        return self._stem

    @property
    def active(self) -> bool:
        writer = self._writer
        return writer is not None and writer.enabled and not writer.closed

    @property
    def failed(self) -> bool:
        """An episode's file that stopped taking lines: a write failed (a
        full disk, a read-only mount) and its writer turned itself off."""
        writer = self._writer
        return writer is not None and not writer.enabled and not writer.closed

    @property
    def path(self) -> Path | None:
        """The part being written; after `async_close`, the last one
        written; `None` with no episode."""
        if self._writer is not None:
            return self._writer.path
        return self._path if self._stem is not None else None

    async def async_start(self) -> str:
        """A new episode, in a new file; one already open is ended first."""
        async with self._lock:
            await self._async_release()
            self._stem = self._path = None
            base = f"report-{self.label}-{self._clock():%Y%m%dT%H%M%SZ}"
            stem = await self.hass.async_add_executor_job(_reserve, self.folder, base)
            await self._async_attach(stem, _part_path(self.folder, stem, 1))
            return stem

    async def async_resume(self, stem: str) -> None:
        """Carry on an episode, appending to its latest part.

        Raises `ValueError` for a stem that is not a report's name, so no
        stored value can point the writer outside the folder."""
        if not isinstance(stem, str) or not _STEM.fullmatch(stem):
            raise ValueError("not a Report Log name")
        async with self._lock:
            if self._stem == stem and self.active:
                return
            await self._async_release()
            path = await self.hass.async_add_executor_job(
                _latest_part, self.folder, stem)
            await self._async_attach(stem, path)

    async def async_stop(self) -> None:
        """End the episode: write what is buffered and let the file go. The
        episode ends even if that last write fails."""
        async with self._lock:
            try:
                await self._async_release()
            finally:
                self._stem = self._path = None

    async def async_close(self) -> None:
        """Let the file go and keep the episode: an unload, not a switch-off."""
        async with self._lock:
            await self._async_release()

    async def async_flush(self, *, executor: bool = False) -> None:
        if self._writer is not None and not self._writer.closed:
            await self._writer.async_flush(executor=executor)

    @callback
    def note(self, journal: str, event: str, t: str, fields: dict[str, Any]) -> None:
        """One line, while an episode is open; nothing otherwise."""
        if not self.active:
            return
        record = {"t": t, "journal": journal, "event": event}
        record.update((k, v) for k, v in fields.items() if k not in _FIXED)
        self._writer.append(json.dumps(record, ensure_ascii=False, default=str))

    async def _async_attach(self, stem: str, path: Path) -> None:
        writer = JsonlWriter(self.hass, path, roll=roll_parts, on_error=self._failed)
        await writer.async_open()
        if not writer.enabled:
            # The open failed and turned the writer off without raising: an
            # episode with no file must not look started.
            await writer.async_close()
            raise OSError(f"could not open {path.name}")
        self._writer = writer
        self._stem = stem
        self._path = path

    @callback
    def _failed(self) -> None:
        if self.on_failed is not None:
            self.on_failed()

    async def _async_release(self) -> None:
        writer, self._writer = self._writer, None
        if writer is not None:
            self._path = writer.path  # the last part written, for `path`
            await writer.async_close()
