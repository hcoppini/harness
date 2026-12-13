/**
 * View 3: Tests, Vulcan Sync Health & Catch-Up Debt Ledger (`js/v2/exams_view.js`)
 */
(function (global) {
  "use strict";

  const API = () => global.HarnessAPIv2;
  const App = () => global.HarnessApp;

  let vulcanConnectOpen = false;
  let editingExamId = null;
  let showCompletedExams = false;

  const WEIGHT_LABELS = {
    3: "Sprawdzian (6d lead)",
    2: "Kartkówka (3d lead)",
    1: "Minor (1d lead)",
  };

  function container() {
    return document.getElementById("view-exams");
  }

  async function load() {
    const el = container();
    if (!el) return;
    if (!App().state.examsData) {
      el.innerHTML = `<div class="card muted-text">Loading tests, Vulcan status, and catch-up debt...</div>`;
    }
    try {
      const [examsRes, catchupRes] = await Promise.all([
        API().getExams(true),
        API().getCatchup(),
      ]);
      App().state.examsData = examsRes;
      App().state.catchupData = catchupRes;
      if (examsRes.vulcan_status) App().updateVulcanIndicator(examsRes.vulcan_status);
      render();
    } catch (err) {
      el.innerHTML = `
        <div class="alert-banner danger">
          <div>
            <strong>Failed to load Tests &amp; Debt</strong>
            <p class="muted-text">${App().escapeHtml(err.message || "API error")}</p>
          </div>
          <button type="button" class="btn-ghost-sm" id="btnRetryExams">Retry</button>
        </div>`;
      document.getElementById("btnRetryExams")?.addEventListener("click", load);
    }
  }

  async function handleSyncNow() {
    try {
      const res = await API().syncExams(App().localIsoDate());
      App().state.examsData = { exams: res.exams || [], vulcan_status: res.vulcan_status };
      if (res.vulcan_status) App().updateVulcanIndicator(res.vulcan_status);
      App().showToast("Vulcan sync complete");
      await load();
    } catch (_) {}
  }

  async function handleConnectToken(e) {
    e.preventDefault();
    const token = (document.getElementById("vulcanTokenInput")?.value || "").trim();
    if (!token) {
      App().showToast("Paste your eduVULCAN token or JSON payload");
      return;
    }
    try {
      const res = await API().connectVulcan(token);
      if (res.vulcan_status) App().updateVulcanIndicator(res.vulcan_status);
      vulcanConnectOpen = false;
      App().showToast("Vulcan connected!");
      await load();
    } catch (_) {}
  }

  async function handleAddTest(e) {
    e.preventDefault();
    const form = e.currentTarget;
    const payload = {
      subject: form.querySelector("#newExamSubject").value.trim(),
      title: form.querySelector("#newExamTitle").value.trim(),
      exam_date: form.querySelector("#newExamDate").value,
      scope: form.querySelector("#newExamScope").value.trim(),
      weight: parseInt(form.querySelector("#newExamWeight").value, 10) || 2,
    };
    if (!payload.subject || !payload.title || !payload.exam_date) {
      App().showToast("Subject, title, and date are required");
      return;
    }
    try {
      await API().createExam(payload);
      App().showToast(`Added test: ${payload.subject}`);
      form.reset();
      await load();
    } catch (_) {}
  }

  async function handleSaveExamEdit(e) {
    e.preventDefault();
    const form = e.currentTarget;
    const id = parseInt(form.dataset.examId, 10);
    const patch = {
      title: form.querySelector(".edit-exam-title").value.trim(),
      exam_date: form.querySelector(".edit-exam-date").value,
      scope: form.querySelector(".edit-exam-scope").value.trim(),
      weight: parseInt(form.querySelector(".edit-exam-weight").value, 10) || 2,
    };
    try {
      await API().updateExam(id, patch);
      editingExamId = null;
      App().showToast("Updated test");
      await load();
    } catch (_) {}
  }

  async function handleToggleExamDone(id, nextCompleted) {
    try {
      await API().updateExam(id, { completed: nextCompleted });
      App().showToast(nextCompleted ? "Marked test done" : "Reopened test");
      await load();
    } catch (_) {}
  }

  async function handleDeleteExam(id) {
    try {
      await API().deleteExam(id);
      App().showToast("Deleted test");
      await load();
    } catch (_) {}
  }

  async function handleJetbrainsAction(deltaTopics, logMinutes = 0) {
    try {
      const payload = { delta_topics: deltaTopics };
      if (logMinutes > 0) {
        payload.log_minutes = logMinutes;
        payload.date = App().localIsoDate();
      }
      await API().updateJetbrainsCatchup(payload);
      App().showToast(
        logMinutes > 0
          ? `Cleared 1 JetBrains topic & logged ${logMinutes}m`
          : `Updated JetBrains backlog (${deltaTopics > 0 ? "+" : ""}${deltaTopics})`
      );
      await load();
    } catch (_) {}
  }

  async function handleSetDeficitStatus(id, status) {
    try {
      await API().updateCatchup(id, { status });
      App().showToast(`Deficit marked ${status}`);
      await load();
    } catch (_) {}
  }

  async function handleDeleteDeficit(id) {
    try {
      await API().deleteCatchup(id);
      App().showToast("Removed deficit item");
      await load();
    } catch (_) {}
  }

  async function handleAddDeficit(e) {
    e.preventDefault();
    const form = e.currentTarget;
    const payload = {
      subject: form.querySelector("#newDefSubject").value.trim(),
      topic: form.querySelector("#newDefTopic").value.trim(),
      priority: parseInt(form.querySelector("#newDefPriority").value, 10) || 2,
      source_note: form.querySelector("#newDefNote").value.trim(),
      status: "open",
    };
    if (!payload.subject || !payload.topic) {
      App().showToast("Subject and topic are required");
      return;
    }
    try {
      await API().upsertCatchup(payload);
      App().showToast("Added school concept gap");
      form.reset();
      await load();
    } catch (_) {}
  }

  function render() {
    const el = container();
    const exData = App().state.examsData;
    const cuData = App().state.catchupData;
    if (!el || !exData || !cuData) return;

    const { escapeHtml, formatTimestampShort, shiftIsoDate, localIsoDate } = App();
    const vulcan = exData.vulcan_status || {};
    const allExams = exData.exams || [];
    const upcomingExams = allExams.filter((e) => !e.completed);
    const completedExams = allExams.filter((e) => e.completed);
    const deficits = cuData.deficits || [];
    const jb = cuData.jetbrains || {};

    const isWarning = Boolean(vulcan.session_expired || vulcan.is_stale);
    const vulcanTitle = vulcan.session_expired
      ? "Vulcan Session Expired"
      : vulcan.mode === "demo_tm1"
        ? "TM1 Simulator Mode"
        : vulcan.is_stale
          ? "Vulcan Sync Stale (>24h)"
          : "Vulcan Live Connected";

    const vulcanCardHtml = `
      <div class="${isWarning ? "alert-banner danger" : "card"} stack-sm">
        <div class="row-between" style="width: 100%;">
          <div class="stack-xs">
            <div class="row-gap">
              <span class="status-dot ${vulcan.session_expired ? "expired" : vulcan.is_stale ? "stale" : "ok"}"></span>
              <strong>${escapeHtml(vulcanTitle)}</strong>
              <span class="badge mono">${escapeHtml(vulcan.mode || "demo")}</span>
            </div>
            <div class="muted-text mono" style="font-size: 12px;">
              Last synced: ${escapeHtml(formatTimestampShort(vulcan.last_synced_at))}
              ${vulcan.student_name ? ` · ${escapeHtml(vulcan.student_name)}` : ""}
              ${vulcan.last_error ? ` · ${escapeHtml(vulcan.last_error)}` : ""}
            </div>
          </div>
          <div class="row-gap">
            <button type="button" class="btn-primary-sm" id="btnVulcanSyncNow">Sync Now</button>
            <button type="button" class="btn-ghost-sm" id="btnToggleVulcanConnect">${vulcanConnectOpen ? "Hide Token" : "Reconnect Vulcan Token"}</button>
          </div>
        </div>
        ${
          vulcanConnectOpen
            ? `<form id="vulcanConnectForm" class="stack-xs" style="width: 100%; padding-top: 8px; border-top: 1px solid var(--border);">
                 <label for="vulcanTokenInput" class="section-label">Paste eduVULCAN JWT / JSON / HTML snippet</label>
                 <textarea id="vulcanTokenInput" class="textarea mono" rows="3" placeholder='{"Tokens":["eyJ..."]}'></textarea>
                 <div class="row-end">
                   <button type="submit" class="btn-primary-sm">Connect Token</button>
                 </div>
               </form>`
            : ""
        }
      </div>`;

    const defaultTestDate = shiftIsoDate(localIsoDate(), 3);

    const renderExamRow = (ex) => {
      const dl = Number(ex.days_left ?? 0);
      const tBadgeClass = ex.completed ? "" : dl <= 1 ? "badge-red" : dl <= 3 ? "badge-amber" : "";
      const tLabel = dl === 0 ? "Today" : dl > 0 ? `T-${dl}d` : `${Math.abs(dl)}d ago`;
      const weightText = WEIGHT_LABELS[ex.weight] || `Weight ${ex.weight}`;
      const isEditing = editingExamId === ex.id;

      if (isEditing) {
        return `
          <form class="card-elevated stack-sm edit-exam-form" data-exam-id="${ex.id}">
            <div class="row-between">
              <strong>Edit ${escapeHtml(ex.subject)}</strong>
              <button type="button" class="btn-ghost-sm" data-cancel-exam-edit="${ex.id}">Cancel</button>
            </div>
            <div class="grid-3">
              <input type="text" class="input edit-exam-title" value="${escapeHtml(ex.title)}" required>
              <input type="date" class="input mono edit-exam-date" value="${escapeHtml(ex.exam_date)}" required>
              <select class="select edit-exam-weight">
                <option value="3" ${ex.weight === 3 ? "selected" : ""}>Sprawdzian (6d lead)</option>
                <option value="2" ${ex.weight === 2 ? "selected" : ""}>Kartkówka (3d lead)</option>
                <option value="1" ${ex.weight === 1 ? "selected" : ""}>Minor (1d lead)</option>
              </select>
            </div>
            <input type="text" class="input edit-exam-scope" value="${escapeHtml(ex.scope || "")}" placeholder="Scope / topics">
            <div class="row-end">
              <button type="submit" class="btn-primary-sm">Save Changes</button>
            </div>
          </form>`;
      }

      return `
        <div class="exam-row ${!ex.completed && dl <= 1 ? "is-urgent" : ""} ${ex.completed ? "is-completed" : ""}">
          <div class="row-gap" style="align-items: flex-start; flex: 1; min-width: 240px;">
            <input type="checkbox" class="exam-done-check" data-exam-done="${ex.id}" ${ex.completed ? "checked" : ""} title="Mark done" style="margin-top: 4px; accent-color: var(--accent-emerald);">
            <div class="stack-xs">
              <div class="row-gap">
                <strong>${escapeHtml(ex.subject)}</strong>
                <span class="badge ${tBadgeClass}">${escapeHtml(tLabel)}</span>
                <span class="badge">${escapeHtml(weightText)}</span>
                <span class="badge">${escapeHtml(ex.source || "manual")}</span>
              </div>
              <div style="font-size: 14px; font-weight: 500;">${escapeHtml(ex.title)}</div>
              ${ex.scope ? `<div class="muted-text" style="font-size: 12px;">${escapeHtml(ex.scope)}</div>` : ""}
              <div class="muted-text mono" style="font-size: 11.5px;">Date: ${escapeHtml(ex.exam_date)}</div>
            </div>
          </div>
          <div class="row-gap">
            ${!ex.completed ? `<button type="button" class="btn-primary-sm" data-study-today="${ex.id}">Study Today</button>` : ""}
            <button type="button" class="btn-ghost-sm" data-edit-exam="${ex.id}">Edit</button>
            <button type="button" class="btn-danger-sm" data-del-exam="${ex.id}">Delete</button>
          </div>
        </div>`;
    };

    const upcomingHtml = upcomingExams.length
      ? upcomingExams.map(renderExamRow).join("")
      : `<div class="card muted-text">No upcoming tests logged. Add one above in 5 seconds.</div>`;

    const deficitsHtml = deficits.length
      ? deficits
          .map((d) => {
            const pBadge = d.priority === 1 ? "badge-red" : d.priority === 2 ? "badge-amber" : "badge-blue";
            const st = d.status || "open";
            return `
              <div class="deficit-row ${st === "resolved" ? "is-resolved" : ""}">
                <div class="stack-xs" style="flex: 1; min-width: 220px;">
                  <div class="row-gap">
                    <span class="badge ${pBadge}">P${d.priority}</span>
                    <strong>${escapeHtml(d.subject)}</strong>
                    <span class="badge ${st === "active" ? "badge-indigo" : st === "resolved" ? "badge-emerald" : ""}">${escapeHtml(st)}</span>
                  </div>
                  <div style="font-size: 13.5px;">${escapeHtml(d.topic)}</div>
                  ${d.source_note ? `<div class="muted-text" style="font-size: 12px;">${escapeHtml(d.source_note)}</div>` : ""}
                </div>
                <div class="row-gap">
                  <button type="button" class="btn-ghost-sm ${st === "active" ? "badge-indigo" : ""}" data-def-status="${escapeHtml(d.id)}" data-next-status="active">Active</button>
                  <button type="button" class="btn-ghost-sm" data-def-status="${escapeHtml(d.id)}" data-next-status="open">Open</button>
                  <button type="button" class="btn-emerald-sm" data-def-status="${escapeHtml(d.id)}" data-next-status="resolved">Resolved</button>
                  <button type="button" class="btn-danger-sm" data-del-def="${escapeHtml(d.id)}">Del</button>
                </div>
              </div>`;
          })
          .join("")
      : `<div class="card muted-text">Zero school material deficits.</div>`;

    el.innerHTML = `
      <div class="page-header">
        <div class="page-title-group">
          <h1 class="page-title">Tests, Vulcan Health &amp; Catch-Up Debt</h1>
          <p class="page-subtitle">Direct defense queue + honest backlog ledger</p>
        </div>
      </div>

      ${vulcanCardHtml}

      <form id="addTestForm" class="card stack-sm">
        <div class="section-label">+ Add Test (5-Second Entry)</div>
        <datalist id="polishSubjectsList">
          <option value="Matematyka"></option>
          <option value="Informatyka"></option>
          <option value="Fizyka"></option>
          <option value="Język polski"></option>
          <option value="Język angielski"></option>
          <option value="Język niemiecki"></option>
          <option value="Geografia"></option>
          <option value="Historia"></option>
          <option value="Biologia"></option>
          <option value="Chemia"></option>
        </datalist>
        <div class="grid-4">
          <input type="text" id="newExamSubject" list="polishSubjectsList" class="input" placeholder="Subject (e.g. Matematyka)" required>
          <input type="text" id="newExamTitle" class="input" placeholder="Title / Topic" required>
          <input type="date" id="newExamDate" class="input mono" value="${defaultTestDate}" required>
          <select id="newExamWeight" class="select">
            <option value="3">Sprawdzian (6d lead)</option>
            <option value="2" selected>Kartkówka (3d lead)</option>
            <option value="1">Minor (1d lead)</option>
          </select>
        </div>
        <div class="row-between">
          <input type="text" id="newExamScope" class="input" placeholder="Optional scope / chapters" style="flex: 1; min-width: 200px;">
          <button type="submit" class="btn-primary">+ Add Test</button>
        </div>
      </form>

      <div class="stack-sm">
        <div class="row-between">
          <span class="section-label">Upcoming Tests (${upcomingExams.length})</span>
          ${
            completedExams.length
              ? `<button type="button" class="btn-ghost-sm" id="btnToggleCompletedExams">${showCompletedExams ? "Hide" : "Show"} Completed (${completedExams.length})</button>`
              : ""
          }
        </div>
        ${upcomingHtml}
        ${showCompletedExams && completedExams.length ? `<div class="stack-xs">${completedExams.map(renderExamRow).join("")}</div>` : ""}
      </div>

      <div class="card-elevated stack-sm">
        <div class="row-between">
          <div>
            <span class="section-label">JetBrains Youth Coding Club</span>
            <h2 style="margin: 2px 0 0; font-size: 16px;">${jb.topics_behind ?? 0} topics behind</h2>
            <p class="muted-text">${escapeHtml(jb.current_topic || "")} · ${escapeHtml(jb.new_topic_cadence || "Weekly")}</p>
          </div>
          <div class="row-gap">
            <button type="button" class="btn-emerald-sm" id="btnJbClearOne">-1 Topic Cleared</button>
            <button type="button" class="btn-primary-sm" id="btnJbClearAndLog">-1 Topic + Log 30m</button>
            <button type="button" class="btn-ghost-sm" id="btnJbAddOne">+1</button>
          </div>
        </div>
      </div>

      <div class="stack-sm">
        <div class="row-between">
          <span class="section-label">School Material Deficit Ledger (${cuData.open_count ?? 0} open)</span>
        </div>

        <form id="addDeficitForm" class="card stack-sm">
          <div class="section-label">+ Add Gap</div>
          <div class="grid-3">
            <input type="text" id="newDefSubject" list="polishSubjectsList" class="input" placeholder="Subject" required>
            <input type="text" id="newDefTopic" class="input" placeholder="Concept gap / topic" required>
            <select id="newDefPriority" class="select">
              <option value="1">P1 — Critical</option>
              <option value="2" selected>P2 — Standard</option>
              <option value="3">P3 — Low</option>
            </select>
          </div>
          <div class="row-between">
            <input type="text" id="newDefNote" class="input" placeholder="Source note (optional)" style="flex: 1; min-width: 200px;">
            <button type="submit" class="btn-primary-sm">+ Add Gap</button>
          </div>
        </form>

        <div class="stack-xs">${deficitsHtml}</div>
      </div>
    `;

    // Bind Vulcan events
    document.getElementById("btnVulcanSyncNow")?.addEventListener("click", handleSyncNow);
    document.getElementById("btnToggleVulcanConnect")?.addEventListener("click", () => {
      vulcanConnectOpen = !vulcanConnectOpen;
      render();
    });
    document.getElementById("vulcanConnectForm")?.addEventListener("submit", handleConnectToken);

    // Bind Tests events
    document.getElementById("addTestForm")?.addEventListener("submit", handleAddTest);
    document.getElementById("btnToggleCompletedExams")?.addEventListener("click", () => {
      showCompletedExams = !showCompletedExams;
      render();
    });

    el.querySelectorAll("[data-study-today]").forEach((btn) => {
      btn.addEventListener("click", () => App().focusExamToday(parseInt(btn.getAttribute("data-study-today"), 10)));
    });
    el.querySelectorAll("[data-edit-exam]").forEach((btn) => {
      btn.addEventListener("click", () => {
        editingExamId = parseInt(btn.getAttribute("data-edit-exam"), 10);
        render();
      });
    });
    el.querySelectorAll("[data-cancel-exam-edit]").forEach((btn) => {
      btn.addEventListener("click", () => {
        editingExamId = null;
        render();
      });
    });
    el.querySelectorAll(".edit-exam-form").forEach((form) => {
      form.addEventListener("submit", handleSaveExamEdit);
    });
    el.querySelectorAll("[data-exam-done]").forEach((chk) => {
      chk.addEventListener("change", () =>
        handleToggleExamDone(parseInt(chk.getAttribute("data-exam-done"), 10), chk.checked)
      );
    });
    el.querySelectorAll("[data-del-exam]").forEach((btn) => {
      btn.addEventListener("click", () => handleDeleteExam(parseInt(btn.getAttribute("data-del-exam"), 10)));
    });

    // Bind JetBrains & Deficits events
    document.getElementById("btnJbClearOne")?.addEventListener("click", () => handleJetbrainsAction(-1, 0));
    document.getElementById("btnJbClearAndLog")?.addEventListener("click", () => handleJetbrainsAction(-1, 30));
    document.getElementById("btnJbAddOne")?.addEventListener("click", () => handleJetbrainsAction(1, 0));
    document.getElementById("addDeficitForm")?.addEventListener("submit", handleAddDeficit);

    el.querySelectorAll("[data-def-status]").forEach((btn) => {
      btn.addEventListener("click", () =>
        handleSetDeficitStatus(btn.getAttribute("data-def-status"), btn.getAttribute("data-next-status"))
      );
    });
    el.querySelectorAll("[data-del-def]").forEach((btn) => {
      btn.addEventListener("click", () => handleDeleteDeficit(btn.getAttribute("data-del-def")));
    });
  }

  global.HarnessExamsView = { load, render };
})(typeof window !== "undefined" ? window : globalThis);
