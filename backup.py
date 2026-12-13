"""
FocusFlow Backup Module
Backs up and restores FocusFlow's data as one .zip file:

  manifest.json   format version and when the backup was made
  schedule.json   the schedule, as saved
  history.db      the reward history (a consistent SQLite copy)
  settings.json   settings kept in Redis (who is muted)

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
from config import DEFAULT_SCHEDULE_FILE, logger
from state import MUTED_KEY, redis_client, write_schedule_atomic
from validation import validate_schedule

FORMAT = 1
_MAX_MEMBER_BYTES = 50 * 1024 * 1024   # refuse anything bigger once unpacked
_KEEP_PRE_RESTORE = 5                  # safety copies kept in the data folder


class RestoreError(ValueError):
    """The uploaded file can't be restored; the message says why."""

    def __init__(self, message: str, details: list[str] | None = None) -> None:
        super().__init__(message)
        self.details = details or []


def _data_dir() -> str:
    return os.path.dirname(os.path.abspath(DEFAULT_SCHEDULE_FILE))


def create_backup() -> bytes:
    """Everything worth keeping, as the bytes of a .zip file."""
    with open(DEFAULT_SCHEDULE_FILE, "rb") as fh:
        schedule = fh.read()
    manifest = {
        "app": "FocusFlow",
        "format": FORMAT,
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    settings = {"muted": sorted(redis_client.smembers(MUTED_KEY))}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, indent=2))
        z.writestr("schedule.json", schedule)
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
        if manifest.get("format") != FORMAT:
            raise RestoreError(
                f"This backup's format ({manifest.get('format')!r}) isn't supported "
                f"by this version of FocusFlow.")

        try:
            schedule = json.loads(_read(z, "schedule.json"))
        except ValueError:
            raise RestoreError("The schedule in the backup isn't valid JSON.") from None
        errors = validate_schedule(schedule)
        if errors:
            raise RestoreError("The schedule in the backup doesn't pass validation.", errors)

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

    write_schedule_atomic(schedule)
    if tmp_db:
        history.replace_database(tmp_db)
    pipe = redis_client.pipeline()
    pipe.delete(MUTED_KEY)
    if muted:
        pipe.sadd(MUTED_KEY, *muted)
    pipe.execute()

    people = schedule.get("schedules", {})
    logger.info("Restored a backup from %s (%d people); previous data kept in %s.",
                manifest.get("created"), len(people), safety)
    return {
        "created": manifest.get("created"),
        "people": len(people),
        "history": history_bytes is not None,
        "safety_copy": os.path.basename(safety),
    }
