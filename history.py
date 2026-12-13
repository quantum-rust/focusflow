"""
FocusFlow History Module
Keeps what each person was scheduled to do each day, what was completed or
missed, and when rewards were given, so progress toward a reward can be
shown. Stored in SQLite next to the schedule (./data/history.db in Docker),
so it survives rebuilds and Redis restarts.

Progress works like a seven-pointed star: each day a person completes their
day target of that day's tasks earns one point (one shard of the star).
REWARD_POINTS points fill the star and earn the reward; the next star then
starts automatically the following day.
"""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import threading
import time
from datetime import date, timedelta
from typing import Any

from config import HISTORY_FILE, REWARD_DAY_THRESHOLD, REWARD_POINTS, logger

_SCHEMA = """
CREATE TABLE IF NOT EXISTS scheduled (
    day    TEXT NOT NULL,          -- household date, YYYY-MM-DD
    person TEXT NOT NULL,
    tasks  TEXT NOT NULL,          -- JSON list of that day's task names
    PRIMARY KEY (day, person)
);
CREATE TABLE IF NOT EXISTS outcomes (
    day     TEXT NOT NULL,
    person  TEXT NOT NULL,
    task    TEXT NOT NULL,
    status  TEXT NOT NULL,         -- 'complete' or 'missed'
    on_time INTEGER NOT NULL,      -- 1 if completed before its time was up
    at_ms   INTEGER NOT NULL,
    PRIMARY KEY (day, person, task)
);
CREATE TABLE IF NOT EXISTS adjustments (
    id     INTEGER PRIMARY KEY,
    person TEXT NOT NULL,
    day    TEXT NOT NULL,          -- household date it was made
    delta  INTEGER NOT NULL,       -- +1 adds a shard, -1 removes one
    note   TEXT NOT NULL DEFAULT '',
    at_ms  INTEGER NOT NULL        -- counts toward the star running at this time
);
CREATE TABLE IF NOT EXISTS rewards (
    id     INTEGER PRIMARY KEY,
    person TEXT NOT NULL,
    day    TEXT NOT NULL,          -- the star restarts the day after this
    at_ms  INTEGER NOT NULL
);
"""

_lock = threading.Lock()
_conn: sqlite3.Connection | None = None

# Last snapshot written per (day, person), so the once-a-second state polls
# only touch the database when a day's task list actually changes.
_snapshots: dict[tuple[str, str], tuple[str, ...]] = {}

# Progress is read on every state poll; cache it briefly, and drop the cache
# whenever something is written.
_PROGRESS_TTL_S = 10.0
_progress_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def _db() -> sqlite3.Connection:
    """The shared connection; call with _lock held."""
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(HISTORY_FILE, check_same_thread=False)
        _conn.executescript(_SCHEMA)
        _conn.commit()
        logger.info("History database: %s", HISTORY_FILE)
    return _conn


def _changed() -> None:
    _progress_cache.clear()


def snapshot_bytes() -> bytes:
    """A consistent copy of the whole database, safe while it's in use."""
    with _lock:
        db = _db()
        fd, tmp = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            dst = sqlite3.connect(tmp)
            db.backup(dst)
            dst.close()
            with open(tmp, "rb") as fh:
                return fh.read()
        finally:
            os.remove(tmp)


def check_database(path: str) -> None:
    """Raise ValueError unless `path` is a usable FocusFlow history database.
    Missing tables are added (older backups)."""
    try:
        con = sqlite3.connect(path)
        try:
            if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("the reward history in the backup is damaged")
            con.executescript(_SCHEMA)
            con.commit()
        finally:
            con.close()
    except sqlite3.DatabaseError as exc:
        raise ValueError(f"the reward history in the backup isn't readable ({exc})") from None


def replace_database(path: str) -> None:
    """Swap in a restored database (already checked with check_database)."""
    global _conn
    with _lock:
        if _conn is not None:
            _conn.close()
            _conn = None
        os.replace(path, HISTORY_FILE)
        _snapshots.clear()
        _changed()


