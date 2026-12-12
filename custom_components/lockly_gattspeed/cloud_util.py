"""Three small helpers every Lockly cloud caller shares (Stage B, step 10).

They lived in the Wi-Fi push listener until Stage B step 10 moved it into the
development overlay; the listener is public again (Step W2, 2026-10) and still
imports them from here. The token cache (`token_cache.py`) needs them too, so
they are here, once. Standard library only: no
Home Assistant, no file, socket or account work, nothing done at import.

- `StopListening` is the one terminal "no session can ever be made with what
  the entry holds" exception. The token cache's `NoStoredLogin` and
  `LoginRejected` subclass it, and the Wi-Fi push listener ends on it
  rather than retry. It has to be this one class object for that catch to
  work, so nothing may define another.
- `strip_bearer` takes the `Bearer ` prefix off a token, and nothing else.
- `utc` writes wall-clock seconds as a UTC stamp, to the second.
"""

from __future__ import annotations

import time


def utc(seconds: float) -> str:
    """Wall-clock seconds as a UTC stamp, for the token's times in logs files."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


def strip_bearer(token: str) -> str:
    """The token without the `Bearer ` prefix the login header may carry.

    The REST API is sent the token verbatim (`cloud._post`); the broker and
    the JWT decoder want it bare. Exactly the case-sensitive leading
    `Bearer `: no whitespace is trimmed and no case is changed.
    """
    return token[7:] if token.startswith("Bearer ") else token


class StopListening(Exception):
    """No session can ever be made with what the entry holds; the listener
    ends rather than retry. `reason` is the loggable slug."""

    reason = "stopped"
