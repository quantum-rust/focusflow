# FocusFlow — ADHD Task Display

A non-interactive, kiosk-mode task countdown system designed for ADHD task initiation support.

## Project Status

**Sprint 1: Complete** (2026-08-16)
- Functional prototype running on local workstation
- All five states implemented and tested
- Timezone handling validated
- Midnight rollover verified

**Sprint 2: Complete** (2026-08-16)
- Multi-person schedule support
- Day-of-week filtering (school days vs weekends)
- Dynamic layout (single, stacked, thin bars)
- Complete state with gold celebration display
- Person-specific audio beeps
- Idle view with next 4 upcoming tasks across all people

**Sprint 3: Planned** — Production deployment to SBC + LineageOS tablet

## Purpose

Provides a visual and auditory cue system for daily routine tasks (showering, brushing teeth, medication, etc.) without requiring user interaction. The display acts as a neutral "traffic light" — eliminating interpersonal confrontation around task initiation.

## Architecture

[SBC (Flask)] ──HTTP──> [Tablet (LineageOS Kiosk)] │ │ ├─ schedule.json └─ Browser (Fullscreen) └─ /api/time └─ Single HTML page /api/schedule └─ JS countdown + audio

- **Server**: Python Flask on an SBC (Raspberry Pi or similar), serves a static HTML page, a JSON schedule config, and a server-time endpoint for clock sync
- **Client**: Single HTML page with embedded JavaScript, designed to run in a locked-down browser on an Android tablet
- **No user interface**: The display is read-only. No buttons, no inputs, no negotiation surface

## States

| State | Background | Trigger | Audio |
|-------|-----------|---------|-------|
| IDLE | Dark grey | Between tasks, before first task, after midnight rollover | None |
| ACTIVE | Per-person colour | During a task window | Beep count per person (660Hz) |
| COMPLETE | Gold (#FFD700) | Task window ends, displays for 2 minutes | Ascending tone sequence |
| DONE | Blue | After last task of the day for all people | — |
| MISSED | Red (pulsing) | Manual trigger (reserved for future use) | One long tone (440Hz) |
| PENDING | Amber | Pre-task warning (reserved for future use) | One short beep (880Hz) |

### Per-Person Colours

| Person | Active Background | Beep Count |
|--------|------------------|------------|
| Family | Purple (#6d4aff) | 5 |
| Sam | Green (#00C853) | 2 |
| Alex | Pink (#E91E63) | 3 |

### State Transition Logic

The state machine evaluates per-person states every second:

1. **Before first task** → IDLE (including after midnight rollover)
2. **During a task window** → ACTIVE (with countdown)
3. **Task window ends** → COMPLETE (gold, 2-minute display)
4. **After last task** → DONE (when all people are done)
5. **Between tasks** → IDLE (clock/calendar view)

Midnight rollover: `timeStrToMs` recalculates for the new day, state machine transitions DONE → IDLE automatically.

### Dynamic Layout

| Condition | Layout |
|-----------|--------|
| No active tasks | IDLE view (clock + next 4 upcoming) |
| 1 active task (any person) | Full screen, single countdown |
| 2+ active tasks simultaneously | Family row (full width) + individual columns (side-by-side) |
| Inactive persons in multi mode | Thin bar (name + next task or "Free") |

## Schedule Configuration

### Format (`schedule.json`)

json { "schedules": { "Family": { "color": "#6d4aff", "beeps": 5, "tasks": [ { "task": "DINNER", "start": "19:00", "duration_min": 30, "days": ["mon","tue","wed","thu","fri","sat","sun"] } ] }, "Sam": { "color": "#00C853", "beeps": 2, "tasks": [ { "task": "WAKE UP", "start": "06:25", "duration_min": 5, "days": ["mon","tue","wed","thu","fri"] }, { "task": "WAKE UP", "start": "08:00", "duration_min": 10, "days": ["sat","sun"] } ] }, "Alex": { "color": "#E91E63", "beeps": 3, "tasks": [ { "task": "TAEKWONDO", "start": "17:00", "duration_min": 60, "days": ["mon","wed"] } ] } } }

### Schedule Fields

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `schedules` | object | Yes | Container for per-person schedule objects |
| `schedules.{name}.color` | string | Yes | Hex colour for ACTIVE background |
| `schedules.{name}.beeps` | number | Yes | Number of audio beeps on task activation |
| `schedules.{name}.tasks` | array | Yes | Array of task objects |
| `tasks[].task` | string | Yes | Display name of the task |
| `tasks[].start` | string | Yes | Start time in 24-hour local format (`"HH:MM"`) |
| `tasks[].duration_min` | number | Yes | Duration of the task window in minutes |
| `tasks[].days` | array | No | Days of week (`["mon","tue",...]`). Omit for all days |

### Day Keys

`sun`, `mon`, `tue`, `wed`, `thu`, `fri`, `sat`

## Timezone Handling

All time computation is done in raw epoch milliseconds. The system does NOT rely on the device's local timezone setting.

- `schedule.json` times are in **local time** (e.g., Singapore UTC+8)
- `FORCED_TZ_OFFSET_HOURS` constant in the JavaScript controls the offset
- `timeStrToMs()`: subtracts offset (local → UTC epoch)
- `getTimeParts()`: adds offset (UTC epoch → local for display)

## Setup

### Prerequisites

- Python 3.x with Flask
- An SBC (Raspberry Pi, etc.) or any machine that can run Flask
- An Android tablet (LineageOS recommended)

### Installation

1. Clone the repo:
   ```bash
   git clone <repo-url>
   cd focusflow
   ```

2. Install Flask:
   ```bash
   pip install flask
   ```

3. Edit `schedule.json` with your routine (local time, 24-hour)

4. Start the server:
   ```bash
   python server.py
   ```

5. Open `http://<server-ip>:8080` in a browser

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
| `FORCED_TZ_OFFSET_HOURS` | 8 | Timezone offset (Singapore = UTC+8) |
| `UPCOMING_THRESHOLD_MIN` | 30 | Minutes before task shows in thin bar |
| `COMPLETE_DISPLAY_MS` | 120000 | Duration of COMPLETE display (2 minutes) |

## File Structure

focusflow/ ├── server.py # Flask server ├── schedule.json # Multi-person schedule config (local time) ├── README.md ├── CHANGELOG.md ├── LICENSE └── static/ └── index.html # Single-page client (HTML + CSS + JS)

## Design Principles

1. **No user interface** — the display cannot be interacted with, gamed, or negotiated with
2. **System as trigger** — the screen/alarm initiates the task, not a parent
3. **Parent as enforcer** — the system signals, the parent enforces consequences
4. **Timezone independent** — works regardless of device timezone settings
5. **Simple JSON config** — schedule changes require no code changes or restarts
6. **Clean midnight rollover** — state machine naturally transitions DONE → IDLE at midnight
7. **Multi-person aware** — simultaneous tasks display in parallel, inactive persons collapse to thin bars
8. **Celebratory completion** — gold display acknowledges task completion before returning to idle

## License

Licensed under the **FocusFlow Non-Commercial License (FFNCL)** — see [LICENSE](LICENSE) file for full terms.

In summary:
- ✅ You may use, copy, modify, and distribute this software for personal and non-commercial purposes
- ✅ You must retain this license notice and attribution to the original author
- ❌ Commercial use, resale, or inclusion in commercial products is prohibited without express written permission
- ❌ Trademark rights are reserved
- 📝 Modifications must be clearly marked and documented
- 📄 Contact the author for commercial licensing arrangements

