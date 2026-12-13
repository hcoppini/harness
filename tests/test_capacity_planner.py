"""Comprehensive tests for Harness vNext week_service & capacity_planner."""

import sqlite3
import pytest

from app.db import init_db
from app.services import homework_service, leveling_service, week_service
from engine import capacity_planner


@pytest.fixture
def test_db(tmp_path):
    """Creates an isolated temporary SQLite database for testing."""
    db_file = tmp_path / "test_capacity_harness.db"
    init_db(db_file)
    conn = sqlite3.connect(str(db_file))
    conn.row_factory = sqlite3.Row
    yield conn
    conn.close()


# ---------------------------------------------------------------------------
# 1. week_service CRUD, seeding, overrides, quotas, and study_sessions
# ---------------------------------------------------------------------------


def test_weekly_anchors_smart_seeding_and_crud(test_db):
    anchors = week_service.get_weekly_anchors(conn=test_db)
    assert len(anchors) == len(week_service.DEFAULT_WEEKLY_ANCHORS)

    # Friday reality anchor exists
    friday = [a for a in anchors if a["weekday"] == 4]
    assert any("Rest, Movie & Late Sleep" in a["title"] for a in friday)
    assert any("Liceum" in a["title"] for a in friday)

    # Upsert custom anchor on Tuesday
    added = week_service.upsert_anchor(
        weekday=1,
        start_time="16:30",
        end_time="17:00",
        title="Dentist Checkup",
        category="personal",
        is_fixed=True,
        conn=test_db,
    )
    assert added["id"]
    assert added["weekday"] == 1

    # Update existing anchor
    updated = week_service.upsert_anchor(
        weekday=1,
        start_time="16:30",
        end_time="17:15",
        title="Dentist Checkup Updated",
        category="personal",
        is_fixed=True,
        anchor_id=added["id"],
        conn=test_db,
    )
    assert updated["title"] == "Dentist Checkup Updated"
    assert updated["end_time"] == "17:15"

    # Delete anchor
    assert week_service.delete_anchor(added["id"], conn=test_db) is True
    assert week_service.delete_anchor(added["id"], conn=test_db) is False

    # Reset restores exact default set
    reset = week_service.reset_default_anchors(conn=test_db)
    assert len(reset) == len(week_service.DEFAULT_WEEKLY_ANCHORS)


def test_day_overrides_and_focus_exam_preserves_mode(test_db):
    ov = week_service.set_day_override(
        "2026-12-17",
        day_mode="outing",
        note="Friend birthday dinner",
        conn=test_db,
    )
    assert ov["day_mode"] == "outing"
    assert ov["focus_exam_id"] is None

    # 1-click focus exam preserves existing day_mode='outing'
    ov2 = week_service.set_study_focus_exam("2026-12-17", 42, conn=test_db)
    assert ov2 is not None
    assert ov2["day_mode"] == "outing"
    assert ov2["focus_exam_id"] == 42

    # Clearing focus exam preserves day_mode
    ov3 = week_service.set_study_focus_exam("2026-12-17", None, conn=test_db)
    assert ov3 is not None
    assert ov3["day_mode"] == "outing"
    assert ov3["focus_exam_id"] is None

    assert week_service.clear_day_override("2026-12-17", conn=test_db) is True
    assert week_service.get_day_override("2026-12-17", conn=test_db) is None


def test_weekly_quotas_and_study_sessions(test_db):
    # Wednesday 2026-12-16 resolves to Monday 2026-12-14
    quotas = week_service.get_weekly_quotas("2026-12-16", conn=test_db)
    assert len(quotas) == 4
    by_key = {q["key"]: q for q in quotas}
    assert by_key["math_homework"]["target_amount"] == 40
    assert by_key["coding_club"]["target_amount"] == 60
    assert by_key["catchup_debt"]["target_amount"] == 2
    assert by_key["german_vocab"]["target_amount"] == 60

    q_after = week_service.update_quota_progress("2026-12-14", "math_homework", delta=12, conn=test_db)
    assert q_after["completed_amount"] == 12
    assert q_after["remaining_amount"] == 28

    q_abs = week_service.update_quota_progress("2026-12-14", "math_homework", completed_amount=20, target_amount=45, conn=test_db)
    assert q_abs["completed_amount"] == 20
    assert q_abs["target_amount"] == 45
    assert q_abs["remaining_amount"] == 25

    sess = week_service.log_study_session(
        date_iso="2026-12-15",
        category="math_homework",
        title="Online Math Set #1",
        minutes=30,
        subject="Matematyka",
        conn=test_db,
    )
    assert sess["minutes"] == 30
    logs = week_service.get_study_sessions("2026-12-14", "2026-12-20", conn=test_db)
    assert len(logs) == 1
    assert logs[0]["title"] == "Online Math Set #1"


