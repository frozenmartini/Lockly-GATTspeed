"""The "how it connects" picture on the setup and options pages.

Home Assistant shows a step's description as markdown, and keeps an image
only as a link: an SVG written into the text loses everything but its
outline. So the picture travels whole, as a data URL in the `{diagram}`
placeholder. That needs no web address of our own, and it works on the first
setup page, before the integration has set anything up.

The file is `images/how-it-connects.svg`. Its animation is CSS inside the
file, and it shows as a still picture when the viewer has Reduce Motion on.
"""

from __future__ import annotations

import base64
from pathlib import Path

from homeassistant.core import HomeAssistant

DIAGRAM_FILE = Path(__file__).parent / "images" / "how-it-connects.svg"
_markdown: str | None = None
"""Kept once read: the file is part of the install and does not change."""


async def async_diagram(hass: HomeAssistant) -> str:
    """The markdown that shows the picture, or "" when it cannot be read.

    Read once, then kept. A missing picture never stops a setup: the page
    shows its text alone.
    """
    global _markdown
    if _markdown is not None:
        return _markdown
    try:
        raw = await hass.async_add_executor_job(DIAGRAM_FILE.read_bytes)
    except OSError:
        return ""
    _markdown = (
        "![How Lockly GATTspeed connects](data:image/svg+xml;base64,"
        f"{base64.b64encode(raw).decode('ascii')})"
    )
    return _markdown


APPLE_HOME_PICTURES = {
    "not_paired": ("apple-home-not-paired.svg", "Not paired to Apple Home"),
    "apple": ("apple-home-apple-hub.svg", "Paired to an Apple Home hub"),
    "home_assistant": ("apple-home-home-assistant.svg", "Paired to Home Assistant"),
    "not_heard": ("apple-home-not-heard.svg", "Not heard yet"),
}
"""The Apple Home page's picture for each detected state (rework #39).
Placeholders for now: the owner reworks the page later."""
_pictures: dict[str, str] = {}


async def async_apple_home_picture(hass: HomeAssistant, state: str) -> str:
    """The markdown for the Apple Home page's picture of `state`, or ""."""
    if state in _pictures:
        return _pictures[state]
    name, alt = APPLE_HOME_PICTURES.get(state, APPLE_HOME_PICTURES["not_heard"])
    try:
        raw = await hass.async_add_executor_job(
            (Path(__file__).parent / "images" / name).read_bytes)
    except OSError:
        return ""
    _pictures[state] = (
        f"![{alt}](data:image/svg+xml;base64,"
        f"{base64.b64encode(raw).decode('ascii')})"
    )
    return _pictures[state]
