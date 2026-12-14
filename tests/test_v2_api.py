"""Integration tests for Harness vNext REST API (/api/v2/*)."""

import shutil
import pytest

from app.db import DEFAULT_DB_PATH, init_db
from app.services import jetbrains_service, sync_service, tum_service, vulcan_service
import server
from server import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    test_db = tmp_path / "test_v2.db"
    test_data = tmp_path / "data"
    test_data.mkdir(parents=True, exist_ok=True)
    init_db(test_db)

    src_data = DEFAULT_DB_PATH.parent
    if src_data.exists():
        for jf in src_data.glob("*.json"):
            shutil.copy2(jf, test_data / jf.name)

    monkeypatch.setenv("HARNESS_DB_PATH", str(test_db))
    monkeypatch.setattr("app.db.DEFAULT_DB_PATH", test_db)
    monkeypatch.setattr(sync_service, "DATA_DIR", test_data)
    monkeypatch.setattr(sync_service, "CONFIG_FILE", test_data / "sync_config.json")
    monkeypatch.setattr(server, "DATA_DIR", test_data)
    monkeypatch.setattr(tum_service, "DATA_DIR", test_data)
    monkeypatch.setattr(vulcan_service, "CONFIG_FILE", test_data / "vulcan_config.json")
    monkeypatch.setattr(jetbrains_service, "TRACKER_FILE", test_data / "jetbrains_tracker.json")

    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


def test_v2_auth_enforced_when_api_key_set(client, monkeypatch):
    monkeypatch.setenv("HARNESS_API_KEY", "v2-secret-key")
    assert client.get("/api/v2/today?date=2026-12-15").status_code == 401
    assert client.post("/api/v2/day-override", json={"date": "2026-12-15", "day_mode": "rest"}).status_code == 401
    ok = client.get("/api/v2/today?date=2026-12-15", headers={"X-Harness-Key": "v2-secret-key"})
    assert ok.status_code == 200


def test_v2_today_and_week_endpoints(client):
    res_today = client.get("/api/v2/today?date=2026-12-15")
    assert res_today.status_code == 200
    today = res_today.get_json()
    assert today["date"] == "2026-12-15"
    assert today["available_minutes"] == 90
    assert "blocks" in today
    assert "vulcan_status" in today
    assert "weekly_quotas" in today

    res_week = client.get("/api/v2/week?date=2026-12-15")
    assert res_week.status_code == 200
    week = res_week.get_json()
    assert week["week_start"] == "2026-12-14"
    assert week["week_end"] == "2026-12-20"
    assert len(week["days"]) == 7
    assert len(week["quotas"]) == 4


def test_v2_day_override_live_rebalance_and_clear(client):
    # Leave 20 math exercises remaining in week of 2026-12-14
    q_res = client.post(
        "/api/v2/quotas/progress",
        json={"week_start": "2026-12-14", "key": "math_homework", "completed_amount": 20},
    )
    assert q_res.status_code == 200
    assert q_res.get_json()["quota"]["remaining_amount"] == 20

    # Mark Thursday 2026-12-17 as rest (0m) -> exercises rebalance to Sat/Sun in single round-trip
    ov_res = client.post(
        "/api/v2/day-override",
        json={"date": "2026-12-17", "day_mode": "rest", "note": "Out all day"},
    )
    assert ov_res.status_code == 200
    rebalanced = ov_res.get_json()
    days_by_date = {d["date"]: d for d in rebalanced["days"]}
    assert days_by_date["2026-12-17"]["available_minutes"] == 0
    assert days_by_date["2026-12-17"]["blocks"] == []
    assert days_by_date["2026-12-19"]["math_exercises"] + days_by_date["2026-12-20"]["math_exercises"] == 20
    assert rebalanced["summary"]["scheduled_math_exercises"] == 20

    # Clear override -> Thursday returns to 90m
    clr_res = client.post(
        "/api/v2/day-override",
        json={"date": "2026-12-17", "clear": True},
    )
    assert clr_res.status_code == 200
    cleared_days = {d["date"]: d for d in clr_res.get_json()["days"]}
    assert cleared_days["2026-12-17"]["available_minutes"] == 90


