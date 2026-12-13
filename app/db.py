"""Database connection and initialization module for Harness."""

import os
import sys
import sqlite3
from pathlib import Path
from typing import Optional

# Base directory paths
if os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
    BASE_DIR = Path(__file__).resolve().parent.parent
    DATA_DIR = Path("/tmp/data")
elif getattr(sys, "frozen", False):
    # Running as compiled executable: persist data alongside the executable
    BASE_DIR = Path(sys.executable).resolve().parent
    DATA_DIR = BASE_DIR / "data"
else:
    BASE_DIR = Path(__file__).resolve().parent.parent
    DATA_DIR = BASE_DIR / "data"

DEFAULT_DB_PATH = DATA_DIR / "harness.db"

_DATA_FILES_ENSURED = False


def ensure_db_and_data_files(dest_path: Optional[Path] = None) -> None:
    """Ensures data directory, JSON files, and seed harness.db are populated before connection."""
    global _DATA_FILES_ENSURED
    if dest_path is not None and dest_path != DEFAULT_DB_PATH:
        # Isolated test or custom database: do not copy production harness.db
        return

    if _DATA_FILES_ENSURED:
        return

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    dest_db = dest_path or DEFAULT_DB_PATH

    # Source data directory containing seed database and JSON templates
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        src_data = Path(meipass) / "data" if meipass else BASE_DIR / "data"
    else:
        src_data = Path(__file__).resolve().parent.parent / "data"

    if src_data.exists() and DATA_DIR.resolve() != src_data.resolve():
        import shutil
        for json_file in src_data.glob("*.json"):
            dest_json = DATA_DIR / json_file.name
            if not dest_json.exists() or dest_json.stat().st_size == 0:
                try:
                    shutil.copy2(json_file, dest_json)
                except Exception:
                    pass

        src_db = src_data / "harness.db"
        if src_db.exists():
            # Copy harness.db if target does not exist or has < 1024 bytes (empty/corrupt)
            if not dest_db.exists() or dest_db.stat().st_size < 1024:
                try:
                    shutil.copy2(src_db, dest_db)
                except Exception:
                    pass

    _DATA_FILES_ENSURED = True


def get_db_path() -> Path:
    """Returns the path to the SQLite database file."""
    env_db = os.environ.get("HARNESS_DB_PATH")
    if env_db:
        return Path(env_db)
    ensure_db_and_data_files()
    return DEFAULT_DB_PATH


