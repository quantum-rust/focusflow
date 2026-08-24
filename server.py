"""
FocusFlow Server v0.7.0-dev

Architecture: Server-side state computation with Redis persistence.
Clients are dumb renderers receiving pre-computed state.

This module provides the Flask application and all API endpoints for
the FocusFlow scheduling system, including schedule management,
real-time state computation, and task resolution.

Functions:
    get_local_now_ms -- Return current epoch milliseconds in local timezone.
    get_day_key -- Return the abbreviated weekday key for a timestamp.
    parse_time_str_to_ms -- Convert a ``HH:MM`` string to epoch milliseconds.
    get_midnight_ms -- Return epoch milliseconds for local midnight of a date.

Routes:
    / -- Serve the kiosk interface.
    /admin -- Serve the admin panel.
    /api/schedule (GET) -- Retrieve the current schedule configuration.
    /api/schedule (POST) -- Save an updated schedule configuration.
    /api/time -- Return current server time and timezone info.
    /api/state -- Return fully computed state for all scheduled persons.
    /api/task/resolve (POST) -- Flag a task as complete or missed.
    /api/task/clear (POST) -- Clear a task flag.
    /favicon.ico -- Return an empty 204 response.
"""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from flask import Flask, Response, jsonify, request, send_from_directory
import redis

# --- CONFIGURATION -------------------------------------------------------

REDIS_HOST: str = os.environ.get("REDIS_HOST", "localhost")
REDIS_PORT: int = int(os.environ.get("REDIS_PORT", "6379"))
SCHEDULE_FILE: str = os.environ.get("SCHEDULE_FILE", "schedule.json")
LOCAL_TZ = timezone(timedelta(hours=8))  # Force UTC+8 on server
COMPLETE_EXPIRY_SECONDS: int = 120  # Lifetime of a 'complete' flag
DONE_SET_EXPIRY_SECONDS: int = 172_800  # 48 hours, auto-cleanup of old day keys
VALID_DAYS: tuple[str, ...] = (
    "mon", "tue", "wed", "thu", "fri", "sat", "sun",
)

# Regex patterns for input validation.
_TIME_RE = re.compile(r"^\d{2}:\d{2}$")
_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9 _-]+$")

# --- LOGGING -------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("focusflow")

# --- REDIS CLIENT --------------------------------------------------------

try:
    redis_client = redis.Redis(
        host=REDIS_HOST, port=REDIS_PORT, decode_responses=True,
    )
    redis_client.ping()
    logger.info("Connected to Redis at %s:%d", REDIS_HOST, REDIS_PORT)
except Exception:
    logger.critical("Failed to connect to Redis. Exiting.")
    raise SystemExit(1)

# --- FLASK APP -----------------------------------------------------------

app = Flask(__name__, static_folder="static", static_url_path="")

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

# --- VALIDATION ----------------------------------------------------------