def test_v2_focus_exam_suppresses_tum_and_clears(client):
    ex_res = client.post(
        "/api/v2/exams",
        json={
            "subject": "Fizyka",
            "title": "Sprawdzian Elektrostatyka",
            "exam_date": "2026-12-28",
            "scope": "Prawo Coulomba",
            "weight": 3,
        },
    )
    assert ex_res.status_code == 201
    exam_id = ex_res.get_json()["exam"]["id"]

    # Set focus exam on Tuesday 2026-12-15 -> TUM suppressed, single exam_defense block
    focus_res = client.post(
        "/api/v2/focus-exam",
        json={"date": "2026-12-15", "exam_id": exam_id},
    )
    assert focus_res.status_code == 200
    focused = focus_res.get_json()
    assert focused["suppress_tum"] is True
    assert focused["tum_minutes"] == 0
    assert len(focused["blocks"]) == 1
    assert focused["blocks"][0]["category"] == "exam_defense"
    assert focused["blocks"][0]["exam_id"] == exam_id

    # Clear focus exam -> TUM blocks return when capacity allows
    clear_res = client.post(
        "/api/v2/focus-exam",
        json={"date": "2026-12-15", "exam_id": None},
    )
    assert clear_res.status_code == 200
    restored = clear_res.get_json()
    assert restored["suppress_tum"] is False
    assert restored["tum_minutes"] > 0


def test_v2_anchors_crud_and_reset(client):
    get_res = client.get("/api/v2/anchors")
    assert get_res.status_code == 200
    initial_count = len(get_res.get_json()["anchors"])
    assert initial_count > 0

    add_res = client.post(
        "/api/v2/anchors",
        json={
            "weekday": 1,
            "start_time": "16:30",
            "end_time": "17:00",
            "title": "Physiotherapy",
            "category": "health",
            "is_fixed": True,
        },
    )
    assert add_res.status_code == 201
    anchor_id = add_res.get_json()["anchor"]["id"]
    assert len(add_res.get_json()["anchors"]) == initial_count + 1

    del_res = client.delete(f"/api/v2/anchors/{anchor_id}")
    assert del_res.status_code == 200
    assert del_res.get_json()["success"] is True

    reset_res = client.post("/api/v2/anchors/reset")
    assert reset_res.status_code == 200
    assert len(reset_res.get_json()["anchors"]) == initial_count


def test_v2_exams_crud_sync_and_connect(client):
    # Create
    create_res = client.post(
        "/api/v2/exams",
        json={
            "subject": "Matematyka",
            "title": "Kartkowka Ciagi",
            "exam_date": "2026-12-19",
            "scope": "Ciag arytmetyczny",
            "weight": 2,
        },
    )
    assert create_res.status_code == 201
    exam = create_res.get_json()["exam"]
    exam_id = exam["id"]
    assert exam["source"] == "manual"

    # List
    list_res = client.get("/api/v2/exams")
    assert list_res.status_code == 200
    assert any(e["id"] == exam_id for e in list_res.get_json()["exams"])

    # Patch
    patch_res = client.patch(
        f"/api/v2/exams/{exam_id}",
        json={"title": "Sprawdzian Ciagi", "weight": 3, "scope": "Arytmetyczny i geometryczny"},
    )
    assert patch_res.status_code == 200
    patched = patch_res.get_json()["exam"]
    assert patched["title"] == "Sprawdzian Ciagi"
    assert patched["weight"] == 3

    # Sync
    sync_res = client.post("/api/v2/exams/sync", json={"date": "2026-12-15"})
    assert sync_res.status_code == 200
    sync_data = sync_res.get_json()
    assert "sync_result" in sync_data
    assert "vulcan_status" in sync_data

    # Connect validation (empty token -> 400)
    bad_conn = client.post("/api/v2/exams/connect", json={"token": ""})
    assert bad_conn.status_code == 400

    # Delete
    del_res = client.delete(f"/api/v2/exams/{exam_id}")
    assert del_res.status_code == 200
    assert del_res.get_json()["success"] is True
    assert client.delete(f"/api/v2/exams/{exam_id}").status_code == 404


