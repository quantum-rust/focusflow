# FocusFlow — ADHD Task Display

A non-interactive, kiosk-mode task countdown system designed for ADHD task initiation support.

## Project Status

**Sprint 1: Complete** (2026-08-16)
- Functional prototype running on local workstation
- All states implemented and tested
- Timezone handling validated
- Midnight rollover verified

**Sprint 2: Complete** (2026-08-17)
- Multi-person schedule support
- Day-of-week filtering (school days vs weekends)
- Dynamic layout (horizontal equal-height cards)
- Complete state with gold celebration display
- Person-specific audio beeps
- Idle view with next 4 upcoming tasks across all people
- DONE state removed — system always reverts to IDLE

**Sprint 3: In Progress** (2026-08-18)
- Optimised workflow with parent confirmation loop
- Admin page for schedule editing and task resolution
- Parent-triggered COMPLETE and MISSED states
- Overtime display for unconfirmed tasks
- Production deployment to SBC + LineageOS tablet

## Purpose

Provides a visual and auditory cue system for daily routine tasks (showering, brushing teeth, medication, etc.) without requiring user interaction. The display acts as a neutral "traffic light" — eliminating interpersonal confrontation around task initiation.

The system signals. The parent enforces. The child responds.

## Workflow

### Task Lifecycle
                Schedule time reached
                          │
                          ▼
                     ┌─────────┐
                     │ ACTIVE  │  Green card + beeps
                     │ (count- │  Countdown shown
                     │  down)  │
                     └────┬────┘
                          │
                Duration ends
                          │
                          ▼
                ┌──────────────┐
                │ ACTIVE       │  Countdown shows 0:00
                │ (overtime)   │  Timer turns red
                └──────┬───────┘
                       │
          ┌────────────┼────────────┐
          │            │            │
Parent confirms    Parent flags    Parent does
(admin page)       missed         nothing
          │            │            │
          ▼            ▼            ▼
    ┌─────────┐  ┌─────────┐  Stays in
    │COMPLETE │  │ MISSED  │  overtime
    │ (gold)  │  │ (red)   │  until
    │ 2 min   │  │ pulse   │  resolved
    └────┬────┘  └────┬────┘
         │            │
         ▼            ▼
      IDLE      Parent clears
                 (admin page)
                           │
                           ▼
                        IDLE
Key Principle

The system does NOT auto-resolve tasks. A task stays ACTIVE (showing overtime) until the parent explicitly confirms completion or flags it as missed. This prevents the child from "waiting out" the timer and ensures parental accountability for every task.
Parent/Guardian Admin Page

Accessible from any phone or browser on the same network as the SBC.

URL: http://<server-ip>:8080/admin

Functions:

    View all scheduled tasks for the current day
    See which tasks are currently active (with live countdown)
    Confirm task completion (triggers COMPLETE state on kiosk)
    Flag task as missed (triggers MISSED state on kiosk)
    Clear missed state (returns kiosk to IDLE)
    Add, edit, or delete tasks in the schedule
    Auto-refreshes every 5 seconds

Mobile-first design — optimised for quick one-tap actions during the morning rush.
Architecture
[SBC (Flask)] ──HTTP──> [Tablet (LineageOS Kiosk)]
     │                            │
     ├─ /api/schedule             └─ Browser (Fullscreen)
     ├─ /api/time                 └─ Single HTML page
     ├─ /api/flags                    └─ JS countdown + audio
     ├─ /api/task/resolve
     ├─ /api/task/clear
     └─ /admin (parent phone)

    Server: Python Flask on an SBC, serves the kiosk page, admin page, schedule JSON, time endpoint, and task resolution endpoints
    Kiosk Client: Single HTML page with embedded JavaScript, runs in a locked-down browser on an Android tablet. No user interaction possible.
    Admin Client: Separate HTML page served by Flask, accessed from parent's phone. Lightweight, auto-refreshing, mobile-optimised.

