"""Capacity-first, reality-true deterministic execution planner (Harness vNext)."""

import sqlite3
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from app.db import get_connection
from app.services import week_service
from engine import grade_parser

WEEKDAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
DEFAULT_LEAD_BY_WEIGHT: Dict[int, int] = {3: 6, 2: 3, 1: 1}
MATH_MIN_PER_EX = 3
CATCHUP_UNIT_MINUTES = 30
MIN_BLOCK_MINUTES = 20


def _parse_hhmm(value: Optional[str]) -> Optional[int]:
    if not value or ":" not in str(value):
        return None
    try:
        h, m = str(value).strip()[:5].split(":")
        return int(h) * 60 + int(m)
    except Exception:
        return None


def _anchor_minutes(anchor: Dict[str, Any]) -> int:
    s, e = _parse_hhmm(anchor.get("start_time")), _parse_hhmm(anchor.get("end_time"))
    return (e - s) if (s is not None and e is not None and e > s) else 0


_DEFAULT_FIXED_BY_WEEKDAY: Dict[int, int] = {}
for _anc in week_service.DEFAULT_WEEKLY_ANCHORS:
    _wd = int(_anc["weekday"])
    _DEFAULT_FIXED_BY_WEEKDAY[_wd] = _DEFAULT_FIXED_BY_WEEKDAY.get(_wd, 0) + _anchor_minutes(_anc)


def _lookup_gpa(subject: str, subject_gpas: Optional[Dict[str, float]]) -> Optional[float]:
    if not subject_gpas:
        return None
    if subject in subject_gpas:
        return subject_gpas[subject]
    norm = grade_parser.normalize_subject_name(subject)
    if norm in subject_gpas:
        return subject_gpas[norm]
    low = norm.lower()
    return next((v for k, v in subject_gpas.items() if grade_parser.normalize_subject_name(k).lower() == low), None)


def _add_block(day: Dict[str, Any], category: str, title: str, minutes: int, subject: str, priority_level: int, reason: str = "", is_tum: bool = False, **extra: Any) -> None:
    mins = int(minutes)
    if mins <= 0:
        return
    block = {"category": category, "title": title, "minutes": mins, "subject": subject, "is_tum": is_tum, "priority_level": priority_level, "reason": reason}
    block.update({k: v for k, v in extra.items() if v is not None})
    day["blocks"].append(block)
    day["residual_min"] = max(0, day["residual_min"] - mins)


