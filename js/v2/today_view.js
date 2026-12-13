/**
 * View 1: Today Execution (`js/v2/today_view.js`)
 * Date switcher, Day Mode strip, Honest Capacity Bar, Focus Exam override,
 * Priority Study Blocks with Log Done & +1/+5 math homework, and Today's Real Anchors.
 */
(function (global) {
  "use strict";

  const API = () => global.HarnessAPIv2;
  const App = () => global.HarnessApp;

  function container() {
    return document.getElementById("view-today");
  }

  async function load() {
    const el = container();
    if (!el) return;
    if (!App().state.todayPlan) {
      el.innerHTML = `<div class="card muted-text">Loading today's execution plan...</div>`;
    }
    try {
      const plan = await API().getToday(App().state.selectedDate);
      App().state.todayPlan = plan;
      if (plan.vulcan_status) App().updateVulcanIndicator(plan.vulcan_status);
      render();
    } catch (err) {
      el.innerHTML = `
        <div class="alert-banner danger">
          <div>
            <strong>Failed to load Today plan</strong>
            <p class="muted-text">${App().escapeHtml(err.message || "API error")}</p>
          </div>
          <button type="button" class="btn-ghost-sm" id="btnRetryToday">Retry</button>
        </div>`;
      const retryBtn = document.getElementById("btnRetryToday");
      if (retryBtn) retryBtn.addEventListener("click", load);
    }
  }

  async function handleDayModeClick(mode) {
    const plan = App().state.todayPlan;
    if (!plan) return;
    try {
      await API().setDayOverride({
        date: plan.date,
        day_mode: mode,
        focus_exam_id: plan.focus_exam_id ?? null,
        note: (plan.override && plan.override.note) || "",
      });
      App().showToast(`Day mode: ${mode.replace("_", " ")}`);
      await load();
    } catch (_) {}
  }

  async function handleFocusExamChange(rawVal) {
    const plan = App().state.todayPlan;
    if (!plan) return;
    const examId = rawVal ? parseInt(rawVal, 10) : null;
    try {
      const updated = await API().setFocusExam(plan.date, examId);
      App().state.todayPlan = updated;
      if (updated.vulcan_status) App().updateVulcanIndicator(updated.vulcan_status);
      App().showToast(examId ? "Test focus locked for today" : "Auto-priority restored");
      render();
    } catch (_) {}
  }

  async function handleMathIncrement(delta) {
    const plan = App().state.todayPlan;
    if (!plan) return;
    try {
      if (delta > 0) {
        await API().logStudySession({
          date: plan.date,
          category: "math_homework",
          title: `Math Homework (+${delta} ex)`,
          minutes: delta * 3,
          subject: "Matematyka",
          exercises: delta,
        });
        App().showToast(`Logged +${delta} math exercises (+${delta * 3}m)`);
      } else {
        await API().updateQuotaProgress({
          week_start: plan.week_start,
          key: "math_homework",
          delta,
        });
        App().showToast(`Adjusted math quota (${delta})`);
      }
      await load();
    } catch (_) {}
  }

  async function handleLogBlockDone(idx) {
    const plan = App().state.todayPlan;
    if (!plan || !plan.blocks || !plan.blocks[idx]) return;
    const block = plan.blocks[idx];
    const payload = {
      date: plan.date,
      category: block.category,
      title: block.title,
      minutes: block.minutes,
      subject: block.subject || "",
      exam_id: block.exam_id ?? null,
      deficit_id: block.deficit_id ?? null,
      increment_quota: true,
    };
    if (block.category === "math_homework" && block.exercises) {
      payload.exercises = block.exercises;
    }
    try {
      await API().logStudySession(payload);
      App().showToast(`Logged ${block.minutes}m: ${block.title}`);
      await load();
    } catch (_) {}
  }

  function render() {
    const el = container();
    const plan = App().state.todayPlan;
    if (!el || !plan) return;

    const { escapeHtml, DAY_MODES, CATEGORY_META, formatPrettyDate, localIsoDate } = App();
    const isRealToday = plan.date === localIsoDate();
    const quotas = plan.weekly_quotas || [];
    const mathQuota = quotas.find((q) => q.key === "math_homework") || {
      completed_amount: 0,
      target_amount: 40,
      progress_pct: 0,
    };

    const avail = Number(plan.available_minutes || 0);
    const planned = Number(plan.scheduled_minutes || 0);
    const logged = Number(plan.logged_minutes || 0);
    const capPct = avail > 0 ? Math.min(100, Math.round((planned / avail) * 100)) : 0;

    const exams = (plan.upcoming_exams || []).filter((e) => !e.completed);
    const focusExamId = plan.focus_exam_id != null ? String(plan.focus_exam_id) : "";

    const vulcan = plan.vulcan_status || {};
    const vulcanAlert = vulcan.session_expired
      ? `<div class="alert-banner danger">
           <div>
             <strong>Vulcan Session Expired</strong>
             <p class="muted-text">Auto-sync cannot pull new tests until you reconnect your eduVULCAN token.</p>
           </div>
           <button type="button" class="btn-danger-sm" data-goto-exams="true">Reconnect</button>
         </div>`
      : "";

    const modePills = DAY_MODES.map((m) => {
      const active = plan.day_mode === m.key ? "active" : "";
      return `<button type="button" class="mode-pill ${active}" data-mode="${m.key}" title="${escapeHtml(m.hint)}">${escapeHtml(m.label)}</button>`;
    }).join("");

    const fridayBadge = plan.is_friday_rule
      ? `<span class="badge badge-amber">Light Friday — max 1 productive thing</span>`
      : "";

    const focusOptions = [
      `<option value="">Auto (Engine Priority)</option>`,
      ...exams.map((ex) => {
        const sel = String(ex.id) === focusExamId ? "selected" : "";
        const dl = ex.days_left === 0 ? "Today" : `T-${ex.days_left}d`;
        return `<option value="${ex.id}" ${sel}>${escapeHtml(ex.subject)}: ${escapeHtml(ex.title)} (${dl})</option>`;
      }),
    ].join("");

    const focusText = plan.focus_reason
      ? escapeHtml(plan.focus_reason)
      : plan.suppress_tum
        ? "Exam Defense active — TUM Horizon paused"
        : "Baseline Cadence — Weekly quotas & TUM Horizon";

    const blocks = plan.blocks || [];
    const blocksHtml = blocks.length
      ? blocks
          .map((b, idx) => {
            const meta = CATEGORY_META[b.category] || { label: b.category, badge: "badge-indigo" };
            const inlineMath =
              b.category === "math_homework"
                ? `<button type="button" class="btn-ghost-sm" data-math-inc="1">+1 ex</button>
                   <button type="button" class="btn-ghost-sm" data-math-inc="5">+5 ex</button>`
                : "";
            return `
              <div class="study-block-card cat-${escapeHtml(b.category)}">
                <div class="block-meta">
                  <div class="row-gap">
                    <span class="badge ${meta.badge}">${escapeHtml(meta.label)}</span>
                    <span class="badge mono">${b.minutes}m</span>
                    ${b.subject ? `<span class="muted-text">${escapeHtml(b.subject)}</span>` : ""}
                  </div>
                  <div class="block-title">${escapeHtml(b.title)}</div>
                  ${b.reason ? `<div class="block-reason">${escapeHtml(b.reason)}</div>` : ""}
                </div>
                <div class="block-actions">
                  ${inlineMath}
                  <button type="button" class="btn-emerald-sm" data-log-block="${idx}">Log Done</button>
                </div>
              </div>`;
          })
          .join("")
      : `<div class="card muted-text">${
          avail <= 0
            ? "Rest day active (0m study capacity). Recover well — zero guilt."
            : "No remaining blocks scheduled for today."
        }</div>`;

    const anchors = (plan.anchors || []).slice().sort((a, b) => a.start_time.localeCompare(b.start_time));
    const anchorsHtml = anchors.length
      ? anchors
          .map(
            (a) => `
          <div class="anchor-row">
            <div class="row-gap">
              <span class="anchor-time">${escapeHtml(a.start_time)} – ${escapeHtml(a.end_time)}</span>
              <div>
                <div style="font-weight: 500;">${escapeHtml(a.title)}</div>
                ${a.notes ? `<div class="muted-text" style="font-size: 11.5px;">${escapeHtml(a.notes)}</div>` : ""}
              </div>
            </div>
            <span class="badge">${escapeHtml(a.category)}</span>
          </div>`
          )
          .join("")
      : `<p class="muted-text">No fixed anchors for ${escapeHtml(plan.weekday_name)}.</p>`;

    const sessions = plan.logged_sessions || [];
    const sessionsHtml = sessions.length
      ? `<div class="card stack-xs">
           <div class="card-head" style="margin-bottom: 4px;">
             <span class="section-label">Logged Today (${logged}m)</span>
           </div>
           ${sessions
             .map(
               (s) => `
             <div class="row-between" style="font-size: 12.5px; padding: 4px 0; border-top: 1px solid var(--border);">
               <span>${escapeHtml(s.title)}</span>
               <span class="badge badge-emerald mono">${s.minutes}m</span>
             </div>`
             )
             .join("")}
         </div>`
      : "";

    const mathPct = Math.min(100, Math.round(mathQuota.progress_pct || 0));

    el.innerHTML = `
      <div class="page-header">
        <div class="page-title-group">
          <h1 class="page-title">${escapeHtml(plan.weekday_name)} — ${escapeHtml(formatPrettyDate(plan.date))}</h1>
          <p class="page-subtitle">${escapeHtml(plan.capacity_reason || "")}</p>
        </div>
        <div class="date-nav">
          <button type="button" id="btnPrevDay" title="Previous day ([)">&lt; Prev</button>
          <button type="button" id="btnTodayDay" class="date-current" title="Jump to Today (T)">${isRealToday ? "Today" : escapeHtml(plan.date)}</button>
          <button type="button" id="btnNextDay" title="Next day (])">Next &gt;</button>
        </div>
      </div>

      ${vulcanAlert}

      <div class="card stack-sm">
        <div class="row-between">
          <span class="section-label">Day Mode</span>
          ${fridayBadge}
        </div>
        <div class="pill-strip">${modePills}</div>
      </div>

      <div class="card stack-sm">
        <div class="row-between">
          <span class="section-label">Honest Capacity</span>
          <div class="row-gap mono" style="font-size: 12.5px;">
            <span>Planned <strong>${planned}m</strong> / Available <strong>${avail}m</strong></span>
            ${logged > 0 ? `<span class="badge badge-emerald">${logged}m logged</span>` : ""}
          </div>
        </div>
        <div class="progress-track">
          <div class="progress-fill ${avail === 0 ? "red" : capPct > 95 ? "amber" : ""}" style="width: ${capPct}%;"></div>
        </div>
      </div>

      <div class="card-elevated row-between">
        <div class="stack-xs" style="flex: 1; min-width: 220px;">
          <span class="section-label">Active Study Focus</span>
          <div style="font-weight: 600; font-size: 14px;">${focusText}</div>
        </div>
        <div class="stack-xs" style="min-width: 240px;">
          <label for="selectFocusExam" class="section-label">Study for a Test Today</label>
          <select id="selectFocusExam" class="select">${focusOptions}</select>
        </div>
      </div>

      <div class="stack-sm">
        <div class="row-between">
          <span class="section-label">Today's Priority Study Blocks (${blocks.length}/${plan.max_blocks || 3})</span>
          <button type="button" class="btn-ghost-sm" id="btnGotoWeek">Rebalance in Week &rarr;</button>
        </div>
        ${blocksHtml}
      </div>

      <div class="card stack-sm">
        <div class="row-between">
          <div>
            <span class="section-label">Weekly Math Homework</span>
            <div class="mono" style="font-size: 14px; font-weight: 600; margin-top: 2px;">
              ${mathQuota.completed_amount} / ${mathQuota.target_amount} exercises (${mathPct}%)
            </div>
          </div>
          <div class="row-gap">
            <button type="button" class="btn-ghost-sm" data-math-inc="-1" title="Undo 1 exercise">-1</button>
            <button type="button" class="btn-primary-sm" data-math-inc="1">+1</button>
            <button type="button" class="btn-primary-sm" data-math-inc="5">+5</button>
          </div>
        </div>
        <div class="progress-track">
          <div class="progress-fill emerald" style="width: ${mathPct}%;"></div>
        </div>
      </div>

      ${sessionsHtml}

      <div class="card stack-sm">
        <div class="row-between">
          <span class="section-label">Today's Real Anchors</span>
          <button type="button" class="btn-ghost-sm" id="btnEditAnchorsShortcut">Edit Anchors</button>
        </div>
        <div class="stack-xs">${anchorsHtml}</div>
      </div>
    `;

    // Bind events
    document.getElementById("btnPrevDay")?.addEventListener("click", () => {
      App().state.selectedDate = App().shiftIsoDate(plan.date, -1);
      load();
    });
    document.getElementById("btnTodayDay")?.addEventListener("click", () => {
      App().state.selectedDate = App().localIsoDate();
      load();
    });
    document.getElementById("btnNextDay")?.addEventListener("click", () => {
      App().state.selectedDate = App().shiftIsoDate(plan.date, 1);
      load();
    });

    el.querySelectorAll("[data-mode]").forEach((btn) => {
      btn.addEventListener("click", () => handleDayModeClick(btn.getAttribute("data-mode")));
    });

    document.getElementById("selectFocusExam")?.addEventListener("change", (e) => {
      handleFocusExamChange(e.target.value);
    });

    el.querySelectorAll("[data-log-block]").forEach((btn) => {
      btn.addEventListener("click", () => handleLogBlockDone(parseInt(btn.getAttribute("data-log-block"), 10)));
    });

    el.querySelectorAll("[data-math-inc]").forEach((btn) => {
      btn.addEventListener("click", () => handleMathIncrement(parseInt(btn.getAttribute("data-math-inc"), 10)));
    });

    document.getElementById("btnGotoWeek")?.addEventListener("click", () => {
      App().state.weekDate = plan.date;
      App().switchView("week");
    });

    document.getElementById("btnEditAnchorsShortcut")?.addEventListener("click", () => {
      App().state.weekDate = plan.date;
      App().switchView("week");
    });

    el.querySelector("[data-goto-exams]")?.addEventListener("click", () => App().switchView("exams"));
  }

  global.HarnessTodayView = { load, render };
})(typeof window !== "undefined" ? window : globalThis);
