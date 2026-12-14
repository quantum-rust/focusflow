"""
FocusFlow State Module
Handles schedule caching, time computation, and per-person state
computation against Redis-stored flags and done sets.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any
import redis

from config import (
    COMPLETE_EXPIRY_SECONDS,
    DONE_SET_EXPIRY_SECONDS,
    DEFAULT_SCHEDULE_FILE,
    EVERYONE,
    logger,
    resolve_schedule_tz,
)

# --- REDIS CLIENT --------------------------------------------------------

redis_client: redis.Redis = redis.Redis(
    host=os.environ.get("REDIS_HOST", "localhost"),
    port=int(os.environ.get("REDIS_PORT", "6379")),
    decode_responses=True,
)

# --- SCHEDULE CACHE ------------------------------------------------------

def is_everyone(name: Any) -> bool:
    """True for the virtual "Everyone" assignee (any capitalisation)."""
    return isinstance(name, str) and name.strip().casefold() == EVERYONE.casefold()

def expand_everyone(schedules: dict[str, Any]) -> dict[str, Any]:
    """Real assignees only, with Everyone's tasks added to each. A person's
    own task of the same name wins (saving such a schedule is refused, but a
    hand-edited file might have one). Added tasks carry "everyone": True."""
    shared = [
        t for name, cfg in schedules.items() if is_everyone(name) and isinstance(cfg, dict)
        for t in cfg.get("tasks", []) if isinstance(t, dict)
    ]
    people: dict[str, Any] = {}
    for name, cfg in schedules.items():
        if is_everyone(name) or not isinstance(cfg, dict):
            continue
        own = [t for t in cfg.get("tasks", []) if isinstance(t, dict)]
        names = {t.get("task") for t in own}
        people[name] = {**cfg, "tasks": own + [
            {**t, "everyone": True} for t in shared if t.get("task") not in names]}
    return people

class ScheduleCache:
    """In-memory cache of the schedule file with mtime-based invalidation."""

    def __init__(self, file_path: str) -> None:
        self._file_path = file_path
        self._mtime: float = 0.0
        self._data: dict[str, Any] = {}
        self._top_level: dict[str, Any] = {}

    def _refresh_if_stale(self) -> None:
        try:
            current_mtime = os.path.getmtime(self._file_path)
        except FileNotFoundError:
            logger.warning("Schedule file not found: %s", self._file_path)
            self._data = {}
            self._top_level = {}
            return

        if current_mtime == self._mtime:
            return

        try:
            with open(self._file_path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
                self._top_level = raw
                self._data = raw.get("schedules", {})
            self._mtime = current_mtime
            logger.info("Schedule cache refreshed from disk.")
        except (json.JSONDecodeError, OSError) as exc:
            logger.error("Failed to parse schedule file: %s", exc)
            self._data = {}
            self._top_level = {}

    def get_schedules(self) -> dict[str, Any]:
        """The schedule as saved, including "Everyone"."""
        self._refresh_if_stale()
        return self._data

    def get_people(self) -> dict[str, Any]:
        """The real assignees, each with Everyone's tasks added."""
        return expand_everyone(self.get_schedules())

    def get_timezone_name(self) -> str | None:
        self._refresh_if_stale()
        return self._top_level.get("timezone")

schedule_cache = ScheduleCache(DEFAULT_SCHEDULE_FILE)

# --- TIME HELPERS --------------------------------------------------------

def get_local_now_ms() -> int:
    """Return the current epoch time in milliseconds (server local)."""
    return int(datetime.now().timestamp() * 1000)

def get_day_key_for_tz(now_ms: int, tz) -> str:
    """Return the abbreviated weekday key for the given timestamp in a specific timezone."""
    dt = datetime.fromtimestamp(now_ms / 1000, tz=tz)
    days = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    return days[dt.weekday()]

def get_date_for_tz(now_ms: int, tz) -> str:
    """Return the household date (YYYY-MM-DD) for the given timestamp."""
    return datetime.fromtimestamp(now_ms / 1000, tz=tz).date().isoformat()

def tasks_for_day(person_cfg: dict[str, Any], day_key: str) -> list[dict[str, Any]]:
    """The person's tasks that run on this weekday."""
    return [
        t for t in person_cfg.get("tasks", [])
        if isinstance(t, dict) and (not t.get("days") or day_key in t["days"])
    ]

