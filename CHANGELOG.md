# Changelog

All notable changes to FocusFlow are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the project uses [Semantic Versioning](https://semver.org/) (pre-1.0: minor
versions may contain breaking changes).

## [Unreleased]

### Added

- **Set up a tablet from the tablet.** A tablet without a key shows a QR code
  and a six-character code. Scan it with a parent's phone: FocusFlow Admin opens
  the new **Add a tablet** page, where a parent names it and approves. The
  tablet then gets its own display-only token, with nothing to run on the Pi.
  New endpoints: `POST /api/pair/start` and `/api/pair/status` (no key, for
  the tablet), `GET /api/pair/<code>`, `POST /api/pair/approve` and
  `/api/pair/deny` (parent). `FOCUSFLOW_PAIRING=off` turns it off.
- FocusFlow Admin 1.1 opens a tablet's `focusflow://admin/pair` QR code.
- **Remove tablets from the admin app.** The new **Tablets** page lists each
  tablet with its own key, with when and where it was last seen, and removes
  one: it stops showing the day at once and shows a new set-up code.
  `GET /api/tablets` and `POST /api/tablets/<id>/remove` (parent).
- **Schedules you can switch between,** such as School and Holiday. Each is
  complete on its own (tasks and every person's settings), stored as
  `data/schedules/<name>.json`. **Showing on the tablet** on the admin and
  weekly schedule pages picks the one the tablet shows; the schedule page can
  edit any of them, and has New, Copy, Rename, Delete, Download .json and
  Import .json. On first start the server moves `data/schedule.json` in as
  the `Main` schedule.
- **Your own sounds.** A new Sounds page uploads MP3, WAV or OGG files (up to
  3 MB), and sets each one's name, volume and trim (start and end, typed or
  marked while listening). The weekly schedule page chooses each person's
  start and done sounds from the built-in and uploaded ones, with a play
  button. A sound in use can't be deleted. New endpoints: `/api/schedules`,
  `/api/sounds` and `/media/<file>`; `/api/assignee` also takes `sound`,
  `complete_sound` and `schedule`.
- **Project website** in `site/`, published with GitHub Pages from the public
  repository quantum-rust/focusflow-site at
  https://quantum-rust.github.io/focusflow-site/: what FocusFlow
  does and why, how the tablet, phone and reward stars work, the features,
  screenshots from a demo instance, and a step-by-step getting-started
  guide. `scripts/publish-site.sh` publishes it; app downloads are on that
  repository's Releases.
