"""Phase 1 vNext tests: DB schema migrations, Vulcan sync v2 reconciliation, token expiry, and Manual Exam CRUD."""

import sqlite3
from datetime import datetime, timedelta
import pytest

from app import diagnostics
from app.db import init_db
from app.services import homework_service, vulcan_service


@pytest.fixture
def v2_env(tmp_path, monkeypatch):
    db_file = tmp_path / "test_v2.db"
    init_db(db_file)
    # Verify init_db is idempotent when called twice on existing DB
    init_db(db_file)

    cfg_file = tmp_path / "vulcan_config.json"
    monkeypatch.setattr(vulcan_service, "CONFIG_FILE", cfg_file)

    conn = sqlite3.connect(str(db_file))
    conn.row_factory = sqlite3.Row
    yield conn, cfg_file
    conn.close()


def _setup_live_config():
    cfg = {
        **vulcan_service.DEFAULT_CONFIG,
        "enabled": True,
        "demo_mode": False,
        "session_expired": False,
        "last_error": "",
        "registered_device": {
            "rest_url": "https://lekcjaplus.vulcan.net.pl/warszawa/api",
            "fingerprint": "fp-test",
            "private_key": "pk-test",
            "pupil_id": 101,
            "unit_id": 202,
            "period_id": 303,
            "school_name": "TM1",
        },
    }
    vulcan_service.save_vulcan_config(cfg)
    return cfg


