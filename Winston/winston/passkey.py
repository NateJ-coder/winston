"""Checks a fingerprint sign-in made on his phone (a passkey). Used on the Pi, and again on his PC.

The fingerprint itself never leaves the phone. The phone keeps a private key that only his finger unlocks, and signs a
challenge with it. We keep the public key, which can only check. The Pi checks the signature when he opens the app. The PC
checks the same signature itself before it accepts a yes from the phone, so the Pi can't make one up.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import time
from urllib.parse import urlsplit

PRESENT, VERIFIED = 0x01, 0x04       # a finger touched it, and it was the right one
SESSION_SECONDS = 8 * 3600           # the longest one sign-in may count, however busy he is


class Refused(ValueError):
    """The sign-in doesn't hold up."""


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(text) -> bytes:
    if not isinstance(text, str) or len(text) > 8192 or not re.fullmatch(r"[A-Za-z0-9_-]*", text):
        raise Refused("unreadable")
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except ValueError:
        raise Refused("unreadable") from None


def challenge(purpose: str, device: str, now: float) -> str:
    """Says what it is for and when it was made, so an old or borrowed signature is recognised as one."""
    return b64(f"winston|{purpose}|{device}|{int(now)}|{secrets.token_hex(16)}".encode())


def _parts(text: str) -> list:
    try:
        return unb64(text).decode("ascii").split("|")
    except UnicodeDecodeError:
        raise Refused("unreadable") from None


def _checked(client_data: bytes, authenticator: bytes, kind: str, url: str) -> str:
    """The challenge, once everything around it is right."""
    try:
        said = json.loads(client_data)
    except ValueError:
        raise Refused("unreadable") from None
    if not isinstance(said, dict) or said.get("type") != kind or said.get("origin") != origin(url) or said.get("crossOrigin") is True:
        raise Refused("made for something else")
    if len(authenticator) < 37 or authenticator[:32] != hashlib.sha256(host(url).encode()).digest():
        raise Refused("made for another site")
    if authenticator[32] & (PRESENT | VERIFIED) != PRESENT | VERIFIED:
        raise Refused("no fingerprint was given")
    return str(said.get("challenge") or "")


def host(url: str) -> str:
    return urlsplit(url).hostname or ""


def origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def _key(public_key: str):
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import load_der_public_key

    try:
        key = load_der_public_key(unb64(public_key))
    except ValueError:
        raise Refused("unusable key") from None
    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
        raise Refused("unusable key")
    return key


def added(answer: dict, wanted: str, url: str) -> dict:
    """A phone being added. Returns the key to keep: {"id", "public_key"}."""
    data = unb64(answer.get("authenticator_data"))
    if not secrets.compare_digest(_checked(unb64(answer.get("client_data")), data, "webauthn.create", url), wanted):
        raise Refused("not the one that was asked for")
    size = int.from_bytes(data[53:55], "big")
    if not data[32] & 0x40 or not 16 <= size <= 1023 or b64(data[55:55 + size]) != answer.get("id"):
        raise Refused("unreadable")
    _key(answer.get("public_key"))
    return {"id": answer["id"], "public_key": answer["public_key"]}


def signed(answer: dict, public_key: str, url: str, device: str, now: float, wanted: str = "", within: float = SESSION_SECONDS) -> float:
    """When he signed in, if this really is his fingerprint's signature for this Winston and it is recent enough."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec

    client_data, data = unb64(answer.get("client_data")), unb64(answer.get("authenticator_data"))
    asked = _checked(client_data, data, "webauthn.get", url)
    if wanted and not secrets.compare_digest(asked, wanted):
        raise Refused("not the one that was asked for")
    parts = _parts(asked)
    if len(parts) != 5 or parts[:3] != ["winston", "open", device] or not parts[3].isdigit():
        raise Refused("made for something else")
    if not -300 <= now - int(parts[3]) <= within:
        raise Refused("too old")
    try:
        _key(public_key).verify(unb64(answer.get("signature")), data + hashlib.sha256(client_data).digest(), ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        raise Refused("not his") from None
    return float(parts[3])


def kept(answer) -> dict:
    """Only the four fields a later check needs."""
    if not isinstance(answer, dict):
        raise Refused("unreadable")
    out = {key: answer.get(key) for key in ("id", "client_data", "authenticator_data", "signature")}
    if not all(isinstance(v, str) and 0 < len(v) <= 8192 for v in out.values()):
        raise Refused("unreadable")
    return out


def fresh(seconds: float, at: float | None) -> bool:
    return at is not None and time.time() - at < seconds
