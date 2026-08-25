"""
FocusFlow Configuration Module

Centralizes all configuration constants, environment variable parsing,
regex patterns, and logging setup for the FocusFlow server.
"""

from __future__ import annotations

import logging
import os
import re
from datetime import timedelta, timezone

# --- ENVIRONMENT VARIABLES ------------------------------------------------

REDIS_HOST: str = os.environ.get("REDIS_HOST", "localhost")
REDIS_PORT: int = int(os.environ.get("REDIS_PORT", "6379"))
SCHEDULE_FILE: str = os.environ.get("SCHEDULE_FILE", "schedule.json")
LOCAL_TZ = timezone(timedelta(hours=8))  # Force UTC+8 on server
COMPLETE_EXPIRY_SECONDS: int = int(
    os.environ.get("COMPLETE_EXPIRY_SECONDS", "10")
)
DONE_SET_EXPIRY_SECONDS: int = int(
    os.environ.get("DONE_SET_EXPIRY_SECONDS", "86400")
)

# --- CONSTANTS ------------------------------------------------------------

VALID_DAYS: tuple[str, ...] = (
    "mon", "tue", "wed", "thu", "fri", "sat", "sun",
)

# --- REGEX PATTERNS -------------------------------------------------------

TIME_RE: re.Pattern[str] = re.compile(r"^\d{2}:\d{2}$")
HEX_COLOR_RE: re.Pattern[str] = re.compile(r"^#[0-9a-fA-F]{6}$")
SAFE_NAME_RE: re.Pattern[str] = re.compile(r"^[A-Za-z0-9 _-]+$")
SOUND_PATH_RE: re.Pattern[str] = re.compile(r"^[A-Za-z0-9_\-/]+\.(mp3|wav|ogg)$")

# --- LOGGING --------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger: logging.Logger = logging.getLogger("focusflow")