def test_v2_catchup_crud_and_jetbrains(client):
    # Create deficit
    post_res = client.post(
        "/api/v2/catchup",
        json={
            "subject": "Informatyka",
            "topic": "Rekurencja i dziel i zwyciezaj",
            "priority": 1,
            "source_note": "Lab gap",
            "status": "active",
        },
    )
    assert post_res.status_code == 201
    item = post_res.get_json()["item"]
    deficit_id = item["id"]
    assert item["status"] == "active"

    # Get catchup
    get_res = client.get("/api/v2/catchup")
    assert get_res.status_code == 200
    body = get_res.get_json()
    assert any(d["id"] == deficit_id for d in body["deficits"])
    assert "jetbrains" in body

    # Patch status -> resolved
    patch_res = client.patch(f"/api/v2/catchup/{deficit_id}", json={"status": "resolved"})
    assert patch_res.status_code == 200
    assert patch_res.get_json()["item"]["status"] == "resolved"
    assert patch_res.get_json()["item"]["mastered"] is True

    # JetBrains backlog decrement + study session log
    initial_behind = body["jetbrains"]["topics_behind"]
    jb_res = client.post(
        "/api/v2/catchup/jetbrains",
        json={"delta_topics": -1, "log_minutes": 30, "date": "2026-12-15"},
    )
    assert jb_res.status_code == 200
    jb_data = jb_res.get_json()
    assert jb_data["jetbrains"]["topics_behind"] == max(0, initial_behind - 1)
    assert jb_data["session"]["minutes"] == 30
    assert jb_data["updated_quota"]["completed_amount"] == 30

    # Delete deficit
    del_res = client.delete(f"/api/v2/catchup/{deficit_id}")
    assert del_res.status_code == 200
    assert del_res.get_json()["success"] is True


def test_v2_quotas_study_sessions_and_tum_scoreboard(client):
    # Log study session + increment math quota
    sess_res = client.post(
        "/api/v2/study-sessions",
        json={
            "date": "2026-12-15",
            "category": "math_homework",
            "title": "Klaczkow Zbior 4.1-4.10",
            "minutes": 45,
            "subject": "Matematyka",
            "exercises": 15,
        },
    )
    assert sess_res.status_code == 201
    sess_data = sess_res.get_json()
    assert sess_data["updated_quota"]["completed_amount"] == 15
    assert sess_data["today_plan"]["logged_minutes"] == 45

    # Add open catch-up deficit
    client.post(
        "/api/v2/catchup",
        json={"subject": "Fizyka", "topic": "Praca i energia", "priority": 1},
    )

    # Update TUM scoreboard with real grade entry, matura mock, and German B1 progress
    upd_res = client.post(
        "/api/v2/tum/update",
        json={
            "date": "2026-12-15",
            "grade_entry": {
                "subject": "Matematyka",
                "semester": 1,
                "raw_input": "5+",
                "weight": 2.0,
                "category": "Sprawdzian",
                "description": "Trygonometria",
                "date": "2026-12-15",
            },
            "language_level": "B1",
            "status": "in_progress",
        },
    )
    assert upd_res.status_code == 200

    tum_res = client.get("/api/v2/tum?date=2026-12-15")
    assert tum_res.status_code == 200
    tum = tum_res.get_json()
    assert tum["bavarian_score"] is not None
    assert tum["stage1_points"] is not None
    assert tum["subject_gpas"]["Matematyka"] == 5.5
    assert tum["open_catchup_debt_count"] >= 1
    assert tum["weekly_study_minutes"] == 45
    assert tum["weekly_study_hours"] == 0.75
    assert "B1" in tum["german_readiness"]["in_progress_levels"]
    assert tum["matura_readiness"]["math_r"] is not None

    # Update Matura mock score and verify reflection
    math_r_id = tum["matura_readiness"]["math_r"]["id"]
    upd_matura = client.post(
        "/api/v2/tum/update",
        json={"date": "2026-12-15", "matura_id": math_r_id, "current_mock_percentage": 84.0},
    )
    assert upd_matura.status_code == 200
    assert upd_matura.get_json()["matura_readiness"]["math_r"]["current_mock_percentage"] == 84.0


