"""
FocusFlow API tokens: one per device, used by the server and by the
offline focusflow-token tool. Standard library only, so the tool runs on
the Pi without Flask or Redis.

A token looks like  fft_<id>_<secret>
  id      8 hex characters, to find the token (shown in lists)
  secret  32 random bytes, URL-safe base64

Only a SHA-256 hash of the secret is stored, in tokens.json next to the
schedule, so a token can't be read back from the Pi. (A slow password hash
isn't needed: the secret is random and 256 bits long.)

Roles:
  tablet  the display only: GET /api/state and GET /api/time
  parent  everything
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
import threading
from datetime import datetime, timezone
from typing import Any

ROLES = ("tablet", "parent")
TABLET_ALLOWED = {("GET", "/api/state"), ("GET", "/api/time")}

_TOKEN_RE = re.compile(r"fft_([0-9a-f]{8})_([A-Za-z0-9_-]{40,})")
_NAME_MAX = 40


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean_name(name: str) -> str:
    """A device name: printable, 1-40 characters."""
    name = "".join(ch for ch in (name or "") if ch.isprintable()).strip()
    if not 1 <= len(name) <= _NAME_MAX:
        raise ValueError(f"The name must be 1 to {_NAME_MAX} printable characters.")
    return name


class TokenStore:
    """tokens.json, reloaded whenever the file changes (so a token created
    or revoked by the tool works at once, without restarting the server)."""

    def __init__(self, path: str) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._mtime: float | None = None
        self._tokens: list[dict[str, Any]] = []

    # --- reading ---------------------------------------------------------

    def _load(self) -> list[dict[str, Any]]:
        try:
            mtime = os.path.getmtime(self.path)
        except FileNotFoundError:
            self._mtime, self._tokens = None, []
            return self._tokens
        if mtime != self._mtime:
            with open(self.path, encoding="utf-8") as fh:
                data = json.load(fh)
            tokens = data.get("tokens", []) if isinstance(data, dict) else []
            self._tokens = [t for t in tokens if isinstance(t, dict)]
            self._mtime = mtime
        return self._tokens

    def all(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(t) for t in self._load()]

    def has_active(self) -> bool:
        return any(not t.get("revoked") for t in self.all())

    def verify(self, token: str) -> dict[str, Any] | None:
        """The token's entry if it's valid and not revoked, else None."""
        m = _TOKEN_RE.fullmatch(token or "")
        if not m:
            return None
        tid, secret = m.groups()
        digest = _hash(secret)
        with self._lock:
            for t in self._load():
                if t.get("id") == tid and not t.get("revoked") \
                        and t.get("role") in ROLES \
                        and hmac.compare_digest(str(t.get("hash", "")), digest):
                    return dict(t)
        return None

    # --- writing (the offline tool) ----------------------------------------

    def _save(self, tokens: list[dict[str, Any]]) -> None:
        folder = os.path.dirname(os.path.abspath(self.path))
        fd, tmp = tempfile.mkstemp(prefix=".tokens-", suffix=".json", dir=folder)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"version": 1, "tokens": tokens}, fh, indent=2)
                fh.write("\n")
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
        except BaseException:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise
        self._mtime = None

    def create(self, name: str, role: str) -> tuple[dict[str, Any], str]:
        """Add a token; returns its entry and the token (shown only now)."""
        if role not in ROLES:
            raise ValueError(f"The role must be one of: {', '.join(ROLES)}.")
        name = clean_name(name)
        with self._lock:
            tokens = [dict(t) for t in self._load()]
            if any(t.get("name") == name and not t.get("revoked") for t in tokens):
                raise ValueError(f"There's already a token named {name!r}; revoke it first "
                                 f"or choose another name.")
            ids = {t.get("id") for t in tokens}
            tid = secrets.token_hex(4)
            while tid in ids:
                tid = secrets.token_hex(4)
            secret = secrets.token_urlsafe(32)
            entry = {"id": tid, "name": name, "role": role, "created": _now(),
                     "hash": _hash(secret), "revoked": None}
            tokens.append(entry)
            self._save(tokens)
        return dict(entry), f"fft_{tid}_{secret}"

    def revoke(self, ident: str) -> dict[str, Any]:
        """Revoke by id or exact name. Returns the revoked entry."""
        with self._lock:
            tokens = [dict(t) for t in self._load()]
            live = [t for t in tokens if not t.get("revoked")]
            match = [t for t in live if t.get("id") == ident] or \
                    [t for t in live if t.get("name") == ident]
            if not match:
                raise ValueError(f"No active token with the id or name {ident!r}.")
            if len(match) > 1:
                raise ValueError(f"Several tokens are named {ident!r}; use the id.")
            match[0]["revoked"] = _now()
            self._save(tokens)
            return dict(match[0])