def get_connection(db_path: Optional[Path] = None) -> sqlite3.Connection:
    """Returns a SQLite connection configured with WAL mode and row factory."""
    path = db_path or get_db_path()
    if not os.environ.get("HARNESS_DB_PATH") and not _DATA_FILES_ENSURED:
        ensure_db_and_data_files(path)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    # Enable WAL mode for high concurrency and zero locking issues
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_db(db_path: Optional[Path] = None) -> None:
    """Initializes all database tables and ensures JSON data templates are present."""
    ensure_db_and_data_files(db_path)

    conn = get_connection(db_path)
    cursor = conn.cursor()

    # 1. Daily Tasks & Routine
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'personal', -- school, study, code, fitness, chore, personal
            is_tum INTEGER NOT NULL DEFAULT 0,         -- 1 if this is the daily TUM Imperative
            completed INTEGER NOT NULL DEFAULT 0,
            date TEXT NOT NULL,                        -- YYYY-MM-DD
            rollover_count INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            completed_at TIMESTAMP
        );
        """
    )

    # 2. Daily Log & Scratchpad
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS daily_logs (
            date TEXT PRIMARY KEY,                     -- YYYY-MM-DD
            scratchpad TEXT DEFAULT '',
            wake_time TEXT DEFAULT '',
            sleep_time TEXT DEFAULT '',
            reflection_worked TEXT DEFAULT '',
            reflection_slipped TEXT DEFAULT '',
            reflection_tomorrow TEXT DEFAULT '',
            completed_blocks TEXT DEFAULT '',
            completed_exercises TEXT DEFAULT '',
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """
    )

    # Migrations for existing DB instances
    cursor.execute("PRAGMA table_info(daily_logs)")
    dl_cols = [row[1] for row in cursor.fetchall()]
    if "completed_blocks" not in dl_cols:
        cursor.execute("ALTER TABLE daily_logs ADD COLUMN completed_blocks TEXT DEFAULT ''")
    if "completed_exercises" not in dl_cols:
        cursor.execute("ALTER TABLE daily_logs ADD COLUMN completed_exercises TEXT DEFAULT ''")

    # 3. TUM Roadmap & Grades
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS tum_grades (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subject TEXT NOT NULL,
            semester INTEGER NOT NULL,                 -- 1, 2, 3, 4 (Liceum 3 & 4)
            target_grade REAL NOT NULL DEFAULT 5.0,    -- 1 to 6 scale
            actual_grade REAL DEFAULT NULL,
            percentage REAL DEFAULT NULL,
            notes TEXT DEFAULT ''
        );
        """
    )

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS tum_grade_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subject TEXT NOT NULL,
            semester INTEGER NOT NULL,
            raw_input TEXT NOT NULL,
            numeric_value REAL DEFAULT NULL,
            weight REAL NOT NULL DEFAULT 1.0,
            category TEXT DEFAULT 'Grade',
            description TEXT DEFAULT '',
            date TEXT NOT NULL,
            counts_in_average INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """
    )

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS tum_matura (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subject TEXT NOT NULL UNIQUE,              -- Maths R, CS R, Bilingual English, etc.
            target_percentage REAL NOT NULL,
            current_mock_percentage REAL DEFAULT 0.0,
            notes TEXT DEFAULT ''
        );
        """
    )

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS tum_language (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            level TEXT NOT NULL UNIQUE,                -- A1, A2, B1, B2
            target_date TEXT,
            status TEXT NOT NULL DEFAULT 'pending',   -- pending, in_progress, completed
            milestone_description TEXT NOT NULL
        );
        """
    )

    # 4. Projects Registry
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS projects (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            description TEXT,
            status TEXT NOT NULL DEFAULT 'active',     -- active, paused, completed
            local_path TEXT,
            github_url TEXT,
            current_milestone TEXT,
            next_action TEXT,
            deadline TEXT,
            notes TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """
    )

    # 5. Body & Machine Maintenance
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS body_metrics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL UNIQUE,                 -- YYYY-MM-DD
            weight_kg REAL NOT NULL,
            calories_met INTEGER DEFAULT 0,
            protein_met INTEGER DEFAULT 0,
            notes TEXT DEFAULT ''
        );
        """
    )

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS workouts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL,                        -- YYYY-MM-DD
            workout_type TEXT NOT NULL,                -- boxing, gym, running
            details TEXT NOT NULL,
            intensity INTEGER DEFAULT 5,               -- 1 to 10
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """
    )

    # 6. Knowledge / First-Principles Ledger
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS knowledge_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            category TEXT NOT NULL,                    -- algorithm, mental_model, book, note
            content TEXT NOT NULL,
            tags TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """
    )

    # 7. School Homework & Exams (Phase 3)
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS homework_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subject TEXT NOT NULL,
            title TEXT NOT NULL,
            due_date TEXT NOT NULL,                    -- YYYY-MM-DD
            completed INTEGER NOT NULL DEFAULT 0,
            source TEXT DEFAULT 'manual',              -- manual, vulcan, librus
            priority INTEGER DEFAULT 1,                -- 1: normal, 2: high, 3: urgent
            notes TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """
    )

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS school_exams (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subject TEXT NOT NULL,
            title TEXT NOT NULL,
            exam_date TEXT NOT NULL,                   -- YYYY-MM-DD
            scope TEXT DEFAULT '',
            completed INTEGER NOT NULL DEFAULT 0,
            result_percentage REAL DEFAULT NULL,
            vulcan_id TEXT,
            source TEXT DEFAULT 'manual',
            weight INTEGER DEFAULT 2,                  -- 3=Sprawdzian/Praca klasowa, 2=Kartkówka, 1=Minor
            prep_lead_days INTEGER DEFAULT 4,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """
    )

    # Idempotent additive migrations for existing school_exams tables
    cursor.execute("PRAGMA table_info(school_exams)")
    se_cols = [row[1] for row in cursor.fetchall()]
    if "vulcan_id" not in se_cols:
        cursor.execute("ALTER TABLE school_exams ADD COLUMN vulcan_id TEXT")
    if "source" not in se_cols:
        cursor.execute("ALTER TABLE school_exams ADD COLUMN source TEXT DEFAULT 'manual'")
    if "weight" not in se_cols:
        cursor.execute("ALTER TABLE school_exams ADD COLUMN weight INTEGER DEFAULT 2")
    if "prep_lead_days" not in se_cols:
        cursor.execute("ALTER TABLE school_exams ADD COLUMN prep_lead_days INTEGER DEFAULT 4")

    # 8. Execution Engine: Kill List & Metro Deliverable Progress (Harness 2.1)
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS kill_list_items (
            id TEXT PRIMARY KEY,
            date TEXT NOT NULL,                        -- YYYY-MM-DD
            category TEXT NOT NULL,                    -- 'Math R', 'Algorithms', 'SIGG', 'German'
            title TEXT NOT NULL,
            action_type TEXT NOT NULL,                 -- 'pdf', 'url', 'workspace'
            target_path TEXT NOT NULL,
            target_spec TEXT NOT NULL,
            station_deliverable_id TEXT,               -- Foreign key link to active station deliverable
            quantity INTEGER NOT NULL DEFAULT 1,       -- Volume/reps count (e.g. 20 words, 5 problems)
            completed INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """
    )

    # Migrations for kill_list_items
    cursor.execute("PRAGMA table_info(kill_list_items)")
    kli_cols = [row[1] for row in cursor.fetchall()]
    if "quantity" not in kli_cols:
        cursor.execute("ALTER TABLE kill_list_items ADD COLUMN quantity INTEGER NOT NULL DEFAULT 1")

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS station_deliverable_progress (
            deliverable_id TEXT PRIMARY KEY,
            station_id TEXT NOT NULL,
            stream TEXT NOT NULL,                      -- 'academics', 'code', 'sigg', 'german', 'physical'
            title TEXT NOT NULL,
            total_required INTEGER NOT NULL DEFAULT 1,
            completed_count INTEGER NOT NULL DEFAULT 0,
            unit_label TEXT NOT NULL,                  -- 'problems', 'exercises', 'gate', 'words', 'days'
            is_completed INTEGER DEFAULT 0
        );
        """
    )

    # Seed Sep '26 (Pure Syntax) Deliverables if not already seeded
    seed_deliverables = [
        ("sep26_math_diag", "sep-2026", "academics", "Math R Diagnostic Problem Sets", 40, 0, "problems", 0),
        ("sep26_leetcode_15", "sep-2026", "code", "LeetCode Easy/Medium without AI", 15, 4, "exercises", 0),
        ("sep26_sigg_setup", "sep-2026", "sigg", "Team registered & Gra Testowa access", 1, 0, "gate", 0),
        ("sep26_german_anki", "sep-2026", "german", "A2 Nicos Weg Vocabulary Units", 100, 0, "words", 0),
        ("sep26_phys_protein", "sep-2026", "physical", "Daily Protein Floor Met (140g)", 30, 0, "days", 0),
    ]
    for d_id, s_id, stream, title, total, comp, unit, is_done in seed_deliverables:
        cursor.execute(
            """
            INSERT OR IGNORE INTO station_deliverable_progress 
            (deliverable_id, station_id, stream, title, total_required, completed_count, unit_label, is_completed)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (d_id, s_id, stream, title, total, comp, unit, is_done),
        )

    # Migration: Upgrade sep26_hackerrank_15 to sep26_leetcode_15 if legacy deliverable exists
    cursor.execute("SELECT deliverable_id FROM station_deliverable_progress WHERE deliverable_id = 'sep26_leetcode_15'")
    if cursor.fetchone():
        cursor.execute("DELETE FROM station_deliverable_progress WHERE deliverable_id = 'sep26_hackerrank_15'")
    else:
        cursor.execute(
            """
            UPDATE station_deliverable_progress
            SET deliverable_id = 'sep26_leetcode_15',
                title = 'LeetCode Easy/Medium without AI'
            WHERE deliverable_id = 'sep26_hackerrank_15';
            """
        )
    # If production database, ensure LeetCode count is at least 4 (user finished 4th exercise)
    if db_path is None or db_path == DEFAULT_DB_PATH:
        cursor.execute(
            """
            UPDATE station_deliverable_progress
            SET completed_count = CASE WHEN completed_count < 4 THEN 4 ELSE completed_count END
            WHERE deliverable_id = 'sep26_leetcode_15';
            """
        )

    cursor.execute(
        """
        UPDATE kill_list_items
        SET station_deliverable_id = 'sep26_leetcode_15',
            category = 'Algorithms',
            title = 'LeetCode: Problem #5 (Unassisted)',
            target_path = 'https://leetcode.com/problemset/all/'
        WHERE station_deliverable_id = 'sep26_hackerrank_15';
        """
    )

    # Prune Workspace: Move Financial Agency / Polish SME Outreach to PAUSED
    cursor.execute(
        """
        UPDATE projects
        SET status = 'paused'
        WHERE name LIKE '%Financial Agency%' OR name LIKE '%Polish SME Outreach%';
        """
    )

    # Seed all historical records from Python SEED_DATA if empty (for zero-dependency serverless)
    if db_path is None or db_path == DEFAULT_DB_PATH:
        try:
            from app.seed_data import SEED_DATA
            for table_name, rows in SEED_DATA.items():
                if not rows:
                    continue
                cursor.execute(f"SELECT COUNT(*) FROM {table_name}")
                count = cursor.fetchone()[0]
                if count == 0:
                    cols = list(rows[0].keys())
                    placeholders = ", ".join(["?"] * len(cols))
                    insert_sql = f"INSERT OR IGNORE INTO {table_name} ({', '.join(cols)}) VALUES ({placeholders})"
                    for r in rows:
                        cursor.execute(insert_sql, [r.get(c) for c in cols])
                elif table_name == "daily_logs":
                    # Ensure historical seed daily logs exist
                    cols = list(rows[0].keys())
                    placeholders = ", ".join(["?"] * len(cols))
                    insert_sql = f"INSERT OR IGNORE INTO daily_logs ({', '.join(cols)}) VALUES ({placeholders})"
                    for r in rows:
                        cursor.execute(insert_sql, [r.get(c) for c in cols])
                        if r.get("completed_exercises"):
                            cursor.execute(
                                "UPDATE daily_logs SET completed_exercises = ? WHERE date = ? AND (completed_exercises IS NULL OR completed_exercises = '')",
                                (r["completed_exercises"], r["date"]),
                            )
        except Exception as e:
            print(f"Warning: SEED_DATA initialization notice: {e}")

    # 8. Books & Daily Reading Tracker
    try:
        from app.services.book_service import ensure_book_tables
        ensure_book_tables(conn)
    except Exception as e:
        print(f"Warning: book tables init notice: {e}")

    # 9. AI Diary & Reflection Sessions
    try:
        from app.services.diary_service import ensure_diary_tables
        ensure_diary_tables(conn)
    except Exception as e:
        print(f"Warning: diary tables init notice: {e}")

    # 10. Google Calendar Bidirectional Sync & Conflict Map
    try:
        from app.services.gcalendar_service import ensure_gcal_tables
        ensure_gcal_tables(conn)
    except Exception as e:
        print(f"Warning: gcalendar tables init notice: {e}")

    # 11. Travel Windows & A2UI Outings (Cross-Device Synced)
    try:
        from app.services.a2ui_planner_service import ensure_travel_window_tables
        ensure_travel_window_tables(conn)
    except Exception as e:
        print(f"Warning: travel_windows table init notice: {e}")

    # 12. School Material Deficit Ledger
    try:
        from app.services.leveling_service import ensure_material_deficit_table
        ensure_material_deficit_table(conn)
    except Exception as e:
        print(f"Warning: material_deficit table init notice: {e}")

    # 13. Two-Way Sync Conflict Ledger
    try:
        from app.services.sync_service import ensure_sync_conflict_table
        ensure_sync_conflict_table(conn)
    except Exception as e:
        print(f"Warning: sync_conflicts table init notice: {e}")

    # 14. Harness vNext Overhaul Tables (Anchors, Day Overrides, Weekly Quotas, Study Sessions)
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS weekly_anchors (
            id TEXT PRIMARY KEY,
            weekday INTEGER NOT NULL,                  -- 0=Monday .. 6=Sunday
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL,
            title TEXT NOT NULL,
            category TEXT NOT NULL,
            is_fixed INTEGER DEFAULT 1,
            notes TEXT DEFAULT ''
        );
        """
    )

    cursor.execute(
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

    cursor.execute(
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

    cursor.execute(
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
    conn.close()



if __name__ == "__main__":
    init_db()
    print(f"Database initialized at {get_db_path()}")
