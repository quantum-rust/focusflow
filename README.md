# FocusFlow

<img src="static/img/logo-mark.svg" width="110" alt="FocusFlow logo: a golden seven-pointed star rising over calm water">

**Version 0.10.0** (see [CHANGELOG.md](CHANGELOG.md))

> **Security:** FocusFlow is not yet production-ready. The API needs a key
> or a [device token](#device-tokens-focusflow-token), which travel over
> plain HTTP unless you set up [HTTPS](#https-with-your-own-ca), and the
> server is Flask's development server. Run it only on a trusted home network. The
> remaining issues will be fixed before the 1.0.0 release; see the
> [known issues](CHANGELOG.md#known-issues-to-be-fixed-before-the-first-production-release-100).

FocusFlow is a kiosk display that shows children their routine tasks, so the
reminders come from the screen instead of from a parent. It is designed for
families managing ADHD and behavioural challenges. Because the screen gives
the reminder, the parent isn't drawn into arguments about it: the display acts
as neutral background structure.

## Architecture

- **Server**: a Python Flask server that keeps its state in Redis. It runs on
  a single-board computer such as a Raspberry Pi.
- **Redis**: a Redis container (Alpine-based) that stores task flags, finished
  tasks and mute settings.
- **Kiosk display**: an HTML/CSS/JS page shown full screen on an Android tablet
  (LineageOS) by the FocusFlow kiosk app in [`android/`](android/).
- **Admin page**: a phone-friendly page where parents confirm tasks, flag
  missed ones, mute sounds and set the household timezone. A second page shows
  the week's schedule, where tasks are added, edited and deleted.
- **Time**: all timing uses epoch milliseconds from the server's clock. Task
  times are worked out in the household timezone, so the result doesn't depend
  on any device's clock or timezone setting.
- **Caching**: the schedule is kept in memory and only reloaded from disk when
  the file changes.

## File Structure

```text
focusflow/
├── app.py                  # Flask app, routes, entry point
├── config.py               # Environment variables, constants, regex, logging, timezone
├── validation.py           # Schedule and input validation
├── history.py              # Progress history (SQLite) and reward stars
├── backup.py               # Backup and restore (.zip)
├── schedules.py            # Named schedules (School, Holiday, ...) and which one is active
├── sounds.py               # Uploaded sounds: storage, volume and trim
├── tokens.py               # Device tokens: create, check, revoke
├── focusflow-token         # Offline tool to make and revoke device tokens
├── site/                   # Project website (Codeberg Pages)
├── scripts/publish-site.sh # Publishes site/ to GitHub Pages
├── state.py                # Schedule cache, time helpers, state computation, Redis ops
├── requirements.txt        # Python dependencies
├── docker-compose.yml      # Redis + server
├── Dockerfile              # Server container
├── CHANGELOG.md
├── static/
│   ├── index.html          # Kiosk display (tablet), styles inline
│   ├── admin.html          # Admin page (phone), styles and script inline
│   ├── schedule.html       # Weekly schedule; add/edit/delete tasks (phone)
│   ├── report.html         # Progress & rewards: each person's star (phone)
│   ├── sounds.html         # Upload, trim and adjust sounds (phone)
│   ├── js/
│   │   ├── kiosk.js        # Kiosk logic (sound, time sync, rendering)
│   │   ├── sounds.js       # Plays a sound with its volume and trim (tablet and phone)
│   │   ├── auth.js         # API key: sends it, asks for it when missing
│   │   ├── star.js         # Draws the seven-pointed reward star
│   │   └── admin.js        # Not currently loaded (admin.html has its own script)
│   ├── css/                # kiosk.css, admin.css (not currently loaded by the pages)
│   └── sounds/             # Media files for activation/completion sounds
├── android/                # Android kiosk app (see android/README.md)
└── .zed/tasks.json         # Zed tasks: build/install the kiosk app, tablet logs
```

Your schedules and sounds are personal and not in the repository. With Docker
they live in `data/` (gitignored; only `data/.gitkeep` is committed):
`data/schedules/<name>.json` for each schedule, `data/active-schedule.json`
for the one the tablet shows, and `data/sounds/` for uploaded sounds. On first
start the server moves an existing `data/schedule.json` to
`data/schedules/Main.json`, or creates an empty `Main` schedule.

## Setup

Docker Compose is the recommended way to run FocusFlow (see
[Deployment](#deployment)). The steps below run the server directly, for
development.

### 1. Prerequisites

- Python 3.10+
- Docker (for the Redis container)
- Python packages: Flask, redis-py, tzlocal, tzdata
  (`pip install -r requirements.txt`)

### 2. Redis

```bash
docker run -d --name focusflow-redis --restart unless-stopped -p 127.0.0.1:6379:6379 redis:7-alpine
```

### 3. Server

```bash
pip install -r requirements.txt
python app.py
```

The server listens on `0.0.0.0:8080`. Set `FLASK_DEBUG=1` to turn on Flask's
debug mode.

| Environment variable | Default | Purpose |
|---|---|---|
| `REDIS_HOST` / `REDIS_PORT` | `localhost` / `6379` | Redis connection |
| `SCHEDULE_FILE` | `schedule.json` (Docker: `/app/data/schedule.json`, i.e. `./data/schedule.json` on the host) | Where the single schedule used to be: its folder is the data folder, and a file still there is moved in as the `Main` schedule |
| `SCHEDULES_DIR` | `<data folder>/schedules` | The named schedules |
| `SOUNDS_DIR` | `<data folder>/sounds` | Uploaded sounds |
| `FOCUSFLOW_UID` / `FOCUSFLOW_GID` | `1000` / `1000` | Docker only, set in `.env`: the user the server runs as, which must own `./data` |
| `TZ` | system zone (UTC in Docker) | Server timezone, used when no household timezone is set |
| `FOCUSFLOW_API_KEY` | `focusflow-dummy-key` | The shared key every `/api/` request can send (see [API key](#api-key)); `off` to accept only device tokens |
| `TOKENS_FILE` | `tokens.json` next to the schedule | Device tokens (hashes) made with `focusflow-token` |
| `COMPLETE_EXPIRY_SECONDS` | `10` | How long the gold COMPLETE card is shown |
| `DONE_SET_EXPIRY_SECONDS` | `86400` | How long the daily done set is kept |
| `HISTORY_FILE` | next to the schedule (Docker: `/app/data/history.db`) | Progress history database |
| `REWARD_DAY_THRESHOLD` | `0.8` | Share of a day's tasks that must be completed to earn a star point |
| `TLS_CERT_FILE` / `TLS_KEY_FILE` | `certs/server.crt` / `certs/server.key` | Certificate and key from your CA; when both exist the server uses HTTPS (see [HTTPS](#https-with-your-own-ca)) |
| `HTTP_PORT` / `HTTPS_PORT` | `8080` / `8443` | Port for plain HTTP, or for HTTPS when there's a certificate |

### 4. Kiosk display (tablet)

Install the FocusFlow kiosk app from [`android/`](android/README.md). It opens
`http://10.1.1.1:8080` full screen, keeps the screen on, plays sounds
without needing a tap, and can be set as the tablet's Home app so it starts on
boot.

Any kiosk browser that can autoplay sound also works: point it at
`http://<server-ip>:8080`.

**Setting up a new tablet:** a tablet without a key shows **Set up this
tablet**, with a QR code and a six-character code such as `K7P-2QX`. On a
parent's phone, scan the QR code with the camera: FocusFlow Admin opens
**Add a tablet** with the code filled in (or open **Add a tablet** from the
admin page and type the code). Check the codes match, name the tablet and
tap **Approve**. The tablet gets its own display-only token and starts
showing the day within a few seconds. See [Tablet set-up from the
tablet](#tablet-set-up-from-the-tablet).

**Removing a tablet:** the admin page's **Tablets** page lists each tablet
with its own key, when and where it was last seen, and a **Remove** button.
A removed tablet stops showing the day at once and shows a new set-up code.

### 5. Admin page (phone)

Install the **FocusFlow Admin** app from [`android/`](android/README.md#focusflow-admin-app-parents-phone)
on the parent's phone, or open `http://<server-ip>:8080/admin` in its
browser. The page refreshes every 5 seconds.

The app also sends notifications while the phone is on the home network:
when a child's task starts, and when its time is up, with **Complete** and
**Missed** buttons to resolve it from the notification.

The **Weekly schedule & tasks** link opens `/admin/schedule`. It shows the
whole week as a table, Sunday first: one row per start time, one column per
day, with each task in its person's colour and today's column highlighted. It
scrolls sideways on a phone.

Tasks are added and edited in a floating editor (a sheet along the bottom on
a phone):

- **Tap an empty part of a day** to add a task on that day at that row's time.
  **+ Add task** adds one at any time.
- **Tap a task** to edit or delete it. A task is one entry in the schedule, so
  changes apply to every day it runs; untick days to drop them.
- **Assignee** is a drop-down of the people in the schedule. Choose
  **+ Add new person…** to type a new name and pick their colour.
- Days are ticked one by one, with All days / Weekdays / Weekends shortcuts.

Below the table, **Assignee Colours** lists each person. Tap their colour to
choose from a palette of 32 distinct colours across the spectrum. Colours
already in use show the person's initial, and ★ marks the free colours that
stand out most from everyone else's. A new colour shows on the tablet within a
second. New people get the best free colour by default. The tablet uses black
or white text, whichever reads better on the colour.

Each person also has a **colour vision** setting for a colour deficiency:

| Setting | What it means |
|---|---|
| Typical colour vision | — |
| Protanopia | No red cones: reds look dark, red and green look alike |
| Deuteranopia | No green cones: red and green look alike |
| Tritanopia | No blue cones: blue and green, yellow and pink look alike |
| Achromatopsia | No colour at all: only light and dark |

When a person has one of these:

- **Their palette is chosen for their vision.** It is drawn from the 32
  colours and lighter versions of them, keeping only colours that look
  different from each other to them (checked with a colour-vision
  simulation). The list is shorter the less they can tell apart: in
  testing, 25 colours for protanopia and 5 shades for achromatopsia.
- **Everyone else's palette adds 16 light tones**, since light against dark
  is the difference a person with a colour deficiency is most likely to see.
- **The palette marks clashes.** Colours that a person with a colour
  deficiency may confuse with someone else's colour are striped, and each
  person's row warns if their current colour is one of them.
- **Show: As … sees it** previews the palette as each person with a colour
  deficiency sees it.
- **On the tablet,** that person's overdue tasks show diagonal stripes and a
  **TIME'S UP** label instead of only a red timer.

The page re-reads the schedule just before each save. If the task was changed
on another phone in the meantime, the save is refused and the table reloads.

## Schedules (School, Holiday, ...)

FocusFlow can keep several schedules, for example **School** and **Holiday**.
Each is complete on its own: its tasks *and* each person's settings (colour,
colour vision, sight, sounds, reward target, timezone). The tablet shows one
of them, the *active* schedule; the progress history and stars are per
person, so they carry on whichever schedule is showing.

- **Switch** with **Showing on the tablet** at the top of the admin page or
  the weekly schedule page. The tablet changes within a second.
- **Edit** any schedule, not just the one showing: choose it under
  **Editing** on the weekly schedule page. Tasks and settings you change go
  to that schedule.
- **New…** starts an empty schedule; **Copy…** copies the one you're
  editing, the quickest way to make Holiday from School. **Rename…** and
  **Delete** work on the one you're editing (the schedule showing on the
  tablet can't be deleted).
- **Download .json** saves the schedule you're editing as a file (in the
  admin app: Downloads/FocusFlow); **Import .json…** adds one from a file as a
  new schedule, after checking it.

Schedule names may use letters, numbers, spaces and `- _ ' ( ) & +`, up to
40 characters; each is stored as `data/schedules/<name>.json`, and you can
edit those files by hand too (the server notices changes within a second).

## Schedule Configuration (schedules/&lt;name&gt;.json)

```json
{
  "timezone": "Australia/Perth",
  "schedules": {
    "Family": {
      "color": "#6d4aff",
      "beeps": 5,
      "sound": "sounds/rooster.mp3",
      "complete_sound": "sounds/tada.mp3",
      "tasks": [
        {
          "task": "WAKE UP",
          "start": "06:30",
          "duration_min": 5,
          "days": ["mon", "tue", "wed", "thu", "fri"]
        }
      ]
    }
  }
}
```

### Fields

| Field | Type | Description |
|-------|------|-------------|
| timezone | string (optional) | Household timezone as an IANA name (e.g. `Australia/Perth`). Task times use this zone. If omitted, the server's timezone is used. Can be set from the admin page. |
| color | string | Hex colour (`#RRGGBB`) for the person's task cards |
| color_deficiency | string (optional) | `protanopia`, `deuteranopia`, `tritanopia` or `achromatopsia` if the person has a colour deficiency. Omit for typical colour vision. |
| sight | string (optional) | `low` (low vision) or `none` (no sight): turns on spoken announcements. Omit for typical sight. |
| reward_percent | integer (optional) | Day target for the reward star: the percentage of a day's tasks (1–100) that earns a point. Omit for the default (80). |
| beeps | integer | Number of beeps played when a task starts, so you can hear whose task it is |
| sound | string (optional) | The sound played when a task starts: `sounds/<file>` for a built-in sound in `static/sounds/`, or `media/<file>` for an uploaded one (see [Audio Cues](#audio-cues)). Without one, the beeps play. |
| complete_sound | string (optional) | The sound played when a task is completed, in the same form. Without one, a rising chime plays. |
| tasks[].task | string | Task name shown on the card |
| tasks[].start | string | Start time, 24-hour `HH:MM` |
| tasks[].duration_min | integer | Duration in minutes (positive) |
| tasks[].days | string[] (optional) | Days the task runs (`mon`…`sun`). Omit for every day. |

> **Note**: `POST /api/schedule` checks every field and rejects an invalid
> schedule with a 400 response and a list of errors.

### Everyone

**Everyone** is a virtual assignee for tasks the whole family does, such as
dinner or tidying up. A task given to Everyone becomes a task for every other
assignee: each child gets their own copy in their column on the tablet, with
their own sound and announcement, and a parent confirms each child's copy
separately (on the admin page they're labelled "(Everyone)"). Each copy
counts toward that child's reward star.

```json
"Everyone": {
  "color": "#1976d2",
  "tasks": [{ "task": "DINNER", "start": "18:00", "duration_min": 30 }]
}
```

Everyone has no column, star or report card of its own. On the weekly
schedule page it's always offered as **Everyone (all assignees)**, and its
only setting is a colour, used for its tasks in the week table. The name is
matched in any capitalisation, and a schedule can have only one. A child's
own task can't have the same name as an Everyone task (the save is refused),
because the two would share the same flag for the day.

## State Machine

### Task States

| State | Colour | Behaviour |
|-------|--------|-----------|
| **IDLE** | — | Clock display. Shows the next 4 upcoming tasks across all people. |
| **ACTIVE** | Person colour | The task is within its time window. A countdown is shown. |
| **OVERTIME** | Person colour (red timer) | The time window has passed. The timer shows 0:00 in red until a parent resolves it. For a person with a colour deficiency, the card is striped and says TIME'S UP instead. |
| **COMPLETE** | Gold (#FFD700) | A parent confirmed it. Shown for `COMPLETE_EXPIRY_SECONDS` (default 10 s), then removed. |
| **MISSED** | Red (#d32f2f, pulsing) | A parent flagged it as missed. Stays until a parent clears it or the day ends. |
| **DONE** | — | Server-only. The task is in the day's done set and won't appear again. Never shown on the display. |

### State Transitions

```text
IDLE     → ACTIVE    (task window starts)
ACTIVE   → OVERTIME  (task window ends, no parent action)
ACTIVE   → COMPLETE  (parent taps "Complete" on the admin page)
ACTIVE   → MISSED    (parent taps "Missed" on the admin page)
COMPLETE → DONE      (task is added to the done set when resolved; the card goes after COMPLETE_EXPIRY_SECONDS)
MISSED   → OVERTIME  (parent taps "Clear Missed"; the task goes back to what its time window says)
DONE     → (skipped for the rest of the day)
```

### No Auto-Resolution Principle

Tasks never complete on their own. When a task's time window ends, it goes to
OVERTIME and stays there until a parent confirms it or flags it as missed.
This keeps the parent responsible for resolving tasks, and stops a child from
just waiting a task out.

## Kiosk Layout

Each person gets a column on the display when:

- they have a task that needs a parent (OVERTIME, MISSED or COMPLETE) or is
  ACTIVE, or
- their next task starts within 90 minutes.

All visible columns are the same width. Each column contains:

1. **Name banner**
2. **Attention card** (`attention_task`): the earliest task needing a parent:
   OVERTIME, MISSED, or just COMPLETE.
3. **Active card** (`active_task`): the task currently in its time window,
   shown below the attention card so an overdue task never hides the live one.
4. **Up to 2 upcoming tasks**, the soonest first.

If no column is visible, the idle clock shows the next 4 tasks across
everyone. If there are none, it shows "Enjoy your free time today!".

If the server can't be reached, the display keeps showing the last state it
received (saved in the tablet's browser storage). After 3 failed requests in a
row, a reconnecting overlay appears.

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| / | GET | Kiosk display page |
| /admin | GET | Admin page |
| /admin/schedule | GET | Weekly schedule page (add, edit and delete tasks) |
| /admin/sounds | GET | Sounds page (upload, trim and adjust sounds) |
| /api/schedule | GET | A schedule (`?name=`; default: the active one), with its name in `X-Schedule-Name`; `&download=1` sends it as a file |
| /api/schedule | POST | Saves a schedule (`?name=`; default: the active one), validated |
| /api/schedules | GET | Every schedule (name, people, tasks) and which one is `active` |
| /api/schedules | POST | Adds a schedule: `{"name"}` empty, `{"name", "copy_from"}` a copy, or `{"name", "data"}` an import |
| /api/schedules/active | POST | Shows another schedule on the tablet: `{"name"}` |
| /api/schedules/rename | POST | `{"name", "new_name"}` |
| /api/schedules/delete | POST | `{"name"}`; not the active one |
| /api/sounds | GET | Built-in and uploaded sounds, with who uses each |
| /api/sounds | POST | Uploads a sound: the file as the request body, `?name=` |
| /api/sounds/&lt;file&gt; | POST | Changes an uploaded sound's `name`, `volume` (0–100), `start` and `end` (seconds; `end` `null` = to the end) |
| /api/sounds/&lt;file&gt;/delete | POST | Deletes an uploaded sound, unless a schedule still uses it (`409`, with who) |
| /media/&lt;file&gt; | GET | An uploaded sound file (no key needed, like the built-in sounds, since the tablet plays it with an audio element) |
| /api/time | GET | Server time (`iso`, `timestamp`, `timezone`) for clock sync |
| /api/state | GET | Current state for every person (including `muted`) |
| /api/task/resolve | POST | Marks a task complete or missed |
| /api/task/clear | POST | Clears a flag (undo complete or clear missed) |
| /api/mute | POST | Mutes or unmutes a person's sounds |
| /api/assignee | POST | Changes one person's `color`, `color_deficiency`, `sight`, `reward_percent`, `sound` or `complete_sound` |
| /admin/report | GET | Progress & rewards page |
| /api/progress | GET | Each person's current star, with a daily summary and earlier stars |
| /api/progress/reward | POST | Gives a reward early: ends the current star, and a new one starts the next day |
| /api/backup | GET | Downloads a backup (.zip) of the schedule, reward history and mute settings |
| /api/restore | POST | Restores a backup (the .zip as the request body); keeps a safety copy first |
| /api/progress/adjust | POST | Adds or removes a shard by hand (`{"person", "delta": 1 or -1, "note"}`), or undoes one (`{"person", "undo": id}`) |

### Assignee settings

```http
POST /api/assignee
{"person": "Billy", "sight": "low"}
```

Changes one person's settings, `color`, `color_deficiency`, `sight`,
`reward_percent`, `sound` and `complete_sound`, and nothing else, in the
schedule named by `"schedule"` (default: the active one); the weekly schedule
page uses it. Send any of them. `null` removes any of them but `color` (back
to the default). Only the settings sent are checked, so a task elsewhere in the
schedule that wouldn't pass a full save can't block the change. An unknown
person returns `404`; any other field returns `400`.

### API key

Every `/api/` request must send the key in an `Authorization` header, or the
server answers `401`:

```http
GET /api/state
Authorization: Bearer focusflow-dummy-key
```

The pages and their scripts load without a key, because they contain no data.
Each browser asks for the key the first time and keeps it in its own storage.
If the key is wrong, or changes, it asks again.

**Choosing a key.** Until `FOCUSFLOW_API_KEY` is set, the server uses the
dummy key `focusflow-dummy-key` and logs a warning at startup. To use your
own, add it to `.env` next to `docker-compose.yml` and restart:

```bash
echo "FOCUSFLOW_API_KEY=$(openssl rand -hex 24)" >> .env
docker compose up -d
```

If the variable is set but empty, the server stops instead of starting
without a key.

**Giving the key to a device**, once:

- Type it into the key prompt that appears on the page, or
- open the page with `#key=<key>` on the end, for example
  `http://10.1.1.1:8080/admin#key=focusflow-dummy-key`. The page
  saves the key and removes it from the address. The part after `#` is never
  sent to the server.

On the tablet, the kiosk app shows the same prompt, and the on-screen
keyboard works in it. The key is kept when the app is updated.

Refused requests are logged at most once a minute per device, so a device
without the key doesn't fill the log.

### Device tokens (`focusflow-token`)

Instead of one shared key, give each device its own token. The
`focusflow-token` tool makes and revokes them **offline**, on the Pi, in the
folder with `docker-compose.yml`, as your normal user (not with `sudo`). It
needs no network and no running server.

```bash
./focusflow-token create "Kitchen tablet" --role tablet --qr
./focusflow-token create "Mum's phone" --role parent
./focusflow-token list
./focusflow-token revoke "Mum's phone"
```

| Role | Can do |
|---|---|
| `tablet` | Show the display only (`GET /api/state`, `GET /api/time`). It can't resolve tasks, change the schedule or settings, or download backups. |
| `parent` | Everything |

- `create` prints the token **once**, with two set-up links:
  - an **app link**, `focusflow://kiosk/setup?token=…` for a tablet token
    or `focusflow://admin/setup?token=…` for a parent token. On a device
    with the FocusFlow app installed it opens that app (kiosk or admin),
    which asks "Set up FocusFlow?", checks the code with the server, and
    then saves it. If the server refuses the code (revoked, made on another
    server, or a server not yet rebuilt with token support) or can't be
    reached, the app says so instead. The server is always the one the app
    was built for; the link carries only the token.
  - a **web link**, `…/#key=<token>`, for a web browser instead.

  `--qr` shows the **app link** as a QR code, if `qrencode` is installed
  (`sudo apt install qrencode`): scan it with the device's camera or a QR
  scanner app. Some camera apps, such as LineageOS's, only **copy** the
  link instead of opening it: then just open the FocusFlow app (on the
  tablet, press Home). It finds a set-up code copied in the last few
  minutes, asks, and clears the clipboard once it's used. The key prompt
  on the pages also accepts a whole pasted set-up link.
  `--url https://10.1.1.1:8443` makes the web link use HTTPS.
- Only a SHA-256 hash of each token is kept, in `data/tokens.json`
  (readable only by you), so a token can't be read back from the Pi.
  Lost one? Revoke it and create a new one.
- The server re-reads the file on every request: new and revoked tokens
  take effect at once, without a restart.
- Tokens look like `fft_<id>_<secret>`; `list` shows the id, never the
  token.
- A tablet token used on an admin page is refused (`403`), and the page asks
  for a parent token.
- Tokens aren't included in backups (a restore could otherwise bring back
  a revoked token); create them again after moving to a new Pi.

### Tablet set-up from the tablet

A tablet can also ask for its own token, so there's nothing to run on the Pi:

1. The tablet page, with no key (or a refused one), calls
   `POST /api/pair/start`, which needs no key. It gets a six-character
   code, a QR code holding `focusflow://admin/pair?code=<code>`, and a
   secret it keeps to itself.
2. A parent opens `/admin/pair?code=<code>` (the FocusFlow Admin app opens
   it from the QR code), checks the code, names the tablet and approves:
   `POST /api/pair/approve {"code", "name"}`, with a parent key. That makes a
   `tablet` token, as `./focusflow-token create … --role tablet` would.
   **Not this one** (`POST /api/pair/deny`) refuses it.
3. The tablet polls `POST /api/pair/status {"code", "poll"}` with its
   secret, receives the token once, saves it and starts.

- Only a parent can approve, and only the tablet holding the secret can
  collect the token: someone who sees or scans the code can't.
- Codes last 15 minutes (the tablet then shows a new one). An approved token
  waits 2 minutes to be collected. At most 10 tablets wait at once, and one
  network address can ask 6 times in 15 minutes.
- The server logs each request and approval, with the approving token's name.
- Approving with the dummy key warns first: the new tablet token retires the
  dummy key, so the phone then needs a parent token.
- **Enter a key instead** on the tablet's set-up screen shows the usual key
  prompt.
- `FOCUSFLOW_PAIRING=off` in `.env` turns this off; tablets then show a
  message saying so, and set-up works only with `./focusflow-token`.
- **Tablets** (`/admin/pair`) lists the tablets with their own token
  (`GET /api/tablets`: name, when added, and when and from which address
  each was last seen, noted at most once a minute) and removes one
  (`POST /api/tablets/<id>/remove`, which revokes its token as
  `./focusflow-token revoke` does). Only tablet tokens are listed and can
  be removed there; parent tokens are managed with `./focusflow-token`.
  A removed tablet shows a new set-up code within a second or two.

**The shared key alongside tokens:** the dummy key stops working as soon as
any token exists. Your own `FOCUSFLOW_API_KEY` keeps working as a parent key
until you set `FOCUSFLOW_API_KEY=off` in `.env` and restart; then only
tokens are accepted.

### Resolve Task

```http
POST /api/task/resolve
{"person": "Billy", "task": "SHOWER", "action": "complete"}
```

`action` is `"complete"` or `"missed"`.

On `"complete"`, the task is added to the day's done set straight away, so it
won't come back after the gold card disappears. The flag's expiry time only
controls how long the gold card is shown.

### Clear Task Flag

```http
POST /api/task/clear
{"person": "Billy", "task": "SHOWER"}
```

This also removes the task from the done set, so it goes back to whatever its
time window says (active or overtime).

### Mute

```http
POST /api/mute
{"person": "Billy", "muted": true}
```

Mute settings are stored in Redis, so a toggle on the phone takes effect on
the tablet within a second.

### Server-Side Validation

- `timezone` (if present) must be a valid IANA timezone name
- `color` must be a `#RRGGBB` hex colour
- `beeps` must be an integer from 0 to 20
- `color_deficiency` (if present) must be `protanopia`, `deuteranopia`, `tritanopia`
  or `achromatopsia`
- `sight` (if present) must be `low` or `none`
- `sound` and `complete_sound` (if present) must be plain relative paths
  ending in `.mp3`, `.wav` or `.ogg`; an uploaded sound (`media/...`) must be
  in the sound library. Neither can be set for Everyone.
- `start` must be 24-hour `HH:MM`
- `duration_min` must be a positive integer
- `days` (if present) must be a non-empty list of valid day abbreviations
- Person and task names (in the schedule, and sent to `/api/task/*` and
  `/api/mute`) may contain letters and numbers in any language, emoji,
  spaces and `. , ' & ! ? ( ) + / # _ -`, up to 40 characters. Characters
  that matter in HTML, scripts or Redis keys (`` < > " ` \ : ; = { } [ ] | ``)
  are refused.

The schedule is written to a temporary file in the same folder and then
renamed into place, so a crash can't leave a half-written file.

## Progress and Rewards

Each person has a **seven-pointed star**, one point for each good day. The
server works out, for each day, what percentage of that day's tasks the
person completed, and awards the point **automatically** when it reaches
their **day target**: 80% unless a parent sets another figure for that
person on the report (`reward_percent` in the schedule; the default can be
changed with `REWARD_DAY_THRESHOLD`). Late completions count; missed and
unresolved tasks don't, and a day with nothing scheduled can't earn a point.
Each good day turns one shard of the star from white to gold. Today counts as
soon as it reaches the target. Changing someone's day target recounts every
day of their current star.

When all seven shards are gold, the star is **complete** and the reward is
earned. It stays full and glowing for the rest of that day, so the child sees
it and the parent knows to give the reward. **A new star starts
automatically the next day**; no one needs to press anything. Shards added
by a parent beyond the seventh carry over to the new star. If you want to
give a reward before the star is full, **Give reward early** on the report
ends the star, and a new one starts the next day.

- **Report** (`/admin/report`, linked from the admin and schedule pages and
  available in the admin app): each person's star, points, when it started,
  the number of stars earned and a list of earlier stars, and a day-by-day
  table of tasks done, the percentage, late and missed tasks, and which days
  earned a point.
- **Parents can step in.** **＋ Add shard** and **− Remove shard** change a
  star by hand, with an optional reason, for example a day the tablet was
  off. Each change is listed with an **Undo**, and counts on the day it was
  made. The **Day target** drop-down sets the percentage for that
  person.
- **Tablet**: the stars appear under the idle clock and next to each name
  above their tasks. For people with spoken announcements, tapping their
  column also says how many points their star has.

History starts when this version is deployed; earlier days weren't recorded.
It's kept in `./data/history.db` next to the schedule, so it survives
rebuilds and Redis restarts. Each day's task list is saved as it was that
day, so changing the schedule later doesn't change past days. Undoing a
complete or missed on the admin page updates the day too.

## Backup

**Download backup** on the admin page saves one `.zip` file with everything
worth keeping:

| File in the backup | What it is |
|---|---|
| `schedules/<name>.json` | Every schedule, including people's settings |
| `sounds/` | The uploaded sounds, and `sounds.json` with their names, volume and trim |
| `history.db` | The reward history: days, completed and missed tasks, shard changes, rewards |
| `settings.json` | Who is muted |
| `manifest.json` | When the backup was made, its format, and the active schedule |

The history is copied consistently even while the server is using it.
Today's task flags aren't included; they only apply to the day they were
made. In the admin app, the backup is saved to **Downloads/FocusFlow** on the
phone.

**Restore from backup…** uploads a backup and replaces the schedules, the
uploaded sounds, the reward history and the mute settings. Before anything is
changed, the backup is checked (it must be a FocusFlow backup, every schedule
must pass validation, the sounds must be sound files and the history must be
readable), and the current data is saved on the Pi
as `data/pre-restore-<date>-<time>.zip`; the last five are kept. If a restore
was a mistake, restore that file. Uploads are limited to 20 MB.

A backup from before named schedules has a single `schedule.json`: restoring
it makes that the only schedule, called `Main`, and leaves the uploaded
sounds as they are.

## Audio Cues

When a task starts, the display plays the person's `sound`, or their number
of `beeps` if there's no sound file. This lets a child tell whose task started
without looking at the screen. When a parent marks a task complete, it plays
`complete_sound`, or a rising chime.

Choose each person's **Start** and **Done** sounds on the weekly schedule
page, with ▶ to hear them. The choices belong to the schedule being edited,
so a person can have different sounds in School and Holiday.

**Your own sounds:** the **Sounds** page (from the admin page) uploads MP3,
WAV or OGG files of up to 3 MB each, from a phone or a computer. For each
one you can:

- rename it;
- set its volume (0–100%);
- trim it: set where it starts and ends, by typing seconds, or by playing
  the whole sound and tapping **Start here** and **End here** at the right
  moments, then **Play clip** to check;
- delete it, once no schedule uses it (the page says who does).

Uploaded sounds are stored in `data/sounds/` and referred to as
`media/<file>`. The built-in sounds are in `static/sounds/`, as
`sounds/<file>`; put more files there to add built-ins. The tablet plays at
most 10 seconds of any sound. If a file is missing or won't play,
synthesised tones are used instead.

Each person's sounds can be muted from the admin page.

### Spoken announcements (low vision and no sight)

Set a person's **Sight** to **Low vision** or **No sight** on the weekly
schedule page (`"sight": "low"` or `"none"` in the schedule). The tablet then
reads that person's tasks aloud, starting with their name because the tablet
is shared:

| When | What it says |
|---|---|
| A task starts (after their start sound) | "Billy, time to brush teeth. 10 minutes." |
| Time runs out | "Billy, time's up for shower. Waiting for a parent." |
| A parent confirms it | "Well done Billy. Shower is complete." |
| A parent marks it missed | "Billy, shower was missed." |

**Tap to repeat:** tapping anywhere in the person's column (marked 🔊) repeats
their current task, the time left and their next task. On the idle clock, a
tap reads the next task for everyone with this setting. Muting a person stops
the announcements, but a tap still works.

In the FocusFlow kiosk app (version 1.1 or later), speech uses Android's
text-to-speech, in the tablet's language and at its media volume. In a browser
it uses the browser's own speech, if it has any.

The Web Audio context is created the first time a sound plays, and is resumed
on every poll if the browser has paused it. Normal browsers may block sound
until someone taps the screen. The FocusFlow kiosk app allows sound without a
tap.

## Timezone Handling

- The server works in epoch milliseconds. Task start and end times are
  calculated for each day in the **household timezone**: `timezone` in
  `schedule.json`, or the server's timezone (`TZ` or the system zone) if it
  isn't set. Daylight-saving changes are handled.
- The kiosk and admin pages ask `/api/time` for the server's time and keep the
  difference from their own clock: `offset = serverTimestamp * 1000 - Date.now()`.
  They use `Date.now() + offset` from then on. The kiosk re-syncs every 60
  seconds.
- So both devices agree on the time even if their own clocks or timezone
  settings are wrong.

## Logo and Colours

The FocusFlow mark is the seven-pointed reward star (one point for each day
of the week) rising over calm water: bright enough to be fun, quiet enough
to settle a busy morning. The concepts and the palette are on the design
canvas the logo was chosen from.

| Colour | Hex | Used for |
|---|---|---|
| Deep Sea | `#0B3D5C` | Text; the admin app's icon background |
| Ocean | `#1F6F9F` | Main colour: buttons, links, headings |
| Sky | `#7EC8E3` | Waves; accents on dark backgrounds |
| Shallows | `#CDEBF6` | Light surfaces |
| Mist | `#F3F9FC` | Page background |
| Star Gold | `#F6C453` | The star, and rewards only |

The type is Nunito where it's installed, with the system's rounded or
standard font otherwise (the pages load no web fonts).

| File | What it is |
|---|---|
| `static/img/logo-mark.svg` | The mark, on a transparent background |
| `static/favicon.svg` | The browser tab icon |
| `android/app/src/main/res/drawable*/ic_launcher*.xml` | Tablet app icon (light sea) |
| `android/admin/src/main/res/drawable/ic_launcher*.xml` | Admin app icon (deep sea, with a check) |
| `android/admin/src/main/res/drawable/ic_notification.xml` | Admin notification icon (the star) |

## Website

The project's website is in [`site/`](site/): a home page and a getting-started
guide, plain HTML and CSS with no scripts, web fonts or tracking. It's
published with GitHub Pages from a separate public repository that holds only
the site, [quantum-rust/focusflow-site](https://github.com/quantum-rust/focusflow-site),
at **https://quantum-rust.github.io/focusflow-site/**. The FocusFlow code
itself stays private.

To publish changes, commit them, then run:

```bash
./scripts/publish-site.sh
```

It copies the committed `site/` folder to that repository's `main` branch and
pushes it over HTTPS with the GitHub CLI's login (`gh auth login`), committing
as the account's GitHub "noreply" address. GitHub Pages updates the site
within a minute or two.

(Codeberg Pages isn't used: its git-pages publishing runs on Codeberg's
Actions runners, which only serve public repositories under a free/libre
licence.)

The screenshots in `site/img/screens/` come from a demo instance with
made-up names.

**App downloads.** The site's download buttons point to the website
repository's [Releases](https://github.com/quantum-rust/focusflow-site/releases).
To publish the Android apps, create a release there (for example tagged
`v0.10.0`) and attach `android/focusflow-kiosk.apk` and
`android/focusflow-admin.apk`, or from the command line:
`gh release create v0.10.0 android/focusflow-kiosk.apk android/focusflow-admin.apk -R quantum-rust/focusflow-site`. The APKs connect to the address they were
built for (`10.1.1.1` unless you change it), which the getting-started
guide tells people.

## Therapeutic Context

FocusFlow is designed to support, not replace, professional therapy. It aligns with:

- **Parent Management Training (PMT)**: Externalises task initiation triggers, breaks coercive cycles
- **Dialectical Behavior Therapy for Adolescents (DBT-A)**: Provides predictable structure supporting emotional regulation

The system's design principle is that the **kiosk is neutral** — it is not a parent, it does not negotiate, and it does not respond to the child. The parent interacts solely through the admin page, removing themselves from direct confrontation.

## Deployment

### Docker Compose (recommended)

[`docker-compose.yml`](docker-compose.yml) runs Redis and the FocusFlow server:

```yaml
services:
  redis:
    image: redis:7-alpine
    container_name: focusflow-redis
    restart: unless-stopped
    # No published port: the server reaches Redis over the compose network.
    # For a shell: docker exec -it focusflow-redis redis-cli
    volumes:
      - redis-data:/data

  focusflow:
    build: .
    container_name: focusflow-server
    # Runs as your Pi user so ./data stays editable without sudo.
    # Set FOCUSFLOW_UID / FOCUSFLOW_GID in .env if yours isn't 1000 (see `id`).
    user: "${FOCUSFLOW_UID:-1000}:${FOCUSFLOW_GID:-1000}"
    restart: unless-stopped
    depends_on:
      - redis
    ports:
      - "8080:8080"   # plain HTTP, when there's no certificate in ./certs
      - "8443:8443"   # HTTPS, when ./certs has server.crt and server.key
    environment:
      - FLASK_DEBUG=0
      - REDIS_HOST=redis
      - REDIS_PORT=6379
      # API key for the pages and any other client. Set FOCUSFLOW_API_KEY in
      # .env; until then the dummy key is used (and the server warns).
      - FOCUSFLOW_API_KEY=${FOCUSFLOW_API_KEY:-focusflow-dummy-key}
    volumes:
      # Your schedules and sounds: ./data on the Pi. Mount the folder,
      # not single files, so saves can replace them atomically.
      - ./data:/app/data
      - ./static:/app/static:ro
      # HTTPS: server.crt and server.key from your CA (see README, HTTPS).
      - ./certs:/app/certs:ro

volumes:
  redis-data:
```

Start it with:

```bash
docker compose up -d
```

- **Your schedules are in `./data/schedules/` on the Pi**, one
  `<name>.json` each, and `./data/active-schedule.json` says which one the
  tablet shows. You can edit them in place: the server notices changes within
  a second, with no restart. Uploaded sounds are in `./data/sounds/`.
- The server runs as your own user rather than root, so you can edit
  `./data` without `sudo`. The default is uid/gid 1000, the first user on
  Raspberry Pi OS. If `id` shows different numbers, set them in a `.env` file
  next to `docker-compose.yml`:

  ```bash
  printf 'FOCUSFLOW_UID=%s\nFOCUSFLOW_GID=%s\n' "$(id -u)" "$(id -g)" > .env
  ```

  The same file holds your API key, `FOCUSFLOW_API_KEY` (see
  [API key](#api-key)).

  If `./data` is missing or owned by someone else, for example because Docker
  created it as root, the server stops with a message saying so. Fix it with
  `sudo chown -R "$(id -u):$(id -g)" data`.
- The *folder* is mounted, not the file. That lets saves write a temporary
  file and rename it into place, which can't be done on a single mounted
  file.
- `static/` is mounted read-only, so changes to the pages or sounds take
  effect without a rebuild.
- To use a specific server timezone, add `TZ=Australia/Perth` (or your zone)
  to `environment`. Otherwise the container uses UTC, and only the household
  timezone from the admin page applies.
- Redis has no password and isn't published on the network: only the server
  can reach it, over the compose network. Use
  `docker exec -it focusflow-redis redis-cli` to inspect it. (For the
  bare-metal setup above, Redis is published on `127.0.0.1` only.)

**Upgrading:**

- **From 0.8.0 or earlier**, where `./schedule.json` was mounted directly:
  move it into the folder.

  ```bash
  mv schedule.json data/
  ```
- **From 0.9.0**, where the schedule was on the `focusflow-data` volume:
  either put your own file in `data/`, or copy the schedule out of the old
  volume *before* updating. After updating, delete the old volume. Its name
  starts with your folder name; `docker volume ls` shows it.

  ```bash
  docker compose cp focusflow:/app/data/schedule.json data/schedule.json
  docker volume rm focusflow_focusflow-data
  ```
- **To named schedules (after 0.10.0):** nothing to do. On first start the
  server moves `data/schedule.json` to `data/schedules/Main.json` and shows
  it; rename it on the weekly schedule page if you like. Back up first if you
  might go back to an older version, which only reads `data/schedule.json`.
- **To 0.10.0 from any earlier version:** every device now needs the API
  key. Each one asks for it once; see [API key](#api-key). Restart the kiosk
  app so it loads the new page scripts, and install kiosk app 1.1 for spoken
  announcements.

### HTTPS with your own CA

FocusFlow can serve HTTPS with a certificate from your own certificate
authority (CA), so the API key and data aren't sent in plain text.

**1. A certificate for the Pi.** Have your CA issue a server certificate
whose Subject Alternative Names include the address the devices use,
**`IP:10.1.1.1`** (add a `DNS:` name too if you use one), with extended key
usage `serverAuth`. Put it on the Pi next to `docker-compose.yml`:

```bash
mkdir -p certs
cp server.crt server.key certs/
chmod 600 certs/server.key
```

`server.crt` should hold the certificate followed by any intermediate CA
certificates, so clients get the whole chain. The key must be readable by
the server's user (`FOCUSFLOW_UID`, your Pi user by default). Create the
`certs` folder yourself before the first `docker compose up`, or Docker
creates it owned by root.

**2. Restart.** With both files present the server serves HTTPS on port
**8443** and no longer answers plain HTTP on 8080; without them it stays on
HTTP. If only one of the two is there, or the key doesn't match, it stops
with a message saying so.

```bash
docker compose up -d
docker compose logs focusflow | grep Serving
```

**3. The Android apps.** Build both apps with your CA certificate (the
public certificate only, never its key). If your CA issues certificates from
an intermediate, put the root and the intermediate in one file:

```bash
CA_CERT=/path/to/ca.crt ./android/build.sh
```

The certificate is copied to `android/ca/ca.crt`, which isn't committed, and
used for later builds. With it, both apps connect to
`https://10.1.1.1:8443`, trust your CA (as well as the usual public ones),
and refuse plain HTTP. Reinstall both apps.

**4. Browsers.** For the admin pages in a phone or computer browser, install
your CA certificate on that device as a trusted CA, then open
`https://10.1.1.1:8443/admin`.

The API key is stored per address, so each device asks for it once more
after the switch to HTTPS.

### Systemd Service (Bare Metal)

To run the server directly on the board, with only Redis in Docker:

```ini
[Unit]
Description=FocusFlow Server
After=network.target docker.service
Requires=docker.service

[Service]
Type=simple
WorkingDirectory=/opt/focusflow
ExecStartPre=/usr/bin/docker start focusflow-redis
ExecStart=/usr/bin/python3 app.py
Restart=always
RestartSec=5
Environment=FLASK_DEBUG=0
Environment=REDIS_HOST=localhost
Environment=REDIS_PORT=6379
Environment=COMPLETE_EXPIRY_SECONDS=10
Environment=DONE_SET_EXPIRY_SECONDS=86400

[Install]
WantedBy=multi-user.target
```

`ExecStartPre` makes sure the Redis container is running before the server
starts, and `Requires=`/`After=docker.service` make it start after Docker.

### Kiosk Configuration (LineageOS)

Use the FocusFlow kiosk app. [android/README.md](android/README.md) covers
building it, installing it with adb, setting it as the Home app so it starts
on boot, and app pinning.

## Limitations

- Task flags, done sets and mute settings are stored in Redis. After a Redis
  restart, only what was in Redis's last periodic snapshot (on the
  `redis-data` volume) comes back.
- Without HTTPS, keys and tokens are sent in plain text, so anyone on the
  network who can watch traffic can read them. Set up
  [HTTPS](#https-with-your-own-ca), give each device its own
  [token](#device-tokens-focusflow-token), and use FocusFlow only on a
  trusted home network.
- There's no midnight rollover job. Old done sets expire after 24 hours.
- The admin page needs network access to the server.
- The pages poll for updates; there are no WebSockets.
- If two people save the schedule at once, the last save wins.

## Development Notes

This project was developed by Denis O'Toole, an IT engineering and architecture professional. The core architecture, business logic, state machine design, testing, and implementation were authored entirely by hand.

AI assistance (Lumo by Proton) was used in the following capacities:

- **Web presentation layout and CSS structuring** — because engineers aren't always UX designers
- **Debugging assistance** — tracing edge cases in the state computation and client polling loops
- **PEP 8 / PEP 257 conformance** — Python docstrings, type hints, and style enforcement
- **JavaScript coding standards** — JSDoc annotations, ES6+ refactoring, and decoupling from HTML

No AI was involved in architectural decisions, therapeutic model design, requirements definition, or acceptance testing. The AI served as a code-quality and formatting tool, not a co-designer.

## License

This project is licensed under the **FocusFlow Non-Commercial License (FFNCL) v1.0**.

You are free to use, modify, and distribute FocusFlow for **personal, educational, and non-commercial purposes** only. 

**Restrictions:**
- **No Commercial Use:** You may not sell, license, or incorporate this software into any commercial product or service.
- **No Derivative Distribution:** While you may modify the code for your own private use, you may not distribute modified versions without explicit written permission.
- **Attribution Required:** All copies must retain the original copyright and license notice.

For full legal terms, including warranty disclaimers and trademark reservations, see the [`LICENSE`](LICENSE) file in the root of this repository.

**Commercial Licensing:**  
If you wish to use FocusFlow for commercial purposes or distribute derivative works, please contact the author for a separate commercial license agreement.
