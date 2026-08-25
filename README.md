# FocusFlow

A non-interactive, kiosk-mode task display system designed to externalize routine reminders for families managing ADHD and behavioural challenges. The system removes the parent from confrontation loops by acting as a neutral, environmental scaffold.

## Architecture

- **Server**: Modular Python Flask server with Redis persistence, running on a Single Board Computer (SBC)
- **Redis**: Containerised Redis instance (Alpine-based) for state storage
- **Kiosk Display**: Static HTML/CSS/JS page served to an Android tablet (LineageOS) in kiosk mode
- **Admin Page**: Mobile-first web interface for parents to confirm task completion, flag missed tasks, and edit schedules
- **State**: All time computations use raw epoch milliseconds with a forced UTC+8 offset, ensuring consistency regardless of device system time
- **Caching**: Schedule is cached in memory with mtime-based invalidation, eliminating per-request disk I/O

## File Structure

focusflow/
├── app.py                  # Flask app, routes, entry point
├── config.py               # Environment variables, constants, regex, logging
├── validation.py           # Schedule and input validation
├── state.py                # Schedule cache, time helpers, state computation, Redis ops
├── schedule.json           # Family schedule configuration
├── requirements.txt        # Python dependencies
├── docker-compose.yml      # Orchestration for Redis + Server
├── Dockerfile              # Container definition for the server
└── static/
    ├── index.html          # Kiosk display (tablet)
    ├── admin.html          # Admin interface (phone)
    ├── css/
    │   ├── kiosk.css       # Kiosk stylesheet
    │   └── admin.css       # Admin stylesheet
    └── js/
        ├── kiosk.js        # Kiosk client logic (audio, time sync, rendering)
        └── admin.js        # Admin client logic (form handling, API calls)

## Setup

### 1. Prerequisites

- Python 3.10+
- Docker (for the Redis container)
- Flask and redis-py (pip install -r requirements.txt)

### 2. Redis (Containerised)

Run the official Redis image in a lightweight container:

docker run -d \
  --name focusflow-redis \
  --restart unless-stopped \
  -p 6379:6379 \
  redis:7-alpine

Alternatively, use the provided docker-compose.yml (recommended).

### 3. Server

pip install -r requirements.txt
python app.py

Server runs on 0.0.0.0:8080. Set FLASK_DEBUG=1 to enable Flask's debug mode for development.

### 4. Kiosk Display (Tablet)

Open http://<server-ip>:8080 on the tablet. Configure the device in kiosk mode using Fully Kiosk Browser, Bromite, or a WebView wrapper with:

- Fullscreen enabled
- Navigation bar disabled
- Screen always on
- No tab switching

### 5. Admin Page (Phone)

Open http://<server-ip>:8080/admin on the parent's phone. The page auto-refreshes every 5 seconds.

## Schedule Configuration (schedule.json)

{
  "schedules": {
    "Family": {
      "color": "#6d4aff",
      "beeps": 5,
      "sound": "sounds/family_alert.mp3",
      "complete_sound": "sounds/celebrate.mp3",
      "tasks": [
        {
          "task": "WAKE UP",
          "start": "06:30",
          "duration_min": 5,
          "days": ["mon", "tue", "wed", "thu", "fri"]
        }
      ]
    }
  }
}

### Fields

