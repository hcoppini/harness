"""Service for weekly anchors, day overrides, weekly quotas, and study session logs."""

import sqlite3
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from uuid import uuid4

from app.db import get_connection

DAY_MODE_CAPACITIES: Dict[str, Optional[int]] = {
    "normal": None,
    "outing": 30,
    "party_late": 20,
    "compromised": 25,
    "exam_crunch": 135,
    "rest": 0,
}

DEFAULT_WEEKDAY_BASE_CAPACITY: Dict[int, int] = {
    0: 30,   # Monday: light recovery day
    1: 90,   # Tuesday: 15:00-16:30 dedicated window
    2: 60,   # Wednesday: 15:15-16:15 dedicated window
    3: 90,   # Thursday: 15:00-16:30 dedicated window
    4: 45,   # Friday: max 1 light productive block
    5: 105,  # Saturday: fresh morning closeout
    6: 45,   # Sunday: flexible catch-up buffer
}

WEEKDAY_WINDOW_HINTS: Dict[int, str] = {
    0: "Light recovery day (30m)",
    1: "Afternoon 15:00-16:30 dedicated window (90m)",
    2: "15:15-16:15 dedicated window (60m)",
    3: "15:00-16:30 dedicated window (90m)",
    4: "Real Friday: max 1 light productive thing (45m)",
    5: "Fresh morning closeout (105m)",
    6: "Flexible catch-up buffer (45m)",
}

DEFAULT_WEEKLY_ANCHORS: List[Dict[str, Any]] = [
    {"id": "anc_mon_school", "weekday": 0, "start_time": "08:50", "end_time": "14:15", "title": "Liceum", "category": "school", "is_fixed": 1, "notes": ""},
    {"id": "anc_mon_math", "weekday": 0, "start_time": "15:00", "end_time": "16:00", "title": "Online Matura Math Class #1", "category": "class", "is_fixed": 1, "notes": ""},
    {"id": "anc_mon_boxing", "weekday": 0, "start_time": "17:20", "end_time": "20:30", "title": "Boxing", "category": "training", "is_fixed": 1, "notes": ""},
    {"id": "anc_tue_school", "weekday": 1, "start_time": "08:00", "end_time": "14:15", "title": "Liceum", "category": "school", "is_fixed": 1, "notes": ""},
    {"id": "anc_tue_math", "weekday": 1, "start_time": "19:00", "end_time": "20:00", "title": "Online Math Class #2", "category": "class", "is_fixed": 1, "notes": ""},
    {"id": "anc_tue_gym", "weekday": 1, "start_time": "20:10", "end_time": "21:20", "title": "Gym Day 1", "category": "training", "is_fixed": 1, "notes": ""},
    {"id": "anc_wed_school", "weekday": 2, "start_time": "08:00", "end_time": "15:05", "title": "Liceum", "category": "school", "is_fixed": 1, "notes": ""},
    {"id": "anc_wed_boxing", "weekday": 2, "start_time": "17:20", "end_time": "20:30", "title": "Boxing", "category": "training", "is_fixed": 1, "notes": ""},
    {"id": "anc_thu_school", "weekday": 3, "start_time": "08:00", "end_time": "14:15", "title": "Liceum", "category": "school", "is_fixed": 1, "notes": ""},
    {"id": "anc_thu_gym", "weekday": 3, "start_time": "17:45", "end_time": "18:45", "title": "Gym Day 2", "category": "training", "is_fixed": 1, "notes": ""},
    {
        "id": "anc_fri_school",
        "weekday": 4,
        "start_time": "08:00",
        "end_time": "14:15",
        "title": "Liceum",
        "category": "school",
        "is_fixed": 1,
        "notes": "",
    },
    {
        "id": "anc_fri_rest",
        "weekday": 4,
        "start_time": "17:00",
        "end_time": "23:30",
        "title": "Rest, Movie & Late Sleep",
        "category": "rest",
        "is_fixed": 1,
        "notes": "Max 1 light productive thing — e.g. Coding Club or light review. No double-stacking.",
    },
    {"id": "anc_sat_run", "weekday": 5, "start_time": "09:30", "end_time": "10:15", "title": "Optional 5k Run", "category": "training", "is_fixed": 1, "notes": ""},
    {"id": "anc_sun_prep", "weekday": 6, "start_time": "18:00", "end_time": "18:30", "title": "Weekly Prep & Bag Pack", "category": "routine", "is_fixed": 1, "notes": ""},
]

