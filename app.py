"""
FocusFlow Application Module
Flask application with API routes for the FocusFlow scheduling system.
"""
from __future__ import annotations

import hmac
import json
import os
import threading
import time
from datetime import datetime
from typing import Any

from flask import Flask, Response, jsonify, request, send_from_directory

from config import (
    API_KEY,
    COMPLETE_EXPIRY_SECONDS,
    DUMMY_API_KEY,
    DONE_SET_EXPIRY_SECONDS,
    DEFAULT_SCHEDULE_FILE,
    LOCAL_TZ,
    REDIS_HOST,
    REDIS_PORT,
    logger,
    resolve_schedule_tz,
)
from state import (
    clear_task_flag,
    compute_person_state,
    flag_task_complete,
    flag_task_missed,
    get_day_key_for_tz,
    get_local_now_ms,
    redis_client,
    schedule_cache,
    set_person_muted,
    write_schedule_atomic,
)
from validation import validate_person_settings, validate_safe_name, validate_schedule

# --- REDIS CONNECTION CHECK ----------------------------------------------

try:
    redis_client.ping()
    logger.info("Connected to Redis at %s:%d", REDIS_HOST, REDIS_PORT)
    logger.info(
        "COMPLETE_EXPIRY_SECONDS=%d, DONE_SET_EXPIRY_SECONDS=%d",
        COMPLETE_EXPIRY_SECONDS, DONE_SET_EXPIRY_SECONDS,
    )
except Exception:
    logger.critical("Failed to connect to Redis. Exiting.")
    raise SystemExit(1)

# --- FLASK APP -----------------------------------------------------------

app = Flask(__name__, static_folder="static", static_url_path="")

if not API_KEY:
    logger.critical("FOCUSFLOW_API_KEY is set but empty. Set a key, or unset it "
                    "to use the dummy key.")
    raise SystemExit(1)
if API_KEY == DUMMY_API_KEY:
    logger.warning("Using the dummy API key (%s). Set FOCUSFLOW_API_KEY to "
                   "your own key.", DUMMY_API_KEY)

def _request_key() -> str | None:
    auth = request.headers.get("Authorization", "")
    scheme, _, token = auth.partition(" ")
    if scheme.lower() == "bearer" and token.strip():
        return token.strip()
    return None

_last_refusal_log: dict[tuple[str | None, str], float] = {}

def _log_refusal(addr: str | None, reason: str) -> None:
    """Log a refused request, at most once a minute per address and reason,
    so a tablet polling every second without a key doesn't flood the log."""
    now = time.monotonic()
    if now - _last_refusal_log.get((addr, reason), -60.0) >= 60.0:
        _last_refusal_log[(addr, reason)] = now
        logger.warning("Refused %s %s from %s: %s (further refusals from this "
                       "address are logged once a minute)", request.method,
                       request.path, addr, reason)

@app.before_request
def require_api_key():
    """Refuse API requests without the right key. Pages and static files
    stay open: they hold no data, and need to load to ask for the key."""
    if not request.path.startswith("/api/"):
        return None
    key = _request_key()
    if key is None or not hmac.compare_digest(key.encode(), API_KEY.encode()):
        _log_refusal(request.remote_addr, "no API key" if key is None else "wrong API key")
        resp = jsonify({"error": "API key required" if key is None else "Invalid API key"})
        resp.status_code = 401
        resp.headers["WWW-Authenticate"] = 'Bearer realm="focusflow"'
        return resp
    return None

@app.route("/")
def index() -> Response:
    return send_from_directory("static", "index.html")

@app.route("/admin")
def admin() -> Response:
    return send_from_directory("static", "admin.html")

@app.route("/admin/schedule")
def admin_schedule() -> Response:
    return send_from_directory("static", "schedule.html")

@app.route("/api/schedule")
def get_schedule() -> Response:
    try:
        with open(DEFAULT_SCHEDULE_FILE, "r", encoding="utf-8") as fh:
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
    try:
        new_schedule = request.get_json()
        if not new_schedule:
            return jsonify({"error": "No JSON data provided"}), 400

        errors = validate_schedule(new_schedule)
        if errors:
            return jsonify(
                {"error": "Validation failed", "details": errors},
            ), 400

        with _schedule_write_lock:
            write_schedule_atomic(new_schedule)
        logger.info("Schedule saved successfully.")
        return jsonify({"success": True, "message": "Schedule saved"})
    except (OSError, TypeError) as exc:
        logger.error("Failed to save schedule: %s", exc)
        return jsonify({"error": "Failed to save schedule"}), 500

# Serialises schedule writes, so a settings change (read, change, write)
# can't interleave with another save.
_schedule_write_lock = threading.Lock()

