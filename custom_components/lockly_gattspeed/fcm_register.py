"""The device's registration for Cloud Notifications (rework #49).

The Cloud Notifications listener receives the notifications Lockly's push
server sends to phones, over Google's Firebase Cloud Messaging channel. For
that, this integration registers itself as one device, twice over:

- **with Google**: a check-in (Google's device pair), ``register3`` (a GCM
  token), a Firebase install and a web-push registration with a key pair made
  here (the FCM token). A device that is already registered is only checked
  in again with its stored pair at a later start, as the firebase-messaging
  library decides it; when every try fails, a new registration is made.
- **with Lockly's push server**: the FCM token is registered under a device
  id made here, and each lock's channel is added to (or removed from) that
  device; at the end, the device's registration is deleted.

Every call goes through the integration's own ``aiohttp`` session, handed in;
nothing here opens a session. The steps, tries, waits and time-outs of
Google's calls are the library's. Lockly's calls send the account's token
verbatim and wait the integration's own REST time-out. ``async_step`` writes
one ``fcm_register`` record per Lockly call; no record holds a token, the
device pair, a key, the device id, a channel, an address or a server's text.

Google's steps follow the firebase-messaging project
(https://github.com/sdb9696/firebase-messaging, its registration module),
which carries this notice:

MIT License

Copyright (c) 2017 Matthieu Lemoine
Copyright (c) 2023 Steven Beth

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

from __future__ import annotations

import asyncio
import base64
import json
import secrets
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from . import cloud_keys, fcm_crypto, fcm_wire
from .cloud import REQUEST_TIMEOUT_S, CloudTokenExpired, _timeout
from .fcm_client import CHROME_VERSION

T = TypeVar("T")

# ── Google's constants (the firebase-messaging library's; none is a secret) ──

GOOGLE_TIMEOUT_S = 3.0
"""The library's time-out of each of Google's calls, in seconds."""

TRY_WAIT_S = 1.0
"""The library's wait between tries, in seconds."""

CHECKIN_TRIES = 3
REGISTER3_TRIES = 4
WEBPUSH_TRIES = 2

CHROME_ID = "org.chromium.linux"
BUNDLE_ID = "receiver.push.com"

GCM_CHECKIN_URL = "https://android.clients.google.com/checkin"
GCM_REGISTER_URL = "https://android.clients.google.com/c2dm/register3"
GCM_SERVER_KEY_B64 = (
    "BDOU99-h67HcA6JeFXHbSNMu7e2yNNu3RzoMj8TM4W8"
    "8jITfq7ZmPvIM1Iv-4_l2LxQcYwhqby2xGpWwzjfAnG4"
)
"""Google's public web-push key (urlsafe base64, unpadded): the sender of a
``register3`` call. The same for everyone; not a secret."""
FCM_SEND_URL = "https://fcm.googleapis.com/fcm/send/"
FCM_REGISTRATION = "https://fcmregistrations.googleapis.com/v1/"
FCM_INSTALLATION = "https://firebaseinstallations.googleapis.com/v1/"
AUTH_VERSION = "FIS_v2"
SDK_VERSION = "w:0.6.6"

# ── Lockly's fixed values (the app's own; none is a secret) ──────────────────

PACKAGE_ID = "com.lockly.smartlock.home"
LOCALE = "EN"
APP_VERSION = 157
PLATFORM = "ANDROID"
SUPPORT = "FCM"
X_VERSION = "1.5.7"
X_APP_TYPE = "LOCKLY_HOME"
X_OS = "Android"

REFUSED_HTTP = (401, 403)
"""HTTP statuses that mean the account's token was refused."""

REFUSED_CODES = (403, 407, 408)
"""``errorCode`` values that mean the account's token was refused, whatever
the HTTP status: the codes the Lockly app renews its token on."""


class FcmRegisterError(Exception):
    """A step of Google's registration did not succeed.

    ``http`` is the failing call's HTTP status (None when no answer came) and
    ``cause`` the class name of the exception that ended the step, if one did.
    Neither the URL nor a server's text is kept.
    """

    def __init__(self, step: str, http: int | None = None, cause: str | None = None) -> None:
        super().__init__(f"google {step}: failed")
        self.step = step
        self.http = http
        self.cause = cause


class LocklyCallError(Exception):
    """A call to Lockly's push server was answered, but not with success.

    ``http`` is the HTTP status and ``code`` the server's ``errorCode`` (None
    when the body held none, or was not JSON).
    """

    def __init__(self, http: int | None, code: int | None) -> None:
        super().__init__(f"mpps: http {http}, code {code}")
        self.http = http
        self.code = code


