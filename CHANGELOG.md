# Changelog

All notable changes to FocusFlow will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Modular backend architecture splitting server.py into config.py, validation.py, state.py, and app.py
- Environment variable configuration for COMPLETE_EXPIRY_SECONDS and DONE_SET_EXPIRY_SECONDS
- Per-person custom audio files for task activation and completion with automatic fallback to synthesized beeps/chimes
- static/sounds/ directory structure for media assets

### Changed
- Reduced default COMPLETE_EXPIRY_SECONDS from 120 to 10 seconds for better support of short-duration tasks
- Reduced DONE_SET_EXPIRY_SECONDS from 48 hours to 24 hours for simpler cleanup
- Moved Redis operations to dedicated functions in state.py
- Improved error messages and logging throughout

### Fixed
- Critical bug where completed tasks would reappear as overtime after the display flag expired
- Day-key calculation errors causing cross-day contamination of done sets
- Audio playback failures not triggering fallback mechanisms
- XSS vulnerabilities in admin and kiosk rendering (using textContent instead of innerHTML)

### Removed
- Monolithic server.py file (replaced by modular components)

## [0.7.0] - 2026-08-25

### Added
- Modular backend architecture with separate modules for configuration, validation, state, and application logic
- Environment variable support for all configurable constants
- Custom audio file support with fallback to synthesized sounds
- Atomic file writing for schedule updates
- Comprehensive validation for sound file paths

### Changed
- Refactored server.py into four focused modules:
  - config.py: Centralized configuration and constants
  - validation.py: Input validation logic
  - state.py: State computation and Redis operations
  - app.py: Flask application and routes
- Updated Dockerfile to copy new module files
- Improved error handling and logging throughout

### Fixed
- Fixed completed tasks reappearing as overtime after flag expiration
- Fixed day-key calculation errors affecting done set isolation
- Fixed audio fallback not triggering on playback failure
- Fixed XSS vulnerabilities in client-side rendering

### Security
- Added strict path validation for sound files to prevent directory traversal
- Sanitized all user inputs in admin interface
- Implemented safe name validation for Redis keys

## [0.6.0] - 2026-08-20

### Added
- Initial implementation of task completion flags with Redis TTL
- Basic admin interface for manual task resolution
- Time synchronization between server and clients
- Color-coded task cards per person

### Changed
- Switched from client-side to server-side state computation
- Implemented Redis-based persistence for task flags

### Fixed
- Fixed race conditions in concurrent task updates
- Fixed timezone inconsistencies in time calculations

## [0.5.0] - 2026-08-15

### Added
- Docker Compose orchestration for Redis and server
- Basic kiosk display with idle clock view
- Upcoming task preview in idle state

### Changed
- Migrated from local file storage to Redis for state management
- Improved polling intervals for better responsiveness

### Fixed
- Fixed memory leaks in long-running sessions
- Fixed incorrect time displays in different timezones

## [0.4.0] - 2026-08-10

### Added
- Initial prototype with basic task scheduling
- Simple HTML/CSS interface
- Local file-based state storage

### Changed
- Simplified data model for easier maintenance

### Fixed
- Fixed basic rendering issues in kiosk mode