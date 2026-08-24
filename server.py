"""
FocusFlow Server v0.7.0
Architecture: Server-side state computation with Redis persistence.
Clients are dumb renderers receiving pre-computed state.
"""

from flask import Flask, jsonify, send_from_directory, request, Response
from datetime import datetime, timezone, timedelta
import os
import json
import redis
from typing import Any, Dict, List, Optional

# --- CONFIGURATION ---
REDIS_HOST = 'localhost'
REDIS_PORT = 6379
SCHEDULE_FILE = 'schedule.json'
LOCAL_TZ = timezone(timedelta(hours=8))  # Force UTC+8 on server
COMPLETE_EXPIRY_SECONDS = 120  # 2 minutes

# --- REDIS CLIENT ---
try:
    r = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True)
    r.ping()
    print("Connected to Redis.")
except Exception as e:
    print(f"CRITICAL: Failed to connect to Redis: {e}. Exiting.")
    exit(1)

app = Flask(__name__, static_folder='static', static_url_path='')

# --- HELPER FUNCTIONS ---

def get_local_now_ms() -> int:
    """Return current time in milliseconds since epoch, adjusted to LOCAL_TZ."""
    now_utc = datetime.now(timezone.utc)
    # Convert to local time, then back to timestamp
    local_dt = now_utc.astimezone(LOCAL_TZ)
    return int(local_dt.timestamp() * 1000)

def get_day_key(now_ms: int) -> str:
    """Return day key ('mon', 'tue', etc.) based on LOCAL_TZ."""
    dt = datetime.fromtimestamp(now_ms / 1000, tz=LOCAL_TZ)
    days = ['sun', 'mon', 'tue', 'wed', 'thu', 'fri', 'sat']
    return days[dt.weekday()]

def parse_time_str_to_ms(time_str: str, base_date_ms: int) -> int:
    """
    Convert HH:MM string to epoch ms for the given base_date (midnight of that day).
    base_date_ms should be the start of the local day (00:00:00).
    """
    h, m = map(int, time_str.split(':'))
    # base_date_ms is midnight of the local day. Add hours/minutes.
    return base_date_ms + (h * 3600000) + (m * 60000)

def get_midnight_ms(now_ms: int) -> int:
    """Get the epoch ms for 00:00:00 of the current local day."""
    dt = datetime.fromtimestamp(now_ms / 1000, tz=LOCAL_TZ)
    midnight = dt.replace(hour=0, minute=0, second=0, microsecond=0)
    return int(midnight.timestamp() * 1000)

# --- ROUTES ---

@app.route('/')
def index() -> Response:
    return send_from_directory('static', 'index.html')

@app.route('/admin')
def admin() -> Response:
    return send_from_directory('static', 'admin.html')

@app.route('/api/schedule')
def get_schedule() -> Response:
    try:
        with open(SCHEDULE_FILE, 'r', encoding='utf-8') as f:
            data = f.read()
            resp = jsonify(data)
            resp.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
            resp.headers['Pragma'] = 'no-cache'
            resp.headers['Expires'] = '0'
            return resp
    except FileNotFoundError:
        return jsonify({"error": "Schedule file not found"}), 404
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/schedule', methods=['POST'])
def save_schedule() -> Response:
    try:
        new_schedule = request.get_json()
        if not new_schedule:
            return jsonify({"error": "No JSON data provided"}), 400
        with open(SCHEDULE_FILE, 'w', encoding='utf-8') as f:
            json.dump(new_schedule, f, indent=2)
        return jsonify({"success": True, "message": "Schedule saved"})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/time')
def get_time() -> Response:
    now = datetime.now(LOCAL_TZ)
    return jsonify({
        'iso': now.isoformat(),
        'timestamp': now.timestamp(),
        'timezone': str(LOCAL_TZ)
    })