@dataclass(frozen=True, repr=False)
class GoogleDevice:
    """This integration's registration with Google: the device pair, the
    web-push key pair and auth secret, and the FCM token. Every field is a
    credential; none is ever printed."""

    android_id: int
    security_token: int
    private_b64: str
    public_b64: str
    secret_b64: str
    fcm_token: str

    def __repr__(self) -> str:
        return "GoogleDevice(<hidden>)"


def _secs(started: float) -> float:
    return round(time.monotonic() - started, 2)


# ── Google ────────────────────────────────────────────────────────────────


def _checkin_answer(content: bytes, with_ids: bool,
                    android_id: int | None, security_token: int | None) -> tuple[int, int] | None:
    """The pair a check-in's HTTP 200 body answers with, or None when the
    try did not answer.

    A try with the stored pair answers when the body is a message at all;
    it gives the reply's pair when the reply holds both, else the stored
    one. A try without ids answers only with both (a first registration
    needs them).
    """
    if with_ids:
        try:
            fcm_wire.fields(content)
        except fcm_wire.WireError:
            return None
        try:
            return fcm_wire.checkin_response(content)
        except fcm_wire.WireError:
            return int(android_id), int(security_token)  # type: ignore[arg-type]
    try:
        return fcm_wire.checkin_response(content)
    except fcm_wire.WireError:
        return None


async def _checkin(session: Any, android_id: int | None, security_token: int | None
                   ) -> tuple[tuple[int, int] | None, int | None, str | None]:
    """The check-in's tries: (the pair or None, the last HTTP status, the
    class name of the last exception)."""
    with_ids = bool(android_id and security_token)
    payload = fcm_wire.checkin_request(chrome_version=CHROME_VERSION, android_id=android_id,
                                       security_token=security_token)
    http: int | None = None
    cause: str | None = None
    for _ in range(CHECKIN_TRIES):
        content: bytes | None = None
        try:
            async with session.request(
                "POST", GCM_CHECKIN_URL,
                headers={"Content-Type": "application/x-protobuf"},
                data=payload, timeout=_timeout(GOOGLE_TIMEOUT_S),
            ) as resp:
                http, cause = resp.status, None
                if resp.status == 200:
                    content = await resp.read()
        except Exception as err:  # noqa: BLE001 -- the library retries on any error
            http, cause = None, type(err).__name__
            # After an exception the next try sends the same payload.
            await asyncio.sleep(TRY_WAIT_S)
            continue
        if content:
            pair = _checkin_answer(content, with_ids, android_id, security_token)
            if pair is not None:
                return pair, http, None
        # A try that did not answer: the next one goes without the ids.
        payload = fcm_wire.checkin_request(chrome_version=CHROME_VERSION)
        with_ids = False
        await asyncio.sleep(TRY_WAIT_S)
    return None, http, cause


async def _register3(session: Any, android_id: int, security_token: int) -> str:
    """``register3``: the GCM token, or `FcmRegisterError`."""
    headers = {
        "Authorization": f"AidLogin {android_id}:{security_token}",
        "Content-Type": "application/x-www-form-urlencoded",
    }
    body = {
        "app": CHROME_ID,
        "X-subtype": f"wp:{BUNDLE_ID}#{uuid.uuid4()}",
        "device": str(android_id),
        "sender": GCM_SERVER_KEY_B64,
    }
    http: int | None = None
    cause: str | None = None
    for _ in range(REGISTER3_TRIES):
        http = None
        try:
            async with session.request(
                "POST", GCM_REGISTER_URL, headers=headers, data=body,
                timeout=_timeout(GOOGLE_TIMEOUT_S),
            ) as resp:
                http, cause = resp.status, None
                text = await resp.text()
            if "Error" in text:
                await asyncio.sleep(TRY_WAIT_S)
                continue
            return text.split("=")[1]
        except Exception as err:  # noqa: BLE001 -- the library retries on any error
            cause = type(err).__name__
            await asyncio.sleep(TRY_WAIT_S)
    raise FcmRegisterError("register3", http, cause)


