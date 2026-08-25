"""
FocusFlow State Module

Handles schedule caching, time computation, and per-person state
computation against Redis-stored flags and done sets.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Any
import redis

from config import (
    COMPLETE_EXPIRY_SECONDS,
    DONE_SET_EXPIRY_SECONDS,
    LOCAL_TZ,
    SCHEDULE_FILE,
    logger,
)


# --- REDIS CLIENT --------------------------------------------------------

redis_client: redis.Redis = redis.Redis(
    host=os.environ.get("REDIS_HOST", "localhost"),
    port=int(os.environ.get("REDIS_PORT", "6379")),
    decode_responses=True,
)


# --- SCHEDULE CACHE ------------------------------------------------------

class ScheduleCache:
    """In-memory cache of the schedule file with mtime-based invalidation."""

    def __init__(self, file_path: str) -> None:
        """Initialize the cache with a path to the schedule file.

        Args:
            file_path: Path to ``schedule.json`` on disk.
        """
        self._file_path = file_path
        self._mtime: float = 0.0
        self._data: dict[str, Any] = {}

    def _refresh_if_stale(self) -> None:
        """Reload the file from disk if its modification time has changed."""
        try:
            current_mtime = os.path.getmtime(self._file_path)
        except FileNotFoundError:
            logger.warning("Schedule file not found: %s", self._file_path)
            self._data = {}
            return

        if current_mtime == self._mtime:
            return

        try:
            with open(self._file_path, "r", encoding="utf-8") as fh:
                self._data = json.load(fh).get("schedules", {})
            self._mtime = current_mtime
            logger.info("Schedule cache refreshed from disk.")
        except (json.JSONDecodeError, OSError) as exc:
            logger.error("Failed to parse schedule file: %s", exc)
            self._data = {}

    def get_schedules(self) -> dict[str, Any]:
        """Return the current schedule dictionary.

        Returns:
            A mapping of person/group names to their schedule configuration.
            Returns an empty dict if the file is missing or corrupt.
        """
        self._refresh_if_stale()
        return self._data


schedule_cache = ScheduleCache(SCHEDULE_FILE)


# --- TIME HELPERS --------------------------------------------------------

def get_local_now_ms() -> int:
    """Return the current epoch time in milliseconds.

    Returns:
        Current Unix epoch time in milliseconds.
    """
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def get_day_key(now_ms: int) -> str:
    """Return the abbreviated weekday key for the given timestamp.

    Args:
        now_ms: Epoch milliseconds (timezone-agnostic).

    Returns:
        One of ``"mon"``, ``"tue"``, ..., ``"sun"``.
    """
    dt = datetime.fromtimestamp(now_ms / 1000, tz=LOCAL_TZ)
    days = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    return days[dt.weekday()]


def parse_time_str_to_ms(time_str: str, base_date_ms: int) -> int:
    """Convert a ``HH:MM`` string to epoch milliseconds.

    Args:
        time_str: A time string in ``HH:MM`` 24-hour format.
        base_date_ms: Epoch milliseconds for local midnight.

    Returns:
        Epoch milliseconds for the specified time on the given day.
    """
    hours, minutes = map(int, time_str.split(":"))
    return base_date_ms + (hours * 3_600_000) + (minutes * 60_000)


def get_midnight_ms(now_ms: int) -> int:
    """Return epoch milliseconds for 00:00:00 of the current local day.

    Args:
        now_ms: Epoch milliseconds (timezone-agnostic).

    Returns:
        Epoch milliseconds for local midnight of the day containing
        *now_ms*.
    """
    dt = datetime.fromtimestamp(now_ms / 1000, tz=LOCAL_TZ)
    midnight = dt.replace(hour=0, minute=0, second=0, microsecond=0)
    return int(midnight.timestamp() * 1000)


# --- ATOMIC FILE WRITE ---------------------------------------------------

def write_schedule_atomic(data: dict[str, Any]) -> None:
    """Write schedule data to disk atomically.

    Args:
        data: The schedule dictionary to persist.

    Raises:
        OSError: If the file cannot be written.
    """
    tmp_path = SCHEDULE_FILE + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
    os.replace(tmp_path, SCHEDULE_FILE)


# --- STATE COMPUTATION ---------------------------------------------------

def compute_person_state(
    person_name: str,
    person_cfg: dict[str, Any],
    now_ms: int,
    day_key: str,
    midnight_ms: int,
) -> dict[str, Any]:
    """Compute the full state for a single person or group.

    Args:
        person_name: The person/group identifier.
        person_cfg: Configuration dict with ``tasks``, ``color``,
            ``beeps``, ``sound``, ``complete_sound``.
        now_ms: Current epoch milliseconds.
        day_key: Abbreviated weekday (e.g. ``"mon"``).
        midnight_ms: Epoch ms for local midnight of the current day.

    Returns:
        A state dictionary with keys: ``person``, ``state``,
        ``active_task``, ``upcoming``, ``color``, ``beeps``,
        ``sound``, ``complete_sound``.
    """
    tasks = person_cfg.get("tasks", [])
    color = person_cfg.get("color", "#666666")
    beeps = person_cfg.get("beeps", 1)
    sound = person_cfg.get("sound")
    complete_sound = person_cfg.get("complete_sound")

    done_key = f"done:{person_name}:{day_key}"
    done_tasks: set[str] = set(redis_client.smembers(done_key))

    active_task: dict[str, Any] | None = None
    next_tasks: list[dict[str, Any]] = []
    state = "idle"

    for task_def in tasks:
        task_name = task_def.get("task", "")

        if task_name in done_tasks:
            continue

        task_days = task_def.get("days")
        if task_days and day_key not in task_days:
            continue

        start_ms = parse_time_str_to_ms(task_def["start"], midnight_ms)
        end_ms = start_ms + (task_def["duration_min"] * 60_000)

        task_obj = {
            "task": task_name,
            "start": task_def["start"],
            "start_ms": start_ms,
            "end_ms": end_ms,
            "duration_min": task_def["duration_min"],
            "color": color,
            "beeps": beeps,
        }

        if start_ms <= now_ms < end_ms:
            current_state = "active"
        elif now_ms >= end_ms:
            current_state = "overtime"
        else:
            current_state = "idle"

        flag_key = f"flag:{person_name}:{task_name}"
        flag_data = redis_client.hgetall(flag_key)

        if flag_data:
            status = flag_data.get("status")
            if status == "complete":
                current_state = "complete"
            elif status == "missed":
                current_state = "missed"

        if current_state in ("active", "overtime", "complete", "missed"):
            if active_task is None or start_ms < active_task["start_ms"]:
                active_task = task_obj
                state = current_state

        if now_ms < start_ms and len(next_tasks) < 2:
            next_tasks.append({
                "task": task_name,
                "start": task_def["start"],
                "start_ms": start_ms,
            })

    return {
        "person": person_name,
        "state": state,
        "active_task": active_task,
        "upcoming": next_tasks,
        " "color": color,
        "beeps": beeps,
        "sound": sound,
        "complete_sound": complete_sound,
    }


# --- REDIS OPERATIONS ----------------------------------------------------

def flag_task_complete(
    person: str, task: str, now_ms: int, day_key: str,
) -> None:
    """Flag a task as complete and add it to the day's done set.

    The flag TTL controls the display duration. The done set
    controls permanent daily exclusion.

    Args:
        person: Person/group identifier.
        task: Task name.
        now_ms: Current epoch milliseconds.
        day_key: Abbreviated weekday key.
    """
    flag_key = f"flag:{person}:{task}"
    redis_client.hset(flag_key, mapping={
        "status": "complete",
        "created_at": now_ms,
    })
    redis_client.expire(flag_key, COMPLETE_EXPIRY_SECONDS)

    done_key = f"done:{person}:{day_key}"
    redis_client.sadd(done_key, task)
    redis_client.expire(done_key, DONE_SET_EXPIRY_SECONDS)


def flag_task_missed(person: str, task: str, now_ms: int) -> None:
    """Flag a task as missed (persists until manually cleared).

    Args:
        person: Person/group identifier.
        task: Task name.
        now_ms: Current epoch milliseconds.
    """
    flag_key = f"flag:{person}:{task}"
    redis_client.hset(flag_key, mapping={
        "status": "missed",
        "created_at": now_ms,
    })


def clear_task_flag(person: str, task: str, day_key: str) -> None:
    """Delete a task's flag and remove it from the done set.

    Used for "Undo" on complete actions and "Clear Missed".

    Args:
        person: Person/group identifier.
        task: Task name.
        day_key: Abbreviated weekday key.
    """
    flag_key = f"flag:{person}:{task}"
    redis_client.delete(flag_key)

    done_key = f"done:{person}:{day_key}"
    redis_client.srem(done_key, task)