/**
 * View 5: Logs & Plans — Control Room, Overrides & History (`js/v2/logs_view.js`)
 * Renders into #view-logs.
 * 1. Schedule Exception & Capacity Redistribution
 * 2. Triage Inbox (Overdue Exams & Stale Items)
 * 3. Full 16-Week Dark-Mint Adherence Heatmap & Activity Log
 * 4. Recurring Weekly Anchors & Vulcan Sync
 */
(function (global) {
  "use strict";

  const API = () => global.HarnessAPIv2;
  const App = () => global.HarnessApp;

  const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

  const localState = {
    triage: null,
    heatmap: null,
    exceptionDraft: null,
    exceptionPreview: null,
    addAnchorOpen: false,
    vulcanConnectOpen: false,
  };

  function container() {
    return document.getElementById("view-logs");
  }

  function ensureDraftDefaults() {
    const todayIso = App().localIsoDate();
    if (!localState.exceptionDraft) {
      localState.exceptionDraft = {
        kind: "holiday",
        start_date: todayIso,
        end_date: todayIso,
        note: "",
      };
    }
  }

  async function load() {
    const el = container();
    if (!el) return;
    ensureDraftDefaults();

    if (!localState.triage || !localState.heatmap) {
      el.innerHTML = `<div class="empty-line">Loading Logs &amp; Plans...</div>`;
    }

    try {
      const todayIso = App().localIsoDate();
      const [triageRes, heatmapRes, anchorsRes, examsRes] = await Promise.all([
        API().getTriage(todayIso),
        API().getHeatmap(112, todayIso),
        API().getAnchors(),
        API().getExams(false),
      ]);
      localState.triage = triageRes;
      localState.heatmap = heatmapRes;
      App().state.heatmapData = heatmapRes;
      App().state.anchors = anchorsRes.anchors || [];
      App().state.examsData = examsRes;
      if (examsRes.vulcan_status) App().updateVulcanIndicator(examsRes.vulcan_status);
      render();
    } catch (err) {
      el.innerHTML = `
        <div class="inline-notice">
          <div>
            <strong>Failed to load Logs &amp; Plans</strong>
            <p class="muted-text">${App().escapeHtml(err.message || "API error")}</p>
          </div>
          <button type="button" class="btn-elevated" id="btnRetryLogs">Retry</button>
        </div>`;
      document.getElementById("btnRetryLogs")?.addEventListener("click", load);
    }
  }

  function readExceptionForm() {
    const kind = document.getElementById("excKind")?.value || "holiday";
    const start_date = document.getElementById("excStartDate")?.value || App().localIsoDate();
    const end_date = document.getElementById("excEndDate")?.value || start_date;
    const note = (document.getElementById("excNote")?.value || "").trim();
    localState.exceptionDraft = { kind, start_date, end_date, note };
    return localState.exceptionDraft;
  }

  async function handlePreviewException(e) {
    e.preventDefault();
    const payload = readExceptionForm();
    if (!payload.start_date || !payload.end_date) {
      App().showToast("Start and end dates are required");
      return;
    }
    try {
      const preview = await API().previewException(payload);
      localState.exceptionPreview = preview;
      render();
    } catch (_) {}
  }

  async function handleApplyException() {
    const payload = localState.exceptionPreview
      ? {
          kind: localState.exceptionPreview.kind,
          start_date: localState.exceptionPreview.start_date,
          end_date: localState.exceptionPreview.end_date,
          note: localState.exceptionPreview.note || "",
          redistribute: true,
        }
      : { ...readExceptionForm(), redistribute: true };

    try {
      const res = await API().applyException(payload);
      if (res.week_plan) App().state.weekPlan = res.week_plan;
      localState.exceptionPreview = null;
      App().showToast(
        `Applied ${payload.kind} (${res.paused_minutes || 0}m redistributed)`
      );
      await load();
    } catch (_) {}
  }

  async function handleTriageExam(examId, action) {
    const todayIso = App().localIsoDate();
    try {
      const res = await API().triageExam(examId, {
        action,
        date: todayIso,
        target_date: todayIso,
      });
      if (res.triage) localState.triage = res.triage;
      const msgMap = {
        move_to_week: "Moved exam to this week",
        done: "Marked exam done",
        archive: "Archived exam",
      };
      App().showToast(msgMap[action] || "Updated triage item");
      render();
    } catch (_) {}
  }

  async function handleResolveDeficit(deficitId) {
    try {
      await API().updateCatchup(deficitId, { status: "resolved" });
      App().showToast("Marked deficit resolved");
      await load();
    } catch (_) {}
  }

  async function handleAddAnchor(e) {
    e.preventDefault();
    const form = e.currentTarget;
    const payload = {
      weekday: parseInt(form.querySelector("#logsAncWeekday").value, 10),
      start_time: form.querySelector("#logsAncStart").value,
      end_time: form.querySelector("#logsAncEnd").value,
      title: form.querySelector("#logsAncTitle").value.trim(),
      category: form.querySelector("#logsAncCategory").value,
      is_fixed: true,
      notes: form.querySelector("#logsAncNotes").value.trim(),
    };
    if (!payload.title || !payload.start_time || !payload.end_time) {
      App().showToast("Weekday, start, end, and title are required");
      return;
    }
    try {
      const res = await API().saveAnchor(payload);
      App().state.anchors = res.anchors || [];
      localState.addAnchorOpen = false;
      App().showToast(`Added anchor: ${payload.title}`);
      await load();
    } catch (_) {}
  }

  async function handleDeleteAnchor(anchorId) {
    try {
      const res = await API().deleteAnchor(anchorId);
      App().state.anchors = res.anchors || [];
      App().showToast("Removed anchor");
      render();
    } catch (_) {}
  }

  async function handleResetAnchors() {
    if (!global.confirm("Restore default weekly anchors?")) return;
    try {
      const res = await API().resetAnchors();
      App().state.anchors = res.anchors || [];
      App().showToast("Restored default weekly anchors");
      render();
    } catch (_) {}
  }

  async function handleSyncVulcan() {
    try {
      const res = await API().syncExams(App().localIsoDate());
      App().state.examsData = { exams: res.exams || [], vulcan_status: res.vulcan_status };
      if (res.vulcan_status) App().updateVulcanIndicator(res.vulcan_status);
      App().showToast("Vulcan sync complete");
      await load();
    } catch (_) {}
  }

  async function handleConnectVulcan(e) {
    e.preventDefault();
    const token = (document.getElementById("logsVulcanTokenInput")?.value || "").trim();
    if (!token) {
      App().showToast("Paste your eduVULCAN token or JSON payload");
      return;
    }
    try {
      const res = await API().connectVulcan(token);
      if (res.vulcan_status) App().updateVulcanIndicator(res.vulcan_status);
      localState.vulcanConnectOpen = false;
      App().showToast("Vulcan token connected");
      await load();
    } catch (_) {}
  }

  function renderExceptionPreview(preview) {
    if (!preview) return "";
    const { escapeHtml } = App();
    const affected = preview.affected_days || [];
    const redir = preview.redistribution || [];

    const affectedHtml = affected.length
      ? affected
          .map(
            (d) => `
          <div class="row-between">
            <span class="mono" style="font-size: 12.5px;">${escapeHtml(d.date)} (${escapeHtml((d.weekday || "").slice(0, 3))})</span>
            <span class="mono muted-num">${Number(d.base_capacity || 0)}m &rarr; ${Number(d.new_capacity || 0)}m (${Number(d.paused_minutes || 0)}m paused)</span>
          </div>`
          )
          .join("")
      : `<div class="muted-text">No days affected.</div>`;

    const redirHtml = redir.length
      ? redir
          .map(
            (r) => `
          <div class="row-between">
            <span class="mono" style="font-size: 12.5px;">${escapeHtml(r.date)} (${escapeHtml((r.weekday || "").slice(0, 3))})</span>
            <span class="mono" style="font-size: 12.5px; color: var(--mint-bright);">+${Number(r.added_minutes || 0)}m (&rarr; ${Number(r.new_capacity || 0)}m)</span>
          </div>`
          )
          .join("")
      : `<div class="muted-text">No open capacity headroom needed for redistribution.</div>`;

    return `
      <div class="exception-preview">
        <div class="row-between">
          <span class="section-label">Redistribution Preview</span>
          <span class="mono" style="color: var(--mint-bright);">${Number(preview.paused_minutes || 0)}m paused</span>
        </div>
        <div class="grid-2">
          <div class="stack-xs">
            <span class="section-label">Affected Days</span>
            ${affectedHtml}
          </div>
          <div class="stack-xs">
            <span class="section-label">Target Open Days</span>
            ${redirHtml}
          </div>
        </div>
        <div class="row-end">
          <button type="button" class="btn-elevated btn-elevated-sm" id="btnDismissPreview">Clear</button>
          <button type="button" class="btn-elevated-mint btn-elevated-sm" id="btnApplyException">Apply &amp; Redistribute</button>
        </div>
      </div>`;
  }

  function render() {
    const el = container();
    if (!el) return;
    ensureDraftDefaults();

    const { escapeHtml, formatTimestampShort } = App();
    const draft = localState.exceptionDraft;
    const triage = localState.triage || {};
    const overdueExams = triage.overdue_exams || [];
    const staleDeficits = triage.stale_deficits || [];
    const heatmap = localState.heatmap || {};
    const hmDays = (heatmap.days || []).slice(-112);
    const recentSessions = heatmap.recent_sessions || [];
    const anchors = App().state.anchors || [];
    const vulcan = (App().state.examsData && App().state.examsData.vulcan_status) || App().state.vulcanStatus || {};

    // Section 2: Triage Inbox
    const overdueHtml = overdueExams.length
      ? overdueExams
          .map(
            (ex) => `
          <div class="hairline-row">
            <div class="row-copy">
              <div class="row-title">${escapeHtml(ex.subject)} &mdash; ${escapeHtml(ex.title)}</div>
              <div class="row-meta mono">${escapeHtml(ex.exam_date)} &middot; ${Number(ex.days_overdue || 0)}d overdue${ex.scope ? ` · ${escapeHtml(ex.scope)}` : ""}</div>
            </div>
            <div class="row-gap">
              <button type="button" class="btn-elevated btn-elevated-sm" data-triage-exam="${ex.id}" data-triage-action="move_to_week">Move to Week</button>
              <button type="button" class="btn-elevated-mint btn-elevated-sm" data-triage-exam="${ex.id}" data-triage-action="done">Mark Done</button>
              <button type="button" class="btn-elevated btn-elevated-sm" data-triage-exam="${ex.id}" data-triage-action="archive">Archive</button>
            </div>
          </div>`
          )
          .join("")
      : "";

    const staleHtml = staleDeficits.length
      ? staleDeficits
          .map(
            (d) => `
          <div class="hairline-row">
            <div class="row-copy">
              <div class="row-title">${escapeHtml(d.subject)} &mdash; ${escapeHtml(d.topic)}</div>
              <div class="row-meta mono">Concept gap &middot; ${Number(d.days_stale || 0)}d stale</div>
            </div>
            <div class="row-gap">
              <button type="button" class="btn-elevated-mint btn-elevated-sm" data-resolve-deficit="${escapeHtml(d.id)}">Resolve</button>
            </div>
          </div>`
          )
          .join("")
      : "";

    const triageBodyHtml =
      overdueHtml || staleHtml
        ? `<div class="hairline-list">${overdueHtml}${staleHtml}</div>`
        : `<div class="empty-line">Triage inbox clear — no overdue exams or stale items.</div>`;

    // Section 3: 16-Week Heatmap & Activity Log
    const hmCells = hmDays.length
      ? hmDays
          .map((d) => {
            const lvl = Math.max(0, Math.min(4, Number(d.level || 0)));
            const mins = Number(d.minutes || 0);
            return `<div class="heatmap-cell hm-${lvl}" title="${escapeHtml(d.date)}: ${mins}m"></div>`;
          })
          .join("")
      : `<span class="muted-text">No adherence history recorded yet.</span>`;

    const streak = Number(heatmap.streak || 0);
    const activeDays = Number(heatmap.active_days || 0);
    const totalHours = (Number(heatmap.total_minutes || 0) / 60).toFixed(1);

    const sessionsHtml = recentSessions.length
      ? recentSessions
          .map(
            (s) => `
          <div class="hairline-row">
            <span class="row-index mono">${escapeHtml(String(s.date || "").slice(0, 10))}</span>
            <div class="row-copy">
              <div class="row-title">${escapeHtml(s.title)}</div>
              <div class="row-meta">${escapeHtml([s.subject, s.category].filter(Boolean).join(" · "))}</div>
            </div>
            <span class="mono muted-num">${Number(s.minutes || 0)}m</span>
          </div>`
          )
          .join("")
      : `<div class="empty-line">No logged focus sessions yet.</div>`;

    // Section 4: Recurring Anchors & Vulcan Control Room
    const anchorsHtml = anchors.length
      ? anchors
          .map(
            (a) => `
          <div class="hairline-row">
            <span class="row-index mono">${escapeHtml((WEEKDAYS[a.weekday] || "").slice(0, 3))} ${escapeHtml(a.start_time)}&ndash;${escapeHtml(a.end_time)}</span>
            <div class="row-copy">
              <div class="row-title">${escapeHtml(a.title)}</div>
              <div class="row-meta">${escapeHtml([a.category, a.notes].filter(Boolean).join(" · "))}</div>
            </div>
            <button type="button" class="btn-danger-sm" data-del-anchor="${escapeHtml(a.id)}">Delete</button>
          </div>`
          )
          .join("")
      : `<div class="empty-line">No recurring anchors configured.</div>`;

    const addAnchorFormHtml = localState.addAnchorOpen
      ? `
        <form id="logsAddAnchorForm" class="inline-form-strip">
          <div class="grid-4">
            <select id="logsAncWeekday" class="select">
              ${WEEKDAYS.map((w, idx) => `<option value="${idx}">${w}</option>`).join("")}
            </select>
            <input type="time" id="logsAncStart" class="input mono" value="16:00" required>
            <input type="time" id="logsAncEnd" class="input mono" value="17:00" required>
            <select id="logsAncCategory" class="select">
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
            <input type="text" id="logsAncTitle" class="input" placeholder="Anchor title (e.g. Boxing)" required>
            <input type="text" id="logsAncNotes" class="input" placeholder="Optional note">
          </div>
          <div class="row-between">
            <button type="button" class="btn-danger-sm" id="btnResetAnchors">Reset Defaults</button>
            <div class="row-gap">
              <button type="button" class="btn-elevated btn-elevated-sm" id="btnCancelAddAnchor">Cancel</button>
              <button type="submit" class="btn-elevated-primary btn-elevated-sm">Save Anchor</button>
            </div>
          </div>
        </form>`
      : "";

    const vulcanSummary = vulcan.session_expired
      ? "Vulcan Session Expired"
      : vulcan.mode === "demo_tm1"
        ? "TM1 Simulator Mode"
        : vulcan.is_stale
          ? "Vulcan Sync Stale"
          : "Vulcan Connected";

    const triageTotal = Number((triage.counts && triage.counts.total) || overdueExams.length + staleDeficits.length);

    el.innerHTML = `
      <header class="page-header">
        <div class="page-title-group">
          <h1 class="page-title">Logs &amp; Plans</h1>
          <p class="page-subtitle">Schedule exceptions, overdue triage, 16-week adherence &amp; system anchors</p>
        </div>
      </header>

      <!-- Section 1: Announce Holiday / Schedule Exception & Redistribute -->
      <section class="open-section" aria-label="Schedule Exception and Redistribution">
        <div class="section-head">
          <span class="section-label">Announce Holiday / Schedule Exception</span>
        </div>
        <form id="exceptionForm" class="stack-sm">
          <div class="grid-4">
            <div class="stack-xs">
              <label for="excKind" class="section-label">Kind</label>
              <select id="excKind" class="select">
                <option value="holiday" ${draft.kind === "holiday" ? "selected" : ""}>Holiday</option>
                <option value="sick" ${draft.kind === "sick" ? "selected" : ""}>Sick Day</option>
                <option value="exam_crunch" ${draft.kind === "exam_crunch" ? "selected" : ""}>Exam Crunch</option>
                <option value="travel" ${draft.kind === "travel" ? "selected" : ""}>Travel</option>
              </select>
            </div>
            <div class="stack-xs">
              <label for="excStartDate" class="section-label">Start Date</label>
              <input type="date" id="excStartDate" class="input mono" value="${escapeHtml(draft.start_date)}" required>
            </div>
            <div class="stack-xs">
              <label for="excEndDate" class="section-label">End Date</label>
              <input type="date" id="excEndDate" class="input mono" value="${escapeHtml(draft.end_date)}" required>
            </div>
            <div class="stack-xs">
              <label for="excNote" class="section-label">Note (optional)</label>
              <input type="text" id="excNote" class="input" value="${escapeHtml(draft.note)}" placeholder="e.g. Winter break / Trip">
            </div>
          </div>
          <div class="row-end">
            <button type="submit" class="btn-elevated" id="btnPreviewException">Preview Redistribution</button>
          </div>
        </form>
        ${renderExceptionPreview(localState.exceptionPreview)}
      </section>

      <!-- Section 2: Triage Inbox -->
      <section class="open-section hairline-top" aria-label="Triage Inbox">
        <div class="section-head">
          <span class="section-label">Triage Inbox &middot; Overdue &amp; Stale</span>
          <span class="mono muted-num">${triageTotal} item${triageTotal === 1 ? "" : "s"}</span>
        </div>
        ${triageBodyHtml}
      </section>

      <!-- Section 3: Full 16-Week Adherence Heatmap & Activity Log -->
      <section class="open-section hairline-top" aria-label="16-Week Adherence Heatmap and Activity Log">
        <div class="section-head">
          <span class="section-label">16-Week Adherence</span>
          <span class="mono muted-num">${streak}d streak &middot; ${activeDays} active days &middot; ${totalHours}h logged</span>
        </div>
        <div class="heatmap-trigger" style="cursor: default;">
          <div class="heatmap-grid">${hmCells}</div>
        </div>
        <div class="section-head" style="margin-top: 8px;">
          <span class="section-label">Recent Focus Sessions</span>
          <span class="mono muted-num">${recentSessions.length} entries</span>
        </div>
        <div class="hairline-list">${sessionsHtml}</div>
      </section>

      <!-- Section 4: Recurring Weekly Anchors & Vulcan Sync -->
      <section class="open-section hairline-top" aria-label="Recurring Weekly Anchors and Vulcan Sync">
        <div class="section-head">
          <span class="section-label">Recurring Weekly Anchors</span>
          <button type="button" class="btn-elevated btn-elevated-sm" id="btnToggleAddAnchor">${localState.addAnchorOpen ? "Close" : "+ Add Anchor"}</button>
        </div>
        ${addAnchorFormHtml}
        <div class="hairline-list">${anchorsHtml}</div>

        <div class="hairline-top stack-sm">
          <div class="row-between">
            <div class="row-copy">
              <div class="section-label">Vulcan Sync</div>
              <div class="row-title">${escapeHtml(vulcanSummary)}</div>
              <div class="row-meta mono">Last synced: ${escapeHtml(formatTimestampShort(vulcan.last_synced_at))}${vulcan.student_name ? ` · ${escapeHtml(vulcan.student_name)}` : ""}</div>
            </div>
            <div class="row-gap">
              <button type="button" class="btn-elevated-primary btn-elevated-sm" id="btnLogsVulcanSync">Sync Now</button>
              <button type="button" class="btn-elevated btn-elevated-sm" id="btnLogsToggleVulcanConnect">${localState.vulcanConnectOpen ? "Hide Token" : "Connect Token"}</button>
            </div>
          </div>
          ${
            localState.vulcanConnectOpen
              ? `
                <form id="logsVulcanConnectForm" class="inline-form-strip">
                  <label for="logsVulcanTokenInput" class="section-label">eduVULCAN Token / JSON Payload</label>
                  <textarea id="logsVulcanTokenInput" class="textarea mono" rows="3" placeholder='{"Tokens":["eyJ..."]}'></textarea>
                  <div class="row-end">
                    <button type="submit" class="btn-elevated-primary btn-elevated-sm">Connect Token</button>
                  </div>
                </form>`
              : ""
          }
        </div>
      </section>
    `;

    // Section 1 events
    document.getElementById("exceptionForm")?.addEventListener("submit", handlePreviewException);
    document.getElementById("btnDismissPreview")?.addEventListener("click", () => {
      localState.exceptionPreview = null;
      render();
    });
    document.getElementById("btnApplyException")?.addEventListener("click", handleApplyException);

    // Section 2 events
    el.querySelectorAll("[data-triage-exam]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const examId = parseInt(btn.getAttribute("data-triage-exam"), 10);
        const action = btn.getAttribute("data-triage-action");
        handleTriageExam(examId, action);
      });
    });
    el.querySelectorAll("[data-resolve-deficit]").forEach((btn) => {
      btn.addEventListener("click", () => {
        handleResolveDeficit(btn.getAttribute("data-resolve-deficit"));
      });
    });

    // Section 4 events
    document.getElementById("btnToggleAddAnchor")?.addEventListener("click", () => {
      localState.addAnchorOpen = !localState.addAnchorOpen;
      render();
    });
    document.getElementById("btnCancelAddAnchor")?.addEventListener("click", () => {
      localState.addAnchorOpen = false;
      render();
    });
    document.getElementById("logsAddAnchorForm")?.addEventListener("submit", handleAddAnchor);
    document.getElementById("btnResetAnchors")?.addEventListener("click", handleResetAnchors);
    el.querySelectorAll("[data-del-anchor]").forEach((btn) => {
      btn.addEventListener("click", () => handleDeleteAnchor(btn.getAttribute("data-del-anchor")));
    });

    document.getElementById("btnLogsVulcanSync")?.addEventListener("click", handleSyncVulcan);
    document.getElementById("btnLogsToggleVulcanConnect")?.addEventListener("click", () => {
      localState.vulcanConnectOpen = !localState.vulcanConnectOpen;
      render();
    });
    document.getElementById("logsVulcanConnectForm")?.addEventListener("submit", handleConnectVulcan);
  }

  global.HarnessLogsView = { load, render };
})(typeof window !== "undefined" ? window : globalThis);
