# FocusFlow — ADHD Task Display

A non-interactive, kiosk-mode task countdown system designed for ADHD task initiation support.

## Project Status

**Sprint 1: Complete** (2026-08-16)
- Functional prototype running on local workstation
- All five states implemented and tested
- Timezone handling validated
- Midnight rollover verified
- Ready for production deployment

**Sprint 2: Planned** — Production deployment to SBC + LineageOS tablet

## Purpose

Provides a visual and auditory cue system for daily routine tasks (showering, brushing teeth, medication, etc.) without requiring user interaction. The display acts as a neutral "traffic light" — eliminating interpersonal confrontation around task initiation.

## Architecture

[SBC (Flask)]  ──HTTP──> [ Tablet (LineageOS Kiosk)] 
                           │ 
                           ├─ schedule.json 
                           └─ Browser (Fullscreen)
                              └─ /api/time 
                              └─ Single HTML page 
                              └─ /api/schedule 
                              └─ JS countdown + audio

- **Server**: Python Flask on an SBC (Raspberry Pi or similar), serves a static HTML page, a JSON schedule config, and a server-time endpoint for clock sync
- **Client**: Single HTML page with embedded JavaScript, designed to run in a locked-down browser on an Android tablet
- **No user interface**: The display is read-only. No buttons, no inputs, no negotiation surface

## States

| State | Background | Trigger | Audio |
|-------|-----------|---------|-------|
| IDLE  | Dark grey | Between tasks, before first task, after midnight rollover | None |
| ACTIVE | Green | During a task window | Two short beeps (660Hz) |
| MISSED | Red (pulsing) | Manual trigger (reserved for future use) | One long tone (440Hz) |
| DONE | Blue | After last task of the day | Three ascending beeps |
| PENDING | Amber | Pre-task warning (reserved for future use) | One short beep (880Hz) |

**IDLE** also displays a live clock, full date, and the day's schedule.

### State Transition Logic

The state machine evaluates in priority order every second:

1. **Before first task** → IDLE (including after midnight rollover)
2. **After last task ends** → DONE
3. **During a task window** → ACTIVE (with countdown)
4. **In a gap between tasks** → IDLE (clock/calendar view)

This structure ensures clean transitions across midnight — when the date changes, `timeStrToMs` recalculates task times for the new day, and the state machine naturally moves from DONE → IDLE without manual reset.

## Timezone Handling

All time computation is done in raw epoch milliseconds. The system does NOT rely on the device's local timezone setting.

- `schedule.json` times are in **local time** (e.g., Singapore UTC+8)
- `FORCED_TZ_OFFSET_HOURS` constant in the JavaScript controls the offset
- `timeStrToMs()`: subtracts offset (local → UTC epoch)
- `getTimeParts()`: adds offset (UTC epoch → local for display)

This ensures correct behaviour regardless of the device's system timezone.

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

3. Edit `schedule.json` with your routine times (local time, 24-hour):

   ```json
   {
     "schedule": [
       { "task": "WAKE UP",          "start": "06:25", "duration_min": 5  },
       { "task": "SHOWER",           "start": "06:30", "duration_min": 15 },
       { "task": "BRUSH TEETH",      "start": "06:50", "duration_min": 5  },
       { "task": "BREAKFAST + MEDS", "start": "07:00", "duration_min": 20 },
       { "task": "FREE TIME",        "start": "07:25", "duration_min": 95 },
       { "task": "DINNER",           "start": "19:00", "duration_min": 30 },
       { "task": "SHOWER",           "start": "19:35", "duration_min": 15 },
       { "task": "BRUSH TEETH",      "start": "19:55", "duration_min": 5  },
       { "task": "BEDTIME",          "start": "20:00", "duration_min": 30 }
     ]
   }
   ```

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
3. Optionally disable the launcher and settings via ADB for maximum lockdown:
   ```bash
   adb shell pm disable-user --user 0 com.android.settings
   adb shell pm disable-user --user 0 com.android.launcher3
   ```
4. Set timezone on tablet (optional — the JS handles TZ independently):
   ```bash
   adb shell setprop persist.sys.timezone Asia/Singapore
   ```

## Configuration

### Schedule (`schedule.json`)

| Field | Type | Description |
|-------|------|-------------|
| `task` | string | Display name of the task |
| `start` | string | Start time in 24-hour local format (`"HH:MM"`) |
| `duration_min` | number | Duration of the task window in minutes |

Schedule changes are picked up automatically every 5 minutes (or 5 seconds if `loadSchedule` interval is reduced for testing). The fetch includes a cache-busting query parameter to prevent stale data.

### JavaScript Constants

| Constant | Default | Description |
|----------|---------|-------------|
| `SYNC_INTERVAL_MS` | 60000 | How often to resync server clock |
| `POLL_INTERVAL_MS` | 1000 | How often to recompute state |
| `FORCED_TZ_OFFSET_HOURS` | 8 | Timezone offset (Singapore = UTC+8) |

## File Structure

focusflow/ 
         ├── server.py # Flask server 
         ├── schedule.json # Task schedule config (local time) 
         ├── README.md 
         ├── CHANGELOG.md
         ├── LICENSE
         └── static/ 
            └── index.html # Single-page client (HTML + CSS + JS)

## Design Principles

1. **No user interface** — the display cannot be interacted with, gamed, or negotiated with
2. **System as trigger** — the screen/alarm initiates the task, not a parent
3. **Parent as enforcer** — the system signals, the parent enforces consequences
4. **Timezone independent** — works regardless of device timezone settings
5. **Simple JSON config** — schedule changes require no code changes or restarts
6. **Clean midnight rollover** — state machine naturally transitions DONE → IDLE at midnight without manual reset

## License

Licensed under the **FocusFlow Non-Commercial License (FFNCL)** — see [LICENSE](LICENSE) file for full terms.

In summary:
- ✅ You may use, copy, modify, and distribute this software for personal and non-commercial purposes
- ✅ You must retain this license notice and attribution to the original author
- ❌ Commercial use, resale, or inclusion in commercial products is prohibited without express written permission
- ❌ Trademark rights are reserved
- 📝 Modifications must be clearly marked and documented
- 📄 Contact the author for commercial licensing arrangements