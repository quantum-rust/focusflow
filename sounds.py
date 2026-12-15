"""
FocusFlow Sounds Module
Sounds for an assignee's task start ("sound") and completion
("complete_sound"). Two kinds:

  built-in   static/sounds/<file>, referred to as "sounds/<file>"
  uploaded   SOUNDS_DIR/<id>.<ext>, referred to as "media/<id>.<ext>" and
             served at /media/<id>.<ext>

Each uploaded sound has a name, a volume (0-100) and an optional trim
(start and end, in seconds), kept in SOUNDS_DIR/sounds.json. The tablet
applies the volume and trim when it plays the sound.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import threading
from typing import Any

from config import SOUNDS_DIR, logger

BUILTIN_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "sounds")
BUILTIN_PREFIX = "sounds/"
UPLOAD_PREFIX = "media/"
META_FILE = os.path.join(SOUNDS_DIR, "sounds.json")

MAX_BYTES = 3 * 1024 * 1024       # per upload
MAX_SOUNDS = 100
MAX_SECONDS = 600.0               # trim points can't be later than this
FILE_RE = re.compile(r"^[0-9a-f]{12}\.(mp3|wav|ogg)$")
MIMETYPES = {"mp3": "audio/mpeg", "wav": "audio/wav", "ogg": "audio/ogg"}

lock = threading.RLock()


class SoundError(ValueError):
    """A sound request that can't be done; the message says why."""

    def __init__(self, message: str, status: int = 400,
                 details: list[str] | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.details = details or []


def sniff(data: bytes) -> str | None:
    """The audio type of a file's first bytes ("mp3", "wav", "ogg"), or None."""
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "wav"
    if data[:4] == b"OggS":
        return "ogg"
    if data[:3] == b"ID3" or (len(data) > 1 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0):
        return "mp3"
    return None


def _load() -> dict[str, dict[str, Any]]:
    try:
        with open(META_FILE, "r", encoding="utf-8") as fh:
            sounds = json.load(fh).get("sounds", {})
        return {k: v for k, v in sounds.items() if FILE_RE.match(k) and isinstance(v, dict)}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, AttributeError) as exc:
        logger.error("Can't read %s (%s).", META_FILE, exc)
        return {}


def _save(meta: dict[str, dict[str, Any]]) -> None:
    os.makedirs(SOUNDS_DIR, exist_ok=True)
    tmp = META_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"sounds": meta}, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, META_FILE)


def _entry(file: str, m: dict[str, Any]) -> dict[str, Any]:
    return {"file": file, "path": UPLOAD_PREFIX + file, "name": m.get("name", file),
            "volume": m.get("volume", 100), "start": m.get("start", 0),
            "end": m.get("end")}


def builtin() -> list[dict[str, str]]:
    """The sounds that come with FocusFlow."""
    try:
        files = sorted(f for f in os.listdir(BUILTIN_DIR) if f.rsplit(".", 1)[-1] in MIMETYPES)
    except FileNotFoundError:
        files = []
    return [{"path": BUILTIN_PREFIX + f,
             "name": f.rsplit(".", 1)[0].replace("_", " ").replace("-", " ").capitalize()}
            for f in files]


def uploaded() -> list[dict[str, Any]]:
    """The uploaded sounds, by name."""
    return sorted((_entry(f, m) for f, m in _load().items()),
                  key=lambda e: e["name"].casefold())


def is_uploaded_path(path: Any) -> bool:
    return isinstance(path, str) and path.startswith(UPLOAD_PREFIX)


def exists(path: str) -> bool:
    """Whether an uploaded sound's path refers to a sound in the library."""
    return path[len(UPLOAD_PREFIX):] in _load()


def known_paths() -> set[str]:
    return {UPLOAD_PREFIX + f for f in _load()}


def clip_for(path: Any) -> dict[str, Any] | None:
    """How the tablet should play an uploaded sound: volume (0-1) and trim
    (start, end in seconds; end None = to the end). None for other sounds."""
    if not is_uploaded_path(path):
        return None
    m = _load().get(path[len(UPLOAD_PREFIX):])
    if m is None:
        return None
    return {"volume": m.get("volume", 100) / 100, "start": m.get("start", 0),
            "end": m.get("end")}


def file_path(file: str) -> str | None:
    """The file to serve for /media/<file>, or None."""
    if not FILE_RE.match(file):
        return None
    path = os.path.join(SOUNDS_DIR, file)
    return path if os.path.isfile(path) else None