# ---------------------------------------------------------------------------
# 2. Pure engine helpers: compute_day_capacity & get_active_exams_for_date
# ---------------------------------------------------------------------------


def test_compute_day_capacity_presets_and_extra_anchors(test_db):
    anchors = week_service.get_weekly_anchors(conn=test_db)

    # Normal Tuesday = 90m, 3 blocks
    tue = capacity_planner.compute_day_capacity("2026-12-15", anchors, override=None)
    assert tue["available_minutes"] == 90
    assert tue["max_blocks"] == 3
    assert tue["is_compromised"] is False

    # Normal Friday = 45m, 1 block
    fri = capacity_planner.compute_day_capacity("2026-12-18", anchors, override=None)
    assert fri["available_minutes"] == 45
    assert fri["max_blocks"] == 1
    assert fri["is_friday_rule"] is True

    # Friday exam_crunch = 135m, 3 blocks
    fri_crunch = capacity_planner.compute_day_capacity(
        "2026-12-18", anchors, override={"day_mode": "exam_crunch"}
    )
    assert fri_crunch["available_minutes"] == 135
    assert fri_crunch["max_blocks"] == 3
    assert fri_crunch["is_friday_rule"] is False

    # Presets
    assert capacity_planner.compute_day_capacity("2026-12-15", anchors, {"day_mode": "outing"})["available_minutes"] == 30
    assert capacity_planner.compute_day_capacity("2026-12-15", anchors, {"day_mode": "party_late"})["available_minutes"] == 20
    assert capacity_planner.compute_day_capacity("2026-12-15", anchors, {"day_mode": "compromised"})["available_minutes"] == 25
    assert capacity_planner.compute_day_capacity("2026-12-15", anchors, {"day_mode": "rest"})["available_minutes"] == 0

    # Explicit available_minutes beats preset
    custom = capacity_planner.compute_day_capacity(
        "2026-12-15", anchors, {"day_mode": "outing", "available_minutes": 50}
    )
    assert custom["available_minutes"] == 50

    # Extra fixed anchor reduces base capacity
    extra_anchors = anchors + [{
        "id": "extra_tue",
        "weekday": 1,
        "start_time": "16:00",
        "end_time": "16:30",
        "title": "Extra Errand",
        "category": "chore",
        "is_fixed": True,
    }]
    tue_adj = capacity_planner.compute_day_capacity("2026-12-15", extra_anchors, override=None)
    assert tue_adj["available_minutes"] == 60


def test_active_exams_lead_days_and_gpa_boost():
    exams = [
        {"id": 1, "subject": "Fizyka", "title": "Sprawdzian Termodynamika", "exam_date": "2026-12-21", "weight": 3, "completed": False},
        {"id": 2, "subject": "Historia", "title": "Kartkówka", "exam_date": "2026-12-18", "weight": 2, "completed": False},
        {"id": 3, "subject": "Biologia", "title": "Wejściówka", "exam_date": "2026-12-17", "weight": 1, "completed": False},
    ]
    # On 2026-12-14:
    # - Fizyka is 7 days away (base lead 6 for w=3 -> excluded normally, INCLUDED if GPA < 3.5 gives +1 = 7!)
    # - Historia is 4 days away (base lead 3 for w=2 -> excluded unless GPA < 3.5)
    # - Biologia is 3 days away (base lead 1 for w=1 -> excluded)
    none_active = capacity_planner.get_active_exams_for_date("2026-12-14", exams, {"Fizyka": 4.2})
    assert none_active == []

    with_low_gpa = capacity_planner.get_active_exams_for_date("2026-12-14", exams, {"Fizyka": 3.2})
    assert len(with_low_gpa) == 1
    assert with_low_gpa[0]["subject"] == "Fizyka"
    assert with_low_gpa[0]["effective_lead_days"] == 7


