"""How a GATTspeed Sidecar's card hears the Paddock's phones.

Part of the Sidecar's card (`sidecar_card.py`), kept in a file of its own:
the card's phone loop. It tells the board the Paddock's phones and the lock
it watches, in one command (`lockly_phones`), asks it what it hears
(`lockly_rssi`), and passes each phone's reading to the Paddock through the
board's feed. Each answer's lock signal goes to that lock's heartbeat, and
the beat the heartbeat has measured sets how often the board answers for
the phones (`phone_ms`). Every answer is written to the phone feed's logs
file. Its passes also ask the board for its counters once per connection,
and what it is, through the card's own methods.

`PhoneHearingMixin` is a base class of `SidecarCard`, not an object of its
own: its methods read and write the card's state, made in
`SidecarCard.__init__`. `sidecar_card.py` binds every public name of this
file again, so `sidecar_card.X` reads as it always did.
"""

from __future__ import annotations

import asyncio
import zlib
from collections import Counter, deque
from typing import Any

from homeassistant.core import HomeAssistant

from .const import DOMAIN, PHONE_MS_DEFAULT
from .lock_beat import ENCRYPTED, GSN
from .paddock import CONF_IRK, beacon_of, paddock_entry, phones
from .sidecar import Sidecar, execute, response_body


STATUS_TIMEOUT_S = 5.0
"""`lockly_status` answers at once on the board; this is the API round trip."""

PHONES_WAIT_MS = 5000
"""How long the board may wait before answering: it answers after the
watched lock's advert, a burst flag's change or its phones' timer
(`phone_ms`), or at this bound with none of them."""

FEED_SHARE_WINDOW_S = 60.0
"""The span the phone feed's timer share is judged over."""

FEED_TIMER_SHARE = 0.8
"""Above this share of answers sent without a lock advert while the card
watches a lock (by the ask's timeout, or by the phones' timer with the
lock's last advert older than `PHONES_WAIT_MS`), the board is not hearing
the lock, so the timing cannot be helping: one note,
`sidecar_feed_timer_share`, per change."""

FEED_SHARE_MIN_REPLIES = 20
"""Fewer answers than this in the span judge nothing (a board just back)."""

PHONES_RETRY_S = 15.0
"""The pause after a board that cannot listen, or a failed ask."""


def _raw_int(value: Any) -> int | None:
    """A whole number from a board's phone entry, else None (a bool is not
    one)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value)


def _raw_pairs(raw: Any) -> list[list[int]]:
    """A phone entry's `raw` as `[age in ms, signal]` pairs, oldest first;
    anything that is not a pair of numbers is left out, and anything that is
    not a list gives none."""
    if not isinstance(raw, list):
        return []
    return [[_raw_int(pair[0]), _raw_int(pair[1])] for pair in raw
            if isinstance(pair, (list, tuple)) and len(pair) == 2
            and _raw_int(pair[0]) is not None and _raw_int(pair[1]) is not None]


class FeedTiming:
    """The phone feed's answers, for the beta's measurement (2026-10-19):
    why each went, the gap between them, and the timer's share of the last
    minute."""

    def __init__(self) -> None:
        self.last: float | None = None
        self.by: Counter[str] = Counter()
        self._gaps: Counter[int] = Counter()   # gap // 10 ms, since setup
        self._recent: deque[tuple[float, str | None]] = deque()

    def reply(self, now: float, by: str | None, lock_ms: int | None = None) -> int | None:
        """Count one answer; the gap from the previous one, in ms. `lock_ms`
        is how long ago the answer says the board heard the lock (None for
        never): a `phone` answer with the lock unheard for longer than the
        ask's whole bound is a timer answer in all but name, since a board
        that cannot hear the lock but hears phones answers at the phones'
        timer every time and never at the timeout. A
        `beat` answer counts the same way (BG-27): a board's timer answers
        are labelled `phone` or `beat`, and a deaf board that sent only `beat`
        lines would otherwise never be seen as deaf. A `flag` answer
        (Step SF, SF-32) is counted in its own key: the board sent it on a
        burst flag's change, which it judged from the lock's adverts, so it
        is not a timer answer."""
        gap = None if self.last is None else max(0, round((now - self.last) * 1000))
        self.last = now
        self.by[by or "none"] += 1
        if gap is not None:
            self._gaps[gap // 10] += 1
        deaf = by in ("phone", "beat") and (lock_ms is None or lock_ms > PHONES_WAIT_MS)
        self._recent.append((now, "timer" if deaf else by))
        while self._recent and self._recent[0][0] < now - FEED_SHARE_WINDOW_S:
            self._recent.popleft()
        return gap

    def timer_share(self) -> tuple[float | None, int]:
        """The share of the last minute's answers sent without a lock advert
        (`reply`), and how many answers that was; None with too few to
        judge."""
        n = len(self._recent)
        if n < FEED_SHARE_MIN_REPLIES:
            return None, n
        return sum(1 for _t, by in self._recent if by == "timer") / n, n

    def summary(self) -> dict[str, Any]:
        """For the phone feed's `closed` record."""
        total = sum(self._gaps.values())
        median = None
        if total:
            seen = 0
            for bucket in sorted(self._gaps):
                seen += self._gaps[bucket]
                if seen * 2 >= total:
                    median = bucket * 10 + 5
                    break
        return {"replies_advert": self.by["advert"], "replies_timer": self.by["timer"],
                "replies_phone": self.by["phone"], "replies_beat": self.by["beat"],
                "replies_flag": self.by["flag"],
                "replies_other": self.by["none"], "gap_median_ms": median}


