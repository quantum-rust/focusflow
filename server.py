from flask import Flask, jsonify, send_from_directory, request
from datetime import datetime, timezone, timedelta
import os
import json

app = Flask(__name__, static_folder='static', static_url_path='')

SCHEDULE_FILE = 'schedule.json'
LOCAL_TZ = timezone(timedelta(hours=8))

# Storage: { "Child_A": [ {"task": "WAKE UP", "status": "complete", "timestamp": "..."} ] }
task_flags = {}

@app.route('/')
def index():
    return send_from_directory('static', 'index.html')

@app.route('/admin')
def admin():
    return send_from_directory('static', 'admin.html')

@app.route('/api/schedule')
def get_schedule():
    try:
        with open(SCHEDULE_FILE, 'r') as f:
            data = f.read()
            resp = jsonify(data)
            resp.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
            resp.headers['Pragma'] = 'no-cache'
            resp.headers['Expires'] = '0'
            return resp
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/schedule', methods=['POST'])
def save_schedule():
    try:
        new_schedule = request.get_json()
        if not new_schedule:
            return jsonify({"error": "No JSON data provided"}), 400
        
        with open(SCHEDULE_FILE, 'w') as f:
            json.dump(new_schedule, f, indent=2)
        
        return jsonify({"success": True, "message": "Schedule saved"})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/time')
def get_time():
    now = datetime.now(LOCAL_TZ)
    return jsonify({
        'iso': now.isoformat(),
        'timestamp': now.timestamp(),
        'timezone': str(LOCAL_TZ)
    })

@app.route('/api/flags')
def get_flags():
    """
    Returns all flags, auto-expiring COMPLETE flags after 2 minutes.
    MISSED flags persist until manually cleared.
    """
    now = datetime.now(LOCAL_TZ)
    
    for person in list(task_flags.keys()):
        flags = task_flags[person]
        for flag in list(flags):
            if flag.get('status') == 'complete':
                flag_time = datetime.fromisoformat(flag['timestamp'])
                elapsed = (now - flag_time).total_seconds()
                if elapsed > 120:
                    # Don't delete — change status to 'done' so clients know it's resolved
                    flag['status'] = 'done'
        # Clean up empty lists
        if not flags:
            del task_flags[person]
    
    return jsonify(task_flags)

@app.route('/api/task/resolve', methods=['POST'])
def resolve_task():
    """
    Body: { "person": "Child_A", "task": "WAKE UP", "action": "complete" | "missed" }
    """
    try:
        data = request.get_json()
        person = data.get('person')
        task = data.get('task')
        action = data.get('action')

        if not person or not task or action not in ['complete', 'missed']:
            return jsonify({"error": "Missing person, task, or valid action"}), 400

        if person not in task_flags:
            task_flags[person] = []

        # Remove any existing flag for the same task
        task_flags[person] = [f for f in task_flags[person] if f.get('task') != task]

        task_flags[person].append({
            "task": task,
            "status": action,
            "timestamp": datetime.now(LOCAL_TZ).isoformat()
        })
        
        return jsonify({"success": True, "message": f"Task '{task}' flagged as {action}"})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/task/clear', methods=['POST'])
def clear_task():
    """
    Body: { "person": "Child_A", "task": "WAKE UP" }
    Removes the flag entirely (used for undo or clearing missed).
    """
    try:
        data = request.get_json()
        person = data.get('person')
        task = data.get('task')

        if not person or not task:
            return jsonify({"error": "Missing person or task"}), 400

        if person in task_flags:
            task_flags[person] = [f for f in task_flags[person] if f.get('task') != task]
            if not task_flags[person]:
                del task_flags[person]
            return jsonify({"success": True, "message": f"Flag cleared for '{task}'"})
        else:
            return jsonify({"success": True, "message": "No flag to clear"})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/favicon.ico')
def favicon():
    return '', 204

if __name__ == '__main__':
    if not os.path.exists(SCHEDULE_FILE):
        with open(SCHEDULE_FILE, 'w') as f:
            json.dump({"schedules": {}}, f)
    app.run(host='0.0.0.0', port=8080, debug=True)