def validate_schedule(data: Any) -> list[str]:
    """Validate a schedule payload before writing to disk.

    Args:
        data: The decoded JSON object to validate.

    Returns:
        A list of human-readable error strings. An empty list means the
        payload is valid.
    """
    errors: list[str] = []

    if not isinstance(data, dict):
        return ["Top-level object must be a JSON object."]

    schedules = data.get("schedules")
    if not isinstance(schedules, dict):
        return ["Missing or invalid 'schedules' key."]

    for person_name, cfg in schedules.items():
        if not isinstance(person_name, str) or not person_name.strip():
            errors.append(f"Invalid person name: {person_name!r}")
            continue

        if not isinstance(cfg, dict):
            errors.append(f"Config for '{person_name}' must be an object.")
            continue

        color = cfg.get("color", "#6d4aff")
        if not isinstance(color, str) or not _HEX_COLOR_RE.match(color):
            errors.append(
                f"Invalid color for '{person_name}': {color!r}"
            )

        beeps = cfg.get("beeps", 1)
        if not isinstance(beeps, int) or beeps < 0 or beeps > 20:
            errors.append(
                f"Invalid beep count for '{person_name}': {beeps!r}"
            )

        tasks = cfg.get("tasks", [])
        if not isinstance(tasks, list):
            errors.append(f"Tasks for '{person_name}' must be a list.")
            continue

        for idx, task in enumerate(tasks):
            if not isinstance(task, dict):
                errors.append(
                    f"Task #{idx} for '{person_name}' must be an object."
                )
                continue

            task_name = task.get("task")
            if not isinstance(task_name, str) or not task_name.strip():
                errors.append(
                    f"Task #{idx} for '{person_name}' has no 'task' name."
                )

            start = task.get("start")
            if not isinstance(start, str) or not _TIME_RE.match(start):
                errors.append(
                    f"Task #{idx} for '{person_name}' has invalid "
                    f"'start': {start!r}"
                )

            duration = task.get("duration_min")
            if not isinstance(duration, int) or duration <= 0:
                errors.append(
                    f"Task #{idx} for '{person_name}' has invalid "
                    f"'duration_min': {duration!r}"
                )

            days = task.get("days")
            if days is not None:
                if not isinstance(days, list) or not days:
                    errors.append(
                        f"Task #{idx} for '{person_name}' has invalid "
                        f"'days' list."
                    )
                elif not all(
                    isinstance(d, str) and d in VALID_DAYS for d in days
                ):
                    errors.append(
                        f"Task #{idx} for '{person_name}' has invalid "
                        f"day abbreviations in 'days'."
                    )

    return errors

def validate_safe_name(name: str | None) -> bool:
    """Check that a person or task name is safe for use in Redis keys.

    Args:
        name: The name to validate.

    Returns:
        True if the name matches the allowed character set.
    """
    return bool(name and _SAFE_NAME_RE.match(name))

# --- HELPER FUNCTIONS ----------------------------------------------------

def get_local_now_ms() -> int:
    """Return the current epoch time in milliseconds.

    The timezone of the server (:data:`LOCAL_TZ`) affects day-boundary
    calculations elsewhere, but epoch milliseconds are timezone-agnostic.

    Returns:
        Current Unix epoch time in milliseconds.
    """
    return int(datetime.now(timezone.utc).timestamp() * 1000)

def get_day_key(now_ms: int) -> str:
    """Return the abbreviated weekday key for the given timestamp.

    Args:
        now_ms: Epoch milliseconds (timezone-agnostic).

    Returns:
        One of ``"mon"``, ``"tue"``, ..., ``"sun"``, determined by
        :data:`LOCAL_TZ`.
    """
    dt = datetime.fromtimestamp(now_ms / 1000, tz=LOCAL_TZ)
    # Python's datetime.weekday(): 0 = Monday ... 6 = Sunday.
    days = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    return days[dt.weekday()]