def paddock_phones(hass: HomeAssistant) -> list[tuple[str, str]]:
    """(phone_id, name) of every Paddock phone, in the Paddock's order."""
    paddock = paddock_entry(hass)
    if paddock is None:
        return []
    return [(sub.data["phone_id"], sub.title) for sub in phones(paddock)]


def phone_list(hass: HomeAssistant) -> tuple[list[str], list[str]]:
    """The Paddock's phones as the board takes them, and their phone ids in
    the same order: "i:<IRK hex>" for an iPhone, "b:<UUID hex>:<major>:<minor>"
    (or "-" for any) for an Android beacon. Empty with no Paddock."""
    paddock = paddock_entry(hass)
    entries: list[str] = []
    ids: list[str] = []
    for sub in phones(paddock) if paddock is not None else []:
        beacon = beacon_of(sub.data)
        if beacon is not None:
            entries.append(f"b:{beacon.uuid.hex()}:{'-' if beacon.major is None else beacon.major}"
                           f":{'-' if beacon.minor is None else beacon.minor}")
        elif sub.data.get(CONF_IRK):
            entries.append(f"i:{sub.data[CONF_IRK]}")
        else:
            continue
        ids.append(sub.data["phone_id"])
    return entries, ids


def list_generation(entries: list[str], lock: str = "") -> int:
    """A number that changes with the phone list or the lock (its address,
    "" for none), never 0 (a board's empty list): one number for both,
    as the board takes them in one command (rework #26)."""
    return (zlib.crc32("\n".join([*entries, f"lock:{lock.upper()}"]).encode())
            & 0x7FFFFFFF) or 1


def _monotonic() -> float:
    """The radios' clock, Home Assistant's Bluetooth one: no card held by it."""
    from homeassistant.components.bluetooth import MONOTONIC_TIME

    return MONOTONIC_TIME()


