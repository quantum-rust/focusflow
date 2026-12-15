"""
FocusFlow Validation Module
Provides validation functions for schedule payloads and Redis key inputs.
"""
from __future__ import annotations

from typing import Any

import unicodedata

from config import (
    COLOR_DEFICIENCY_TYPES, HEX_COLOR_RE, NAME_MAX_LEN, NAME_PUNCTUATION, NAME_RULE_TEXT,
    SIGHT_TYPES, SOUND_PATH_RE, TIME_RE, VALID_DAYS,
)

def _valid_tz(val) -> bool:
    """Check if a timezone string is valid IANA."""
    if val is None:
        return True
    if not isinstance(val, str):
        return False
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo(val)
        return True
    except Exception:
        return False

# Per-person display settings that POST /api/assignee may change on their
# own, without the rest of the schedule being checked.
PERSON_SETTINGS = ("color", "color_deficiency", "sight", "reward_percent",
                   "sound", "complete_sound")


def validate_person_settings(person_name: str, settings: dict[str, Any],
                             media: set[str] | None = None) -> list[str]:
    """Check a person's display settings. For color_deficiency, sight and
    the sounds, None means "remove the setting" (typical vision / typical
    sight / the tablet's built-in tones). An uploaded sound must be one of
    `media` (default: the sounds in the library now)."""
    errors: list[str] = []
    for key in settings:
        if key not in PERSON_SETTINGS:
            errors.append(
                f"Unknown setting {key!r} (allowed: {', '.join(PERSON_SETTINGS)})"
            )

    if "color" in settings:
        color = settings["color"]
        if not isinstance(color, str) or not HEX_COLOR_RE.match(color):
            errors.append(f"Invalid color for '{person_name}': {color!r}")

    color_deficiency = settings.get("color_deficiency")
    if color_deficiency is not None and color_deficiency not in COLOR_DEFICIENCY_TYPES:
        errors.append(
            f"Invalid color_deficiency for '{person_name}': {color_deficiency!r} "
            f"(use one of {', '.join(COLOR_DEFICIENCY_TYPES)}, or leave it out)"
        )

    reward_percent = settings.get("reward_percent")
    if reward_percent is not None and (
            not isinstance(reward_percent, int) or isinstance(reward_percent, bool)
            or not 1 <= reward_percent <= 100):
        errors.append(
            f"Invalid reward_percent for '{person_name}': {reward_percent!r} "
            f"(a whole number from 1 to 100, or leave it out for the default)"
        )

    sight = settings.get("sight")
    if sight is not None and sight not in SIGHT_TYPES:
        errors.append(
            f"Invalid sight for '{person_name}': {sight!r} "
            f"(use one of {', '.join(SIGHT_TYPES)}, or leave it out)"
        )

    for sound_field in ("sound", "complete_sound"):
        sound_val = settings.get(sound_field)
        if sound_val is None:
            continue
        if not isinstance(sound_val, str) or not SOUND_PATH_RE.match(sound_val):
            errors.append(f"Invalid {sound_field} path for '{person_name}': {sound_val!r}")
            continue
        import sounds   # imports config only; no cycle
        if sounds.is_uploaded_path(sound_val):
            known = media if media is not None else sounds.known_paths()
            if sound_val not in known:
                errors.append(f"The {sound_field.replace('_', ' ')} for '{person_name}' "
                              f"({sound_val}) isn't in the sound library.")
    return errors


# Settings that only make sense for a real person, not for "Everyone".
_PERSON_ONLY = ("color_deficiency", "sight", "reward_percent", "sound", "complete_sound")


def _check_everyone(schedules: dict[str, Any]) -> list[str]:
    """Rules for the virtual "Everyone" assignee."""
    from state import is_everyone   # state imports config only; no cycle
    errors: list[str] = []
    keys = [n for n in schedules if is_everyone(n)]
    if len(keys) > 1:
        errors.append(f"Only one Everyone assignee is allowed (found {', '.join(keys)}).")
    if not keys or not isinstance(schedules.get(keys[0]), dict):
        return errors
    cfg = schedules[keys[0]]
    for k in _PERSON_ONLY:
        if k in cfg:
            errors.append(f"{k} can't be set for {keys[0]}; set it for each assignee.")
    shared = {t.get("task") for t in cfg.get("tasks", []) if isinstance(t, dict)}
    for name, other in schedules.items():
        if is_everyone(name) or not isinstance(other, dict):
            continue
        for t in other.get("tasks", []):
            if isinstance(t, dict) and t.get("task") in shared:
                errors.append(
                    f"Task {t.get('task')!r} is both an {keys[0]} task and one of "
                    f"'{name}'s own tasks; rename one of them.")
    return errors


