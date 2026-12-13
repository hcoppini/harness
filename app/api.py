"""Direct Python-to-JavaScript bridge API for PyWebView."""

from typing import Dict, Any, List, Optional
from app.db import init_db
from app.services import (
    dashboard_service,
    today_service,
    tum_service,
    project_service,
    body_service,
    knowledge_service,
    school_service,
)
from engine import kill_list_controller, tum_calculator


class HarnessAPI:
    """Methods exposed directly to the frontend window.pywebview.api."""

    def __init__(self):
        # Ensure database and tables are ready
        init_db()
        self._last_sync_trigger = 0.0
        # Automatically sync on startup if configured
        self._trigger_auto_sync()

    def _trigger_auto_sync(self):
        """Asynchronously triggers two-way sync if auto_sync is enabled and configured."""
        import time
        import threading
        now = time.time()
        if now - self._last_sync_trigger < 1.0:
            return
        self._last_sync_trigger = now

        def _worker():
            try:
                from app.services import sync_service
                cfg = sync_service.get_sync_config()
                if cfg.get("auto_sync", True) and (cfg.get("web_url") or cfg.get("supabase_key")):
                    sync_service.sync_all()
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True).start()
        self._trigger_auto_gcalendar_sync()

    # --- Layer 0: DASHBOARD ---
    def get_dashboard(self, client_date: Optional[str] = None) -> Dict[str, Any]:
        """Returns heatmap matrix, upcoming 7-day forecast, and executive KPI summary."""
        return dashboard_service.get_dashboard_summary(client_date=client_date)

    # --- School, Homework & Quick Links ---
    def get_school_plan(self, date_str: Optional[str] = None, force_refresh: bool = False) -> Dict[str, Any]:
        """Returns today's school schedule from TM1 / staff.edu.pl."""
        if force_refresh:
            school_service.fetch_school_plan(force_refresh=True)
        lessons = school_service.get_lessons_for_date(date_str)
        return {"lessons": lessons, "date": date_str}

    def get_easy_links(self) -> List[Dict[str, Any]]:
        """Returns curated high-signal links."""
        return school_service.get_easy_links()

    def add_easy_link(self, name: str, url: str, category: str = "custom", desc: str = "") -> Dict[str, Any]:
        """Adds a new quick link."""
        return school_service.add_easy_link(name, url, category, desc)

    def update_easy_link(self, index: int, name: str, url: str, category: str = "custom", desc: str = "") -> bool:
        """Updates an existing quick link."""
        return school_service.update_easy_link(index, name, url, category, desc)

    def delete_easy_link(self, index: int) -> bool:
        """Deletes a quick link by index."""
        return school_service.delete_easy_link(index)

    def open_external_url(self, url: str) -> bool:
        """Opens safe HTTP/HTTPS URL in default Windows browser."""
        return school_service.open_external_url(url)

    def get_upcoming_homework(self, date_str: Optional[str] = None) -> List[Dict[str, Any]]:
        from app.services import homework_service
        return homework_service.get_upcoming_homework(today_str=date_str)

    def prune_expired_homework(self, date_str: Optional[str] = None) -> int:
        from app.services import homework_service
        res = homework_service.prune_expired_homework(today_str=date_str)
        if res > 0:
            self._trigger_auto_sync()
        return res

    def get_homework_for_date(self, date_str: Optional[str] = None) -> List[Dict[str, Any]]:
        from app.services import homework_service
        return homework_service.get_homework_for_date(date_str)

    def add_homework(
        self,
        subject: str,
        title: str,
        due_date: str,
        priority: int = 1,
        notes: str = "",
        source: str = "manual",
    ) -> Dict[str, Any]:
        from app.services import homework_service, sync_service
        res = homework_service.add_homework(subject, title, due_date, priority, notes, source)
        if res and isinstance(res, dict) and res.get("id"):
            sync_service.upsert_remote_item("homework_items", "id", {
                "id": res["id"],
                "subject": res.get("subject", subject),
                "title": res.get("title", title),
                "due_date": res.get("due_date", due_date),
                "priority": res.get("priority", priority),
                "notes": res.get("notes", notes),
                "source": res.get("source", source),
                "completed": bool(res.get("completed", False)),
            }, async_mode=True)
        self._trigger_auto_sync()
        return res

    def toggle_homework(self, hw_id: int) -> Dict[str, Any]:
        from app.services import homework_service, sync_service
        res = homework_service.toggle_homework(hw_id)
        if res and isinstance(res, dict) and "completed" in res:
            sync_service.upsert_remote_item("homework_items", "id", {
                "id": hw_id,
                "completed": bool(res["completed"]),
            }, async_mode=True)
        self._trigger_auto_sync()
        return res

    def delete_homework(self, hw_id: int) -> bool:
        from app.services import homework_service, sync_service
        res = homework_service.delete_homework(hw_id)
        sync_service.delete_remote_item("homework_items", "id", hw_id, async_mode=True)
        self._trigger_auto_sync()
        return res

    def get_upcoming_exams(self, limit: int = 15, date_str: Optional[str] = None) -> List[Dict[str, Any]]:
        from app.services import homework_service
        return homework_service.get_upcoming_exams(limit=limit, today_str=date_str)

    def add_exam(self, subject: str, title: str, exam_date: str, scope: str = "") -> Dict[str, Any]:
        from app.services import homework_service, sync_service
        res = homework_service.add_exam(subject, title, exam_date, scope)
        if res and isinstance(res, dict) and res.get("id"):
            sync_service.upsert_remote_item("school_exams", "id", {
                "id": res["id"],
                "subject": res.get("subject", subject),
                "title": res.get("title", title),
                "exam_date": res.get("exam_date", exam_date),
                "scope": res.get("scope", scope),
                "completed": bool(res.get("completed", False)),
                "result_percentage": res.get("result_percentage"),
            }, async_mode=True)
        self._trigger_auto_sync()
        return res

    def toggle_exam(self, exam_id: int, result_percentage: Optional[float] = None) -> bool:
        from app.services import homework_service, sync_service
        res = homework_service.toggle_exam(exam_id, result_percentage)
        sync_service.upsert_remote_item("school_exams", "id", {
            "id": exam_id,
            "completed": bool(res),
            "result_percentage": result_percentage,
        }, async_mode=True)
        self._trigger_auto_sync()
        return res

    def delete_exam(self, exam_id: int) -> bool:
        from app.services import homework_service, sync_service
        res = homework_service.delete_exam(exam_id)
        sync_service.delete_remote_item("school_exams", "id", exam_id, async_mode=True)
        self._trigger_auto_sync()
        return res

    def import_school_data(self, json_str: str) -> bool:
        from app.services import homework_service
        res = homework_service.import_school_data_json(json_str)
        self._trigger_auto_sync()
        return res

    def quick_add_verbal_obligation(
        self,
        subject: str,
        obligation_type: str,
        date_str: str,
        scope: str = "",
    ) -> Dict[str, Any]:
        """
        Instantly logs a verbal test, kartkówka, or homework in 3 seconds directly from Cockpit.
        Replicates directly to Supabase cloud.
        """
        from app.services import homework_service, sync_service
        s = subject.strip()
        t = (obligation_type or "Kartkówka").strip()
        dt = date_str.strip()
        topics = scope.strip()

        if t.lower() in ("zadanie domowe", "homework", "hw"):
            title = topics if topics else f"Zadanie domowe: {s}"
            res = homework_service.add_homework(subject=s, title=title, due_date=dt, priority=2, notes=topics)
            if res and isinstance(res, dict) and res.get("id"):
                sync_service.upsert_remote_item("homework_items", "id", {
                    "id": res["id"],
                    "subject": s,
                    "title": title,
                    "due_date": dt,
                    "completed": False,
                    "priority": 2,
                    "notes": topics,
                }, async_mode=True)
            self._trigger_auto_sync()
            return {"success": True, "type": "homework", "item": res}
        else:
            full_title = f"{t}: {topics}" if topics else t
            res = homework_service.add_exam(subject=s, title=full_title, exam_date=dt, scope=topics)
            if res and isinstance(res, dict) and res.get("id"):
                sync_service.upsert_remote_item("school_exams", "id", {
                    "id": res["id"],
                    "subject": s,
                    "title": full_title,
                    "exam_date": dt,
                    "scope": topics,
                    "completed": False,
                }, async_mode=True)
            self._trigger_auto_sync()
            return {"success": True, "type": "exam", "item": res}


    # --- Layer 1: TODAY ---
    def get_today(self, date_str: Optional[str] = None) -> Dict[str, Any]:
        """Returns today's tasks, daily log, auto-resolved schedule (A/B/C), and gym routine."""
        tasks = today_service.get_today_tasks(date_str)
        log = today_service.get_daily_log(date_str)
        schedule = today_service.get_schedule_for_date(date_str)
        gym_routine = today_service.get_gym_routine_for_date(date_str)
        return {
            "tasks": tasks,
            "log": log,
            "schedule": schedule,
            "gym_routine": gym_routine,
        }

    def add_task(self, title: str, category: str = "personal", is_tum: bool = False, date_str: Optional[str] = None) -> Dict[str, Any]:
        from app.services import sync_service
        res = today_service.add_task(title, category, is_tum, date_str)
        if res and isinstance(res, dict) and res.get("id"):
            sync_service.upsert_remote_item("tasks", "id", {
                "id": res["id"],
                "title": res.get("title", title),
                "category": res.get("category", category),
                "is_tum": bool(res.get("is_tum", is_tum)),
                "completed": bool(res.get("completed", False)),
                "date": res.get("date", date_str),
                "rollover_count": res.get("rollover_count", 0),
            }, async_mode=True)
        self._trigger_auto_sync()
        return res

    def toggle_task(self, task_id: int) -> Dict[str, Any]:
        from app.services import sync_service
        res = today_service.toggle_task(task_id)
        if res and isinstance(res, dict) and "completed" in res:
            sync_service.upsert_remote_item("tasks", "id", {
                "id": task_id,
                "completed": bool(res["completed"]),
                "completed_at": res.get("completed_at"),
            }, async_mode=True)
        self._trigger_auto_sync()
        return res

    def delete_task(self, task_id: int) -> bool:
        from app.services import sync_service
        res = today_service.delete_task(task_id)
        sync_service.delete_remote_item("tasks", "id", task_id, async_mode=True)
        self._trigger_auto_sync()
        return res

    def rollover_tasks(self, target_date_str: Optional[str] = None) -> int:
        res = today_service.rollover_tasks(target_date_str)
        self._trigger_auto_sync()
        return res

    def update_daily_log(
        self,
        date_str: Optional[str] = None,
        scratchpad: Optional[str] = None,
        wake_time: Optional[str] = None,
        sleep_time: Optional[str] = None,
        reflection_worked: Optional[str] = None,
        reflection_slipped: Optional[str] = None,
        reflection_tomorrow: Optional[str] = None,
        completed_blocks: Optional[str] = None,
        completed_exercises: Optional[str] = None,
    ) -> Dict[str, Any]:
        from app.services import sync_service
        res = today_service.update_daily_log(
            date_str=date_str,
            scratchpad=scratchpad,
            wake_time=wake_time,
            sleep_time=sleep_time,
            reflection_worked=reflection_worked,
            reflection_slipped=reflection_slipped,
            reflection_tomorrow=reflection_tomorrow,
            completed_blocks=completed_blocks,
            completed_exercises=completed_exercises,
        )
        if res and isinstance(res, dict) and res.get("date"):
            sync_service.upsert_remote_item("daily_logs", "date", {
                "date": res["date"],
                "scratchpad": res.get("scratchpad") or "",
                "wake_time": res.get("wake_time") or "",
                "sleep_time": res.get("sleep_time") or "",
                "reflection_worked": res.get("reflection_worked") or "",
                "reflection_slipped": res.get("reflection_slipped") or "",
                "reflection_tomorrow": res.get("reflection_tomorrow") or "",
                "completed_blocks": res.get("completed_blocks") or "",
                "completed_exercises": res.get("completed_exercises") or "",
                "updated_at": res.get("updated_at"),
            }, async_mode=True)
        self._trigger_auto_sync()
        return res

    # --- Kill List Drawer & Execution Engine (Harness 2.1) ---
    def get_kill_list(self, date_str: Optional[str] = None) -> Dict[str, Any]:
        """Returns Kill List items for library session, enforcing 3-Item Rule & Evening Lock."""
        return kill_list_controller.get_kill_list(date_str)

    def add_kill_item(
        self,
        category: str,
        title: str,
        action_type: str,
        target_path: str,
        target_spec: str = "",
        station_deliverable_id: Optional[str] = None,
        quantity: int = 1,
        date_str: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Adds an item to the Kill List (max 3 items per session)."""
        from app.services import sync_service
        res = kill_list_controller.add_kill_item(
            category=category,
            title=title,
            action_type=action_type,
            target_path=target_path,
            target_spec=target_spec,
            station_deliverable_id=station_deliverable_id,
            quantity=quantity,
            date_str=date_str,
        )
        if res and isinstance(res, dict) and res.get("item"):
            item = res["item"]
            sync_service.upsert_remote_item("kill_list_items", "id", {
                "id": item.get("id"),
                "date": item.get("date", date_str),
                "category": item.get("category", category),
                "title": item.get("title", title),
                "action_type": item.get("action_type", action_type),
                "target_path": item.get("target_path", target_path),
                "target_spec": item.get("target_spec", target_spec),
                "station_deliverable_id": item.get("station_deliverable_id", station_deliverable_id),
                "completed": bool(item.get("completed", False)),
            }, async_mode=True)
        self._trigger_auto_sync()
        return res

    def complete_kill_item(self, item_id: str) -> Dict[str, Any]:
        """Marks kill item done and atomically increments connected station deliverable."""
        from app.services import sync_service
        res = kill_list_controller.complete_kill_item(item_id)
        if res and isinstance(res, dict) and "completed" in res:
            sync_service.upsert_remote_item("kill_list_items", "id", {
                "id": item_id,
                "completed": bool(res["completed"]),
            }, async_mode=True)
        self._trigger_auto_sync()
        return res

    def toggle_kill_item(self, item_id: str) -> Dict[str, Any]:
        """Toggles kill item done status and syncs station deliverable counter."""
        from app.services import sync_service
        res = kill_list_controller.toggle_kill_item(item_id)
        if res and isinstance(res, dict) and "completed" in res:
            sync_service.upsert_remote_item("kill_list_items", "id", {
                "id": item_id,
                "completed": bool(res["completed"]),
            }, async_mode=True)
        self._trigger_auto_sync()
        return res

    def delete_kill_item(self, item_id: str) -> bool:
        """Deletes a kill item from the daily list."""
        from app.services import sync_service
        res = kill_list_controller.delete_kill_item(item_id)
        sync_service.delete_remote_item("kill_list_items", "id", item_id, async_mode=True)
        self._trigger_auto_sync()
        return res

    def launch_kill_item(self, action_type: str, target_path: str) -> Dict[str, Any]:
        """Directly triggers native OS / browser launcher for PDF, URL, or VS Code workspace."""
        return kill_list_controller.launch_kill_item(action_type, target_path)

    def update_deliverable_progress(
        self, deliverable_id: str, new_count: Optional[int] = None, delta: Optional[int] = None
    ) -> Dict[str, Any]:
        """Directly sets or adjusts countable progress on a Metro deliverable."""
        from app.services import sync_service
        res = kill_list_controller.update_deliverable_progress(deliverable_id, new_count=new_count, delta=delta)
        if res and isinstance(res, dict) and res.get("deliverable_id"):
            sync_service.upsert_remote_item("station_deliverable_progress", "deliverable_id", {
                "deliverable_id": res["deliverable_id"],
                "completed_count": res.get("completed_count", 0),
                "total_required": res.get("total_required", 1),
                "unit_label": res.get("unit_label", "reps"),
                "is_completed": bool(res.get("is_completed", 0)),
            }, async_mode=True)
        self._trigger_auto_sync()
        return res

    def log_study_reps(self, deliverable_id: str, count: int, notes: str = "") -> Dict[str, Any]:
        """Registers positive study volume (e.g. 20 German words or 3 LeetCode problems)."""
        res = kill_list_controller.log_study_reps(deliverable_id, count=count, notes=notes)
        self._trigger_auto_sync()
        return res

    def auto_populate_kill_list(self, date_str: Optional[str] = None) -> Dict[str, Any]:
        """Auto-populates daily Kill List with up to 3 optimal targets (exam defense, LeetCode, Math/German)."""
        res = kill_list_controller.auto_populate_kill_list(date_str)
        self._trigger_auto_sync()
        return res

    # --- Layer 2: TUM & Metro ---
    def get_tum_overview(self) -> Dict[str, Any]:
        return tum_service.get_tum_overview()

    def add_grade_entry(
        self,
        subject: str,
        semester: int,
        raw_input: str,
        weight: float = 1.0,
        category: str = "Grade",
        description: str = "",
        date_str: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Logs an individual grade (supports 4+, 17/17, 85%, np, bz), recalculating subject average instantly."""
        from app.services import sync_service
        res = tum_service.add_grade_entry(
            subject=subject,
            semester=semester,
            raw_input=raw_input,
            weight=weight,
            category=category,
            description=description,
            date_str=date_str,
        )
        if res and isinstance(res, dict) and res.get("id"):
            sync_service.upsert_remote_item("tum_grade_entries", "id", {
                "id": res["id"],
                "subject": res.get("subject", subject),
                "semester": res.get("semester", semester),
                "raw_input": res.get("raw_input", raw_input),
                "numeric_value": res.get("numeric_value"),
                "weight": res.get("weight", weight),
                "category": res.get("category", category),
                "description": res.get("description", description),
                "date": res.get("date", date_str),
                "counts_in_average": bool(res.get("counts_in_average", True)),
            }, async_mode=True)
        self._trigger_auto_sync()
        return res

    def delete_grade_entry(self, entry_id: int) -> bool:
        """Removes a grade entry and updates running average."""
        from app.services import sync_service
        res = tum_service.delete_grade_entry(entry_id)
        sync_service.delete_remote_item("tum_grade_entries", "id", entry_id, async_mode=True)
        self._trigger_auto_sync()
        return res

    def get_grade_entries(
        self, subject: Optional[str] = None, semester: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """Returns all grade entries, optionally filtered."""
        return tum_service.get_grade_entries(subject=subject, semester=semester)

    def calculate_tum_aptitude(
        self, gpa_pl: float, math_pl: float, cs_pl: float, lang_pl: float
    ) -> Dict[str, Any]:
        """Computes TUM Stage 1 Aptitude Assessment (0-100 pts) using Bavarian Formula."""
        return tum_calculator.calculate_tum_aptitude_score(gpa_pl, math_pl, cs_pl, lang_pl)

    def get_station_deliverables(self, station_id: str = "sep-2026") -> List[Dict[str, Any]]:
        """Returns deliverables with counter progress for active station."""
        return kill_list_controller.get_station_deliverables(station_id)

    def get_station_pace_velocity(
        self, station_id: str = "sep-2026", date_str: Optional[str] = None
    ) -> Dict[str, Any]:
        """Station Velocity Indicator (Ghost Beacon) calculating Pace Deficit or Optimal Velocity."""
        return kill_list_controller.get_station_pace_velocity(station_id, date_str)

    def update_grade(
        self,
        grade_id: int,
        actual_grade: Optional[float],
        percentage: Optional[float] = None,
        notes: Optional[str] = None,
    ) -> bool:
        from app.services import sync_service
        res = tum_service.update_grade(grade_id, actual_grade, percentage, notes)
        sync_service.upsert_remote_item("tum_grades", "id", {
            "id": grade_id,
            "actual_grade": actual_grade,
            "percentage": percentage,
            "notes": notes or "",
        }, async_mode=True)
        self._trigger_auto_sync()
        return res

    def update_matura(self, matura_id: int, current_mock_percentage: float, notes: Optional[str] = None) -> bool:
        from app.services import sync_service
        res = tum_service.update_matura(matura_id, current_mock_percentage, notes)
        sync_service.upsert_remote_item("tum_matura", "id", {
            "id": matura_id,
            "current_mock_percentage": current_mock_percentage,
            "notes": notes or "",
        }, async_mode=True)
        self._trigger_auto_sync()
        return res

    def update_language_status(self, level: str, status: str) -> bool:
        from app.services import sync_service
        res = tum_service.update_language_status(level, status)
        sync_service.upsert_remote_item("tum_language", "level", {
            "level": level,
            "status": status,
        }, async_mode=True)
        self._trigger_auto_sync()
        return res

    def get_metro_roadmap(self) -> Dict[str, Any]:
        return tum_service.get_metro_roadmap()

    def update_station_status(self, station_id: str, status: str) -> bool:
        res = tum_service.update_station_status(station_id, status)
        self._trigger_auto_sync()
        return res

    def toggle_station_deliverable(self, station_id: str, deliverable_key: str) -> Dict[str, Any]:
        res = tum_service.toggle_station_deliverable(station_id, deliverable_key)
        self._trigger_auto_sync()
        return res

    def toggle_station_sidequest(self, station_id: str, sidequest_id: str) -> Dict[str, Any]:
        res = tum_service.toggle_station_sidequest(station_id, sidequest_id)
        self._trigger_auto_sync()
        return res

    def advance_station(self, station_id: str, pass_over_unfinished: bool = True) -> Dict[str, Any]:
        res = tum_service.advance_station(station_id, pass_over_unfinished)
        self._trigger_auto_sync()
        return res

    def pass_over_station_deliverable(self, station_id: str, deliverable_key: str) -> Dict[str, Any]:
        res = tum_service.pass_over_station_deliverable(station_id, deliverable_key)
        self._trigger_auto_sync()
        return res

    def get_all_configs(self) -> Dict[str, Any]:
        return tum_service.get_all_configs()

    def import_config(self, config_type: str, json_content: str) -> bool:
        res = tum_service.import_config(config_type, json_content)
        self._trigger_auto_sync()
        return res

    # --- Layer 3: PROJECTS ---
    def get_projects(self) -> List[Dict[str, Any]]:
        return project_service.get_all_projects()

    def add_project(
        self,
        name: str,
        description: str,
        local_path: str = "",
        github_url: str = "",
        current_milestone: str = "",
        next_action: str = "",
        deadline: str = "",
        notes: str = "",
        status: str = "active",
    ) -> Dict[str, Any]:
        from app.services import sync_service
        res = project_service.add_project(
            name=name,
            description=description,
            local_path=local_path,
            github_url=github_url,
            current_milestone=current_milestone,
            next_action=next_action,
            deadline=deadline,
            notes=notes,
            status=status,
        )
        if res and isinstance(res, dict) and res.get("id"):
            sync_service.upsert_remote_item("projects", "id", {
                "id": res["id"],
                "name": name,
                "description": description,
                "local_path": local_path,
                "github_url": github_url,
                "current_milestone": current_milestone,
                "next_action": next_action,
                "deadline": deadline,
                "notes": notes,
                "status": status,
            }, async_mode=True)
        self._trigger_auto_sync()
        return res

    def update_project(
        self,
        project_id: int,
        name: Optional[str] = None,
        description: Optional[str] = None,
        status: Optional[str] = None,
        current_milestone: Optional[str] = None,
        next_action: Optional[str] = None,
        deadline: Optional[str] = None,
        local_path: Optional[str] = None,
        github_url: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> bool:
        from app.services import sync_service
        res = project_service.update_project(
            project_id=project_id,
            name=name,
            description=description,
            status=status,
            current_milestone=current_milestone,
            next_action=next_action,
            deadline=deadline,
            local_path=local_path,
            github_url=github_url,
            notes=notes,
        )
        payload = {"id": project_id}
        if name is not None: payload["name"] = name
        if description is not None: payload["description"] = description
        if status is not None: payload["status"] = status
        if current_milestone is not None: payload["current_milestone"] = current_milestone
        if next_action is not None: payload["next_action"] = next_action
        if deadline is not None: payload["deadline"] = deadline
        if local_path is not None: payload["local_path"] = local_path
        if github_url is not None: payload["github_url"] = github_url
        if notes is not None: payload["notes"] = notes
        sync_service.upsert_remote_item("projects", "id", payload, async_mode=True)
        self._trigger_auto_sync()
        return res

    def delete_project(self, project_id: int) -> bool:
        from app.services import sync_service
        res = project_service.delete_project(project_id)
        sync_service.delete_remote_item("projects", "id", project_id, async_mode=True)
        self._trigger_auto_sync()
        return res

    def open_project_folder(self, local_path: str) -> bool:
        return project_service.open_local_path(local_path)

    def open_in_vscode(self, local_path: str) -> bool:
        return project_service.open_in_vscode(local_path)

    def open_terminal(self, local_path: str) -> bool:
        return project_service.open_terminal(local_path)

    def get_git_repos_summary(self) -> List[Dict[str, Any]]:
        from app.services import github_service
        return github_service.get_all_active_repos_summary()

    # --- Layer 4: BODY / LIFE ---
    def get_body_summary(self) -> Dict[str, Any]:
        return body_service.get_weekly_workout_summary()

    def get_body_history(self, limit: int = 30) -> List[Dict[str, Any]]:
        return body_service.get_body_metrics_history(limit)

    def log_body_metric(
        self,
        weight_kg: float,
        calories_met: bool = False,
        protein_met: bool = False,
        notes: str = "",
        date_str: Optional[str] = None,
    ) -> Dict[str, Any]:
        from app.services import sync_service
        res = body_service.log_body_metric(weight_kg, calories_met, protein_met, notes, date_str)
        if res and isinstance(res, dict) and res.get("id"):
            sync_service.upsert_remote_item("body_metrics", "id", {
                "id": res["id"],
                "date": res.get("date", date_str),
                "weight_kg": weight_kg,
                "calories_met": bool(calories_met),
                "protein_met": bool(protein_met),
                "notes": notes or "",
            }, async_mode=True)
        self._trigger_auto_sync()
        return res

    def log_workout(
        self,
        workout_type: str,
        details: str,
        intensity: int = 7,
        date_str: Optional[str] = None,
    ) -> Dict[str, Any]:
        from app.services import sync_service
        res = body_service.log_workout(workout_type, details, intensity, date_str)
        if res and isinstance(res, dict) and res.get("id"):
            sync_service.upsert_remote_item("workouts", "id", {
                "id": res["id"],
                "date": res.get("date", date_str),
                "workout_type": workout_type,
                "details": details or "",
                "intensity": intensity,
            }, async_mode=True)
        self._trigger_auto_sync()
        return res

    # --- Layer 5: KNOWLEDGE ---
    def get_knowledge(self, category: Optional[str] = None) -> List[Dict[str, Any]]:
        return knowledge_service.get_all_knowledge(category)

    def save_knowledge_item(
        self,
        title: str,
        category: str,
        content: str,
        tags: str = "",
        item_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        res = knowledge_service.save_knowledge_item(title, category, content, tags, item_id)
        self._trigger_auto_sync()
        return res

    def delete_knowledge_item(self, item_id: int) -> bool:
        res = knowledge_service.delete_knowledge_item(item_id)
        self._trigger_auto_sync()
        return res

    # --- Cross-Device Cloud & Web Sync ---
    def sync_now(self) -> Dict[str, Any]:
        from app.services import sync_service
        return sync_service.sync_all()

    def test_supabase_sync(self, supabase_url: Optional[str] = None, supabase_key: Optional[str] = None) -> Dict[str, Any]:
        """Tests Supabase connection and verifies existence of all required schema tables."""
        from app.services import sync_service
        return sync_service.test_supabase_connection(supabase_url, supabase_key)

    def push_local_to_supabase(self) -> Dict[str, Any]:
        """Pushes all local PC data (homework, exams, grades, logs, tasks) to Supabase cloud."""
        from app.services import sync_service
        return sync_service.push_all_local_to_supabase()

    def pull_supabase_to_local(self) -> Dict[str, Any]:
        """Pulls cloud data from Supabase and hydrates local database."""
        from app.services import sync_service
        return sync_service.pull_all_supabase_to_local()

    def get_sync_status(self) -> Dict[str, Any]:
        from app.services import sync_service
        cfg = sync_service.get_sync_config()
        has_key = bool(cfg.get("supabase_key"))
        has_url = bool(cfg.get("supabase_url"))
        has_web = bool(cfg.get("web_url"))
        local_detected = sync_service.probe_local_server() if not has_web else None
        configured = (has_key and has_url) or has_web or bool(local_detected)
        status = "synced" if cfg.get("last_synced_at") else ("ready" if configured else "unconfigured")
        return {
            "status": status,
            "supabase_url": cfg.get("supabase_url", ""),
            "has_key": has_key,
            "has_url": has_url,
            "web_url": cfg.get("web_url", ""),
            "has_web_url": has_web,
            "local_detected_url": local_detected or "",
            "last_synced_at": cfg.get("last_synced_at"),
            "auto_sync": cfg.get("auto_sync", True),
        }

    def save_sync_settings(
        self,
        web_url: str = "",
        supabase_key: str = "",
        supabase_url: Optional[str] = None,
        auto_sync: bool = True,
    ) -> Dict[str, Any]:
        """Saves Web URL and Supabase credentials in a single call."""
        from app.services import sync_service
        cfg = sync_service.get_sync_config()
        if web_url is not None:
            clean_web = web_url.strip()
            if clean_web and not clean_web.startswith("http://") and not clean_web.startswith("https://"):
                clean_web = f"http://{clean_web}"
            cfg["web_url"] = clean_web.rstrip("/")
        if supabase_key is not None:
            cfg["supabase_key"] = supabase_key.strip()
        if supabase_url is not None:
            clean_url = supabase_url.strip().rstrip("/")
            cfg["supabase_url"] = clean_url
        cfg["auto_sync"] = bool(auto_sync)
        sync_service.save_sync_config(cfg)
        return self.get_sync_status()

    def configure_sync(self, supabase_url: str, supabase_key: str, auto_sync: bool = True) -> bool:
        from app.services import sync_service
        cfg = sync_service.get_sync_config()
        cfg["supabase_url"] = supabase_url.strip()
        cfg["supabase_key"] = supabase_key.strip()
        cfg["auto_sync"] = auto_sync
        sync_service.save_sync_config(cfg)
        return True

    def configure_web_sync(self, web_url: str, auto_sync: bool = True) -> bool:
        from app.services import sync_service
        cfg = sync_service.get_sync_config()
        cfg["web_url"] = web_url.strip().rstrip("/")
        cfg["auto_sync"] = auto_sync
        sync_service.save_sync_config(cfg)
        return True

    def get_pending_conflicts(self) -> List[Dict[str, Any]]:
        """Returns unresolved two-way sync conflicts."""
        from app.services import sync_service
        return sync_service.get_pending_conflicts()

    def resolve_sync_conflict(self, conflict_id: str, resolution_choice: str = "remote") -> Dict[str, Any]:
        """Resolves a pending sync conflict with the chosen authority ('local' or 'remote')."""
        from app.services import sync_service
        res = sync_service.resolve_sync_conflict(conflict_id, resolution_choice)
        if res.get("success"):
            self._trigger_auto_sync()
        return res

    # --- Harness 3.0: Vulcan UONET+ & Adaptive Workload Governor ---
    def get_workload_analysis(self, target_date: Optional[str] = None) -> Dict[str, Any]:
        from engine import workload_governor
        return workload_governor.get_workload_analysis(target_date)

    def get_operating_mode(self) -> str:
        from engine import workload_governor
        return workload_governor.get_operating_mode()

    def set_operating_mode(self, mode: str) -> Dict[str, Any]:
        from engine import workload_governor
        res = workload_governor.set_operating_mode(mode)
        self._trigger_auto_sync()
        return res

    def get_recommended_kill_items(self, date_str: Optional[str] = None) -> List[Dict[str, Any]]:
        from engine import workload_governor
        return workload_governor.get_recommended_kill_items(date_str)

    def enqueue_progressive_deliverable(self, deliverable_id: str, date_str: Optional[str] = None) -> Dict[str, Any]:
        from engine import kill_list_controller
        res = kill_list_controller.enqueue_progressive_deliverable(deliverable_id, date_str)
        self._trigger_auto_sync()
        return res

    def enqueue_exam_prep(self, exam_id: int, date_str: Optional[str] = None) -> Dict[str, Any]:
        from engine import kill_list_controller
        res = kill_list_controller.enqueue_exam_prep(exam_id, date_str)
        self._trigger_auto_sync()
        return res

    def enqueue_homework_prep(self, hw_id: int, date_str: Optional[str] = None) -> Dict[str, Any]:
        from engine import kill_list_controller
        res = kill_list_controller.enqueue_homework_prep(hw_id, date_str)
        self._trigger_auto_sync()
        return res

    def sync_vulcan_data(self, client_date: Optional[str] = None, force_refresh: bool = False) -> Dict[str, Any]:
        from app.services import vulcan_service
        res = vulcan_service.sync_vulcan_data(client_date, force_refresh)
        try:
            conn = sync_service.get_connection()
            sync_service.sync_school_exams(conn)
            conn.close()
        except Exception:
            pass
        self._trigger_auto_sync()
        return res

    def get_vulcan_config(self) -> Dict[str, Any]:
        from app.services import vulcan_service
        return vulcan_service.get_vulcan_config()

    def save_vulcan_config(self, config: Dict[str, Any]) -> bool:
        from app.services import vulcan_service
        return vulcan_service.save_vulcan_config(config)

    def register_eduvulcan(self, token_input: str) -> Dict[str, Any]:
        from app.services import vulcan_service
        res = vulcan_service.register_eduvulcan_device(token_input)
        self._trigger_auto_sync()
        return res

    def get_vulcan_status(self) -> Dict[str, Any]:
        from app.services import vulcan_service
        return vulcan_service.get_vulcan_status()

    def disconnect_vulcan(self) -> bool:
        from app.services import vulcan_service
        res = vulcan_service.disconnect_vulcan()
        self._trigger_auto_sync()
        return res

    def add_manual_exam(self, subject: str, title: str, exam_date: str, scope: str = "", weight: int = 2) -> Dict[str, Any]:
        from app.services import vulcan_service
        res = vulcan_service.add_manual_exam(subject, title, exam_date, scope, weight)
        self._trigger_auto_sync()
        return res

    def auto_sync_vulcan(self, client_date: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Silently auto-syncs Vulcan if configured and last sync is older than 20 minutes or 3pm due."""
        from app.services import vulcan_service
        res = vulcan_service.auto_sync_vulcan_if_needed(client_date)
        if res:
            self._trigger_auto_sync()
        return res

    def check_daily_vulcan_sync(self, force: bool = False) -> Optional[Dict[str, Any]]:
        """Checks and runs 3:00 PM scheduled sync if due today."""
        from app.services import vulcan_service
        res = vulcan_service.check_and_run_daily_3pm_sync(force=force)
        if res:
            self._trigger_auto_sync()
        return res

    def setup_windows_vulcan_sync(self, target_time: str = "15:00") -> bool:
        """Registers Windows Task Scheduler 3:00 PM daily task."""
        from app.services import vulcan_service
        return vulcan_service.setup_windows_scheduled_sync(target_time)

    # --- Book Reading Tracker (1 Book/Month) ---
    def get_book_reading_status(self, date_str: Optional[str] = None) -> Dict[str, Any]:
        """Returns active book, daily reading quota, current pace, and progress."""
        from app.services import book_service
        return book_service.get_active_book(date_str)

    def log_reading_progress(
        self,
        end_page: int,
        start_page: Optional[int] = None,
        book_id: Optional[int] = None,
        notes: str = "",
        date_str: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Logs daily page-to-page reading progress."""
        from app.services import book_service
        res = book_service.log_reading_progress(
            end_page=end_page,
            start_page=start_page,
            book_id=book_id,
            notes=notes,
            date_str=date_str,
        )
        self._trigger_auto_sync()
        return res

    def update_book_details(
        self,
        book_id: int,
        title: str,
        author: str = "",
        total_pages: int = 300,
        current_page: int = 0,
    ) -> Dict[str, Any]:
        """Updates active book details or sets a new title."""
        from app.services import book_service
        res = book_service.update_book_details(
            book_id=book_id,
            title=title,
            author=author,
            total_pages=total_pages,
            current_page=current_page,
        )
        self._trigger_auto_sync()
        return res

    # --- AI Diary, Executive Coach & Reflection ---
    def get_diary_conversation(self, date_str: Optional[str] = None) -> Dict[str, Any]:
        """Retrieves conversational messages and structured reflection for the selected day."""
        from app.services import diary_service
        return diary_service.get_diary_conversation(date_str)

    def send_diary_message(
        self,
        user_message: str,
        stance: str = "coach",
        date_str: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Sends raw thought to the AI coach/friend/mirror and returns conversational response."""
        from app.services import diary_service
        res = diary_service.send_diary_message(
            user_message=user_message,
            stance=stance,
            date_str=date_str,
        )
        self._trigger_auto_sync()
        return res

    def synthesize_diary_session(
        self,
        date_str: Optional[str] = None,
        auto_push_tasks: bool = True,
    ) -> Dict[str, Any]:
        """Distills raw chat conversation into structured executive takeaways and action items."""
        from app.services import diary_service
        res = diary_service.synthesize_diary_session(
            date_str=date_str,
            auto_push_tasks=auto_push_tasks,
        )
        self._trigger_auto_sync()
        return res

    # --- A2UI Protocol: Dynamic Outings, Plan Rearrangement & Ollama/Free Cloud Bridge ---
    def get_a2ui_status(self) -> Dict[str, Any]:
        from app.services import a2ui_planner_service
        return a2ui_planner_service.get_a2ui_status()

    def get_a2ui_outings(self) -> List[Dict[str, Any]]:
        from app.services import a2ui_planner_service
        return a2ui_planner_service.get_outings()

    def send_a2ui_message(
        self,
        user_message: str,
        stance: str = "coach",
        date_str: Optional[str] = None,
    ) -> Dict[str, Any]:
        from app.services import a2ui_planner_service
        res = a2ui_planner_service.process_plan_message(
            user_message=user_message,
            stance=stance,
            date_str=date_str,
        )
        self._trigger_auto_sync()
        return res

    def apply_a2ui_action(
        self,
        action_name: str,
        payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        from app.services import a2ui_planner_service
        res = a2ui_planner_service.apply_a2ui_action(action_name, payload or {})
        if action_name in ("apply_outing", "delete_outing") and res.get("success"):
            self._trigger_auto_sync()
        return res

    # --- JetBrains Youth Coding Club Tracker ---
    def get_jetbrains_tracker(self) -> Dict[str, Any]:
        from app.services import jetbrains_service
        return jetbrains_service.get_jetbrains_status()

    def update_jetbrains_tracker(self, data: Dict[str, Any]) -> Dict[str, Any]:
        from app.services import jetbrains_service
        res = jetbrains_service.update_jetbrains_status(data)
        self._trigger_auto_sync()
        return res

    def set_jetbrains_problems_solved(self, count: int) -> Dict[str, Any]:
        from app.services import jetbrains_service
        res = jetbrains_service.set_problems_solved(count)
        self._trigger_auto_sync()
        return res

    def toggle_jetbrains_interview(self, completed: bool) -> Dict[str, Any]:
        from app.services import jetbrains_service
        res = jetbrains_service.toggle_interview(completed)
        self._trigger_auto_sync()
        return res

    def approve_jetbrains_admin(self, group_name: str, ta_name: str = "") -> Dict[str, Any]:
        from app.services import jetbrains_service
        res = jetbrains_service.approve_group_access(group_name, ta_name)
        self._trigger_auto_sync()
        return res

    def set_jetbrains_topics_behind(self, count: int) -> Dict[str, Any]:
        from app.services import jetbrains_service
        res = jetbrains_service.set_topics_behind(count)
        self._trigger_auto_sync()
        return res

    def set_jetbrains_weekly_hours_target(self, hours: float) -> Dict[str, Any]:
        from app.services import jetbrains_service
        res = jetbrains_service.set_weekly_hours_target(hours)
        self._trigger_auto_sync()
        return res

    # --- Google Calendar Bidirectional Sync & Conflict Optimization ---

    _gcal_debounce_timer = None

    def _trigger_auto_gcalendar_sync(self) -> None:
        """Non-blocking debounced Google Calendar push when OAuth sync is active."""
        import os
        import threading
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return
        try:
            from app.services import gcalendar_service
            cfg = gcalendar_service.get_gcalendar_config()
            if cfg.get("mode") != "oauth" or not (cfg.get("refresh_token") or cfg.get("access_token")):
                return

            if getattr(self, "_gcal_debounce_timer", None):
                try:
                    self._gcal_debounce_timer.cancel()
                except Exception:
                    pass

            def _run() -> None:
                try:
                    gcalendar_service.sync_all_gcalendar()
                except Exception as exc:
                    print(f"[GCAL] Background sync skipped: {exc}")

            timer = threading.Timer(1.5, _run)
            timer.daemon = True
            self._gcal_debounce_timer = timer
            timer.start()
        except Exception:
            pass

    def get_gcalendar_status(self) -> Dict[str, Any]:
        """Returns sanitized Google Calendar connection status & sync metrics."""
        from app.services import gcalendar_service
        return gcalendar_service.get_gcalendar_status()

    def save_gcalendar_settings(self, settings: Dict[str, Any]) -> Dict[str, Any]:
        """Updates Google Calendar sync scope, optimization toggles & iCal feeds."""
        from app.services import gcalendar_service
        return gcalendar_service.save_gcalendar_settings(settings)

    def import_gcalendar_credentials(self, raw_json: str) -> Dict[str, Any]:
        """Imports Google Cloud OAuth 2.0 client JSON safely."""
        from app.services import gcalendar_service
        return gcalendar_service.import_oauth_credentials(raw_json)

    def start_gcalendar_oauth(self) -> Dict[str, Any]:
        """Launches Desktop PKCE loopback OAuth flow in system browser."""
        from app.services import gcalendar_service
        return gcalendar_service.start_desktop_oauth_flow()

    def get_gcalendar_oauth_url(self, redirect_uri: str) -> Dict[str, Any]:
        """Builds Web OAuth authorization URL with PKCE for hosted deployments."""
        from app.services import gcalendar_service
        return gcalendar_service.build_oauth_authorize_url(redirect_uri=redirect_uri)

    def complete_gcalendar_oauth_web(self, code: str, redirect_uri: str, state: str = "") -> Dict[str, Any]:
        """Exchanges OAuth authorization code for tokens."""
        from app.services import gcalendar_service
        return gcalendar_service.exchange_oauth_code(code=code, redirect_uri=redirect_uri, state=state)

    def disconnect_gcalendar(self, clear_cache: bool = False) -> Dict[str, Any]:
        """Disconnects OAuth credentials and optionally clears cached GCal events."""
        from app.services import gcalendar_service
        return gcalendar_service.disconnect_gcalendar(clear_cache=clear_cache)

    def list_gcalendar_calendars(self) -> List[Dict[str, Any]]:
        """Lists available Google Calendars from the authenticated account."""
        from app.services import gcalendar_service
        return gcalendar_service.list_calendars()

    def sync_gcalendar_now(self, start_date: Optional[str] = None, force_push: bool = False) -> Dict[str, Any]:
        """Runs full bidirectional Google Calendar cross-sync immediately."""
        from app.services import gcalendar_service
        return gcalendar_service.sync_all_gcalendar(start_date=start_date, force_push=force_push)

    def get_gcalendar_events(self, start_date: Optional[str] = None, end_date: Optional[str] = None) -> List[Dict[str, Any]]:
        """Returns cached external Google Calendar / iCal events."""
        from app.services import gcalendar_service
        return gcalendar_service.get_cached_events(start_date=start_date, end_date=end_date)

    def export_gcalendar_ics(self, days_ahead: int = 14, start_date: Optional[str] = None) -> str:
        """Exports Harness tests, school lessons, homework, and daily plans as RFC 5545 .ics."""
        from app.services import gcalendar_service
        return gcalendar_service.generate_ics_feed(days_ahead=days_ahead, start_date=start_date)

    # --- Self-Leveling, Material Deficit & System Diagnostics ---

    def rebase_to_today(
        self,
        baseline_date: Optional[str] = None,
        active_station_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Rebases active station pace to baseline_date and clears ghost debt without modifying grades."""
        from app.services import leveling_service
        res = leveling_service.rebase_to_today(
            baseline_date=baseline_date,
            active_station_id=active_station_id,
        )
        self._trigger_auto_sync()
        return res

    def get_material_deficit(self, status: Optional[str] = None) -> List[Dict[str, Any]]:
        """Returns tracked school concept deficit items."""
        from app.services import leveling_service
        return leveling_service.get_material_deficit(status=status)

    def add_material_deficit(
        self,
        subject: str,
        topic: str,
        priority: int = 2,
        source_note: str = "",
    ) -> Dict[str, Any]:
        """Adds or updates a school concept deficit unit."""
        from app.services import leveling_service
        res = leveling_service.add_material_deficit(
            subject=subject,
            topic=topic,
            priority=priority,
            source_note=source_note,
        )
        self._trigger_auto_sync()
        return res

    def toggle_material_deficit(self, item_id: str) -> Dict[str, Any]:
        """Toggles a school concept deficit unit between open and resolved."""
        from app.services import leveling_service
        res = leveling_service.toggle_material_deficit(item_id)
        self._trigger_auto_sync()
        return res

    def get_weekly_math_slice(self, date_str: Optional[str] = None) -> Dict[str, Any]:
        """Returns the weekly 40-exercise math split for the target date."""
        from app.services import leveling_service
        return leveling_service.get_weekly_math_slice(date_str=date_str)

    def get_system_diagnostics(self) -> Dict[str, Any]:
        """Returns live operational health diagnostics across DB, timetable, engine, and sync."""
        from app.diagnostics import get_system_diagnostics
        return get_system_diagnostics()

