/**
 * View 3: Macro · Week — Rhythm & Capacity (`js/v2/week_view.js`)
 * 7-day hairline column overview, Weekly Targets (max 4), and 14-day Upcoming Exam Radar.
 */
(function (global) {
  "use strict";

  const API = () => global.HarnessAPIv2;
  const App = () => global.HarnessApp;

  let addTestOpen = false;
  let editingExamId = null;

  function container() {
    return document.getElementById("view-week");
  }

  function diffDaysIso(fromIso, toIso) {
    const a = String(fromIso || "").slice(0, 10).split("-").map(Number);
    const b = String(toIso || "").slice(0, 10).split("-").map(Number);
    if (a.length !== 3 || b.length !== 3) return null;
    const tA = Date.UTC(a[0], (a[1] || 1) - 1, a[2] || 1);
    const tB = Date.UTC(b[0], (b[1] || 1) - 1, b[2] || 1);
    return Math.round((tB - tA) / 86400000);
  }

  function formatCountdown(daysLeft) {
    if (daysLeft === 0) return "Today";
    if (daysLeft === 1) return "Tomorrow";
    return `In ${daysLeft}d`;
  }

  async function load() {
    const el = container();
    if (!el) return;
    if (!App().state.weekPlan) {
      el.innerHTML = `<div class="empty-line">Loading 7-day capacity plan...</div>`;
    }
    try {
      const [weekPlan, examsRes] = await Promise.all([
        API().getWeek(App().state.weekDate),
        API().getExams(true),
      ]);
      App().state.weekPlan = weekPlan;
      App().state.examsData = examsRes;
      if (examsRes.vulcan_status) App().updateVulcanIndicator(examsRes.vulcan_status);
      render();
    } catch (err) {
      el.innerHTML = `
        <div class="inline-notice">
          <div>
            <strong>Failed to load Week plan</strong>
            <p class="muted-text">${App().escapeHtml(err.message || "API error")}</p>
          </div>
          <button type="button" class="btn-elevated" id="btnRetryWeek">Retry</button>
        </div>`;
      document.getElementById("btnRetryWeek")?.addEventListener("click", load);
    }
  }

  async function handleQuotaBump(key, delta) {
    const wp = App().state.weekPlan;
    if (!wp) return;
    try {
      const res = await API().updateQuotaProgress({
        week_start: wp.week_start,
        key,
        delta,
      });
      if (res.week_plan) App().state.weekPlan = res.week_plan;
      App().showToast(`+${delta}${key === "coding_club" || key === "german_vocab" ? "m" : ""} logged`);
      render();
    } catch (_) {}
  }

  async function handleAddTest(e) {
    e.preventDefault();
    const form = e.currentTarget;
    const payload = {
      subject: form.querySelector("#weekNewExamSubject").value.trim(),
      title: form.querySelector("#weekNewExamTitle").value.trim(),
      exam_date: form.querySelector("#weekNewExamDate").value,
      scope: form.querySelector("#weekNewExamScope").value.trim(),
      weight: parseInt(form.querySelector("#weekNewExamWeight").value, 10) || 2,
    };
    if (!payload.subject || !payload.title || !payload.exam_date) {
      App().showToast("Subject, topic, and date are required");
      return;
    }
    try {
      await API().createExam(payload);
      addTestOpen = false;
      App().showToast(`Added test: ${payload.subject}`);
      await load();
    } catch (_) {}
  }

  async function handleSaveExamEdit(e) {
    e.preventDefault();
    const form = e.currentTarget;
    const id = parseInt(form.dataset.examId, 10);
    const patch = {
      title: form.querySelector(".week-edit-title").value.trim(),
      exam_date: form.querySelector(".week-edit-date").value,
      scope: form.querySelector(".week-edit-scope").value.trim(),
      weight: parseInt(form.querySelector(".week-edit-weight").value, 10) || 2,
    };
    if (!patch.title || !patch.exam_date) {
      App().showToast("Topic and date are required");
      return;
    }
    try {
      await API().updateExam(id, patch);
      editingExamId = null;
      App().showToast("Updated test");
      await load();
    } catch (_) {}
  }

  async function handleMarkExamDone(examId) {
    try {
      await API().updateExam(examId, { completed: true });
      App().showToast("Test marked done");
      await load();
    } catch (_) {}
  }

  function render() {
    const el = container();
    const wp = App().state.weekPlan;
    if (!el || !wp) return;

    const { escapeHtml, formatShortDate, shiftIsoDate, localIsoDate } = App();
    const todayIso = localIsoDate();
    const summary = wp.summary || {};
    const days = wp.days || [];
    const quotas = (wp.quotas || []).slice(0, 4);

    // 1. 7-Day Overview (hairline columns)
    const columnsHtml = days
      .map((d) => {
        const isToday = d.date === todayIso;
        const avail = Number(d.available_minutes || 0);
        const rem = Number(d.remaining_minutes ?? avail);
        const capLabel =
          avail <= 0
            ? "0m rest"
            : rem > 0
              ? `${rem}m open`
              : `${avail}m full`;
        const capMuted = avail <= 0 || d.is_past;

        const anchors = (d.anchors || []).slice(0, 4);
        const anchorsHtml = anchors.length
          ? anchors
              .map(
                (a) =>
                  `<div class="week-col-anchor" title="${escapeHtml(a.start_time)} ${escapeHtml(a.title)}"><span class="mono">${escapeHtml(a.start_time)}</span> ${escapeHtml(a.title)}</div>`
              )
              .join("")
          : `<div class="week-col-anchor">No fixed anchors</div>`;

        const blocks = (d.blocks || []).slice(0, 2);
        const blocksHtml = blocks.length
          ? `<div class="week-col-focus">${blocks
              .map(
                (b) =>
                  `<div class="week-col-block" title="${escapeHtml(b.title)}">${Number(b.minutes || 0)}m · ${escapeHtml(b.title)}</div>`
              )
              .join("")}</div>`
          : "";

        const noteLine =
          d.override && d.override.note
            ? `<div class="week-col-anchor" style="color: var(--text-offwhite);">${escapeHtml(d.override.note)}</div>`
            : "";

        return `
          <button type="button" class="week-col ${isToday ? "is-today" : ""} ${d.is_past ? "is-past" : ""}" data-open-day="${escapeHtml(d.date)}" title="Open ${escapeHtml(d.date)} in Micro · Today">
            <div class="week-col-head">
              <span class="week-col-day">${escapeHtml((d.weekday_name || "").slice(0, 3))}${isToday ? " · Today" : ""}</span>
              <span class="week-col-date mono">${escapeHtml(formatShortDate(d.date))}</span>
            </div>
            <div class="week-col-cap ${capMuted ? "is-muted" : ""}">${escapeHtml(capLabel)}</div>
            ${noteLine}
            <div class="week-col-anchors">${anchorsHtml}</div>
            ${blocksHtml}
          </button>`;
      })
      .join("");

    // 2. Weekly Targets (Max 4, plain typographic rows)
    const targetsHtml = quotas.length
      ? quotas
          .map((q) => {
            const pct = Math.min(100, Math.round(Number(q.progress_pct || 0)));
            const isMinutes = q.unit === "min";
            const step = isMinutes ? 15 : 1;
            const btnLabel = isMinutes ? "+15m" : "+1";
            return `
              <div class="target-row">
                <div class="row-copy">
                  <div class="row-title">${escapeHtml(q.label)}</div>
                  <div class="row-meta mono">${Number(q.completed_amount || 0)} / ${Number(q.target_amount || 0)} ${escapeHtml(q.unit || "")}</div>
                </div>
                <div class="hairline-track">
                  <div class="hairline-fill" style="width: ${pct}%;"></div>
                </div>
                <div class="row-gap">
                  <button type="button" class="btn-elevated btn-elevated-sm" data-quota-key="${escapeHtml(q.key)}" data-quota-delta="${step}">${btnLabel}</button>
                </div>
              </div>`;
          })
          .join("")
      : `<div class="empty-line">No weekly targets configured.</div>`;

    // 3. Upcoming Exam Radar (Next 14 Days — including completed with Undo)
    const allExams = (App().state.examsData && App().state.examsData.exams) || [];
    const radarExams = allExams
      .map((ex) => {
        const dl = diffDaysIso(todayIso, ex.exam_date);
        return { ...ex, _daysLeft: dl !== null ? dl : Number(ex.days_left ?? 999) };
      })
      .filter((ex) => ex._daysLeft >= 0 && ex._daysLeft <= 14)
      .sort(
        (a, b) =>
          Number(Boolean(a.completed)) - Number(Boolean(b.completed)) ||
          a._daysLeft - b._daysLeft ||
          Number(b.weight || 0) - Number(a.weight || 0)
      );

    const defaultTestDate = shiftIsoDate(todayIso, 3);
    const addTestFormHtml = addTestOpen
      ? `
        <form id="weekAddTestForm" class="inline-form-strip">
          <datalist id="weekPolishSubjects">
            <option value="Matematyka"></option>
            <option value="Informatyka"></option>
            <option value="Fizyka"></option>
            <option value="Język Polski"></option>
            <option value="Język Angielski"></option>
            <option value="Język Niemiecki"></option>
            <option value="Historia"></option>
            <option value="Geografia"></option>
          </datalist>
          <div class="grid-4">
            <input type="text" id="weekNewExamSubject" list="weekPolishSubjects" class="input" placeholder="Subject" required>
            <input type="text" id="weekNewExamTitle" class="input" placeholder="Topic / Title" required>
            <input type="date" id="weekNewExamDate" class="input mono" value="${escapeHtml(defaultTestDate)}" required>
            <select id="weekNewExamWeight" class="select">
              <option value="3">Sprawdzian (6d lead)</option>
              <option value="2" selected>Kartkówka (3d lead)</option>
              <option value="1">Minor (1d lead)</option>
            </select>
          </div>
          <div class="row-between">
            <input type="text" id="weekNewExamScope" class="input" placeholder="Scope / chapters (optional)" style="flex: 1; min-width: 200px;">
            <div class="row-gap">
              <button type="button" class="btn-elevated btn-elevated-sm" id="btnCancelAddTest">Cancel</button>
              <button type="submit" class="btn-elevated-primary btn-elevated-sm">Save Test</button>
            </div>
          </div>
        </form>`
      : "";

    const radarHtml = radarExams.length
      ? radarExams
          .map((ex) => {
            if (editingExamId === ex.id) {
              return `
                <form class="inline-form-strip week-edit-exam-form" data-exam-id="${ex.id}">
                  <div class="row-between">
                    <span class="row-title">Edit ${escapeHtml(ex.subject)}</span>
                    <button type="button" class="btn-elevated btn-elevated-sm" data-cancel-edit="${ex.id}">Cancel</button>
                  </div>
                  <div class="grid-3">
                    <input type="text" class="input week-edit-title" value="${escapeHtml(ex.title)}" required>
                    <input type="date" class="input mono week-edit-date" value="${escapeHtml(ex.exam_date)}" required>
                    <select class="select week-edit-weight">
                      <option value="3" ${ex.weight === 3 ? "selected" : ""}>Sprawdzian (6d lead)</option>
                      <option value="2" ${ex.weight === 2 ? "selected" : ""}>Kartkówka (3d lead)</option>
                      <option value="1" ${ex.weight === 1 ? "selected" : ""}>Minor (1d lead)</option>
                    </select>
                  </div>
                  <div class="row-between">
                    <input type="text" class="input week-edit-scope" value="${escapeHtml(ex.scope || "")}" placeholder="Topic scope / notes" style="flex: 1; min-width: 200px;">
                    <button type="submit" class="btn-elevated-primary btn-elevated-sm">Save</button>
                  </div>
                </form>`;
            }

            const countdown = formatCountdown(ex._daysLeft);
            const isSoon = !ex.completed && ex._daysLeft <= 1;
            const meta = [ex.exam_date, ex.scope].filter(Boolean).join(" · ");

            if (ex.completed) {
              return `
                <div class="hairline-row is-done-row">
                  <span class="done-check mono" aria-label="Completed">&#10003;</span>
                  <div class="row-copy">
                    <div class="row-title is-done-title">${escapeHtml(ex.subject)} &mdash; ${escapeHtml(ex.title)}</div>
                    <div class="row-meta mono">${escapeHtml(meta)} &middot; Done</div>
                  </div>
                  <div class="row-gap">
                    <button type="button" class="btn-elevated btn-elevated-sm" data-exam-undo="${ex.id}">Undo</button>
                  </div>
                </div>`;
            }

            return `
              <div class="hairline-row">
                <div class="exam-countdown ${isSoon ? "is-soon" : ""}">${escapeHtml(countdown)}</div>
                <div class="row-copy">
                  <div class="row-title">${escapeHtml(ex.subject)} &mdash; ${escapeHtml(ex.title)}</div>
                  <div class="row-meta mono">${escapeHtml(meta)}</div>
                </div>
                <div class="row-gap">
                  <button type="button" class="btn-elevated btn-elevated-sm" data-focus-today="${ex.id}">Focus Today</button>
                  <button type="button" class="btn-elevated btn-elevated-sm" data-edit-topic="${ex.id}">Edit Topic</button>
                  <button type="button" class="btn-elevated-mint btn-elevated-sm" data-exam-done="${ex.id}">Done</button>
                </div>
              </div>`;
          })
          .join("")
      : `<div class="empty-line">No upcoming tests in the next 14 days.</div>`;

    const capacityNote = summary.is_over_capacity
      ? ` · ${Number(summary.over_capacity_minutes || 0)}m deferred`
      : "";

    el.innerHTML = `
      <header class="page-header">
        <div class="page-title-group">
          <h1 class="page-title">Macro &middot; Week</h1>
          <p class="page-subtitle mono">${escapeHtml(wp.week_start)} &rarr; ${escapeHtml(wp.week_end)} &middot; ${Number(summary.total_scheduled_min || 0)}m planned / ${Number(summary.total_remaining_capacity_min || 0)}m capacity${escapeHtml(capacityNote)}</p>
        </div>
        <div class="date-nav">
          <button type="button" class="btn-elevated btn-elevated-sm" id="btnPrevWeek" title="Previous week ([)">&lt; Prev</button>
          <button type="button" class="btn-elevated btn-elevated-sm date-current" id="btnThisWeek" title="Jump to This Week (T)">This Week</button>
          <button type="button" class="btn-elevated btn-elevated-sm" id="btnNextWeek" title="Next week (])">Next &gt;</button>
        </div>
      </header>

      <section class="open-section" aria-label="7-Day Overview">
        <div class="section-head">
          <span class="section-label">7-Day Overview</span>
          <span class="mono muted-num">Click a day to open Micro &middot; Today</span>
        </div>
        <div class="week-columns">${columnsHtml}</div>
      </section>

      <section class="open-section" aria-label="Weekly Targets">
        <div class="section-head">
          <span class="section-label">Weekly Targets</span>
          <span class="mono muted-num">${quotas.length} active</span>
        </div>
        <div class="hairline-list">${targetsHtml}</div>
      </section>

      <section class="open-section" aria-label="Upcoming Exam Radar">
        <div class="section-head">
          <span class="section-label">Upcoming Exam Radar &middot; Next 14 Days</span>
          <button type="button" class="btn-elevated btn-elevated-sm" id="btnToggleAddTest">${addTestOpen ? "Close" : "+ Add Test"}</button>
        </div>
        ${addTestFormHtml}
        <div class="hairline-list">${radarHtml}</div>
      </section>
    `;

    // Week navigation
    document.getElementById("btnPrevWeek")?.addEventListener("click", () => {
      App().state.weekDate = shiftIsoDate(wp.week_start, -7);
      load();
    });
    document.getElementById("btnThisWeek")?.addEventListener("click", () => {
      App().state.weekDate = localIsoDate();
      load();
    });
    document.getElementById("btnNextWeek")?.addEventListener("click", () => {
      App().state.weekDate = shiftIsoDate(wp.week_start, 7);
      load();
    });

    // Open day in Micro · Today
    el.querySelectorAll("[data-open-day]").forEach((btn) => {
      btn.addEventListener("click", () => {
        App().state.selectedDate = btn.getAttribute("data-open-day");
        App().switchView("today");
      });
    });

    // Weekly targets
    el.querySelectorAll("[data-quota-key]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.getAttribute("data-quota-key");
        const delta = parseInt(btn.getAttribute("data-quota-delta"), 10) || 1;
        handleQuotaBump(key, delta);
      });
    });

    // Add test toggle & submit
    document.getElementById("btnToggleAddTest")?.addEventListener("click", () => {
      addTestOpen = !addTestOpen;
      render();
    });
    document.getElementById("btnCancelAddTest")?.addEventListener("click", () => {
      addTestOpen = false;
      render();
    });
    document.getElementById("weekAddTestForm")?.addEventListener("submit", handleAddTest);

    // Exam radar actions
    el.querySelectorAll("[data-focus-today]").forEach((btn) => {
      btn.addEventListener("click", () => {
        App().focusExamToday(parseInt(btn.getAttribute("data-focus-today"), 10));
      });
    });
    el.querySelectorAll("[data-edit-topic]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = parseInt(btn.getAttribute("data-edit-topic"), 10);
        editingExamId = editingExamId === id ? null : id;
        render();
      });
    });
    el.querySelectorAll("[data-cancel-edit]").forEach((btn) => {
      btn.addEventListener("click", () => {
        editingExamId = null;
        render();
      });
    });
    el.querySelectorAll(".week-edit-exam-form").forEach((form) => {
      form.addEventListener("submit", handleSaveExamEdit);
    });
    el.querySelectorAll("[data-exam-done]").forEach((btn) => {
      btn.addEventListener("click", () => {
        handleMarkExamDone(parseInt(btn.getAttribute("data-exam-done"), 10));
      });
    });
    el.querySelectorAll("[data-exam-undo]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = parseInt(btn.getAttribute("data-exam-undo"), 10);
        try {
          await API().updateExam(id, { completed: false });
          App().showToast("Test restored to radar");
          await load();
        } catch (_) {}
      });
    });
  }

  global.HarnessWeekView = { load, render };
})(typeof window !== "undefined" ? window : globalThis);
