"""Find the optional development package installed beside this integration.

The integration runs without it, and every published install is without it.
A development install may place a package named ``_dev`` inside this
component's own folder. This module is the only place that looks for it, and
it looks nowhere else: the import is relative to the package this file
belongs to, so it works whether Home Assistant loaded the component as
``custom_components.lockly_gattspeed`` or a test loaded it as
``lockly_gattspeed``, and a top-level ``_dev`` elsewhere on the path is never
chosen.

``dev()`` returns the package when its ``CONTRACT`` is exactly the integer
``CONTRACT`` below, and ``None`` otherwise. Its first call decides, and the
answer is kept for the life of the process, whichever it was. A fresh process
is the only reset; new overlay bytes take effect at the next start.

- No package: ``None``, and nothing is logged.
- An ``ImportError`` raised while importing it, or any ordinary exception
  raised while it initialises: ``None``, and one warning naming the
  exception's class only.
- A missing or different ``CONTRACT`` (``True`` is not ``1`` here): ``None``,
  and one warning.
- An exception that is not an ``Exception`` -- ``KeyboardInterrupt``,
  ``SystemExit``, a cancellation -- is not caught. It propagates, and the
  next call tries again, since nothing was decided.

The first call holds a lock while it decides. A call from another thread in
that time waits for it and gets the answer it kept (or, if it kept nothing
because an exception propagated, decides itself); a call from the overlay's
own initialisation, on the same thread, gets ``None`` and decides nothing. So
a call on Home Assistant's event loop can wait for an import running in the
executor: make the first call in the executor, as the logs hub does, and later
calls answer at once.

Two rules keep that lock from deadlocking, and Python's import machinery
cannot detect it if they are broken: the overlay's initialisation never waits
on another thread (the event loop included), and no module calls ``dev()``
while it is being imported.

``dev_if_ready()`` is the read-only companion: it hands back the overlay only
once ``dev()`` has settled on a usable one, and answers ``None`` in every other
state without importing, waiting or taking the lock. Release admission uses it
to refuse the held-back features wherever the overlay is not known to be there.

Importing this module imports nothing optional. It depends on the standard
library alone, so any module may import it without a cycle.
"""
from __future__ import annotations

import importlib
import logging
import threading
from types import ModuleType

_LOGGER = logging.getLogger(__name__)

CONTRACT = 1
"""The one overlay contract this loader accepts."""

_NAME = "_dev"

_UNATTEMPTED = object()
"""Nothing decided yet. Distinct from ``None``, which is a kept answer."""

_LOADING = object()
"""The first import is still running on this call stack."""

_state: object = _UNATTEMPTED

_lock = threading.RLock()
"""Held while the first call decides. Re-entrant, so the overlay's own
initialisation calling back on the same thread finds ``_LOADING`` rather than
waiting for itself; another thread waits for the answer."""


def dev() -> ModuleType | None:
    """The development overlay, or ``None`` when there is none to use.

    The first call's answer is the one kept. Another thread calling while the
    first import runs waits for it and gets that answer (step 8's review, F2:
    without the wait it got ``None``, and a caller that kept it ran without the
    overlay until the next start). The overlay's own initialisation calling
    back gets ``None`` and decides nothing. If the first call propagates an
    exception, nothing is kept and the next caller decides.
    """
    global _state
    state = _state
    if state is not _UNATTEMPTED and state is not _LOADING:
        return state  # type: ignore[return-value]
    with _lock:
        state = _state
        if state is _LOADING:
            return None  # the overlay's own initialisation, on this thread
        if state is not _UNATTEMPTED:
            return state  # type: ignore[return-value]
        _state = _LOADING
        found: object = _UNATTEMPTED
        try:
            found = _find()
        finally:
            _state = found
        return found  # type: ignore[return-value]


def dev_if_ready() -> ModuleType | None:
    """The development overlay if an earlier ``dev()`` has already settled on a
    usable one, otherwise ``None``. It decides nothing.

    A plain read of the answer ``dev()`` kept, for a caller that must not
    import, wait or start work: the event loop, a synchronous flow listing, a
    command's admission. It never imports, never takes ``_lock``, never starts
    executor work and never reads the install marker. A module comes back only
    after ``dev()`` checked its ``CONTRACT``; an overlay not tried yet, one
    still loading on another stack, one that is absent, failed to import or
    carries the wrong contract all read ``None``. So ``None`` here does not mean
    "there is none": it means "not known to be usable right now". A caller that
    needs the answer settled first awaits ``logs.async_logs_ready`` (which runs
    ``dev()`` in the executor) and reads this afterwards.
    """
    state = _state
    if state is _UNATTEMPTED or state is _LOADING or state is None:
        return None
    return state  # type: ignore[return-value]


def _find() -> ModuleType | None:
    package = __name__.rpartition(".")[0]
    if not package:
        return None  # imported as a top-level module: there is no sibling
    full_name = f"{package}.{_NAME}"
    try:
        module = importlib.import_module(f".{_NAME}", package)
        contract = getattr(module, "CONTRACT", None)
    except ImportError as err:
        if isinstance(err, ModuleNotFoundError) and err.name == full_name:
            return None  # not installed: the ordinary case, and silent
        _disabled(err)
        return None
    except Exception as err:  # noqa: BLE001 -- an optional package's failure stays its own
        _disabled(err)
        return None
    if type(contract) is not int or contract != CONTRACT:
        _LOGGER.warning("Development overlay not used: unsupported CONTRACT")
        return None
    return module


def _disabled(err: BaseException) -> None:
    """One fixed line naming the class only: never the message, a traceback
    or a path, any of which could carry what the overlay was handling."""
    _LOGGER.warning("Development overlay not used: %s while importing it",
                    type(err).__name__)