- **Device tokens and the offline `focusflow-token` tool.** On the Pi,
  `./focusflow-token create "Kitchen tablet" --role tablet` makes a token
  for one device and prints it once, with a set-up link (and a QR code with
  `--qr` if `qrencode` is installed); `list` and `revoke` manage them. Only
  SHA-256 hashes are kept, in `data/tokens.json`; the server re-reads it on
  every request, so new and revoked tokens work at once. A `tablet` token can
  only show the display (`GET /api/state`, `GET /api/time`; anything else is
  `403`); a `parent` token can do everything. The dummy key stops working
  once any token exists, and `FOCUSFLOW_API_KEY=off` turns the shared key
  off. Tokens aren't included in backups.
  - **QR codes set up the app, not a browser.** `--qr` encodes a
    `focusflow://kiosk/setup` or `focusflow://admin/setup` link that opens
    the matching FocusFlow app, which asks, checks the code with the server
    and then saves it, or says why it can't (code refused, server
    unreachable). A web link is still printed for setting up a browser.
  - **Cameras that only copy the code** (LineageOS's camera): open the
    FocusFlow app and it finds a set-up code copied in the last five
    minutes, asks, and clears the clipboard after using it. The key prompt
    also accepts a whole pasted set-up link.
- **Logo and colours.** The FocusFlow mark, a golden seven-pointed star
  rising over calm water, with a sea-and-sky palette. New launcher icons for
  both Android apps (the tablet's on a light sea, the admin app's on deep sea
  with a check; adaptive, with a themed-icon layer), a star icon for admin
  notifications, a browser tab icon, and the logo in the header of the admin,
  schedule and progress pages, which now use the new colours. See the
  README's "Logo and Colours".
- **Everyone**, a virtual assignee. A task given to Everyone becomes a task
  for every other assignee: each child gets their own copy on the tablet,
  admin page and phone notifications, confirmed separately, and counting
  toward their own star. Everyone has no column, star or report card, and
  only a colour as a setting (other settings are refused). The weekly
  schedule page always offers it as "Everyone (all assignees)". A child's own
  task can't share a name with an Everyone task.
- **Backup and restore** on the admin page. **Download backup** saves one
  `.zip` with the schedule, the reward history and mute settings
  (`GET /api/backup`); in the admin app it goes to Downloads/FocusFlow.
  **Restore from backup…** checks the file, saves the current data as
  `data/pre-restore-<time>.zip` (the last five are kept), then replaces it
  (`POST /api/restore`).
- **HTTPS with your own CA.** With `certs/server.crt` and `certs/server.key`
  from your CA on the Pi, the server serves HTTPS on port 8443
  (`TLS_CERT_FILE`, `TLS_KEY_FILE`, `HTTPS_PORT`); without them it stays on
  plain HTTP. Building the Android apps with `CA_CERT=/path/to/ca.crt` makes
  both trust that CA, connect to `https://172.30.1.1:8443` and refuse plain
  HTTP.
- **Progress and rewards.** Each person has a seven-pointed star; every day
  they complete at least 80% of their tasks (`REWARD_DAY_THRESHOLD`; late
  completions count) turns one shard gold. Seven points complete the star and
  earn the reward: it stays full for the rest of that day, and a new star
  starts automatically the next day. A new report page (`/admin/report`) shows
  each star with a day-by-day summary, earlier stars, and a **Give reward
  early** button; the tablet shows the stars under the idle clock and next to
  each name, and tap-to-hear reads out the points. History is kept in SQLite at
  `./data/history.db` (`HISTORY_FILE`) and starts when this version is
  deployed. New endpoints: `GET /api/progress`, `POST /api/progress/reward`;
  `/api/state` includes each person's `stars`.
  - The point for a day is awarded automatically when the day's percentage
    reaches the person's **day target**: 80% by default, or a percentage a
    parent sets for that person on the report (`reward_percent`).
  - Parents can **add or remove shards** by hand, with an optional reason;
    each change is listed with an Undo (`POST /api/progress/adjust`).
- `POST /api/assignee`: change one person's `color`, `color_deficiency` or
  `sight` without re-sending the schedule.
- **FocusFlow Admin app** for a parent's phone (`android/admin`, built with
  the kiosk app as `focusflow-admin.apk`). It shows the admin and weekly
  schedule pages, and while the phone can reach the Pi it notifies when a
  task starts and when its time is up. Time's-up notifications have
  **Complete** and **Missed** buttons that resolve the task directly. The
  app gets the API key from the page once it's entered there.

### Security
- Requests larger than 20 MB are refused (`413`). This was one of the known
  issues for 1.0.0.

### Fixed
- **Everyone tasks missing from the tablet's "next" cards.** The Pi picked
  each child's next tasks in the order they were stored, not by start time.
  Everyone's tasks are stored after a child's own, so a child's later tasks
  could push an earlier Everyone task out of the upcoming cards. Tasks are now
  sorted by start time first.
- **Setting up the app from a QR code could end at an empty key prompt.**
  The app handed the key over by changing only the page address's `#`
  part, which an older cached copy of the page script ignored. The app now
  checks the code with the server first and then loads the page afresh,
  and the server tells browsers and the apps to check for newer page files
  every time (`Cache-Control: no-cache`), so updates reach them straight
  away.
- **The colour palette ignored taps.** It was drawn underneath its own
  backdrop, so tapping a colour tapped the backdrop instead, which closed the
  palette without changing anything. This affected people's colours and the
  new-person colour in the task editor.
- **Changing a person's colour, sight or colour vision could fail because of
  their tasks.** The schedule page saved these settings by sending the whole
  schedule, so every task was checked too, and any task that failed a check
  (its name, time, duration or days) blocked the change. They now go through
  a new `POST /api/assignee`, which changes only those settings and checks
  only them. Tasks are left exactly as they are.

### Changed
- **The apps' default server address is now `10.1.1.1`** (was `172.30.1.1`):
  `http://10.1.1.1:8080`, or `https://10.1.1.1:8443` with your CA. Give the
  Pi that address, or build the apps with your own (`android/gradle.properties`).
  `focusflow-token`'s QR codes use it too unless `--url` is given.
- **Backups hold every schedule and the uploaded sounds** (format 2).
  Backups from before still restore, as a single `Main` schedule.