DEFAULT_WEEKLY_QUOTAS: List[Dict[str, Any]] = [
    {
        "key": "math_homework",
        "label": "Online Math Homework (Mon & Wed classes)",
        "unit": "exercises",
        "target_amount": 40,
        "priority": 1,
    },
    {
        "key": "coding_club",
        "label": "JetBrains Coding Club",
        "unit": "min",
        "target_amount": 60,
        "priority": 2,
    },
    {
        "key": "catchup_debt",
        "label": "School Catch-Up Debt Units",
        "unit": "units",
        "target_amount": 2,
        "priority": 3,
    },
    {
        "key": "german_vocab",
        "label": "German A2->B2 Practice",
        "unit": "min",
        "target_amount": 60,
        "priority": 4,
    },
]


def ensure_week_tables(conn: sqlite3.Connection) -> None:
    """Ensures Harness vNext week-planning tables exist."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS weekly_anchors (
            id TEXT PRIMARY KEY,
            weekday INTEGER NOT NULL,
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL,
            title TEXT NOT NULL,
            category TEXT NOT NULL,
            is_fixed INTEGER DEFAULT 1,
            notes TEXT DEFAULT ''
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS day_overrides (
            date TEXT PRIMARY KEY,
            day_mode TEXT NOT NULL DEFAULT 'normal',
            available_minutes INTEGER,
            blocked_from TEXT,
            blocked_until TEXT,
            focus_exam_id INTEGER,
            note TEXT DEFAULT '',
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS weekly_quotas (
            id TEXT PRIMARY KEY,
            week_start TEXT NOT NULL,
            key TEXT NOT NULL,
            label TEXT NOT NULL,
            unit TEXT NOT NULL,
            target_amount INTEGER NOT NULL,
            completed_amount INTEGER DEFAULT 0,
            priority INTEGER DEFAULT 2,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS study_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL,
            category TEXT NOT NULL,
            subject TEXT DEFAULT '',
            title TEXT NOT NULL,
            minutes INTEGER NOT NULL,
            exam_id INTEGER,
            deficit_id TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """
    )
    conn.commit()


def get_week_start(date_iso: str) -> str:
    """Returns the Monday ISO date (YYYY-MM-DD) for the week containing date_iso."""
    clean = str(date_iso or "").strip()[:10]
    dt = datetime.strptime(clean, "%Y-%m-%d").date()
    monday = dt - timedelta(days=dt.weekday())
    return monday.strftime("%Y-%m-%d")


def _anchor_row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "weekday": int(row["weekday"]),
        "start_time": row["start_time"],
        "end_time": row["end_time"],
        "title": row["title"],
        "category": row["category"],
        "is_fixed": bool(row["is_fixed"]),
        "notes": row["notes"] or "",
    }


def _override_row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "date": row["date"],
        "day_mode": row["day_mode"] or "normal",
        "available_minutes": row["available_minutes"],
        "blocked_from": row["blocked_from"],
        "blocked_until": row["blocked_until"],
        "focus_exam_id": row["focus_exam_id"],
        "note": row["note"] or "",
        "updated_at": row["updated_at"],
    }


def _quota_row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
    target = int(row["target_amount"] or 0)
    completed = int(row["completed_amount"] or 0)
    remaining = max(0, target - completed)
    pct = round(min(100.0, (completed / target) * 100.0), 1) if target > 0 else 100.0
    return {
        "id": row["id"],
        "week_start": row["week_start"],
        "key": row["key"],
        "label": row["label"],
        "unit": row["unit"],
        "target_amount": target,
        "completed_amount": completed,
        "remaining_amount": remaining,
        "progress_pct": pct,
        "priority": int(row["priority"] or 2),
        "updated_at": row["updated_at"],
    }


