"""
FocusFlow Configuration Module
Centralizes all configuration constants, environment variable parsing,
regex patterns, and logging setup for the FocusFlow server.
"""
from __future__ import annotations

import logging
import os
import re
from datetime import timezone as _utc

# --- ENVIRONMENT VARIABLES ------------------------------------------------
REDIS_HOST: str = os.environ.get("REDIS_HOST", "localhost")
REDIS_PORT: int = int(os.environ.get("REDIS_PORT", "6379"))
DEFAULT_SCHEDULE_FILE: str = os.environ.get("SCHEDULE_FILE", "schedule.json")
# The data folder: everything FocusFlow keeps lives here.
DATA_DIR: str = os.path.dirname(os.path.abspath(DEFAULT_SCHEDULE_FILE))
# Named schedules (School.json, Holiday.json, ...), each a complete schedule
# in the format SCHEDULE_FILE used to hold, and which one the tablet shows.
# A schedule.json from before this is moved in as "Main" on first start.
SCHEDULES_DIR: str = os.environ.get("SCHEDULES_DIR", os.path.join(DATA_DIR, "schedules"))
ACTIVE_SCHEDULE_FILE: str = os.path.join(DATA_DIR, "active-schedule.json")
MIGRATED_SCHEDULE_NAME: str = "Main"
# Uploaded sounds, with sounds.json holding each one's name, volume and trim.
SOUNDS_DIR: str = os.environ.get("SOUNDS_DIR", os.path.join(DATA_DIR, "sounds"))
# Celebration display duration (10 seconds)
COMPLETE_EXPIRY_SECONDS: int = int(os.environ.get("COMPLETE_EXPIRY_SECONDS", "10"))
DONE_SET_EXPIRY_SECONDS: int = int(os.environ.get("DONE_SET_EXPIRY_SECONDS", "86400"))

# HTTPS: a certificate (with any intermediate CA certificates after it) and
# its private key, issued by your CA. When both files exist the server
# serves HTTPS on HTTPS_PORT; otherwise plain HTTP on HTTP_PORT.
TLS_CERT_FILE: str = os.environ.get("TLS_CERT_FILE", "certs/server.crt")
TLS_KEY_FILE: str = os.environ.get("TLS_KEY_FILE", "certs/server.key")
HTTP_PORT: int = int(os.environ.get("HTTP_PORT", "8080"))
HTTPS_PORT: int = int(os.environ.get("HTTPS_PORT", "8443"))

# Progress history (SQLite), next to the schedule unless set.
HISTORY_FILE: str = os.environ.get(
    "HISTORY_FILE",
    os.path.join(os.path.dirname(DEFAULT_SCHEDULE_FILE) or ".", "history.db"),
)
# A day earns a star point when at least this share of its tasks is completed
# (late completions count). The star has seven points: one per day.
REWARD_DAY_THRESHOLD: float = float(os.environ.get("REWARD_DAY_THRESHOLD", "0.8"))
REWARD_POINTS: int = 7

# API key: every /api/ request must send "Authorization: Bearer <key>".
# The dummy key is a placeholder until real tokens are added; the server
# warns at startup while it's in use.
DUMMY_API_KEY: str = "focusflow-dummy-key"
API_KEY: str = os.environ.get("FOCUSFLOW_API_KEY", DUMMY_API_KEY)
# Per-device tokens made with ./focusflow-token (only their hashes). The
# shared key above works alongside them as a parent key, except the dummy
# key, which stops working once any token exists. FOCUSFLOW_API_KEY=off
# turns the shared key off completely.
TOKENS_FILE: str = os.environ.get(
    "TOKENS_FILE",
    os.path.join(os.path.dirname(DEFAULT_SCHEDULE_FILE) or ".", "tokens.json"),
)

# --- CONSTANTS ------------------------------------------------------------
VALID_DAYS: tuple[str, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
# Optional per-person colour vision setting (schedule "color_deficiency").
COLOR_DEFICIENCY_TYPES: tuple[str, ...] = (
    "protanopia", "deuteranopia", "tritanopia", "achromatopsia",
)

# The virtual assignee: tasks given to "Everyone" become tasks for every
# other assignee (each resolved on its own). Matched without regard to case.
EVERYONE: str = "Everyone"

# Optional per-person sight setting (schedule "sight"): "low" for low vision,
# "none" for no sight. Either turns on spoken announcements on the tablet.
SIGHT_TYPES: tuple[str, ...] = ("low", "none")

# Person and task names: letters and numbers in any language, emoji, spaces
# and this punctuation, up to NAME_MAX_LEN characters. Characters that matter
# in HTML, scripts or Redis keys (< > " ` \ : ; = { } [ ] |) are refused.
NAME_MAX_LEN: int = 40
NAME_PUNCTUATION: str = ".,'\u2019&!?()+/#_-"
NAME_RULE_TEXT: str = (
    "letters, numbers, emoji, spaces and . , ' & ! ? ( ) + / # _ - "
    f"(up to {NAME_MAX_LEN} characters)"
)

# --- REGEX PATTERNS -------------------------------------------------------
TIME_RE: re.Pattern[str] = re.compile(r"^\d{2}:\d{2}$")
HEX_COLOR_RE: re.Pattern[str] = re.compile(r"^#[0-9a-fA-F]{6}$")
SOUND_PATH_RE: re.Pattern[str] = re.compile(r"^[A-Za-z0-9_\-/]+\.(mp3|wav|ogg)$")

# --- LOGGING --------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger: logging.Logger = logging.getLogger("focusflow")

# --- TIMEZONE ------------------------------------------------------------
try:
    from tzlocal import get_localzone
    from zoneinfo import ZoneInfo

    _tz_env: str | None = os.environ.get("TZ")
    if _tz_env:
        LOCAL_TZ = ZoneInfo(_tz_env)
    else:
        LOCAL_TZ = get_localzone()

    logger.info("Server timezone: %s", LOCAL_TZ)
except Exception as exc:
    logger.warning("Could not determine local timezone (%s). Falling back to UTC.", exc)
    LOCAL_TZ = _utc.utc

def resolve_schedule_tz(tz_name: str | None):
    """Resolve the schedule-level timezone to a tzinfo.
    
    Order: schedule 'timezone' -> server LOCAL_TZ fallback.
    """
    from zoneinfo import ZoneInfo
    if tz_name:
        try:
            return ZoneInfo(tz_name)
        except Exception as exc:
            logger.warning(
                "Invalid schedule timezone %r (%s); using server zone.",
                tz_name, exc,
            )
    return LOCAL_TZ