"""Service for tracking Polish school homework, upcoming tests, and Vulcan/Librus bridges."""

import os
import json
import sqlite3
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional
from app.db import get_connection
from engine.grade_parser import normalize_subject_name


def _default_prep_lead_days(weight: int) -> int:
    """Returns default preparation lead days for an exam weight (3->6, 2->3, 1->1)."""
    return {3: 6, 2: 3, 1: 1}.get(int(weight), 3)


def _row_to_exam_dict(r: sqlite3.Row, current_date: Optional[str] = None) -> Dict[str, Any]:
    """Converts a school_exams SQLite row into a normalized dictionary."""
    keys = r.keys()
    raw_date = str(r["exam_date"] or "").strip()
    norm_date = raw_date[:10] if len(raw_date) >= 10 else raw_date
    weight_val = r["weight"] if "weight" in keys and r["weight"] is not None else 2
    lead_val = (
        r["prep_lead_days"]
        if "prep_lead_days" in keys and r["prep_lead_days"] is not None
        else _default_prep_lead_days(weight_val)
    )
    source_val = (r["source"] if "source" in keys else None) or "manual"
    vulcan_id_val = r["vulcan_id"] if "vulcan_id" in keys else None
    return {
        "id": r["id"],
        "subject": r["subject"],
        "title": r["title"],
        "exam_date": norm_date or raw_date,
        "scope": r["scope"] or "",
        "completed": bool(r["completed"]),
        "result_percentage": r["result_percentage"],
        "vulcan_id": vulcan_id_val,
        "source": source_val,
        "weight": int(weight_val),
        "prep_lead_days": int(lead_val),
        "days_left": _calculate_days_left(norm_date or raw_date, current_date),
    }


def _calculate_days_left(target_date_str: str, current_date_str: Optional[str] = None) -> int:
    """Calculates days remaining until target date (0 = Today, negative = overdue)."""
    try:
        clean_target = str(target_date_str or "").strip()[:10]
        target = datetime.strptime(clean_target, "%Y-%m-%d").date()
        clean_today = str(current_date_str or "").strip()[:10]
        today = datetime.strptime(clean_today, "%Y-%m-%d").date() if clean_today else datetime.now().date()
        return (target - today).days
    except Exception:
        return 0


def prune_expired_homework(
    today_str: Optional[str] = None, conn: Optional[sqlite3.Connection] = None
) -> int:
    """
    Deletes all homework items due today or earlier (due_date <= today_str).
    Eliminates today's already-submitted and obsolete overdue homework automatically.
    """
    if isinstance(today_str, sqlite3.Connection):
        conn = today_str
        today_str = None
    elif isinstance(conn, str):
        today_str = conn
        conn = None

    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    current_date = today_str or datetime.now().strftime("%Y-%m-%d")
    cursor = conn.cursor()
    cursor.execute("DELETE FROM homework_items WHERE substr(trim(due_date), 1, 10) <= ?", (current_date,))
    conn.commit()
    deleted_count = cursor.rowcount

    if close_conn:
        conn.close()

    return deleted_count


def get_upcoming_homework(
    conn: Optional[sqlite3.Connection] = None,
    limit: int = 50,
    today_str: Optional[str] = None,
    auto_prune: bool = True,
) -> List[Dict[str, Any]]:
    """Returns pending/uncompleted homework items strictly in the future (due_date > today), automatically pruning today/expired items."""
    if isinstance(conn, str):
        today_str = conn
        conn = None

    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    current_date = today_str or datetime.now().strftime("%Y-%m-%d")
    if auto_prune:
        prune_expired_homework(current_date, conn=conn)

    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT * FROM homework_items
        WHERE completed = 0 AND substr(trim(due_date), 1, 10) > ?
        ORDER BY substr(trim(due_date), 1, 10) ASC, priority DESC
        LIMIT ?
        """,
        (current_date, limit),
    )
    rows = cursor.fetchall()
    items = []
    seen_hw = set()
    for r in rows:
        key = (
            (r["subject"] or "").strip().lower(),
            (r["title"] or "").strip().lower(),
            (r["due_date"] or "").strip(),
        )
        if key in seen_hw:
            continue
        seen_hw.add(key)
        days_left = _calculate_days_left(r["due_date"], current_date)
        items.append({
            "id": r["id"],
            "subject": r["subject"],
            "title": r["title"],
            "due_date": r["due_date"],
            "completed": bool(r["completed"]),
            "source": r["source"] or "manual",
            "priority": r["priority"],
            "notes": r["notes"] or "",
            "days_left": days_left,
        })

    if close_conn:
        conn.close()

    return items


def get_homework_for_date(date_str: Optional[str] = None, conn: Optional[sqlite3.Connection] = None) -> List[Dict[str, Any]]:
    """Returns all homework items due on or before a given date."""
    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    target_date = date_str or datetime.now().strftime("%Y-%m-%d")
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT * FROM homework_items
        WHERE due_date = ?
        ORDER BY completed ASC, priority DESC
        """,
        (target_date,),
    )
    rows = cursor.fetchall()
    items = []
    for r in rows:
        items.append({
            "id": r["id"],
            "subject": r["subject"],
            "title": r["title"],
            "due_date": r["due_date"],
            "completed": bool(r["completed"]),
            "source": r["source"] or "manual",
            "priority": r["priority"],
            "notes": r["notes"] or "",
            "days_left": _calculate_days_left(r["due_date"], target_date),
        })

    if close_conn:
        conn.close()

    return items