async def _install(session: Any) -> str:
    """The Firebase install (one try): its auth token, or `FcmRegisterError`."""
    fid = bytearray(secrets.token_bytes(17))
    # The first four bits are the FID header, 0b0111.
    fid[0] = 0b01110000 + (fid[0] % 0b00010000)
    heartbeat = base64.b64encode(json.dumps({"heartbeats": [], "version": 2}).encode()).decode()
    headers = {
        "x-firebase-client": heartbeat,
        "x-goog-api-key": cloud_keys.FIREBASE_API_KEY,
    }
    payload = {
        "appId": cloud_keys.FIREBASE_APP_ID,
        "authVersion": AUTH_VERSION,
        "fid": base64.b64encode(bytes(fid)).decode(),
        "sdkVersion": SDK_VERSION,
    }
    url = FCM_INSTALLATION + f"projects/{cloud_keys.FIREBASE_PROJECT_ID}/installations"
    http: int | None = None
    try:
        async with session.request(
            "POST", url, headers=headers, data=json.dumps(payload),
            timeout=_timeout(GOOGLE_TIMEOUT_S),
        ) as resp:
            http = resp.status
            if resp.status != 200:
                raise FcmRegisterError("install", http)
            reply = await resp.json(content_type=None)
        return reply["authToken"]["token"]
    except FcmRegisterError:
        raise
    except Exception as err:  # noqa: BLE001 -- any failure ends the step
        raise FcmRegisterError("install", http, type(err).__name__) from None


async def _webpush(session: Any, install_token: str, gcm_token: str,
                   keys: dict[str, str]) -> str:
    """The web-push registration: the FCM token, or `FcmRegisterError`."""
    headers = {
        "x-goog-api-key": cloud_keys.FIREBASE_API_KEY,
        "x-goog-firebase-installations-auth": install_token,
    }
    payload = {
        "web": {
            "applicationPubKey": None,
            "auth": keys["secret"],
            "endpoint": FCM_SEND_URL + gcm_token,
            "p256dh": keys["public"],
        }
    }
    url = FCM_REGISTRATION + f"projects/{cloud_keys.FIREBASE_PROJECT_ID}/registrations"
    http: int | None = None
    cause: str | None = None
    reply: Any = None
    for _ in range(WEBPUSH_TRIES):
        try:
            async with session.request(
                "POST", url, headers=headers, data=json.dumps(payload),
                timeout=_timeout(GOOGLE_TIMEOUT_S),
            ) as resp:
                http, cause = resp.status, None
                if resp.status == 200:
                    reply = await resp.json(content_type=None)
                    break
        except Exception as err:  # noqa: BLE001 -- the library retries on any error
            http, cause = None, type(err).__name__
            # The library waits only after an exception.
            await asyncio.sleep(TRY_WAIT_S)
    else:
        raise FcmRegisterError("webpush", http, cause)
    token = reply.get("token") if isinstance(reply, dict) else None
    if not isinstance(token, str) or not token:
        raise FcmRegisterError("webpush", http)
    return token


async def async_register_google(session: Any) -> GoogleDevice:
    """A new registration with Google: the keys, a check-in without ids,
    ``register3``, the Firebase install and the web-push registration.
    Raises `FcmRegisterError` when a step does not succeed."""
    keys = fcm_crypto.generate_keys()
    pair, http, cause = await _checkin(session, None, None)
    if pair is None:
        raise FcmRegisterError("checkin", http, cause)
    android_id, security_token = pair
    gcm_token = await _register3(session, android_id, security_token)
    install_token = await _install(session)
    fcm_token = await _webpush(session, install_token, gcm_token, keys)
    return GoogleDevice(
        android_id=android_id,
        security_token=security_token,
        private_b64=keys["private"],
        public_b64=keys["public"],
        secret_b64=keys["secret"],
        fcm_token=fcm_token,
    )


async def async_checkin_or_register(session: Any, stored: GoogleDevice | None,
                                    log: Callable[..., None]) -> tuple[GoogleDevice | None, bool]:
    """The library's ``checkin_or_register``: a stored device is checked in
    with its pair, and any answer keeps it (the reply's ids are not kept);
    with no stored device, or when every try fails, a new registration is
    made (a new FCM token).

    Returns (the device to listen with, or None when none could be had;
    True when it is a new registration). Never raises but `CancelledError`.
    """
    if stored is not None:
        started = time.monotonic()
        try:
            pair = (await _checkin(session, stored.android_id, stored.security_token))[0]
        except Exception:  # noqa: BLE001 -- never raises; the tries catch every call's error
            pair = None
        log("fcm_register", step="checkin", result="ok" if pair is not None else "failed",
            secs=_secs(started))
        if pair is not None:
            return stored, False
    started = time.monotonic()
    try:
        device = await async_register_google(session)
    except FcmRegisterError as err:
        log("fcm_register", step="google", result="failed", secs=_secs(started),
            http=err.http, error=err.cause)
        return None, False
    except Exception as err:  # noqa: BLE001 -- never raises; the class name only
        log("fcm_register", step="google", result="failed", secs=_secs(started),
            http=None, error=type(err).__name__)
        return None, False
    log("fcm_register", step="google", result="ok", secs=_secs(started), http=200, error=None)
    return device, True


# ── Lockly's push server ──────────────────────────────────────────────────