def _seed_default_anchors(conn: sqlite3.Connection) -> None:
    for item in DEFAULT_WEEKLY_ANCHORS:
        conn.execute(
            """
            INSERT OR IGNORE INTO weekly_anchors
            (id, weekday, start_time, end_time, title, category, is_fixed, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item["id"],
                item["weekday"],
                item["start_time"],
                item["end_time"],
                item["title"],
                item["category"],
                item["is_fixed"],
                item["notes"],
            ),
        )
    conn.commit()


def get_weekly_anchors(
    conn: Optional[sqlite3.Connection] = None,
    weekday: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Returns all weekly anchors (auto-seeding defaults if table is empty)."""
    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    ensure_week_tables(conn)
    count = conn.execute("SELECT COUNT(*) FROM weekly_anchors").fetchone()[0]
    if count == 0:
        _seed_default_anchors(conn)

    if weekday is not None:
        rows = conn.execute(
            "SELECT * FROM weekly_anchors WHERE weekday = ? ORDER BY start_time ASC, id ASC",
            (int(weekday),),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM weekly_anchors ORDER BY weekday ASC, start_time ASC, id ASC"
        ).fetchall()

    result = [_anchor_row_to_dict(r) for r in rows]
    if close_conn:
        conn.close()
    return result


def upsert_anchor(
    weekday: int,
    start_time: str,
    end_time: str,
    title: str,
    category: str = "custom",
    is_fixed: bool = True,
    notes: str = "",
    anchor_id: Optional[str] = None,
    conn: Optional[sqlite3.Connection] = None,
) -> Dict[str, Any]:
    """Creates or updates a weekly anchor."""
    wd = int(weekday)
    if wd < 0 or wd > 6:
        raise ValueError(f"weekday must be 0..6, got {weekday}")

    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    ensure_week_tables(conn)
    uid = (anchor_id or "").strip() or f"anc_{wd}_{uuid4().hex[:8]}"
    fixed_val = 1 if is_fixed else 0
    conn.execute(
        """
        INSERT INTO weekly_anchors (id, weekday, start_time, end_time, title, category, is_fixed, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            weekday = excluded.weekday,
            start_time = excluded.start_time,
            end_time = excluded.end_time,
            title = excluded.title,
            category = excluded.category,
            is_fixed = excluded.is_fixed,
            notes = excluded.notes
        """,
        (uid, wd, start_time.strip(), end_time.strip(), title.strip(), category.strip(), fixed_val, (notes or "").strip()),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM weekly_anchors WHERE id = ?", (uid,)).fetchone()
    result = _anchor_row_to_dict(row)
    if close_conn:
        conn.close()
    return result


def delete_anchor(anchor_id: str, conn: Optional[sqlite3.Connection] = None) -> bool:
    """Deletes a weekly anchor by id."""
    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    ensure_week_tables(conn)
    cur = conn.execute("DELETE FROM weekly_anchors WHERE id = ?", (anchor_id,))
    conn.commit()
    deleted = cur.rowcount > 0
    if close_conn:
        conn.close()
    return deleted


def reset_default_anchors(conn: Optional[sqlite3.Connection] = None) -> List[Dict[str, Any]]:
    """Replaces all weekly anchors with Heitor's default schedule."""
    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    ensure_week_tables(conn)
    conn.execute("DELETE FROM weekly_anchors")
    _seed_default_anchors(conn)
    rows = conn.execute(
        "SELECT * FROM weekly_anchors ORDER BY weekday ASC, start_time ASC, id ASC"
    ).fetchall()
    result = [_anchor_row_to_dict(r) for r in rows]
    if close_conn:
        conn.close()
    return result


def get_day_override(date_iso: str, conn: Optional[sqlite3.Connection] = None) -> Optional[Dict[str, Any]]:
    """Returns the day override for date_iso, or None if none exists."""
    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    ensure_week_tables(conn)
    clean_date = str(date_iso or "").strip()[:10]
    row = conn.execute("SELECT * FROM day_overrides WHERE date = ?", (clean_date,)).fetchone()
    result = _override_row_to_dict(row) if row else None
    if close_conn:
        conn.close()
    return result


def get_day_overrides_for_range(
    start_date: str,
    end_date: str,
    conn: Optional[sqlite3.Connection] = None,
) -> Dict[str, Dict[str, Any]]:
    """Returns a date-keyed map of day_overrides within [start_date, end_date]."""
    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    ensure_week_tables(conn)
    rows = conn.execute(
        "SELECT * FROM day_overrides WHERE date >= ? AND date <= ? ORDER BY date ASC",
        (str(start_date)[:10], str(end_date)[:10]),
    ).fetchall()
    result = {r["date"]: _override_row_to_dict(r) for r in rows}
    if close_conn:
        conn.close()
    return result


def set_day_override(
    date_iso: str,
    day_mode: str = "normal",
    available_minutes: Optional[int] = None,
    blocked_from: Optional[str] = None,
    blocked_until: Optional[str] = None,
    focus_exam_id: Optional[int] = None,
    note: str = "",
    conn: Optional[sqlite3.Connection] = None,
) -> Dict[str, Any]:
    """Creates or updates a per-date capacity/mode override."""
    mode = (day_mode or "normal").strip().lower()
    if mode not in DAY_MODE_CAPACITIES:
        raise ValueError(f"Unsupported day_mode '{day_mode}'. Valid: {sorted(DAY_MODE_CAPACITIES)}")

    clean_date = str(date_iso or "").strip()[:10]
    avail_val = max(0, int(available_minutes)) if available_minutes is not None else None
    focus_val = int(focus_exam_id) if focus_exam_id is not None else None

    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    ensure_week_tables(conn)
    conn.execute(
        """
        INSERT INTO day_overrides
        (date, day_mode, available_minutes, blocked_from, blocked_until, focus_exam_id, note, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(date) DO UPDATE SET
            day_mode = excluded.day_mode,
            available_minutes = excluded.available_minutes,
            blocked_from = excluded.blocked_from,
            blocked_until = excluded.blocked_until,
            focus_exam_id = excluded.focus_exam_id,
            note = excluded.note,
            updated_at = CURRENT_TIMESTAMP
        """,
        (clean_date, mode, avail_val, blocked_from, blocked_until, focus_val, (note or "").strip()),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM day_overrides WHERE date = ?", (clean_date,)).fetchone()
    result = _override_row_to_dict(row)
    if close_conn:
        conn.close()
    return result


def clear_day_override(date_iso: str, conn: Optional[sqlite3.Connection] = None) -> bool:
    """Deletes any per-date override for date_iso."""
    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    ensure_week_tables(conn)
    cur = conn.execute("DELETE FROM day_overrides WHERE date = ?", (str(date_iso or "").strip()[:10],))
    conn.commit()
    deleted = cur.rowcount > 0
    if close_conn:
        conn.close()
    return deleted


def set_study_focus_exam(
    date_iso: str,
    exam_id: Optional[int],
    conn: Optional[sqlite3.Connection] = None,
) -> Optional[Dict[str, Any]]:
    """Sets or clears focus_exam_id on day_overrides while preserving existing day_mode."""
    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    ensure_week_tables(conn)
    clean_date = str(date_iso or "").strip()[:10]
    existing = conn.execute("SELECT * FROM day_overrides WHERE date = ?", (clean_date,)).fetchone()
    focus_val = int(exam_id) if exam_id is not None else None

    if existing:
        conn.execute(
            "UPDATE day_overrides SET focus_exam_id = ?, updated_at = CURRENT_TIMESTAMP WHERE date = ?",
            (focus_val, clean_date),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM day_overrides WHERE date = ?", (clean_date,)).fetchone()
        result: Optional[Dict[str, Any]] = _override_row_to_dict(row)
    elif focus_val is not None:
        conn.execute(
            """
            INSERT INTO day_overrides (date, day_mode, focus_exam_id, note, updated_at)
            VALUES (?, 'normal', ?, '', CURRENT_TIMESTAMP)
            """,
            (clean_date, focus_val),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM day_overrides WHERE date = ?", (clean_date,)).fetchone()
        result = _override_row_to_dict(row)
    else:
        result = None

    if close_conn:
        conn.close()
    return result


def _seed_week_quotas(week_start: str, conn: sqlite3.Connection) -> None:
    for q in DEFAULT_WEEKLY_QUOTAS:
        qid = f"{week_start}__{q['key']}"
        existing = conn.execute(
            "SELECT id FROM weekly_quotas WHERE week_start = ? AND key = ?",
            (week_start, q["key"]),
        ).fetchone()
        if not existing:
            conn.execute(
                """
                INSERT INTO weekly_quotas
                (id, week_start, key, label, unit, target_amount, completed_amount, priority, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 0, ?, CURRENT_TIMESTAMP)
                """,
                (qid, week_start, q["key"], q["label"], q["unit"], q["target_amount"], q["priority"]),
            )
    conn.commit()


def get_weekly_quotas(
    week_start: str,
    conn: Optional[sqlite3.Connection] = None,
) -> List[Dict[str, Any]]:
    """Returns weekly quotas for the week containing week_start (auto-seeding defaults if missing)."""
    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    ensure_week_tables(conn)
    norm_start = get_week_start(week_start)
    _seed_week_quotas(norm_start, conn)

    rows = conn.execute(
        "SELECT * FROM weekly_quotas WHERE week_start = ? ORDER BY priority ASC, key ASC",
        (norm_start,),
    ).fetchall()
    result = [_quota_row_to_dict(r) for r in rows]
    if close_conn:
        conn.close()
    return result


def update_quota_progress(
    week_start: str,
    key: str,
    delta: Optional[int] = None,
    completed_amount: Optional[int] = None,
    target_amount: Optional[int] = None,
    conn: Optional[sqlite3.Connection] = None,
) -> Dict[str, Any]:
    """Updates completed_amount (via delta or absolute value) and/or target_amount for a weekly quota."""
    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    ensure_week_tables(conn)
    norm_start = get_week_start(week_start)
    _seed_week_quotas(norm_start, conn)

    row = conn.execute(
        "SELECT * FROM weekly_quotas WHERE week_start = ? AND key = ?",
        (norm_start, key),
    ).fetchone()
    if not row:
        if close_conn:
            conn.close()
        raise ValueError(f"Unknown quota key '{key}' for week {norm_start}")

    new_target = max(0, int(target_amount)) if target_amount is not None else int(row["target_amount"])
    if completed_amount is not None:
        new_completed = max(0, int(completed_amount))
    elif delta is not None:
        new_completed = max(0, int(row["completed_amount"] or 0) + int(delta))
    else:
        new_completed = int(row["completed_amount"] or 0)

    conn.execute(
        """
        UPDATE weekly_quotas
        SET target_amount = ?, completed_amount = ?, updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
        """,
        (new_target, new_completed, row["id"]),
    )
    conn.commit()
    updated = conn.execute("SELECT * FROM weekly_quotas WHERE id = ?", (row["id"],)).fetchone()
    result = _quota_row_to_dict(updated)
    if close_conn:
        conn.close()
    return result


def log_study_session(
    date_iso: str,
    category: str,
    title: str,
    minutes: int,
    subject: str = "",
    exam_id: Optional[int] = None,
    deficit_id: Optional[str] = None,
    conn: Optional[sqlite3.Connection] = None,
) -> Dict[str, Any]:
    """Logs a completed study session."""
    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    ensure_week_tables(conn)
    clean_date = str(date_iso or "").strip()[:10]
    mins = max(0, int(minutes))
    cur = conn.execute(
        """
        INSERT INTO study_sessions (date, category, subject, title, minutes, exam_id, deficit_id)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            clean_date,
            category.strip(),
            (subject or "").strip(),
            title.strip(),
            mins,
            int(exam_id) if exam_id is not None else None,
            deficit_id,
        ),
    )
    session_id = cur.lastrowid
    conn.commit()
    row = conn.execute("SELECT * FROM study_sessions WHERE id = ?", (session_id,)).fetchone()
    result = dict(row)
    if close_conn:
        conn.close()
    return result


def get_study_sessions(
    start_date: str,
    end_date: Optional[str] = None,
    conn: Optional[sqlite3.Connection] = None,
) -> List[Dict[str, Any]]:
    """Returns study sessions within [start_date, end_date] inclusive."""
    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    ensure_week_tables(conn)
    s_date = str(start_date or "").strip()[:10]
    e_date = str(end_date or start_date or "").strip()[:10]
    rows = conn.execute(
        "SELECT * FROM study_sessions WHERE date >= ? AND date <= ? ORDER BY date ASC, id ASC",
        (s_date, e_date),
    ).fetchall()
    result = [dict(r) for r in rows]
    if close_conn:
        conn.close()
    return result