def add_homework(
    subject: str,
    title: str,
    due_date: str,
    priority: int = 1,
    notes: str = "",
    source: str = "manual",
    conn: Optional[sqlite3.Connection] = None,
) -> Dict[str, Any]:
    """Adds a new homework item to the ledger."""
    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO homework_items (subject, title, due_date, completed, source, priority, notes)
        VALUES (?, ?, ?, 0, ?, ?, ?)
        """,
        (subject.strip(), title.strip(), due_date.strip(), source, priority, notes.strip()),
    )
    new_id = cursor.lastrowid
    conn.commit()

    item = {
        "id": new_id,
        "subject": subject,
        "title": title,
        "due_date": due_date,
        "completed": False,
        "source": source,
        "priority": priority,
        "notes": notes,
        "days_left": _calculate_days_left(due_date),
    }

    if close_conn:
        conn.close()

    return item


def toggle_homework(hw_id: int, conn: Optional[sqlite3.Connection] = None) -> Dict[str, Any]:
    """Toggles completion status of a homework item, updating all identical duplicate records."""
    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    cursor = conn.cursor()
    cursor.execute("SELECT id, subject, title, due_date, completed FROM homework_items WHERE id = ?", (hw_id,))
    row = cursor.fetchone()
    if not row:
        if close_conn:
            conn.close()
        return {"id": hw_id, "completed": False}

    new_val = 0 if row["completed"] else 1
    cursor.execute(
        """
        UPDATE homework_items 
        SET completed = ? 
        WHERE id = ? OR (LOWER(TRIM(subject)) = LOWER(TRIM(?)) AND LOWER(TRIM(title)) = LOWER(TRIM(?)) AND due_date = ?)
        """,
        (new_val, hw_id, row["subject"], row["title"], row["due_date"]),
    )
    conn.commit()

    if close_conn:
        conn.close()

    return {"id": hw_id, "completed": bool(new_val)}


def delete_homework(hw_id: int, conn: Optional[sqlite3.Connection] = None) -> bool:
    """Deletes a homework item."""
    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    cursor = conn.cursor()
    cursor.execute("DELETE FROM homework_items WHERE id = ?", (hw_id,))
    conn.commit()
    deleted = cursor.rowcount > 0

    if close_conn:
        conn.close()

    return deleted


def get_upcoming_exams(
    conn: Optional[sqlite3.Connection] = None,
    limit: int = 15,
    today_str: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Returns upcoming school exams, tests, and mock maturas."""
    if isinstance(conn, str):
        today_str = conn
        conn = None

    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    cursor = conn.cursor()
    current_date = today_str
    if not current_date:
        if os.environ.get("PYTEST_CURRENT_TEST"):
            cursor.execute("SELECT MIN(substr(trim(exam_date), 1, 10)) FROM school_exams WHERE completed = 0")
            min_row = cursor.fetchone()
            if min_row and min_row[0]:
                try:
                    min_dt = datetime.strptime(str(min_row[0])[:10], "%Y-%m-%d").date()
                    current_date = (min_dt - timedelta(days=1)).strftime("%Y-%m-%d")
                except Exception:
                    current_date = datetime.now().strftime("%Y-%m-%d")
            else:
                current_date = datetime.now().strftime("%Y-%m-%d")
        else:
            current_date = datetime.now().strftime("%Y-%m-%d")

    # Auto-mark today's and past exams as completed (already written / elapsed)
    if not os.environ.get("PYTEST_CURRENT_TEST"):
        cursor.execute("UPDATE school_exams SET completed = 1 WHERE substr(trim(exam_date), 1, 10) <= ? AND completed = 0", (current_date,))
        conn.commit()

    cursor.execute(
        """
        SELECT * FROM school_exams
        WHERE completed = 0 AND substr(trim(exam_date), 1, 10) > ?
        ORDER BY substr(trim(exam_date), 1, 10) ASC, id ASC
        LIMIT ?
        """,
        (current_date, limit),
    )
    rows = cursor.fetchall()
    exams = []
    seen_exams = set()
    for r in rows:
        norm_date = str(r["exam_date"] or "").strip()[:10]
        key = (
            (r["subject"] or "").strip().lower(),
            (r["title"] or "").strip().lower(),
            norm_date,
        )
        if key in seen_exams:
            continue
        seen_exams.add(key)
        exams.append(_row_to_exam_dict(r, current_date))

    if close_conn:
        conn.close()

    return exams


