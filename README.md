# FocusFlow

A non-interactive, kiosk-mode task display system designed to externalize routine reminders for families managing ADHD and behavioural challenges. The system removes the parent from confrontation loops by acting as a neutral, environmental scaffold.

## Architecture

- **Server**: Python Flask server running on a Single Board Computer (SBC)
- **Kiosk Display**: Static HTML/JS page served to an Android tablet (LineageOS) in kiosk mode
- **Admin Page**: Mobile-first web interface for parents to confirm task completion, flag missed tasks, and edit schedules
- **State**: All time computations use raw epoch milliseconds with a forced UTC+8 offset, ensuring consistency regardless of device system time

## File Structure

focusflow/ ├── server.py # Flask server with API endpoints ├── schedule.json # Family schedule configuration └── static/ ├── index.html # Kiosk display (tablet) └── admin.html # Admin interface (phone)

## Setup

### 1. Server

bash pip install flask python server.py

Server runs on `0.0.0.0:8080`.

### 2. Kiosk Display (Tablet)

Open `http://<server-ip>:8080` on the tablet. Configure the device in kiosk mode using Fully Kiosk Browser, Bromite, or a WebView wrapper with:
- Fullscreen enabled
- Navigation bar disabled
- Screen always on
- No tab switching

### 3. Admin Page (Phone)

Open `http://<server-ip>:8080/admin` on the parent's phone. The page auto-refreshes every 5 seconds.

## Schedule Configuration (`schedule.json`)

json { "schedules": { "Family": { "color": "#6d4aff", "beeps": 5, "tasks": [ { "task": "WAKE UP", "start": "06:30", "duration_min": 5, "days": ["mon", "tue", "wed", "thu", "fri"] } ] } } }

### Fields

| Field | Description |
|-------|-------------|
| `color` | Hex colour for the person's task cards on the kiosk |
| `beeps` | Number of audio beeps played when a task becomes active (identifies person audibly) |
| `tasks[].task` | Task name displayed on the card |
| `tasks[].start` | Start time in 24-hour format (HH:MM) |
| `tasks[].duration_min` | Duration in minutes |
| `tasks[].days` | Array of lowercase day abbreviations (`sun`, `mon`, `tue`, `wed`, `thu`, `fri`, `sat`) |

## State Machine

### Task States

| State | Colour | Behaviour |
|-------|--------|-----------|
| **IDLE** | — | Clock display. Shows next 4 upcoming tasks across all persons. |
| **ACTIVE** | Person colour | Task is within its time window. Countdown timer shown. |
| **OVERTIME** | Person colour (red timer) | Task window has elapsed. Timer shows 0:00 in red. Remains until parent resolves. |
| **COMPLETE** | Gold (#FFD700) | Parent confirmed completion. Shown for 2 minutes, then task is removed from the queue. |
| **MISSED** | Red (#d32f2f, pulsing) | Parent flagged task as missed. Persists until parent clears it. |
| **DONE** | — | Internal server state. Task is permanently resolved for the day. Not displayed. |

### State Transitions

IDLE → ACTIVE (task window starts) ACTIVE → OVERTIME (task window ends, no parent action) ACTIVE → COMPLETE (parent taps "Complete" on admin page) ACTIVE → MISSED (parent taps "Missed" on admin page) COMPLETE → DONE (after 2 minutes, server-side auto-expiry) MISSED → IDLE (parent taps "Clear Missed" on admin page) DONE → (task skipped in computePersonState for the rest of the day)

### No Auto-Resolution Principle

Tasks never auto-complete. Once a task's time window ends, it enters OVERTIME and stays there indefinitely until a parent explicitly confirms completion or flags it as missed. This enforces parental accountability and prevents the child from "waiting out" a task.

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/` | GET | Kiosk display page |
| `/admin` | GET | Admin interface page |
| `/api/schedule` | GET | Returns current schedule JSON |
| `/api/schedule` | POST | Saves updated schedule JSON |
| `/api/time` | GET | Returns server time (for clock sync) |
| `/api/flags` | GET | Returns all task flags (auto-expires COMPLETE → DONE after 2 min) |
| `/api/task/resolve` | POST | Marks a task as complete or missed |
| `/api/task/clear` | POST | Clears a flag (undo complete or clear missed) |

### Resolve Task

json POST /api/task/resolve { "person": "Sam", "task": "SHOWER", "action": "complete" }

`action` can be `"complete"` or `"missed"`.

### Clear Task Flag

json POST /api/task/clear { "person": "Sam", "task": "SHOWER" }

## Column Visibility

A person's column appears on the kiosk when:
- They have a task that is currently ACTIVE, OVERTIME, COMPLETE, or MISSED
- OR they have a task starting within the next 90 minutes

All visible columns share equal width. Each column contains:
1. Person heading (name banner)
2. Main task card (active/complete/missed)
3. Next 2 upcoming tasks (stacked, nearest at top)

## Audio Cues

Each person has a configurable `beeps` value. When a task becomes active, the kiosk plays the corresponding number of beeps to identify the person audibly. This allows the child to identify whose task triggered without seeing the screen.

## Timezone Handling

All time calculations use raw epoch milliseconds with a forced UTC+8 offset. The kiosk and admin page both:
1. Fetch server time via `/api/time`
2. Compute `serverOffsetMs = (serverTimestamp * 1000) - Date.now()`
3. Use `nowMs() = Date.now() + serverOffsetMs` for all calculations
4. Convert to display time using `getTimeParts()` which shifts by the forced offset

This ensures both devices display identical times regardless of their individual system timezone settings.

## Therapeutic Context

FocusFlow is designed to support, not replace, professional therapy. It aligns with:
- **Parent Management Training (PMT)**: Externalises task initiation triggers, breaks coercive cycles
- **Dialectical Behavior Therapy for Adolescents (DBT-A)**: Provides predictable structure supporting emotional regulation

The system's design principle is that the **kiosk is neutral** — it is not a parent, it does not negotiate, and it does not respond to the child. The parent interacts solely through the admin page, removing themselves from direct confrontation.

## Deployment

### Systemd Service

ini [Unit] Description=FocusFlow Server After=network.target

[Service] Type=simple WorkingDirectory=/opt/focusflow ExecStart=/usr/bin/python3 server.py Restart=always RestartSec=5

[Install] WantedBy=multi-user.target

### Kiosk Configuration (LineageOS)

1. Install Fully Kiosk Browser or equivalent
2. Set startup URL to `http://<server-ip>:8080`
3. Enable fullscreen mode
4. Disable navigation bar and status bar
5. Set screen timeout to "Never"
6. Configure auto-launch on boot

## Limitations

- Flags are stored in-memory on the server. A server restart clears all flags.
- No midnight rollover cleanup (old flags persist in memory but are harmless)
- Admin page requires network access to the server
- No authentication on API endpoints (assume trusted local network)
