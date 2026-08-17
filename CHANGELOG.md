# FocusFlow Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

---

## Sprint 2 — Complete (2026-08-16)

**Sprint Goal:** Multi-person schedules, day-of-week filtering, dynamic layouts, and celebratory completion state.

### Sprint 2 Release: v0.5.0

### Added
- **Header bar** — Fixed top bar displaying live clock (left), date (center), and day of week (right), visible in all states (IDLE, ACTIVE, COMPLETE, DONE)
- **Multi-person schedule support** — `schedule.json` now uses a `schedules` object with per-person configurations (colour, beep count, task list)
- **Day-of-week filtering** — tasks accept a `days` array (`["mon","tue",...]`) to differentiate school days from weekends
- **Dynamic layout engine**:
  - 0 active tasks → IDLE view (clock + next 4 upcoming across all people)
  - 1+ active tasks → horizontal row of equal-height, equal-width task cards
  - Inactive persons → secondary row of smaller muted cards below active row
- **COMPLETE state** — gold background (#FFD700) displayed for 2 minutes when a task window ends, then collapses back to IDLE or next active task
- **Person-specific audio** — beep count from schedule config identifies person aurally (Child_A = 2, Child_B = 3, Family = 5)
- **Per-person colours** — ACTIVE background colour sourced from schedule config
- **Upcoming threshold** — inactive cards show next task info only if within 30 minutes, otherwise show "Free"
- **Next 4 upcoming tasks** in IDLE view, merged chronologically across all people with person tags
- **Depersonalisation-ready rendering** — person names rendered with `toUpperCase().replace(/_/g, ' ')` so "Child_A" displays as "CHILD A" automatically
- `UPCOMING_THRESHOLD_MIN` constant (30 minutes)
- `COMPLETE_DISPLAY_MS` constant (120000ms = 2 minutes)

### Changed
- `schedule.json` format changed from flat array to nested `schedules` object
- `loadSchedule()` now parses `schedules` object instead of flat array
- Audio system now supports variable beep counts with configurable spacing
- `computeState()` now evaluates all persons per tick and renders based on active count
- Render functions split into `renderIdle()`, `renderDone()`, `renderTasks()`
- Layout switched from vertical stacking to horizontal flex rows
- Active task cards use `flex: 1` for equal height and width distribution
- Inactive persons rendered as smaller muted cards in a secondary row instead of thin bars
- IDLE schedule display shows time + person + task in three columns
- Complete display shows checkmark symbol + task name + "COMPLETE"
- Header clock/date/day updates every second regardless of state

### Sprint 2 Stories Completed
- FF-201: Multi-person schedule structure (Child_A, Child_B, Family)
- FF-202: Day-of-week task filtering (school days vs weekends)
- FF-203: Dynamic layout — horizontal equal-height task cards
- FF-204: COMPLETE state with gold celebration display (2-minute duration)
- FF-205: Person-specific audio beeps
- FF-206: IDLE view shows next 4 upcoming tasks across all people
- FF-207: Inactive person cards with upcoming task preview (30-min threshold)
- FF-208: Fixed header bar with persistent clock/date/day display
- FF-209: Depersonalisation-ready name rendering (underscore to space conversion)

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
- Dark grey visual state for gaps between tasks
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

---

## Sprint 3 — Planned Backlog

**Sprint Goal:** Production deployment and real-world validation.

### Sprint 3 Stories (Planned)

#### FF-301: Deploy Flask server to SBC
- Provision SBC with Python 3 + Flask
- Copy project files
- Configure `schedule.json` with actual family routine
- Configure static IP for SBC
- Start server as systemd service
- **Priority:** P0
- **Estimate:** 3 pts

#### FF-302: Configure LineageOS tablet kiosk mode
- Install Fully Kiosk Browser or Bromite with kiosk flags
- Configure auto-launch on boot pointing to SBC URL
- Disable navigation bar, status bar, notification shade
- Keep screen always on
- Optionally disable launcher and settings via ADB
- **Priority:** P0
- **Estimate:** 3 pts

#### FF-303: Hard-mount tablet in high-traffic area
- Identify mounting location (hallway or bathroom entrance)
- Secure tablet with tamper-resistant mount
- Cable power to wall outlet with concealed cable
- **Priority:** P1
- **Estimate:** 2 pts

#### FF-304: Validate audio playback on LineageOS
- Confirm Web Audio API tones play on state transitions
- Verify audio context initialization on first user interaction
- Test audible volume at mounted distance
- **Priority:** P0
- **Estimate:** 1 pt

#### FF-305: Integration test — full day cycle
- Validate IDLE → ACTIVE → COMPLETE → IDLE transitions in real time
- Confirm midnight rollover from DONE → IDLE
- Verify schedule auto-reload picks up JSON edits without restart
- Test multi-person concurrent task display
- **Priority:** P0
- **Estimate:** 2 pts

#### FF-306: LED status beacon (optional)
- Connect RGB LED to SBC GPIO pins
- Write Python script to poll state
- Green during ACTIVE, grey during IDLE, red on MISSED, gold on COMPLETE
- Mount LED visible from gaming area
- **Priority:** P2
- **Estimate:** 5 pts

#### FF-307: Manual missed-flag endpoint
- Add `POST /api/flag-missed` endpoint to `server.py`
- JavaScript polls endpoint and triggers MISSED state
- Parent triggers from phone via simple web form or curl
- **Priority:** P1
- **Estimate:** 3 pts

#### FF-308: Depersonalise schedule and documentation
- Rename "Sam" → "Child_A" and "Alex" → "Child_B" in `schedule.json`
- Update all references in README.md, CHANGELOG.md, and code comments
- Verify per-person colours and beep counts remain correct after rename
- **Priority:** P1
- **Estimate:** 1 pt

### Sprint 3 Stretch Goals
- PENDING state activation (pre-task warning window)
- Configurable audio volume via JSON config
- Multiple display endpoints (second tablet in another room)
- WebSocket for real-time state push (replace polling)
- School holiday calendar support (override day-of-week filtering)