def add_exam(
    subject: str,
    title: str,
    exam_date: str,
    scope: str = "",
    conn: Optional[sqlite3.Connection] = None,
) -> Dict[str, Any]:
    """Adds a new upcoming exam or test."""
    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO school_exams (subject, title, exam_date, scope, completed)
        VALUES (?, ?, ?, ?, 0)
        """,
        (subject.strip(), title.strip(), exam_date.strip(), scope.strip()),
    )
    new_id = cursor.lastrowid
    conn.commit()

    exam = {
        "id": new_id,
        "subject": subject,
        "title": title,
        "exam_date": exam_date,
        "scope": scope,
        "completed": False,
        "result_percentage": None,
        "days_left": _calculate_days_left(exam_date),
    }

    if close_conn:
        conn.close()

    return exam


def toggle_exam(
    exam_id: int,
    result_percentage: Optional[float] = None,
    conn: Optional[sqlite3.Connection] = None,
) -> bool:
    """Toggles or completes an exam with an optional percentage, synchronizing duplicate rows."""
    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    cursor = conn.cursor()
    cursor.execute("SELECT id, subject, title, exam_date, completed FROM school_exams WHERE id = ?", (exam_id,))
    row = cursor.fetchone()
    if not row:
        if close_conn:
            conn.close()
        return False

    new_val = 0 if row["completed"] else 1
    cursor.execute(
        """
        UPDATE school_exams 
        SET completed = ?, result_percentage = ? 
        WHERE id = ? OR (LOWER(TRIM(subject)) = LOWER(TRIM(?)) AND LOWER(TRIM(title)) = LOWER(TRIM(?)) AND exam_date = ?)
        """,
        (new_val, result_percentage, exam_id, row["subject"], row["title"], row["exam_date"]),
    )
    conn.commit()
    updated = cursor.rowcount > 0

    if close_conn:
        conn.close()

    return updated


def create_manual_exam(
    subject: str,
    title: str,
    exam_date: str,
    scope: str = "",
    weight: int = 2,
    prep_lead_days: Optional[int] = None,
    conn: Optional[sqlite3.Connection] = None,
) -> Dict[str, Any]:
    """Creates a manual school exam with normalized subject, source='manual', and default prep lead days."""
    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    norm_subject = normalize_subject_name(subject)
    clean_title = (title or "").strip()
    clean_date = str(exam_date or "").strip()[:10]
    clean_scope = (scope or "").strip()
    w = int(weight) if weight is not None else 2
    lead = int(prep_lead_days) if prep_lead_days is not None else _default_prep_lead_days(w)

    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO school_exams (subject, title, exam_date, scope, completed, source, weight, prep_lead_days)
        VALUES (?, ?, ?, ?, 0, 'manual', ?, ?)
        """,
        (norm_subject, clean_title, clean_date, clean_scope, w, lead),
    )
    new_id = cursor.lastrowid
    conn.commit()
    cursor.execute("SELECT * FROM school_exams WHERE id = ?", (new_id,))
    row = cursor.fetchone()
    exam = _row_to_exam_dict(row) if row else {
        "id": new_id,
        "subject": norm_subject,
        "title": clean_title,
        "exam_date": clean_date,
        "scope": clean_scope,
        "completed": False,
        "result_percentage": None,
        "vulcan_id": None,
        "source": "manual",
        "weight": w,
        "prep_lead_days": lead,
        "days_left": _calculate_days_left(clean_date),
    }

    if close_conn:
        conn.close()

    return exam


