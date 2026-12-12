"""Unload callbacks that return nothing.

Home Assistant hands any truthy result of an unload callback to
`async_create_task`, which raises `TypeError` for anything but a coroutine: the
entry's unload fails (`FAILED_UNLOAD`) and every callback registered before
that one is skipped. `task.cancel` returns True and `dict.pop` returns what it
removed, so neither may be registered bare.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any


def discarding(fn: Callable[..., Any], *args: Any) -> Callable[[], None]:
    """`fn(*args)`, as an unload callback: its result thrown away."""

    def _call() -> None:
        fn(*args)

    return _call
