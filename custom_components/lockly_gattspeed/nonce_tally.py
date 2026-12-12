"""How often an older-command lock refuses a frame that carries its nonce, and
how old that nonce was (owner, 2026-11-19: "i want to keep track of how often
and average nonce send F3"; 2026-11-20: "count and logs. but on background").

One tally per lock, kept since the integration loaded: a restart starts it
again, and the logs files keep every record, so a longer count is read from
them. It is written on the `stale_nonce_or_credential` record only; nothing
waits on it, shows it or stores it.

Counted: every frame that carries the nonce and was answered (`sent`), and
the `F3`s among them (`refused`), with the age of the nonce each `F3` met: the
seconds since the status read that issued it, or None when no status read has
been made. Never the nonce itself.

Pure: no Home Assistant import and no relative import. Nothing here sends.
"""

from __future__ import annotations


class NonceTally:
    """The count of one lock's answered nonce-carrying frames and their `F3`s."""

    def __init__(self) -> None:
        self.of = 0
        """Frames that carry the nonce and were answered, the refused included."""
        self.n = 0
        """The `F3`s among them."""
        self._age_sum = 0.0
        self._aged = 0
        """The `F3`s whose nonce had a known age (a status read had been made)."""

    def sent(self) -> None:
        """A frame that carries the nonce was answered, whatever the answer."""
        self.of += 1

    def refused(self, age_s: float | None) -> dict[str, float | int | None]:
        """That answer was an `F3`, on a nonce `age_s` seconds old (None when
        no status read has been made). Returns the record's four fields.

        `mean_age_s` is the mean over the `F3`s whose age was known, None
        while there is none."""
        self.n += 1
        if age_s is not None:
            self._age_sum += age_s
            self._aged += 1
        return {
            "nonce_age_s": None if age_s is None else round(age_s, 1),
            "n": self.n,
            "of": self.of,
            "mean_age_s": round(self._age_sum / self._aged, 1) if self._aged else None,
        }