def parse_time_str_to_ms(time_str: str, base_date_ms: int) -> int:
    """Convert a ``HH:MM`` string to epoch milliseconds.

    Args:
        time_str: A time string in ``HH:MM`` 24-hour format.
        base_date_ms: Epoch milliseconds for local midnight of the
            target day (00:00:00).

    Returns:
        Epoch milliseconds for the specified time on the given day.

    Raises:
        ValueError: If *time_str* is not in ``HH:MM`` format.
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

    Writes to a temporary file first, then renames it into place to
    prevent corruption if the process crashes mid-write.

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
        person_cfg: Configuration dict with ``tasks``, ``color``, ``beeps``.
        now_ms: Current epoch milliseconds.
        day_key: Abbreviated weekday (e.g. ``"mon"``).
        midnight_ms: Epoch ms for local midnight of the current day.

    Returns:
        A state dictionary with keys: ``person``, ``state``,
        ``active_task``, ``upcoming``, ``color``, ``beeps``.
    """
    tasks = person_cfg.get("tasks", [])
    color = person_cfg.get("color", "#666666")
    beeps = person_cfg.get("beeps", 1)

    done_key = f"done:{person_name}:{day_key}"
    done_tasks: set[str] = set(redis_client.smembers(done_key))

    active_task: dict[str, Any] | None = None
    next_tasks: list[dict[str, Any]] = []
    state = "idle"

    for task_def in tasks:
        task_name = task_def.get("task", "")

        # Skip tasks already marked done today.
        if task_name in done_tasks:
            continue

        # Filter by day-of-week if applicable.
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

        # Determine current time-based state.
        if start_ms <= now_ms < end_ms:
            current_state = "active"
        elif now_ms >= end_ms:
            current_state = "overtime"
        else:
            current_state = "idle"

        # Override with manual flags from Redis if present.
        flag_key = f"flag:{person_name}:{task_name}"
        flag_data = redis_client.hgetall(flag_key)

        if flag_data:
            status = flag_data.get("status")
            if status == "complete":
                created_at = float(flag_data.get("created_at", 0))
                if (now_ms - created_at) > (COMPLETE_EXPIRY_SECONDS * 1000):
                    # Expired complete flag: mark as permanently done.
                    redis_client.sadd(done_key, task_name)
                    redis_client.expire(
                        done_key, DONE_SET_EXPIRY_SECONDS,
                    )
                    redis_client.delete(flag_key)
                    continue
                current_state = "complete"
            elif status == "missed":
                current_state = "missed"

        # Select the active task (earliest-starting wins on ties).
        if current_state in ("active", "overtime", "complete", "missed"):
            if active_task is None or start_ms < active_task["start_ms"]:
                active_task = task_obj
                state = current_state

        # Collect up to 2 upcoming tasks (not yet started).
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
        "color": color,
        "beeps": beeps,
    }

# --- ROUTES --------------------------------------------------------------

@app.route("/")
def index() -> Response:
    """Serve the kiosk interface.

    Returns:
        The ``index.html`` static file.
    """
    return send_from_directory("static", "index.html")

@app.route("/admin")
def admin() -> Response:
    """Serve the admin panel.

    Returns:
        The ``admin.html`` static file.
    """
    return send_from_directory("static", "admin.html")

