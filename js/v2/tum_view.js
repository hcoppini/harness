/**
 * View 4: Long Run — Roadmap, Trajectory & Milestones (`js/v2/tum_view.js`)
 * Renders into #view-longrun.
 * Fetches /api/v2/tum and /api/metro in parallel.
 */
(function (global) {
  "use strict";

  const API = () => global.HarnessAPIv2;
  const App = () => global.HarnessApp;

  let expandedStationId = null;
  let logGradeOpen = false;

  function container() {
    return document.getElementById("view-longrun");
  }

  async function load() {
    const el = container();
    if (!el) return;
    if (!App().state.tumData || !App().state.metroData) {
      el.innerHTML = `<div class="empty-line">Loading Long Run roadmap and trajectory...</div>`;
    }
    try {
      const refDate = App().localIsoDate();
      const [tumRes, metroRes] = await Promise.all([
        API().getTumScoreboard(refDate),
        API().getMetro(),
      ]);
      App().state.tumData = tumRes;
      App().state.metroData = metroRes;
      if (expandedStationId === null && metroRes && Array.isArray(metroRes.stations)) {
        const activeSt = metroRes.stations.find((s) => findStationStatus(s) === "active");
        if (activeSt) expandedStationId = activeSt.id;
      }
      render();
    } catch (err) {
      el.innerHTML = `
        <div class="inline-notice">
          <div>
            <strong>Failed to load Long Run</strong>
            <p class="muted-text">${App().escapeHtml(err.message || "API error")}</p>
          </div>
          <button type="button" class="btn-elevated" id="btnRetryLongRun">Retry</button>
        </div>`;
      document.getElementById("btnRetryLongRun")?.addEventListener("click", load);
    }
  }

  async function handleSaveMatura(maturaId, pctVal) {
    const pct = Math.max(0, Math.min(100, parseFloat(pctVal)));
    if (Number.isNaN(pct)) {
      App().showToast("Enter a valid percentage (0-100)");
      return;
    }
    try {
      const updated = await API().updateTum({
        date: App().localIsoDate(),
        matura_id: maturaId,
        current_mock_percentage: pct,
      });
      App().state.tumData = updated;
      App().showToast(`Updated mock score to ${pct}%`);
      render();
    } catch (_) {}
  }

  async function handleLanguageStatus(level, status) {
    try {
      const updated = await API().updateTum({
        date: App().localIsoDate(),
        language_level: level,
        status,
      });
      App().state.tumData = updated;
      App().showToast(`German ${level}: ${status.replace("_", " ")}`);
      render();
    } catch (_) {}
  }

  async function handleAddGrade(e) {
    e.preventDefault();
    const form = e.currentTarget;
    const payload = {
      date: App().localIsoDate(),
      grade_entry: {
        subject: form.querySelector("#lrGradeSubject").value.trim(),
        semester: parseInt(form.querySelector("#lrGradeSemester").value, 10) || 1,
        raw_input: form.querySelector("#lrGradeRaw").value.trim(),
        weight: parseFloat(form.querySelector("#lrGradeWeight").value) || 1.0,
        category: form.querySelector("#lrGradeCategory").value.trim() || "Sprawdzian",
        description: form.querySelector("#lrGradeDesc").value.trim(),
        date: App().localIsoDate(),
      },
    };
    if (!payload.grade_entry.subject || !payload.grade_entry.raw_input) {
      App().showToast("Subject and grade are required");
      return;
    }
    try {
      const updated = await API().updateTum(payload);
      App().state.tumData = updated;
      logGradeOpen = false;
      App().showToast("Logged grade & updated trajectory");
      render();
    } catch (_) {}
  }

  async function handleToggleDeliverable(stationId, key) {
    try {
      await API().toggleMetroDeliverable(stationId, key);
      App().state.metroData = await API().getMetro();
      render();
    } catch (_) {}
  }

  async function handleToggleSidequest(stationId, sqId) {
    try {
      await API().toggleMetroSidequest(stationId, sqId);
      App().state.metroData = await API().getMetro();
      render();
    } catch (_) {}
  }

  async function handleAdvanceStation(stationId) {
    try {
      const res = await API().advanceMetroStation(stationId, true);
      App().state.metroData = await API().getMetro();
      const nextActive = (App().state.metroData.stations || []).find((s) => findStationStatus(s) === "active");
      if (nextActive) expandedStationId = nextActive.id;
      App().showToast(res && res.next_station ? `Advanced to ${res.next_station}` : "Advanced to next milestone");
      render();
    } catch (_) {}
  }

  async function handleSetStationActive(stationId) {
    try {
      const stations = (App().state.metroData && App().state.metroData.stations) || [];
      const currentActive = stations.find((s) => findStationStatus(s) === "active" && s.id !== stationId);
      if (currentActive) {
        const curIdx = stations.findIndex((s) => s.id === currentActive.id);
        const tgtIdx = stations.findIndex((s) => s.id === stationId);
        await API().setMetroStationStatus(currentActive.id, tgtIdx > curIdx ? "completed" : "upcoming");
      }
      await API().setMetroStationStatus(stationId, "active");
      App().state.metroData = await API().getMetro();
      expandedStationId = stationId;
      App().showToast("Active milestone updated");
      render();
    } catch (_) {}
  }

  function findStationStatus(station) {
    const st = String(station.status || "").toLowerCase();
    if (st === "completed") return "completed";
    if (st === "active" || st === "in_progress") return "active";
    return "upcoming";
  }

  function tumWeightLabel(subjectName) {
    const s = String(subjectName || "").toLowerCase();
    if (s.includes("matematyka")) return "2x TUM";
    if (s.includes("informatyka")) return "2x TUM";
    if (s.includes("angielski")) return "1x TUM";
    return "GPA";
  }

  function formatStandingLabel(bav) {
    const pts = Number(bav.total_tum_points ?? 0);
    if (pts >= 88) return "Direct Admission Range (88+)";
    if (pts >= 67) return "Aptitude Interview Range (67–87)";
    return "Building Toward 67pt Interview Cutoff";
  }

  function computeSingleLever(t, bav) {
    if (bav.primary_action) return bav.primary_action;
    const gpas = Object.entries(t.subject_gpas || {});
    if (gpas.length) {
      const lowest = gpas.slice().sort((a, b) => Number(a[1]) - Number(b[1]))[0];
      return `Raise ${lowest[0]} (currently ${Number(lowest[1]).toFixed(2)})`;
    }
    return "Prioritize Math Rozszerzona (2x) and CS (2x) coursework.";
  }

  function render() {
    const el = container();
    const t = App().state.tumData;
    const metro = App().state.metroData;
    if (!el || !t) return;

    const { escapeHtml } = App();
    const bav = t.bavarian_assessment || {};
    const stage1 = Number(t.stage1_points ?? bav.total_tum_points ?? 0);
    const bavGrade = Number(t.bavarian_score ?? bav.german_gpa ?? 4.0);
    const overallGpa = Number(t.overall_gpa || 0);
    const standingLine = formatStandingLabel(bav);
    const singleLever = computeSingleLever(t, bav);

    // 1. Visual Milestone Roadmap
    const stations = (metro && metro.stations) || [];
    const completedCount = stations.filter((s) => findStationStatus(s) === "completed").length;

    let lastPhase = "";
    const roadmapHtml = stations.length
      ? stations
          .map((st) => {
            const stStatus = findStationStatus(st);
            const nodeCls =
              stStatus === "completed"
                ? "is-completed"
                : stStatus === "active"
                  ? "is-active"
                  : "";
            const isExpanded = expandedStationId === st.id;
            const deliverables = st.deliverables || {};
            const delivKeys = Object.keys(deliverables);
            const completedKeys = new Set(st.completed_deliverables || []);
            const completedSqs = new Set(st.completed_sidequests || []);
            const sidequests = Array.isArray(st.sidequests) ? st.sidequests : [];
            const counts = st.deliverable_counts || {};
            const doneDelivCount = delivKeys.filter((k) => completedKeys.has(k)).length;
            const delivPct = delivKeys.length ? Math.round((doneDelivCount / delivKeys.length) * 100) : 0;

            const showPhase = st.phase && st.phase !== lastPhase;
            if (st.phase) lastPhase = st.phase;

            const statusText =
              stStatus === "completed"
                ? "Completed"
                : stStatus === "active"
                  ? "Active"
                  : "Upcoming";

            const delivSummary = delivKeys.length
              ? `${doneDelivCount}/${delivKeys.length}`
              : "";

            const expandedHtml = isExpanded
              ? `
                <div class="roadmap-deliverables">
                  ${st.objective ? `<div class="muted-text">${escapeHtml(st.objective)}</div>` : ""}
                  ${
                    delivKeys.length
                      ? `
                        <div class="roadmap-progress-wrap">
                          <div class="hairline-track">
                            <div class="hairline-fill" style="width: ${delivPct}%;"></div>
                          </div>
                          <span class="mono muted-num">${doneDelivCount}/${delivKeys.length} · ${delivPct}%</span>
                        </div>
                        <div class="roadmap-checklist">
                          ${delivKeys
                            .map((k) => {
                              const isDone = completedKeys.has(k);
                              const c = counts[k];
                              const progressNote = c && !isDone
                                ? `${c.count}/${c.total} ${c.unit || ""}`.trim()
                                : isDone
                                  ? "Done"
                                  : "";
                              return `
                                <div class="roadmap-check-row ${isDone ? "is-done-row" : ""}">
                                  <button type="button" role="checkbox" aria-checked="${isDone ? "true" : "false"}" class="check-box ${isDone ? "is-checked" : ""}" data-toggle-deliv-station="${escapeHtml(st.id)}" data-toggle-deliv-key="${escapeHtml(k)}" title="Toggle ${escapeHtml(k)}">${isDone ? "&#10003;" : ""}</button>
                                  <div class="row-copy">
                                    <div class="row-title ${isDone ? "is-done-title" : ""}" style="font-size: 13.5px;">${escapeHtml(k)}</div>
                                    <div class="row-meta">${escapeHtml(deliverables[k])}</div>
                                  </div>
                                  ${progressNote ? `<span class="mono muted-num" style="${isDone ? "color: var(--mint-bright);" : ""}">${escapeHtml(progressNote)}</span>` : ""}
                                </div>`;
                            })
                            .join("")}
                        </div>`
                      : `<div class="muted-text">No deliverables listed.</div>`
                  }
                  ${
                    sidequests.length
                      ? `
                        <div class="roadmap-sidequests">
                          <div class="section-label" style="margin-bottom: 4px;">Optional Sidequests</div>
                          ${sidequests
                            .map((sq) => {
                              const sqDone = completedSqs.has(sq.id);
                              return `
                                <div class="roadmap-check-row ${sqDone ? "is-done-row" : ""}">
                                  <button type="button" role="checkbox" aria-checked="${sqDone ? "true" : "false"}" class="check-box ${sqDone ? "is-checked" : ""}" data-toggle-sq-station="${escapeHtml(st.id)}" data-toggle-sq-id="${escapeHtml(sq.id)}" title="Toggle ${escapeHtml(sq.title)}">${sqDone ? "&#10003;" : ""}</button>
                                  <div class="row-copy">
                                    <div class="row-title ${sqDone ? "is-done-title" : ""}" style="font-size: 13px;">${escapeHtml(sq.title)}</div>
                                    <div class="row-meta">${escapeHtml(sq.detail || "")}</div>
                                  </div>
                                </div>`;
                            })
                            .join("")}
                        </div>`
                      : ""
                  }
                  <div class="roadmap-station-actions">
                    ${
                      stStatus === "active"
                        ? `<button type="button" class="btn-elevated-mint btn-elevated-sm" data-advance-station="${escapeHtml(st.id)}">Complete &amp; Advance &rarr;</button>`
                        : `<button type="button" class="btn-elevated btn-elevated-sm" data-activate-station="${escapeHtml(st.id)}">Set Active Milestone</button>`
                    }
                    ${
                      st.next_action
                        ? `<span class="quiet-footnote" style="margin: 0;">${escapeHtml(st.next_action)}</span>`
                        : ""
                    }
                  </div>
                </div>`
              : "";

            return `
              <div class="roadmap-node ${nodeCls}">
                ${showPhase ? `<div class="section-label roadmap-station-phase" style="margin-bottom: 4px;">${escapeHtml(st.phase)}</div>` : ""}
                <button type="button" class="roadmap-station-btn" data-station-id="${escapeHtml(st.id)}" aria-expanded="${isExpanded}">
                  <div class="roadmap-station-left">
                    <span class="mono muted-num roadmap-station-date">${escapeHtml(st.month_label || st.date || "")}</span>
                    <span class="roadmap-station-title">${escapeHtml(st.name || st.id)}</span>
                  </div>
                  <span class="mono muted-num roadmap-station-meta" style="${stStatus === "completed" ? "color: var(--mint-bright);" : stStatus === "active" ? "color: var(--text-primary);" : ""}">
                    ${escapeHtml([delivSummary, statusText].filter(Boolean).join(" · "))} ${isExpanded ? "▾" : "›"}
                  </span>
                </button>
                ${expandedHtml}
              </div>`;
          })
          .join("")
      : `<div class="empty-line">No roadmap milestones loaded.</div>`;

    // 2. Trajectory & High-Leverage Lever
    const stagePct = Math.min(100, Math.max(0, stage1));
    const langList = t.language || [];
    const currentGerman = (t.german_readiness && t.german_readiness.current_level) || "A2";

    const germanLadderHtml = langList
      .map((l) => {
        const st = l.status || "pending";
        return `
          <div class="hairline-row">
            <div class="row-copy">
              <div class="row-title mono">German ${escapeHtml(l.level)} <span class="muted-num" style="margin-left: 8px;">Target ${escapeHtml(l.target_date || "")}</span></div>
              <div class="row-meta">${escapeHtml(l.milestone_description || "")}</div>
            </div>
            <select class="select" data-lang-level="${escapeHtml(l.level)}" style="width: 136px;">
              <option value="pending" ${st === "pending" ? "selected" : ""}>pending</option>
              <option value="in_progress" ${st === "in_progress" ? "selected" : ""}>in_progress</option>
              <option value="completed" ${st === "completed" ? "selected" : ""}>completed</option>
            </select>
          </div>`;
      })
      .join("");

    // 3. Subject Ledger (Subjects + Matura targets)
    const subjectEntries = Object.entries(t.subject_gpas || {}).sort((a, b) => a[1] - b[1]);
    const subjectTargetMap = {};
    Object.values(t.semesters || {}).forEach((semRows) => {
      (semRows || []).forEach((row) => {
        if (row.subject && row.target_grade && !subjectTargetMap[row.subject]) {
          subjectTargetMap[row.subject] = Number(row.target_grade);
        }
      });
    });

    const subjectRowsHtml = subjectEntries.length
      ? subjectEntries
          .map(([subj, avg]) => {
            const val = Number(avg);
            const target = subjectTargetMap[subj];
            const gapStr =
              target !== undefined
                ? val >= target
                  ? "On target"
                  : `${(target - val).toFixed(2)} gap`
                : "—";
            return `
              <tr>
                <td><strong>${escapeHtml(subj)}</strong></td>
                <td class="mono muted-num">${escapeHtml(tumWeightLabel(subj))}</td>
                <td class="mono" style="${val >= 4.5 ? "color: var(--mint-bright);" : "color: var(--text-primary);"}">${val.toFixed(2)}</td>
                <td class="mono muted-num">${target !== undefined ? target.toFixed(1) : "—"}</td>
                <td class="mono muted-num">${escapeHtml(gapStr)}</td>
              </tr>`;
          })
          .join("")
      : `<tr><td colspan="5" class="muted-text">No grades recorded yet.</td></tr>`;

    const maturaRowsHtml = (t.matura || [])
      .map((m) => {
        const cur = Number(m.current_mock_percentage || 0);
        const tgt = Number(m.target_percentage || 90);
        const pctWidth = tgt > 0 ? Math.min(100, Math.round((cur / tgt) * 100)) : 0;
        return `
          <tr>
            <td>
              <div class="row-title">${escapeHtml(m.subject)}</div>
              ${m.notes ? `<div class="row-meta">${escapeHtml(m.notes)}</div>` : ""}
            </td>
            <td style="min-width: 110px;">
              <div class="hairline-track">
                <div class="hairline-fill" style="width: ${pctWidth}%;"></div>
              </div>
            </td>
            <td class="mono muted-num">${tgt}%</td>
            <td>
              <div class="row-end">
                <input type="number" min="0" max="100" step="1" class="input mono input-compact" id="lrMaturaInput_${m.id}" value="${cur}">
                <button type="button" class="btn-elevated btn-elevated-sm" data-save-matura="${m.id}">Save %</button>
              </div>
            </td>
          </tr>`;
      })
      .join("");

    const logGradeFormHtml = logGradeOpen
      ? `
        <form id="lrAddGradeForm" class="inline-form-strip">
          <div class="grid-3">
            <input type="text" id="lrGradeSubject" class="input" placeholder="Subject (e.g. Matematyka)" required>
            <input type="text" id="lrGradeRaw" class="input mono" placeholder="Grade (e.g. 5, 4+, 3-)" required>
            <input type="number" id="lrGradeWeight" class="input mono" step="0.5" min="0.5" value="2" placeholder="Weight">
          </div>
          <div class="grid-3">
            <select id="lrGradeSemester" class="select">
              <option value="1">Semester 1</option>
              <option value="2">Semester 2</option>
              <option value="3">Semester 3</option>
              <option value="4">Semester 4</option>
            </select>
            <input type="text" id="lrGradeCategory" class="input" placeholder="Category" value="Sprawdzian">
            <input type="text" id="lrGradeDesc" class="input" placeholder="Topic (optional)">
          </div>
          <div class="row-end">
            <button type="button" class="btn-elevated btn-elevated-sm" id="btnCancelLogGrade">Cancel</button>
            <button type="submit" class="btn-elevated-primary btn-elevated-sm">Save Grade</button>
          </div>
        </form>`
      : "";

    el.innerHTML = `
      <header class="page-header">
        <div class="page-title-group">
          <h1 class="page-title">Long Run</h1>
          <p class="page-subtitle">${escapeHtml(t.target_program || "TUM Campus Heilbronn — Management & Data Science (2028)")}</p>
        </div>
        <span class="mono muted-num">${escapeHtml(standingLine)}</span>
      </header>

      <section class="open-section" aria-label="Trajectory and High-Leverage Lever">
        <div class="section-head">
          <span class="section-label">Trajectory &amp; Standing</span>
          <span class="mono muted-num">German ${escapeHtml(currentGerman)} &rarr; B2</span>
        </div>

        <div class="trajectory-metrics">
          <div class="trajectory-metric">
            <span class="section-label">Polish GPA</span>
            <div class="metric-value mono">${overallGpa.toFixed(2)}</div>
            <span class="row-meta mono">${Number(t.grade_entries_count || 0)} grade entries</span>
          </div>
          <div class="trajectory-metric">
            <span class="section-label">German GPA (Bavarian)</span>
            <div class="metric-value mono">${bavGrade.toFixed(2)}</div>
            <span class="row-meta mono">Target &le; ${escapeHtml(String(bav.target_german_gpa || 1.36))}</span>
          </div>
          <div class="trajectory-metric">
            <span class="section-label">TUM Aptitude</span>
            <div class="metric-value mono">${stage1.toFixed(1)} <span class="muted-num">/ 100</span></div>
            <div class="hairline-track" style="margin-top: 6px;">
              <div class="hairline-fill" style="width: ${stagePct}%;"></div>
            </div>
            <span class="row-meta mono">Interview 67 &middot; Direct 88</span>
          </div>
        </div>

        <div class="lever-strip">
          <span class="section-label" style="color: var(--mint-bright);">Highest-Leverage Lever</span>
          <div class="row-title">${escapeHtml(singleLever)}</div>
          <div class="row-meta mono">Math (2x): ${Number(bav.math_pl || 0).toFixed(2)} &middot; CS (2x): ${Number(bav.cs_pl || 0).toFixed(2)} &middot; English (1x): ${Number(bav.lang_pl || 0).toFixed(2)}</div>
        </div>
      </section>

      <section class="open-section hairline-top" aria-label="Visual Milestone Roadmap">
        <div class="section-head">
          <span class="section-label">Milestone Roadmap &middot; Day 1: Dec 13, 2026</span>
          <span class="mono muted-num">${completedCount} / ${stations.length} completed</span>
        </div>
        <div class="roadmap-timeline">${roadmapHtml}</div>
      </section>

      <section class="open-section hairline-top" aria-label="Subject Ledger">
        <div class="section-head">
          <span class="section-label">Subject Ledger</span>
          <button type="button" class="btn-elevated btn-elevated-sm" id="btnToggleLogGrade">${logGradeOpen ? "Close" : "+ Log Grade"}</button>
        </div>
        ${logGradeFormHtml}
        <div class="ledger-table-wrap">
          <table class="ledger-table">
            <thead>
              <tr>
                <th>Subject</th>
                <th>TUM Weight</th>
                <th>Current Avg</th>
                <th>Target</th>
                <th>Standing</th>
              </tr>
            </thead>
            <tbody>${subjectRowsHtml}</tbody>
          </table>
        </div>
      </section>

      <section class="open-section hairline-top" aria-label="Matura Rozszerzona Targets">
        <div class="section-head">
          <span class="section-label">Matura Rozszerzona Targets</span>
          <span class="mono muted-num">Mock % vs Target</span>
        </div>
        <div class="ledger-table-wrap">
          <table class="ledger-table">
            <thead>
              <tr>
                <th>Exam</th>
                <th>Progress</th>
                <th>Target</th>
                <th>Mock %</th>
              </tr>
            </thead>
            <tbody>${maturaRowsHtml}</tbody>
          </table>
        </div>
      </section>

      <section class="open-section hairline-top" aria-label="German A2 to B2 Ladder">
        <div class="section-head">
          <span class="section-label">German A2 &rarr; B2 Ladder</span>
          <span class="mono muted-num">Current: ${escapeHtml(currentGerman)}</span>
        </div>
        <div class="hairline-list">${germanLadderHtml}</div>
      </section>
    `;

    // Toggle station deliverables
    el.querySelectorAll("[data-station-id]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const sid = btn.getAttribute("data-station-id");
        expandedStationId = expandedStationId === sid ? null : sid;
        render();
      });
    });

    // Deliverable & sidequest checkboxes
    el.querySelectorAll("[data-toggle-deliv-station]").forEach((btn) => {
      btn.addEventListener("click", () => {
        handleToggleDeliverable(
          btn.getAttribute("data-toggle-deliv-station"),
          btn.getAttribute("data-toggle-deliv-key")
        );
      });
    });
    el.querySelectorAll("[data-toggle-sq-station]").forEach((btn) => {
      btn.addEventListener("click", () => {
        handleToggleSidequest(
          btn.getAttribute("data-toggle-sq-station"),
          btn.getAttribute("data-toggle-sq-id")
        );
      });
    });

    // Station progression controls
    el.querySelectorAll("[data-advance-station]").forEach((btn) => {
      btn.addEventListener("click", () => {
        handleAdvanceStation(btn.getAttribute("data-advance-station"));
      });
    });
    el.querySelectorAll("[data-activate-station]").forEach((btn) => {
      btn.addEventListener("click", () => {
        handleSetStationActive(btn.getAttribute("data-activate-station"));
      });
    });

    // Log grade form
    document.getElementById("btnToggleLogGrade")?.addEventListener("click", () => {
      logGradeOpen = !logGradeOpen;
      render();
    });
    document.getElementById("btnCancelLogGrade")?.addEventListener("click", () => {
      logGradeOpen = false;
      render();
    });
    document.getElementById("lrAddGradeForm")?.addEventListener("submit", handleAddGrade);

    // Matura score updates
    el.querySelectorAll("[data-save-matura]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = parseInt(btn.getAttribute("data-save-matura"), 10);
        const val = document.getElementById(`lrMaturaInput_${id}`)?.value;
        handleSaveMatura(id, val);
      });
    });

    // German status selector
    el.querySelectorAll("[data-lang-level]").forEach((sel) => {
      sel.addEventListener("change", () => {
        handleLanguageStatus(sel.getAttribute("data-lang-level"), sel.value);
      });
    });
  }

  global.HarnessLongRunView = { load, render };
  global.HarnessTumView = global.HarnessLongRunView;
})(typeof window !== "undefined" ? window : globalThis);