# ---------------------------------------------------------------------------
# 3. Required Core Scenarios (1 through 5)
# ---------------------------------------------------------------------------


def test_1_test_over_tum_priority_sprawdzian_5_days_away(test_db):
    """Sprawdzian (weight=3) 5 days away schedules Exam Defense and ZERO TUM blocks."""
    today = "2026-12-14"  # Monday
    exam_date = "2026-12-19"  # Saturday (5 days away)
    homework_service.create_manual_exam(
        subject="Matematyka",
        title="Sprawdzian Trygonometria",
        exam_date=exam_date,
        scope="Tożsamości i równania",
        weight=3,
        conn=test_db,
    )

    plan = capacity_planner.build_today_plan(today, conn=test_db)
    assert plan["suppress_tum"] is True
    assert any(b["category"] == "exam_defense" for b in plan["blocks"])
    assert not any(b.get("is_tum") or b["category"] in ("tum", "german") for b in plan["blocks"])

    # Also check Tuesday (2026-12-15, 4 days away, 90m): Exam Defense + zero TUM
    week_plan = capacity_planner.build_week_plan(today, conn=test_db)
    tuesday = next(d for d in week_plan["days"] if d["date"] == "2026-12-15")
    assert tuesday["suppress_tum"] is True
    assert any(b["category"] == "exam_defense" for b in tuesday["blocks"])
    assert tuesday["tum_minutes"] == 0


def test_2_user_override_focus_exam_replaces_all_blocks_zero_tum(test_db):
    """Setting focus_exam_id replaces all study blocks with that exam and zero TUM blocks."""
    today = "2026-12-15"  # Tuesday (90m)
    # Exam is 12 days away (outside lead window) — user override still activates it!
    ex = homework_service.create_manual_exam(
        subject="Fizyka",
        title="Sprawdzian Elektrostatyka",
        exam_date="2026-12-27",
        weight=3,
        conn=test_db,
    )
    week_service.set_study_focus_exam(today, ex["id"], conn=test_db)

    plan = capacity_planner.build_today_plan(today, conn=test_db)
    assert plan["suppress_tum"] is True
    assert "User Override: Studying for Fizyka" in plan["focus_reason"]
    assert len(plan["blocks"]) == 1
    assert plan["blocks"][0]["category"] == "exam_defense"
    assert plan["blocks"][0]["exam_id"] == ex["id"]
    assert plan["blocks"][0]["minutes"] == 90
    assert plan["tum_minutes"] == 0


def test_3_friday_reality_max_one_light_block_never_double_stacked(test_db):
    """Friday defaults to max 1 light productive block (<=45m) and never stacks Math + Coding."""
    week_plan = capacity_planner.build_week_plan("2026-12-14", conn=test_db)
    friday = next(d for d in week_plan["days"] if d["weekday"] == 4)

    assert friday["available_minutes"] == 45
    assert friday["max_blocks"] == 1
    assert len(friday["blocks"]) <= 1
    assert friday["scheduled_minutes"] <= 45

    categories = {b["category"] for b in friday["blocks"]}
    assert not ({"math_homework", "coding_club"}.issubset(categories))
    assert categories == {"coding_club"}


def test_4_dynamic_week_rebalancing_on_thursday_outing_and_full_rest(test_db):
    """Blocking Thursday redistributes Math Homework exercises; blocking whole week flags over_capacity."""
    # Baseline from Thursday 2026-12-17 with 20 math exercises remaining
    week_service.update_quota_progress("2026-12-14", "math_homework", completed_amount=20, conn=test_db)

    # Mark Thursday as 'rest' (0m) -> Thursday's exercises redistribute to Saturday/Sunday
    week_service.set_day_override("2026-12-17", day_mode="rest", note="Family event", conn=test_db)
    plan_rest_thu = capacity_planner.build_week_plan("2026-12-17", conn=test_db)
    thu = next(d for d in plan_rest_thu["days"] if d["date"] == "2026-12-17")
    sat = next(d for d in plan_rest_thu["days"] if d["date"] == "2026-12-19")
    sun = next(d for d in plan_rest_thu["days"] if d["date"] == "2026-12-20")

    assert thu["available_minutes"] == 0
    assert thu["blocks"] == []
    assert plan_rest_thu["summary"]["scheduled_math_exercises"] == 20
    assert sat["math_exercises"] + sun["math_exercises"] == 20

    # Mark Thursday as 'outing' (30m) across full-week view
    week_service.set_day_override("2026-12-17", day_mode="outing", note="Outing", conn=test_db)
    plan_outing_thu = capacity_planner.build_week_plan("2026-12-14", conn=test_db)
    assert plan_outing_thu["summary"]["scheduled_math_exercises"] == 20

    # Now block ALL remaining days Thu..Sun as 'rest' (0m) -> over_capacity_minutes > 0
    for d_iso in ("2026-12-17", "2026-12-18", "2026-12-19", "2026-12-20"):
        week_service.set_day_override(d_iso, day_mode="rest", conn=test_db)

    blocked_plan = capacity_planner.build_week_plan("2026-12-17", conn=test_db)
    assert blocked_plan["summary"]["is_over_capacity"] is True
    assert blocked_plan["summary"]["over_capacity_minutes"] > 0
    assert len(blocked_plan["summary"]["deferred_items"]) > 0
    assert "deferred" in blocked_plan["summary"]["capacity_message"].lower()


