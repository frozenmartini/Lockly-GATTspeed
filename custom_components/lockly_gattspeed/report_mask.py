"""Masking for the Report Log: the file a person attaches to a public issue.

What the owner chose, 2026-10-07:

- **People's names** keep their first letter, and every other character
  becomes an `x`: "Mary" -> "Mxxx", "Mary Smith" -> "Mxxx Sxxxx",
  "jane.doe" -> "jxxx.dxx". A record's own names (`user`, `system_user`,
  the `via` names) are also masked wherever else they appear in that
  record, such as its Logbook `row`.
- **An automation's or script's entity id** (`via[].entity_id` only) keeps
  its domain and has its object id masked word by word:
  "automation.front_door_unlock" -> "automation.fxxxx_dxxx_uxxxxx".
- **Bluetooth addresses**, the lock's and every radio's, keep their first two
  and last two characters and their separators: "AA:BB:CC:DD:EE:FF" ->
  "AA:xx:xx:xx:xx:FF"; the same with `_` (BlueZ's "dev_AA_BB_CC_DD_EE_FF",
  in bleak's errors) or `-`; and the 12-character form "AABBCCDDEEFF" ->
  "AAxxxxxxxxFF". They are found anywhere inside a string ("sidecar:<MAC>"
  keeps its prefix) and in dictionary keys. The auto-lock's id,
  "al-" and twelve random hex characters, is not an address and is kept.
- **Radio names** the person chose ("Kitchen proxy") are kept as written, so
  they are never given to the vocabulary.
- **Phones' names** (the Paddock's, owner's rule of 2026-10-09) are masked
  as people's names are: `phone` always, every name in a `phones` list and
  every key of a `phones` dictionary, and each of them wherever else it
  appears in that record (the crossing's `rank`, a `detail` text). A name
  of two words or more also in its Home Assistant object-id form ("Robin's
  iPhone" -> "robin_s_iphone" -> "rxxxx_s_ixxxxx"), where it stands outside
  an entity id. A one-word name's is not: "phone" or "home" would mask the
  integration's own words ("phone_home"), and an entity id is masked anyway.
- **Entity ids** of Home Assistant's entity domains, wherever they appear
  (a value, a dictionary key, inside a text), keep their domain and have
  their object id masked word by word: a phone's tracker
  "device_tracker.robin_s_iphone_paddock", a door contact named after its
  room "binary_sensor.bedroom_door" -> "binary_sensor.bxxxxxx_dxxx".
- **Keys** (`without`): a field named like a secret is dropped at any depth
  before masking; the central logger drops only the top level.
- **Network names in any text** (2026-10-09): an e-mail address is masked
  word by word ("jane.doe@example.com" -> "jxxx.dxx@exxxxxx.cxx"); an IPv4
  address keeps its first number ("203.0.113.7" -> "203.x.x.x"); a host
  name on a home network's suffix (`.local`, `.lan`, `.home`, `.internal`,
  `.localdomain`, `.home.arpa`) has its name masked word by word and its
  suffix kept ("m5-s3a-lockly.local" -> "mx-sxx-lxxxxx.local").
- **Kept as written** (`KEEP_DIGITS`): a field that holds a decimal number
  as a string, such as the lock's own clock (`status.lock_clock`,
  "260924123456"), which the address rule would otherwise cut when it is
  twelve digits long.

Pure: no Home Assistant import and no relative import, so it can be loaded
and tested on its own. It masks; it does not decide what is written -- the
allow-list (`report_events.py`) does that, and secrets are refused before
either, at the central logger.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Iterable, Mapping

ALWAYS_NAMES = frozenset({"user", "system_user", "phone"})
"""Fields that hold a person's name, or a Paddock phone's (`phone`, owner,
2026-10-09: masked the same way), masked even when the vocabulary does not
know the name."""

NAME_LISTS = frozenset({"phones"})
"""Fields that hold several phones' names: a list of names, or a dictionary
keyed by them (the Paddock's `crossing`). A count is left as it is."""

ENTITY_DOMAINS = frozenset({
    "air_quality", "alarm_control_panel", "assist_satellite", "automation",
    "binary_sensor", "button", "calendar", "camera", "climate", "counter",
    "cover", "date", "datetime", "device_tracker", "event", "fan", "group",
    "humidifier", "image", "input_boolean", "input_button", "input_datetime",
    "input_number", "input_select", "input_text", "lawn_mower", "light",
    "lock", "media_player", "notify", "number", "person", "remote", "scene",
    "schedule", "script", "select", "sensor", "siren", "switch", "text",
    "time", "timer", "todo", "update", "vacuum", "valve", "water_heater",
    "weather", "zone",
})
"""Home Assistant's entity domains: `<domain>.<object id>` is masked
wherever it appears."""

VIA = "via"
"""The key of a `via` list (who sent a command: an automation, a script,
Apple Home)."""

VOCAB_MIN_LEN = 2
"""A vocabulary word shorter than this is ignored: one letter would mask
every word it starts."""

_HEX = "[0-9A-Fa-f]"
_MAC_SEPARATED = re.compile(
    rf"(?<!{_HEX})({_HEX}{{2}})([:_-])({_HEX}{{2}}(?:\2{_HEX}{{2}}){{3}})\2({_HEX}{{2}})"
    rf"(?!{_HEX})")
"""Six pairs with one separator throughout: `:` (Home Assistant), `_`
(BlueZ object paths) or `-`."""
_MAC_PLAIN = re.compile(
    rf"(?<![0-9A-Za-z])(?<!\bal-)({_HEX}{{2}})({_HEX}{{8}})({_HEX}{{2}})(?![0-9A-Za-z])")
"""Twelve hex characters standing alone. Not after `al-`: the auto-lock's
own id is `al-` and twelve random hex characters (`autolock_id`), which an
address rule would cut to four and so break the thread of one auto-lock
across its records (2026-10-09)."""
_EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
"""An e-mail address inside any text."""
_OCTET = r"(?:25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])"
_IPV4 = re.compile(rf"(?<![\w.])({_OCTET})\.{_OCTET}\.{_OCTET}\.{_OCTET}(?!\w|\.\d)")
"""Four numbers of 0 to 255 with dots: a version such as "2026.10.4.1" is
not one, its first number being over 255."""
_HOST = re.compile(
    r"(?<![\w.-])([A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9-]+)*)"
    r"\.(local|lan|home|internal|localdomain|home\.arpa)(?![\w-])", re.I)
"""A host name on a home network's suffix."""

KEEP_DIGITS = frozenset({"lock_clock"})
"""Fields holding a decimal number as a string, kept as written: the lock's
own clock is twelve digits, which the address rule would cut."""

_WORD = re.compile(r"[^\W_]+")
_ENTITY_ID = re.compile(r"^([a-z0-9_]+)\.([a-z0-9_]+)$")
_ENTITY_IN_TEXT = re.compile(
    r"(?<![\w.])(" + "|".join(sorted(ENTITY_DOMAINS, key=lambda d: (-len(d), d)))
    + r")\.([a-z0-9_]+)(?![\w])")
"""An entity id of one of `ENTITY_DOMAINS`, inside any text."""
_SLUG_JOIN = re.compile(r"[^a-z0-9]+")


def _mask_word(match: re.Match[str]) -> str:
    word = match.group(0)
    return word[0] + "x" * (len(word) - 1)


def mask_name(value: str) -> str:
    """A person's name masked word by word, every word of it.

    A word is a run of letters and digits; everything between words (spaces,
    underscores, apostrophes, dots) is kept. A name shaped like an entity id
    ("jane.doe") is still a name: no part of it is kept in clear.
    """
    return _WORD.sub(_mask_word, value)


def mask_entity_id(value: str) -> str:
    """An entity id with its domain kept and its object id masked word by
    word; anything not shaped like one is masked as a name. For
    `via[].entity_id` only: a person's name is never given here."""
    entity = _ENTITY_ID.match(value)
    if entity:
        return f"{entity.group(1)}.{_WORD.sub(_mask_word, entity.group(2))}"
    return mask_name(value)


def mask_network(value: str) -> str:
    """Every e-mail address, IPv4 address and home-network host name inside
    `value` masked, the rest kept."""
    value = _EMAIL.sub(lambda m: _WORD.sub(_mask_word, m.group(0)), value)
    value = _IPV4.sub(lambda m: f"{m.group(1)}.x.x.x", value)
    return _HOST.sub(lambda m: f"{_WORD.sub(_mask_word, m.group(1))}.{m.group(2)}", value)


def mask_entity_ids(value: str) -> str:
    """Every entity id of `ENTITY_DOMAINS` inside `value`, its domain kept
    and its object id masked word by word."""
    return _ENTITY_IN_TEXT.sub(
        lambda m: f"{m.group(1)}.{_WORD.sub(_mask_word, m.group(2))}", value)


def slug(name: str) -> str:
    """A name in the form Home Assistant makes an object id from it, near
    enough for masking: lower case, every run of other characters one `_`
    ("Robin's iPhone" -> "robin_s_iphone"). Empty for a one-word name, whose
    lower-case form is too likely one of the integration's own words."""
    joined = _SLUG_JOIN.sub("_", name.lower()).strip("_")
    return joined if "_" in joined else ""


def without(value: Any, keys: Iterable[str]) -> Any:
    """A copy of `value` with every dictionary field named in `keys` dropped,
    at any depth. The central logger refuses a secret's field at the top
    level (`logs.sanitise`); this is the Report Log's refusal below it."""
    keys = frozenset(keys)

    def walk(item: Any) -> Any:
        if isinstance(item, Mapping):
            return {k: walk(v) for k, v in item.items() if k not in keys}
        if isinstance(item, (list, tuple)):
            return [walk(v) for v in item]
        return item

    return walk(value)


def _mask_separated(match: re.Match[str]) -> str:
    middle = re.sub(_HEX, "x", match.group(3))
    sep = match.group(2)
    return f"{match.group(1)}{sep}{middle}{sep}{match.group(4)}"


def _mask_plain(match: re.Match[str]) -> str:
    return f"{match.group(1)}{'x' * 8}{match.group(3)}"


def mask_mac(value: str) -> str:
    """Every Bluetooth address inside `value` masked, the rest kept."""
    return _MAC_PLAIN.sub(_mask_plain, _MAC_SEPARATED.sub(_mask_separated, value))


class Masker:
    """Masks one record's fields for the Report Log.

    `vocab` maps a word to what it becomes: the lock's title to its label
    ("Front Door" -> "PGK728WRHK_1"), a person's or a phone's name to its
    masked form. It is matched as a whole word, case-sensitively, longest
    first, so "Mary Smith" is replaced before "Mary". `slugs` maps a name's
    object-id form ("robin_s_iphone") to its masked form, matched between
    any characters but letters and digits, so also inside a longer id.
    `exempt` holds the integration's own fixed words ("Auto", the method
    names): never masked, and dropped from the vocabulary if a name happens
    to equal one.

    Each record also adds its own names to the vocabulary, for that record
    only: every `user`, `system_user` and `phone` in it, every name in a
    `phones` list or key of a `phones` dictionary, and every `via` entry's
    name and entity id, mapped to their masked form (the names' object-id
    forms to `slugs`). So "Mary" in `row` is masked with the `user` beside
    it even when `vocab` does not know her. `vocab` wins where both have a
    word.
    """

    def __init__(self, vocab: Mapping[str, str] | None = None,
                 exempt: Iterable[str] = (),
                 slugs: Mapping[str, str] | None = None) -> None:
        self.exempt = frozenset(exempt)
        self.vocab = {
            word: replacement for word, replacement in (vocab or {}).items()
            if isinstance(word, str) and len(word) >= VOCAB_MIN_LEN
            and word not in self.exempt
        }
        self.slugs = {
            word: replacement for word, replacement in (slugs or {}).items()
            if isinstance(word, str) and len(word) >= VOCAB_MIN_LEN
        }
        self._keys: Masker = self
        """Masks dictionary keys: the record's own names never reach a key,
        so a person named like a field ("status") cannot rename it."""
        words = sorted(self.vocab, key=lambda w: (-len(w), w))
        self._vocab_re = (
            re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, words)) + r")(?!\w)")
            if words else None)
        slug_words = sorted(self.slugs, key=lambda w: (-len(w), w))
        self._slug_re = (
            re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(map(re.escape, slug_words))
                       + r")(?![A-Za-z0-9])")
            if slug_words else None)

    def text(self, value: str) -> str:
        """Any string: addresses first, then the vocabulary, the names'
        object-id forms, and entity ids."""
        if value in self.exempt:
            return value
        value = mask_network(mask_mac(value))
        if self._vocab_re is not None:
            value = self._vocab_re.sub(lambda m: self.vocab[m.group(0)], value)
        if self._slug_re is not None:
            value = self._slug_re.sub(lambda m: self.slugs[m.group(0)], value)
        return mask_entity_ids(value)

    def name(self, value: Any) -> Any:
        """A field that always holds a name: masked whatever the vocabulary
        says, unless it is one of the integration's own words."""
        return self._named(value, mask_name)

    def entity_id(self, value: Any) -> Any:
        """`via[].entity_id`: the domain kept, the object id masked."""
        return self._named(value, mask_entity_id)

    def _named(self, value: Any, mask: Callable[[str], str]) -> Any:
        if not isinstance(value, str) or value in self.exempt:
            return value
        if value in self.vocab:
            return self.vocab[value]
        return mask(mask_mac(value))

    def record(self, fields: Any) -> Any:
        """A masked deep copy of `fields`; the input is not changed."""
        own: dict[str, str] = {}
        self._collect(fields, own)
        own = {word: masked for word, masked in own.items() if word not in self.vocab}
        own_slugs = {
            slug(word): mask_name(slug(word)) for word in own
            if word not in self.exempt and slug(word) not in self.slugs}
        own_slugs = {s: m for s, m in own_slugs.items() if s and s != m}
        if not own and not own_slugs:
            return self._walk(fields)
        with_own = Masker({**own, **self.vocab}, self.exempt, {**own_slugs, **self.slugs})
        with_own._keys = self
        return with_own._walk(fields)

    def _collect(self, value: Any, words: dict[str, str]) -> None:
        """The record's own names, each with its masked form, into `words`."""
        if isinstance(value, Mapping):
            for key, item in value.items():
                if key in ALWAYS_NAMES and isinstance(item, str):
                    words.setdefault(item, self.name(item))
                elif key in NAME_LISTS and isinstance(item, (list, tuple, Mapping)):
                    for name in item:
                        if isinstance(name, str):
                            words.setdefault(name, self.name(name))
                elif key == VIA and isinstance(item, (list, tuple)):
                    for entry in item:
                        if not isinstance(entry, Mapping):
                            continue
                        for field, mask in (("name", self.name),
                                            ("entity_id", self.entity_id)):
                            if isinstance(entry.get(field), str):
                                words.setdefault(entry[field], mask(entry[field]))
                self._collect(item, words)
        elif isinstance(value, (list, tuple)):
            for item in value:
                self._collect(item, words)

    def _walk(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, Mapping):
            out: dict[Any, Any] = {}
            for key, item in value.items():
                masked_key = self._keys.text(key) if isinstance(key, str) else key
                if key in ALWAYS_NAMES:
                    out[masked_key] = (self.name(item) if isinstance(item, str)
                                       else self._walk(item))
                elif key in KEEP_DIGITS and isinstance(item, str) and item.isdigit():
                    out[masked_key] = item
                elif key in NAME_LISTS and isinstance(item, (list, tuple)):
                    out[masked_key] = [self.name(name) if isinstance(name, str)
                                       else self._walk(name) for name in item]
                elif key in NAME_LISTS and isinstance(item, Mapping):
                    out[masked_key] = {
                        (self.name(name) if isinstance(name, str) else name): self._walk(sub)
                        for name, sub in item.items()}
                elif key == VIA and isinstance(item, (list, tuple)):
                    out[masked_key] = [self._via(entry) for entry in item]
                else:
                    out[masked_key] = self._walk(item)
            return out
        if isinstance(value, (list, tuple)):
            return [self._walk(item) for item in value]
        return value

    def _via(self, entry: Any) -> Any:
        if not isinstance(entry, Mapping):
            return self._walk(entry)
        masked = self._walk(entry)
        if isinstance(entry.get("name"), str):
            masked[self._keys.text("name")] = self.name(entry["name"])
        if isinstance(entry.get("entity_id"), str):
            masked[self._keys.text("entity_id")] = self.entity_id(entry["entity_id"])
        return masked
