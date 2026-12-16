"""
FocusFlow Application Module
Flask application with API routes for the FocusFlow scheduling system.
"""
from __future__ import annotations

import hmac
import json
import os
import ssl
import threading
import time
from datetime import datetime
from typing import Any

from flask import Flask, Response, g, jsonify, request, send_from_directory

from config import (
    API_KEY,
    HTTP_PORT,
    HTTPS_PORT,
    TLS_CERT_FILE,
    TLS_KEY_FILE,
    TOKENS_FILE,
    COMPLETE_EXPIRY_SECONDS,
    DUMMY_API_KEY,
    REWARD_DAY_THRESHOLD,
    DONE_SET_EXPIRY_SECONDS,
    DATA_DIR,
    LOCAL_TZ,
    REDIS_HOST,
    REDIS_PORT,
    logger,
    resolve_schedule_tz,
)
import backup
import history
import pairing
import schedules
import sounds
import tokens
from state import (
    clear_task_flag,
    compute_person_state,
    flag_task_complete,
    flag_task_missed,
    get_date_for_tz,
    get_day_key_for_tz,
    get_local_now_ms,
    is_everyone,
    parse_time_str_to_ms,
    redis_client,
    schedule_cache,
    set_person_muted,
    tasks_for_day,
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

# Named schedules: move a schedule.json from before them into place.
try:
    schedules.migrate()
except OSError as exc:
    logger.critical(
        "Can't set up the schedules folder %s (%s). The data folder must be "
        "writable by the server's user (uid %d); in Docker, check FOCUSFLOW_UID "
        "and the owner of ./data.", schedules.SCHEDULES_DIR, exc, os.getuid())
    raise SystemExit(1)

# --- FLASK APP -----------------------------------------------------------

app = Flask(__name__, static_folder="static", static_url_path="")
# Largest request accepted (a backup upload is the biggest); larger ones get 413.
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024
# Pages and scripts: browsers and the apps' WebViews check for a newer copy
# every time (a 304 when unchanged), so an update reaches them straight away.
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0

token_store = tokens.TokenStore(TOKENS_FILE)

if not API_KEY:
    logger.critical("FOCUSFLOW_API_KEY is set but empty. Set a key, \"off\" to use "
                    "only device tokens, or unset it for the dummy key.")
    raise SystemExit(1)
if API_KEY == "off":
    logger.info("Shared API key off: only device tokens (%s) are accepted.", TOKENS_FILE)
elif API_KEY == DUMMY_API_KEY:
    logger.warning("Using the dummy API key (%s) until you create a device token "
                   "(./focusflow-token) or set FOCUSFLOW_API_KEY.", DUMMY_API_KEY)

def _shared_key_ok(key: str) -> bool:
    """The shared key: off when set to "off"; the public dummy key also
    stops working once any device token exists."""
    if API_KEY == "off":
        return False
    if API_KEY == DUMMY_API_KEY and token_store.has_active():
        return False
    return hmac.compare_digest(key.encode(), API_KEY.encode())

SEEN_KEY = "tokens:seen"     # Redis hash: token id -> {"at", "address"}
_seen_written: dict[str, float] = {}

def _note_seen(token_id: str) -> None:
    """When and where a tablet was last seen, for the Tablets page. Written
    at most once a minute per tablet."""
    now = time.time()
    if now - _seen_written.get(token_id, 0) < 60:
        return
    _seen_written[token_id] = now
    try:
        redis_client.hset(SEEN_KEY, token_id, json.dumps(
            {"at": int(now), "address": request.remote_addr or ""}))
    except Exception:   # never refuse a request over this
        logger.debug("Couldn't note when tablet %s was seen.", token_id, exc_info=True)

def _role_for(key: str) -> str | None:
    """'parent' or 'tablet' for a valid key or token, else None."""
    try:
        entry = token_store.verify(key)
    except (OSError, ValueError) as exc:
        _log_refusal(None, f"can't read {TOKENS_FILE} ({exc})")
        entry = None
    if entry:
        g.token_name = entry.get("name")
        g.token_id = entry.get("id")
        if entry["role"] == "tablet":
            _note_seen(entry["id"])
        return entry["role"]
    return "parent" if _shared_key_ok(key) else None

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

# The only /api/ requests that need no key: see pairing.py.
PAIRING_OPEN = {("POST", "/api/pair/start"), ("POST", "/api/pair/status")}

@app.before_request
def require_api_key():
    """Refuse API requests without the right key. Pages and static files
    stay open: they hold no data, and need to load to ask for the key."""
    if not request.path.startswith("/api/"):
        return None
    # A tablet without a key asks to be set up, and checks on its request.
    if (request.method, request.path) in PAIRING_OPEN:
        return None
    key = _request_key()
    role = _role_for(key) if key is not None else None
    if role is None:
        _log_refusal(request.remote_addr, "no API key" if key is None else "wrong API key")
        resp = jsonify({"error": "API key required" if key is None else "Invalid API key"})
        resp.status_code = 401
        resp.headers["WWW-Authenticate"] = 'Bearer realm="focusflow"'
        return resp
    # A tablet token shows the display and nothing else.
    if role == "tablet" and (request.method, request.path) not in tokens.TABLET_ALLOWED:
        _log_refusal(request.remote_addr, f"tablet token used for {request.method} {request.path}")
        return jsonify({"error": "This device's token is for the tablet display only.",
                        "code": "role"}), 403
    g.role = role
    return None

@app.route("/")
def index() -> Response:
    return send_from_directory("static", "index.html")

@app.route("/admin")
def admin() -> Response:
    return send_from_directory("static", "admin.html")

@app.route("/admin/report")
def admin_report() -> Response:
    return send_from_directory("static", "report.html")

@app.route("/admin/schedule")
def admin_schedule() -> Response:
    return send_from_directory("static", "schedule.html")

@app.route("/admin/sounds")
def admin_sounds() -> Response:
    return send_from_directory("static", "sounds.html")

@app.route("/media/<path:file>")
def media(file: str) -> Response:
    """An uploaded sound. Open like the pages and static sounds, since the
    tablet plays it with an <audio> element, which can't send a key."""
    path = sounds.file_path(file)
    if not path:
        return jsonify({"error": "No such sound"}), 404
    return send_from_directory(sounds.SOUNDS_DIR, file,
                               mimetype=sounds.MIMETYPES[file.rsplit(".", 1)[1]])

def _no_store(resp: Response) -> Response:
    resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    return resp

@app.errorhandler(schedules.ScheduleError)
def _schedule_error(exc: schedules.ScheduleError) -> Response:
    return jsonify({"error": str(exc)}), exc.status

@app.errorhandler(sounds.SoundError)
def _sound_error(exc: sounds.SoundError) -> Response:
    return jsonify({"error": str(exc), "details": exc.details}), exc.status

@app.route("/api/schedule")
def get_schedule() -> Response:
    """A schedule: ?name=<schedule>, or the active one. ?download=1 sends it
    as a .json file."""
    name = schedules.resolve(request.args.get("name"))
    try:
        data = schedules.read(name)
    except (json.JSONDecodeError, OSError) as exc:
        logger.error("Failed to read schedule %s: %s", name, exc)
        return jsonify({"error": "Failed to read schedule"}), 500
    resp = _no_store(jsonify(data))
    resp.headers["X-Schedule-Name"] = name
    if request.args.get("download"):
        resp.headers["Content-Disposition"] = f'attachment; filename="{name}.json"'
    return resp

@app.route("/api/schedule", methods=["POST"])
def save_schedule() -> Response:
    """Replace a schedule (?name=<schedule>, or the active one)."""
    new_schedule = request.get_json(silent=True)
    if not new_schedule:
        return jsonify({"error": "No JSON data provided"}), 400
    errors = validate_schedule(new_schedule)
    if errors:
        return jsonify({"error": "Validation failed", "details": errors}), 400
    try:
        with schedules.lock:
            name = schedules.resolve(request.args.get("name"))
            schedules.write(name, new_schedule)
    except (OSError, TypeError) as exc:
        logger.error("Failed to save schedule: %s", exc)
        return jsonify({"error": "Failed to save schedule"}), 500
    logger.info("Schedule %s saved.", name)
    return jsonify({"success": True, "message": "Schedule saved", "name": name})

@app.route("/api/schedules")
def list_schedules() -> Response:
    """Every schedule, with how many people and tasks it has, and which one
    the tablet shows."""
    out = []
    for name, data in schedules.all_schedules().items():
        people = data.get("schedules", {}) if isinstance(data, dict) else {}
        people = people if isinstance(people, dict) else {}
        out.append({
            "name": name,
            "people": sum(1 for p in people if not is_everyone(p)),
            "tasks": sum(len(c.get("tasks", [])) for c in people.values() if isinstance(c, dict)),
        })
    return _no_store(jsonify({"active": schedules.active_name(), "schedules": out,
                              "name_rule": schedules.NAME_RULE_TEXT}))

@app.route("/api/schedules", methods=["POST"])
def create_schedule() -> Response:
    """Add a schedule: {"name", and "copy_from": <schedule> to start from a
    copy, or "data": <schedule> to import one; otherwise it starts empty,
    with the active schedule's timezone}."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"error": "No JSON data provided"}), 400
    name = body.get("name")
    with schedules.lock:
        if body.get("copy_from"):
            data = schedules.read(schedules.resolve(body["copy_from"]))
        elif "data" in body:
            data = body["data"]
            errors = validate_schedule(data)
            if errors:
                return jsonify({"error": "That file isn't a schedule FocusFlow can use.",
                                "details": errors}), 400
        else:
            data = {"schedules": {}}
            try:
                tz = schedules.read(schedules.resolve(None)).get("timezone")
                if tz:
                    data = {"timezone": tz, "schedules": {}}
            except (schedules.ScheduleError, OSError, ValueError):
                pass
        schedules.create(name, data)
    return jsonify({"success": True, "name": name}), 201

@app.route("/api/schedules/active", methods=["POST"])
def set_active_schedule() -> Response:
    """Show another schedule on the tablet: {"name": <schedule>}."""
    body = request.get_json(silent=True) or {}
    name = body.get("name")
    if not isinstance(name, str) or not name:
        return jsonify({"error": "Missing name"}), 400
    with schedules.lock:
        name = schedules.set_active(name)
    return jsonify({"success": True, "active": name})

@app.route("/api/schedules/rename", methods=["POST"])
def rename_schedule() -> Response:
    """{"name": <schedule>, "new_name": <name>}."""
    body = request.get_json(silent=True) or {}
    if not isinstance(body.get("name"), str) or not body["name"]:
        return jsonify({"error": "Missing name"}), 400
    with schedules.lock:
        new = schedules.rename(body["name"], body.get("new_name"))
    return jsonify({"success": True, "name": new, "active": schedules.active_name()})

@app.route("/api/schedules/delete", methods=["POST"])
def delete_schedule() -> Response:
    """{"name": <schedule>}. The active schedule can't be deleted."""
    body = request.get_json(silent=True) or {}
    if not isinstance(body.get("name"), str) or not body["name"]:
        return jsonify({"error": "Missing name"}), 400
    with schedules.lock:
        schedules.delete(body["name"])
    return jsonify({"success": True})

@app.route("/api/assignee", methods=["POST"])
def update_assignee() -> Response:
    """Change one person's settings (color, color_deficiency, sight,
    reward_percent, sound, complete_sound) and nothing else, in the schedule
    given as "schedule" (default: the active one). Only those settings are
    checked: the person's tasks, and everyone else's, are left as they are."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"error": "No JSON data provided"}), 400
    person = body.get("person")
    if not isinstance(person, str) or not person:
        return jsonify({"error": "Missing person"}), 400
    settings = {k: v for k, v in body.items() if k not in ("person", "schedule")}
    if not settings:
        return jsonify({"error": "No settings to change"}), 400
    errors = validate_person_settings(person, settings)
    if is_everyone(person):
        errors += [f"{k} can't be set for {person}; set it for each assignee."
                   for k in settings if k != "color"]
    if errors:
        return jsonify({"error": "Validation failed", "details": errors}), 400

    try:
        with schedules.lock:
            name = schedules.resolve(body.get("schedule"))
            data = schedules.read(name)
            people = data.get("schedules") if isinstance(data, dict) else None
            cfg = people.get(person) if isinstance(people, dict) else None
            if not isinstance(cfg, dict):
                return jsonify({"error": "No such person"}), 404
            for key, value in settings.items():
                if value is None:
                    cfg.pop(key, None)
                else:
                    cfg[key] = value
            schedules.write(name, data)
    except (OSError, json.JSONDecodeError) as exc:
        logger.error("Failed to update person settings: %s", exc)
        return jsonify({"error": "Failed to save schedule"}), 500

    logger.info("Updated %s for %s in %s.", ", ".join(sorted(settings)), person, name)
    return jsonify({"success": True, "person": person, "schedule": name,
                    **{k: cfg.get(k) for k in settings}})

@app.route("/admin/pair")
def admin_pair() -> Response:
    return send_from_directory("static", "pair.html")

@app.errorhandler(pairing.PairingError)
def _pairing_error(exc: pairing.PairingError) -> Response:
    return jsonify({"error": str(exc)}), exc.status

@app.route("/api/pair/start", methods=["POST"])
def pair_start() -> Response:
    """No key needed. A tablet asks to be set up: returns the code to show,
    its QR code, and the secret the tablet checks back with."""
    result = pairing.start(request.remote_addr)
    logger.info("Tablet set-up requested from %s (code %s).", request.remote_addr,
                result["display"])
    return _no_store(jsonify(result))

@app.route("/api/pair/status", methods=["POST"])
def pair_status() -> Response:
    """No key needed. {"code", "poll"}: pending, expired, denied, or approved
    with the tablet's token (given once)."""
    body = request.get_json(silent=True) or {}
    return _no_store(jsonify(pairing.status(body.get("code"), body.get("poll"))))

def _using_dummy_key() -> bool:
    """This request uses the public dummy key, which stops working as soon
    as any device token exists (such as the one approving a tablet makes)."""
    return API_KEY == DUMMY_API_KEY and _request_key() == DUMMY_API_KEY

DUMMY_WARNING = ("This phone uses the temporary dummy key, which stops working once "
                 "any device has its own key. After this tablet is set up, this phone "
                 "will need a parent key: make one on the Pi with "
                 "./focusflow-token create \"Mum's phone\" --role parent --qr.")

@app.route("/api/pair/<code>")
def pair_info(code: str) -> Response:
    """A waiting tablet, for a parent to check before approving."""
    info = pairing.info(code)
    if _using_dummy_key():
        info["warning"] = DUMMY_WARNING
    return _no_store(jsonify(info))

@app.route("/api/pair/approve", methods=["POST"])
def pair_approve() -> Response:
    """{"code", "name"}: make a tablet token for the waiting tablet."""
    body = request.get_json(silent=True) or {}
    name = body.get("name")
    if not isinstance(name, str) or not name.strip():
        return jsonify({"error": "Give the tablet a name, like Kitchen tablet."}), 400
    if _using_dummy_key() and body.get("confirm") is not True:
        return jsonify({"error": DUMMY_WARNING, "code": "dummy"}), 409

    def make_token():
        try:
            return token_store.create(name.strip(), "tablet")
        except ValueError as exc:
            raise pairing.PairingError(str(exc)) from None
    result = pairing.approve(body.get("code"), make_token)
    who = getattr(g, "token_name", None) or "the shared key"
    logger.info("Tablet %s set up (token %s), approved by %s.", result["name"],
                result["id"], who)
    return jsonify({"success": True, **result})

@app.route("/api/tablets")
def list_tablets() -> Response:
    """The tablets set up with their own token (not revoked), newest first,
    with when each was last seen."""
    try:
        seen = redis_client.hgetall(SEEN_KEY)
    except Exception:
        seen = {}
    out = []
    for t in token_store.all():
        if t.get("role") != "tablet" or t.get("revoked"):
            continue
        try:
            last = json.loads(seen.get(t["id"], "null"))
        except ValueError:
            last = None
        out.append({"id": t["id"], "name": t.get("name"), "created": t.get("created"),
                    "last_seen": last["at"] if last else None,
                    "address": last.get("address") or None if last else None})
    out.sort(key=lambda t: t.get("created") or "", reverse=True)
    return _no_store(jsonify({"tablets": out}))

@app.route("/api/tablets/<token_id>/remove", methods=["POST"])
def remove_tablet(token_id: str) -> Response:
    """Revoke a tablet's token: it stops showing the day and shows a new
    set-up code. Only tablet tokens can be removed here."""
    entry = next((t for t in token_store.all() if t.get("id") == token_id
                  and t.get("role") == "tablet" and not t.get("revoked")), None)
    if entry is None:
        return jsonify({"error": "That tablet isn't set up any more."}), 404
    try:
        token_store.revoke(token_id)
    except (OSError, ValueError) as exc:
        logger.error("Couldn't remove tablet %s: %s", token_id, exc)
        return jsonify({"error": f"Couldn't remove the tablet: {exc}"}), 500
    try:
        redis_client.hdel(SEEN_KEY, token_id)
    except Exception:
        pass
    who = getattr(g, "token_name", None) or "the shared key"
    logger.info("Tablet %s (token %s) removed by %s.", entry.get("name"), token_id, who)
    return jsonify({"success": True, "name": entry.get("name")})

@app.route("/api/pair/deny", methods=["POST"])
def pair_deny() -> Response:
    body = request.get_json(silent=True) or {}
    pairing.deny(body.get("code"))
    logger.info("Tablet set-up request refused.")
    return jsonify({"success": True})

def _sound_users() -> dict[str, list[str]]:
    """Who uses each sound: path -> ["Sam (School, start)", ...]."""
    users: dict[str, list[str]] = {}
    for sched_name, data in schedules.all_schedules().items():
        people = data.get("schedules", {}) if isinstance(data, dict) else {}
        for person, cfg in (people.items() if isinstance(people, dict) else []):
            if not isinstance(cfg, dict):
                continue
            for field, label in (("sound", "start"), ("complete_sound", "done")):
                path = cfg.get(field)
                if isinstance(path, str):
                    users.setdefault(path, []).append(
                        f"{person.replace('_', ' ')} ({sched_name}, {label})")
    return users

@app.route("/api/sounds")
def list_sounds() -> Response:
    """The built-in and uploaded sounds, with who uses each."""
    users = _sound_users()
    return _no_store(jsonify({
        "builtin": [{**b, "used_by": users.get(b["path"], [])} for b in sounds.builtin()],
        "uploaded": [{**u, "used_by": users.get(u["path"], [])} for u in sounds.uploaded()],
        "max_bytes": sounds.MAX_BYTES,
    }))

@app.route("/api/sounds", methods=["POST"])
def upload_sound() -> Response:
    """Upload a sound: the file is the request body, ?name=<name>."""
    name = (request.args.get("name") or "").strip()
    entry = sounds.add(request.get_data(cache=False), name)
    return jsonify({"success": True, "sound": entry}), 201

@app.route("/api/sounds/<file>", methods=["POST"])
def update_sound(file: str) -> Response:
    """Change an uploaded sound's name, volume or trim:
    {"name", "volume": 0-100, "start": seconds, "end": seconds or null}."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not body:
        return jsonify({"error": "No settings to change"}), 400
    return jsonify({"success": True, "sound": sounds.update(file, body)})

@app.route("/api/sounds/<file>/delete", methods=["POST"])
def delete_sound(file: str) -> Response:
    """Delete an uploaded sound, unless someone's schedule still uses it."""
    with schedules.lock:
        users = _sound_users().get(sounds.UPLOAD_PREFIX + file, [])
        if users:
            return jsonify({"error": "That sound is still in use. Choose another sound "
                                     "for these first: " + "; ".join(users) + ".",
                            "used_by": users}), 409
        sounds.remove(file)
    return jsonify({"success": True})

@app.route("/api/time")
def get_time() -> Response:
    now = datetime.now(LOCAL_TZ)
    return jsonify({
        "iso": now.isoformat(),
        "timestamp": now.timestamp(),
        "timezone": str(LOCAL_TZ),
    })

_history_error_logged = -60.0

def reward_threshold(cfg: Any) -> float:
    """Share of a day's tasks that earns a star point: the person's
    reward_percent, or REWARD_DAY_THRESHOLD."""
    pct = cfg.get("reward_percent") if isinstance(cfg, dict) else None
    if isinstance(pct, int) and not isinstance(pct, bool) and 1 <= pct <= 100:
        return pct / 100
    return REWARD_DAY_THRESHOLD

@app.route("/api/state")
def get_state() -> Response:
    now_ms = get_local_now_ms()
    tz = resolve_schedule_tz(schedule_cache.get_timezone_name())
    day_key = get_day_key_for_tz(now_ms, tz)
    schedules = schedule_cache.get_people()

    today = get_date_for_tz(now_ms, tz)

    result: list[dict[str, Any]] = []
    for person_name, person_cfg in schedules.items():
        try:
            person_state = compute_person_state(
                person_name, person_cfg, now_ms, day_key, tz,
            )
            # Keep today's task list for the progress history, and add the
            # star points for the tablet. A history problem must never stop
            # the tablet showing tasks.
            try:
                history.record_scheduled(today, person_name, [
                    t.get("task", "") for t in tasks_for_day(person_cfg, day_key)])
                p = history.progress(person_name, today, reward_threshold(person_cfg))
                person_state["stars"] = {
                    "points": p["points"], "target": p["target"],
                    "reward_ready": p["reward_ready"],
                }
            except Exception:
                # Polled every second: log at most once a minute.
                global _history_error_logged
                if time.monotonic() - _history_error_logged >= 60:
                    _history_error_logged = time.monotonic()
                    logger.exception("Progress history unavailable (check %s "
                                     "is writable)", history.HISTORY_FILE)
            # Uploaded sounds' volume and trim, for the tablet.
            person_state["sound_clip"] = sounds.clip_for(person_state.get("sound"))
            person_state["complete_sound_clip"] = sounds.clip_for(
                person_state.get("complete_sound"))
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

        # Progress history: completed before its time was up counts as on time.
        on_time = False
        cfg = schedule_cache.get_people().get(person)
        if isinstance(cfg, dict):
            for t in tasks_for_day(cfg, day_key):
                if t.get("task") == task:
                    end_ms = (parse_time_str_to_ms(t["start"], now_ms, tz)
                              + t["duration_min"] * 60_000)
                    on_time = now_ms <= end_ms
                    break
        try:
            history.record_outcome(get_date_for_tz(now_ms, tz), person, task,
                                   action, on_time, now_ms)
        except Exception:
            logger.exception("Couldn't record '%s' for '%s' in the history", task, person)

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
        try:
            history.clear_outcome(get_date_for_tz(now_ms, tz), person, task)
        except Exception:
            logger.exception("Couldn't clear '%s' for '%s' in the history", task, person)

        logger.info("Flag cleared for task '%s' on '%s'", task, person)
        return jsonify({
            "success": True,
            "message": f"Flag cleared for '{task}'",
        })
    except Exception as exc:
        logger.error("Failed to clear task: %s", exc)
        return jsonify({"error": "Failed to clear task"}), 500

@app.route("/api/progress")
def get_progress() -> Response:
    """Star points since each person's last reward, with a daily summary."""
    now_ms = get_local_now_ms()
    tz = resolve_schedule_tz(schedule_cache.get_timezone_name())
    today = get_date_for_tz(now_ms, tz)
    schedules = schedule_cache.get_people()
    return jsonify([
        {"person": name, "color": (cfg or {}).get("color", "#666666"),
         **history.progress(name, today, reward_threshold(cfg))}
        for name, cfg in schedules.items()
    ])

@app.route("/api/progress/reward", methods=["POST"])
def give_reward() -> Response:
    """A parent gave the reward: start a new star tomorrow."""
    data = request.get_json(silent=True) or {}
    person = data.get("person")
    if not isinstance(person, str) or person not in schedule_cache.get_people():
        return jsonify({"error": "No such person"}), 404
    now_ms = get_local_now_ms()
    tz = resolve_schedule_tz(schedule_cache.get_timezone_name())
    history.record_reward(person, get_date_for_tz(now_ms, tz))
    logger.info("Reward given to %s.", person)
    return jsonify({"success": True, "person": person})

@app.route("/api/progress/adjust", methods=["POST"])
def adjust_progress() -> Response:
    """A parent adds or removes a shard by hand:
    {"person": str, "delta": 1 or -1, "note": optional str}, or undoes one:
    {"person": str, "undo": <adjustment id>}."""
    data = request.get_json(silent=True) or {}
    person = data.get("person")
    if not isinstance(person, str) or person not in schedule_cache.get_people():
        return jsonify({"error": "No such person"}), 404
    now_ms = get_local_now_ms()
    tz = resolve_schedule_tz(schedule_cache.get_timezone_name())
    today = get_date_for_tz(now_ms, tz)
    threshold = reward_threshold(schedule_cache.get_people()[person])

    if "undo" in data:
        undo = data["undo"]
        if not isinstance(undo, int) or isinstance(undo, bool) \
                or not history.undo_adjustment(person, undo):
            return jsonify({"error": "No such adjustment"}), 404
        logger.info("Undid shard adjustment %s for %s.", undo, person)
        return jsonify({"success": True, **history.progress(person, today, threshold)})

    delta = data.get("delta")
    if delta not in (1, -1) or isinstance(delta, bool):
        return jsonify({"error": "delta must be 1 or -1"}), 400
    note = data.get("note", "")
    if not isinstance(note, str):
        return jsonify({"error": "note must be text"}), 400
    # Plain text only, kept short; pages show it with textContent.
    note = "".join(ch for ch in note if ch.isprintable())[:80].strip()
    if delta == -1 and history.progress(person, today, threshold)["points"] <= 0:
        return jsonify({"error": "There are no shards to remove"}), 400

    history.add_adjustment(person, today, delta, note)
    logger.info("Shard %s for %s%s.", "added" if delta > 0 else "removed",
                person, f" ({note})" if note else "")
    return jsonify({"success": True, **history.progress(person, today, threshold)})

@app.route("/api/backup")
def download_backup() -> Response:
    """The schedule, reward history and mute settings as one .zip."""
    try:
        data = backup.create_backup()
    except Exception:
        logger.exception("Backup failed")
        return jsonify({"error": "Backup failed"}), 500
    name = f"focusflow-backup-{datetime.now(LOCAL_TZ).strftime('%Y%m%d-%H%M')}.zip"
    logger.info("Backup downloaded (%d bytes).", len(data))
    return Response(data, mimetype="application/zip", headers={
        "Content-Disposition": f'attachment; filename="{name}"',
        "Cache-Control": "no-store",
    })

@app.route("/api/restore", methods=["POST"])
def restore_from_backup() -> Response:
    """Replace the data with an uploaded backup (.zip as the request body).
    The current data is first saved as data/pre-restore-<time>.zip."""
    data = request.get_data(cache=False)
    if not data:
        return jsonify({"error": "No backup file sent"}), 400
    try:
        with schedules.lock, sounds.lock:
            result = backup.restore_backup(data)
    except backup.RestoreError as exc:
        return jsonify({"error": str(exc), "details": exc.details}), 400
    except Exception:
        logger.exception("Restore failed")
        return jsonify({"error": "Restore failed"}), 500
    return jsonify({"success": True, **result})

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
    if not os.access(DATA_DIR, os.W_OK):
        logger.warning(
            "The data folder %s isn't writable by uid %d, so saves from the "
            "admin pages will fail.", DATA_DIR, os.getuid())

    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"

    have_cert, have_key = os.path.exists(TLS_CERT_FILE), os.path.exists(TLS_KEY_FILE)
    if have_cert != have_key:
        logger.critical("Found only one of %s and %s. Add both for HTTPS, or remove "
                        "the other for plain HTTP.", TLS_CERT_FILE, TLS_KEY_FILE)
        raise SystemExit(1)
    if have_cert:
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        try:
            tls.load_cert_chain(TLS_CERT_FILE, TLS_KEY_FILE)
        except (OSError, ssl.SSLError) as exc:
            logger.critical("Can't use the certificate %s with key %s (%s). The key "
                            "must be readable by uid %d and match the certificate.",
                            TLS_CERT_FILE, TLS_KEY_FILE, exc, os.getuid())
            raise SystemExit(1)
        logger.info("Serving HTTPS on port %d with %s.", HTTPS_PORT, TLS_CERT_FILE)
        app.run(host="0.0.0.0", port=HTTPS_PORT, debug=debug_mode, ssl_context=tls)
    else:
        logger.info("No certificate in %s: serving plain HTTP on port %d.",
                    os.path.dirname(TLS_CERT_FILE) or ".", HTTP_PORT)
        app.run(host="0.0.0.0", port=HTTP_PORT, debug=debug_mode)