def test_v2_heatmap_levels_streak_and_recent_sessions(client):
    sessions = [
        {"date": "2026-12-12", "category": "german_vocab", "title": "Vocab 20m", "minutes": 20},
        {"date": "2026-12-13", "category": "math_homework", "title": "Math 45m", "minutes": 45},
        {"date": "2026-12-14", "category": "coding_club", "title": "Club 75m", "minutes": 75},
        {"date": "2026-12-15", "category": "exam_defense", "title": "Mock 130m", "minutes": 130},
    ]
    for s in sessions:
        res = client.post("/api/v2/study-sessions", json=s)
        assert res.status_code == 201

    hm_res = client.get("/api/v2/heatmap?days=10&end_date=2026-12-15")
    assert hm_res.status_code == 200
    hm = hm_res.get_json()
    assert len(hm["days"]) == 10
    by_date = {d["date"]: d for d in hm["days"]}
    assert by_date["2026-12-11"]["level"] == 0
    assert by_date["2026-12-12"]["level"] == 1
    assert by_date["2026-12-13"]["level"] == 2
    assert by_date["2026-12-14"]["level"] == 3
    assert by_date["2026-12-15"]["level"] == 4
    assert by_date["2026-12-15"]["sessions"] == 1
    assert hm["streak"] >= 4
    assert hm["active_days"] >= 4
    assert hm["total_minutes"] >= 270
    assert len(hm["recent_sessions"]) == 4

    assert client.get("/api/v2/heatmap?days=0").status_code == 400
    assert client.get("/api/v2/heatmap?end_date=not-a-date").status_code == 400


def test_v2_triage_inbox_and_exam_actions(client):
    # Create an overdue exam and an upcoming exam
    ex1 = client.post(
        "/api/v2/exams",
        json={"subject": "Matematyka", "title": "Overdue 1", "exam_date": "2026-12-10", "weight": 3},
    ).get_json()["exam"]
    ex2 = client.post(
        "/api/v2/exams",
        json={"subject": "Fizyka", "title": "Overdue 2", "exam_date": "2026-12-11", "weight": 2},
    ).get_json()["exam"]
    client.post(
        "/api/v2/exams",
        json={"subject": "Chemia", "title": "Future Exam", "exam_date": "2026-12-20", "weight": 2},
    )

    # Create an open catchup deficit and a resolved one
    def_open = client.post(
        "/api/v2/catchup",
        json={"subject": "Fizyka", "topic": "Termodynamika", "priority": 2, "status": "open"},
    ).get_json()["item"]
    client.post(
        "/api/v2/catchup",
        json={"subject": "Chemia", "topic": "Stechiometria", "priority": 3, "status": "resolved"},
    )

    # Querying >14 days after creation surfaces stale open deficits + overdue exams
    triage_res = client.get("/api/v2/triage?date=2030-01-15")
    assert triage_res.status_code == 200
    triage = triage_res.get_json()
    overdue_ids = {e["id"] for e in triage["overdue_exams"]}
    assert ex1["id"] in overdue_ids
    assert ex2["id"] in overdue_ids
    assert all(e["exam_date"] < "2030-01-15" for e in triage["overdue_exams"])
    stale_ids = {d["id"] for d in triage["stale_deficits"]}
    assert def_open["id"] in stale_ids
    assert all(d["status"] in ("open", "active") for d in triage["stale_deficits"])

    # Move ex1 into current week (relative to 2026-12-15)
    mv_res = client.post(
        f"/api/v2/triage/exam/{ex1['id']}",
        json={"action": "move_to_week", "target_date": "2026-12-18", "date": "2026-12-15"},
    )
    assert mv_res.status_code == 200
    mv_data = mv_res.get_json()
    assert mv_data["exam"]["exam_date"] == "2026-12-18"
    assert all(e["id"] != ex1["id"] for e in mv_data["triage"]["overdue_exams"])

    # Mark ex2 done
    done_res = client.post(
        f"/api/v2/triage/exam/{ex2['id']}",
        json={"action": "done", "date": "2026-12-15"},
    )
    assert done_res.status_code == 200
    assert done_res.get_json()["exam"]["completed"] is True
    assert all(e["id"] != ex2["id"] for e in done_res.get_json()["triage"]["overdue_exams"])

    # Archive ex1
    arch_res = client.post(
        f"/api/v2/triage/exam/{ex1['id']}",
        json={"action": "archive", "date": "2026-12-15"},
    )
    assert arch_res.status_code == 200
    assert arch_res.get_json()["exam"]["completed"] is True

    # Validation & 404
    assert client.post(f"/api/v2/triage/exam/{ex1['id']}", json={"action": "invalid"}).status_code == 400
    assert client.post("/api/v2/triage/exam/999999", json={"action": "done"}).status_code == 404


