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
    DEFAULT_SCHEDULE_FILE,
    LOCAL_TZ,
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
        self._file_path = file_path
        self._mtime: float = 0.0
        self._data: dict[str, Any] = {}

    def _refresh_if_stale(self) -> None:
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
        self._refresh_if_stale()
        return self._data


schedule_cache = ScheduleCache(DEFAULT_SCHEDULE_FILE)


# --- TIME HELPERS --------------------------------------------------------

def get_local_now_ms() -> int:
    return int(datetime.now(LOCAL_TZ).timestamp() * 1000)

def get_day_key(now_ms: int) -> str:
    dt = datetime.fromtimestamp(now_ms / 1000, tz=LOCAL_TZ)
    days = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    return days[dt.weekday()]

def parse_time_str_to_ms(time_str: str, base_date_ms: int) -> int:
    hours, minutes = map(int, time_str.split(":"))
    return base_date_ms + (hours * 3_600_000) + (minutes * 60_000)

def get_midnight_ms(now_ms: int) -> int:
    dt = datetime.fromtimestamp(now_ms / 1000, tz=LOCAL_TZ)
    midnight = dt.replace(hour=0, minute=0, second=0, microsecond=0)
    return int(midnight.timestamp() * 1000)


# --- ATOMIC FILE WRITE ---------------------------------------------------

def write_schedule_atomic(data: dict[str, Any]) -> None:
    tmp_path = DEFAULT_SCHEDULE_FILE + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
    os.replace(tmp_path, DEFAULT_SCHEDULE_FILE)


# --- STATE COMPUTATION ---------------------------------------------------

def compute_person_state(
    person_name: str,
    person_cfg: dict[str, Any],
    now_ms: int,
    day_key: str,
    midnight_ms: int,
) -> dict[str, Any]:
    tasks = person_cfg.get("tasks", [])
    color = person_cfg.get("color", "#666666")
    beeps = person_cfg.get("beeps", 1)
    sound = person_cfg.get("sound")
    complete_sound = person_cfg.get("complete_sound")

    done_key = f"done:{person_name}:{day_key}"
    done_tasks: set[str] = set(redis_client.smembers(done_key))

    attention_task: dict[str, Any] | None = None   # overtime / missed / complete
    attention_state: str | None = None
    active_task: dict[str, Any] | None = None      # current in-window task
    active_state: str | None = None
    next_tasks: list[dict[str, Any]] = []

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

        # Classify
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

        # Slot assignment (earliest task wins within each slot)
        if current_state in ("overtime", "complete", "missed"):
            if attention_task is None or start_ms < attention_task["start_ms"]:
                attention_task = task_obj
                attention_state = current_state
        elif current_state == "active":
            if active_task is None or start_ms < active_task["start_ms"]:
                active_task = task_obj
                active_state = "active"

        if now_ms < start_ms and len(next_tasks) < 2:
            next_tasks.append({
                "task": task_name,
                "start": task_def["start"],
                "start_ms": start_ms,
            })

    # Overall person state: attention takes priority, then active
    if attention_state:
        state = attention_state
    elif active_state:
        state = active_state
    else:
        state = "idle"

    return {
        "person": person_name,
        "state": state,
        "attention_task": attention_task,
        "attention_state": attention_state,
        "active_task": active_task,
        "upcoming": next_tasks,
        "color": color,
        "beeps": beeps,
        "sound": sound,
        "complete_sound": complete_sound,
    }


# --- REDIS OPERATIONS ----------------------------------------------------

def flag_task_complete(
    person: str, task: str, now_ms: int, day_key: str,
) -> None:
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
    flag_key = f"flag:{person}:{task}"
    redis_client.hset(flag_key, mapping={
        "status": "missed",
        "created_at": now_ms,
    })


def clear_task_flag(person: str, task: str, day_key: str) -> None:
    flag_key = f"flag:{person}:{task}"
    redis_client.delete(flag_key)

    done_key = f"done:{person}:{day_key}"
    redis_client.srem(done_key, task)
