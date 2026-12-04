"""
FocusFlow Application Module
Flask application with API routes for the FocusFlow scheduling system.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any

from flask import Flask, Response, jsonify, request, send_from_directory

from config import (
    COMPLETE_EXPIRY_SECONDS,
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
from validation import validate_safe_name, validate_schedule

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

        write_schedule_atomic(new_schedule)
        logger.info("Schedule saved successfully.")
        return jsonify({"success": True, "message": "Schedule saved"})
    except (OSError, TypeError) as exc:
        logger.error("Failed to save schedule: %s", exc)
        return jsonify({"error": "Failed to save schedule"}), 500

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