- `/api/schedule` takes `?name=` (default: the active schedule).
- **Person and task names may use more characters**: letters and numbers in
  any language, emoji, spaces and `. , ' & ! ? ( ) + / # _ -`, up to 40
  characters. Before, only A–Z, 0–9, space, `_` and `-` were allowed. Characters
  that matter in HTML, scripts or Redis keys (`<`, `>`, `"`, `` ` ``, `\`,
  `:`, `;`, `=`, braces, brackets and `|`) are still refused; the pages show
  names as plain text, so this rule is a second line of defence.
- Both Android apps now connect to the Pi by address (`http://172.30.1.1:8080`)
  instead of `pihole.local.lan`, so they work without local DNS. Reinstall
  the kiosk app on the tablet to pick this up.

## [0.10.0] — 2026-12-04 (Weekly schedule, accessibility and API key)

This release adds a weekly schedule page, per-person settings for colour
deficiency and sight (with spoken announcements), and an API key on every
`/api/` request. It also fixes several task-state and sound bugs. **Breaking
for 0.9.0 installs:** the schedule moves to `./data/schedule.json`, and every
device must be given the API key; see [Upgrading](#upgrading).
It is still a pre-production release: the remaining known issues in
[0.9.0](#known-issues-to-be-fixed-before-the-first-production-release-100)
are unchanged, except that the API is no longer open.

### Security
- **The API now needs a key.** Every `/api/` request must send
  `Authorization: Bearer <key>`, or it is refused with `401`. The key is set
  with `FOCUSFLOW_API_KEY`; until then a dummy key (`focusflow-dummy-key`)
  is used and the server warns at startup. The pages ask for the key once
  per device and keep it in that browser, or take it from a `#key=` link.
  This is a first step: there is one shared key, and it is sent over plain
  HTTP.

### Added
- **Weekly schedule page** (`/admin/schedule`), linked from the admin page. It
  shows the whole week as a table starting on Sunday: one row per start time,
  one column per day, tasks in each person's colour, and today highlighted.
- **Add, edit and delete tasks from the week table** in a floating editor.
  Tapping an empty part of a day adds a task there; tapping a task edits or
  deletes it. The assignee is chosen from a drop-down of current people, with
  an option to add a new person and their colour. Tasks could only be added
  before, and only from a form.
- **Assignee colours** can be changed from the weekly schedule page, from a
  palette of 32 distinct colours across the spectrum. ★ marks the free
  colours that stand out most from everyone else's. Before, a colour could
  only be changed by editing `schedule.json`.
- **Colour deficiency for each person**: an optional `color_deficiency`
  setting (`protanopia`, `deuteranopia`, `tritanopia` or `achromatopsia`),
  set on the weekly schedule page and returned in `/api/state`. For that
  person:
  - their palette keeps only colours, including lighter tones, that look
    different from each other to them;
  - everyone's palette marks colours they may confuse with someone else's,
    and can preview the palette as they see it;
  - the tablet shows their overdue tasks with stripes and a TIME'S UP label
    instead of only a red timer.
- The tablet now uses black or white text, whichever reads better on the
  person's colour.
- **Spoken announcements for people with low vision or no sight**: an optional
  `sight` setting (`low` or `none`), set on the weekly schedule page and
  returned in `/api/state`. The tablet reads that person's tasks aloud when
  they start, run out of time, are completed or are marked missed. Tapping
  their column repeats their current and next task. Muting a person stops the
  announcements.
- **Kiosk app 1.1**: text-to-speech for the tablet page, through a
  `FocusFlowKiosk` JavaScript bridge. Reinstall the app to use spoken
  announcements.

### Changed
- **Add Task moved from the admin page to the weekly schedule page.** Days are
  now picked one by one (with All days / Weekdays / Weekends shortcuts)
  instead of only those three choices, and save errors show in the editor
  instead of in a pop-up.
- **The schedule is now a plain file on the Pi: `./data/schedule.json`**
  (breaking for 0.9.0 installs). The `./data` folder is mounted in place of
  the `focusflow-data` volume, so a schedule kept on the Pi can be dropped in
  or edited directly, and admin-page saves land in the same file. The server
  container now runs as the host user (`FOCUSFLOW_UID`/`FOCUSFLOW_GID`,
  default 1000) instead of `nobody`, so `./data` stays editable without
  `sudo`.
- If the schedule file can't be created, the server now stops with a message
  naming the folder and user. If the folder isn't writable, it warns that
  saves will fail.

### Fixed
- **Overdue tasks on the tablet couldn't be resolved from the admin page.**
  The admin page listed only the active and upcoming tasks. It skipped the
  task in the tablet's top slot (overtime, missed or complete), so a task
  showing "Waiting for parent" had no buttons. It also labelled the active
  task OVERTIME whenever another task was overdue. The admin page now lists
  the top-slot task with the right buttons, and shows the active task as
  ACTIVE.
- **Missed flags carried over to later days.** They had no date and never
  expired, so a task marked missed showed as MISSED on every later day, even
  before its start time. Flags are now kept per day, and a missed flag
  expires after 24 hours.
- The admin page's mute checkboxes were stretched to full width, away from
  their labels.
- **Start and completion sounds were skipped when another task needed a
  parent.** Sounds played only when a person's overall state changed, so a
  new task starting while an older one was overdue or missed got no start
  sound, and a second COMPLETE card got no chime. Sounds now play for each
  task.
- **The COMPLETE card and completion sound never appeared.** A completed task
  was skipped as soon as it was added to the day's done set. It now shows as
  COMPLETE for `COMPLETE_EXPIRY_SECONDS`, then disappears.

### Upgrading
After updating, each device (tablet, phones) asks for the API key once.
Enter `focusflow-dummy-key`, or set your own key first (see the README's
"API key" section). Restart the kiosk app on the tablet so it loads the new
page scripts. Install kiosk app 1.1 for spoken announcements.

From 0.9.0, copy the schedule out of the old volume before updating, or put
your own file in `data/`:
`docker compose cp focusflow:/app/data/schedule.json data/schedule.json`,
then delete the `focusflow-data` volume. A `COPY schedule.json` line added
to the Dockerfile is not needed and should be removed.
Existing complete/missed flags use the old key format and are ignored after
the update; set any still-needed Missed flags again.

## [0.9.0] — 2026-12-03 (Security fixes)

This release fixes security problems found in a code review. **Upgrade
recommended.** It is still a pre-production release: the remaining known
issues listed under [Security](#security) will be fixed before the first
production release (1.0.0).

### Added
- **Android kiosk app** (`android/`): a full-screen WebView app for the tablet
  that opens the display page, plays sounds without a tap, keeps the screen on,
  retries while the server is unreachable, and can be set as the Home app so it
  starts on boot. It is built in Docker (`android/build.sh`) and versioned
  separately (app `1.0`).
- **Zed tasks** (`.zed/tasks.json`) to build the app, install it over adb, view
  the tablet's logs and restart it.
- **Household timezone**: an optional top-level `timezone` (IANA name) in
  `schedule.json`, set from a new picker on the admin page. If it's unset or
  invalid, the server's timezone is used.
- `POST /api/mute` endpoint, and a `muted` flag for each person in `/api/state`.

### Changed
- Task start times are now worked out for each day in the household timezone,
  so they stay correct across daylight-saving changes.
- **Docker** (breaking for existing installs):
  - The server image is now `python:3.12-alpine` and runs as `nobody` (65534).
  - The schedule is now stored at `/app/data/schedule.json` on the
    `focusflow-data` volume (`SCHEDULE_FILE`), instead of a bind-mounted
    `./schedule.json`.
  - `static/` is mounted read-only.
  - The obsolete compose `version` key is removed.
- `schedule.json` is no longer in the repository (it is personal and
  gitignored).

### Fixed
- **Mute toggle had no effect.** It was saved in the admin phone's browser
  storage but read from the tablet's, so the setting never reached the tablet.
  It is now stored on the server, in Redis.
- **Named timezones fell back to UTC in the alpine image**, which has no
  timezone data. Added the `tzdata` package.
- **Schedule saves failed in Docker.** The non-root user could not write the
  temporary file, and a single bind-mounted file can't be atomically replaced.
- The admin page's add-task form said "Saved!" even when the server
  rejected the schedule. It now shows the server's error.

### Security
- **Redis was open to the whole network.** Port 6379 was published with no
  password and `protected-mode` off, so any device on the LAN could read,
  change or wipe task flags, done sets and mute settings. Redis is no longer
  published: only the server can reach it, over the compose network. The
  bare-metal setup now publishes it on `127.0.0.1` only.
- **Names could inject script into the admin page.** A schedule save accepted
  any person or task name, and the admin page inserted names into its HTML
  and inline `onclick` handlers. A crafted name such as
  `<img src=x onerror=...>` or `x');...//` ran code in the parent's browser.
  Names are now limited to letters, digits, spaces, underscores and hyphens
  when the schedule is saved, the same rule the task and mute endpoints
  already used. The admin page now builds its list with plain text instead
  of HTML.

#### Known issues, to be fixed before the first production release (1.0.0)
FocusFlow should only be run on a trusted home network until these are
fixed:
- **No authentication.** Any device on the network, including a child's, can
  open `/admin` or call the API to resolve tasks, clear flags, mute sounds or
  rewrite the schedule.
- **Flask settings.** The server uses Flask's built-in development server.
  `FLASK_DEBUG=1` turns on the interactive debugger on `0.0.0.0`, which can
  run code on the Pi, so never set it outside development. There is no limit
  on request size (`MAX_CONTENT_LENGTH`).
- **Sound paths** may start with `//`, which lets a schedule make the tablet
  fetch audio from another host on the LAN.
- **Kiosk app** follows any link or redirect and allows plain HTTP to any
  host. Both should be limited to the FocusFlow server.
- **Versions aren't pinned:** Python packages, base images, and the Android
  SDK and Gradle downloads (no checksum checks).

### Upgrading
Copy your existing schedule into the new volume once:
`docker compose cp schedule.json focusflow:/app/data/schedule.json`.
Mute settings must be set again from the admin page. Person or task names
containing other characters (such as an apostrophe) still display, but must
be renamed before the schedule can be saved again.

## [0.8.0] — 2026-10-06

### Changed
- **Two-slot display (breaking)**: `/api/state` now returns two task slots for
  each person instead of a queue:
  - `attention_task`: the earliest task that needs a parent: overtime, missed,
    or just completed. It shows in the top slot.
  - `active_task`: the task currently in its time window. It shows in the
    bottom slot, so an overdue task never hides the live one.

  The parent must resolve the attention task; it never clears itself.
- **Timezone**: the server now detects its timezone (system zone, or the `TZ`
  environment variable) instead of the hard-coded UTC+8. The tablet shows times
  in its own format, but all timing decisions use the server's clock.
- **Module split**: server code moved into `config.py`, `validation.py`,
  `state.py` and `app.py`. A circular import between `config.py` and `state.py`
  is fixed, and the schedule file constant is now `DEFAULT_SCHEDULE_FILE`
  everywhere.
- **Static files** are served from the site root (`/js/kiosk.js`,
  `/sounds/...`).
- **History**: the earlier patch history was consolidated into this release.

### Added
- **Offline fallback**: the tablet keeps the last known state in browser
  storage and keeps showing it if the network drops.
- **Per-person mute toggle** on the admin page. It was stored in browser
  storage, which turned out not to work; fixed in Unreleased.
- **Friendlier empty state**: the idle screen shows "Enjoy your free time
  today!" when nothing is active or upcoming.
- **Stricter checks**: schedule saves are fully validated before writing.
- **Safer saves**: the schedule is written to a temporary file and then
  renamed into place (`os.replace`), so a crash can't corrupt it.

### Fixed
- A missing parenthesis in `playAscendingTone()` stopped the whole tablet
  script from loading.
- `DEFAULT_SCHEDULE_FILE` / `SCHEDULE_FILE` naming mismatch between modules.
- The mute check now uses the person's name instead of parsing sound paths.
- The idle screen no longer throws errors with an empty schedule.
- Redis keys now expire correctly: completion flags after
  `COMPLETE_EXPIRY_SECONDS` (default 10 s), and each day's done set after 24 h.

## [0.7.0] — 2026-08-25

### Added
- Support for several people, each with their own colour and beep count.
- Tasks can be limited to certain days of the week.
- Active tasks are laid out side by side, resizing to fit.
- COMPLETE state (gold card) for tasks the parent has confirmed.
- Docker support and custom media sounds.

### Changed
- DONE is no longer a state shown on the display. After the COMPLETE card
  expires, the display returns to IDLE. Finished tasks are tracked in a
  per-day done set on the server.
- New schedule format with settings for each person.

### Fixed
- Flags for different tasks overwrote each other.
- COMPLETE cards stayed on screen after they expired.

## [0.6.0] — 2026-08-20

### Added
- Admin page (`static/admin.html`).
- Support for several people.
- Sound cues.
- Upcoming schedule on the idle screen.

### Changed
- Tasks are never resolved automatically: they stay OVERTIME until a parent
  resolves them.

## [0.5.0] — 2026-08-16

### Added
- IDLE, ACTIVE, DONE and MISSED states.
- All timing uses epoch milliseconds, so it doesn't depend on any device's
  timezone setting.
- Flask server serving the display page.

[Unreleased]: https://codeberg.org/denisotoole/focusflow/compare/v0.10.0...devel
[0.10.0]: https://codeberg.org/denisotoole/focusflow/compare/v0.9.0...v0.10.0
[0.9.0]: https://codeberg.org/denisotoole/focusflow/compare/v0.8.0...v0.9.0
[0.8.0]: https://codeberg.org/denisotoole/focusflow/compare/v0.7.0...v0.8.0
[0.7.0]: https://codeberg.org/denisotoole/focusflow/compare/v0.6.0...v0.7.0
[0.6.0]: https://codeberg.org/denisotoole/focusflow/compare/v0.5.0...v0.6.0
[0.5.0]: https://codeberg.org/denisotoole/focusflow/src/tag/v0.5.0