class PhoneHearingMixin:
    """The card's phone loop (`async_hear_phones`) and what it does with
    each answer. A base class of `SidecarCard`, which makes the state these
    methods use: they write `_sent_generation`, `_phone_ids`,
    `_phones_problem`, `_feed_problem`, `_role_read`, `_status_read`,
    `card_phones` and `beat_interval_ms`, and read `_wake`, `feed`,
    `feed_timing`, `readings_logs`, `hass`, `logs` and `name`. They call
    the card's `board`, `online`, `watched`, `_plain_status`,
    `_note_once`, `_note_status_state`, `_async_status_once`,
    `_async_ask_role`, `_read_role`, `_sync_capability`,
    `_evidence_request` and `_apply_evidence`."""

    # ── Hearing the Paddock's phones (step 4) ─────────────────────────────

    async def async_hear_phones(self) -> None:
        """Keep the board's phone list and lock current and pass what it
        hears to the Paddock, until cancelled at unload. The pause between
        two passes ends early on `_wake` (a new board connection, a new
        lock)."""
        while True:
            try:
                listening = await self._async_phones_pass()
            except asyncio.CancelledError:
                raise
            except Exception as err:  # noqa: BLE001 - never let the loop die
                self._phones_note("failed", error=type(err).__name__)
                listening = False
            # The board times its own answers (the lock's advert, a burst
            # flag's change, its phones' timer): asked again at once.
            pause = 0.0 if listening else PHONES_RETRY_S
            await self._async_pause(pause)

    async def _async_pause(self, pause: float) -> None:
        """The phone loop's pause: `pause` seconds, or until `_wake` is set,
        which it then clears. A zero pause, or a wake already set, only
        yields to the loop."""
        if pause > 0 and not self._wake.is_set():
            try:
                async with asyncio.timeout(pause):
                    await self._wake.wait()
            except TimeoutError:
                pass
        else:
            await asyncio.sleep(0)
        self._wake.clear()

    def _phones_note(self, problem: str | None, **fields: Any) -> None:
        """Log why the board is not listening, once per change of reason."""
        self._phones_problem = self._note_once(
            self._phones_problem, problem, "sidecar_phones_unavailable", fields)

    async def _async_phones_pass(self) -> bool:
        board = self.board
        if board is None or not self.online:
            self._sent_generation = None
            # Back online may be a reflash: it is asked again.
            self._role_read = False
            self._status_read = False
            # And what it said is this connection's no more (Step G).
            self._sync_capability()
            self._phones_note("board_offline")
            self._note_status_state(board)
            return False
        if "lockly_rssi" not in board.services or not self._plain_status(board):
            # No phone feed, or firmware before 2026.11.17.1 (D2 of rework
            # #85): the phone loop sends it nothing.
            self._phones_note("needs_reflash")
            self._note_status_state(board)
            return False
        entries, ids = phone_list(self.hass)
        # A phone added, renamed or removed in the Paddock: the names follow.
        self.card_phones = paddock_phones(self.hass)
        # The lock rides in the same command (rework #26).
        watched = self.watched()
        lock = watched.address if watched is not None else ""
        if not entries and not lock and self._sent_generation is None:
            # Nothing to listen for, no lock to name, and nothing on the
            # board to clear.
            await self._async_ask_role(board)
            await self._async_status_once(board)
            self._phones_note("no_phones")
            return False
        generation = list_generation(entries, lock)
        if self._sent_generation != generation:
            # One comma-separated string: the board cannot take a list here
            # (ESPHome 2026.9.0, see the package's `lockly_phones`).
            data = {"phones": ",".join(entries), "generation": generation, "lock": lock}
            await execute(board, "lockly_phones", data, timeout=STATUS_TIMEOUT_S)
            self._sent_generation = generation
            self._phone_ids = ids
            self.feed.copies = {k: v for k, v in self.feed.copies.items() if k in ids}
            # A count, never a key; whether a lock went, never its address.
            self.logs("sidecar_phones_sent", phones=len(entries), lock=bool(lock))
        # Once per board connection, now that the board knows its lock.
        await self._async_status_once(board)
        if not entries:
            await self._async_ask_role(board)
            self._phones_note("no_phones")
            return False
        asked = _monotonic()
        body = await self._async_rssi(board, PHONES_WAIT_MS)
        lock_rssi, lock_ms, by = self._feed_reply(body, asked)
        self._read_role(body)
        if self._sent_generation is None:
            # A new connection while the ask was out: the list and the lock
            # go again on the next pass.
            return True
        if body.get("gen") != self._sent_generation:
            # The board restarted and forgot the list: send it again.
            self._sent_generation = None
            self.logs("sidecar_phones_forgotten")
            return True
        now = _monotonic()
        for phone_id, one in zip(self._phone_ids, body.get("phones") or []):
            self._log_raw(phone_id, one, body)
            self._feed_raw(phone_id, one)
            # An entry with no `max3` key is skipped (D1 of rework #85).
            if isinstance(one, dict) and "max3" in one:
                self._hear_max3(phone_id, one, now, lock_rssi, lock_ms, by)
        self._phones_note(None)
        return True

    def _log_raw(self, phone_id: str, one: Any, body: dict[str, Any]) -> None:
        """The raw adverts a board sends with a phone's entry, as one
        `phone_raw` record in the phone feed's logs file (owner, 2026-11-13:
        "each phone, add raw for sure. And n can just count from raw").
        Logged and nothing else: no reading, sensor or
        rule takes them, and `max3` / `med1` are read as before.

        `raw` is the adverts the board heard since its previous reply, oldest
        first, each `[age in ms when the reply was built, signal]`; `n` is
        how many. `tot` is the board's count since it was given the list (a
        rise larger than the adverts received means a reply never arrived),
        `drop` those the board left out of `raw`. `since_ms` and `listen_ms`
        are the reply's own: the span `raw` covers and how much of it the
        board's scan was running. Written only when there is an advert or a
        dropped one, so a silent phone adds no line; an entry without `raw`
        writes nothing."""
        if self.readings_logs is None or not isinstance(one, dict):
            return
        raw = one.get("raw")
        if not isinstance(raw, list):
            return
        pairs = _raw_pairs(raw)
        drop = _raw_int(one.get("drop"))
        if not pairs and not drop:
            return
        self.readings_logs(
            "phone_raw",
            phone=next((n for pid, n in self.card_phones if pid == phone_id), None),
            raw=pairs, n=len(pairs), tot=_raw_int(one.get("tot")), drop=drop,
            since_ms=_raw_int(body.get("since_ms")), listen_ms=_raw_int(body.get("listen_ms")))

    def _feed_raw(self, phone_id: str, one: Any) -> None:
        """The reply's newest raw advert of the phone (the last pair of
        `raw`) and the board's running count (`tot`), to the feed for the
        phone's Raw RSSI and Adverts sensors (rework #26,
        `BoardFeed.raw`). No rule or gate reads either. An entry without
        them gives nothing. Never raises."""
        if not isinstance(one, dict):
            return
        pairs = _raw_pairs(one.get("raw"))
        newest = pairs[-1][1] if pairs else None
        tot = _raw_int(one.get("tot"))
        if newest is None and tot is None:
            return
        try:
            self.feed.raw(phone_id, newest, tot)
        except Exception:  # noqa: BLE001 - the sensors never stop the feed
            pass

    def _hear_max3(self, phone_id: str, one: dict[str, Any], now: float,
                   lock_rssi: int | None, lock_ms: int | None, by: str | None) -> None:
        """One phone entry (MS-1, MS1-01): the M5 hears a phone while its
        3 s max is not blank. A number is a hearing stamped at the reply's
        arrival; null is the board's blank, which is no hearing but cuts the
        max off. The board's `rise3` is not read here."""
        def _num(key: str) -> int | None:
            value = one.get(key)
            return int(value) if isinstance(value, (int, float)) else None

        name = next((n for pid, n in self.card_phones if pid == phone_id), None)
        if _num("max3") is None:
            window: dict[str, Any] = {"max3": None}
            if "med1" in one:
                window["median1"] = _num("med1")
            changed = self.feed.window(phone_id, window)
            if changed and self.readings_logs is not None:
                self.readings_logs("phone_window", phone=name, **changed,
                                   lock_rssi=lock_rssi, lock_ms=lock_ms, by=by)
            return
        self.feed.copies[phone_id] = (now, _num("max3"))
        self.feed.heard(phone_id, {"at": now, "median1": _num("med1"), "max3": _num("max3")})
        if self.readings_logs is not None:
            self.readings_logs(
                "phone_reading", phone=name, median1=_num("med1"), max3=_num("max3"),
                lock_rssi=lock_rssi, lock_ms=lock_ms, by=by)

    def _feed_reply(self, body: dict[str, Any],
                    asked: float) -> tuple[int | None, int | None, str | None]:
        """One `feed_reply` record per answer, in the phone feed's logs file
        (owner, 2026-10-19: "For now do per reply"); returns the answer's
        lock signal, its age and why it went, for the phone records.

        Step SF (SF-30, SF-31): the lock slot is read whole. `kind` is the
        type of the advert the line answered (`gsn` / `encrypted`, else
        None), `gsn` its counter (an int, else None), `flag` a `by: flag`
        line's burst flag record, the dict as the board gave it (the
        heartbeat checks it). The keys decide, never the version."""
        now = _monotonic()
        by = (body.get("by")
              if body.get("by") in ("advert", "timer", "phone", "beat", "flag") else None)
        lock = body.get("lock") if isinstance(body.get("lock"), dict) else {}
        lock_rssi = lock.get("rssi")
        lock_rssi = int(lock_rssi) if isinstance(lock_rssi, (int, float)) else None
        lock_ms = lock.get("ms")
        lock_ms = int(lock_ms) if isinstance(lock_ms, (int, float)) else None
        kind = lock.get("kind") if lock.get("kind") in (GSN, ENCRYPTED) else None
        gsn = lock.get("gsn")
        gsn = gsn if isinstance(gsn, int) and not isinstance(gsn, bool) else None
        flag = lock.get("flag") if isinstance(lock.get("flag"), dict) else None
        flag_kind = flag.get("kind") if flag and flag.get("kind") in (GSN, ENCRYPTED) else None
        flag_on = flag.get("on") if flag and isinstance(flag.get("on"), bool) else None
        gap = self.feed_timing.reply(now, by, lock_ms)
        self._answer_to_heartbeat(by, lock_rssi, now, kind=kind, gsn=gsn, flag=flag)
        if self.readings_logs is not None:
            # The board's own span: the time since its previous reply and how
            # much of it its scan was running. On every reply, so a span with no
            # phone heard still says whether the board was listening.
            span = {key: (int(body[key]) if isinstance(body[key], (int, float))
                          and not isinstance(body[key], bool) else None)
                    for key in ("since_ms", "listen_ms") if key in body}
            if "since_ms" in span:
                span["board_since_ms"] = span.pop("since_ms")
            self.readings_logs(
                "feed_reply", by=by, lock_rssi=lock_rssi, lock_ms=lock_ms,
                kind=kind, gsn=gsn, flag_kind=flag_kind, flag_on=flag_on,
                since_last_ms=gap, ask_ms=max(0, round((now - asked) * 1000)),
                phones_heard=sum(1 for one in body.get("phones") or []
                                 if isinstance(one, dict)
                                 and isinstance(one.get("max3"), (int, float))),
                **span)
        share, replies = self.feed_timing.timer_share()
        problem = None
        if by is not None and share is not None and self.watched() is not None:
            problem = "not_hearing_lock" if share > FEED_TIMER_SHARE else None
        if share is not None or by is None:
            self._feed_problem = self._note_once(
                self._feed_problem, problem, "sidecar_feed_timer_share",
                {"timer_share": None if share is None else round(share, 2),
                 "replies": replies})
        return lock_rssi, lock_ms, by

    def _lock_heartbeat(self) -> Any:
        """The heartbeat of the lock the board watches (`watched`), or None:
        no such lock, its entry not loaded, or no heartbeat started. Never
        raises."""
        try:
            entry_id = getattr(self.watched(), "entry_id", None)
            if entry_id is None:
                return None
            for entry in self.hass.config_entries.async_entries(DOMAIN):
                if entry.entry_id == entry_id:
                    link = getattr(getattr(entry, "runtime_data", None), "link", None)
                    return getattr(link, "heartbeat", None)
        except Exception:  # noqa: BLE001 - the card must never fail for it
            return None
        return None

    def _learn_beat(self) -> None:
        """`beat_interval_ms` from the beat clock of the lock the board
        watches, for the ask about to go (B1-21): one beat, rounded to the
        ms, once the clock has measured it; None (the ask then carries
        `PHONE_MS_DEFAULT`) while it has not. With no heartbeat to read it
        is left as it was. Never raises: the ask must go."""
        heartbeat = self._lock_heartbeat()
        if heartbeat is None:
            return
        try:
            interval = heartbeat.tracker.clock.interval_s()
        except Exception:  # noqa: BLE001 - a clock that cannot be read is unknown
            interval = None
        measured = (isinstance(interval, (int, float)) and not isinstance(interval, bool)
                    and interval > 0)
        self.beat_interval_ms = round(interval * 1000) if measured else None

    def _answer_to_heartbeat(self, by: str | None, lock_rssi: int | None, now: float, *,
                             kind: str | None = None, gsn: int | None = None,
                             flag: dict[str, Any] | None = None) -> None:
        """Every answer that carries the lock's signal goes to the heartbeat of
        the lock the board watches (`watched`) with why it went (B1-39);
        only a `by: advert` answer is a copy there; the heartbeat decides. A
        line with no lock signal (a `phone`, `beat` or `timer` line, BG-22) is
        not passed: it says nothing about
        the lock's beat -- unless it is a `by: flag` line with its burst flag
        record (`flag`, Step SF, SF-30), which goes with its null signal; any
        other line with no signal is stopped whatever it carries (the Step SF
        review). `kind`, `gsn` and
        `flag` go as `_feed_reply` read them. `now` is its arrival, on the
        radios' monotonic clock. Never raises."""
        if lock_rssi is None and not (by == "flag" and flag is not None):
            return
        heartbeat = self._lock_heartbeat()
        answer = getattr(heartbeat, "sidecar_answer", None)
        if answer is None:
            return
        try:
            answer(self.name, lock_rssi, by=by or "", t=now, kind=kind, gsn=gsn, flag=flag)
        except Exception:  # noqa: BLE001 - the heartbeat must never stop the feed
            pass

    def _phone_ms(self) -> int:
        """The delay for the next ask's phone answers, in milliseconds: one
        beat of the lock when the clock has measured it, else
        `PHONE_MS_DEFAULT`, and never over one second (owner, 2026-10-21:
        "we don't want to delay phone rssi to over 1 per sec").

        With the measured beat `b`: up to 1,000 ms it is `b`; over that, it
        is `b` divided by the smallest whole number that brings it to 1,000
        or less (a 1,400 ms beat gives 700, a 2,500 ms beat gives 833, so
        phones are answered two or three times a beat, not once a slow
        one). The board only takes 100 to 5,000, so a value the rule
        cannot bring into that range is held to it."""
        beat = self.beat_interval_ms
        if not (isinstance(beat, (int, float)) and not isinstance(beat, bool) and beat > 0):
            return PHONE_MS_DEFAULT
        if beat > 1000:
            beat /= int(-(-beat // 1000))        # the smallest whole n with beat / n <= 1000
        return min(5000, max(100, round(beat)))

    async def _async_rssi(self, board: Sidecar, wait_ms: int) -> dict[str, Any]:
        """One `lockly_rssi` ask. Its reply is evidence for the connection
        the board has now (Step G): the explicit role and the version it
        carries are kept against the places taken before the await, and a
        failed, cancelled or unreadable ask clears both until a good reply.
        Returns the reply's body (`{}` for none); raises as `execute` does."""
        role_token = self._evidence_request("role")
        version_token = self._evidence_request("version")
        self._learn_beat()
        try:
            # `phone_ms` rides on every ask.
            data = {"timeout_ms": wait_ms, "phone_ms": self._phone_ms()}
            result = await execute(board, "lockly_rssi", data,
                                   want_data=True, timeout=wait_ms / 1000 + 5)
            body = response_body(result)
            if not isinstance(body, dict):
                raise ValueError("lockly_rssi: body is not an object")
        except BaseException:
            # Nothing was learned, on a cancel included.
            self._apply_evidence(role_token, None)
            self._apply_evidence(version_token, None)
            raise
        self._apply_evidence(role_token, body.get("role"))
        self._apply_evidence(version_token, body.get("version"))
        return body