def parse_time_str_to_ms(time_str: str, now_ms: int, tz) -> int:
    """Convert HH:MM string to epoch ms for the current day in the given timezone.
    
    Uses timezone-aware datetime construction to handle DST transitions correctly.
    """
    hours, minutes = map(int, time_str.split(":"))
    today = datetime.fromtimestamp(now_ms / 1000, tz=tz)
    task_dt = today.replace(hour=hours, minute=minutes, second=0, microsecond=0)
    return int(task_dt.timestamp() * 1000)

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
    tz,
) -> dict[str, Any]:
    # In time order, so "next" means the soonest tasks, not the first ones
    # stored. Everyone's tasks are added after a person's own, so without
    # this they could be crowded out of the upcoming cards. Starts are
    # HH:MM, so text order is time order; equal times keep their stored order.
    tasks = sorted(
        (t for t in person_cfg.get("tasks", []) if isinstance(t, dict)),
        key=lambda t: str(t.get("start", "")),
    )
    color = person_cfg.get("color", "#666666")
    beeps = person_cfg.get("beeps", 1)
    sound = person_cfg.get("sound")
    complete_sound = person_cfg.get("complete_sound")
    color_deficiency = person_cfg.get("color_deficiency")
    sight = person_cfg.get("sight")

    done_key = f"done:{person_name}:{day_key}"
    done_tasks: set[str] = set(redis_client.smembers(done_key))

    attention_task: dict[str, Any] | None = None
    attention_state: str | None = None
    active_task: dict[str, Any] | None = None
    next_tasks: list[dict[str, Any]] = []
    state = "idle"

    for task_def in tasks:
        task_name = task_def.get("task", "")
        flag_data = redis_client.hgetall(flag_key_for(person_name, day_key, task_name))
        # A completed task goes into the done set straight away, but keeps
        # showing as COMPLETE (gold card, completion sound) while its flag lives.
        if task_name in done_tasks and flag_data.get("status") != "complete":
            continue

        task_days = task_def.get("days")
        if task_days and day_key not in task_days:
            continue

        # DST-safe parsing using the resolved timezone
        start_ms = parse_time_str_to_ms(task_def["start"], now_ms, tz)
        end_ms = start_ms + (task_def["duration_min"] * 60_000)

        task_obj = {
            "task": task_name,
            "start": task_def["start"],
            "start_ms": start_ms,
            "end_ms": end_ms,
            "duration_min": task_def["duration_min"],
            "color": color,
            "beeps": beeps,
            "everyone": bool(task_def.get("everyone")),
        }

        if start_ms <= now_ms < end_ms:
            current_state = "active"
        elif now_ms >= end_ms:
            current_state = "overtime"
        else:
            current_state = "idle"

        if flag_data:
            status = flag_data.get("status")
            if status == "complete":
                current_state = "complete"
            elif status == "missed":
                current_state = "missed"

        if current_state in ("overtime", "complete", "missed"):
            if attention_task is None or start_ms < attention_task["start_ms"]:
                attention_task = task_obj
                attention_state = current_state
        elif current_state == "active":
            if active_task is None or start_ms < active_task["start_ms"]:
                active_task = task_obj
                state = "active"

        if now_ms < start_ms and len(next_tasks) < 2:
            next_tasks.append({
                "task": task_name,
                "start": task_def["start"],
                "start_ms": start_ms,
            })

    if attention_state:
        state = attention_state
    elif active_task:
        state = "active"

    return {
        "person": person_name,
        "state": state,
        "attention_task": attention_task,
        "attention_state": attention_state,
        "active_task": active_task,
        "upcoming": next_tasks,
        "color": color,
        "color_deficiency": color_deficiency,
        "sight": sight,
        "beeps": beeps,
        "sound": sound,
        "complete_sound": complete_sound,
        "muted": is_person_muted(person_name),
        "timezone": str(tz),
    }

# --- REDIS OPERATIONS ----------------------------------------------------

# Redis set of person names whose kiosk sounds are muted. Stored server-side
# so a toggle on the admin phone reaches the kiosk tablet. No expiry.
MUTED_KEY = "muted"


def is_person_muted(person: str) -> bool:
    return bool(redis_client.sismember(MUTED_KEY, person))


def set_person_muted(person: str, muted: bool) -> None:
    if muted:
        redis_client.sadd(MUTED_KEY, person)
    else:
        redis_client.srem(MUTED_KEY, person)


def flag_key_for(person: str, day_key: str, task: str) -> str:
    """Redis key for a task's complete/missed flag on a given day.

    Scoped to the day so a flag set yesterday doesn't apply to today's
    occurrence of the same task.
    """
    return f"flag:{person}:{day_key}:{task}"


def flag_task_complete(
    person: str, task: str, now_ms: int, day_key: str,
) -> None:
    flag_key = flag_key_for(person, day_key, task)
    redis_client.hset(flag_key, mapping={
        "status": "complete",
        "created_at": now_ms,
    })
    redis_client.expire(flag_key, COMPLETE_EXPIRY_SECONDS)

    done_key = f"done:{person}:{day_key}"
    redis_client.sadd(done_key, task)
    redis_client.expire(done_key, DONE_SET_EXPIRY_SECONDS)

def flag_task_missed(
    person: str, task: str, now_ms: int, day_key: str,
) -> None:
    flag_key = flag_key_for(person, day_key, task)
    redis_client.hset(flag_key, mapping={
        "status": "missed",
        "created_at": now_ms,
    })
    # Stays until a parent clears it, or the day ends.
    redis_client.expire(flag_key, DONE_SET_EXPIRY_SECONDS)

def clear_task_flag(person: str, task: str, day_key: str) -> None:
    flag_key = flag_key_for(person, day_key, task)
    redis_client.delete(flag_key)

    done_key = f"done:{person}:{day_key}"
    redis_client.srem(done_key, task)