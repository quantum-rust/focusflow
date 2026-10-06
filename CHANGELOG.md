# Changelog

All notable changes to FocusFlow will be documented in this file.

## [0.8.0] — 2026-10-06 (Stable Release)

### 🔄 Major Architectural Changes

#### Rebase & Consolidation
- **Project Rebase**: The codebase has been rebased from a fragmented development history into a single, coherent release. Previous incremental patches (timezone fixes, import corrections, syntax repairs) have been merged into a unified source tree.
- **Dependency Cleanup**: Resolved circular import issues (`config.py` vs `state.py`) and standardized constant naming (`DEFAULT_SCHEDULE_FILE`).
- **Static Path Normalization**: Unified Flask `static_url_path` configuration to ensure consistent asset delivery (`/js/kiosk.js`, `/static/...`).

#### Dual-Slot Rendering Model (Breaking Change)
- **New State Structure**: The `/api/state` endpoint now returns two distinct task slots per person:
  - `attention_task`: The highest-priority stuck task (OVERTIME, MISSED, or pending COMPLETE).
  - `active_task`: The currently active task within its time window.
- **Visual Overhaul**: The kiosk no longer uses a FIFO queue. Instead:
  - **Top Slot**: Displays the `attention_task` (e.g., "SHOWER - Waiting for parent" in red) to enforce accountability.
  - **Bottom Slot**: Displays the `active_task` (e.g., "DINNER - 5 min remaining") so live tasks are never masked by overdue ones.
- **Behavioral Impact**: Overdue tasks no longer block the display of subsequent active tasks. The parent must resolve the `attention_task` manually; the system does not auto-clear it.

### ✨ New Features

- **Offline Fallback**: Kiosk now caches the last known state in `localStorage`. If the network drops, the display persists with the last valid data instead of showing a blank screen.
- **Per-Person Sound Muting**: Added a toggle in the Admin panel to mute activation/completion sounds for specific individuals (stored in `localStorage`).
- **Gentle Empty State**: When no tasks are active and none are upcoming, the idle screen displays "Enjoy your free time today!" instead of a blank schedule.
- **Dynamic Timezone Support**: Server now detects the system timezone (or `TZ` env var) automatically, removing the hardcoded UTC+8 offset. Kiosk renders time in the device's local format while calculating logic in server epoch time.

### 🐛 Bug Fixes

- **Syntax Errors**: Fixed missing closing parenthesis in `playAscendingTone()` that caused the entire kiosk script to fail parsing.
- **Import Mismatches**: Corrected `DEFAULT_SCHEDULE_FILE` vs `SCHEDULE_FILE` naming conflicts between `config.py` and `state.py`.
- **Audio Logic**: Fixed mute detection to use the `person` name directly rather than parsing sound paths, ensuring the mute toggle actually works.
- **Render Loop**: Fixed `renderIdle` logic to correctly handle empty schedules without throwing undefined errors.

### 🛠️ Technical Improvements

- **Modularization**: Split server logic into `config.py`, `validation.py`, `state.py`, and `app.py` for better testability.
- **Validation**: Enhanced `validation.py` to strictly check schedule payloads before writing to disk.
- **Atomic Writes**: Schedule saves now use `os.replace` (write-to-temp then rename) to prevent corruption on crash.
- **Redis Persistence**: Tasks flags and `done` sets now expire correctly (2 mins for `COMPLETE`, 24h for `DONE` sets).

---

## [0.7.0] — 2026-09-28 (Development Pre-Rebase)

### Added
- Basic multi-person support with per-person colors and beep counts.
- Day-of-week filtering for tasks.
- Dynamic horizontal layout for active tasks.
- COMPLETE state (gold card) for parent-confirmed tasks.

### Changed
- Removed DONE state entirely — system always reverts to IDLE after COMPLETE display.
- Updated schedule format to support per-person configuration.

### Fixed
- Multiple task flags overwriting each other.
- Stale COMPLETE cards lingering after expiry.

---

## [0.6.0] — 2026-08-20

### Added
- Admin Page (`static/admin.html`)
- Multi-Person Support
- Audio Cues
- Idle Screen Schedule

### Changed
- No Auto-Resolution: Tasks remain in OVERTIME until parent resolves.

---

## [0.5.0] — 2026-08-15

### Added
- Basic IDLE, ACTIVE, DONE, and MISSED states.
- Timezone-independent logic using epoch milliseconds.
- Flask server serving static kiosk page.