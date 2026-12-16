"""
FocusFlow Pairing Module
Setting up a new tablet from the tablet itself, instead of with
./focusflow-token on the Pi:

  1. A tablet without a key asks for a pairing (no key needed). It gets a
     short code to show, and a secret it keeps to itself.
  2. The tablet shows the code, and a QR code with a link to it, which a
     parent scans with their phone (or types the code into the admin page).
  3. The parent, signed in with a parent key, names the tablet and approves
     it. That makes a tablet token, which only shows the display.
  4. The tablet, still asking with its secret, gets the token once.

Anyone on the network can ask for a pairing, but only a parent can approve
one, and only the device holding the secret receives the token: seeing or
scanning the code on the screen isn't enough. Pairings expire after
PAIR_TTL_SECONDS and are kept in Redis; at most MAX_PENDING wait at once.
"""
from __future__ import annotations

import hashlib
import hmac
import io
import os
import secrets
import time
from typing import Any

import segno

from state import redis_client

# Letters and digits that can't be confused when read off a screen.
ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"
CODE_LEN = 6
PAIR_TTL_SECONDS = 15 * 60
TOKEN_PICKUP_SECONDS = 2 * 60     # how long an approved token waits for the tablet
MAX_PENDING = 10
MAX_STARTS_PER_ADDRESS = 6        # per PAIR_TTL_SECONDS
ENABLED = os.environ.get("FOCUSFLOW_PAIRING", "on").strip().lower() not in ("off", "0", "no", "false")

_PREFIX = "pair:"
_PENDING = "pair:pending"         # sorted set: code -> expiry time
_RATE = "pair:rate:"              # per-address counter


class PairingError(ValueError):
    """A pairing request that can't be done; the message says why."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def normalise(code: Any) -> str | None:
    """A code as typed ("k7p-2qx", "K7P 2QX") in its stored form, or None."""
    if not isinstance(code, str):
        return None
    c = "".join(ch for ch in code.upper() if ch.isalnum())
    return c if len(c) == CODE_LEN and all(ch in ALPHABET for ch in c) else None


def pretty(code: str) -> str:
    return f"{code[:3]}-{code[3:]}"


def link(code: str) -> str:
    """What the QR code holds: opens the FocusFlow Admin app's pairing page."""
    return f"focusflow://admin/pair?code={code}"


def qr_svg(code: str) -> str:
    buf = io.BytesIO()
    segno.make(link(code), error="m").save(
        buf, kind="svg", scale=1, border=2, xmldecl=False, svgns=True,
        dark="#0B3D5C", light="#ffffff", omitsize=True)
    return buf.getvalue().decode()


def _prune() -> None:
    redis_client.zremrangebyscore(_PENDING, "-inf", time.time())


def start(address: str | None) -> dict[str, Any]:
    """A tablet asks to be set up. Returns the code, the secret to poll with,
    and the QR code."""
    if not ENABLED:
        raise PairingError("Setting up tablets from the tablet is turned off on this "
                           "FocusFlow server (FOCUSFLOW_PAIRING=off).", 403)
    rate_key = _RATE + (address or "unknown")
    count = redis_client.incr(rate_key)
    if count == 1:
        redis_client.expire(rate_key, PAIR_TTL_SECONDS)
    if count > MAX_STARTS_PER_ADDRESS:
        raise PairingError("Too many set-up requests from this device. Wait a few "
                           "minutes and try again.", 429)
    _prune()
    if redis_client.zcard(_PENDING) >= MAX_PENDING:
        raise PairingError("Too many tablets are waiting to be set up. Wait a few "
                           "minutes and try again.", 429)
    for _ in range(10):
        code = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LEN))
        if not redis_client.exists(_PREFIX + code):
            break
    else:
        raise PairingError("Couldn't make a set-up code. Try again.", 503)
    poll = secrets.token_urlsafe(32)
    expires = time.time() + PAIR_TTL_SECONDS
    redis_client.hset(_PREFIX + code, mapping={
        "poll": _hash(poll), "status": "pending", "address": address or "",
        "created": int(time.time()), "expires": int(expires)})
    redis_client.expire(_PREFIX + code, PAIR_TTL_SECONDS)
    redis_client.zadd(_PENDING, {code: expires})
    return {"code": code, "display": pretty(code), "poll": poll,
            "expires_in": PAIR_TTL_SECONDS, "link": link(code), "qr_svg": qr_svg(code)}


def _get(code: str) -> dict[str, str]:
    data = redis_client.hgetall(_PREFIX + code)
    if not data:
        raise PairingError("That set-up code isn't waiting any more: it may have "
                           "expired. The tablet shows a new one.", 404)
    return data


def status(code: Any, poll: Any) -> dict[str, Any]:
    """The tablet checks on its pairing. Once approved, the token is handed
    over exactly once."""
    c = normalise(code)
    if not c or not isinstance(poll, str):
        raise PairingError("Missing code or secret.")
    data = redis_client.hgetall(_PREFIX + c)
    if not data:
        return {"status": "expired"}
    if not hmac.compare_digest(data.get("poll", ""), _hash(poll)):
        raise PairingError("That isn't this tablet's set-up request.", 403)
    if data.get("status") == "approved":
        # Hand the token over once, then forget it.
        token = redis_client.hget(_PREFIX + c, "token")
        redis_client.delete(_PREFIX + c)
        return {"status": "approved", "token": token, "name": data.get("name")}
    if data.get("status") == "denied":
        redis_client.delete(_PREFIX + c)
        return {"status": "denied"}
    return {"status": "pending",
            "expires_in": max(0, int(data.get("expires", 0)) - int(time.time()))}


def info(code: Any) -> dict[str, Any]:
    """What a parent sees before approving."""
    c = normalise(code)
    if not c:
        raise PairingError("A set-up code has 6 letters and numbers, like K7P-2QX.")
    data = _get(c)
    if data.get("status") != "pending":
        raise PairingError("That tablet has already been answered.", 409)
    return {"code": c, "display": pretty(c), "address": data.get("address") or None,
            "created": int(data.get("created", 0)),
            "expires_in": max(0, int(data.get("expires", 0)) - int(time.time()))}


def approve(code: Any, make_token) -> dict[str, Any]:
    """A parent approves: make_token() creates the tablet token (and raises
    ValueError if it can't, e.g. the name is taken)."""
    c = normalise(code)
    if not c:
        raise PairingError("A set-up code has 6 letters and numbers, like K7P-2QX.")
    data = _get(c)
    if data.get("status") != "pending":
        raise PairingError("That tablet has already been answered.", 409)
    entry, token = make_token()
    redis_client.hset(_PREFIX + c, mapping={"status": "approved", "token": token,
                                           "name": entry["name"]})
    redis_client.expire(_PREFIX + c, TOKEN_PICKUP_SECONDS)
    redis_client.zrem(_PENDING, c)
    return {"name": entry["name"], "id": entry["id"]}


def deny(code: Any) -> None:
    c = normalise(code)
    if not c:
        raise PairingError("A set-up code has 6 letters and numbers, like K7P-2QX.")
    _get(c)
    redis_client.hset(_PREFIX + c, "status", "denied")
    redis_client.expire(_PREFIX + c, TOKEN_PICKUP_SECONDS)
    redis_client.zrem(_PENDING, c)