States
State	Background	Trigger	Audio
IDLE	Dark grey	No active tasks, between tasks, after midnight rollover	None
ACTIVE	Per-person colour	Scheduled task window opens	Beep count per person (660Hz)
ACTIVE (overtime)	Per-person colour (red timer)	Task duration ends, parent has not confirmed	None
COMPLETE	Gold (#FFD700)	Parent confirms completion via admin page	Ascending tone sequence
MISSED	Red (pulsing)	Parent flags missed via admin page	One long tone (440Hz)
PENDING	Amber	Pre-task warning (reserved for future use)	One short beep (880Hz)
Per-Person Configuration
Person	Active Background	Beep Count
Family	Purple (#6d4aff)	5
Child_A	Green (#00C853)	2
Child_B	Pink (#E91E63)	3
State Transition Logic

The state machine evaluates per-person states every second:

    No active tasks → IDLE (clock + upcoming tasks)
    Scheduled task window opens → ACTIVE (green card, countdown, beeps)
    Task duration ends, no parent action → ACTIVE continues, countdown shows 0:00, timer turns red
    Parent confirms completion → COMPLETE (gold, 2-minute display) → IDLE
    Parent flags missed → MISSED (red, pulsing) → stays until parent clears → IDLE
    Between tasks → IDLE (clock + upcoming)

Midnight rollover: timeStrToMs recalculates for the new day, state machine stays in IDLE automatically.
Dynamic Layout
Condition	Layout
No active tasks	IDLE view (full-screen clock + next 4 upcoming)
1+ active tasks	Header bar (clock/date/day) + horizontal row of equal-height task cards
Active + inactive persons	Active cards (top row) + inactive cards (bottom row, muted)
Header Bar

Visible only when tasks are active. Shows:

    Left: Live clock
    Centre: Date
    Right: Day of week

Hidden during IDLE to preserve the immersive clock/calendar display.
Schedule Configuration
Via Admin Page (Recommended)

Navigate to http://<server-ip>:8080/admin to add, edit, or delete tasks through a form interface. Changes are saved to schedule.json immediately and picked up by the kiosk within 5 minutes (or instantly on page refresh).
Via Manual JSON Edit (Advanced)

Edit schedule.json directly. The kiosk auto-reloads every 5 minutes.
Format (schedule.json)
{
  "schedules": {
    "Family": {
      "color": "#6d4aff",
      "beeps": 5,
      "tasks": [
        { "task": "DINNER",  "start": "19:00", "duration_min": 30, "days": ["mon","tue","wed","thu","fri","sat","sun"] }
      ]
    },
    "Child_A": {
      "color": "#00C853",
      "beeps": 2,
      "tasks": [
        { "task": "WAKE UP",  "start": "06:25", "duration_min": 5, "days": ["mon","tue","wed","thu","fri"] },
        { "task": "WAKE UP",  "start": "08:00", "duration_min": 10, "days": ["sat","sun"] }
      ]
    },
    "Child_B": {
      "color": "#E91E63",
      "beeps": 3,
      "tasks": [
        { "task": "TAEKWONDO", "start": "17:00", "duration_min": 60, "days": ["mon","wed"] }
      ]
    }
  }
}
Schedule Fields
Field	Type	Required	Description
schedules	object	Yes	Container for per-person schedule objects
schedules.{name}.color	string	Yes	Hex colour for ACTIVE background
schedules.{name}.beeps	number	Yes	Number of audio beeps on task activation
schedules.{name}.tasks	array	Yes	Array of task objects
tasks[].task	string	Yes	Display name of the task
tasks[].start	string	Yes	Start time in 24-hour local format ("HH:MM")
tasks[].duration_min	number	Yes	Duration of the task window in minutes
tasks[].days	array	No	Days of week (["mon","tue",...]). Omit for all days
Day Keys

sun, mon, tue, wed, thu, fri, sat
API Endpoints
Endpoint	Method	Purpose	Consumer
/	GET	Kiosk display page	Tablet browser
/admin	GET	Admin page for parent	Parent phone
/api/schedule	GET	Fetch schedule JSON	Kiosk + admin
/api/schedule	POST	Save updated schedule	Admin page
/api/time	GET	Server timestamp for clock sync	Kiosk
/api/flags	GET	Current parent override flags	Kiosk
/api/task/resolve	POST	Confirm or flag a task	Admin page
/api/task/clear	POST	Clear MISSED state	Admin page
/favicon.ico	GET	Returns 204 (suppresses 404)	Browser
Timezone Handling

All time computation is done in raw epoch milliseconds. The system does NOT rely on the device's local timezone setting.

    schedule.json times are in local time (e.g., Singapore UTC+8)
    FORCED_TZ_OFFSET_HOURS constant in the JavaScript controls the offset
    timeStrToMs(): subtracts offset (local → UTC epoch)
    getTimeParts(): adds offset (UTC epoch → local for display)

Setup
Prerequisites

    Python 3.x with Flask
    An SBC (Raspberry Pi, etc.) or any machine that can run Flask
    An Android tablet (LineageOS recommended)

Installation

    Clone the repo:

   git clone <repo-url>
   cd focusflow
   ```

2. Install Flask:
   ```bash
   pip install flask
   ```

3. Edit `schedule.json` with your routine (or use the admin page after starting)

4. Start the server:
   ```bash
   python server.py
   ```

5. Open kiosk: `http://<server-ip>:8080` in a browser
6. Open admin: `http://<server-ip>:8080/admin` on parent phone

### Tablet Kiosk Setup (LineageOS)

1. Install a kiosk browser (Fully Kiosk Browser or Bromite with kiosk flags)
2. Configure it to:
   - Launch on boot
   - Point to `http://<server-ip>:8080`
   - Keep screen always on
   - Disable navigation bar, status bar, and notification shade
3. Optionally disable the launcher and settings via ADB:
   ```bash
   adb shell pm disable-user --user 0 com.android.settings
   adb shell pm disable-user --user 0 com.android.launcher3
   ```
4. Set timezone on tablet (optional — the JS handles TZ independently):
   ```bash
   adb shell setprop persist.sys.timezone Asia/Singapore
   ```

## JavaScript Constants

| Constant | Default | Description |
|----------|---------|-------------|
| `SYNC_INTERVAL_MS` | 60000 | How often to resync server clock |
| `POLL_INTERVAL_MS` | 1000 | How often to recompute state |
| `FLAG_POLL_INTERVAL_MS` | 2000 | How often kiosk polls for parent flags |
| `FORCED_TZ_OFFSET_HOURS` | 8 | Timezone offset (Singapore = UTC+8) |
| `UPCOMING_THRESHOLD_MIN` | 30 | Minutes before task shows in inactive card |
| `COMPLETE_DISPLAY_MS` | 120000 | Duration of COMPLETE display (2 minutes) |

## File Structure

focusflow/ ├── server.py # Flask server (kiosk + admin + API) ├── schedule.json # Multi-person schedule config (local time) ├── README.md ├── CHANGELOG.md ├── LICENSE └── static/ ├── index.html # Kiosk display (HTML + CSS + JS) └── admin.html # Admin page (HTML + CSS + JS)

## Design Principles

1. **No user interface on kiosk** — the display cannot be interacted with, gamed, or negotiated with
2. **System as trigger** — the screen/alarm initiates the task, not a parent
3. **Parent as enforcer** — the system signals, the parent enforces consequences
4. **No auto-resolution** — tasks stay ACTIVE until the parent confirms or flags; the child cannot "wait out" a timer
5. **Timezone independent** — works regardless of device timezone settings
6. **Simple JSON config** — schedule changes require no code changes or restarts
7. **Clean midnight rollover** — state machine naturally transitions to IDLE at midnight
8. **Multi-person aware** — simultaneous tasks display in parallel, inactive persons collapse to muted cards
9. **Celebratory completion** — gold display acknowledges task completion before returning to idle
10. **Parental accountability** — every task resolution is an explicit parent action, not an automatic timeout

## Recommended Therapeutic Framework

FocusFlow is designed to operate within a broader therapeutic strategy for ADHD with comorbid emotional dysregulation and oppositional behaviour. It serves as an environmental scaffold for:

- **Parent Management Training (PMT)** — FocusFlow externalises task triggers, allowing PMT techniques (positive reinforcement, consistent limit-setting, breaking coercive cycles) to operate within a structured daily routine
- **Dialectical Behaviour Therapy for Adolescents (DBT-A)** — the neutral trigger mechanism removes interpersonal confrontation, creating space for DBT skills (distress tolerance, emotion regulation) to develop
- **Pharmacological treatment** — medication provides the neurochemical baseline; FocusFlow provides the structural scaffold; therapy provides the skill development

The system is a tool, not a treatment. It works best when integrated with professional therapeutic support.

## License

Licensed under the **FocusFlow Non-Commercial License (FFNCL)** — see [LICENSE](LICENSE) file for full terms.

In summary:
- ✅ You may use, copy, modify, and distribute this software for personal and non-commercial purposes
- ✅ You must retain this license notice and attribution to the original author
- ❌ Commercial use, resale, or inclusion in commercial products is prohibited without express written permission
- ❌ Trademark rights are reserved
- 📝 Modifications must be clearly marked and documented
- 📄 Contact the author for commercial licensing arrangements