def new_device_id() -> str:
    """A new device id for Lockly's push server, made once and stored."""
    return uuid.uuid4().hex


async def _lockly(session: Any, method: str, path: str, token: str, step: str, *,
                  params: dict[str, str] | None = None, body: dict[str, Any] | None = None,
                  extra: dict[str, str] | None = None) -> dict:
    """One call to Lockly's push server: its JSON body on success (HTTP 200,
    ``errorCode`` 0).

    A refused token (HTTP 401 or 403, or ``errorCode`` 403, 407 or 408) is
    `CloudTokenExpired`, so the token front renews once; any other answer
    that is not success is `LocklyCallError`. An aiohttp error passes up as
    it is.
    """
    headers = {"Content-Type": "application/json; charset=UTF-8"}
    if token:
        # The account's token is sent verbatim, as `cloud._post` sends it:
        # no `Bearer ` prefix is added or stripped.
        headers["Authorization"] = token
    headers.update(extra or {})
    async with session.request(
        method, cloud_keys.MPPS_BASE + path, headers=headers, params=params, json=body,
        timeout=_timeout(REQUEST_TIMEOUT_S),
    ) as resp:
        status = resp.status
        text = await resp.text()
    try:
        reply = json.loads(text)
    except ValueError:
        reply = None
    code = reply.get("errorCode") if isinstance(reply, dict) else None
    if status in REFUSED_HTTP or code in REFUSED_CODES:
        err = CloudTokenExpired(f"mpps {step}: refused",
                                cod=str(status if status in REFUSED_HTTP else code), step=step)
        err.http = status  # type: ignore[attr-defined]
        err.code = code  # type: ignore[attr-defined]
        raise err
    if status != 200 or not isinstance(reply, dict) or code != 0:
        raise LocklyCallError(status, code if isinstance(code, int) else None)
    return reply


async def async_registrations(session: Any, token: str, device_id: str, fcm_token: str) -> dict:
    """Register the FCM token with Lockly's push server under the device id."""
    body = {
        "packageId": PACKAGE_ID,
        "locale": LOCALE,
        "token": fcm_token,
        "deviceId": device_id,
        "appVersion": APP_VERSION,
        "support": SUPPORT,
        "platform": PLATFORM,
    }
    extra = {
        "x-version": X_VERSION,
        "x-app-type": X_APP_TYPE,
        "x-os": X_OS,
        "x-client-id": device_id,
    }
    return await _lockly(session, "POST", "registrations", token, "registrations",
                         body=body, extra=extra)


async def async_channel_list(session: Any, token: str, device_id: str) -> list[str]:
    """The channels Lockly's push server holds for the device, lower-cased."""
    reply = await _lockly(session, "GET", "channel", token, "channels",
                          params={"platform": PLATFORM, "device": device_id})
    data = reply.get("data")
    source = (data if isinstance(data, dict) else reply).get("channels")
    if not isinstance(source, list):
        return []
    return [item.lower() for item in source if isinstance(item, str)]


async def async_channel(session: Any, token: str, device_id: str, channel: str,
                        operation: str) -> dict:
    """Add (``"ADD"``) or remove (``"REMOVE"``) one channel, for this device
    only."""
    body = {
        "channelOperats": [{"channel": channel, "operat": operation, "forAllDevice": False}],
        "device": device_id,
        "platform": PLATFORM,
    }
    step = "channel_add" if operation == "ADD" else "channel_remove"
    return await _lockly(session, "POST", "channel", token, step, body=body)


async def async_unregister(session: Any, token: str, device_id: str) -> dict:
    """Delete the device's registration with Lockly's push server."""
    return await _lockly(session, "DELETE", "registrations", token, "unregister",
                         params={"platform": PLATFORM, "deviceId": device_id})


async def async_step(log: Callable[..., None], step: str,
                     call: Callable[[], Awaitable[T]]) -> T | None:
    """Time one Lockly call and write one ``fcm_register`` record.

    Returns the call's result, or None when it failed. The record names the
    exception's class, never its text (an aiohttp error's text holds the
    address, and the unregister's address holds the device id). Never raises
    but `CancelledError`.
    """
    started = time.monotonic()
    try:
        result = await call()
    except Exception as err:  # noqa: BLE001 -- a failed call is logged, not raised
        http = code = None
        if isinstance(err, (LocklyCallError, CloudTokenExpired)):
            http = getattr(err, "http", None)
            code = getattr(err, "code", None)
        log("fcm_register", step=step, result="failed", http=http, code=code,
            secs=_secs(started), error=type(err).__name__)
        return None
    log("fcm_register", step=step, result="ok", http=200, code=0, secs=_secs(started))
    return result