def record_scheduled(day: str, person: str, tasks: list[str]) -> None:
    """Remember the tasks a person has on a day (the latest list wins)."""
    names = tuple(tasks)
    if _snapshots.get((day, person)) == names:
        return
    with _lock:
        db = _db()
        db.execute(
            "INSERT INTO scheduled (day, person, tasks) VALUES (?, ?, ?) "
            "ON CONFLICT (day, person) DO UPDATE SET tasks = excluded.tasks",
            (day, person, json.dumps(list(names))),
        )
        db.commit()
        _snapshots[(day, person)] = names
        _changed()


def record_outcome(day: str, person: str, task: str, status: str,
                   on_time: bool, at_ms: int) -> None:
    with _lock:
        db = _db()
        db.execute(
            "INSERT INTO outcomes (day, person, task, status, on_time, at_ms) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (day, person, task) DO UPDATE "
            "SET status = excluded.status, on_time = excluded.on_time, "
            "at_ms = excluded.at_ms",
            (day, person, task, status, 1 if on_time else 0, at_ms),
        )
        db.commit()
        _changed()


def clear_outcome(day: str, person: str, task: str) -> None:
    """Undo a complete or missed (the parent cleared the flag)."""
    with _lock:
        db = _db()
        db.execute("DELETE FROM outcomes WHERE day = ? AND person = ? AND task = ?",
                   (day, person, task))
        db.commit()
        _changed()


def record_reward(person: str, day: str) -> None:
    """A parent ended the star early (gave the reward before it was full):
    the next star starts the following day."""
    with _lock:
        db = _db()
        db.execute("INSERT INTO rewards (person, day, at_ms) VALUES (?, ?, ?)",
                   (person, day, int(time.time() * 1000)))
        db.commit()
        _changed()


def add_adjustment(person: str, day: str, delta: int, note: str) -> int:
    """A parent added (+1) or removed (-1) a shard by hand. Returns its id."""
    with _lock:
        db = _db()
        cur = db.execute(
            "INSERT INTO adjustments (person, day, delta, note, at_ms) "
            "VALUES (?, ?, ?, ?, ?)",
            (person, day, delta, note, int(time.time() * 1000)),
        )
        db.commit()
        _changed()
        return int(cur.lastrowid)


def undo_adjustment(person: str, adjustment_id: int) -> bool:
    """Remove one of the person's adjustments. False if there was none."""
    with _lock:
        db = _db()
        cur = db.execute("DELETE FROM adjustments WHERE id = ? AND person = ?",
                         (adjustment_id, person))
        db.commit()
        _changed()
        return cur.rowcount > 0


def _next_day(day: str) -> str:
    return (date.fromisoformat(day) + timedelta(days=1)).isoformat()