def check_settings(changes: dict[str, Any], current: dict[str, Any] | None = None) -> list[str]:
    """Problems with a name, volume or trim change, checked together with
    the sound's current settings."""
    from validation import NAME_RULE_TEXT, validate_safe_name   # no cycle at import
    errors = []
    allowed = {"name", "volume", "start", "end"}
    errors += [f"Unknown sound setting {k!r}." for k in changes if k not in allowed]
    if "name" in changes and not validate_safe_name(changes["name"]):
        errors.append(f"A sound's name may only contain {NAME_RULE_TEXT}.")
    if "volume" in changes:
        v = changes["volume"]
        if not isinstance(v, int) or isinstance(v, bool) or not 0 <= v <= 100:
            errors.append("Volume must be a whole number from 0 to 100.")
    merged = {**(current or {}), **changes}
    start, end = merged.get("start", 0), merged.get("end")
    num = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)
    if not num(start) or not 0 <= start <= MAX_SECONDS:
        errors.append(f"The start must be a number of seconds from 0 to {MAX_SECONDS:g}.")
    elif end is not None and (not num(end) or not start < end <= MAX_SECONDS):
        errors.append("The end must be later than the start (or left empty to play "
                      "to the end).")
    return errors


def add(data: bytes, name: str) -> dict[str, Any]:
    """Store an uploaded sound. Raises SoundError if it can't be used."""
    if not data:
        raise SoundError("No sound file was sent.")
    if len(data) > MAX_BYTES:
        raise SoundError(f"That file is too large: sounds can be up to "
                         f"{MAX_BYTES // (1024 * 1024)} MB.", 413)
    ext = sniff(data[:16])
    if not ext:
        raise SoundError("That isn't an MP3, WAV or OGG sound file.")
    errors = check_settings({"name": name})
    if errors:
        raise SoundError(errors[0])
    with lock:
        meta = _load()
        if len(meta) >= MAX_SOUNDS:
            raise SoundError(f"There are already {MAX_SOUNDS} sounds: delete some first.")
        file = f"{secrets.token_hex(6)}.{ext}"
        os.makedirs(SOUNDS_DIR, exist_ok=True)
        tmp = os.path.join(SOUNDS_DIR, "." + file + ".tmp")
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, os.path.join(SOUNDS_DIR, file))
        meta[file] = {"name": name, "volume": 100, "start": 0, "end": None}
        _save(meta)
    logger.info("Uploaded sound %s (%s, %d bytes).", name, file, len(data))
    return _entry(file, meta[file])


def update(file: str, changes: dict[str, Any]) -> dict[str, Any]:
    with lock:
        meta = _load()
        if file not in meta:
            raise SoundError("There's no such sound.", 404)
        errors = check_settings(changes, meta[file])
        if errors:
            raise SoundError("The sound's settings aren't valid.", details=errors)
        for k, v in changes.items():
            meta[file][k] = round(v, 2) if k in ("start", "end") and v is not None else v
        _save(meta)
    logger.info("Changed %s for sound %s.", ", ".join(sorted(changes)), file)
    return _entry(file, meta[file])


def remove(file: str) -> None:
    with lock:
        meta = _load()
        if file not in meta:
            raise SoundError("There's no such sound.", 404)
        del meta[file]
        _save(meta)
        try:
            os.remove(os.path.join(SOUNDS_DIR, file))
        except FileNotFoundError:
            pass
    logger.info("Deleted sound %s.", file)


def snapshot() -> tuple[dict[str, dict[str, Any]], dict[str, bytes]]:
    """The library's settings and files, for a backup."""
    meta = _load()
    files = {}
    for f in meta:
        p = file_path(f)
        if p:
            with open(p, "rb") as fh:
                files[f] = fh.read()
    return {f: m for f, m in meta.items() if f in files}, files


def replace_all(meta: dict[str, dict[str, Any]], files: dict[str, bytes]) -> None:
    """Make these the only uploaded sounds (for restoring a backup; checked)."""
    with lock:
        os.makedirs(SOUNDS_DIR, exist_ok=True)
        for f, data in files.items():
            with open(os.path.join(SOUNDS_DIR, f), "wb") as fh:
                fh.write(data)
        for f in os.listdir(SOUNDS_DIR):
            if FILE_RE.match(f) and f not in files:
                os.remove(os.path.join(SOUNDS_DIR, f))
        _save(meta)
