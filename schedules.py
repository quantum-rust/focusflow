"""
FocusFlow Schedules Module
Named schedules, such as "School" and "Holiday". Each is a complete schedule
(tasks and every assignee's settings) in its own file, SCHEDULES_DIR/<name>.json,
in the same format a single schedule.json used to have. One of them is
active: the one the tablet shows, recorded in ACTIVE_SCHEDULE_FILE.

Callers that read, change and write a schedule hold `lock`, so two saves
can't interleave.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
from typing import Any

from config import (
    ACTIVE_SCHEDULE_FILE,
    DEFAULT_SCHEDULE_FILE,
    MIGRATED_SCHEDULE_NAME,
    SCHEDULES_DIR,
    logger,
)

NAME_MAX_LEN = 40
_NAME_PUNCTUATION = " -_'()&+"
NAME_RULE_TEXT = ("letters, numbers, spaces and - _ ' ( ) & + "
                  f"(up to {NAME_MAX_LEN} characters)")

lock = threading.RLock()


class ScheduleError(ValueError):
    """A request about schedules that can't be done; the message says why."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def valid_name(name: Any) -> bool:
    """A schedule name, which is also its file name: see NAME_RULE_TEXT."""
    return (isinstance(name, str) and 0 < len(name) <= NAME_MAX_LEN
            and name == name.strip() and not name.startswith((".", "-"))
            and all(ch.isalnum() or ch in _NAME_PUNCTUATION for ch in name))


def _path(name: str) -> str:
    return os.path.join(SCHEDULES_DIR, name + ".json")


def list_names() -> list[str]:
    """Every schedule's name, alphabetically."""
    try:
        files = os.listdir(SCHEDULES_DIR)
    except FileNotFoundError:
        return []
    names = [f[:-5] for f in files if f.endswith(".json") and valid_name(f[:-5])]
    return sorted(names, key=str.casefold)


def find(name: Any) -> str | None:
    """The stored name matching `name` regardless of case, or None."""
    if not isinstance(name, str):
        return None
    for n in list_names():
        if n.casefold() == name.casefold():
            return n
    return None


def _write_json(path: str, data: Any) -> None:
    """Write atomically: a reader sees the old file or the new one."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def active_name() -> str | None:
    """The schedule the tablet shows. If the record is missing or names a
    schedule that's gone, the first schedule alphabetically."""
    try:
        with open(ACTIVE_SCHEDULE_FILE, "r", encoding="utf-8") as fh:
            name = find(json.load(fh).get("active"))
        if name:
            return name
    except (OSError, ValueError, AttributeError):
        pass
    names = list_names()
    return names[0] if names else None


def active_path() -> str | None:
    name = active_name()
    return _path(name) if name else None


def read(name: str) -> dict[str, Any]:
    """A schedule as saved. Raises ScheduleError (404) if there's none."""
    found = find(name)
    if not found:
        raise ScheduleError(f"There's no schedule called {name!r}.", 404)
    with open(_path(found), "r", encoding="utf-8") as fh:
        return json.load(fh)


def write(name: str, data: dict[str, Any]) -> None:
    """Save an existing schedule (data already validated)."""
    found = find(name)
    if not found:
        raise ScheduleError(f"There's no schedule called {name!r}.", 404)
    _write_json(_path(found), data)


def resolve(name: str | None) -> str:
    """The schedule a request means: `name`, or the active one."""
    if name is None or name == "":
        active = active_name()
        if not active:
            raise ScheduleError("There are no schedules yet.", 404)
        return active
    found = find(name)
    if not found:
        raise ScheduleError(f"There's no schedule called {name!r}.", 404)
    return found


def set_active(name: str) -> str:
    found = resolve(name)
    _write_json(ACTIVE_SCHEDULE_FILE, {"active": found})
    logger.info("Active schedule is now %s.", found)
    return found


def create(name: str, data: dict[str, Any]) -> str:
    """Add a schedule (data already validated)."""
    if not valid_name(name):
        raise ScheduleError(f"A schedule name may only contain {NAME_RULE_TEXT}.")
    if find(name):
        raise ScheduleError(f"There's already a schedule called {find(name)!r}.", 409)
    os.makedirs(SCHEDULES_DIR, exist_ok=True)
    _write_json(_path(name), data)
    logger.info("Created schedule %s.", name)
    return name


def rename(name: str, new_name: str) -> str:
    old = resolve(name)
    if not valid_name(new_name):
        raise ScheduleError(f"A schedule name may only contain {NAME_RULE_TEXT}.")
    clash = find(new_name)
    if clash and clash != old:
        raise ScheduleError(f"There's already a schedule called {clash!r}.", 409)
    was_active = old == active_name()
    os.replace(_path(old), _path(new_name))
    if was_active:
        _write_json(ACTIVE_SCHEDULE_FILE, {"active": new_name})
    logger.info("Renamed schedule %s to %s.", old, new_name)
    return new_name


def delete(name: str) -> None:
    found = resolve(name)
    if found == active_name():
        raise ScheduleError(f"{found} is the schedule the tablet is showing. "
                            "Choose another one to show first.", 409)
    os.remove(_path(found))
    logger.info("Deleted schedule %s.", found)


def all_schedules() -> dict[str, dict[str, Any]]:
    """Every schedule by name; one that can't be read is left out."""
    out = {}
    for n in list_names():
        try:
            out[n] = read(n)
        except (OSError, ValueError) as exc:
            logger.warning("Can't read schedule %s (%s).", n, exc)
    return out


def replace_all(schedules: dict[str, dict[str, Any]], active: str) -> None:
    """Make these the only schedules (for restoring a backup; all checked)."""
    os.makedirs(SCHEDULES_DIR, exist_ok=True)
    for n, data in schedules.items():
        _write_json(_path(n), data)
    keep = {n.casefold() for n in schedules}
    for n in list_names():
        if n.casefold() not in keep:
            os.remove(_path(n))
    _write_json(ACTIVE_SCHEDULE_FILE, {"active": active})


def migrate() -> None:
    """Before named schedules there was one SCHEDULE_FILE. On first start,
    move it in as MIGRATED_SCHEDULE_NAME (or start with an empty schedule)
    and make that the active one."""
    os.makedirs(SCHEDULES_DIR, exist_ok=True)
    if list_names():
        return
    target = _path(MIGRATED_SCHEDULE_NAME)
    if os.path.exists(DEFAULT_SCHEDULE_FILE):
        shutil.move(DEFAULT_SCHEDULE_FILE, target)
        logger.info("Moved %s to %s: it's now the schedule called %s.",
                    DEFAULT_SCHEDULE_FILE, target, MIGRATED_SCHEDULE_NAME)
    else:
        _write_json(target, {"schedules": {}})
        logger.info("Started an empty schedule called %s.", MIGRATED_SCHEDULE_NAME)
    _write_json(ACTIVE_SCHEDULE_FILE, {"active": MIGRATED_SCHEDULE_NAME})