def compute_day_capacity(
    date_iso: str,
    anchors: List[Dict[str, Any]],
    override: Optional[Dict[str, Any]] = None,
    travel_window: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Computes realistic daily study minutes, max blocks, and mode flags."""
    clean_date = str(date_iso or "").strip()[:10]
    weekday = datetime.strptime(clean_date, "%Y-%m-%d").date().weekday()
    day_anchors = [a for a in (anchors or []) if int(a.get("weekday", -1)) == weekday]
    base_cap = week_service.DEFAULT_WEEKDAY_BASE_CAPACITY[weekday]

    ov = override or {}
    day_mode = (ov.get("day_mode") or "normal").strip().lower()
    if day_mode not in week_service.DAY_MODE_CAPACITIES:
        day_mode = "normal"

    ov_avail = ov.get("available_minutes")
    is_travel = bool(travel_window and travel_window.get("confirmed", True) and travel_window.get("type", "travel") == "travel")

    if ov_avail is not None:
        avail = max(0, int(ov_avail))
        reason = ov.get("note") or f"Custom capacity override ({day_mode}: {avail}m)"
    elif day_mode != "normal" and week_service.DAY_MODE_CAPACITIES[day_mode] is not None:
        avail = int(week_service.DAY_MODE_CAPACITIES[day_mode] or 0)
        reason = ov.get("note") or f"Day mode '{day_mode}' ({avail}m)"
    elif is_travel:
        avail = min(base_cap, 30)
        reason = f"Travel window '{travel_window.get('name', 'Away')}' ({avail}m maintenance)"
    else:
        fixed_min = sum(_anchor_minutes(a) for a in day_anchors if a.get("is_fixed", True))
        extra_fixed = max(0, fixed_min - _DEFAULT_FIXED_BY_WEEKDAY.get(weekday, 0))
        avail = max(0, base_cap - extra_fixed)
        b_from, b_until = _parse_hhmm(ov.get("blocked_from")), _parse_hhmm(ov.get("blocked_until"))
        if b_from is not None and b_until is not None and b_until > b_from:
            avail = max(0, avail - max(0, min(b_until, 1290) - max(b_from, 855)))
        reason = ov.get("note") or (f"Adjusted for +{extra_fixed}m extra anchors ({avail}m)" if extra_fixed > 0 else week_service.WEEKDAY_WINDOW_HINTS[weekday])

    is_friday_rule = weekday == 4 and day_mode != "exam_crunch"
    is_compromised = day_mode in ("outing", "party_late", "compromised", "rest") or is_travel or (ov_avail is not None and int(ov_avail) < base_cap)
    return {
        "date": clean_date,
        "weekday": weekday,
        "weekday_name": WEEKDAY_NAMES[weekday],
        "available_minutes": avail,
        "base_minutes": base_cap,
        "max_blocks": 1 if is_friday_rule else 3,
        "day_mode": day_mode,
        "is_compromised": is_compromised,
        "is_friday_rule": is_friday_rule,
        "capacity_reason": reason,
        "anchors": day_anchors,
        "focus_exam_id": ov.get("focus_exam_id"),
    }


def get_active_exams_for_date(
    date_iso: str,
    exams: List[Dict[str, Any]],
    subject_gpas: Optional[Dict[str, float]] = None,
) -> List[Dict[str, Any]]:
    """Filters incomplete exams where 0 <= days_left <= effective_lead_days and sorts by urgency."""
    target_dt = datetime.strptime(str(date_iso).strip()[:10], "%Y-%m-%d").date()
    active: List[Dict[str, Any]] = []

    for ex in exams or []:
        if ex.get("completed"):
            continue
        raw_date = str(ex.get("exam_date") or "").strip()[:10]
        try:
            days_left = (datetime.strptime(raw_date, "%Y-%m-%d").date() - target_dt).days
        except ValueError:
            continue
        if days_left < 0:
            continue

        weight = int(ex.get("weight") or 2)
        base_lead = int(ex["prep_lead_days"]) if ex.get("prep_lead_days") is not None else DEFAULT_LEAD_BY_WEIGHT.get(weight, 3)
        gpa = ex.get("subject_gpa") if ex.get("subject_gpa") is not None else _lookup_gpa(str(ex.get("subject") or ""), subject_gpas)
        effective_lead = base_lead + (1 if gpa is not None and gpa < 3.5 else 0)
        if days_left > effective_lead:
            continue

        gpa_risk = 35 if (gpa is not None and gpa < 3.0) else (20 if (gpa is not None and gpa < 3.5) else (10 if (gpa is not None and gpa < 4.0) else 0))
        urgency = weight * 30 + max(0, (8 - days_left) * 20) + gpa_risk
        enriched = dict(ex)
        enriched.update({"exam_date": raw_date, "weight": weight, "days_left": days_left, "effective_lead_days": effective_lead, "subject_gpa": gpa, "urgency_score": urgency})
        active.append(enriched)

    active.sort(key=lambda e: (-e["urgency_score"], e["days_left"], -e["weight"], int(e.get("id") or 0)))
    return active


def _safe_query(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    except sqlite3.Error:
        return []


def _load_subject_gpas(conn: sqlite3.Connection) -> Dict[str, float]:
    rows = _safe_query(conn, "SELECT subject, raw_input, numeric_value, weight, counts_in_average FROM tum_grade_entries")
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        subj = grade_parser.normalize_subject_name(r["subject"] or "")
        val = r["numeric_value"] if r["numeric_value"] is not None else grade_parser.parse_polish_grade(r["raw_input"] or "").get("numeric_value")
        grouped.setdefault(subj, []).append({"numeric_value": val, "weight": float(r["weight"] or 1.0), "counts_in_average": bool(r["counts_in_average"]) and val is not None})
    return {s: avg for s, entries in grouped.items() if (avg := grade_parser.calculate_subject_average(entries)) is not None}


def _load_planner_inputs(week_start: str, week_end: str, conn: sqlite3.Connection) -> Dict[str, Any]:
    exams = _safe_query(conn, "SELECT * FROM school_exams WHERE completed = 0 ORDER BY substr(trim(exam_date), 1, 10) ASC, id ASC")
    for d in exams:
        w = int(d.get("weight") or 2)
        if w == 3 and d.get("prep_lead_days") == 4:
            d["prep_lead_days"] = 6
        elif d.get("prep_lead_days") is None:
            d["prep_lead_days"] = DEFAULT_LEAD_BY_WEIGHT.get(w, 3)

    return {
        "anchors": week_service.get_weekly_anchors(conn=conn),
        "overrides": week_service.get_day_overrides_for_range(week_start, week_end, conn=conn),
        "quotas": week_service.get_weekly_quotas(week_start, conn=conn),
        "subject_gpas": _load_subject_gpas(conn),
        "exams": exams,
        "homework": _safe_query(conn, "SELECT * FROM homework_items WHERE completed = 0 AND substr(trim(due_date), 1, 10) >= ? AND substr(trim(due_date), 1, 10) <= ? ORDER BY substr(trim(due_date), 1, 10) ASC, priority DESC, id ASC", (week_start, week_end)),
        "deficits": _safe_query(conn, "SELECT * FROM material_deficit WHERE status IN ('active', 'open') ORDER BY CASE status WHEN 'active' THEN 0 ELSE 1 END, priority ASC, subject ASC, id ASC"),
        "travel_windows": _safe_query(conn, "SELECT * FROM travel_windows WHERE confirmed = 1 AND type = 'travel' AND start_date <= ? AND end_date >= ?", (week_end, week_start)),
    }


def _apply_exam_levels(day: Dict[str, Any], exams_by_id: Dict[int, Dict[str, Any]], active_exams: List[Dict[str, Any]]) -> None:
    avail = day["available_minutes"]
    day["active_exams"] = active_exams
    day["suppress_tum"] = day["day_mode"] == "exam_crunch"
    day["focus_reason"] = ""
    day["allows_math_slice"] = not day["is_friday_rule"]
    if avail <= 0:
        day["allows_math_slice"] = False
        return

    focus_id = day.get("focus_exam_id")
    if focus_id is not None and int(focus_id) in exams_by_id:
        ex = exams_by_id[int(focus_id)]
        alloc = min(avail, 45) if day["is_friday_rule"] else avail
        day["suppress_tum"] = True
        day["focus_reason"] = f"User Override: Studying for {ex['subject']}"
        day["allows_math_slice"] = False
        _add_block(day, "exam_defense", f"Exam Focus: {ex['subject']} — {ex['title']}", alloc, ex["subject"], 1, day["focus_reason"], exam_id=ex["id"])
        return

    if active_exams:
        primary = active_exams[0]
        day["suppress_tum"] = True
        day["focus_reason"] = f"Active Exam Defense: {primary['subject']} (T-{primary['days_left']})"
        is_crunch = primary["days_left"] <= 1 or day["day_mode"] == "exam_crunch"
        if day["is_friday_rule"] or is_crunch or avail < 60:
            alloc = min(avail, 45) if day["is_friday_rule"] else avail
            day["allows_math_slice"] = False
        else:
            alloc = max(45, int(round(avail * 0.65 / 5.0) * 5))
            alloc = min(alloc, avail - 15) if avail - alloc >= 15 else avail
            day["allows_math_slice"] = (avail - alloc) >= 15
        _add_block(day, "exam_defense", f"Exam Defense: {primary['subject']} — {primary['title']} (T-{primary['days_left']})", alloc, primary["subject"], 2, day["focus_reason"], exam_id=primary["id"])


def _allocate_math_homework(remaining_days: List[Dict[str, Any]], math_rem_ex: int) -> int:
    """Distributes Math Homework exercises (~3m/ex) across open non-Friday days (Friday last resort)."""
    if math_rem_ex <= 0:
        return 0
    min_req = 15 if math_rem_ex >= 5 else MATH_MIN_PER_EX
    pool = [d for d in remaining_days if not d["is_friday_rule"] and d.get("allows_math_slice", True) and len(d["blocks"]) < d["max_blocks"] and d["residual_min"] >= min_req]
    preferred = [d for d in pool if d["weekday"] in (1, 2, 3, 5)]
    target_pool = preferred if (len(preferred) >= 2 and sum(d["residual_min"] // MATH_MIN_PER_EX for d in preferred) >= math_rem_ex) else pool

    assigned: Dict[str, int] = {d["date"]: 0 for d in remaining_days}
    left = math_rem_ex

    if target_pool:
        weights = {d["date"]: d["residual_min"] * (1.0 if d["weekday"] in (1, 2, 3, 5) else 0.7) for d in target_pool}
        total_w = sum(weights.values()) or 1.0
        for d in sorted(target_pool, key=lambda x: (-weights[x["date"]], x["date"])):
            if left <= 0:
                break
            share = max(5 if left >= 5 else left, round(math_rem_ex * (weights[d["date"]] / total_w)))
            take = min(left, d["residual_min"] // MATH_MIN_PER_EX, share)
            assigned[d["date"]] += take
            left -= take
        if left > 0:
            for d in sorted(pool, key=lambda x: (-(x["residual_min"] // MATH_MIN_PER_EX - assigned[x["date"]]), x["date"])):
                if left <= 0:
                    break
                take = min(left, max(0, (d["residual_min"] // MATH_MIN_PER_EX) - assigned[d["date"]]))
                assigned[d["date"]] += take
                left -= take

    if left > 0:
        for d in remaining_days:
            if d["is_friday_rule"] and len(d["blocks"]) == 0 and d.get("allows_math_slice", True) and d["residual_min"] >= min_req and left > 0:
                take = min(left, min(d["residual_min"], 45) // MATH_MIN_PER_EX)
                assigned[d["date"]] += take
                left -= take

    for d in remaining_days:
        ex_count = assigned[d["date"]]
        if ex_count > 0:
            mins = min(d["residual_min"], ex_count * MATH_MIN_PER_EX)
            _add_block(d, "math_homework", f"Math Homework: {ex_count} exercises (~{mins}m)", mins, "Matematyka", 3, "Dedicated online math homework cadence", exercises=ex_count)
    return math_rem_ex - left


def _allocate_coding_homework_catchup_tum(
    remaining_days: List[Dict[str, Any]],
    coding_rem_min: int,
    catchup_rem_units: int,
    german_rem_min: int,
    deficits: List[Dict[str, Any]],
    homework_items: List[Dict[str, Any]],
) -> Dict[str, int]:
    scheduled_coding = scheduled_catchup = scheduled_german = unscheduled_hw_min = 0

    for d in remaining_days:
        if d["is_friday_rule"] and coding_rem_min > 0 and len(d["blocks"]) == 0 and d["residual_min"] >= MIN_BLOCK_MINUTES:
            mins = min(d["residual_min"], 45, coding_rem_min)
            _add_block(d, "coding_club", f"JetBrains Coding Club ({mins}m)", mins, "Informatyka", 4, "Friday light productive block (max 1)")
            coding_rem_min -= mins
            scheduled_coding += mins

    for hw in homework_items:
        due = str(hw.get("due_date") or "")[:10]
        cands = [d for d in remaining_days if not d["is_friday_rule"] and d["date"] <= due and len(d["blocks"]) < d["max_blocks"] and d["residual_min"] >= MIN_BLOCK_MINUTES]
        if cands:
            td = max(cands, key=lambda x: (x["residual_min"], x["date"]))
            _add_block(td, "homework", f"Homework: {hw['subject']} — {hw['title']}", min(td["residual_min"], 30), hw["subject"], 3, f"Due {due}", homework_id=hw.get("id"))
        else:
            unscheduled_hw_min += 25

    def _open_non_fri(min_req: int = MIN_BLOCK_MINUTES) -> List[Dict[str, Any]]:
        return [d for d in remaining_days if not d["is_friday_rule"] and len(d["blocks"]) < d["max_blocks"] and d["residual_min"] >= min_req]

    while coding_rem_min >= 15 and (open_d := _open_non_fri(15)):
        td = max(open_d, key=lambda x: (1 if x["weekday"] == 5 else 0, x["residual_min"]))
        mins = min(td["residual_min"], coding_rem_min, 60)
        _add_block(td, "coding_club", f"JetBrains Coding Club ({mins}m)", mins, "Informatyka", 4, "Weekly Coding Club quota")
        coding_rem_min -= mins
        scheduled_coding += mins

    deficit_idx = 0
    while catchup_rem_units > 0 and (open_d := _open_non_fri()):
        td = max(open_d, key=lambda x: (1 if x["residual_min"] >= CATCHUP_UNIT_MINUTES else 0, x["residual_min"]))
        mins = min(td["residual_min"], CATCHUP_UNIT_MINUTES)
        if deficits:
            df = deficits[deficit_idx % len(deficits)]
            deficit_idx += 1
            title, subj, df_id = f"Catch-Up Debt: {df['subject']} — {df['topic']}", df["subject"], df["id"]
        else:
            title, subj, df_id = "School Catch-Up Debt Unit", "School", None
        _add_block(td, "catchup_debt", title, mins, subj, 4, "Active material deficit repair", deficit_id=df_id)
        catchup_rem_units -= 1
        scheduled_catchup += 1

    for d in remaining_days:
        if d["suppress_tum"] or len(d["blocks"]) >= d["max_blocks"] or d["residual_min"] < 15:
            continue
        if german_rem_min >= 15:
            mins = min(d["residual_min"], 30, german_rem_min, 45 if d["is_friday_rule"] else 30)
            if mins >= 15:
                _add_block(d, "german", f"German A2->B2 Practice ({mins}m)", mins, "Język Niemiecki", 5, "TUM language requirement", is_tum=True)
                german_rem_min -= mins
                scheduled_german += mins

    for d in remaining_days:
        if d["suppress_tum"] or len(d["blocks"]) >= d["max_blocks"] or d["residual_min"] < MIN_BLOCK_MINUTES:
            continue
        mins = min(d["residual_min"], 45) if d["is_friday_rule"] else d["residual_min"]
        if mins >= MIN_BLOCK_MINUTES:
            _add_block(d, "tum", f"TUM Horizon: Matura Math R & CS Deep Work ({mins}m)", mins, "TUM Horizon", 5, "Unblocked capacity available for TUM acceleration", is_tum=True)

    return {
        "scheduled_coding_min": scheduled_coding,
        "unscheduled_coding_min": max(0, coding_rem_min),
        "scheduled_catchup_units": scheduled_catchup,
        "unscheduled_catchup_units": max(0, catchup_rem_units),
        "scheduled_german_min": scheduled_german,
        "unscheduled_german_min": max(0, german_rem_min),
        "unscheduled_hw_min": unscheduled_hw_min,
    }


def _build_week_summary(
    remaining_days: List[Dict[str, Any]],
    math_rem_ex: int,
    scheduled_math_ex: int,
    coding_rem_min: int,
    catchup_rem_units: int,
    german_rem_min: int,
    homework_count: int,
    alloc_stats: Dict[str, int],
) -> Dict[str, Any]:
    total_cap = sum(d["available_minutes"] for d in remaining_days)
    total_sched = sum(d["scheduled_minutes"] for d in remaining_days)
    exam_sched_min = sum(b["minutes"] for d in remaining_days for b in d["blocks"] if b["category"] == "exam_defense")
    total_required = exam_sched_min + math_rem_ex * MATH_MIN_PER_EX + coding_rem_min + catchup_rem_units * CATCHUP_UNIT_MINUTES + german_rem_min + homework_count * 25

    unscheduled_math_ex = max(0, math_rem_ex - scheduled_math_ex)
    candidates = [
        ("math_homework", f"Math Homework ({unscheduled_math_ex} exercises)", unscheduled_math_ex * MATH_MIN_PER_EX),
        ("coding_club", f"Coding Club ({alloc_stats['unscheduled_coding_min']}m)", alloc_stats["unscheduled_coding_min"]),
        ("catchup_debt", f"Catch-Up Debt ({alloc_stats['unscheduled_catchup_units']} units)", alloc_stats["unscheduled_catchup_units"] * CATCHUP_UNIT_MINUTES),
        ("german_vocab", f"German A2->B2 ({alloc_stats['unscheduled_german_min']}m)", alloc_stats["unscheduled_german_min"]),
        ("homework", "School Homework overflow", alloc_stats["unscheduled_hw_min"]),
    ]
    deferred_items = [{"key": k, "label": lbl, "minutes": mins} for k, lbl, mins in candidates if mins > 0]
    over_capacity = max(sum(i["minutes"] for i in deferred_items), total_required - total_cap, 0)

    if over_capacity > 0 and deferred_items:
        msg = f"Week is tight due to outings/tests — {', '.join(i['label'] for i in deferred_items)} automatically deferred."
    elif over_capacity > 0:
        msg = f"Week is over capacity by {over_capacity}m — lower-priority blocks trimmed."
    else:
        msg = "Week fits comfortably within realistic capacity."

    return {
        "total_remaining_capacity_min": total_cap,
        "total_remaining_required_min": total_required,
        "total_scheduled_min": total_sched,
        "scheduled_math_exercises": scheduled_math_ex,
        "remaining_math_exercises": math_rem_ex,
        "scheduled_coding_min": alloc_stats["scheduled_coding_min"],
        "scheduled_catchup_units": alloc_stats["scheduled_catchup_units"],
        "scheduled_german_min": alloc_stats["scheduled_german_min"],
        "scheduled_tum_min": sum(d["tum_minutes"] for d in remaining_days),
        "over_capacity_minutes": over_capacity,
        "is_over_capacity": over_capacity > 0,
        "deferred_items": deferred_items,
        "capacity_message": msg,
    }


def build_week_plan(target_date_iso: Optional[str] = None, conn: Optional[sqlite3.Connection] = None) -> Dict[str, Any]:
    """Builds a complete 7-day Monday..Sunday capacity-first execution plan with dynamic rebalancing."""
    close_conn = conn is None
    if conn is None:
        conn = get_connection()

    target_date = str(target_date_iso or datetime.now().strftime("%Y-%m-%d")).strip()[:10]
    week_start = week_service.get_week_start(target_date)
    start_dt = datetime.strptime(week_start, "%Y-%m-%d").date()
    week_end = (start_dt + timedelta(days=6)).strftime("%Y-%m-%d")

    inputs = _load_planner_inputs(week_start, week_end, conn)
    exams_by_id = {int(ex["id"]): ex for ex in inputs["exams"] if ex.get("id") is not None}

    days: List[Dict[str, Any]] = []
    for offset in range(7):
        d_iso = (start_dt + timedelta(days=offset)).strftime("%Y-%m-%d")
        ov = inputs["overrides"].get(d_iso)
        tw = next((w for w in inputs["travel_windows"] if str(w.get("start_date", ""))[:10] <= d_iso <= str(w.get("end_date", ""))[:10]), None)
        cap = compute_day_capacity(d_iso, inputs["anchors"], ov, travel_window=tw)
        cap.update({"override": ov, "blocks": [], "residual_min": cap["available_minutes"], "active_exams": [], "suppress_tum": cap["day_mode"] == "exam_crunch", "focus_reason": "", "allows_math_slice": not cap["is_friday_rule"], "is_past": d_iso < target_date})
        days.append(cap)

    remaining_days = [d for d in days if not d["is_past"]]
    for d in remaining_days:
        _apply_exam_levels(d, exams_by_id, get_active_exams_for_date(d["date"], inputs["exams"], inputs["subject_gpas"]))

    quota_map = {q["key"]: q for q in inputs["quotas"]}
    math_rem_ex = quota_map.get("math_homework", {}).get("remaining_amount", 0)
    coding_rem_min = quota_map.get("coding_club", {}).get("remaining_amount", 0)
    catchup_rem_units = quota_map.get("catchup_debt", {}).get("remaining_amount", 0)
    german_rem_min = quota_map.get("german_vocab", {}).get("remaining_amount", 0)

    scheduled_math_ex = _allocate_math_homework(remaining_days, math_rem_ex)
    alloc_stats = _allocate_coding_homework_catchup_tum(remaining_days, coding_rem_min, catchup_rem_units, german_rem_min, inputs["deficits"], inputs["homework"])

    for d in days:
        d["scheduled_minutes"] = sum(b["minutes"] for b in d["blocks"])
        d["remaining_minutes"] = max(0, d["available_minutes"] - d["scheduled_minutes"])
        d["math_exercises"] = sum(int(b.get("exercises") or 0) for b in d["blocks"])
        d["tum_minutes"] = sum(b["minutes"] for b in d["blocks"] if b.get("is_tum"))

    summary = _build_week_summary(remaining_days, math_rem_ex, scheduled_math_ex, coding_rem_min, catchup_rem_units, german_rem_min, len(inputs["homework"]), alloc_stats)
    if close_conn:
        conn.close()

    return {"target_date": target_date, "week_start": week_start, "week_end": week_end, "days": days, "quotas": inputs["quotas"], "summary": summary}


def build_today_plan(target_date_iso: Optional[str] = None, conn: Optional[sqlite3.Connection] = None) -> Dict[str, Any]:
    """Extracts today's plan from build_week_plan enriched with deficits, exams, quotas, and logs."""
    close_conn = conn is None
    if conn is None:
        conn = get_connection()

    target_date = str(target_date_iso or datetime.now().strftime("%Y-%m-%d")).strip()[:10]
    week_plan = build_week_plan(target_date, conn=conn)
    today_day = next((d for d in week_plan["days"] if d["date"] == target_date), week_plan["days"][0])
    inputs = _load_planner_inputs(week_plan["week_start"], week_plan["week_end"], conn)
    logged_sessions = week_service.get_study_sessions(target_date, target_date, conn=conn)

    if close_conn:
        conn.close()

    return {
        **today_day,
        "week_start": week_plan["week_start"],
        "week_end": week_plan["week_end"],
        "upcoming_exams": inputs["exams"],
        "active_deficits": inputs["deficits"],
        "weekly_quotas": week_plan["quotas"],
        "logged_sessions": logged_sessions,
        "logged_minutes": sum(int(s.get("minutes") or 0) for s in logged_sessions),
        "week_summary": week_plan["summary"],
    }