def test_v2_exceptions_preview_and_apply(client):
    # Validation errors
    assert client.post("/api/v2/exceptions/preview", json={"start_date": "2026-12-14", "end_date": "2026-12-15", "kind": "unknown"}).status_code == 400
    assert client.post("/api/v2/exceptions/preview", json={"start_date": "2026-12-16", "end_date": "2026-12-14", "kind": "sick"}).status_code == 400

    # Mon 2026-12-14 (30m) + Tue 2026-12-15 (90m) -> 120m paused
    prev_res = client.post(
        "/api/v2/exceptions/preview",
        json={
            "start_date": "2026-12-14",
            "end_date": "2026-12-15",
            "kind": "holiday",
            "note": "Family trip",
        },
    )
    assert prev_res.status_code == 200
    prev = prev_res.get_json()
    assert prev["day_mode"] == "rest"
    assert prev["paused_minutes"] == 120
    assert len(prev["affected_days"]) == 2
    assert sum(r["added_minutes"] for r in prev["redistribution"]) == 120
    assert all(r["new_capacity"] <= 135 for r in prev["redistribution"])

    # Apply with redistribution
    app_res = client.post(
        "/api/v2/exceptions/apply",
        json={
            "start_date": "2026-12-14",
            "end_date": "2026-12-15",
            "kind": "holiday",
            "note": "Family trip",
            "redistribute": True,
        },
    )
    assert app_res.status_code == 200
    applied = app_res.get_json()
    assert applied["applied"] is True
    week_days = {d["date"]: d for d in applied["week_plan"]["days"]}
    assert week_days["2026-12-14"]["available_minutes"] == 0
    assert week_days["2026-12-15"]["available_minutes"] == 0
    for r in applied["redistribution"]:
        if r["date"] in week_days:
            assert week_days[r["date"]]["available_minutes"] == r["new_capacity"]


def test_v2_delete_study_session_undo(client):
    create_res = client.post(
        "/api/v2/study-sessions",
        json={
            "date": "2026-12-13",
            "category": "exam_defense",
            "title": "Exam Defense: Matematyka",
            "minutes": 30,
            "subject": "Matematyka",
        },
    )
    assert create_res.status_code == 201
    session_id = create_res.get_json()["session"]["id"]

    del_res = client.delete(f"/api/v2/study-sessions/{session_id}")
    assert del_res.status_code == 200
    body = del_res.get_json()
    assert body["deleted"]["id"] == session_id
    assert body["today_plan"]["logged_minutes"] == 0

    missing_res = client.delete(f"/api/v2/study-sessions/{session_id}")
    assert missing_res.status_code == 404
