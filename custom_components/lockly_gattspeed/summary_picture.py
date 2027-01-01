"""The Lock gear's pictures and the menu's titles.

The Lock gear opens on a timetable that says how soon Home Assistant learns of a lock or unlock made at the lock: the
lock state, the automation event and phone notifications (Dispatch), and the Logbook entry. Its values follow the feeds
this lock has. Under it, each menu row names a feed and shows its setting in a column on the right. Each row opens a
second page (HA Form Lab pages 84 to 89, owner 2026-12-24): a sentence, a fold ("How it works"), the page's controls,
the timetable for the state shown, and that state's taped note.
All of it but the controls is pictures, whose words are in `page_words.py`.

The pictures are files in `protected_assets/pictures/`: a timetable for each row a lock can reach (`pictures_for_all()`), shared between
pages, all three of its cells highlighted (owner, 2026-12-24), and one for each text. Their Roboto is their own, so they draw the same on
every device: a timetable carries a subset of the font, and every other picture draws its letters as shapes, because
Safari sometimes showed a still picture before its font was ready, without the writing. They are named in `summary_picture_files.py` with a hash of their content so a cached copy is
never shown after a change, and drawn by the project's picture tool, outside this package. They hold no lock's name and
nothing of the house, so they are served without sign-in, as `/local/` files are.

Nothing here imports Home Assistant at the top: the static path's import is inside its function.
"""

from __future__ import annotations

from collections.abc import Iterator
from html import escape
from itertools import product
from pathlib import Path
from typing import Any

from .page_words import COLUMNS, FOLD_TITLE, HOW, INTRO, NOT_HEARD, NOTES, SOURCES_HEADING, SWITCH_LABEL

PICTURE_URL = "/lockly_gattspeed/pictures"
PICTURE_DIR = Path(__file__).parent / "protected_assets" / "pictures"
_REGISTERED = "lockly_gattspeed_summary_pictures"

# ------------------------------------------------------------------------------------------------ the timings ---

COMMAND = "After a Home Assistant command"
DOOR = "After the door opens or closes"
NO_FEED = "No feed"
INSTANT = "Instant"

APPLE_STATES = ("not_paired", "apple", "home_assistant", "not_heard")


def timings(*, broadcast: bool, door: bool, cloud: bool, apple: str) -> tuple[str, str, str]:
    """Lock state, Dispatch and Logbook, for a lock or unlock made at the lock (owner's answers, 2026-12-15).

    - `broadcast`: a lock that announces its changes itself (the `0x22` command set). It has no cloud and no Apple
      Home, and its numbers do not change with a door sensor.
    - `cloud`: Cloud Feeds on, on a lock whose Wi-Fi is set up.
    - `apple`: `not_paired`, `apple` (an Apple hub holds the pairing), `home_assistant` (paired to Home Assistant's
      HomeKit), or `not_heard` (nothing heard yet, shown as not paired).

    With the Logbook switched off, its column still shows the timing it has when on (session 432, owner's decision).
    """
    hub, paired = apple == "apple", apple == "home_assistant"
    if broadcast:
        values = ("7 s", "14 s", "14 s")
    elif cloud:
        if not door:
            values = (INSTANT, INSTANT, "6 min")  # with or without Apple Home: the read waits for the 6-minute one
        elif hub:
            values = (INSTANT, INSTANT, "2–15 s")  # the door's read waits for the hub to let go
        else:
            values = (INSTANT, INSTANT, "2 s")
    elif hub:
        values = (INSTANT, "7–15 s", "7–15 s")
    elif paired:
        values = (INSTANT, "2 s", "2 s")
    elif door:
        values = (DOOR, DOOR, DOOR)
    else:
        values = (COMMAND, NO_FEED, NO_FEED)
    return values


def timings_for_all() -> Iterator[tuple[str, str, str]]:
    """Every row `timings()` can give, for the picture tool and the tests."""
    for broadcast, door, cloud, apple in product((False, True), (False, True), (False, True), APPLE_STATES):
        yield timings(broadcast=broadcast, door=door, cloud=cloud, apple=apple)


_KEY_WORDS = {COMMAND: "command", DOOR: "door", NO_FEED: "nofeed", INSTANT: "instant"}


def picture_key(values: tuple[str, str, str]) -> str:
    """A file-name-safe key for one row: `instant_instant_6min`."""
    return "_".join(_KEY_WORDS.get(v, v.replace("–", "-").replace(" ", "")) for v in values)


def _timetable_words(values: tuple[str, str, str]) -> str:
    return "Lock state: {}. Dispatch: {}. Logbook: {}.".format(*values)