def test_5_catchup_debt_integration_in_plans(test_db):
    """Active/open material_deficit items appear in study plans when capacity allows."""
    leveling_service.add_material_deficit(
        subject="Informatyka",
        topic="C++ Loops & Euclidean Algorithm",
        priority=1,
        item_id="def_test_cpp",
        conn=test_db,
    )
    # Mark active so it ranks at top
    test_db.execute("UPDATE material_deficit SET status = 'active' WHERE id = 'def_test_cpp'")
    test_db.commit()

    week_plan = capacity_planner.build_week_plan("2026-12-14", conn=test_db)
    catchup_blocks = [
        b for d in week_plan["days"] for b in d["blocks"] if b["category"] == "catchup_debt"
    ]
    assert len(catchup_blocks) >= 1
    assert any(b.get("deficit_id") == "def_test_cpp" for b in catchup_blocks)

    # Also verify build_today_plan on Tuesday (90m open) includes active_deficits
    week_service.log_study_session(
        date_iso="2026-12-15",
        category="catchup_debt",
        title="C++ Loops Warmup",
        minutes=20,
        subject="Informatyka",
        deficit_id="def_test_cpp",
        conn=test_db,
    )
    today_plan = capacity_planner.build_today_plan("2026-12-15", conn=test_db)
    assert len(today_plan["active_deficits"]) >= 1
    assert today_plan["active_deficits"][0]["id"] == "def_test_cpp"
    assert today_plan["logged_minutes"] == 20
    assert len(today_plan["logged_sessions"]) == 1


def test_tum_horizon_and_urgency_sorting(test_db):
    """Unblocked week schedules TUM Horizon; multiple exams sort by weight + proximity + GPA risk."""
    # Unblocked week -> TUM Horizon scheduled when capacity remains
    open_week = capacity_planner.build_week_plan("2026-12-14", conn=test_db)
    assert open_week["summary"]["scheduled_tum_min"] > 0
    assert open_week["summary"]["is_over_capacity"] is False

    # Urgency sorting: weight=3 closer/low GPA ranks above weight=1
    exams = [
        {"id": 1, "subject": "Biologia", "title": "Wejściówka", "exam_date": "2026-12-15", "weight": 1, "completed": False},
        {"id": 2, "subject": "Matematyka", "title": "Sprawdzian", "exam_date": "2026-12-16", "weight": 3, "completed": False},
    ]
    ranked = capacity_planner.get_active_exams_for_date("2026-12-14", exams, {"Matematyka": 3.2, "Biologia": 5.0})
    assert [e["id"] for e in ranked] == [2, 1]

    # Blocked window & travel window reduce capacity honestly
    anchors = week_service.get_weekly_anchors(conn=test_db)
    blocked = capacity_planner.compute_day_capacity(
        "2026-12-15", anchors, override={"day_mode": "normal", "blocked_from": "15:00", "blocked_until": "16:00"}
    )
    assert blocked["available_minutes"] == 30

    travel = capacity_planner.compute_day_capacity(
        "2026-12-15", anchors, travel_window={"name": "Berlin", "type": "travel", "confirmed": True}
    )
    assert travel["available_minutes"] == 30
    assert travel["is_compromised"] is True

