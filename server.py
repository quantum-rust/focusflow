from flask import Flask, jsonify, send_from_directory
from datetime import datetime, timezone, timedelta
import os

app = Flask(__name__, static_folder='static', static_url_path='')

SCHEDULE_FILE = 'schedule.json'
LOCAL_TZ = timezone(timedelta(hours=8))  # Singapore UTC+8

@app.route('/')
def index():
    return send_from_directory('static', 'index.html')

@app.route('/api/schedule')
def get_schedule():
    with open(SCHEDULE_FILE, 'r') as f:
        resp = jsonify(f.read())
        resp.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
        resp.headers['Pragma'] = 'no-cache'
        resp.headers['Expires'] = '0'
        return resp

@app.route('/api/time')
def get_time():
    now = datetime.now(LOCAL_TZ)
    return jsonify({
        'iso': now.isoformat(),
        'timestamp': now.timestamp(),
        'timezone': str(LOCAL_TZ)
    })

@app.route('/favicon.ico')
def favicon():
    return '', 204

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=8080)