def _picture(key: str, words: str) -> str:
    """One picture as an `<img>` that says its words, or the words themselves if no file was drawn (it never raises)."""
    from .summary_picture_files import PICTURES  # noqa: PLC0415 - generated with the pictures

    file = PICTURES.get(key)
    if file is None:
        return words
    return f'<img src="{PICTURE_URL}/{file}" alt="{escape(" ".join(words.split()))}">'


def sources_key(values: tuple[str, str, str]) -> str:
    """The picture under a timetable on the first page. The row with only commands has its columns in other places."""
    return "sources-command" if values[0] == COMMAND else "sources"


def _sources_words() -> str:
    return "".join(f"{name}: {' '.join(lines)}. " for name, lines in COLUMNS.items()) + SOURCES_HEADING


def picture_markdown(values: tuple[str, str, str]) -> str:
    """The menu step's description: the timetable, then one picture with what each column is and the heading of the
    rows below it."""
    return (_picture(picture_key(values), _timetable_words(values))
            + "<br>" + _picture(sources_key(values), _sources_words()))


# ------------------------------------------------------------------------------------------- the second pages ---
# Each second page shows the timetable for one state. Door sensor: no sensor ("0") or a sensor ("1"). Cloud feed: off
# ("0") or on ("1"). Apple Home: the three pairings. Broadcast: always on.

PAGE_STATES = {
    "door": ("0", "1"),
    "cloud": ("0", "1"),
    "apple": ("not_paired", "home_assistant", "apple"),
    "broadcast": ("on",),
}
FOLD_OPEN, FOLD_TITLE_END, FOLD_END = "<details><summary>", "</summary>", "</details>"


def page_row(page: str, state: str, *, broadcast: bool, door: bool, cloud: bool, apple: str) -> tuple[str, str, str]:
    """This lock's timetable row on `page` for `state`: its own feeds, with the page's one as the state says."""
    if page == "door":
        door = state == "1"
    elif page == "cloud":
        cloud = state == "1"
    elif page == "apple":
        apple = state
    else:
        broadcast = True
    return timings(broadcast=broadcast, door=door, cloud=cloud, apple=apple)


def _note_key(page: str, state: str, broadcast: bool) -> str:
    """The key of a state's taped note. Only the Door sensor page with no sensor has a lock family of its own."""
    return f"{page}-{state}" + ("-broadcast" if broadcast and (page, state) == ("door", "0") else "")


def pictures_for_all() -> dict[str, str]:
    """Every picture a lock can reach, by key, with its words: for the picture tool and the tests. An older-command lock
    has the Door sensor and Broadcast pages only; every other lock Door sensor, Cloud feed and Apple Home."""
    found = {picture_key(row): _timetable_words(row) for row in timings_for_all()}
    for broadcast, pages in ((False, ("door", "cloud", "apple")), (True, ("door", "broadcast"))):
        for page in pages:
            for state in PAGE_STATES[page]:
                key = _note_key(page, state, broadcast)
                found[key] = " ".join(NOTES[key])
    for page, words in INTRO.items():
        found[f"{page}-intro"], found[f"{page}-fold-body"] = words, HOW[page]
    return found | {"sources": _sources_words(), "sources-command": _sources_words(), "fold-header": FOLD_TITLE,
                    "switch-help": SWITCH_LABEL, "apple-not-heard": NOT_HEARD}


def page_picture(page: str, state: str, *, broadcast: bool, door: bool, cloud: bool, apple: str) -> str:
    """What a second page shows for one state: its timetable, then its taped note. "" for an unknown page or state."""
    if state not in PAGE_STATES.get(page, ()):
        return ""
    row = page_row(page, state, broadcast=broadcast, door=door, cloud=cloud, apple=apple)
    key = _note_key(page, state, broadcast)
    return (_picture(picture_key(row), _timetable_words(row))
            + "<br>" + _picture(key, ". ".join(NOTES[key])))


def not_heard_picture() -> str:
    """The Apple Home page's one line for a lock not heard yet, in place of a timetable and note."""
    return _picture("apple-not-heard", NOT_HEARD)


def switch_label_picture() -> str:
    """The Cloud feed switch's words. They go in its help text; its label is blank (owner, 2026-12-24)."""
    return _picture("switch-help", SWITCH_LABEL)


def opening(page: str) -> dict[str, str]:
    """A second page's top, as placeholders: the sentence, then the fold with its title and text."""
    return {
        "intro": _picture(f"{page}-intro", INTRO[page]),
        "how_title": _picture("fold-header", FOLD_TITLE),
        "how": _picture(f"{page}-fold-body", HOW[page]),
        **fold_placeholders(),
    }