def test_db_schema_migrations_and_new_tables(v2_env):
    conn, _ = v2_env
    cur = conn.cursor()

    # Check new columns on school_exams
    cols = {row["name"] for row in cur.execute("PRAGMA table_info(school_exams)").fetchall()}
    assert {"vulcan_id", "source", "weight", "prep_lead_days"}.issubset(cols)

    # Check new vNext tables exist
    tables = {
        row["name"]
        for row in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    assert {"weekly_anchors", "day_overrides", "weekly_quotas", "study_sessions"}.issubset(tables)


def test_token_expired_not_swallowed_across_endpoints(v2_env, monkeypatch):
    """401 / token_expired dict from make_hebe_request must propagate and set session_expired=True."""
    conn, _ = v2_env
    _setup_live_config()

    # Case 1: token_expired on exams endpoint
    monkeypatch.setattr(
        vulcan_service,
        "make_hebe_request",
        lambda *args, **kwargs: {"error": "token_expired", "code": 401},
    )
    res1 = vulcan_service.sync_vulcan_data(client_date="2026-12-10", conn=conn)
    assert res1["status"] == "token_expired"
    cfg = vulcan_service.get_vulcan_config()
    assert cfg["session_expired"] is True
    assert cfg["last_error"] == "API DISCONNECTED: RECONNECT VULCAN"

    status = vulcan_service.get_vulcan_status()
    assert status["connected"] is False
    assert status["session_expired"] is True
    assert status["last_error"] == "API DISCONNECTED: RECONNECT VULCAN"
    assert status["is_stale"] is True

    # Case 2: exams succeeds with [], homework returns token_expired
    cfg["session_expired"] = False
    cfg["last_error"] = ""
    vulcan_service.save_vulcan_config(cfg)

    calls = iter([[], {"error": "token_expired", "code": 401}])
    monkeypatch.setattr(vulcan_service, "make_hebe_request", lambda *args, **kwargs: next(calls))
    res2 = vulcan_service.sync_vulcan_data(client_date="2026-12-10", conn=conn)
    assert res2["status"] == "token_expired"
    assert vulcan_service.get_vulcan_config()["session_expired"] is True

    # Case 3: exams & homework succeed, grades returns token_expired
    cfg["session_expired"] = False
    vulcan_service.save_vulcan_config(cfg)
    calls3 = iter([[], [], {"error": "token_expired", "code": 401}])
    monkeypatch.setattr(vulcan_service, "make_hebe_request", lambda *args, **kwargs: next(calls3))
    res3 = vulcan_service.sync_vulcan_data(client_date="2026-12-10", conn=conn)
    assert res3["status"] == "token_expired"
    assert any("RECONNECT VULCAN" in e["message"] for e in diagnostics.get_recent_errors())


def test_vulcan_id_reconciliation_reschedule_and_stale_deletion_preserves_manual(v2_env, monkeypatch):
    """Updating rescheduled exam updates in-place by vulcan_id; removing deletes source='vulcan' but keeps source='manual'."""
    conn, _ = v2_env
    _setup_live_config()

    # Add a manual exam that must NEVER be deleted by Vulcan sync
    manual = homework_service.create_manual_exam(
        subject="Fizyka",
        title="Sprawdzian: Optyka",
        exam_date="2026-12-22",
        scope="Soczewki",
        weight=3,
        conn=conn,
    )
    assert manual["source"] == "manual"

    # Initial live sync with two Vulcan exams
    initial_exams = [
        {
            "Id": 9001,
            "Subject": {"Name": "Matematyka rozszerzona"},
            "Type": "Sprawdzian",
            "Content": "Ciągi arytmetyczne",
            "DeadlineAt": "2026-12-18T00:00:00",
        },
        {
            "Key": "uuid-9002",
            "Subject": {"Name": "Język niemiecki"},
            "Type": "Kartkówka",
            "Content": "Czas przeszły Perfekt",
            "Deadline": {"Date": "2026-12-19"},
        },
    ]

    def _mock_seq(exams_list):
        seq = iter([exams_list, [], []])
        monkeypatch.setattr(vulcan_service, "make_hebe_request", lambda *a, **kw: next(seq))

    _mock_seq(initial_exams)
    res1 = vulcan_service.sync_vulcan_data(client_date="2026-12-10", conn=conn)
    assert res1["status"] == "synced"

    row_9001 = conn.execute("SELECT * FROM school_exams WHERE vulcan_id = '9001'").fetchone()
    assert row_9001 is not None
    assert row_9001["subject"] == "Matematyka"
    assert row_9001["exam_date"] == "2026-12-18"
    assert row_9001["weight"] == 3
    assert row_9001["prep_lead_days"] == 6
    assert row_9001["source"] == "vulcan"

    row_9002 = conn.execute("SELECT * FROM school_exams WHERE vulcan_id = 'uuid-9002'").fetchone()
    assert row_9002 is not None
    assert row_9002["weight"] == 2
    assert row_9002["prep_lead_days"] == 3

    # Second live sync: 9001 rescheduled to 2026-12-24 and renamed; uuid-9002 cancelled/removed
    updated_exams = [
        {
            "Id": 9001,
            "Subject": {"Name": "Matematyka rozszerzona"},
            "Type": "Praca klasowa",
            "Content": "Ciągi geometryczne i granice",
            "DeadlineAt": "2026-12-24T00:00:00",
        }
    ]
    _mock_seq(updated_exams)
    res2 = vulcan_service.sync_vulcan_data(client_date="2026-12-10", conn=conn)
    assert res2["status"] == "synced"

    # 9001 updated in place (same primary key id)
    after_9001 = conn.execute("SELECT * FROM school_exams WHERE vulcan_id = '9001'").fetchall()
    assert len(after_9001) == 1
    assert after_9001[0]["id"] == row_9001["id"]
    assert after_9001[0]["exam_date"] == "2026-12-24"
    assert "Ciągi geometryczne" in after_9001[0]["title"]

    # uuid-9002 deleted
    after_9002 = conn.execute("SELECT * FROM school_exams WHERE vulcan_id = 'uuid-9002'").fetchall()
    assert len(after_9002) == 0

    # Manual exam untouched
    after_manual = conn.execute("SELECT * FROM school_exams WHERE id = ?", (manual["id"],)).fetchone()
    assert after_manual is not None
    assert after_manual["source"] == "manual"
    assert after_manual["title"] == "Sprawdzian: Optyka"


def test_past_exams_auto_closed_on_sync(v2_env, monkeypatch):
    """Past exams (exam_date < today) are automatically marked completed = 1 on sync."""
    conn, _ = v2_env
    _setup_live_config()

    conn.execute(
        """
        INSERT INTO school_exams (subject, title, exam_date, scope, completed, source)
        VALUES ('Historia', 'Kartkówka: I Wojna', '2026-12-05', '', 0, 'manual'),
               ('Fizyka', 'Sprawdzian: Prąd', '2026-12-15', '', 0, 'manual')
        """
    )
    conn.commit()

    seq = iter([[], [], []])
    monkeypatch.setattr(vulcan_service, "make_hebe_request", lambda *a, **kw: next(seq))
    vulcan_service.sync_vulcan_data(client_date="2026-12-10", conn=conn)

    past_row = conn.execute("SELECT completed FROM school_exams WHERE title = 'Kartkówka: I Wojna'").fetchone()
    future_row = conn.execute("SELECT completed FROM school_exams WHERE title = 'Sprawdzian: Prąd'").fetchone()
    assert past_row["completed"] == 1
    assert future_row["completed"] == 0


def test_exam_title_cleaning_word_boundary_subject_norm_and_invalid_date_skip(v2_env, monkeypatch):
    """Titles strip newlines, avoid 40-char mid-word chop, normalize subjects, and skip missing dates."""
    conn, _ = v2_env
    _setup_live_config()

    raw_exams = [
        {
            "Id": 777,
            "Subject": {"Name": "Język angielski (grupa 2)"},
            "Type": "Test",
            "Content": "Vocabulary\r\nand\n   grammar   review   covering   conditionals   and   reported   speech   structures",
            "DeadlineAt": "2026-12-21T08:00:00",
        },
        {
            "Id": 778,
            "Subject": {"Name": "Matematyka"},
            "Type": "Kartkówka",
            "Content": "Missing date should be skipped",
            # No Deadline / DeadlineAt / DateAt
        },
        {
            "Id": 779,
            "Subject": {"Name": "Informatyka"},
            "Type": "Odpowiedź ustna",
            "Content": "Bad date",
            "DeadlineAt": "not-a-date",
        },
    ]
    raw_hw = [
        {
            "Subject": {"Name": "Język polski"},
            "Content": "Przeczytać\r\nrozdział\n  trzeci",
            "DeadlineAt": "2026-12-16",
        }
    ]
    seq = iter([raw_exams, raw_hw, []])
    monkeypatch.setattr(vulcan_service, "make_hebe_request", lambda *a, **kw: next(seq))

    res = vulcan_service.sync_vulcan_data(client_date="2026-12-10", conn=conn)
    assert res["status"] == "synced"

    # Malformed exams skipped
    assert conn.execute("SELECT COUNT(*) FROM school_exams WHERE vulcan_id IN ('778', '779')").fetchone()[0] == 0

    exam = conn.execute("SELECT * FROM school_exams WHERE vulcan_id = '777'").fetchone()
    assert exam is not None
    assert exam["subject"] == "Język Angielski"
    assert "\n" not in exam["title"] and "\r" not in exam["title"]
    assert "  " not in exam["title"]
    assert len(exam["title"]) > 40
    assert len(exam["title"]) <= 80
    # Verify word-boundary truncation didn't slice "structures" or "reported" mid-word
    body = exam["title"].removesuffix("...")
    full = "Test: Vocabulary and grammar review covering conditionals and reported speech structures"
    assert full.startswith(body)
    if len(body) < len(full):
        assert full[len(body)] == " "
    assert exam["weight"] == 3
    assert exam["prep_lead_days"] == 6

    hw = conn.execute("SELECT * FROM homework_items WHERE due_date = '2026-12-16'").fetchone()
    assert hw is not None
    assert hw["subject"] == "Język Polski"
    assert hw["title"] == "Przeczytać rozdział trzeci"


def test_manual_exam_crud_and_status_staleness(v2_env):
    """Manual Exam CRUD (create, update, list, delete) and get_vulcan_status staleness calculation."""
    conn, _ = v2_env

    future_d1 = (datetime.now() + timedelta(days=5)).strftime("%Y-%m-%d")
    future_d2 = (datetime.now() + timedelta(days=9)).strftime("%Y-%m-%d")

    created = homework_service.create_manual_exam(
        subject="matematyka rozszerzona",
        title="Sprawdzian: Pochodne",
        exam_date=future_d1,
        scope="Granice i pochodne",
        weight=3,
        conn=conn,
    )
    assert created["subject"] == "Matematyka"
    assert created["source"] == "manual"
    assert created["weight"] == 3
    assert created["prep_lead_days"] == 6

    updated = homework_service.update_exam(
        created["id"],
        subject="fizyka",
        title="Kartkówka: Termodynamika",
        exam_date=future_d2,
        weight=2,
        prep_lead_days=3,
        conn=conn,
    )
    assert updated["subject"] == "Fizyka"
    assert updated["title"] == "Kartkówka: Termodynamika"
    assert updated["exam_date"] == future_d2
    assert updated["weight"] == 2
    assert updated["prep_lead_days"] == 3

    listed = homework_service.list_exams(include_completed=False, conn=conn)
    assert len(listed) == 1
    assert listed[0]["id"] == created["id"]
    assert listed[0]["days_left"] >= 8

    # Mark completed and verify include_completed filter
    homework_service.update_exam(created["id"], completed=True, conn=conn)
    assert homework_service.list_exams(include_completed=False, conn=conn) == []
    assert len(homework_service.list_exams(include_completed=True, conn=conn)) == 1

    assert homework_service.delete_exam(created["id"], conn=conn) is True
    assert homework_service.delete_exam(created["id"], conn=conn) is False
    assert homework_service.list_exams(include_completed=True, conn=conn) == []

    # Check get_vulcan_status is_stale logic (>24h vs fresh)
    cfg = _setup_live_config()
    cfg["last_synced_at"] = (datetime.now() - timedelta(hours=25)).isoformat()
    vulcan_service.save_vulcan_config(cfg)
    st_stale = vulcan_service.get_vulcan_status()
    assert st_stale["connected"] is True
    assert st_stale["is_stale"] is True

    cfg["last_synced_at"] = (datetime.now() - timedelta(hours=1)).isoformat()
    vulcan_service.save_vulcan_config(cfg)
    st_fresh = vulcan_service.get_vulcan_status()
    assert st_fresh["connected"] is True
    assert st_fresh["is_stale"] is False


def test_fetch_live_payload_records_exception_in_diagnostics(v2_env, monkeypatch):
    """Exceptions inside _fetch_live_vulcan_payload are recorded via app.diagnostics.record_error."""
    conn, _ = v2_env
    _setup_live_config()

    def _boom(*args, **kwargs):
        raise RuntimeError("simulated network explosion")

    monkeypatch.setattr(vulcan_service, "make_hebe_request", _boom)
    res = vulcan_service.sync_vulcan_data(client_date="2026-12-10", conn=conn)
    assert res["status"] == "offline"
    recent = diagnostics.get_recent_errors()
    assert any("simulated network explosion" in e["message"] for e in recent)
