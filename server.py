"""
Harness Executive OS - REST API & Mobile Companion Server
Enables real-time cross-device sync between iPhone PWA and Desktop Application.
Deployable on Render, Railway, Fly.io, or run locally via Cloudflare Tunnel.
"""

import hmac
import os
import threading
os.environ["HARNESS_SERVER"] = "1"
import json
from datetime import datetime, timedelta
from pathlib import Path
from flask import Flask, request, jsonify, send_from_directory, send_file

# Initialize SQLite database on launch
from app.db import init_db, ensure_db_and_data_files, get_connection
from app.api import HarnessAPI
from app.diagnostics import record_error, record_sync_result
from app.services import (
    sync_service,
    week_service,
    homework_service,
    vulcan_service,
    leveling_service,
    jetbrains_service,
    tum_service,
)
from engine import capacity_planner

# Ensure data directory, templates and DB exist before syncing
try:
    ensure_db_and_data_files()
    init_db()
except Exception as exc:
    record_error("server", "Database initialization failed on startup", exc)

# Preload state from Supabase on startup if configured (skip during test suite execution)
if not os.environ.get("PYTEST_CURRENT_TEST") and not os.environ.get("TESTING") and not os.environ.get("PYTEST_VERSION"):
    try:
        sync_service.sync_all()
        record_sync_result(True)
    except Exception as exc:
        record_sync_result(False, str(exc))
        record_error("server", "Startup Supabase sync failed", exc)

if not os.environ.get("PYTEST_CURRENT_TEST") and not os.environ.get("TESTING") and not os.environ.get("PYTEST_VERSION"):
    try:
        from app.services import vulcan_service
        vulcan_service.auto_sync_vulcan_if_needed()
        vulcan_service.start_vulcan_daily_scheduler()
    except Exception as exc:
        record_error("server", "Startup Vulcan scheduler failed", exc)

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"

# Strict allowlist for publicly readable static JSON files under /data/
PUBLIC_DATA_FILES = {
    "schedules.json",
    "metro_roadmap.json",
    "school_timetable.json",
    "gym_routines.json",
    "easy_links.json",
    "operating_mode.json",
    "travel_windows.json",
}

# Methods that touch local desktop OS resources and must never execute on hosted servers
DESKTOP_ONLY_RPC_METHODS = {
    "launch_kill_item",
    "open_external_url",
    "setup_windows_scheduled_sync",
}

app = Flask(__name__, static_folder=None)

_SYNC_TIMER_LOCK = threading.Lock()
_BG_SYNC_TIMER = None


def _schedule_background_sync(delay_seconds: float = 1.5) -> None:
    """Debounces cloud sync onto a non-blocking daemon thread so HTTP writes never stall."""
    global _BG_SYNC_TIMER
    if app.config.get("TESTING") or os.environ.get("PYTEST_CURRENT_TEST"):
        return

    def _run_sync() -> None:
        try:
            sync_service.sync_all()
            record_sync_result(True)
        except Exception as exc:
            record_sync_result(False, str(exc))
            record_error("sync", "Background sync failed", exc)

    if os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"):
        # Serverless functions freeze background threads after response; run immediately with error capture
        _run_sync()
        return

    with _SYNC_TIMER_LOCK:
        if _BG_SYNC_TIMER is not None:
            try:
                _BG_SYNC_TIMER.cancel()
            except Exception:
                pass
        timer = threading.Timer(delay_seconds, _run_sync)
        timer.daemon = True
        _BG_SYNC_TIMER = timer
        timer.start()


def _is_headless_or_hosted() -> bool:
    return bool(
        os.environ.get("VERCEL")
        or os.environ.get("VERCEL_ENV")
        or os.environ.get("HARNESS_HEADLESS") == "1"
    )


# --------------------------------------------------------------------------
# Security, Auth & CORS Middleware
# --------------------------------------------------------------------------
@app.before_request
def enforce_api_key_auth():
    """Enforces X-Harness-Key / Bearer token auth on /api/* when HARNESS_API_KEY is configured."""
    if request.method == "OPTIONS":
        return None
    if not request.path.startswith("/api/") or request.path == "/api/health":
        return None
    expected_key = (os.environ.get("HARNESS_API_KEY") or "").strip()
    if not expected_key:
        return None

    provided = (request.headers.get("X-Harness-Key") or "").strip()
    if not provided:
        auth_header = (request.headers.get("Authorization") or "").strip()
        if auth_header.lower().startswith("bearer "):
            provided = auth_header[7:].strip()

    if not provided or not hmac.compare_digest(provided, expected_key):
        return jsonify({"error": "Unauthorized: invalid or missing X-Harness-Key", "status": "error"}), 401
    return None


@app.after_request
def add_cors_headers(response):
    allowed_env = (os.environ.get("HARNESS_ALLOWED_ORIGINS") or "").strip()
    origin = request.headers.get("Origin", "")
    if allowed_env:
        allowed_list = [o.strip() for o in allowed_env.split(",") if o.strip()]
        if origin and origin in allowed_list:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Vary"] = "Origin"
    else:
        response.headers["Access-Control-Allow-Origin"] = origin or "*"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization, X-Harness-Key"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, OPTIONS"
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response

@app.route("/api/<path:path>", methods=["OPTIONS"])
def api_options(path):
    return jsonify({"status": "ok"}), 200

# --------------------------------------------------------------------------
# Static & PWA Routes (Single Canonical Root UI Tree)
# --------------------------------------------------------------------------
@app.route("/")
def index():
    resp = send_file(BASE_DIR / "index.html")
    resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    return resp

@app.route("/mobile")
@app.route("/mobile/")
def mobile_index():
    resp = send_file(BASE_DIR / "index.html")
    resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    return resp

@app.route("/manifest.json")
def pwa_manifest():
    if (BASE_DIR / "manifest.json").exists():
        return send_file(BASE_DIR / "manifest.json", mimetype="application/manifest+json")
    return jsonify({
        "name": "HARNESS // Executive OS",
        "short_name": "Harness",
        "description": "Executive OS & Personal Execution Tracker for TUM Heilbronn Aspirants",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#FFFFFF",
        "theme_color": "#FFFFFF"
    })

@app.route("/apple-touch-icon.png")
def apple_touch_icon():
    if (BASE_DIR / "apple-touch-icon.png").exists():
        return send_file(BASE_DIR / "apple-touch-icon.png", mimetype="image/png")
    if (BASE_DIR / "favicon.png").exists():
        return send_file(BASE_DIR / "favicon.png", mimetype="image/png")
    return "", 404

@app.route("/icon-192.png")
def icon_192():
    if (BASE_DIR / "icon-192.png").exists():
        return send_file(BASE_DIR / "icon-192.png", mimetype="image/png")
    return "", 404

@app.route("/icon-512.png")
def icon_512():
    if (BASE_DIR / "icon-512.png").exists():
        return send_file(BASE_DIR / "icon-512.png", mimetype="image/png")
    return "", 404

@app.route("/sw.js")
def service_worker():
    if (BASE_DIR / "sw.js").exists():
        resp = send_file(BASE_DIR / "sw.js", mimetype="application/javascript")
        resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate, max-age=0"
        resp.headers["Pragma"] = "no-cache"
        resp.headers["Expires"] = "0"
        return resp
    return "", 404

@app.route("/mobile/<path:filename>")
def mobile_static(filename):
    # Prevent reading sensitive files via /mobile/data/...
    norm = filename.replace("\\", "/").lstrip("/")
    if norm.startswith("data/") or norm.endswith((".db", ".log")) or "config" in norm.lower():
        return jsonify({"error": "Access denied"}), 403
    if (BASE_DIR / filename).exists():
        return send_from_directory(BASE_DIR, filename)
    if (BASE_DIR / "favicon.png").exists():
        return send_file(BASE_DIR / "favicon.png")
    return jsonify({"status": "redirected"}), 200

@app.route("/css/<path:filename>")
def css_static(filename):
    return send_from_directory(BASE_DIR / "css", filename)

@app.route("/js/<path:filename>")
def js_static(filename):
    return send_from_directory(BASE_DIR / "js", filename)

@app.route("/data/<path:filename>")
def data_static(filename):
    # Strictly allowlist public static JSON files; never expose SQLite DBs or credential configs
    clean_name = Path(filename).name
    if filename != clean_name or clean_name not in PUBLIC_DATA_FILES:
        return jsonify({"error": "Access denied"}), 403
    if (DATA_DIR / clean_name).exists():
        return send_from_directory(DATA_DIR, clean_name)
    return jsonify({"error": "File not found"}), 404

@app.route("/favicon.png")
def favicon_png():
    if (BASE_DIR / "favicon.png").exists():
        return send_file(BASE_DIR / "favicon.png", mimetype="image/png")
    return "", 404

@app.route("/favicon.ico")
def favicon_ico():
    if (BASE_DIR / "favicon.ico").exists():
        return send_file(BASE_DIR / "favicon.ico", mimetype="image/x-icon")
    return "", 404

# --------------------------------------------------------------------------
# REST API Endpoints
# --------------------------------------------------------------------------
api = HarnessAPI()

@app.route("/api/health", methods=["GET"])
def health_check():
    return jsonify({
        "status": "healthy",
        "service": "Harness Executive OS",
        "timestamp": datetime.now().isoformat()
    })

@app.route("/api/health/diagnostics", methods=["GET"])
def health_diagnostics():
    return jsonify(api.get_system_diagnostics()), 200

@app.route("/api/leveling/rebase", methods=["POST"])
def leveling_rebase():
    payload = request.get_json(silent=True) or {}
    res = api.rebase_to_today(
        baseline_date=payload.get("baseline_date"),
        active_station_id=payload.get("active_station_id"),
    )
    return jsonify(res), 200

@app.route("/api/leveling/deficit", methods=["GET", "POST"])
def leveling_deficit():
    if request.method == "POST":
        payload = request.get_json(silent=True) or {}
        if not payload.get("subject") or not payload.get("topic"):
            return jsonify({"error": "subject and topic are required"}), 400
        item = api.add_material_deficit(
            subject=payload["subject"],
            topic=payload["topic"],
            priority=int(payload.get("priority", 2)),
            source_note=payload.get("source_note", ""),
        )
        return jsonify(item), 200
    status = request.args.get("status")
    return jsonify(api.get_material_deficit(status=status)), 200

@app.route("/api/leveling/deficit/<item_id>/toggle", methods=["POST"])
def leveling_deficit_toggle(item_id):
    return jsonify(api.toggle_material_deficit(item_id)), 200

