"""What a lock's credential refusal leads to (owner, 2026-10-24).

The lock answers a frame it will not run with one error byte. Three of them
read as credentials: `F3` ("master code error"), `FA` ("unknown command") and
`FF` ("wrong password"). None of them says why, and a frame that reached the
lock damaged can earn any of them, so one refusal is no reason to ask a person
to sign in. The vendor's apps (Lockly Home 1.5.7 and Lockly 3.3.4) never ask
on `F3` or `FA`, and ask the owner about `FF` only after fetching the codes
again. The owner's rule, counted per lock over the last hour:

- **`F3`:** nothing is shown. On a lock whose frames carry the one-time value
  from its last status, the next such frame reads status (`0x1E`) first.
- **`FA`:** the second within an hour fetches the codes again with the saved
  login, when one is saved, as `FF`'s second does (owner, 2026-12-05, rework
  #71: a lock reset and added again in the app answers `FA` to the old
  codes); the third, and any after it inside the hour, shows the app's own
  words, "System error. Please try again or contact customer service". `FA`
  never opens the sign-in.
- **`FF`:** the first does nothing more; the second fetches the codes again
  with the saved login, when one is saved; the third, and any after it inside
  the hour, shows "The lock returned a password error. Please log in again to
  fix it." and opens the sign-in.

Nothing here sends anything. Whether the refused request is tried again is its
caller's rule, not this module's (Step RT: a read by `read_policy`, a press by
`link_retry.py` or the lock-retry spot); every refusal outside the busy band
is counted here either way (RT-18), and the sign-in ends the attempts. Pure:
no Home Assistant import and no relative import.
"""

from __future__ import annotations

from collections import deque

REFUSAL_WINDOW_S = 3600.0
"""The hour the refusals are counted over, per lock and per code."""

SYSTEM_ERROR = "system_error"
"""Show the app's "System error" words (`FA`, the third on within the hour)."""

REFETCH = "refetch"
"""Fetch the codes again with the saved login (`FA` or `FF`, the second)."""

SIGN_IN = "sign_in"
"""Show the password-error words and open the sign-in (`FF`, the third on)."""

SYSTEM_ERROR_TEXT = "System error. Please try again or contact customer service"
"""Lockly Home 1.5.7's `cmd_error_fa`, word for word."""

PASSWORD_ERROR_TEXT = "The lock returned a password error. Please log in again to fix it."
"""The owner's words, 2026-10-24."""


class RefusalWindow:
    """Each credential code's refusals over the last `REFUSAL_WINDOW_S`, for
    one lock. Kept by the lock's address so it outlives a reload or a setup
    retry: a lock refusing every setup still reaches the third `FF`."""

    def __init__(self, window_s: float = REFUSAL_WINDOW_S) -> None:
        self.window_s = window_s
        self._seen: dict[int, deque[float]] = {}

    def note(self, code: int, now: float) -> int:
        """One refusal with `code` at `now` (a monotonic time): how many of
        that code the window now holds, this one included."""
        times = self._seen.setdefault(code, deque())
        while times and now - times[0] >= self.window_s:
            times.popleft()
        times.append(now)
        return len(times)

    def count(self, code: int, now: float) -> int:
        """How many refusals with `code` the window holds at `now`. Reads only."""
        return sum(1 for t in self._seen.get(code, ()) if now - t < self.window_s)


def action_for(code: int, count: int) -> str | None:
    """What the `count`-th refusal with `code` inside the hour leads to, or
    None for nothing beyond its record (every `F3`, the first `FA`, the first
    `FF`)."""
    if code == 0xFA:
        if count == 2:
            return REFETCH
        return SYSTEM_ERROR if count >= 3 else None
    if code == 0xFF:
        if count == 2:
            return REFETCH
        if count >= 3:
            return SIGN_IN
    return None


__all__ = [
    "PASSWORD_ERROR_TEXT", "REFETCH", "REFUSAL_WINDOW_S", "RefusalWindow", "SIGN_IN",
    "SYSTEM_ERROR", "SYSTEM_ERROR_TEXT", "action_for",
]