@app.route("/api/schedule")
def get_schedule() -> Response:
    """Retrieve the current schedule configuration.

    Returns:
        JSON response containing the full schedule object, with
        no-cache headers to prevent stale client data.
    """
    try:
        with open(SCHEDULE_FILE, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        resp = jsonify(data)
        resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        resp.headers["Pragma"] = "no-cache"
        resp.headers["Expires"] = "0"
        return resp
    except FileNotFoundError:
        logger.warning("Schedule file not found.")
        return jsonify({"error": "Schedule file not found"}), 404
    except (json.JSONDecodeError, OSError) as exc:
        logger.error("Failed to read schedule: %s", exc)
        return jsonify({"error": "Failed to read schedule"}), 500

@app.route("/api/schedule", methods=["POST"])
def save_schedule() -> Response:
    """Save an updated schedule configuration.

    Validates the incoming JSON payload before writing to disk.

    Returns:
        JSON response indicating success or a list of validation errors.
    """
    try:
        new_schedule = request.get_json()
        if not new_schedule:
            return jsonify({"error": "No JSON data provided"}), 400

        errors = validate_schedule(new_schedule)
        if errors:
            return jsonify({"error": "Validation failed", "details": errors}), 400

        write_schedule_atomic(new_schedule)
        logger.info("Schedule saved successfully.")
        return jsonify({"success": True, "message": "Schedule saved"})
    except (OSError, TypeError) as exc:
        logger.error("Failed to save schedule: %s", exc)
        return jsonify({"error": "Failed to save schedule"}), 500

@app.route("/api/time")
def get_time() -> Response:
    """Return current server time and timezone information.

    Returns:
        JSON with ``iso``, ``timestamp`` (epoch seconds), and
        ``timezone`` string.
    """
    now = datetime.now(LOCAL_TZ)
    return jsonify({
        "iso": now.isoformat(),
        "timestamp": now.timestamp(),
        "timezone": str(LOCAL_TZ),
    })

@app.route("/api/state")
def get_state() -> Response:
    """Return fully computed state for all scheduled persons.

    Iterates over every person in the cached schedule, determines their
    current task state (active, overtime, complete, missed, or idle),
    and collects upcoming tasks.

    Returns:
        A JSON array of per-person state objects.
    """
    now_ms = get_local_now_ms()
    day_key = get_day_key(now_ms)
    midnight_ms = get_midnight_ms(now_ms)

    schedules = schedule_cache.get_schedules()

    result: list[dict[str, Any]] = []
    for person_name, person_cfg in schedules.items():
        try:
            person_state = compute_person_state(
                person_name, person_cfg, now_ms, day_key, midnight_ms,
            )
            result.append(person_state)
        except Exception:
            logger.exception(
                "Error computing state for person '%s'", person_name,
            )

    return jsonify(result)

@app.route("/api/task/resolve", methods=["POST"])
def resolve_task() -> Response:
    """Flag a task as complete or missed.

    Expects a JSON body with ``person``, ``task``, and ``action`` fields.
    The ``action`` must be either ``"complete"`` or ``"missed"``.

    Returns:
        JSON response confirming the flag was set, or an error message.
    """
    try:
        data = request.get_json()
        if not data:
            return jsonify({"error": "No JSON data provided"}), 400

        person = data.get("person")
        task = data.get("task")
        action = data.get("action")

        if not person or not task or action not in ("complete", "missed"):
            return jsonify({
                "error": "Missing person, task, or valid action",
            }), 400

        if not validate_safe_name(person) or not validate_safe_name(task):
            return jsonify({"error": "Invalid person or task name"}), 400

        flag_key = f"flag:{person}:{task}"
        now_ms = get_local_now_ms()

        redis_client.hset(flag_key, mapping={
            "status": action,
            "created_at": now_ms,
        })

        if action == "complete":
            redis_client.expire(flag_key, COMPLETE_EXPIRY_SECONDS)

        logger.info("Task '%s' for '%s' flagged as %s", task, person, action)
        return jsonify({
            "success": True,
            "message": f"Task '{task}' flagged as {action}",
        })
    except Exception as exc:
        logger.error("Failed to resolve task: %s", exc)
        return jsonify({"error": "Failed to resolve task"}), 500

@app.route("/api/task/clear", methods=["POST"])
def clear_task() -> Response:
    """Clear a task flag (undo a complete or missed action).

    Expects a JSON body with ``person`` and ``task`` fields.

    Returns:
        JSON response confirming the flag was cleared, or an error.
    """
    try:
        data = request.get_json()
        if not data:
            return jsonify({"error": "No JSON data provided"}), 400

        person = data.get("person")
        task = data.get("task")

        if not person or not task:
            return jsonify({"error": "Missing person or task"}), 400

        if not validate_safe_name(person) or not validate_safe_name(task):
            return jsonify({"error": "Invalid person or task name"}), 400

        flag_key = f"flag:{person}:{task}"
        redis_client.delete(flag_key)

        logger.info("Flag cleared for task '%s' on '%s'", task, person)
        return jsonify({
            "success": True,
            "message": f"Flag cleared for '{task}'",
        })
    except Exception as exc:
        logger.error("Failed to clear task: %s", exc)
        return jsonify({"error": "Failed to clear task"}), 500

@app.route("/favicon.ico")
def favicon() -> Response:
    """Return an empty 204 response for favicon requests.

    Returns:
        An empty response with HTTP 204 status.
    """
    return "", 204

# --- ENTRY POINT ---------------------------------------------------------

if __name__ == "__main__":
    if not os.path.exists(SCHEDULE_FILE):
        with open(SCHEDULE_FILE, "w", encoding="utf-8") as fh:
            json.dump({"schedules": {}}, fh)

    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(host="0.0.0.0", port=8080, debug=debug_mode)