def progress(person: str, today: str,
             threshold: float = REWARD_DAY_THRESHOLD) -> dict[str, Any]:
    """The person's current star, with a summary of each of its days.

    Days are walked in order. Each day adds its automatic point (when its
    share of completed tasks reaches `threshold`, the person's
    reward_percent / 100) and any shards a parent added or removed that day.
    When a star reaches REWARD_POINTS it is complete: it shows full for the
    rest of that day and the next star starts the following day, with any
    extra shards carried over. A parent can also end a star early (a row in
    `rewards`); the next one then starts the following day, and shards added
    after that on the same day go to the new star.
    """
    cached = _progress_cache.get(person)
    if (cached and cached[0] > time.monotonic() and cached[1]["today"] == today
            and cached[1]["threshold"] == threshold):
        return cached[1]

    with _lock:
        db = _db()
        scheduled = db.execute(
            "SELECT day, tasks FROM scheduled WHERE person = ? AND day <= ? "
            "ORDER BY day", (person, today)).fetchall()
        outcomes: dict[str, dict[str, tuple[str, int]]] = {}
        for day, task, status, on_time in db.execute(
                "SELECT day, task, status, on_time FROM outcomes WHERE person = ? "
                "AND day <= ?", (person, today)):
            outcomes.setdefault(day, {})[task] = (status, on_time)
        adjustments = db.execute(
            "SELECT id, day, delta, note, at_ms FROM adjustments WHERE person = ? "
            "AND day <= ? ORDER BY at_ms", (person, today)).fetchall()
        resets = db.execute(
            "SELECT day, at_ms FROM rewards WHERE person = ? AND day <= ? "
            "ORDER BY at_ms", (person, today)).fetchall()

    # Each day's automatic result.
    day_info: dict[str, dict[str, Any]] = {}
    for day, tasks_json in scheduled:
        tasks = json.loads(tasks_json)
        if not tasks:
            continue
        done = outcomes.get(day, {})
        completed = [t for t in tasks if done.get(t, ("",))[0] == "complete"]
        late = [t for t in completed if not done[t][1]]
        missed = [t for t in tasks if done.get(t, ("",))[0] == "missed"]
        share = len(completed) / len(tasks)
        day_info[day] = {
            "day": day,
            "scheduled": len(tasks),
            "completed": len(completed),
            "late": len(late),
            "missed": len(missed),
            "percent": round(share * 100),
            "point": share >= threshold - 1e-9,
        }
    adj_by_day: dict[str, list[dict[str, Any]]] = {}
    for i, day, delta, note, at_ms in adjustments:
        adj_by_day.setdefault(day, []).append(
            {"id": i, "day": day, "delta": delta, "note": note, "at_ms": at_ms})
    reset_at: dict[str, int] = {}
    for day, at_ms in resets:
        reset_at[day] = at_ms            # the last one that day wins

    dates = sorted(set(day_info) | set(adj_by_day) | set(reset_at))
    stars: list[dict[str, Any]] = []     # finished stars, oldest first
    star = {"start": dates[0] if dates else today, "days": [], "adjustments": [],
            "running": 0}
    shown_complete: dict[str, Any] | None = None

    def add(adj: dict[str, Any]) -> None:
        star["adjustments"].append(adj)
        star["running"] = max(0, star["running"] + adj["delta"])

    def finish(day: str, how: str) -> None:
        nonlocal star, shown_complete
        done = {"start": star["start"], "end": day, "how": how,
                "days": star["days"], "adjustments": star["adjustments"]}
        stars.append(done)
        carry = star["running"] - REWARD_POINTS if how == "earned" else 0
        if how == "earned" and day == today:
            shown_complete = done
        star = {"start": _next_day(day), "days": [], "adjustments": [],
                "running": max(0, carry)}

    for day in dates:
        cut = reset_at.get(day)
        info = day_info.get(day)
        if info:
            star["days"].append(info)
            star["running"] += 1 if info["point"] else 0
        later = []
        for adj in adj_by_day.get(day, []):
            if cut is not None and adj["at_ms"] > cut:
                later.append(adj)
            else:
                add(adj)
        if star["running"] >= REWARD_POINTS:
            finish(day, "earned")
        if cut is not None and (not stars or stars[-1]["end"] != day):
            finish(day, "early")
        for adj in later:
            add(adj)
        if star["running"] >= REWARD_POINTS:
            finish(day, "earned")

    def public(adjs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [{k: a[k] for k in ("id", "day", "delta", "note")} for a in adjs]

    if shown_complete:
        # Full star for the rest of the day it was completed.
        current = shown_complete
        points = REWARD_POINTS
        complete = True
    else:
        current = star
        points = star["running"]
        complete = False
    auto_points = sum(1 for d in current["days"] if d["point"])
    finished = [s for s in stars if s is not shown_complete]

    result = {
        "today": today,
        "points": points,
        "auto_points": auto_points,
        "adjustments": public(current["adjustments"]),
        "target": REWARD_POINTS,
        "reward_ready": complete,
        "next_star": _next_day(today) if complete else None,
        "since": current["start"],
        "last_reward": stars[-1]["end"] if stars else None,
        "stars_earned": sum(1 for s in stars if s["how"] == "earned"),
        "history": [{"start": s["start"], "end": s["end"], "how": s["how"]}
                    for s in reversed(finished)][:10],
        "threshold": threshold,
        "threshold_percent": round(threshold * 100),
        "days": current["days"],
    }
    _progress_cache[person] = (time.monotonic() + _PROGRESS_TTL_S, result)
    return result