# --------------------------------------------------------------------------
# Universal RPC Bridge (For Web Browsers & Cloud Deployments)
# --------------------------------------------------------------------------
@app.route("/api/rpc/<method_name>", methods=["GET", "POST"])
def rpc_dispatcher(method_name):
    """
    Universal RPC dispatcher that dynamically invokes HarnessAPI methods.
    Allows web browsers on Render/Railway/localhost to use the exact same
    API contract as desktop PyWebView.
    """
    if not hasattr(api, method_name) or method_name.startswith("_"):
        return jsonify({"error": f"Method '{method_name}' not found on HarnessAPI", "status": "error"}), 404

    if _is_headless_or_hosted() and method_name in DESKTOP_ONLY_RPC_METHODS:
        return jsonify({"error": f"Method '{method_name}' is disabled in headless/hosted server mode", "status": "error"}), 403

    if request.method == "POST":
        payload = request.get_json(silent=True) or {}
        args = payload.get("args", [])
        kwargs = payload.get("kwargs", {})
    else:
        args = []
        kwargs = dict(request.args)

    if not isinstance(args, list):
        args = [args]
    if not isinstance(kwargs, dict):
        kwargs = {}

    try:
        if (
            not app.config.get("TESTING")
            and (os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"))
            and method_name in {"get_dashboard", "get_today", "get_upcoming_exams", "get_upcoming_homework"}
        ):
            try:
                sync_service.ensure_fresh_academic_sync()
            except Exception as exc:
                record_error("server", f"Pre-read academic sync failed for {method_name}", exc)

        method = getattr(api, method_name)
        result = method(*args, **kwargs)

        # If write mutation, trigger debounced non-blocking background sync to Supabase
        if any(method_name.startswith(p) for p in ["add_", "toggle_", "delete_", "update_", "save_", "log_", "rollover_", "import_", "quick_", "rebase_"]):
            _schedule_background_sync()

        return jsonify({"result": result, "status": "ok"}), 200
    except Exception as e:
        record_error("rpc", f"RPC call '{method_name}' failed", e)
        return jsonify({"error": str(e), "status": "error"}), 500

# --------------------------------------------------------------------------
# Direct Cross-Device Sync Endpoints (Local Executable <-> Web Server)
# --------------------------------------------------------------------------
@app.route("/api/sync/conflicts", methods=["GET"])
def sync_conflicts_endpoint():
    return jsonify(api.get_pending_conflicts()), 200

@app.route("/api/sync/resolve_conflict", methods=["POST"])
def sync_resolve_conflict_endpoint():
    payload = request.get_json(silent=True) or {}
    conflict_id = payload.get("conflict_id")
    resolution = payload.get("resolution", "remote")
    if not conflict_id:
        return jsonify({"error": "conflict_id is required"}), 400
    res = api.resolve_sync_conflict(conflict_id, resolution_choice=resolution)
    return jsonify(res), 200

@app.route("/api/sync/status", methods=["GET"])
def sync_status_endpoint():
    return jsonify(api.get_sync_status())

@app.route("/api/sync/exchange", methods=["POST"])
def sync_exchange_endpoint():
    """
    Accepts local payload from desktop executable or client, merges it into the server database,
    and returns latest merged state for all entities in a single atomic transaction.
    """
    payload = request.get_json(silent=True) or {}
    client_data = payload.get("data") if ("data" in payload and isinstance(payload.get("data"), dict)) else payload
    from app.db import get_connection, DATA_DIR
    conn = get_connection()
    synced_count = 0
    try:
        cursor = conn.cursor()

        # 1. Merge Tasks
        for t in client_data.get("tasks", []):
            t_id = t.get("id")
            if not t_id:
                continue
            cursor.execute("SELECT id, completed FROM tasks WHERE id = ?", (t_id,))
            loc = cursor.fetchone()
            comp = 1 if t.get("completed") else 0
            if not loc:
                cursor.execute(
                    """
                    INSERT OR REPLACE INTO tasks (id, title, category, is_tum, completed, date, rollover_count, created_at, completed_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        t_id,
                        t.get("title", ""),
                        t.get("category", "personal"),
                        1 if t.get("is_tum") else 0,
                        comp,
                        t.get("date", datetime.now().strftime("%Y-%m-%d")),
                        t.get("rollover_count", 0),
                        t.get("created_at"),
                        t.get("completed_at"),
                    ),
                )
                synced_count += 1
            elif loc["completed"] != comp:
                cursor.execute("UPDATE tasks SET completed = ? WHERE id = ?", (comp, t_id))
                synced_count += 1

        # 2. Merge Daily Logs
        for dl in client_data.get("daily_logs", []):
            dt = dl.get("date")
            if not dt:
                continue
            cursor.execute("SELECT * FROM daily_logs WHERE date = ?", (dt,))
            loc = cursor.fetchone()
            rem_updated = dl.get("updated_at") or ""
            if not loc:
                cursor.execute(
                    """
                    INSERT OR REPLACE INTO daily_logs
                    (date, scratchpad, wake_time, sleep_time, reflection_worked, reflection_slipped, reflection_tomorrow, completed_blocks, completed_exercises, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        dt,
                        dl.get("scratchpad", "") or "",
                        dl.get("wake_time", "") or "",
                        dl.get("sleep_time", "") or "",
                        dl.get("reflection_worked", "") or "",
                        dl.get("reflection_slipped", "") or "",
                        dl.get("reflection_tomorrow", "") or "",
                        dl.get("completed_blocks", "") or "",
                        dl.get("completed_exercises", "") or "",
                        rem_updated or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    ),
                )
                synced_count += 1
            else:
                loc_dict = dict(loc)
                loc_updated = loc_dict.get("updated_at") or ""

                if rem_updated and loc_updated and rem_updated != loc_updated:
                    if rem_updated > loc_updated:
                        merged_b = dl.get("completed_blocks", "") or ""
                        merged_e = dl.get("completed_exercises", "") or ""
                        sp = dl.get("scratchpad") if dl.get("scratchpad") is not None else (loc_dict.get("scratchpad") or "")
                        rw = dl.get("reflection_worked") or loc_dict.get("reflection_worked") or ""
                        rs = dl.get("reflection_slipped") or loc_dict.get("reflection_slipped") or ""
                        rt = dl.get("reflection_tomorrow") or loc_dict.get("reflection_tomorrow") or ""
                        wt = dl.get("wake_time") or loc_dict.get("wake_time") or ""
                        st = dl.get("sleep_time") or loc_dict.get("sleep_time") or ""
                        target_updated = rem_updated
                    else:
                        merged_b = loc_dict.get("completed_blocks", "") or ""
                        merged_e = loc_dict.get("completed_exercises", "") or ""
                        sp = loc_dict.get("scratchpad") or dl.get("scratchpad") or ""
                        rw = loc_dict.get("reflection_worked") or dl.get("reflection_worked") or ""
                        rs = loc_dict.get("reflection_slipped") or dl.get("reflection_slipped") or ""
                        rt = loc_dict.get("reflection_tomorrow") or dl.get("reflection_tomorrow") or ""
                        wt = loc_dict.get("wake_time") or dl.get("wake_time") or ""
                        st = loc_dict.get("sleep_time") or dl.get("sleep_time") or ""
                        target_updated = loc_updated
                else:
                    loc_b = set(filter(None, (loc_dict.get("completed_blocks") or "").split(",")))
                    rem_b = set(filter(None, (dl.get("completed_blocks") or "").split(",")))
                    merged_b = ",".join(sorted(loc_b.union(rem_b)))

                    loc_e = set(filter(None, (loc_dict.get("completed_exercises") or "").split(",")))
                    rem_e = set(filter(None, (dl.get("completed_exercises") or "").split(",")))
                    merged_e = ",".join(sorted(loc_e.union(rem_e)))

                    sp = dl.get("scratchpad") if len(dl.get("scratchpad") or "") >= len(loc_dict.get("scratchpad") or "") else loc_dict.get("scratchpad")
                    rw = dl.get("reflection_worked") if len(dl.get("reflection_worked", "") or "") >= len(loc_dict.get("reflection_worked", "") or "") else loc_dict.get("reflection_worked", "")
                    rs = dl.get("reflection_slipped") if len(dl.get("reflection_slipped", "") or "") >= len(loc_dict.get("reflection_slipped", "") or "") else loc_dict.get("reflection_slipped", "")
                    rt = dl.get("reflection_tomorrow") if len(dl.get("reflection_tomorrow", "") or "") >= len(loc_dict.get("reflection_tomorrow", "") or "") else loc_dict.get("reflection_tomorrow", "")
                    wt = dl.get("wake_time") or loc_dict.get("wake_time") or ""
                    st = dl.get("sleep_time") or loc_dict.get("sleep_time") or ""
                    target_updated = rem_updated or loc_updated or datetime.now().strftime("%Y-%m-%d %H:%M:%S")

                if (
                    merged_b != loc_dict.get("completed_blocks", "")
                    or merged_e != loc_dict.get("completed_exercises", "")
                    or sp != loc_dict.get("scratchpad", "")
                    or rw != loc_dict.get("reflection_worked", "")
                    or rs != loc_dict.get("reflection_slipped", "")
                    or rt != loc_dict.get("reflection_tomorrow", "")
                    or wt != loc_dict.get("wake_time", "")
                    or st != loc_dict.get("sleep_time", "")
                ):
                    cursor.execute(
                        """
                        UPDATE daily_logs SET
                            completed_blocks = ?, completed_exercises = ?, scratchpad = ?,
                            reflection_worked = ?, reflection_slipped = ?, reflection_tomorrow = ?,
                            wake_time = ?, sleep_time = ?, updated_at = ?
                        WHERE date = ?
                        """,
                        (merged_b, merged_e, sp, rw, rs, rt, wt, st, target_updated, dt),
                    )
                    synced_count += 1

        # 3. Merge Kill List Items
        for kl in client_data.get("kill_list_items", []):
            k_id = kl.get("id")
            if not k_id:
                continue
            k_comp = 1 if kl.get("completed") else 0
            cursor.execute("SELECT id, completed FROM kill_list_items WHERE id = ?", (k_id,))
            loc = cursor.fetchone()
            if not loc:
                cursor.execute(
                    """
                    INSERT OR REPLACE INTO kill_list_items
                    (id, date, category, title, action_type, target_path, target_spec, station_deliverable_id, completed)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        k_id,
                        kl.get("date", ""),
                        kl.get("category", "General"),
                        kl.get("title", ""),
                        kl.get("action_type", "url"),
                        kl.get("target_path", ""),
                        kl.get("target_spec", ""),
                        kl.get("station_deliverable_id"),
                        k_comp,
                    ),
                )
                synced_count += 1
            elif loc["completed"] != k_comp:
                cursor.execute("UPDATE kill_list_items SET completed = ? WHERE id = ?", (k_comp, k_id))
                synced_count += 1

        # 4. Merge Station Deliverable Progress
        for sdp in client_data.get("station_deliverable_progress", []):
            d_id = sdp.get("deliverable_id")
            if not d_id:
                continue
            rem_count = sdp.get("completed_count", 0)
            rem_done = 1 if sdp.get("is_completed") else 0
            cursor.execute("SELECT deliverable_id, completed_count, is_completed, total_required FROM station_deliverable_progress WHERE deliverable_id = ?", (d_id,))
            loc = cursor.fetchone()
            if not loc:
                cursor.execute(
                    """
                    INSERT OR REPLACE INTO station_deliverable_progress
                    (deliverable_id, station_id, stream, title, total_required, completed_count, unit_label, is_completed)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        d_id,
                        sdp.get("station_id", "sep-2026"),
                        sdp.get("stream", "code"),
                        sdp.get("title", ""),
                        sdp.get("total_required", 1),
                        rem_count,
                        sdp.get("unit_label", "reps"),
                        rem_done,
                    ),
                )
                synced_count += 1
            else:
                max_count = max(loc["completed_count"], rem_count)
                is_done = 1 if (max_count >= loc["total_required"] or loc["is_completed"] or rem_done) else 0
                if max_count != loc["completed_count"] or is_done != loc["is_completed"]:
                    cursor.execute("UPDATE station_deliverable_progress SET completed_count = ?, is_completed = ? WHERE deliverable_id = ?", (max_count, is_done, d_id))
                    synced_count += 1

        # 5. Merge Body Metrics
        for bm in client_data.get("body_metrics", []):
            b_id = bm.get("id")
            if not b_id:
                continue
            cursor.execute("SELECT id, weight_kg, notes FROM body_metrics WHERE id = ?", (b_id,))
            loc = cursor.fetchone()
            w = float(bm.get("weight_kg", 0))
            cal = 1 if bm.get("calories_met") else 0
            prot = 1 if bm.get("protein_met") else 0
            notes = bm.get("notes", "") or ""
            if not loc:
                cursor.execute(
                    """
                    INSERT OR REPLACE INTO body_metrics (id, date, weight_kg, calories_met, protein_met, notes)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (b_id, bm.get("date", ""), w, cal, prot, notes),
                )
                synced_count += 1
            elif loc["weight_kg"] != w or loc["notes"] != notes:
                cursor.execute("UPDATE body_metrics SET weight_kg = ?, notes = ?, calories_met = ?, protein_met = ? WHERE id = ?", (w, notes, cal, prot, b_id))
                synced_count += 1

        # 6. Merge Workouts
        for wo in client_data.get("workouts", []):
            w_id = wo.get("id")
            if not w_id:
                continue
            cursor.execute("SELECT id, workout_type, details, intensity FROM workouts WHERE id = ?", (w_id,))
            loc = cursor.fetchone()
            w_type = wo.get("workout_type", "Gym")
            details = wo.get("details", "") or ""
            intensity = int(wo.get("intensity", 7))
            if not loc:
                cursor.execute(
                    """
                    INSERT OR REPLACE INTO workouts (id, date, workout_type, details, intensity)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (w_id, wo.get("date", ""), w_type, details, intensity),
                )
                synced_count += 1
            elif loc["details"] != details or loc["intensity"] != intensity or loc["workout_type"] != w_type:
                cursor.execute("UPDATE workouts SET workout_type = ?, details = ?, intensity = ? WHERE id = ?", (w_type, details, intensity, w_id))
                synced_count += 1

        # 7. Merge Projects
        for pr in client_data.get("projects", []):
            p_id = pr.get("id")
            if not p_id:
                continue
            cursor.execute("SELECT id, current_milestone, next_action, status FROM projects WHERE id = ?", (p_id,))
            loc = cursor.fetchone()
            milestone = pr.get("current_milestone", "") or ""
            next_act = pr.get("next_action", "") or ""
            status = pr.get("status", "active")
            if not loc:
                cursor.execute(
                    """
                    INSERT OR REPLACE INTO projects (id, name, description, local_path, github_url, current_milestone, next_action, deadline, notes, status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        p_id,
                        pr.get("name", ""),
                        pr.get("description", "") or "",
                        pr.get("local_path", "") or "",
                        pr.get("github_url", "") or "",
                        milestone,
                        next_act,
                        pr.get("deadline", "") or "",
                        pr.get("notes", "") or "",
                        status,
                    ),
                )
                synced_count += 1
            elif loc["current_milestone"] != milestone or loc["next_action"] != next_act or loc["status"] != status:
                cursor.execute("UPDATE projects SET current_milestone = ?, next_action = ?, status = ? WHERE id = ?", (milestone, next_act, status, p_id))
                synced_count += 1

        # 8. Merge Metro Roadmap
        if "metro_roadmap" in client_data and isinstance(client_data["metro_roadmap"], dict):
            rem_metro = client_data["metro_roadmap"]
            rem_stations = rem_metro.get("stations", [])
            metro_file = DATA_DIR / "metro_roadmap.json"
            if rem_stations and metro_file.exists():
                try:
                    with open(metro_file, "r", encoding="utf-8") as f:
                        loc_metro = json.load(f)
                    rem_map = {s.get("id"): s for s in rem_stations if s.get("id")}
                    metro_changed = False
                    for ls in loc_metro.get("stations", []):
                        st_id = ls.get("id")
                        if st_id in rem_map:
                            rs = rem_map[st_id]
                            loc_d = set(ls.get("completed_deliverables", []))
                            rem_d = set(rs.get("completed_deliverables", []))
                            merged_d = list(loc_d.union(rem_d))
                            if merged_d != ls.get("completed_deliverables", []):
                                ls["completed_deliverables"] = merged_d
                                total_d = len(ls.get("deliverables", {}))
                                if total_d > 0 and len(merged_d) >= total_d:
                                    ls["status"] = "completed"
                                metro_changed = True
                                synced_count += 1
                    if metro_changed:
                        with open(metro_file, "w", encoding="utf-8") as f:
                            json.dump(loc_metro, f, indent=2, ensure_ascii=False)
                except Exception:
                    pass

        # 9. Merge School Exams
        for ex in client_data.get("school_exams", []):
            e_id = ex.get("id")
            if not e_id:
                continue
            cursor.execute("SELECT id, completed, result_percentage FROM school_exams WHERE id = ?", (e_id,))
            loc = cursor.fetchone()
            e_comp = 1 if ex.get("completed") else 0
            e_res = ex.get("result_percentage")
            if not loc:
                cursor.execute(
                    """
                    INSERT OR REPLACE INTO school_exams (id, subject, title, exam_date, scope, completed, result_percentage)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (e_id, ex.get("subject", ""), ex.get("title", ""), ex.get("exam_date", ""), ex.get("scope", ""), e_comp, e_res),
                )
                synced_count += 1
            elif loc["completed"] != e_comp or loc["result_percentage"] != e_res:
                cursor.execute("UPDATE school_exams SET completed = ?, result_percentage = ? WHERE id = ?", (e_comp, e_res, e_id))
                synced_count += 1

        # 10. Merge Homework Items
        for hw in client_data.get("homework_items", []):
            h_id = hw.get("id")
            if not h_id:
                continue
            cursor.execute("SELECT id, completed FROM homework_items WHERE id = ?", (h_id,))
            loc = cursor.fetchone()
            h_comp = 1 if hw.get("completed") else 0
            if not loc:
                cursor.execute(
                    """
                    INSERT OR REPLACE INTO homework_items (id, subject, title, due_date, completed, source, priority, notes)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (h_id, hw.get("subject", ""), hw.get("title", ""), hw.get("due_date", ""), h_comp, hw.get("source", "manual"), hw.get("priority", 1), hw.get("notes", "")),
                )
                synced_count += 1
            elif loc["completed"] != h_comp:
                cursor.execute("UPDATE homework_items SET completed = ? WHERE id = ?", (h_comp, h_id))
                synced_count += 1

        # 11. Merge TUM Grade Entries
        for ge in client_data.get("tum_grade_entries", []):
            g_id = ge.get("id")
            if not g_id:
                continue
            cursor.execute("SELECT id FROM tum_grade_entries WHERE id = ?", (g_id,))
            loc = cursor.fetchone()
            if not loc:
                cursor.execute(
                    """
                    INSERT OR REPLACE INTO tum_grade_entries
                    (id, subject, semester, raw_input, numeric_value, weight, category, description, date, counts_in_average)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        g_id,
                        ge.get("subject", ""),
                        int(ge.get("semester", 1)),
                        ge.get("raw_input", ""),
                        ge.get("numeric_value"),
                        float(ge.get("weight", 1.0)),
                        ge.get("category", "Grade"),
                        ge.get("description", ""),
                        ge.get("date", ""),
                        1 if ge.get("counts_in_average") else 0,
                    ),
                )
                synced_count += 1

        # 12. Merge TUM Target Grades
        for tg in client_data.get("tum_grades", []):
            tg_id = tg.get("id")
            if not tg_id:
                continue
            cursor.execute("SELECT id, actual_grade, percentage, target_grade FROM tum_grades WHERE id = ?", (tg_id,))
            loc = cursor.fetchone()
            if not loc:
                cursor.execute(
                    """
                    INSERT OR REPLACE INTO tum_grades (id, subject, semester, target_grade, actual_grade, percentage, notes)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (tg_id, tg.get("subject"), int(tg.get("semester", 1)), float(tg.get("target_grade", 5.0)), tg.get("actual_grade"), tg.get("percentage"), tg.get("notes", ""))
                )
                synced_count += 1
            elif loc["actual_grade"] != tg.get("actual_grade") or loc["percentage"] != tg.get("percentage") or loc["target_grade"] != tg.get("target_grade"):
                cursor.execute(
                    "UPDATE tum_grades SET target_grade = ?, actual_grade = ?, percentage = ?, notes = ? WHERE id = ?",
                    (tg.get("target_grade"), tg.get("actual_grade"), tg.get("percentage"), tg.get("notes", ""), tg_id)
                )
                synced_count += 1

        # 13. Merge TUM Matura
        for tm in client_data.get("tum_matura", []):
            tm_id = tm.get("id")
            if not tm_id:
                continue
            cursor.execute("SELECT id, current_mock_percentage FROM tum_matura WHERE id = ?", (tm_id,))
            loc = cursor.fetchone()
            if not loc:
                cursor.execute(
                    """
                    INSERT OR REPLACE INTO tum_matura (id, subject, target_percentage, current_mock_percentage, notes)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (tm_id, tm.get("subject"), float(tm.get("target_percentage", 90.0)), float(tm.get("current_mock_percentage", 0.0)), tm.get("notes", ""))
                )
                synced_count += 1
            elif loc["current_mock_percentage"] != tm.get("current_mock_percentage"):
                cursor.execute("UPDATE tum_matura SET current_mock_percentage = ? WHERE id = ?", (tm.get("current_mock_percentage"), tm_id))
                synced_count += 1

        # 14. Merge TUM Language
        for tl in client_data.get("tum_language", []):
            tl_id = tl.get("id")
            if not tl_id:
                continue
            cursor.execute("SELECT id, status FROM tum_language WHERE id = ?", (tl_id,))
            loc = cursor.fetchone()
            if not loc:
                cursor.execute(
                    """
                    INSERT OR REPLACE INTO tum_language (id, level, target_date, status, milestone_description)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (tl_id, tl.get("level"), tl.get("target_date"), tl.get("status", "pending"), tl.get("milestone_description", ""))
                )
                synced_count += 1
            elif loc["status"] != tl.get("status"):
                cursor.execute("UPDATE tum_language SET status = ? WHERE id = ?", (tl.get("status"), tl_id))
                synced_count += 1

        conn.commit()

        # Query and return the full merged server state
        def fetch_all(q):
            try:
                cursor.execute(q)
                return [dict(r) for r in cursor.fetchall()]
            except Exception:
                return []

        server_state = {
            "tasks": fetch_all("SELECT * FROM tasks"),
            "daily_logs": fetch_all("SELECT * FROM daily_logs"),
            "kill_list_items": fetch_all("SELECT * FROM kill_list_items"),
            "station_deliverable_progress": fetch_all("SELECT * FROM station_deliverable_progress"),
            "school_exams": fetch_all("SELECT * FROM school_exams"),
            "homework_items": fetch_all("SELECT * FROM homework_items"),
            "tum_grade_entries": fetch_all("SELECT * FROM tum_grade_entries"),
            "tum_grades": fetch_all("SELECT * FROM tum_grades"),
            "tum_matura": fetch_all("SELECT * FROM tum_matura"),
            "tum_language": fetch_all("SELECT * FROM tum_language"),
            "body_metrics": fetch_all("SELECT * FROM body_metrics"),
            "workouts": fetch_all("SELECT * FROM workouts"),
            "projects": fetch_all("SELECT * FROM projects"),
        }
        metro_file = DATA_DIR / "metro_roadmap.json"
        if metro_file.exists():
            try:
                with open(metro_file, "r", encoding="utf-8") as f:
                    server_state["metro_roadmap"] = json.load(f)
            except Exception:
                server_state["metro_roadmap"] = {}

        # Trigger background Supabase sync on server if configured (skip during testing)
        if not app.config.get("TESTING") and not os.environ.get("PYTEST_CURRENT_TEST") and not os.environ.get("TESTING"):
            try:
                cfg = sync_service.get_sync_config()
                if cfg.get("supabase_key"):
                    import threading
                    threading.Thread(target=sync_service.sync_all, daemon=True).start()
            except Exception:
                pass

        return jsonify({
            "status": "ok",
            "synced_count": synced_count,
            "timestamp": datetime.now().isoformat(),
            "data": server_state,
        }), 200
    except Exception as e:
        return jsonify({"status": "error", "error": str(e)}), 500
    finally:
        conn.close()

# --- Layer 0: Dashboard ---
@app.route("/api/dashboard", methods=["GET"])
def get_dashboard():
    if not app.config.get("TESTING") and (os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV")):
        try:
            sync_service.ensure_fresh_academic_sync()
        except Exception:
            pass
    date_str = request.args.get("date")
    data = api.get_dashboard(client_date=date_str)
    return jsonify(data)

# --- Layer 1: Today ---
@app.route("/api/today", methods=["GET"])
def get_today():
    date_str = request.args.get("date")
    data = api.get_today(date_str)
    return jsonify(data)

@app.route("/api/today/log", methods=["POST"])
def update_daily_log():
    payload = request.get_json(silent=True) or {}
    success = api.update_daily_log(
        scratchpad=payload.get("scratchpad"),
        wake_time=payload.get("wake_time"),
        sleep_time=payload.get("sleep_time"),
        reflection_worked=payload.get("reflection_worked"),
        reflection_slipped=payload.get("reflection_slipped"),
        reflection_tomorrow=payload.get("reflection_tomorrow"),
        completed_blocks=payload.get("completed_blocks"),
        completed_exercises=payload.get("completed_exercises"),
        date_str=payload.get("date"),
    )
    return jsonify({"success": success})

@app.route("/api/tasks", methods=["POST"])
def add_task():
    payload = request.get_json(silent=True) or {}
    title = payload.get("title", "").strip()
    if not title:
        return jsonify({"error": "Task title is required"}), 400
    task = api.add_task(
        title=title,
        category=payload.get("category", "General"),
        is_tum=bool(payload.get("is_tum", False)),
        date_str=payload.get("date"),
    )
    return jsonify(task)

@app.route("/api/tasks/<int:task_id>/toggle", methods=["POST"])
def toggle_task(task_id):
    task = api.toggle_task(task_id)
    if not task:
        return jsonify({"error": "Task not found"}), 404
    return jsonify(task)

@app.route("/api/tasks/<int:task_id>/delete", methods=["POST"])
def delete_task(task_id):
    success = api.delete_task(task_id)
    return jsonify({"success": success})

@app.route("/api/tasks/rollover", methods=["POST"])
def rollover_tasks():
    count = api.rollover_tasks()
    return jsonify({"rolled_over_count": count})

# --- Kill List Drawer & Execution Engine (Harness 2.1) ---
@app.route("/api/kill-list", methods=["GET"])
def get_kill_list():
    date_str = request.args.get("date")
    return jsonify(api.get_kill_list(date_str))

@app.route("/api/kill-list", methods=["POST"])
def add_kill_item():
    payload = request.get_json(silent=True) or {}
    try:
        item = api.add_kill_item(
            category=payload.get("category", "Math R"),
            title=payload.get("title", "").strip(),
            action_type=payload.get("action_type", "url"),
            target_path=payload.get("target_path", ""),
            target_spec=payload.get("target_spec", ""),
            station_deliverable_id=payload.get("station_deliverable_id"),
            quantity=int(payload.get("quantity", 1)),
            date_str=payload.get("date"),
        )
        return jsonify(item), 201
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

@app.route("/api/kill-list/<item_id>/complete", methods=["POST"])
def complete_kill_item(item_id):
    res = api.complete_kill_item(item_id)
    return jsonify(res)

@app.route("/api/kill-list/<item_id>/toggle", methods=["POST"])
def toggle_kill_item(item_id):
    res = api.toggle_kill_item(item_id)
    return jsonify(res)

@app.route("/api/kill-list/<item_id>", methods=["DELETE"])
def delete_kill_item(item_id):
    success = api.delete_kill_item(item_id)
    return jsonify({"success": success})

@app.route("/api/kill-list/launch", methods=["POST"])
def launch_kill_item():
    payload = request.get_json(silent=True) or {}
    res = api.launch_kill_item(payload.get("action_type", "url"), payload.get("target_path", ""))
    return jsonify(res)

@app.route("/api/kill-list/enqueue-progressive", methods=["POST"])
def enqueue_progressive_deliverable():
    payload = request.get_json(silent=True) or {}
    deliverable_id = payload.get("deliverable_id", "")
    date_str = payload.get("date")
    res = api.enqueue_progressive_deliverable(deliverable_id, date_str)
    return jsonify(res)

@app.route("/api/kill-list/enqueue-exam-prep", methods=["POST"])
def enqueue_exam_prep():
    payload = request.get_json(silent=True) or {}
    exam_id = int(payload.get("exam_id", 0))
    date_str = payload.get("date")
    res = api.enqueue_exam_prep(exam_id, date_str)
    return jsonify(res)

@app.route("/api/kill-list/enqueue-homework-prep", methods=["POST"])
def enqueue_homework_prep():
    payload = request.get_json(silent=True) or {}
    hw_id = int(payload.get("homework_id", 0))
    date_str = payload.get("date")
    res = api.enqueue_homework_prep(hw_id, date_str)
    return jsonify(res)

@app.route("/api/kill-list/auto-populate", methods=["POST"])
def auto_populate_kill_list_route():
    payload = request.get_json(silent=True) or {}
    date_str = payload.get("date")
    res = api.auto_populate_kill_list(date_str)
    return jsonify(res)

# --- Harness 3.0: Adaptive Workload Governor & Vulcan UONET+ ---
@app.route("/api/workload", methods=["GET"])
def get_workload_analysis():
    date_str = request.args.get("date")
    return jsonify(api.get_workload_analysis(date_str))

@app.route("/api/workload/recommended", methods=["GET"])
def get_recommended_kill_items():
    date_str = request.args.get("date")
    return jsonify(api.get_recommended_kill_items(date_str))

@app.route("/api/operating_mode", methods=["GET", "POST"])
def operating_mode():
    if request.method == "POST":
        payload = request.get_json(silent=True) or {}
        mode = payload.get("mode", "FORTRESS")
        res = api.set_operating_mode(mode)
        return jsonify(res)
    return jsonify({"mode": api.get_operating_mode()})

@app.route("/api/vulcan/sync", methods=["POST"])
def sync_vulcan():
    payload = request.get_json(silent=True) or {}
    client_date = payload.get("date")
    force = bool(payload.get("force", False))
    res = api.sync_vulcan_data(client_date, force)
    return jsonify(res)

@app.route("/api/vulcan/config", methods=["GET", "POST"])
def vulcan_config():
    if request.method == "POST":
        payload = request.get_json(silent=True) or {}
        success = api.save_vulcan_config(payload)
        return jsonify({"success": success})
    return jsonify(api.get_vulcan_config())

@app.route("/api/vulcan/register", methods=["POST"])
def register_vulcan():
    payload = request.get_json(silent=True) or {}
    token_input = payload.get("token") or payload.get("token_input") or ""
    res = api.register_eduvulcan(token_input)
    return jsonify(res)

@app.route("/api/vulcan/status", methods=["GET"])
def get_vulcan_status_route():
    return jsonify(api.get_vulcan_status())

@app.route("/api/vulcan/disconnect", methods=["POST"])
def disconnect_vulcan_route():
    success = api.disconnect_vulcan()
    return jsonify({"success": success})

@app.route("/api/school/exam/manual", methods=["POST"])
def add_manual_exam_route():
    payload = request.get_json(silent=True) or {}
    subject = payload.get("subject", "General")
    title = payload.get("title", "Exam")
    exam_date = payload.get("exam_date") or datetime.now().strftime("%Y-%m-%d")
    scope = payload.get("scope", "")
    weight = int(payload.get("weight", 2))
    res = api.add_manual_exam(subject, title, exam_date, scope, weight)
    return jsonify(res)

@app.route("/api/vulcan/auto-sync", methods=["POST"])
def auto_sync_vulcan_route():
    payload = request.get_json(silent=True) or {}
    client_date = payload.get("date")
    res = api.auto_sync_vulcan(client_date)
    return jsonify(res or {"status": "fresh"})


# --- A2UI Protocol: Plans / Logs & Dynamic Outings ---
@app.route("/api/a2ui/status", methods=["GET"])
def a2ui_status_route():
    return jsonify(api.get_a2ui_status())


@app.route("/api/a2ui/outings", methods=["GET"])
def a2ui_outings_route():
    return jsonify(api.get_a2ui_outings())


@app.route("/api/a2ui/chat", methods=["POST"])
def a2ui_chat_route():
    payload = request.get_json(silent=True) or {}
    msg = payload.get("message", "")
    stance = payload.get("stance", "coach")
    date_str = payload.get("date")
    return jsonify(api.send_a2ui_message(msg, stance=stance, date_str=date_str))


@app.route("/api/a2ui/action", methods=["POST"])
def a2ui_action_route():
    payload = request.get_json(silent=True) or {}
    action_name = payload.get("action", "")
    data_payload = payload.get("payload") or {}
    return jsonify(api.apply_a2ui_action(action_name, data_payload))


# --- Layer 2: TUM Metro & Bavarian Aptitude ---
@app.route("/api/tum/overview", methods=["GET"])
def get_tum_overview():
    return jsonify(api.get_tum_overview())

@app.route("/api/tum/aptitude", methods=["POST"])
def calculate_tum_aptitude():
    payload = request.get_json(silent=True) or {}
    gpa = float(payload.get("gpa_pl", 5.0))
    math_val = float(payload.get("math_pl", 5.0))
    cs_val = float(payload.get("cs_pl", 5.0))
    lang_val = float(payload.get("lang_pl", 5.0))
    return jsonify(api.calculate_tum_aptitude(gpa, math_val, cs_val, lang_val))

@app.route("/api/tum/grades/entries", methods=["GET", "POST"])
def tum_grade_entries():
    if request.method == "POST":
        payload = request.get_json(silent=True) or {}
        res = api.add_grade_entry(
            subject=payload.get("subject", ""),
            semester=int(payload.get("semester", 1)),
            raw_input=payload.get("raw_input", ""),
            weight=float(payload.get("weight", 1.0)),
            category=payload.get("category", "Grade"),
            description=payload.get("description", ""),
            date_str=payload.get("date"),
        )
        return jsonify(res), 201
    else:
        subject = request.args.get("subject")
        semester = request.args.get("semester")
        sem_int = int(semester) if semester and semester.isdigit() else None
        return jsonify(api.get_grade_entries(subject=subject, semester=sem_int))

@app.route("/api/tum/grades/entries/<int:entry_id>", methods=["DELETE"])
def delete_tum_grade_entry(entry_id):
    success = api.delete_grade_entry(entry_id)
    return jsonify({"success": success})

@app.route("/api/metro/deliverables/<deliverable_id>/progress", methods=["POST"])
def update_deliverable_progress_route(deliverable_id):
    payload = request.get_json(silent=True) or {}
    new_count = payload.get("new_count")
    delta = payload.get("delta")
    res = api.update_deliverable_progress(deliverable_id, new_count=new_count, delta=delta)
    return jsonify(res)

@app.route("/api/metro/deliverables/<deliverable_id>/reps", methods=["POST"])
def log_study_reps_route(deliverable_id):
    payload = request.get_json(silent=True) or {}
    count = int(payload.get("count", 1))
    notes = payload.get("notes", "")
    res = api.log_study_reps(deliverable_id, count=count, notes=notes)
    return jsonify(res)

@app.route("/api/metro/<station_id>/progress", methods=["GET"])
def get_station_progress(station_id):
    return jsonify(api.get_station_deliverables(station_id))

@app.route("/api/metro/<station_id>/velocity", methods=["GET"])
def get_station_velocity(station_id):
    date_str = request.args.get("date")
    return jsonify(api.get_station_pace_velocity(station_id, date_str))
@app.route("/api/metro", methods=["GET"])
def get_metro():
    data = api.get_metro_roadmap()
    return jsonify(data)

@app.route("/api/metro/<station_id>/deliverable", methods=["POST"])
def toggle_metro_deliverable(station_id):
    payload = request.get_json(silent=True) or {}
    key = payload.get("deliverable_key", "")
    if not key:
        return jsonify({"error": "deliverable_key is required"}), 400
    res = api.toggle_station_deliverable(station_id, key)
    return jsonify(res)


@app.route("/api/metro/<station_id>/sidequest", methods=["POST"])
def toggle_metro_sidequest(station_id):
    payload = request.get_json(silent=True) or {}
    sq_id = payload.get("sidequest_id", "")
    if not sq_id:
        return jsonify({"error": "sidequest_id is required"}), 400
    res = api.toggle_station_sidequest(station_id, sq_id)
    return jsonify(res)

@app.route("/api/metro/<station_id>/status", methods=["POST"])
def update_metro_status(station_id):
    payload = request.get_json(silent=True) or {}
    status = payload.get("status", "upcoming")
    success = api.update_station_status(station_id, status)
    return jsonify({"success": success})

@app.route("/api/metro/<station_id>/advance", methods=["POST"])
def advance_metro_station(station_id):
    payload = request.get_json(silent=True) or {}
    pass_over = payload.get("pass_over_unfinished", True)
    res = api.advance_station(station_id, pass_over)
    return jsonify(res)

@app.route("/api/metro/<station_id>/pass_over", methods=["POST"])
def pass_over_metro_deliverable(station_id):
    payload = request.get_json(silent=True) or {}
    key = payload.get("deliverable_key", "")
    if not key:
        return jsonify({"error": "deliverable_key is required"}), 400
    res = api.pass_over_station_deliverable(station_id, key)
    return jsonify(res)

# --- Layer 3: Projects ---
@app.route("/api/projects", methods=["GET"])
def get_projects():
    data = api.get_projects()
    return jsonify(data)

@app.route("/api/projects/<int:project_id>/next_action", methods=["POST"])
def update_project_next_action(project_id):
    payload = request.get_json(silent=True) or {}
    next_action = payload.get("next_action", "")
    milestone = payload.get("current_milestone", "")
    success = api.update_project(project_id, next_action=next_action, current_milestone=milestone)
    return jsonify({"success": success})

# --- Layer 4: Body ---
@app.route("/api/body", methods=["GET"])
def get_body():
    summary = api.get_body_summary()
    history = api.get_body_history(30)
    return jsonify({
        "summary": summary,
        "history": history,
        "target_weight_kg": 80.0
    })

@app.route("/api/body/metric", methods=["POST"])
def add_body_metric():
    payload = request.get_json(silent=True) or {}
    weight_kg = float(payload.get("weight_kg", 0))
    calories_met = bool(payload.get("calories_met", False))
    protein_met = bool(payload.get("protein_met", False))
    notes = payload.get("notes", "")
    date_str = payload.get("date")
    metric = api.log_body_metric(weight_kg, calories_met, protein_met, notes, date_str)
    return jsonify(metric)

@app.route("/api/body/workout", methods=["POST"])
def log_workout():
    payload = request.get_json(silent=True) or {}
    workout_type = payload.get("workout_type", "Gym")
    details = payload.get("details", "")
    date_str = payload.get("date")
    w = api.log_workout(workout_type, details, date_str=date_str)
    return jsonify(w)


# ---------------------------------------------------------------------------
# Google Calendar Bidirectional Sync & Live RFC 5545 .ics Feed Routes
# ---------------------------------------------------------------------------

@app.route("/api/calendar.ics", methods=["GET"])
def gcalendar_ics_feed():
    import hmac
    from flask import Response
    from app.services import gcalendar_service

    cfg = gcalendar_service.get_gcalendar_config()
    expected_tok = (cfg.get("ics_feed_token") or "").strip()
    provided_tok = (request.args.get("token") or "").strip()
    is_local = request.remote_addr in ("127.0.0.1", "::1", "localhost")
    if expected_tok and not is_local:
        if not provided_tok or not hmac.compare_digest(provided_tok, expected_tok):
            return jsonify({"error": "Invalid or missing calendar feed token"}), 401

    try:
        days_ahead = max(1, min(60, int(request.args.get("days", cfg.get("sync_horizon_days", 14)))))
    except Exception:
        days_ahead = 14
    start_date = request.args.get("start_date") or None
    ics_body = api.export_gcalendar_ics(days_ahead=days_ahead, start_date=start_date)
    headers = {"Cache-Control": "no-cache, max-age=0"}
    if request.args.get("download") == "1":
        headers["Content-Disposition"] = 'attachment; filename="harness_executive_os.ics"'
    return Response(ics_body, mimetype="text/calendar; charset=utf-8", headers=headers)


@app.route("/api/gcalendar/status", methods=["GET"])
def gcalendar_status_route():
    return jsonify(api.get_gcalendar_status())


@app.route("/api/gcalendar/settings", methods=["POST"])
def gcalendar_settings_route():
    payload = request.get_json(silent=True) or {}
    try:
        return jsonify(api.save_gcalendar_settings(payload))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/gcalendar/credentials", methods=["POST"])
def gcalendar_credentials_route():
    payload = request.get_json(silent=True) or {}
    raw_json = payload.get("credentials_json", "")
    res = api.import_gcalendar_credentials(raw_json)
    return jsonify(res), (200 if res.get("success") else 400)


@app.route("/api/gcalendar/oauth/start", methods=["POST"])
def gcalendar_oauth_start_route():
    res = api.start_gcalendar_oauth()
    return jsonify(res), (200 if res.get("started") else 400)


@app.route("/api/gcalendar/oauth/url", methods=["GET"])
def gcalendar_oauth_url_route():
    redirect_uri = request.args.get("redirect_uri") or (request.url_root.rstrip("/") + "/api/gcalendar/oauth/callback")
    try:
        return jsonify(api.get_gcalendar_oauth_url(redirect_uri))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/gcalendar/oauth/callback", methods=["GET"])
def gcalendar_oauth_callback_route():
    err = request.args.get("error")
    if err:
        return f"<html><body style='background:#0f1116;color:#f3f4f6;font-family:sans-serif;padding:40px;'><h2>OAuth Error</h2><p>{err}</p></body></html>", 400
    code = request.args.get("code", "")
    state = request.args.get("state", "")
    if not code:
        return jsonify({"error": "Missing OAuth authorization code"}), 400
    try:
        api.complete_gcalendar_oauth_web(code=code, redirect_uri=request.base_url, state=state)
        return (
            "<html><body style='background:#0f1116;color:#f3f4f6;font-family:sans-serif;padding:40px;'>"
            "<h2 style='color:#10b981;'>Harness Connected to Google Calendar</h2>"
            "<p>Redirecting back to Harness...</p>"
            "<script>setTimeout(()=>window.location.href='/', 1200);</script></body></html>"
        )
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/gcalendar/oauth/exchange", methods=["POST"])
def gcalendar_oauth_exchange_route():
    payload = request.get_json(silent=True) or {}
    code = (payload.get("code") or "").strip()
    redirect_uri = (payload.get("redirect_uri") or (request.url_root.rstrip("/") + "/api/gcalendar/oauth/callback")).strip()
    state = (payload.get("state") or "").strip()
    if not code:
        return jsonify({"error": "Authorization code is required"}), 400
    try:
        return jsonify(api.complete_gcalendar_oauth_web(code=code, redirect_uri=redirect_uri, state=state))
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/gcalendar/disconnect", methods=["POST"])
def gcalendar_disconnect_route():
    payload = request.get_json(silent=True) or {}
    return jsonify(api.disconnect_gcalendar(clear_cache=bool(payload.get("clear_cache", False))))


@app.route("/api/gcalendar/calendars", methods=["GET"])
def gcalendar_calendars_route():
    try:
        return jsonify(api.list_gcalendar_calendars())
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/gcalendar/sync", methods=["POST"])
def gcalendar_sync_route():
    payload = request.get_json(silent=True) or {}
    try:
        res = api.sync_gcalendar_now(
            start_date=payload.get("start_date"),
            force_push=bool(payload.get("force_push", False)),
        )
        return jsonify(res)
    except Exception as exc:
        return jsonify({"status": "error", "error": str(exc)}), 400


@app.route("/api/gcalendar/events", methods=["GET"])
def gcalendar_events_route():
    return jsonify(
        api.get_gcalendar_events(
            start_date=request.args.get("start_date"),
            end_date=request.args.get("end_date"),
        )
    )


# ---------------------------------------------------------------------------
# Harness vNext REST API (/api/v2/*) — Capacity-First Planner & Honest TUM
# ---------------------------------------------------------------------------

_VALID_DEFICIT_STATUSES = {"open", "active", "resolved"}


def _resolve_v2_date(raw_date=None) -> str:
    """Validates and normalizes YYYY-MM-DD date inputs, defaulting to today."""
    if raw_date is None or not str(raw_date).strip():
        return datetime.now().strftime("%Y-%m-%d")
    clean = str(raw_date).strip()[:10]
    datetime.strptime(clean, "%Y-%m-%d")
    return clean


def _v2_list_deficits(status=None):
    fn = getattr(leveling_service, "list_material_deficits", leveling_service.get_material_deficit)
    return fn(status=status)


def _v2_update_deficit(deficit_id: str, updates: dict):
    if list(updates.keys()) == ["status"] and hasattr(leveling_service, "set_material_deficit_status"):
        return leveling_service.set_material_deficit_status(deficit_id, updates["status"])

    conn = get_connection()
    try:
        leveling_service.ensure_material_deficit_table(conn)
        cur = conn.cursor()
        row = cur.execute("SELECT * FROM material_deficit WHERE id = ?", (deficit_id,)).fetchone()
        if not row:
            return None
        clauses, params = [], []
        for field in ("status", "subject", "topic", "priority", "source_note"):
            if field in updates and updates[field] is not None:
                val = int(updates[field]) if field == "priority" else str(updates[field]).strip()
                clauses.append(f"{field} = ?")
                params.append(val)
        if clauses:
            clauses.append("updated_at = CURRENT_TIMESTAMP")
            params.append(deficit_id)
            cur.execute(f"UPDATE material_deficit SET {', '.join(clauses)} WHERE id = ?", params)
            conn.commit()
        updated = dict(cur.execute("SELECT * FROM material_deficit WHERE id = ?", (deficit_id,)).fetchone())
        updated["mastered"] = updated.get("status") == "resolved"
        return updated
    finally:
        conn.close()


def _build_v2_tum_scoreboard(date_iso=None) -> dict:
    """Builds the honest TUM Campus Heilbronn 2028 scoreboard from SQLite."""
    ref_date = _resolve_v2_date(date_iso)
    week_start = week_service.get_week_start(ref_date)
    week_end = (datetime.strptime(week_start, "%Y-%m-%d").date() + timedelta(days=6)).strftime("%Y-%m-%d")

    conn = get_connection()
    try:
        overview = tum_service.get_tum_overview(conn=conn)
        subject_gpas = capacity_planner._load_subject_gpas(conn)
        leveling_service.ensure_material_deficit_table(conn)
        open_catchup = int(
            conn.execute("SELECT COUNT(*) FROM material_deficit WHERE status IN ('open', 'active')").fetchone()[0]
        )
        grade_entries_count = int(conn.execute("SELECT COUNT(*) FROM tum_grade_entries").fetchone()[0])
        sessions = week_service.get_study_sessions(week_start, week_end, conn=conn)
    finally:
        conn.close()

    by_category = {}
    total_minutes = 0
    for s in sessions:
        mins = int(s.get("minutes") or 0)
        total_minutes += mins
        cat = s.get("category") or "other"
        by_category[cat] = round(by_category.get(cat, 0.0) + mins / 60.0, 2)

    matura_items = overview.get("matura") or []
    matura_readiness = {
        "items": matura_items,
        "avg_current_pct": round(
            sum(float(m.get("current_mock_percentage") or 0.0) for m in matura_items) / len(matura_items), 1
        ) if matura_items else 0.0,
        "avg_target_pct": round(
            sum(float(m.get("target_percentage") or 0.0) for m in matura_items) / len(matura_items), 1
        ) if matura_items else 0.0,
        "math_r": next((m for m in matura_items if "matematyka rozszerzona" in m.get("subject", "").lower()), None),
        "cs_r": next((m for m in matura_items if "informatyka rozszerzona" in m.get("subject", "").lower()), None),
    }

    lang_items = overview.get("language") or []
    completed_levels = [l["level"] for l in lang_items if l.get("status") == "completed"]
    in_progress_levels = [l["level"] for l in lang_items if l.get("status") == "in_progress"]
    current_level = in_progress_levels[-1] if in_progress_levels else (completed_levels[-1] if completed_levels else "A1")
    german_readiness = {
        "levels": lang_items,
        "completed_levels": completed_levels,
        "in_progress_levels": in_progress_levels,
        "current_level": current_level,
        "target_level": "B2",
        "completed_count": len(completed_levels),
        "total_levels": len(lang_items),
    }

    bav = overview.get("bavarian_assessment") or {}
    jb_status = jetbrains_service.get_jetbrains_status()
    return {
        "target_program": overview.get("target_program"),
        "overall_gpa": overview.get("overall_gpa", 0.0),
        "grades_under_four": overview.get("grades_under_four", 0),
        "bavarian_score": bav.get("german_gpa"),
        "stage1_points": bav.get("total_tum_points"),
        "bavarian_assessment": bav,
        "subject_gpas": subject_gpas,
        "semester_gpas": overview.get("semester_gpas", {}),
        "semesters": overview.get("semesters", {}),
        "matura": matura_items,
        "matura_readiness": matura_readiness,
        "language": lang_items,
        "german_readiness": german_readiness,
        "open_catchup_debt_count": open_catchup,
        "jetbrains_topics_behind": int(jb_status.get("topics_behind") or 0),
        "week_start": week_start,
        "week_end": week_end,
        "weekly_study_minutes": total_minutes,
        "weekly_study_hours": round(total_minutes / 60.0, 2),
        "study_hours_by_category": by_category,
        "grade_entries_count": grade_entries_count,
        "key_requirements": overview.get("key_requirements", []),
    }


@app.route("/api/v2/today", methods=["GET"])
def v2_get_today():
    try:
        date_iso = _resolve_v2_date(request.args.get("date"))
    except ValueError:
        return jsonify({"error": "Invalid date format; expected YYYY-MM-DD"}), 400
    plan = capacity_planner.build_today_plan(date_iso)
    plan["vulcan_status"] = vulcan_service.get_vulcan_status()
    return jsonify(plan), 200


@app.route("/api/v2/week", methods=["GET"])
def v2_get_week():
    try:
        date_iso = _resolve_v2_date(request.args.get("date"))
    except ValueError:
        return jsonify({"error": "Invalid date format; expected YYYY-MM-DD"}), 400
    return jsonify(capacity_planner.build_week_plan(date_iso)), 200


@app.route("/api/v2/day-override", methods=["POST"])
def v2_day_override():
    payload = request.get_json(silent=True) or {}
    if not payload.get("date"):
        return jsonify({"error": "date is required"}), 400
    try:
        date_iso = _resolve_v2_date(payload.get("date"))
        if payload.get("clear"):
            week_service.clear_day_override(date_iso)
        else:
            week_service.set_day_override(
                date_iso=date_iso,
                day_mode=payload.get("day_mode", "normal"),
                available_minutes=payload.get("available_minutes"),
                blocked_from=payload.get("blocked_from"),
                blocked_until=payload.get("blocked_until"),
                focus_exam_id=payload.get("focus_exam_id"),
                note=payload.get("note", ""),
            )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    _schedule_background_sync()
    return jsonify(capacity_planner.build_week_plan(date_iso)), 200


@app.route("/api/v2/focus-exam", methods=["POST"])
def v2_focus_exam():
    payload = request.get_json(silent=True) or {}
    try:
        date_iso = _resolve_v2_date(payload.get("date"))
    except ValueError:
        return jsonify({"error": "Invalid date format; expected YYYY-MM-DD"}), 400

    raw_exam_id = payload.get("exam_id")
    exam_id = int(raw_exam_id) if raw_exam_id is not None and str(raw_exam_id).strip() != "" else None
    week_service.set_study_focus_exam(date_iso, exam_id)
    _schedule_background_sync()

    plan = capacity_planner.build_today_plan(date_iso)
    plan["vulcan_status"] = vulcan_service.get_vulcan_status()
    return jsonify(plan), 200


@app.route("/api/v2/anchors", methods=["GET", "POST"])
def v2_anchors():
    if request.method == "GET":
        wd_param = request.args.get("weekday")
        wd = int(wd_param) if wd_param is not None and wd_param.strip() != "" else None
        anchors = week_service.get_weekly_anchors(weekday=wd)
        return jsonify({"anchors": anchors}), 200

    payload = request.get_json(silent=True) or {}
    if payload.get("weekday") is None or not payload.get("start_time") or not payload.get("end_time") or not payload.get("title"):
        return jsonify({"error": "weekday, start_time, end_time, and title are required"}), 400
    try:
        anchor = week_service.upsert_anchor(
            weekday=int(payload["weekday"]),
            start_time=str(payload["start_time"]),
            end_time=str(payload["end_time"]),
            title=str(payload["title"]),
            category=str(payload.get("category", "custom")),
            is_fixed=bool(payload.get("is_fixed", True)),
            notes=str(payload.get("notes", "")),
            anchor_id=payload.get("id") or payload.get("anchor_id"),
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    _schedule_background_sync()
    status_code = 200 if (payload.get("id") or payload.get("anchor_id")) else 201
    return jsonify({"anchor": anchor, "anchors": week_service.get_weekly_anchors()}), status_code


@app.route("/api/v2/anchors/<anchor_id>", methods=["DELETE"])
def v2_delete_anchor(anchor_id):
    deleted = week_service.delete_anchor(anchor_id)
    if not deleted:
        return jsonify({"success": False, "error": "Anchor not found"}), 404
    _schedule_background_sync()
    return jsonify({"success": True, "deleted_id": anchor_id, "anchors": week_service.get_weekly_anchors()}), 200


@app.route("/api/v2/anchors/reset", methods=["POST"])
def v2_reset_anchors():
    anchors = week_service.reset_default_anchors()
    _schedule_background_sync()
    return jsonify({"success": True, "anchors": anchors}), 200


@app.route("/api/v2/quotas/progress", methods=["POST"])
def v2_quota_progress():
    payload = request.get_json(silent=True) or {}
    key = (payload.get("key") or "").strip()
    if not key:
        return jsonify({"error": "key is required"}), 400
    try:
        week_ref = _resolve_v2_date(payload.get("week_start") or payload.get("date"))
        quota = week_service.update_quota_progress(
            week_start=week_ref,
            key=key,
            delta=payload.get("delta"),
            completed_amount=payload.get("completed_amount"),
            target_amount=payload.get("target_amount"),
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    _schedule_background_sync()
    week_plan = capacity_planner.build_week_plan(week_ref)
    return jsonify({"quota": quota, "quotas": week_plan["quotas"], "week_plan": week_plan}), 200


@app.route("/api/v2/study-sessions", methods=["POST"])
def v2_log_study_session():
    payload = request.get_json(silent=True) or {}
    category = (payload.get("category") or "").strip()
    title = (payload.get("title") or "").strip()
    if not category or not title or payload.get("minutes") is None:
        return jsonify({"error": "category, title, and minutes are required"}), 400
    try:
        date_iso = _resolve_v2_date(payload.get("date"))
        minutes = max(0, int(payload["minutes"]))
    except (ValueError, TypeError):
        return jsonify({"error": "Invalid date or minutes"}), 400

    session = week_service.log_study_session(
        date_iso=date_iso,
        category=category,
        title=title,
        minutes=minutes,
        subject=str(payload.get("subject", "")),
        exam_id=payload.get("exam_id"),
        deficit_id=payload.get("deficit_id"),
    )

    cat_map = {
        "math_homework": "math_homework",
        "coding_club": "coding_club",
        "catchup_debt": "catchup_debt",
        "german_vocab": "german_vocab",
        "german": "german_vocab",
    }
    quota_key = (payload.get("quota_key") or cat_map.get(category) or "").strip()
    updated_quota = None
    if quota_key:
        delta = payload.get("quota_delta")
        if delta is None and payload.get("exercises") is not None:
            delta = int(payload["exercises"])
        elif delta is None and payload.get("increment_quota") is not False:
            if quota_key in ("coding_club", "german_vocab") and minutes > 0:
                delta = minutes
            elif quota_key == "catchup_debt" and payload.get("increment_quota") is True:
                delta = 1
            elif quota_key == "math_homework" and payload.get("increment_quota") is True and minutes > 0:
                delta = max(1, minutes // capacity_planner.MATH_MIN_PER_EX)
        if delta is not None:
            try:
                updated_quota = week_service.update_quota_progress(date_iso, quota_key, delta=int(delta))
            except ValueError:
                updated_quota = None

    _schedule_background_sync()
    today_plan = capacity_planner.build_today_plan(date_iso)
    return jsonify({"session": session, "updated_quota": updated_quota, "today_plan": today_plan}), 201


@app.route("/api/v2/study-sessions/<int:session_id>", methods=["DELETE"])
def v2_delete_study_session(session_id: int):
    deleted = week_service.delete_study_session(session_id)
    if not deleted:
        return jsonify({"error": f"Study session {session_id} not found"}), 404

    date_iso = str(deleted.get("date") or datetime.now().strftime("%Y-%m-%d"))[:10]
    category = str(deleted.get("category") or "").strip().lower()
    minutes = int(deleted.get("minutes") or 0)
    cat_map = {
        "math_homework": "math_homework",
        "coding_club": "coding_club",
        "catchup_debt": "catchup_debt",
        "german_vocab": "german_vocab",
        "german": "german_vocab",
    }
    quota_key = cat_map.get(category)
    if quota_key:
        if quota_key in ("coding_club", "german_vocab") and minutes > 0:
            delta = -minutes
        elif quota_key == "catchup_debt":
            delta = -1
        elif quota_key == "math_homework" and minutes > 0:
            delta = -max(1, minutes // capacity_planner.MATH_MIN_PER_EX)
        else:
            delta = 0
        if delta:
            try:
                week_service.update_quota_progress(date_iso, quota_key, delta=delta)
            except ValueError:
                pass

    _schedule_background_sync()
    today_plan = capacity_planner.build_today_plan(date_iso)
    return jsonify({"deleted": deleted, "today_plan": today_plan}), 200


@app.route("/api/v2/exams", methods=["GET", "POST"])
def v2_exams():
    if request.method == "GET":
        inc = str(request.args.get("include_completed", "")).strip().lower() in ("1", "true", "yes")
        return jsonify({
            "exams": homework_service.list_exams(include_completed=inc),
            "vulcan_status": vulcan_service.get_vulcan_status(),
        }), 200

    payload = request.get_json(silent=True) or {}
    subject = (payload.get("subject") or "").strip()
    title = (payload.get("title") or "").strip()
    if not subject or not title or not payload.get("exam_date"):
        return jsonify({"error": "subject, title, and exam_date are required"}), 400
    try:
        exam_date = _resolve_v2_date(payload.get("exam_date"))
    except ValueError:
        return jsonify({"error": "Invalid exam_date; expected YYYY-MM-DD"}), 400

    exam = homework_service.create_manual_exam(
        subject=subject,
        title=title,
        exam_date=exam_date,
        scope=str(payload.get("scope", "")),
        weight=int(payload.get("weight", 2)),
        prep_lead_days=payload.get("prep_lead_days"),
    )
    _schedule_background_sync()
    return jsonify({"exam": exam, "exams": homework_service.list_exams()}), 201


@app.route("/api/v2/exams/<int:exam_id>", methods=["PATCH", "DELETE"])
def v2_exam_detail(exam_id: int):
    if request.method == "DELETE":
        deleted = homework_service.delete_exam(exam_id)
        if not deleted:
            return jsonify({"success": False, "error": "Exam not found"}), 404
        _schedule_background_sync()
        return jsonify({"success": True, "deleted_id": exam_id, "exams": homework_service.list_exams()}), 200

    payload = request.get_json(silent=True) or {}
    exam_date = payload.get("exam_date")
    if exam_date is not None:
        try:
            exam_date = _resolve_v2_date(exam_date)
        except ValueError:
            return jsonify({"error": "Invalid exam_date; expected YYYY-MM-DD"}), 400

    updated = homework_service.update_exam(
        exam_id=exam_id,
        subject=payload.get("subject"),
        title=payload.get("title"),
        exam_date=exam_date,
        scope=payload.get("scope"),
        weight=payload.get("weight"),
        prep_lead_days=payload.get("prep_lead_days"),
        completed=payload.get("completed"),
    )
    if updated is None:
        return jsonify({"error": "Exam not found"}), 404
    _schedule_background_sync()
    return jsonify({"exam": updated, "exams": homework_service.list_exams()}), 200


@app.route("/api/v2/exams/sync", methods=["POST"])
def v2_exams_sync():
    payload = request.get_json(silent=True) or {}
    client_date = None
    if payload.get("date"):
        try:
            client_date = _resolve_v2_date(payload.get("date"))
        except ValueError:
            return jsonify({"error": "Invalid date; expected YYYY-MM-DD"}), 400
    sync_res = vulcan_service.sync_vulcan_data(client_date=client_date, force_refresh=True)
    _schedule_background_sync()
    return jsonify({
        "sync_result": sync_res,
        "vulcan_status": vulcan_service.get_vulcan_status(),
        "exams": homework_service.list_exams(),
    }), 200


@app.route("/api/v2/exams/connect", methods=["POST"])
def v2_exams_connect():
    payload = request.get_json(silent=True) or {}
    token = (payload.get("token") or payload.get("token_input") or "").strip()
    if not token:
        return jsonify({"success": False, "error": "token is required"}), 400
    res = vulcan_service.register_eduvulcan_device(token)
    _schedule_background_sync()
    code = 200 if res.get("success") else 400
    return jsonify({
        **res,
        "vulcan_status": vulcan_service.get_vulcan_status(),
        "exams": homework_service.list_exams(),
    }), code


@app.route("/api/v2/catchup", methods=["GET", "POST"])
def v2_catchup():
    if request.method == "GET":
        status_filter = request.args.get("status")
        deficits = _v2_list_deficits(status=status_filter)
        return jsonify({
            "deficits": deficits,
            "open_count": sum(1 for d in deficits if d.get("status") in ("open", "active")),
            "jetbrains": jetbrains_service.get_jetbrains_status(),
        }), 200

    payload = request.get_json(silent=True) or {}
    subject = (payload.get("subject") or "").strip()
    topic = (payload.get("topic") or "").strip()
    if not subject or not topic:
        return jsonify({"error": "subject and topic are required"}), 400

    upsert_fn = getattr(leveling_service, "upsert_material_deficit", leveling_service.add_material_deficit)
    item = upsert_fn(
        subject=subject,
        topic=topic,
        priority=payload.get("priority", 2),
        source_note=payload.get("source_note", ""),
        item_id=payload.get("id"),
    )
    req_status = (payload.get("status") or "").strip().lower()
    if req_status:
        if req_status not in _VALID_DEFICIT_STATUSES:
            return jsonify({"error": f"Invalid status '{req_status}'"}), 400
        if req_status != item.get("status"):
            item = _v2_update_deficit(item["id"], {"status": req_status}) or item

    _schedule_background_sync()
    return jsonify({"item": item, "deficits": _v2_list_deficits()}), 201


@app.route("/api/v2/catchup/<deficit_id>", methods=["PATCH", "DELETE"])
def v2_catchup_detail(deficit_id: str):
    if request.method == "DELETE":
        if hasattr(leveling_service, "delete_material_deficit"):
            deleted = leveling_service.delete_material_deficit(deficit_id)
        else:
            conn = get_connection()
            try:
                leveling_service.ensure_material_deficit_table(conn)
                cur = conn.execute("DELETE FROM material_deficit WHERE id = ?", (deficit_id,))
                conn.commit()
                deleted = cur.rowcount > 0
            finally:
                conn.close()
        if not deleted:
            return jsonify({"success": False, "error": "Deficit item not found"}), 404
        _schedule_background_sync()
        return jsonify({"success": True, "deleted_id": deficit_id, "deficits": _v2_list_deficits()}), 200

    payload = request.get_json(silent=True) or {}
    if payload.get("toggle") or not payload:
        res = leveling_service.toggle_material_deficit(deficit_id)
        if not res.get("success"):
            return jsonify({"error": res.get("error", "Deficit item not found")}), 404
        _schedule_background_sync()
        return jsonify({"item": res["item"], "deficits": _v2_list_deficits()}), 200

    updates = {}
    if "status" in payload and payload["status"] is not None:
        st = str(payload["status"]).strip().lower()
        if st not in _VALID_DEFICIT_STATUSES:
            return jsonify({"error": f"Invalid status '{st}'"}), 400
        updates["status"] = st
    for field in ("subject", "topic", "priority", "source_note"):
        if field in payload and payload[field] is not None:
            updates[field] = payload[field]

    updated = _v2_update_deficit(deficit_id, updates)
    if updated is None:
        return jsonify({"error": "Deficit item not found"}), 404
    _schedule_background_sync()
    return jsonify({"item": updated, "deficits": _v2_list_deficits()}), 200


@app.route("/api/v2/catchup/jetbrains", methods=["POST"])
def v2_catchup_jetbrains():
    payload = request.get_json(silent=True) or {}
    current = jetbrains_service.get_jetbrains_status()
    updates = {}

    if payload.get("topics_behind") is not None:
        updates["topics_behind"] = max(0, int(payload["topics_behind"]))
    elif payload.get("delta_topics") is not None:
        updates["topics_behind"] = max(0, int(current.get("topics_behind", 0)) + int(payload["delta_topics"]))
    elif (
        payload.get("problems_solved") is None
        and payload.get("delta_problems") is None
        and payload.get("interview_completed") is None
        and payload.get("log_minutes") is None
    ):
        updates["topics_behind"] = max(0, int(current.get("topics_behind", 0)) - 1)

    if payload.get("problems_solved") is not None:
        updates["problems_solved"] = max(0, int(payload["problems_solved"]))
    elif payload.get("delta_problems") is not None:
        updates["problems_solved"] = max(0, int(current.get("problems_solved", 0)) + int(payload["delta_problems"]))

    if payload.get("interview_completed") is not None:
        updates["interview_completed"] = bool(payload["interview_completed"])

    jb = jetbrains_service.update_jetbrains_status(updates) if updates else current

    session = None
    quota = None
    if payload.get("log_minutes") is not None and int(payload["log_minutes"]) > 0:
        try:
            date_iso = _resolve_v2_date(payload.get("date"))
        except ValueError:
            return jsonify({"error": "Invalid date; expected YYYY-MM-DD"}), 400
        mins = int(payload["log_minutes"])
        session = week_service.log_study_session(
            date_iso=date_iso,
            category="coding_club",
            title=str(payload.get("title") or f"JetBrains Coding Club ({mins}m)"),
            minutes=mins,
            subject="Informatyka",
        )
        quota = week_service.update_quota_progress(date_iso, "coding_club", delta=mins)

    _schedule_background_sync()
    resp = {"jetbrains": jb}
    if session is not None:
        resp["session"] = session
    if quota is not None:
        resp["updated_quota"] = quota
    return jsonify(resp), 200


@app.route("/api/v2/tum", methods=["GET"])
def v2_tum_scoreboard():
    try:
        date_iso = _resolve_v2_date(request.args.get("date"))
    except ValueError:
        return jsonify({"error": "Invalid date; expected YYYY-MM-DD"}), 400
    return jsonify(_build_v2_tum_scoreboard(date_iso)), 200


@app.route("/api/v2/tum/update", methods=["POST"])
def v2_tum_update():
    payload = request.get_json(silent=True) or {}
    try:
        date_iso = _resolve_v2_date(payload.get("date"))
    except ValueError:
        return jsonify({"error": "Invalid date; expected YYYY-MM-DD"}), 400

    conn = get_connection()
    try:
        tum_service.seed_tum_data_if_empty(conn)

        if payload.get("matura_id") is not None and payload.get("current_mock_percentage") is not None:
            tum_service.update_matura(
                int(payload["matura_id"]),
                float(payload["current_mock_percentage"]),
                notes=payload.get("notes"),
                conn=conn,
            )
        for item in payload.get("matura_updates") or []:
            mid = item.get("matura_id") or item.get("id")
            if mid is not None and item.get("current_mock_percentage") is not None:
                tum_service.update_matura(
                    int(mid),
                    float(item["current_mock_percentage"]),
                    notes=item.get("notes"),
                    conn=conn,
                )

        lang_level = payload.get("language_level") or payload.get("level")
        if lang_level and payload.get("status"):
            tum_service.update_language_status(str(lang_level).strip(), str(payload["status"]).strip(), conn=conn)

        if isinstance(payload.get("grade_entry"), dict):
            ge = payload["grade_entry"]
            tum_service.add_grade_entry(
                subject=ge.get("subject", ""),
                semester=int(ge.get("semester", 1)),
                raw_input=str(ge.get("raw_input", "")),
                weight=float(ge.get("weight", 1.0)),
                category=str(ge.get("category", "Grade")),
                description=str(ge.get("description", "")),
                date_str=ge.get("date"),
                conn=conn,
            )

        if payload.get("delete_grade_entry_id") is not None:
            tum_service.delete_grade_entry(int(payload["delete_grade_entry_id"]), conn=conn)

        if payload.get("grade_id") is not None:
            tum_service.update_grade(
                int(payload["grade_id"]),
                payload.get("actual_grade"),
                percentage=payload.get("percentage"),
                notes=payload.get("notes"),
                conn=conn,
            )
    finally:
        conn.close()

    _schedule_background_sync()
    return jsonify(_build_v2_tum_scoreboard(date_iso)), 200


@app.route("/api/v2/heatmap", methods=["GET"])
def v2_heatmap():
    raw_days = request.args.get("days")
    try:
        days = int(raw_days) if raw_days is not None and raw_days.strip() != "" else 112
        if days <= 0:
            return jsonify({"error": "days must be positive"}), 400
        end_date = _resolve_v2_date(request.args.get("end_date"))
    except ValueError:
        return jsonify({"error": "Invalid days or end_date parameter"}), 400

    return jsonify(week_service.get_adherence_heatmap(days=days, end_date=end_date)), 200


@app.route("/api/v2/exceptions/preview", methods=["POST"])
def v2_exceptions_preview():
    payload = request.get_json(silent=True) or {}
    if not payload.get("start_date") or not payload.get("end_date") or not payload.get("kind"):
        return jsonify({"error": "start_date, end_date, and kind are required"}), 400
    try:
        start_date = _resolve_v2_date(payload.get("start_date"))
        end_date = _resolve_v2_date(payload.get("end_date"))
        preview = week_service.preview_schedule_exception(
            start_date=start_date,
            end_date=end_date,
            kind=str(payload.get("kind") or ""),
            note=str(payload.get("note") or ""),
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify(preview), 200


@app.route("/api/v2/exceptions/apply", methods=["POST"])
def v2_exceptions_apply():
    payload = request.get_json(silent=True) or {}
    if not payload.get("start_date") or not payload.get("end_date") or not payload.get("kind"):
        return jsonify({"error": "start_date, end_date, and kind are required"}), 400
    try:
        start_date = _resolve_v2_date(payload.get("start_date"))
        end_date = _resolve_v2_date(payload.get("end_date"))
        redistribute = bool(payload.get("redistribute", True))
        applied = week_service.apply_schedule_exception(
            start_date=start_date,
            end_date=end_date,
            kind=str(payload.get("kind") or ""),
            note=str(payload.get("note") or ""),
            redistribute=redistribute,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    _schedule_background_sync()
    week_plan = capacity_planner.build_week_plan(start_date)
    return jsonify({**applied, "week_plan": week_plan}), 200


@app.route("/api/v2/triage", methods=["GET"])
def v2_triage_inbox():
    try:
        date_iso = _resolve_v2_date(request.args.get("date"))
    except ValueError:
        return jsonify({"error": "Invalid date format; expected YYYY-MM-DD"}), 400
    return jsonify(week_service.get_triage_inbox(today_iso=date_iso)), 200


@app.route("/api/v2/triage/exam/<int:exam_id>", methods=["POST"])
def v2_triage_exam_action(exam_id: int):
    payload = request.get_json(silent=True) or {}
    action = str(payload.get("action") or "").strip().lower()
    if action not in ("move_to_week", "done", "archive"):
        return jsonify({"error": "action must be 'move_to_week', 'done', or 'archive'"}), 400

    try:
        today_iso = _resolve_v2_date(payload.get("date"))
        target_date = (
            _resolve_v2_date(payload.get("target_date"))
            if payload.get("target_date")
            else today_iso
        )
    except ValueError:
        return jsonify({"error": "Invalid date format; expected YYYY-MM-DD"}), 400

    if action == "move_to_week":
        updated = homework_service.update_exam(
            exam_id=exam_id,
            exam_date=target_date,
            completed=False,
        )
    else:
        updated = homework_service.update_exam(exam_id=exam_id, completed=True)

    if updated is None:
        return jsonify({"error": "Exam not found"}), 404

    _schedule_background_sync()
    return jsonify(
        {
            "success": True,
            "action": action,
            "exam": updated,
            "triage": week_service.get_triage_inbox(today_iso=today_iso),
        }
    ), 200


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    host = os.environ.get("HOST", "0.0.0.0")
    print(f"==================================================")
    print(f"  HARNESS EXECUTIVE OS - SYNC SERVER ACTIVE")
    print(f"  Local Desktop View: http://localhost:{port}")
    print(f"  iPhone Companion:   http://localhost:{port}/mobile")
    print(f"==================================================")
    app.run(host=host, port=port, debug=False)
