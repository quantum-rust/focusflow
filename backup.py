"""
FocusFlow Backup Module
Backs up and restores FocusFlow's data as one .zip file:

  manifest.json        format version, when it was made, the active schedule
  schedules/<name>.json  every schedule, as saved
  sounds/sounds.json   uploaded sounds' names, volume and trim
  sounds/<file>        the uploaded sound files
  history.db           the reward history (a consistent SQLite copy)
  settings.json        settings kept in Redis (who is muted)

Backups from before named schedules (format 1) have one schedule.json and
no sounds: restoring one makes it the only schedule, called "Main", and
leaves the uploaded sounds as they are.

Task flags and done sets aren't included: they only apply to the day they
were made.
"""
from __future__ import annotations

import glob
import io
import json
import os
import tempfile
import zipfile
from datetime import datetime, timezone
from typing import Any

import history
import schedules
import sounds
from config import DATA_DIR, MIGRATED_SCHEDULE_NAME, logger
from state import MUTED_KEY, redis_client
from validation import validate_schedule

FORMAT = 2
_READABLE_FORMATS = (1, 2)
_MAX_MEMBER_BYTES = 50 * 1024 * 1024   # refuse anything bigger once unpacked
_KEEP_PRE_RESTORE = 5                  # safety copies kept in the data folder


class RestoreError(ValueError):
    """The uploaded file can't be restored; the message says why."""

    def __init__(self, message: str, details: list[str] | None = None) -> None:
        super().__init__(message)
        self.details = details or []


def _data_dir() -> str:
    return DATA_DIR


def create_backup() -> bytes:
    """Everything worth keeping, as the bytes of a .zip file."""
    manifest = {
        "app": "FocusFlow",
        "format": FORMAT,
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "active": schedules.active_name(),
    }
    settings = {"muted": sorted(redis_client.smembers(MUTED_KEY))}
    sound_meta, sound_files = sounds.snapshot()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, indent=2))
        for name in schedules.list_names():
            with open(os.path.join(schedules.SCHEDULES_DIR, name + ".json"), "rb") as fh:
                z.writestr(f"schedules/{name}.json", fh.read())
        z.writestr("sounds/sounds.json", json.dumps({"sounds": sound_meta}, indent=2))
        for f, data in sound_files.items():
            # Sound files are already compressed.
            z.writestr(f"sounds/{f}", data, compress_type=zipfile.ZIP_STORED)
        z.writestr("history.db", history.snapshot_bytes())
        z.writestr("settings.json", json.dumps(settings, indent=2))
    return buf.getvalue()


def _read(z: zipfile.ZipFile, name: str, required: bool = True) -> bytes | None:
    try:
        info = z.getinfo(name)
    except KeyError:
        if required:
            raise RestoreError(f"This isn't a FocusFlow backup: {name} is missing.") from None
        return None
    if info.file_size > _MAX_MEMBER_BYTES:
        raise RestoreError(f"{name} in the backup is too large.")
    return z.read(info)


