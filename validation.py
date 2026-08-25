"""
FocusFlow Validation Module

Provides validation functions for schedule payloads and Redis key inputs.
"""

from __future__ import annotations

from typing import Any

from config import HEX_COLOR_RE, SAFE_NAME_RE, SOUND_PATH_RE, TIME_RE, VALID_DAYS


def validate_schedule(data: Any) -> list[str]:
    """Validate a schedule payload before writing to disk.

    Args:
        data: The decoded JSON object to validate.

    Returns:
        A list of human-readable error strings. An empty list means the
        payload is valid.
    """
    errors: list[str] = []

    if not isinstance(data, dict):
        return ["Top-level object must be a JSON object."]

    schedules = data.get("schedules")
    if not isinstance(schedules, dict):
        return ["Missing or invalid 'schedules' key."]

    for person_name, cfg in schedules.items():
        if not isinstance(person_name, str) or not person_name.strip():
            errors.append(f"Invalid person name: {person_name!r}")
            continue

        if not isinstance(cfg, dict):
            errors.append(f"Config for '{person_name}' must be an object.")
            continue

        color = cfg.get("color", "#6d4aff")
        if not isinstance(color, str) or not HEX_COLOR_RE.match(color):
            errors.append(f"Invalid color for '{person_name}': {color!r}")

        beeps = cfg.get("beeps", 1)
        if not isinstance(beeps, int) or beeps < 0 or beeps > 20:
            errors.append(f"Invalid beep count for '{person_name}': {beeps!r}")

        for sound_field in ("sound", "complete_sound"):
            sound_val = cfg.get(sound_field)
            if sound_val is not None:
                if not isinstance(sound_val, str) or not SOUND_PATH_RE.match(sound_val):
                    errors.append(
                        f"Invalid {sound_field} path for "
                        f"'{person_name}': {sound_val!r}"
                    )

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

    return errors


def validate_safe_name(name: str | None) -> bool:
    """Check that a person or task name is safe for use in Redis keys.

    Args:
        name: The name to validate.

    Returns:
        True if the name matches the allowed character set.
    """
    return bool(name and SAFE_NAME_RE.match(name))