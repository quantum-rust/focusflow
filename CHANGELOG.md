# Changelog

All notable changes to FocusFlow will be documented in this file.

## [0.7.0] — 2026-08-24

### Added
- **Decoupled Frontend**: Separated CSS and JavaScript from HTML files into dedicated `static/css/` and `static/js/` directories
- **Server-Side Validation**: Comprehensive validation for `/api/schedule` POST requests (checks colour format, time format, duration, day lists)
- **Atomic File Writes**: Schedule saves now use a temp-file + rename strategy to prevent corruption on crash
- **In-Memory Caching**: `ScheduleCache` class with mtime-based invalidation eliminates per-request disk I/O
- **Environment Variables**: `REDIS_HOST`, `REDIS_PORT`, `FLASK_DEBUG`, and `SCHEDULE_FILE` are now configurable via environment variables
- **Docker Support**: Added `Dockerfile` and `docker-compose.yml` for easy SBC deployment with containerised Redis
- **Connection Recovery**: Kiosk client now detects consecutive fetch failures and displays a "Reconnecting…" overlay
- **Server Time Sync**: Kiosk and Admin pages now sync time with the server every 60s to prevent drift
- **Audio Resume**: Automatic resumption of Web AudioContext if suspended by the browser
- **Development Notes**: Added section to README clarifying AI-assisted workflow vs. human engineering

### Changed
- **Day Key Logic**: Fixed off-by-one error in `get_day_key()` (now correctly maps Monday→`mon`, etc.)
- **JSON Encoding**: Fixed double-encoding bug in `GET /api/schedule` (now returns proper JSON object)
- **Active Task Selection**: Changed tiebreaker to pick the earliest-starting task on overlap (prevents silent drops)
- **Error Handling**: Replaced bare `except: pass` with proper logging and generic error messages
- **Redis Cleanup**: Added TTL to `done:` sets (48h expiry) to prevent unbounded growth
- **Code Standards**: Python code now fully PEP 8/257 compliant with type hints and docstrings. JavaScript uses JSDoc and ES6+ standards

### Fixed
- **XSS Vulnerability**: All dynamic content in kiosk and admin views now uses `textContent` instead of `innerHTML`
- **Double Submit**: Admin buttons are disabled during async operations to prevent duplicate requests
- **Time Drift**: Kiosk countdowns now use server-aligned time instead of local client time
- **Input Sanitization**: Person and task names in API calls are validated against a safe character set

### Removed
- **Inline Scripts/Styles**: No longer embedded in HTML files
- **Hardcoded Hosts**: Redis host is no longer hardcoded to `localhost`

### Security
- **Input Validation**: Prevents injection of malformed data into Redis keys or schedule files
- **Atomic Writes**: Mitigates risk of partial/corrupt schedule files
- **Safe Errors**: Server no longer leaks internal exception traces to clients

### Documentation
- Updated `README.md` with Docker Compose setup, environment variables, and new file structure
- Added `requirements.txt` with pinned versions

---

## [0.6.0] — 2026-08-20

### Added
- **Admin Page** (`static/admin.html`): Mobile-first parent interface for task management
- **Multi-Person Support**: Schedules now support multiple family members with independent task lists
- **Day-of-Week Filtering**: Tasks can be assigned to specific days of the week
- **Audio Cues**: Configurable beep counts per person to identify whose task is active
- **Column Layout**: Dynamic, even-width columns per person with person heading banners
- **Upcoming Task Stack**: Each column shows the next 2 upcoming tasks in descending chronological order
- **Idle Screen Schedule**: Shows next 4 upcoming tasks across all persons on the idle clock display
- **Complete Sound**: Ascending tone played when a task is marked complete
- **Server-Side Time Endpoint** (`/api/time`): Enables clock synchronisation between kiosk and admin devices
- **Schedule Editing API** (`POST /api/schedule`): Allows admin page to add tasks dynamically

### Changed
- **No Auto-Resolution**: Tasks no longer auto-complete after their duration ends. They remain in OVERTIME state until a parent explicitly resolves them.
- **DONE State**: The server now transitions expired COMPLETE flags to DONE status after 2 minutes. DONE tasks are permanently skipped by the kiosk and admin page for the rest of the day.
- **Server-Side Flag Expiry**: The `/api/flags` endpoint automatically converts COMPLETE flags older than 2 minutes to DONE. This replaces client-side timer logic and ensures consistency across kiosk and admin page.
- **Multi-Flag Support**: The server and kiosk now support multiple concurrent task flags per person. Marking Task B as complete no longer overwrites the flag for Task A.
- **Overtime as Active Task**: `computePersonState` now returns overtime tasks as `activeTask` so the kiosk and flag-checking logic can detect parent overrides on past-due tasks.
- **Idle Schedule Layout**: Rebuilt with flexbox row layout optimised for landscape tablet display. Full-width usage, no text wrapping.
- **Timezone Handling**: All time computations rewritten to use raw epoch milliseconds with forced UTC+8 offset. Both kiosk and admin page synchronise with server time via `/api/time`.

### Fixed
- **Multiple Task Flags Overwriting Each Other**: Fixed issue where marking a second task as complete/missed would overwrite the flag for a previously marked task.
- **Stale COMPLETE Cards**: Fixed issue where completed tasks would linger on the kiosk after the 2-minute gold display expired. The server now transitions flags to DONE, and both kiosk and admin page permanently skip DONE tasks.
- **Kiosk Not Responding to Admin Flags**: Fixed issue where the kiosk did not update when tasks were resolved on the admin page. The flag-checking logic now iterates the flags array and matches flags to the active task.
- **Page Refresh Wiping Complete Timers**: Fixed issue where refreshing the kiosk page would wipe the in-memory completeTimers, causing stale COMPLETE flags to persist. Flag expiry is now handled server-side.
- **Overtime Tasks Not Detectable**: Fixed issue where `computePersonState` did not return overtime tasks as `activeTask`, preventing the flag-checking logic from detecting parent overrides on past-due tasks.

---

## [0.5.0] — Sprint 2

### Added
- Multi-person schedules with per-person colours and beep counts
- Day-of-week filtering for tasks
- Dynamic horizontal layout for active tasks
- COMPLETE state (gold card) for parent-confirmed tasks

### Changed
- Removed DONE state entirely — system always reverts to IDLE after COMPLETE display
- Updated schedule format to support per-person configuration

---

## [0.4.0] — Sprint 1

### Added
- Basic IDLE, ACTIVE, DONE, and MISSED states
- Timezone-independent logic using epoch milliseconds
- Flask server serving static kiosk page
- Schedule configuration via `schedule.json`
- Countdown timer display
- Audio beep system for task activation alerts