# FocusFlow Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

---

## Sprint 1 — Complete (2026-08-16)

**Sprint Goal:** Deliver a functional, timezone-correct, non-interactive task countdown display prototype running on local workstation.

### Sprint 1 Release: v0.3.0

### Added
- Flask server (`server.py`) serving static HTML, schedule JSON, and server time
- Single-page client (`static/index.html`) with embedded CSS and JavaScript
- Five visual states: IDLE, ACTIVE, MISSED, DONE, PENDING
- Colour-coded backgrounds: amber (pending), green (active), red (missed), dark grey (idle), blue (done)
- Large countdown timer with tabular numerals
- "Next task" display below countdown
- IDLE state with live clock, full date, and today's schedule display
- Dark grey visual state for gaps between tasks (replaces red MISSED for non-active periods)
- Web Audio API tones on state transitions (880Hz pending, 660Hz active, 440Hz missed, ascending done)
- Fullscreen API support (triggered on first user interaction)
- Server time synchronisation with 60-second resync interval
- `FORCED_TZ_OFFSET_HOURS` constant for timezone-independent operation
- `schedule.json` configuration file with task name, start time, and duration
- Non-interactive design — no buttons, inputs, or user controls
- Timezone-aware server endpoint (`/api/time`) with configurable `LOCAL_TZ`
- Schedule auto-reload with cache-busting query parameter
- Cache-control headers on `/api/schedule` endpoint
- `loadSchedule()` and `syncClock()` return promises for proper `await` in `init()`
- FocusFlow Non-Commercial License (FFNCL) v1.0
- Project structure: `server.py`, `schedule.json`, `static/index.html`, `LICENSE`, `README.md`, `CHANGELOG.md`

### Changed
- Restructured `computeState()` to evaluate in priority order: before-first-task → after-last-task → active-task → gap
- Midnight rollover handled cleanly: `timeStrToMs` recalculates for the new day, state machine transitions DONE → IDLE automatically
- Time computation rewritten to use raw epoch milliseconds exclusively
- `timeStrToMs()` subtracts forced TZ offset (local → UTC)
- `getTimeParts()` adds forced TZ offset (UTC epoch → local for display)
- Init function made async to fix race condition with schedule/time load

### Fixed
- State never transitioning from DONE back to IDLE after midnight
- State machine could fall through all loop iterations without setting a state in certain time ranges
- Timezone double-offset bug causing 12-hour display shift
- Race condition where `computeState()` ran before `loadSchedule()` completed
- Browser caching of `schedule.json` preventing live schedule edits

### Sprint 1 Velocity
- Story points completed: [TBD]
- Stories completed: [TBD]
- Bugs resolved: 5
- Spike: Timezone handling approach (resolved)

---

## Sprint 2 — Planned Backlog

**Sprint Goal:** Deploy to production (SBC + LineageOS tablet) and validate in real-world use.

### Sprint 2 Stories (Planned)

#### FF-101: Deploy Flask server to SBC
- Provision SBC with Python 3 + Flask
- Copy project files
- Configure `schedule.json` with Sam's actual routine
- Configure static IP for SBC
- Start server as systemd service
- **Priority:** P0
- **Estimate:** 3 pts

#### FF-102: Configure LineageOS tablet kiosk mode
- Install Fully Kiosk Browser or Bromite with kiosk flags
- Configure auto-launch on boot pointing to SBC URL
- Disable navigation bar, status bar, notification shade
- Keep screen always on
- Optionally disable launcher and settings via ADB
- **Priority:** P0
- **Estimate:** 3 pts

#### FF-103: Hard-mount tablet in high-traffic area
- Identify mounting location (hallway or bathroom entrance)
- Secure tablet with tamper-resistant mount
- Cable power to wall outlet with concealed cable
- **Priority:** P1
- **Estimate:** 2 pts

#### FF-104: Validate audio playback on LineageOS
- Confirm Web Audio API tones play on state transitions
- Verify audio context initialization on first user interaction
- Test audible volume at mounted distance
- **Priority:** P0
- **Estimate:** 1 pt

#### FF-105: Integration test — full day cycle
- Validate IDLE → PENDING → ACTIVE transitions in real time
- Confirm midnight rollover from DONE → IDLE
- Verify schedule auto-reload picks up JSON edits without restart
- **Priority:** P0
- **Estimate:** 2 pts

#### FF-106: LED status beacon (optional)
- Connect RGB LED to SBC GPIO pins
- Write Python script to poll `/api/state` or maintain state via WebSocket
- Green during ACTIVE, grey during IDLE, red on MISSED
- Mount LED visible from gaming area
- **Priority:** P2
- **Estimate:** 5 pts

#### FF-107: Manual missed-flag endpoint
- Add `POST /api/flag-missed` endpoint to `server.py`
- JavaScript polls endpoint and triggers MISSED state
- Parent triggers from phone via simple web form or curl
- **Priority:** P1
- **Estimate:** 3 pts

### Sprint 2 Stretch Goals
- PENDING state activation (pre-task warning window)
- Configurable audio volume via JSON config
- Multiple display endpoints (second tablet in another room)
- WebSocket for real-time state push (replace polling)