def fold_placeholders() -> dict[str, str]:
    """The folding line's HTML, given to the strings as placeholders: hassfest refuses HTML in `strings.json`."""
    return {"fold": FOLD_OPEN, "fold_title_end": FOLD_TITLE_END, "fold_end": FOLD_END}


async def async_register_pictures(hass: Any) -> None:
    """Serve `protected_assets/pictures/`, once per Home Assistant run."""
    if hass.data.get(_REGISTERED):
        return
    from homeassistant.components.http import StaticPathConfig  # noqa: PLC0415

    await hass.http.async_register_static_paths([StaticPathConfig(PICTURE_URL, str(PICTURE_DIR), True)])
    hass.data.setdefault(_REGISTERED, True)


# ---------------------------------------------------------------------------------------------- the menu rows ---
# A menu choice is one line of plain text (Home Assistant 2026.12's frontend): no icon. So each row starts with a
# plain-text symbol, then an em space and the name, then Roboto's fixed spaces up to a column, then the status,
# right-aligned on the end of "Paired to HA". Normal spaces would collapse; U+2002 to U+200A and a no-break space keep
# their width. The widths are Roboto units (2048 per em) from Home Assistant 2026.12.2's Roboto-Regular, kerning not
# counted (HA Form Lab pages 41 and 43). The symbols are drawn by the device's own font, so a row can sit a few pixels
# off: RIGHT is set to the marks' widths on an iPhone. English only.

EM = "\u2003"
NBSP = "\u00a0"

NAME = {"basic": "Basic feed", "broadcast": "Broadcast", "door_contact": "Door sensor", "push": "Cloud feed",
        "apple_home": "Apple Home"}
GLYPH = {
    "basic": "\u2630",  # ☰
    "broadcast": "\u2006\u2006\u26b7",  # ⚷, with two six-per-em spaces in front: it draws narrow
    "door_contact": NBSP + "\u233b\ufe0e",  # ⌻, with a no-break space in front: it draws narrow
    "push": "\u2601\ufe0e",  # ☁; U+FE0E keeps it from turning into the colour emoji
}
PAD = {  # name + PAD reach the status column: HA Form Lab page 44's, 20 px left of the first build's (16,040 units)
    "basic": "\u2003\u2003\u2007\u2009\u200a\u2009\u2009",  # "Basic feed" 9,557 (page 50)
    "broadcast": "\u2003\u2003\u2007\u2007\u2008",  # "Broadcast" 9,316 (page 52)
    "door_contact": "\u2003\u2007\u2002\u200a\u2009\u2009",  # page 44, two thin spaces longer
    "push": "\u2003\u2003\u2007\u2004\u200a",  # "Cloud feed" 9,825 + 6,235
    "apple_home": "\u2003\u2007\u2002\u2008",
}
RIGHT = {  # the extra spaces that end a status where "Paired to HA" ends
    "Always on": "\u2007\u2002\u2009",
    "On": "\u2003" * 4 + "\u200a",
    "Off": "\u2003" * 4,
    "Not paired": "\u2007\u2005",
    "Apple hub": "\u2007\u2004\u200a",
    "Paired to HA": "",
    "Not heard": "\u2007\u2002",
}
MARK = {"Always on": "\u25cd", "On": "◉", "Off": "○", "Not paired": "○", "Apple hub": "◉", "Paired to HA": "◌", "Not heard": "○"}
APPLE_WORD = {"not_paired": "Not paired", "apple": "Apple hub", "home_assistant": "Paired to HA",
              "not_heard": "Not heard"}


def apple_glyph() -> str:
    """The Apple logo (U+F8FF) on an Apple device, else ⌘ (U+2318). U+F8FF is a private-use code point that only
    Apple's fonts draw. The device comes from the browser's user agent on the request showing the menu; with no
    request, ⌘."""
    try:
        from homeassistant.helpers.http import current_request  # noqa: PLC0415

        request = current_request.get()
        agent = request.headers.get("User-Agent", "") if request is not None else ""
    except Exception:  # noqa: BLE001 - no request, or no Home Assistant: the plain sign
        agent = ""
    return "\uf8ff" if any(k in agent for k in ("iPhone", "iPad", "Macintosh", "Mac OS X")) else "\u2318"


def menu_title(option: str, status: str) -> str:
    """One menu row: symbol, name, the column, the status."""
    glyph = apple_glyph() if option == "apple_home" else GLYPH[option]
    return f"{glyph}{EM}{NAME[option]}{PAD[option]}{RIGHT[status]}{MARK[status]} {status}"


def door_menu_help(broadcast: bool) -> str:
    """What the door sensor contributes on this lock family."""
    if broadcast:
        return "The door closing and auto-lock engaging"
    return "The door opening or closing"


def on_off(on: bool) -> str:
    return "On" if on else "Off"