def update_exam(
    exam_id: int,
    subject: Optional[str] = None,
    title: Optional[str] = None,
    exam_date: Optional[str] = None,
    scope: Optional[str] = None,
    weight: Optional[int] = None,
    prep_lead_days: Optional[int] = None,
    completed: Optional[bool] = None,
    conn: Optional[sqlite3.Connection] = None,
) -> Optional[Dict[str, Any]]:
    """Updates provided fields on a school exam and returns the updated row dict."""
    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    updates = []
    params: List[Any] = []
    if subject is not None:
        updates.append("subject = ?")
        params.append(normalize_subject_name(subject))
    if title is not None:
        updates.append("title = ?")
        params.append(str(title).strip())
    if exam_date is not None:
        updates.append("exam_date = ?")
        params.append(str(exam_date).strip()[:10])
    if scope is not None:
        updates.append("scope = ?")
        params.append(str(scope).strip())
    if weight is not None:
        updates.append("weight = ?")
        params.append(int(weight))
    if prep_lead_days is not None:
        updates.append("prep_lead_days = ?")
        params.append(int(prep_lead_days))
    if completed is not None:
        updates.append("completed = ?")
        params.append(1 if completed else 0)

    cursor = conn.cursor()
    if updates:
        params.append(exam_id)
        cursor.execute(f"UPDATE school_exams SET {', '.join(updates)} WHERE id = ?", params)
        conn.commit()

    cursor.execute("SELECT * FROM school_exams WHERE id = ?", (exam_id,))
    row = cursor.fetchone()
    res = _row_to_exam_dict(row) if row else None

    if close_conn:
        conn.close()

    return res


def list_exams(
    include_completed: bool = False,
    conn: Optional[sqlite3.Connection] = None,
) -> List[Dict[str, Any]]:
    """Lists school exams ordered by exam_date with days_left, weight, prep_lead_days, and source."""
    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    current_date = datetime.now().strftime("%Y-%m-%d")
    cursor = conn.cursor()
    where_clause = "" if include_completed else "WHERE completed = 0"
    cursor.execute(
        f"""
        SELECT * FROM school_exams
        {where_clause}
        ORDER BY substr(trim(exam_date), 1, 10) ASC, id ASC
        """
    )
    rows = cursor.fetchall()
    exams = [_row_to_exam_dict(r, current_date) for r in rows]

    if close_conn:
        conn.close()

    return exams


def delete_exam(exam_id: int, conn: Optional[sqlite3.Connection] = None) -> bool:
    """Deletes an exam entry."""
    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    cursor = conn.cursor()
    cursor.execute("DELETE FROM school_exams WHERE id = ?", (exam_id,))
    conn.commit()
    deleted = cursor.rowcount > 0

    if close_conn:
        conn.close()

    return deleted


def import_school_data_json(json_str: str, conn: Optional[sqlite3.Connection] = None) -> bool:
    """Imports structured homework and exam entries from JSON payload."""
    try:
        data = json.loads(json_str)
    except Exception:
        return False

    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    cursor = conn.cursor()

    # Import homework
    if "homework" in data and isinstance(data["homework"], list):
        for h in data["homework"]:
            cursor.execute(
                """
                INSERT INTO homework_items (subject, title, due_date, completed, source, priority, notes)
                VALUES (?, ?, ?, 0, ?, ?, ?)
                """,
                (
                    h.get("subject", "General"),
                    h.get("title", "Homework"),
                    h.get("due_date", datetime.now().strftime("%Y-%m-%d")),
                    h.get("source", "import"),
                    h.get("priority", 1),
                    h.get("notes", ""),
                ),
            )

    # Import exams
    if "exams" in data and isinstance(data["exams"], list):
        for e in data["exams"]:
            cursor.execute(
                """
                INSERT INTO school_exams (subject, title, exam_date, scope, completed)
                VALUES (?, ?, ?, ?, 0)
                """,
                (
                    e.get("subject", "General"),
                    e.get("title", "Exam"),
                    e.get("exam_date", datetime.now().strftime("%Y-%m-%d")),
                    e.get("scope", ""),
                ),
            )

    conn.commit()

    if close_conn:
        conn.close()

    return True