def restore_backup(data: bytes) -> dict[str, Any]:
    """Check a backup, keep a safety copy of the current data, then replace
    the schedule, reward history and mute settings. Raises RestoreError
    without changing anything if the backup can't be used."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise RestoreError("This isn't a FocusFlow backup (not a .zip file).") from None

    with z:
        try:
            manifest = json.loads(_read(z, "manifest.json"))
        except (ValueError, TypeError):
            raise RestoreError("This isn't a FocusFlow backup (unreadable manifest).") from None
        if not isinstance(manifest, dict) or manifest.get("app") != "FocusFlow":
            raise RestoreError("This isn't a FocusFlow backup.")
        fmt = manifest.get("format")
        if fmt not in _READABLE_FORMATS:
            raise RestoreError(
                f"This backup's format ({manifest.get('format')!r}) isn't supported "
                f"by this version of FocusFlow.")

        # Uploaded sounds first: the schedules may use them.
        sound_meta: dict[str, Any] | None = None
        sound_files: dict[str, bytes] = {}
        if fmt >= 2:
            try:
                raw = json.loads(_read(z, "sounds/sounds.json")).get("sounds", {})
            except (ValueError, AttributeError):
                raise RestoreError("The sound list in the backup isn't valid.") from None
            sound_meta = {}
            for f, m in (raw.items() if isinstance(raw, dict) else []):
                data_ = _read(z, f"sounds/{f}", required=False) if sounds.FILE_RE.match(str(f)) else None
                if data_ is None or not isinstance(m, dict) or len(data_) > sounds.MAX_BYTES \
                        or sounds.sniff(data_[:16]) != f.rsplit(".", 1)[1]:
                    raise RestoreError(f"The sound {f!r} in the backup is missing or damaged.")
                problems = sounds.check_settings(
                    {k: m.get(k) for k in ("name", "volume", "start", "end") if k in m})
                if problems:
                    raise RestoreError(f"The sound {f!r} in the backup has invalid settings.",
                                       problems)
                sound_meta[f], sound_files[f] = m, data_
        media = ({sounds.UPLOAD_PREFIX + f for f in sound_meta} if sound_meta is not None
                 else sounds.known_paths())

        # The schedules.
        found: dict[str, Any] = {}
        if fmt == 1:
            members = {MIGRATED_SCHEDULE_NAME: "schedule.json"}
            active = MIGRATED_SCHEDULE_NAME
        else:
            members = {}
            for member in z.namelist():
                if member.startswith("schedules/") and member.endswith(".json"):
                    name = member[len("schedules/"):-len(".json")]
                    if not schedules.valid_name(name):
                        raise RestoreError(f"The backup has a schedule with an invalid name "
                                           f"({name!r}).")
                    if any(n.casefold() == name.casefold() for n in members):
                        raise RestoreError(f"The backup has two schedules called {name!r}.")
                    members[name] = member
            if not members:
                raise RestoreError("This isn't a FocusFlow backup: it has no schedules.")
            active = next((n for n in members
                           if n.casefold() == str(manifest.get("active", "")).casefold()),
                          sorted(members, key=str.casefold)[0])
        for name, member in members.items():
            try:
                found[name] = json.loads(_read(z, member))
            except ValueError:
                raise RestoreError(f"The schedule {name} in the backup isn't valid JSON.") from None
            errors = validate_schedule(found[name], media)
            if errors:
                raise RestoreError(f"The schedule {name} in the backup doesn't pass "
                                   "validation.", errors)

        settings_raw = _read(z, "settings.json", required=False)
        muted: list[str] = []
        if settings_raw is not None:
            try:
                settings = json.loads(settings_raw)
                muted = [m for m in settings.get("muted", []) if isinstance(m, str)]
            except (ValueError, AttributeError):
                raise RestoreError("The settings in the backup aren't valid.") from None

        history_bytes = _read(z, "history.db", required=False)

    # Check the history in a temporary file next to the live one, so the
    # final swap is a rename on the same filesystem.
    tmp_db = None
    if history_bytes is not None:
        fd, tmp_db = tempfile.mkstemp(prefix=".restore-", suffix=".db",
                                      dir=os.path.dirname(os.path.abspath(history.HISTORY_FILE)))
        with os.fdopen(fd, "wb") as fh:
            fh.write(history_bytes)
        try:
            history.check_database(tmp_db)
        except ValueError as exc:
            os.remove(tmp_db)
            raise RestoreError(f"Can't restore: {exc}.") from None

    # Safety copy of what's about to be replaced.
    safety = os.path.join(
        _data_dir(),
        f"pre-restore-{datetime.now().strftime('%Y%m%d-%H%M%S')}.zip")
    try:
        with open(safety, "wb") as fh:
            fh.write(create_backup())
    except Exception:
        if tmp_db:
            os.remove(tmp_db)
        raise
    for old in sorted(glob.glob(os.path.join(_data_dir(), "pre-restore-*.zip")))[:-_KEEP_PRE_RESTORE]:
        os.remove(old)

    if sound_meta is not None:
        sounds.replace_all(sound_meta, sound_files)
    schedules.replace_all(found, active)
    if tmp_db:
        history.replace_database(tmp_db)
    pipe = redis_client.pipeline()
    pipe.delete(MUTED_KEY)
    if muted:
        pipe.sadd(MUTED_KEY, *muted)
    pipe.execute()

    people = found[active].get("schedules", {})
    logger.info("Restored a backup from %s (%d schedules, %d sounds); previous data "
                "kept in %s.", manifest.get("created"), len(found),
                len(sound_files), safety)
    return {
        "created": manifest.get("created"),
        "people": len(people),
        "schedules": len(found),
        "active": active,
        "sounds": len(sound_files) if sound_meta is not None else None,
        "history": history_bytes is not None,
        "safety_copy": os.path.basename(safety),
    }
