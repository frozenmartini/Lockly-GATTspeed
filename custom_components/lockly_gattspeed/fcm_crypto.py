"""The web-push decrypt for Firebase Cloud Messaging, and its key pair.

A push that arrives over Google's channel carries its text encrypted to a key
pair this integration made when it registered: the `aesgcm` content encoding
of web push. The message's `crypto-key` header holds the sender's public point
(`dh=`), its `encryption` header the salt (`salt=`), and the body is records
of AES-128-GCM. This module makes that key pair and auth secret and decrypts
such a body.

It is written by hand on `cryptography` alone, so the integration needs no
`http_ece` package (rework #49), and it fixes one thing on the way: FCM sends
the two header values as base64 without padding, which the firebase-messaging
project's client hands to a decoder that refuses them, so every value here is
padded before it is decoded. The steps follow `http_ece`'s `aesgcm` decrypt,
and the key pair is made exactly as the firebase-messaging project
(https://github.com/sdb9696/firebase-messaging) makes it, under its MIT
License (quoted in `fcm_client.py`).

Every failure raises `DecryptError`, whose message names the step that failed
and never holds a key, a byte of the body or its text.
"""

from __future__ import annotations

import base64
import os
import struct

from cryptography.exceptions import InvalidTag, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

RECORD_SIZE = 4096

_TAG_BYTES = 16
_RECORD_BYTES = RECORD_SIZE + _TAG_BYTES
_SALT_BYTES = 16
_KEY_BYTES = 16
_NONCE_BYTES = 12
_PAD_PREFIX_BYTES = 2


class DecryptError(ValueError):
    """A push body that could not be decrypted; the message names the step."""


def b64decode(text: str) -> bytes:
    """Urlsafe base64, padded first, so FCM's unpadded values decode."""
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (ValueError, TypeError):
        raise DecryptError("a value is not base64") from None


def header_value(header: str, name: str) -> str:
    """The text after `<name>=` up to the next `;` ("dh=AB;p256ecdsa=x", "dh" -> "AB")."""
    return header.split(f"{name}=", 1)[-1].split(";", 1)[0]


def generate_keys() -> dict[str, str]:
    """A new P-256 key pair and auth secret, as the firebase-messaging client makes them.

    "private" is the PKCS8 DER, "public" the 65-byte uncompressed point and
    "secret" 16 random bytes, each urlsafe base64 with padding.
    """
    private_key = ec.generate_private_key(ec.SECP256R1())
    serialized_private = private_key.private_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    serialized_public = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return {
        "public": base64.urlsafe_b64encode(serialized_public[26:]).decode("ascii"),
        "private": base64.urlsafe_b64encode(serialized_private).decode("ascii"),
        "secret": base64.urlsafe_b64encode(os.urandom(16)).decode("ascii"),
    }


def _hkdf(length: int, salt: bytes, info: bytes, material: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(material)


def _length_prefixed(point: bytes) -> bytes:
    return struct.pack("!H", len(point)) + point


def decrypt(raw: bytes, *, dh_b64: str, salt_b64: str, private_b64: str, secret_b64: str) -> bytes:
    """Decrypt an `aesgcm` web-push body sent to our key pair."""
    sender_point = b64decode(dh_b64)
    salt = b64decode(salt_b64)
    der = b64decode(private_b64)
    auth_secret = b64decode(secret_b64)

    try:
        private_key = serialization.load_der_private_key(der, password=None)
    except (ValueError, TypeError, UnsupportedAlgorithm):
        raise DecryptError("the private key is not a key") from None
    if not isinstance(private_key, ec.EllipticCurvePrivateKey):
        raise DecryptError("the private key is not an EC key")
    try:
        sender_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), sender_point)
    except (ValueError, TypeError):
        raise DecryptError("the sender's dh is not a P-256 point") from None
    if len(salt) != _SALT_BYTES:
        raise DecryptError("the salt is not 16 bytes")

    try:
        shared = private_key.exchange(ec.ECDH(), sender_key)
    except (ValueError, TypeError):
        raise DecryptError("the key exchange failed") from None
    receiver_point = private_key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    context = b"P-256\0" + _length_prefixed(receiver_point) + _length_prefixed(sender_point)
    ikm = _hkdf(32, auth_secret, b"Content-Encoding: auth\0", shared)
    key = _hkdf(_KEY_BYTES, salt, b"Content-Encoding: aesgcm\0" + context, ikm)
    nonce = _hkdf(_NONCE_BYTES, salt, b"Content-Encoding: nonce\0" + context, ikm)

    if len(raw) % _RECORD_BYTES == 0:
        raise DecryptError("the body is truncated")

    cipher = AESGCM(key)
    (mask,) = struct.unpack("!Q", nonce[4:])
    result = b""
    for counter, start in enumerate(range(0, len(raw), _RECORD_BYTES)):
        record = bytes(raw[start : start + _RECORD_BYTES])
        iv = nonce[:4] + struct.pack("!Q", counter ^ mask)
        try:
            data = cipher.decrypt(iv, record, None)
        except (InvalidTag, ValueError):
            raise DecryptError("a record did not decrypt") from None
        if len(data) < _PAD_PREFIX_BYTES:
            raise DecryptError("a record has no padding length")
        pad = int.from_bytes(data[:_PAD_PREFIX_BYTES], "big")
        end = _PAD_PREFIX_BYTES + pad
        if end > len(data) or data[_PAD_PREFIX_BYTES:end] != bytes(pad):
            raise DecryptError("a record's padding is bad")
        result += data[end:]
    return result