def validate_schedule(data: Any, media: set[str] | None = None) -> list[str]:
    """Validate a schedule payload before writing to disk. Uploaded sounds
    must be among `media` (default: the sounds in the library now)."""
    errors: list[str] = []

    if not isinstance(data, dict):
        return ["Top-level object must be a JSON object."]

    # Validate top-level timezone
    tz_name = data.get("timezone")
    if not _valid_tz(tz_name):
        errors.append(f"Invalid top-level timezone: {tz_name!r}")

    schedules = data.get("schedules")
    if not isinstance(schedules, dict):
        return ["Missing or invalid 'schedules' key."]

    for person_name, cfg in schedules.items():
        if not isinstance(person_name, str) or not person_name.strip():
            errors.append(f"Invalid person name: {person_name!r}")
            continue
        # Same rule as the task/mute endpoints, so every saved name can be
        # resolved, and names can't carry HTML or script into the pages.
        if not validate_safe_name(person_name):
            errors.append(
                f"Person name {person_name!r} may only contain {NAME_RULE_TEXT}."
            )
            continue

        if not isinstance(cfg, dict):
            errors.append(f"Config for '{person_name}' must be an object.")
            continue

        errors.extend(validate_person_settings(
            person_name, {k: cfg[k] for k in PERSON_SETTINGS if k in cfg}, media))

        beeps = cfg.get("beeps", 1)
        if not isinstance(beeps, int) or beeps < 0 or beeps > 20:
            errors.append(f"Invalid beep count for '{person_name}': {beeps!r}")

        tasks = cfg.get("tasks", [])
        if not isinstance(tasks, list):
            errors.append(f"Tasks for '{person_name}' must be a list.")
            continue

        for idx, task in enumerate(tasks):
            if not isinstance(task, dict):
                errors.append(
                    f"Task #{idx} for '{person_name}' must be an object."
                )
                continue

            task_name = task.get("task")
            if not isinstance(task_name, str) or not task_name.strip():
                errors.append(
                    f"Task #{idx} for '{person_name}' has no 'task' name."
                )
            elif not validate_safe_name(task_name):
                errors.append(
                    f"Task name {task_name!r} for '{person_name}' may only "
                    f"contain {NAME_RULE_TEXT}."
                )

            start = task.get("start")
            if not isinstance(start, str) or not TIME_RE.match(start):
                errors.append(
                    f"Task #{idx} for '{person_name}' has invalid "
                    f"'start': {start!r}"
                )

            duration = task.get("duration_min")
            if not isinstance(duration, int) or duration <= 0:
                errors.append(
                    f"Task #{idx} for '{person_name}' has invalid "
                    f"'duration_min': {duration!r}"
                )

            days = task.get("days")
            if days is not None:
                if not isinstance(days, list) or not days:
                    errors.append(
                        f"Task #{idx} for '{person_name}' has invalid "
                        f"'days' list."
                    )
                elif not all(
                    isinstance(d, str) and d in VALID_DAYS for d in days
                ):
                    errors.append(
                        f"Task #{idx} for '{person_name}' has invalid "
                        f"day abbreviations in 'days'."
                    )

    errors.extend(_check_everyone(schedules))
    return errors

# Unicode categories allowed in names: letters, marks (accents, emoji
# variation selectors), numbers, and symbols such as emoji.
_NAME_CATEGORIES = ("L", "M", "N", "So", "Sk")
# Symbols in those categories that still aren't wanted.
_NAME_REFUSED = set("`^")
_ZWJ = "\u200d"  # joins emoji such as family or profession emoji


def _name_char_ok(ch: str) -> bool:
    if ch in _NAME_REFUSED:
        return False
    if ch == " " or ch == _ZWJ or ch in NAME_PUNCTUATION:
        return True
    return unicodedata.category(ch).startswith(_NAME_CATEGORIES)


def validate_safe_name(name: str | None) -> bool:
    """Check a person or task name: see NAME_RULE_TEXT. The pages show names
    as plain text, so this is a second line of defence against markup; it
    also keeps ':' (the Redis key separator) out of keys."""
    return (
        isinstance(name, str)
        and bool(name.strip())
        and len(name) <= NAME_MAX_LEN
        and all(_name_char_ok(ch) for ch in name)
    )