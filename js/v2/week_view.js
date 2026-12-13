/**
 * View 2: Dynamic Week Reprogrammer & Weekly Anchors (`js/v2/week_view.js`)
 */
(function (global) {
  "use strict";

  const API = () => global.HarnessAPIv2;
  const App = () => global.HarnessApp;

  const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
  const MODE_DEFAULT_MINS = {
    normal: null,
    outing: 30,
    party_late: 20,
    compromised: 25,
    exam_crunch: 135,
    rest: 0,
  };

  let anchorsExpanded = false;
  let editingTargetKey = null;

  function container() {
    return document.getElementById("view-week");
  }

  async function load() {
    const el = container();
    if (!el) return;
    if (!App().state.weekPlan) {
      el.innerHTML = `<div class="card muted-text">Loading 7-day capacity plan...</div>`;
    }
    try {
      const [weekPlan, anchorsRes, examsRes] = await Promise.all([
        API().getWeek(App().state.weekDate),
        API().getAnchors(),
        API().getExams(false),
      ]);
      App().state.weekPlan = weekPlan;
      App().state.anchors = anchorsRes.anchors || [];
      App().state.examsData = examsRes;
      if (examsRes.vulcan_status) App().updateVulcanIndicator(examsRes.vulcan_status);
      if (!App().state.selectedWeekDay && weekPlan.days && weekPlan.days.length) {
        const todayIso = App().localIsoDate();
        const match = weekPlan.days.find((d) => d.date === todayIso) || weekPlan.days[0];
        App().state.selectedWeekDay = match.date;
      }
      render();
    } catch (err) {
      el.innerHTML = `
        <div class="alert-banner danger">
          <div>
            <strong>Failed to load Week plan</strong>
            <p class="muted-text">${App().escapeHtml(err.message || "API error")}</p>
          </div>
          <button type="button" class="btn-ghost-sm" id="btnRetryWeek">Retry</button>
        </div>`;
      document.getElementById("btnRetryWeek")?.addEventListener("click", load);
    }
  }

  function quotaStep(key) {
    if (key === "math_homework") return 5;
    if (key === "catchup_debt") return 1;
    return 15;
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
      App().showToast(`Updated ${key.replace("_", " ")}`);
      render();
    } catch (_) {}
  }

  async function handleQuotaTargetSave(key, targetAmount) {
    const wp = App().state.weekPlan;
    if (!wp) return;
    try {
      const res = await API().updateQuotaProgress({
        week_start: wp.week_start,
        key,
        target_amount: Math.max(0, parseInt(targetAmount, 10) || 0),
      });
      if (res.week_plan) App().state.weekPlan = res.week_plan;
      editingTargetKey = null;
      App().showToast("Updated weekly target");
      render();
    } catch (_) {}
  }

  async function handleSaveDayOverride(e) {
    e.preventDefault();
    const form = e.currentTarget;
    const date = form.dataset.date;
    const dayMode = form.querySelector("#dayEditMode").value;
    const useCustom = form.querySelector("#dayEditCustomToggle").checked;
    const customMins = parseInt(form.querySelector("#dayEditMinutes").value, 10);
    const note = form.querySelector("#dayEditNote").value.trim();
    const rawFocus = form.querySelector("#dayEditFocusExam").value;
    const focusExamId = rawFocus ? parseInt(rawFocus, 10) : null;

    const payload = {
      date,
      day_mode: dayMode,
      available_minutes: useCustom && !Number.isNaN(customMins) ? Math.max(0, customMins) : null,
      focus_exam_id: focusExamId,
      note,
    };

    try {
      const updatedWeek = await API().setDayOverride(payload);
      App().state.weekPlan = updatedWeek;
      App().showToast(`Saved & rebalanced week (${date})`);
      render();
    } catch (_) {}
  }

  async function handleClearDayOverride(date) {
    try {
      const updatedWeek = await API().clearDayOverride(date);
      App().state.weekPlan = updatedWeek;
      App().showToast(`Reset ${date} to default capacity`);
      render();
    } catch (_) {}
  }

  async function handleAddAnchor(e) {
    e.preventDefault();
    const form = e.currentTarget;
    const payload = {
      weekday: parseInt(form.querySelector("#ancWeekday").value, 10),
      start_time: form.querySelector("#ancStart").value,
      end_time: form.querySelector("#ancEnd").value,
      title: form.querySelector("#ancTitle").value.trim(),
      category: form.querySelector("#ancCategory").value,
      is_fixed: true,
      notes: form.querySelector("#ancNotes").value.trim(),
    };
    if (!payload.title || !payload.start_time || !payload.end_time) {
      App().showToast("Please enter start, end, and title");
      return;
    }
    try {
      const res = await API().saveAnchor(payload);
      App().state.anchors = res.anchors || [];
      App().showToast(`Added anchor: ${payload.title}`);
      await load();
    } catch (_) {}
  }

  async function handleDeleteAnchor(anchorId) {
    try {
      const res = await API().deleteAnchor(anchorId);
      App().state.anchors = res.anchors || [];
      App().showToast("Deleted anchor");
      await load();
    } catch (_) {}
  }

  async function handleResetAnchors() {
    if (!global.confirm("Reset all weekly anchors back to Heitor's default schedule?")) return;
    try {
      const res = await API().resetAnchors();
      App().state.anchors = res.anchors || [];
      App().showToast("Restored default weekly anchors");
      await load();
    } catch (_) {}
  }

  function render() {
    const el = container();
    const wp = App().state.weekPlan;
    if (!el || !wp) return;

    const { escapeHtml, DAY_MODES, formatShortDate, localIsoDate } = App();
    const todayIso = localIsoDate();
    const summary = wp.summary || {};
    const days = wp.days || [];
    const quotas = wp.quotas || [];
    const anchors = App().state.anchors || [];
    const exams = ((App().state.examsData && App().state.examsData.exams) || []).filter((ex) => !ex.completed);

    const overCapBanner = summary.is_over_capacity
      ? `<div class="alert-banner warning">
           <div class="stack-xs">
             <strong>Over-Capacity Alert (${summary.over_capacity_minutes}m tight)</strong>
             <p class="muted-text" style="color: #fde68a;">${escapeHtml(summary.capacity_message || "")}</p>
             <div class="row-gap">
               ${(summary.deferred_items || [])
                 .map((item) => `<span class="badge badge-amber">Deferred: ${escapeHtml(item.label)}</span>`)
                 .join("")}
             </div>
           </div>
         </div>`
      : "";

    const quotasHtml = quotas
      .map((q) => {
        const step = quotaStep(q.key);
        const pct = Math.min(100, Math.round(q.progress_pct || 0));
        const isEditing = editingTargetKey === q.key;
        return `
          <div class="quota-card">
            <div class="row-between">
              <span class="section-label">${escapeHtml(q.key.replace("_", " "))}</span>
              <button type="button" class="btn-ghost-sm" data-edit-target="${escapeHtml(q.key)}" title="Edit target">Target</button>
            </div>
            <div style="font-size: 13px; font-weight: 600;">${escapeHtml(q.label)}</div>
            ${
              isEditing
                ? `<div class="row-gap">
                     <input type="number" min="0" class="input" id="inputQuotaTarget_${escapeHtml(q.key)}" value="${q.target_amount}" style="max-width: 90px;">
                     <button type="button" class="btn-primary-sm" data-save-target="${escapeHtml(q.key)}">Save</button>
                   </div>`
                : `<div class="row-between">
                     <span class="mono" style="font-size: 13px;">${q.completed_amount} / ${q.target_amount} ${escapeHtml(q.unit)}</span>
                     <div class="row-gap">
                       <button type="button" class="btn-ghost-sm" data-q-bump="${escapeHtml(q.key)}" data-q-delta="-${step}">-${step}</button>
                       <button type="button" class="btn-primary-sm" data-q-bump="${escapeHtml(q.key)}" data-q-delta="${step}">+${step}</button>
                     </div>
                   </div>`
            }
            <div class="progress-track">
              <div class="progress-fill ${pct >= 100 ? "emerald" : ""}" style="width: ${pct}%;"></div>
            </div>
          </div>`;
      })
      .join("");

    const selectedDayDate = App().state.selectedWeekDay || (days[0] && days[0].date);
    const selectedDay = days.find((d) => d.date === selectedDayDate) || days[0];

    const daysGridHtml = days
      .map((d) => {
        const isToday = d.date === todayIso;
        const isSelected = selectedDay && d.date === selectedDay.date;
        const modeObj = DAY_MODES.find((m) => m.key === d.day_mode) || DAY_MODES[0];
        const modeBadgeClass =
          d.day_mode === "exam_crunch"
            ? "badge-amber"
            : d.day_mode === "rest" || d.day_mode === "compromised"
              ? "badge-red"
              : d.day_mode !== "normal"
                ? "badge-indigo"
                : "";

        const miniAnchors = (d.anchors || [])
          .slice(0, 3)
          .map((a) => `<div class="day-mini-anchor">${escapeHtml(a.start_time)} ${escapeHtml(a.title)}</div>`)
          .join("");

        const miniBlocks = (d.blocks || []).length
          ? d.blocks
              .map(
                (b) =>
                  `<div class="day-mini-block cat-${escapeHtml(b.category)}" title="${escapeHtml(b.title)}">${b.minutes}m · ${escapeHtml(b.title)}</div>`
              )
              .join("")
          : `<div class="day-mini-anchor">${d.available_minutes === 0 ? "Rest / 0m" : "Open capacity"}</div>`;

        return `
          <button type="button" class="day-card ${isToday ? "is-today" : ""} ${isSelected ? "is-selected" : ""} ${d.is_past ? "is-past" : ""}" data-select-day="${d.date}">
            <div class="day-card-header">
              <span class="day-name">${escapeHtml(d.weekday_name.slice(0, 3))} ${isToday ? "· Today" : ""}</span>
              <span class="day-date">${escapeHtml(formatShortDate(d.date))}</span>
            </div>
            <div class="row-between">
              <span class="badge ${modeBadgeClass}">${escapeHtml(modeObj.label)}</span>
              <span class="day-cap-line">${d.scheduled_minutes}/${d.available_minutes}m</span>
            </div>
            ${d.override && d.override.note ? `<div class="day-mini-anchor" style="color: #a5b4fc;">${escapeHtml(d.override.note)}</div>` : ""}
            <div class="day-mini-list">${miniAnchors}</div>
            <div class="day-mini-list" style="margin-top: auto; padding-top: 4px; border-top: 1px solid var(--border);">${miniBlocks}</div>
          </button>`;
      })
      .join("");

    // Inline Day Editor Panel
    let editorHtml = "";
    if (selectedDay) {
      const ov = selectedDay.override || {};
      const hasCustomMins = ov.available_minutes !== null && ov.available_minutes !== undefined;
      const sliderVal = hasCustomMins ? ov.available_minutes : selectedDay.available_minutes;
      const focusVal = selectedDay.focus_exam_id != null ? String(selectedDay.focus_exam_id) : "";

      const modeOpts = DAY_MODES.map(
        (m) => `<option value="${m.key}" ${selectedDay.day_mode === m.key ? "selected" : ""}>${escapeHtml(m.label)} (${escapeHtml(m.hint)})</option>`
      ).join("");

      const examOpts = [
        `<option value="">Auto (Engine Priority)</option>`,
        ...exams.map(
          (ex) =>
            `<option value="${ex.id}" ${String(ex.id) === focusVal ? "selected" : ""}>${escapeHtml(ex.subject)}: ${escapeHtml(ex.title)} (${ex.exam_date})</option>`
        ),
      ].join("");

      editorHtml = `
        <form class="card-elevated stack-md" id="dayOverrideForm" data-date="${selectedDay.date}">
          <div class="row-between">
            <div>
              <span class="section-label">Reprogram Day</span>
              <h3 style="margin: 2px 0 0; font-size: 16px;">${escapeHtml(selectedDay.weekday_name)} (${escapeHtml(selectedDay.date)})</h3>
            </div>
            <div class="row-gap">
              <button type="button" class="btn-ghost-sm" id="btnOpenDayInToday">Open in Today &rarr;</button>
              <button type="button" class="btn-ghost-sm" id="btnResetDayOverride">Reset Default</button>
            </div>
          </div>

          <div class="grid-3">
            <div class="stack-xs">
              <label for="dayEditMode" class="section-label">Day Mode</label>
              <select id="dayEditMode" class="select">${modeOpts}</select>
            </div>
            <div class="stack-xs">
              <label for="dayEditFocusExam" class="section-label">Pin Exam Focus</label>
              <select id="dayEditFocusExam" class="select">${examOpts}</select>
            </div>
            <div class="stack-xs">
              <label for="dayEditNote" class="section-label">Note (optional)</label>
              <input type="text" id="dayEditNote" class="input" value="${escapeHtml(ov.note || "")}" placeholder="e.g. Marek's birthday party">
            </div>
          </div>

          <div class="stack-xs">
            <div class="row-between">
              <label class="row-gap" style="font-size: 12.5px; cursor: pointer;">
                <input type="checkbox" id="dayEditCustomToggle" ${hasCustomMins ? "checked" : ""}>
                <span>Override Available Study Minutes manually</span>
              </label>
              <span class="mono" style="font-size: 13px;" id="dayEditMinutesLabel">${sliderVal}m</span>
            </div>
            <div class="row-gap">
              <input type="range" id="dayEditSlider" min="0" max="240" step="5" value="${sliderVal}" style="flex: 1;" ${hasCustomMins ? "" : "disabled"}>
              <input type="number" id="dayEditMinutes" class="input mono" min="0" max="480" step="5" value="${sliderVal}" style="width: 90px;" ${hasCustomMins ? "" : "disabled"}>
            </div>
          </div>

          <div class="row-end">
            <button type="submit" class="btn-primary">Save &amp; Rebalance Week</button>
          </div>
        </form>`;
    }

    // Collapsible Weekly Anchors Editor
    const anchorsByDay = WEEKDAYS.map((name, wd) => {
      const list = anchors.filter((a) => a.weekday === wd);
      const rows = list.length
        ? list
            .map(
              (a) => `
            <div class="anchor-row">
              <div class="row-gap">
                <span class="anchor-time">${escapeHtml(a.start_time)}–${escapeHtml(a.end_time)}</span>
                <span>${escapeHtml(a.title)}</span>
                <span class="badge">${escapeHtml(a.category)}</span>
              </div>
              <button type="button" class="btn-danger-sm" data-del-anchor="${escapeHtml(a.id)}">Delete</button>
            </div>`
            )
            .join("")
        : `<div class="muted-text" style="font-size: 12px;">No anchors</div>`;

      return `
        <div class="stack-xs">
          <div class="section-label">${name}</div>
          ${rows}
        </div>`;
    }).join("");

    el.innerHTML = `
      <div class="page-header">
        <div class="page-title-group">
          <h1 class="page-title">Dynamic Week Reprogrammer</h1>
          <p class="page-subtitle mono">${escapeHtml(wp.week_start)} &rarr; ${escapeHtml(wp.week_end)} · ${summary.total_scheduled_min || 0}m planned / ${summary.total_remaining_capacity_min || 0}m remaining capacity</p>
        </div>
        <div class="date-nav">
          <button type="button" id="btnPrevWeek" title="Previous week ([)">&lt; Prev Week</button>
          <button type="button" id="btnThisWeek" class="date-current" title="Jump to This Week (T)">This Week</button>
          <button type="button" id="btnNextWeek" title="Next week (])">Next Week &gt;</button>
        </div>
      </div>

      ${overCapBanner}

      <div class="grid-4">${quotasHtml}</div>

      <div class="week-grid">${daysGridHtml}</div>

      ${editorHtml}

      <div class="card stack-md">
        <div class="row-between">
          <div>
            <span class="section-label">Schedule Foundation</span>
            <h2 style="margin: 2px 0 0; font-size: 15px;">Edit My Weekly Anchors (${anchors.length})</h2>
          </div>
          <div class="row-gap">
            <button type="button" class="btn-ghost-sm" id="btnToggleAnchors">${anchorsExpanded ? "Collapse" : "Expand Editor"}</button>
          </div>
        </div>

        ${
          anchorsExpanded
            ? `<form id="addAnchorForm" class="card-elevated stack-sm">
                 <div class="section-label">+ Add Anchor</div>
                 <div class="grid-4">
                   <select id="ancWeekday" class="select">
                     ${WEEKDAYS.map((w, idx) => `<option value="${idx}">${w}</option>`).join("")}
                   </select>
                   <input type="time" id="ancStart" class="input mono" value="16:00" required>
                   <input type="time" id="ancEnd" class="input mono" value="17:00" required>
                   <select id="ancCategory" class="select">
                     <option value="school">school</option>
                     <option value="class">class</option>
                     <option value="training">training</option>
                     <option value="rest">rest</option>
                     <option value="routine">routine</option>
                     <option value="health">health</option>
                     <option value="custom">custom</option>
                   </select>
                 </div>
                 <div class="grid-2">
                   <input type="text" id="ancTitle" class="input" placeholder="Anchor title (e.g. Physiotherapy / Boxing)" required>
                   <input type="text" id="ancNotes" class="input" placeholder="Optional note">
                 </div>
                 <div class="row-between">
                   <button type="button" class="btn-danger-sm" id="btnResetAnchors">Reset to Default Schedule</button>
                   <button type="submit" class="btn-primary-sm">+ Add Anchor</button>
                 </div>
               </form>
               <div class="grid-2">${anchorsByDay}</div>`
            : `<p class="muted-text">Add, remove, or adjust school, online math, boxing, gym, and rest anchors without touching JSON files.</p>`
        }
      </div>
    `;

    // Bind Week navigation
    document.getElementById("btnPrevWeek")?.addEventListener("click", () => {
      App().state.weekDate = App().shiftIsoDate(wp.week_start, -7);
      App().state.selectedWeekDay = null;
      load();
    });
    document.getElementById("btnThisWeek")?.addEventListener("click", () => {
      App().state.weekDate = App().localIsoDate();
      App().state.selectedWeekDay = App().localIsoDate();
      load();
    });
    document.getElementById("btnNextWeek")?.addEventListener("click", () => {
      App().state.weekDate = App().shiftIsoDate(wp.week_start, 7);
      App().state.selectedWeekDay = null;
      load();
    });

    // Quota events
    el.querySelectorAll("[data-q-bump]").forEach((btn) => {
      btn.addEventListener("click", () =>
        handleQuotaBump(btn.getAttribute("data-q-bump"), parseInt(btn.getAttribute("data-q-delta"), 10))
      );
    });
    el.querySelectorAll("[data-edit-target]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.getAttribute("data-edit-target");
        editingTargetKey = editingTargetKey === key ? null : key;
        render();
      });
    });
    el.querySelectorAll("[data-save-target]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.getAttribute("data-save-target");
        const val = document.getElementById(`inputQuotaTarget_${key}`)?.value;
        handleQuotaTargetSave(key, val);
      });
    });

    // Day card selection
    el.querySelectorAll("[data-select-day]").forEach((btn) => {
      btn.addEventListener("click", () => {
        App().state.selectedWeekDay = btn.getAttribute("data-select-day");
        render();
      });
    });

    // Day override editor events
    const form = document.getElementById("dayOverrideForm");
    if (form) {
      form.addEventListener("submit", handleSaveDayOverride);
      const modeSel = document.getElementById("dayEditMode");
      const customToggle = document.getElementById("dayEditCustomToggle");
      const slider = document.getElementById("dayEditSlider");
      const numInp = document.getElementById("dayEditMinutes");
      const lbl = document.getElementById("dayEditMinutesLabel");

      const syncMinutesDisplay = (val) => {
        const clean = Math.max(0, parseInt(val, 10) || 0);
        if (slider) slider.value = String(clean);
        if (numInp) numInp.value = String(clean);
        if (lbl) lbl.textContent = `${clean}m`;
      };

      customToggle?.addEventListener("change", () => {
        const enabled = customToggle.checked;
        if (slider) slider.disabled = !enabled;
        if (numInp) numInp.disabled = !enabled;
      });

      modeSel?.addEventListener("change", () => {
        if (!customToggle?.checked) {
          const def = MODE_DEFAULT_MINS[modeSel.value];
          if (def !== null && def !== undefined) {
            syncMinutesDisplay(def);
          } else if (selectedDay) {
            syncMinutesDisplay(selectedDay.base_minutes || 60);
          }
        }
      });

      slider?.addEventListener("input", () => syncMinutesDisplay(slider.value));
      numInp?.addEventListener("input", () => syncMinutesDisplay(numInp.value));

      document.getElementById("btnResetDayOverride")?.addEventListener("click", () => {
        handleClearDayOverride(form.dataset.date);
      });
      document.getElementById("btnOpenDayInToday")?.addEventListener("click", () => {
        App().state.selectedDate = form.dataset.date;
        App().switchView("today");
      });
    }

    // Anchors editor events
    document.getElementById("btnToggleAnchors")?.addEventListener("click", () => {
      anchorsExpanded = !anchorsExpanded;
      render();
    });
    document.getElementById("addAnchorForm")?.addEventListener("submit", handleAddAnchor);
    document.getElementById("btnResetAnchors")?.addEventListener("click", handleResetAnchors);
    el.querySelectorAll("[data-del-anchor]").forEach((btn) => {
      btn.addEventListener("click", () => handleDeleteAnchor(btn.getAttribute("data-del-anchor")));
    });
  }

  global.HarnessWeekView = { load, render };
})(typeof window !== "undefined" ? window : globalThis);