@app.route('/api/state')
def get_state() -> Response:
    """
    Returns fully computed state for all persons.
    Clients simply render this JSON.
    """
    now_ms = get_local_now_ms()
    day_key = get_day_key(now_ms)
    midnight_ms = get_midnight_ms(now_ms)
    
    schedule_data = {}
    try:
        with open(SCHEDULE_FILE, 'r', encoding='utf-8') as f:
            schedule_data = json.load(f).get('schedules', {})
    except Exception:
        pass

    result = []

    for person_name, person_cfg in schedule_data.items():
        tasks = person_cfg.get('tasks', [])
        color = person_cfg.get('color', '#666')
        beeps = person_cfg.get('beeps', 1)
        
        # Get done tasks for today from Redis (Set)
        done_key = f"done:{person_name}:{day_key}"
        done_tasks = set(r.smembers(done_key))

        active_task = None
        next_tasks = []
        state = 'idle'
        
        # Process tasks in order
        for t in tasks:
            task_name = t['task']
            
            # Skip if already done today
            if task_name in done_tasks:
                continue
            
            # Filter by day
            if t.get('days') and day_key not in t.get('days'):
                continue
            
            start_ms = parse_time_str_to_ms(t['start'], midnight_ms)
            end_ms = start_ms + (t['duration_min'] * 60000)
            
            task_obj = {
                'task': task_name,
                'start': t['start'],
                'start_ms': start_ms,
                'end_ms': end_ms,
                'duration_min': t['duration_min'],
                'color': color,
                'beeps': beeps
            }
            
            # Check flags (Redis Hash)
            flag_key = f"flag:{person_name}:{task_name}"
            flag_data = r.hgetall(flag_key)
            
            current_state = 'idle'
            if now_ms >= start_ms and now_ms < end_ms:
                current_state = 'active'
            elif now_ms >= end_ms:
                current_state = 'overtime'
            
            # Override with flag if present
            if flag_data:
                status = flag_data.get('status')
                if status == 'complete':
                    # Check expiry
                    created_at = float(flag_data.get('created_at', 0))
                    if (now_ms - created_at) > (COMPLETE_EXPIRY_SECONDS * 1000):
                        # Expired -> Mark as done
                        r.sadd(done_key, task_name)
                        r.delete(flag_key)
                        current_state = 'done' # Will be filtered out in next loop, but here we just mark
                        continue # Skip this task entirely
                    else:
                        current_state = 'complete'
                elif status == 'missed':
                    current_state = 'missed'
            
            # Determine if this is the active task
            if current_state in ['active', 'overtime', 'complete', 'missed']:
                if active_task is None or start_ms > active_task['start_ms']:
                    active_task = task_obj
                    state = current_state
            
            # Collect upcoming tasks (only if not active yet)
            if now_ms < start_ms and len(next_tasks) < 2:
                next_tasks.append({
                    'task': task_name,
                    'start': t['start'],
                    'start_ms': start_ms
                })
        
        # If no active task found, but we have upcoming, state is idle
        if active_task is None:
            state = 'idle'
        
        result.append({
            'person': person_name,
            'state': state,
            'active_task': active_task,
            'upcoming': next_tasks,
            'color': color,
            'beeps': beeps
        })

    return jsonify(result)

@app.route('/api/task/resolve', methods=['POST'])
def resolve_task() -> Response:
    """Mark a task as 'complete' or 'missed'."""
    try:
        data = request.get_json()
        if not data:
            return jsonify({"error": "No JSON data provided"}), 400
        
        person = data.get('person')
        task = data.get('task')
        action = data.get('action')
        
        if not person or not task or action not in ['complete', 'missed']:
            return jsonify({"error": "Missing person, task, or valid action"}), 400
        
        flag_key = f"flag:{person}:{task}"
        now_ms = get_local_now_ms()
        
        r.hset(flag_key, mapping={
            'status': action,
            'created_at': now_ms
        })
        
        # Set expiry for 'complete' flags
        if action == 'complete':
            r.expire(flag_key, COMPLETE_EXPIRY_SECONDS)
        
        return jsonify({"success": True, "message": f"Task '{task}' flagged as {action}"})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/task/clear', methods=['POST'])
def clear_task() -> Response:
    """Clear a flag."""
    try:
        data = request.get_json()
        if not data:
            return jsonify({"error": "No JSON data provided"}), 400
        
        person = data.get('person')
        task = data.get('task')
        
        if not person or not task:
            return jsonify({"error": "Missing person or task"}), 400
        
        flag_key = f"flag:{person}:{task}"
        r.delete(flag_key)
        
        return jsonify({"success": True, "message": f"Flag cleared for '{task}'"})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/favicon.ico')
def favicon() -> Response:
    return '', 204

if __name__ == '__main__':
    if not os.path.exists(SCHEDULE_FILE):
        with open(SCHEDULE_FILE, 'w', encoding='utf-8') as f:
            json.dump({"schedules": {}}, f)
    app.run(host='0.0.0.0', port=8080, debug=True)