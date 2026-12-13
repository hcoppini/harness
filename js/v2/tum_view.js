/**
 * View 4: TUM 2028 Reality Scoreboard (`js/v2/tum_view.js`)
 * Bavarian Formula Scoreboard, Core Pillars (Subject GPAs, Matura R, German A2->B2),
 * and Honest Weekly Reality (logged study minutes + catch-up debt open/resolved).
 */
(function (global) {
  "use strict";

  const API = () => global.HarnessAPIv2;
  const App = () => global.HarnessApp;

  function container() {
    return document.getElementById("view-tum");
  }

  async function load() {
    const el = container();
    if (!el) return;
    if (!App().state.tumData) {
      el.innerHTML = `<div class="card muted-text">Loading TUM 2028 reality scoreboard...</div>`;
    }
    try {
      const refDate = App().localIsoDate();
      const [tumRes, catchupRes] = await Promise.all([
        API().getTumScoreboard(refDate),
        API().getCatchup(),
      ]);
      App().state.tumData = tumRes;
      App().state.catchupData = catchupRes;
      render();
    } catch (err) {
      el.innerHTML = `
        <div class="alert-banner danger">
          <div>
            <strong>Failed to load TUM Scoreboard</strong>
            <p class="muted-text">${App().escapeHtml(err.message || "API error")}</p>
          </div>
          <button type="button" class="btn-ghost-sm" id="btnRetryTum">Retry</button>
        </div>`;
      document.getElementById("btnRetryTum")?.addEventListener("click", load);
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
        subject: form.querySelector("#tumGradeSubject").value.trim(),
        semester: parseInt(form.querySelector("#tumGradeSemester").value, 10) || 1,
        raw_input: form.querySelector("#tumGradeRaw").value.trim(),
        weight: parseFloat(form.querySelector("#tumGradeWeight").value) || 1.0,
        category: form.querySelector("#tumGradeCategory").value.trim() || "Grade",
        description: form.querySelector("#tumGradeDesc").value.trim(),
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
      App().showToast("Logged grade & recalculated Bavarian score");
      form.reset();
      render();
    } catch (_) {}
  }

  function render() {
    const el = container();
    const t = App().state.tumData;
    if (!el || !t) return;

    const { escapeHtml } = App();
    const bav = t.bavarian_assessment || {};
    const stage1 = Number(t.stage1_points ?? bav.total_tum_points ?? 0);
    const bavGrade = Number(t.bavarian_score ?? bav.german_gpa ?? 4.0);
    const statusLevel = bav.status_level || "rejection";
    const badgeClass =
      statusLevel === "safe" ? "badge-emerald" : statusLevel === "interview" ? "badge-amber" : "badge-red";
    const fillClass = statusLevel === "safe" ? "emerald" : statusLevel === "interview" ? "amber" : "red";

    const subjectEntries = Object.entries(t.subject_gpas || {}).sort((a, b) => a[1] - b[1]);
    const subjectRows = subjectEntries.length
      ? subjectEntries
          .map(([subj, avg]) => {
            const val = Number(avg);
            const vulnerable = val < 3.5;
            const cls = val < 3.0 ? "badge-red" : vulnerable ? "badge-amber" : "badge-emerald";
            return `
              <div class="row-between" style="padding: 7px 0; border-bottom: 1px solid var(--border);">
                <div class="row-gap">
                  <span>${escapeHtml(subj)}</span>
                  ${vulnerable ? `<span class="badge badge-amber">Vulnerable</span>` : ""}
                </div>
                <span class="badge ${cls} mono">${val.toFixed(2)}</span>
              </div>`;
          })
          .join("")
      : `<p class="muted-text">No grade entries recorded yet.</p>`;

    const maturaRows = (t.matura || [])
      .map((m) => {
        const cur = Number(m.current_mock_percentage || 0);
        const tgt = Number(m.target_percentage || 90);
        const pctWidth = tgt > 0 ? Math.min(100, Math.round((cur / tgt) * 100)) : 0;
        return `
          <div class="card stack-xs" style="padding: 12px;">
            <div class="row-between">
              <strong style="font-size: 13.5px;">${escapeHtml(m.subject)}</strong>
              <span class="mono" style="font-size: 12px;">Target: ${tgt}%</span>
            </div>
            <div class="progress-track">
              <div class="progress-fill ${cur >= tgt ? "emerald" : "indigo"}" style="width: ${pctWidth}%;"></div>
            </div>
            <div class="row-between">
              <span class="muted-text" style="font-size: 11.5px;">${escapeHtml(m.notes || "")}</span>
              <div class="row-gap">
                <input type="number" min="0" max="100" step="1" class="input mono" id="maturaInput_${m.id}" value="${cur}" style="width: 74px; padding: 4px 7px;">
                <button type="button" class="btn-ghost-sm" data-save-matura="${m.id}">Save %</button>
              </div>
            </div>
          </div>`;
      })
      .join("");

    const langRows = (t.language || [])
      .map((l) => {
        const st = l.status || "pending";
        const stBadge = st === "completed" ? "badge-emerald" : st === "in_progress" ? "badge-indigo" : "";
        return `
          <div class="row-between" style="padding: 8px 0; border-bottom: 1px solid var(--border);">
            <div class="stack-xs" style="flex: 1;">
              <div class="row-gap">
                <strong class="mono">${escapeHtml(l.level)}</strong>
                <span class="badge ${stBadge}">${escapeHtml(st.replace("_", " "))}</span>
                <span class="muted-text mono" style="font-size: 11px;">Target ${escapeHtml(l.target_date || "")}</span>
              </div>
              <div class="muted-text" style="font-size: 12px;">${escapeHtml(l.milestone_description || "")}</div>
            </div>
            <select class="select" data-lang-level="${escapeHtml(l.level)}" style="width: 132px;">
              <option value="pending" ${st === "pending" ? "selected" : ""}>pending</option>
              <option value="in_progress" ${st === "in_progress" ? "selected" : ""}>in_progress</option>
              <option value="completed" ${st === "completed" ? "selected" : ""}>completed</option>
            </select>
          </div>`;
      })
      .join("");

    const deficits = (App().state.catchupData && App().state.catchupData.deficits) || [];
    const openCount = deficits.length
      ? deficits.filter((d) => d.status === "open" || d.status === "active").length
      : Number(t.open_catchup_debt_count || 0);
    const resolvedCount = deficits.filter((d) => d.status === "resolved").length;

    const byCatEntries = Object.entries(t.study_hours_by_category || {});
    const catChips = byCatEntries.length
      ? byCatEntries
          .map(([cat, hrs]) => `<span class="badge mono">${escapeHtml(cat)}: ${hrs}h</span>`)
          .join("")
      : `<span class="muted-text">No study sessions logged this week yet.</span>`;

    el.innerHTML = `
      <div class="page-header">
        <div class="page-title-group">
          <h1 class="page-title">TUM 2028 Reality Scoreboard</h1>
          <p class="page-subtitle">${escapeHtml(t.target_program || "TUM Campus Heilbronn — Management & Data Science (B.Sc.)")}</p>
        </div>
        <span class="badge ${badgeClass}">${escapeHtml(bav.verdict || "Evaluating")}</span>
      </div>

      <div class="tum-score-hero">
        <div class="card-elevated stack-sm">
          <span class="section-label">TUM Stage 1 Aptitude Score</span>
          <div class="row-between">
            <div class="big-metric">${stage1.toFixed(1)} <span style="font-size: 15px; color: var(--text-muted);">/ 100 pts</span></div>
            <div class="stack-xs" style="text-align: right;">
              <span class="mono" style="font-size: 13px;">Direct Admission: <strong>88 pts</strong> (${Number(bav.points_to_direct ?? 0).toFixed(1)} gap)</span>
              <span class="mono" style="font-size: 12px; color: var(--text-secondary);">Interview Cutoff: <strong>67 pts</strong> (${Number(bav.points_to_interview ?? 0).toFixed(1)} gap)</span>
            </div>
          </div>
          <div class="threshold-track">
            <div class="progress-fill ${fillClass}" style="width: ${Math.min(100, Math.max(0, stage1))}%;"></div>
            <div class="threshold-marker interview" style="left: 67%;" title="Interview Threshold: 67 pts"></div>
            <div class="threshold-marker direct" style="left: 88%;" title="Direct Admission: 88 pts"></div>
          </div>
          <p class="muted-text">${escapeHtml(bav.distance_summary || "")}</p>
        </div>

        <div class="card stack-sm">
          <span class="section-label">Bavarian Formula Conversion</span>
          <div class="row-between">
            <div>
              <div class="big-metric">${bavGrade.toFixed(2)}</div>
              <div class="muted-text">German Grade (target &le; ${bav.target_german_gpa || 1.36})</div>
            </div>
            <div style="text-align: right;">
              <div class="mono" style="font-size: 20px; font-weight: 700;">${Number(t.overall_gpa || 0).toFixed(2)}</div>
              <div class="muted-text">Polish GPA (${t.grade_entries_count || 0} grades)</div>
            </div>
          </div>
          <div class="row-gap">
            <span class="badge mono">Math (2x): ${Number(bav.math_pl || 0).toFixed(2)}</span>
            <span class="badge mono">CS (2x): ${Number(bav.cs_pl || 0).toFixed(2)}</span>
            <span class="badge mono">Eng (1x): ${Number(bav.lang_pl || 0).toFixed(2)}</span>
          </div>
          <div class="muted-text" style="font-size: 12.5px;">Next lever: <strong>${escapeHtml(bav.primary_action || "")}</strong></div>
        </div>
      </div>

      <div class="card stack-sm">
        <div class="row-between">
          <div>
            <span class="section-label">Honest Weekly Reality (${escapeHtml(t.week_start || "")} &rarr; ${escapeHtml(t.week_end || "")})</span>
            <div class="row-gap" style="margin-top: 6px;">
              <span class="badge badge-indigo mono">${t.weekly_study_minutes || 0}m logged (${t.weekly_study_hours || 0}h)</span>
              <span class="badge mono">Catch-Up Debt: ${openCount} open / ${resolvedCount} resolved</span>
              <span class="badge mono">JetBrains: ${t.jetbrains_topics_behind ?? 0} topics behind</span>
            </div>
          </div>
        </div>
        <div class="row-gap">${catChips}</div>
      </div>

      <div class="grid-2">
        <div class="card stack-sm">
          <div class="row-between">
            <span class="section-label">Pillar 1 · Subject GPA Breakdown</span>
            <span class="badge ${t.grades_under_four > 0 ? "badge-amber" : "badge-emerald"}">${t.grades_under_four || 0} below 4.0</span>
          </div>
          <div>${subjectRows}</div>
          <form id="tumAddGradeForm" class="stack-xs" style="padding-top: 10px; border-top: 1px solid var(--border);">
            <span class="section-label">+ Log New Grade</span>
            <div class="grid-3">
              <input type="text" id="tumGradeSubject" class="input" placeholder="Subject" required>
              <input type="text" id="tumGradeRaw" class="input mono" placeholder="Grade (e.g. 5, 4+, 3-)" required>
              <input type="number" id="tumGradeWeight" class="input mono" step="0.5" min="0.5" value="2" placeholder="Weight">
            </div>
            <div class="grid-3">
              <select id="tumGradeSemester" class="select">
                <option value="1">Sem 1</option>
                <option value="2">Sem 2</option>
                <option value="3">Sem 3</option>
                <option value="4">Sem 4</option>
              </select>
              <input type="text" id="tumGradeCategory" class="input" placeholder="Sprawdzian / Kartkówka" value="Sprawdzian">
              <input type="text" id="tumGradeDesc" class="input" placeholder="Topic (optional)">
            </div>
            <div class="row-end">
              <button type="submit" class="btn-primary-sm">Log Grade</button>
            </div>
          </form>
        </div>

        <div class="stack-md">
          <div class="card stack-sm">
            <span class="section-label">Pillar 2 · Matura Rozszerzona Targets</span>
            <div class="stack-xs">${maturaRows}</div>
          </div>

          <div class="card stack-sm">
            <div class="row-between">
              <span class="section-label">Pillar 3 · German A2 &rarr; B2 Ladder</span>
              <span class="badge badge-indigo mono">Current: ${escapeHtml((t.german_readiness && t.german_readiness.current_level) || "A2")}</span>
            </div>
            <div>${langRows}</div>
          </div>
        </div>
      </div>
    `;

    document.getElementById("tumAddGradeForm")?.addEventListener("submit", handleAddGrade);
    el.querySelectorAll("[data-save-matura]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = parseInt(btn.getAttribute("data-save-matura"), 10);
        const val = document.getElementById(`maturaInput_${id}`)?.value;
        handleSaveMatura(id, val);
      });
    });
    el.querySelectorAll("[data-lang-level]").forEach((sel) => {
      sel.addEventListener("change", () =>
        handleLanguageStatus(sel.getAttribute("data-lang-level"), sel.value)
      );
    });
  }

  global.HarnessTumView = { load, render };
})(typeof window !== "undefined" ? window : globalThis);