| Field | Type | Description |
|-------|------|-------------|
| color | string | Hex colour (#RRGGBB) for the person's task cards on the kiosk |
| beeps | integer | Number of audio beeps played when a task becomes active (identifies person audibly) |
| sound | string (optional) | Relative path to a media file (.mp3/.wav/.ogg) played on activation. Falls back to beeps if missing. |
| complete_sound | string (optional) | Relative path to a media file played on completion. Falls back to ascending chime if missing. |
| tasks[].task | string | Task name displayed on the card |
| tasks[].start | string | Start time in 24-hour format (HH:MM) |
| tasks[].duration_min | integer | Duration in minutes (must be positive) |
| tasks[].days | string[] | Array of lowercase day abbreviations (mon, tue, wed, thu, fri, sat, sun). Omit for "all days". |

> **Note**: The server validates all schedule fields on POST /api/schedule. Invalid payloads are rejected with a 400 response and a list of validation errors.

## State Machine

### Task States

| State | Colour | Behaviour |
|-------|--------|-----------|
| **IDLE** | — | Clock display. Shows next 4 upcoming tasks across all persons. |
| **ACTIVE** | Person colour | Task is within its time window. Countdown timer shown. |
| **OVERTIME** | Person colour (red timer) | Task window has elapsed. Timer shows 0:00 in red. Remains until parent resolves. |
| **COMPLETE** | Gold (#FFD700) | Parent confirmed completion. Shown for the duration of COMPLETE_EXPIRY_SECONDS (default 10s), then task is removed from the queue. |
| **MISSED** | Red (#d32f2f, pulsing) | Parent flagged task as missed. Persists until parent clears it. |
| **DONE** | — | Internal server state. Task is permanently resolved for the day via the done: set. Not displayed. |

### State Transitions

IDLE → ACTIVE        (task window starts)
ACTIVE → OVERTIME     (task window ends, no parent action)
ACTIVE → COMPLETE     (parent taps "Complete" on admin page)
ACTIVE → MISSED       (parent taps "Missed" on admin page)
COMPLETE → DONE       (after COMPLETE_EXPIRY_SECONDS, task added to done: set at resolve time)
MISSED → IDLE         (parent taps "Clear Missed" on admin page)
DONE → (task skipped in compute_person_state for the rest of the day)

### No Auto-Resolution Principle

Tasks never auto-complete. Once a task's time window ends, it enters OVERTIME and stays there indefinitely until a parent explicitly confirms completion or flags it as missed. This enforces parental accountability and prevents the child from "waiting out" a task.

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| / | GET | Kiosk display page |
| /admin | GET | Admin interface page |
| /api/schedule | GET | Returns current schedule JSON |
| /api/schedule | POST | Saves updated schedule JSON (validated) |
| /api/time | GET | Returns server time (for clock sync) |
| /api/state | GET | Returns fully computed state for all persons |
| /api/task/resolve | POST | Marks a task as complete or missed |
| /api/task/clear | POST | Clears a flag (undo complete or clear missed) |

### Resolve Task

POST /api/task/resolve
{
  "person": "Billy",
  "task": "SHOWER",
  "action": "complete"
}

action can be "complete" or "missed".

When action is "complete", the task is immediately added to the day's done: set so it will not reappear after the display flag expires. The flag TTL only controls how long the gold COMPLETE card is visible.

### Clear Task Flag

POST /api/task/clear
{
  "person": "Billy",
  "task": "SHOWER"
}

Also removes the task from the done: set, returning it to its time-based state (active or overtime).

### Server-Side Validation

The POST /api/schedule endpoint validates all fields before writing to disk. The following constraints are enforced:

- color must match #RRGGBB hex format
- beeps must be an integer between 0 and 20
- sound and complete_sound (if present) must match safe relative paths ending in .mp3, .wav, or .ogg
- start must match HH:MM 24-hour format
- duration_min must be a positive integer
- days (if present) must be a non-empty array of valid day abbreviations
- Person and task names in POST /api/task/resolve and POST /api/task/clear are restricted to alphanumeric characters, spaces, underscores, and hyphens

Schedule writes are atomic (write-to-temp then rename) to prevent corruption on crash.

## Column Visibility

A person's column appears on the kiosk when:

- They have a task that is currently ACTIVE, OVERTIME, COMPLETE, or MISSED
- OR they have a task starting within the next 90 minutes

All visible columns share equal width. Each column contains:

1. Person heading (name banner)
2. Main task card (active/complete/missed)
3. Next 2 upcoming tasks (stacked, nearest at top)

## Audio Cues

Each person has a configurable beeps value. When a task becomes active, the kiosk plays the corresponding number of beeps to identify the person audibly. This allows the child to identify whose task triggered without seeing the screen.

Custom audio files can replace the default beeps and chimes. Place files in static/sounds/ and reference them via the sound and complete_sound fields in schedule.json. Supported formats: .mp3, .wav, .ogg. If a file is missing or fails to play, the system automatically falls back to synthesized tones.

The AudioContext is lazily initialised on first user interaction (to comply with browser autoplay policies) and automatically resumed if the browser suspends it after inactivity.

## Timezone Handling

All time calculations use raw epoch milliseconds with a forced UTC+8 offset. The kiosk and admin page both:

1. Fetch server time via /api/time
2. Compute serverTimeOffset = (serverTimestamp * 1000) - Date.now()
3. Use now() = Date.now() + serverTimeOffset for all calculations

This ensures both devices display identical times regardless of their individual system timezone settings. The kiosk re-syncs server time every 60 seconds.

## Therapeutic Context

FocusFlow is designed to support, not replace, professional therapy. It aligns with:

- **Parent Management Training (PMT)**: Externalises task initiation triggers, breaks coercive cycles
- **Dialectical Behavior Therapy for Adolescents (DBT-A)**: Provides predictable structure supporting emotional regulation

The system's design principle is that the **kiosk is neutral** — it is not a parent, it does not negotiate, and it does not respond to the child. The parent interacts solely through the admin page, removing themselves from direct confrontation.

## Deployment

### Docker Compose (Recommended for SBC)

A docker-compose.yml is provided to orchestrate both the Redis container and the FocusFlow server:

version: "3.8"

services:
  redis:
    image: redis:7-alpine
    container_name: focusflow-redis
    restart: unless-stopped
    ports:
      - "6379:6379"
    volumes:
      - redis-data:/data

  focusflow:
    build: .
    container_name: focusflow-server
    restart: unless-stopped
    depends_on:
      - redis
    ports:
      - "8080:8080"
    environment:
      - FLASK_DEBUG=0
      - REDIS_HOST=redis
      - REDIS_PORT=6379
      - COMPLETE_EXPIRY_SECONDS=10
      - DONE_SET_EXPIRY_SECONDS=86400
    volumes:
      - ./schedule.json:/app/schedule.json
      - ./static:/app/static

volumes:
  redis-data:

Deploy with:

docker compose up -d

This runs Redis in an Alpine-based container (lightweight, suitable for SBCs with limited RAM) and the FocusFlow server as a container. The REDIS_HOST environment variable is set to redis to allow the server to find the container by name.

### Systemd Service (Bare Metal)

If running the server directly on the SBC without containerising the app itself (Redis still in Docker):

[Unit]
Description=FocusFlow Server
After=network.target docker.service
Requires=docker.service

[Service]
Type=simple
WorkingDirectory=/opt/focusflow
ExecStartPre=/usr/bin/docker start focusflow-redis
ExecStart=/usr/bin/python3 app.py
Restart=always
RestartSec=5
Environment=FLASK_DEBUG=0
Environment=REDIS_HOST=localhost
Environment=REDIS_PORT=6379
Environment=COMPLETE_EXPIRY_SECONDS=10
Environment=DONE_SET_EXPIRY_SECONDS=86400

[Install]
WantedBy=multi-user.target

The ExecStartPre ensures the Redis container is running before the server starts. The Requires=docker.service and After=docker.service directives enforce correct startup ordering.

### Kiosk Configuration (LineageOS)

1. Install Fully Kiosk Browser or equivalent
2. Set startup URL to http://<server-ip>:8080
3. Enable fullscreen mode
4. Disable navigation bar and status bar
5. Set screen timeout to "Never"
6. Configure auto-launch on boot

## Limitations

- Task flags are stored in Redis. A Redis restart clears all flags and done sets.
- No authentication on API endpoints (assume trusted local network)
- No midnight rollover processing — old done: sets auto-expire after 24 hours via Redis TTL
- Admin page requires network access to the server
- No WebSocket support (polling only)
- No concurrent-edit detection on schedule saves (last-write-wins)

## Development Notes

This project was developed by Denis O'Toole, an IT engineering and architecture professional. The core architecture, business logic, state machine design, testing, and implementation were authored entirely by hand.

AI assistance (Lumo by Proton) was used in the following capacities:

- **Web presentation layout and CSS structuring** — because engineers aren't always UX designers
- **Debugging assistance** — tracing edge cases in the state computation and client polling loops
- **PEP 8 / PEP 257 conformance** — Python docstrings, type hints, and style enforcement
- **JavaScript coding standards** — JSDoc annotations, ES6+ refactoring, and decoupling from HTML

No AI was involved in architectural decisions, therapeutic model design, requirements definition, or acceptance testing. The AI served as a code-quality and formatting tool, not a co-designer.

## License

This project is licensed under the **FocusFlow Non-Commercial License (FFNCL) v1.0**.

You are free to use, modify, and distribute FocusFlow for **personal, educational, and non-commercial purposes** only. 

**Restrictions:**
- **No Commercial Use:** You may not sell, license, or incorporate this software into any commercial product or service.
- **No Derivative Distribution:** While you may modify the code for your own private use, you may not distribute modified versions without explicit written permission.
- **Attribution Required:** All copies must retain the original copyright and license notice.

For full legal terms, including warranty disclaimers and trademark reservations, see the [`LICENSE`](LICENSE) file in the root of this repository.

**Commercial Licensing:**  
If you wish to use FocusFlow for commercial purposes or distribute derivative works, please contact the author for a separate commercial license agreement.