@app.route("/api/assignee", methods=["POST"])
def update_assignee() -> Response:
    """Change one person's display settings (color, color_deficiency,
    sight) and nothing else. Only those settings are checked: the person's
    tasks, and everyone else's, are left as they are."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"error": "No JSON data provided"}), 400
    person = body.get("person")
    if not isinstance(person, str) or not person:
        return jsonify({"error": "Missing person"}), 400
    settings = {k: v for k, v in body.items() if k != "person"}
    if not settings:
        return jsonify({"error": "No settings to change"}), 400
    errors = validate_person_settings(person, settings)
    if errors:
        return jsonify({"error": "Validation failed", "details": errors}), 400

    try:
        with _schedule_write_lock:
            with open(DEFAULT_SCHEDULE_FILE, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            schedules = data.get("schedules") if isinstance(data, dict) else None
            cfg = schedules.get(person) if isinstance(schedules, dict) else None
            if not isinstance(cfg, dict):
                return jsonify({"error": "No such person"}), 404
            for key, value in settings.items():
                if value is None:
                    cfg.pop(key, None)
                else:
                    cfg[key] = value
            write_schedule_atomic(data)
    except (OSError, json.JSONDecodeError) as exc:
        logger.error("Failed to update person settings: %s", exc)
        return jsonify({"error": "Failed to save schedule"}), 500

    logger.info("Updated %s for %s.", ", ".join(sorted(settings)), person)
    return jsonify({"success": True, "person": person,
                    **{k: cfg.get(k) for k in settings}})

@app.route("/api/time")
def get_time() -> Response:
    now = datetime.now(LOCAL_TZ)
    return jsonify({
        "iso": now.isoformat(),
        "timestamp": now.timestamp(),
        "timezone": str(LOCAL_TZ),
    })

@app.route("/api/state")
def get_state() -> Response:
    now_ms = get_local_now_ms()
    tz = resolve_schedule_tz(schedule_cache.get_timezone_name())
    day_key = get_day_key_for_tz(now_ms, tz)
    schedules = schedule_cache.get_schedules()

    result: list[dict[str, Any]] = []
    for person_name, person_cfg in schedules.items():
        try:
            person_state = compute_person_state(
                person_name, person_cfg, now_ms, day_key, tz,
            )
            result.append(person_state)
        except Exception:
            logger.exception(
                "Error computing state for person '%s'", person_name,
            )

    return jsonify(result)

@app.route("/api/task/resolve", methods=["POST"])
def resolve_task() -> Response:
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

        now_ms = get_local_now_ms()
        tz = resolve_schedule_tz(schedule_cache.get_timezone_name())
        day_key = get_day_key_for_tz(now_ms, tz)

        if action == "complete":
            flag_task_complete(person, task, now_ms, day_key)
        else:
            flag_task_missed(person, task, now_ms, day_key)

        logger.info(
            "Task '%s' for '%s' flagged as %s", task, person, action,
        )
        return jsonify({
            "success": True,
            "message": f"Task '{task}' flagged as {action}",
        })
    except Exception as exc:
        logger.error("Failed to resolve task: %s", exc)
        return jsonify({"error": "Failed to resolve task"}), 500

@app.route("/api/task/clear", methods=["POST"])
def clear_task() -> Response:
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

        now_ms = get_local_now_ms()
        tz = resolve_schedule_tz(schedule_cache.get_timezone_name())
        day_key = get_day_key_for_tz(now_ms, tz)
        clear_task_flag(person, task, day_key)

        logger.info("Flag cleared for task '%s' on '%s'", task, person)
        return jsonify({
            "success": True,
            "message": f"Flag cleared for '{task}'",
        })
    except Exception as exc:
        logger.error("Failed to clear task: %s", exc)
        return jsonify({"error": "Failed to clear task"}), 500

@app.route("/api/mute", methods=["POST"])
def mute_person() -> Response:
    """Mute or unmute a person's kiosk sounds: {"person": str, "muted": bool}."""
    try:
        data = request.get_json(silent=True)
        if not data:
            return jsonify({"error": "No JSON data provided"}), 400

        person = data.get("person")
        muted = data.get("muted")

        if not validate_safe_name(person):
            return jsonify({"error": "Invalid person name"}), 400
        if not isinstance(muted, bool):
            return jsonify({"error": "'muted' must be true or false"}), 400

        set_person_muted(person, muted)
        logger.info("Sound %s for '%s'", "muted" if muted else "unmuted", person)
        return jsonify({"success": True, "person": person, "muted": muted})
    except Exception as exc:
        logger.error("Failed to set mute: %s", exc)
        return jsonify({"error": "Failed to set mute"}), 500


@app.route("/favicon.ico")
def favicon() -> Response:
    return "", 204

if __name__ == "__main__":
    if not os.path.exists(DEFAULT_SCHEDULE_FILE):
        try:
            with open(DEFAULT_SCHEDULE_FILE, "w", encoding="utf-8") as fh:
                json.dump({"schedules": {}}, fh)
        except OSError as exc:
            logger.critical(
                "Cannot create %s (%s). The folder must exist and be "
                "writable by the server's user (uid %d); in Docker, check "
                "FOCUSFLOW_UID and the owner of ./data.",
                DEFAULT_SCHEDULE_FILE, exc, os.getuid(),
            )
            raise SystemExit(1)
    elif not os.access(os.path.dirname(os.path.abspath(DEFAULT_SCHEDULE_FILE)), os.W_OK):
        logger.warning(
            "The folder holding %s isn't writable by uid %d, so saves from "
            "the admin page will fail.",
            DEFAULT_SCHEDULE_FILE, os.getuid(),
        )

    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(host="0.0.0.0", port=8080, debug=debug_mode)