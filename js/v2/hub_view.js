/**
 * View 1: Hub — Calm 5-Second Cockpit (`js/v2/hub_view.js`)
 * Left ("What to Do"): Single elevated Current Focus with inline live timer + Today's Shortlist (max 3).
 * Right ("What to Check"): Next Anchors & Nearest Exam + 12-Week Dark-Mint Heatmap + Horizon Snapshot.
 */
(function (global) {
  "use strict";

  const API = () => global.HarnessAPIv2;
  const App = () => global.HarnessApp;

  const timerState = {
    blockKey: null,
    totalSeconds: 0,
    remainingSeconds: 0,
    running: false,
    intervalId: null,
  };

  function container() {
    return document.getElementById("view-hub");
  }

  function clearTimerInterval() {
    if (timerState.intervalId !== null) {
      clearInterval(timerState.intervalId);
      timerState.intervalId = null;
    }
  }

  function blockIdentifier(block) {
    if (!block) return "";
    return `${block.category || ""}:${block.title || ""}:${block.minutes || 0}`;
  }

  function syncTimerForBlock(block) {
    const key = blockIdentifier(block);
    if (!key) {
      clearTimerInterval();
      timerState.blockKey = null;
      timerState.totalSeconds = 0;
      timerState.remainingSeconds = 0;
      timerState.running = false;
      return;
    }
    if (timerState.blockKey !== key) {
      clearTimerInterval();
      const secs = Math.max(60, (Number(block.minutes) || 25) * 60);
      timerState.blockKey = key;
      timerState.totalSeconds = secs;
      timerState.remainingSeconds = secs;
      timerState.running = false;
    }
  }

  function updateTimerDom() {
    const disp = document.getElementById("hubFocusTimerDisplay");
    const prog = document.getElementById("hubFocusTimerProgress");
    const btn = document.getElementById("btnHubStartFocus");
    if (disp) {
      disp.textContent = App().formatCountdown(timerState.remainingSeconds);
    }
    if (prog && timerState.totalSeconds > 0) {
      const elapsedPct = Math.min(
        100,
        Math.max(0, ((timerState.totalSeconds - timerState.remainingSeconds) / timerState.totalSeconds) * 100)
      );
      prog.style.width = `${elapsedPct.toFixed(1)}%`;
    }
    if (btn) {
      if (timerState.running) {
        btn.textContent = "Pause";
      } else if (timerState.remainingSeconds < timerState.totalSeconds && timerState.remainingSeconds > 0) {
        btn.textContent = "Resume";
      } else {
        btn.textContent = "Start Focus";
      }
    }
  }

  function toggleFocusTimer(block) {
    if (!block) return;
    syncTimerForBlock(block);
    if (timerState.running) {
      clearTimerInterval();
      timerState.running = false;
      updateTimerDom();
      return;
    }
    if (timerState.remainingSeconds <= 0) {
      timerState.remainingSeconds = timerState.totalSeconds;
    }
    timerState.running = true;
    updateTimerDom();
    clearTimerInterval();
    timerState.intervalId = setInterval(() => {
      if (!timerState.running) return;
      timerState.remainingSeconds = Math.max(0, timerState.remainingSeconds - 1);
      updateTimerDom();
      if (timerState.remainingSeconds === 0) {
        clearTimerInterval();
        timerState.running = false;
        updateTimerDom();
        App().showToast("Focus session complete — click Mark Done to log.");
      }
    }, 1000);
  }

  async function load() {
    const el = container();
    if (!el) return;
    if (!App().state.hubPlan) {
      el.innerHTML = `<div class="empty-line">Loading Hub...</div>`;
    }
    try {
      const todayIso = App().localIsoDate();
      const [todayPlan, heatmapData, metroData] = await Promise.all([
        API().getToday(todayIso),
        API().getHeatmap(84, todayIso),
        API().getMetro({ silent: true }).catch(() => null),
      ]);
      App().state.hubPlan = todayPlan;
      if (App().state.selectedDate === todayIso) {
        App().state.todayPlan = todayPlan;
      }
      App().state.heatmapData = heatmapData;
      if (metroData) App().state.metroData = metroData;
      if (todayPlan.vulcan_status) App().updateVulcanIndicator(todayPlan.vulcan_status);
      render();
    } catch (err) {
      el.innerHTML = `
        <div class="inline-notice">
          <div>
            <strong>Unable to load Hub</strong>
            <p class="muted-text">${App().escapeHtml(err.message || "API error")}</p>
          </div>
          <button type="button" class="btn-elevated" id="btnRetryHub">Retry</button>
        </div>`;
      document.getElementById("btnRetryHub")?.addEventListener("click", load);
    }
  }

  async function markBlockDone(idx) {
    const plan = App().state.hubPlan;
    if (!plan || !plan.blocks || !plan.blocks[idx]) return;
    const block = plan.blocks[idx];

    if (idx === 0) {
      clearTimerInterval();
      timerState.running = false;
      timerState.blockKey = null;
    }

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
      App().showToast(`Completed ${block.minutes}m: ${block.title}`);
      await load();
    } catch (_) {}
  }

  async function undoSession(sessionId) {
    if (!sessionId) return;
    try {
      await API().deleteStudySession(sessionId);
      App().showToast("Restored move to queue");
      await load();
    } catch (_) {}
  }

  function selectNextAnchors(anchors) {
    const sorted = (anchors || [])
      .slice()
      .sort((a, b) => String(a.start_time || "").localeCompare(String(b.start_time || "")));
    if (!sorted.length) return [];
    const now = new Date();
    const nowHhMm = `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}`;
    const upcoming = sorted.filter((a) => String(a.end_time || "") >= nowHhMm);
    return (upcoming.length ? upcoming : sorted).slice(0, 3);
  }

  function selectNearestExam(upcomingExams) {
    const future = (upcomingExams || [])
      .filter((ex) => !ex.completed && Number(ex.days_left ?? -1) >= 0)
      .slice()
      .sort((a, b) => {
        const dlDiff = Number(a.days_left) - Number(b.days_left);
        if (dlDiff !== 0) return dlDiff;
        return Number(b.weight || 0) - Number(a.weight || 0);
      });
    return future[0] || null;
  }

  function formatExamCountdown(daysLeft) {
    const d = Number(daysLeft);
    if (d === 0) return "Today";
    if (d === 1) return "Tomorrow";
    return `In ${d}d`;
  }

  function summarizeHorizon(plan, metro) {
    const quotas = plan.weekly_quotas || [];
    const doneQuotas = quotas.filter(
      (q) => Number(q.target_amount || 0) > 0 && Number(q.completed_amount || 0) >= Number(q.target_amount || 0)
    ).length;
    const weeklyLine = `${doneQuotas} / ${quotas.length} weekly targets`;

    let longRunLine = "Long Run: TUM Heilbronn 2028";
    const stations = (metro && metro.stations) || [];
    if (stations.length) {
      const completed = stations.filter((s) => s.status === "completed").length;
      const active =
        stations.find((s) => s.status === "active") ||
        stations.find((s) => s.status !== "completed") ||
        stations[stations.length - 1];
      const activeLabel = active ? `${active.month_label || ""} ${active.name || ""}`.trim() : "";
      longRunLine = activeLabel
        ? `${activeLabel} (${completed}/${stations.length} milestones)`
        : `${completed}/${stations.length} milestones`;
    }
    return { weeklyLine, longRunLine };
  }

  function render() {
    const el = container();
    const plan = App().state.hubPlan;
    if (!el || !plan) return;

    const { escapeHtml, formatPrettyDate, formatCountdown, DAY_MODES } = App();
    const blocks = plan.blocks || [];
    const shortlist = blocks.slice(0, 3);
    const focusBlock = shortlist[0] || null;
    syncTimerForBlock(focusBlock);

    const modeObj = DAY_MODES.find((m) => m.key === plan.day_mode) || DAY_MODES[0];
    const avail = Number(plan.available_minutes || 0);
    const logged = Number(plan.logged_minutes || 0);

    const elapsedPct =
      focusBlock && timerState.totalSeconds > 0
        ? Math.min(
            100,
            Math.max(0, ((timerState.totalSeconds - timerState.remainingSeconds) / timerState.totalSeconds) * 100)
          )
        : 0;

    const focusBtnLabel = timerState.running
      ? "Pause"
      : timerState.remainingSeconds < timerState.totalSeconds && timerState.remainingSeconds > 0
        ? "Resume"
        : "Start Focus";

    const focusHtml = focusBlock
      ? `
        <div class="focus-block">
          <div class="focus-block-head">
            <span class="section-label">Current Focus</span>
            <span class="mono muted-num">${escapeHtml(focusBlock.subject || "Execution")} &middot; ${Number(focusBlock.minutes || 0)}m</span>
          </div>
          <h2 class="focus-title">${escapeHtml(focusBlock.title)}</h2>
          ${focusBlock.reason ? `<p class="focus-reason">${escapeHtml(focusBlock.reason)}</p>` : ""}
          <div class="focus-timer-row">
            <div class="focus-timer-readout mono" id="hubFocusTimerDisplay">${formatCountdown(timerState.remainingSeconds)}</div>
            <div class="focus-actions">
              <button type="button" class="btn-elevated-primary" id="btnHubStartFocus">${focusBtnLabel}</button>
              <button type="button" class="btn-elevated-mint" id="btnHubMarkDone">Mark Done</button>
            </div>
          </div>
          <div class="hairline-track">
            <div class="hairline-fill" id="hubFocusTimerProgress" style="width: ${elapsedPct.toFixed(1)}%;"></div>
          </div>
        </div>`
      : `
        <div class="focus-block">
          <div class="focus-block-head">
            <span class="section-label">Current Focus</span>
            <span class="mono muted-num">${avail}m capacity</span>
          </div>
          <h2 class="focus-title">${avail <= 0 ? "Recovery day active" : "Today's queue is clear"}</h2>
          <p class="focus-reason">${
            avail <= 0
              ? "Zero study load scheduled today. Rest and reset for tomorrow."
              : "All planned moves are logged. Open Micro or Macro to adjust capacity."
          }</p>
          <div class="focus-actions" style="margin-top: 14px;">
            <button type="button" class="btn-elevated" data-hub-jump="today">Open Micro &middot; Today</button>
          </div>
        </div>`;

    const completedSessions = plan.logged_sessions || [];
    const activeRowsHtml = shortlist
      .map((b, idx) => {
        const meta = [b.subject, `${Number(b.minutes || 0)}m`, idx === 0 ? "Active focus" : "Queued"]
          .filter(Boolean)
          .join(" · ");
        return `
          <div class="hairline-row ${idx === 0 ? "is-focus-row" : ""}">
            <span class="row-index mono">0${idx + 1}</span>
            <div class="row-copy">
              <div class="row-title">${escapeHtml(b.title)}</div>
              <div class="row-meta">${escapeHtml(meta)}</div>
            </div>
            <button type="button" class="btn-elevated btn-elevated-sm" data-hub-done="${idx}">Done</button>
          </div>`;
      })
      .join("");

    const completedRowsHtml = completedSessions
      .map((s) => {
        const meta = [s.subject, `${Number(s.minutes || 0)}m`, "Completed"].filter(Boolean).join(" · ");
        return `
          <div class="hairline-row is-done-row">
            <span class="done-check mono" aria-label="Completed">&#10003;</span>
            <div class="row-copy">
              <div class="row-title is-done-title">${escapeHtml(s.title)}</div>
              <div class="row-meta">${escapeHtml(meta)}</div>
            </div>
            <button type="button" class="btn-elevated btn-elevated-sm" data-hub-undo="${s.id}">Undo</button>
          </div>`;
      })
      .join("");

    const shortlistHtml =
      activeRowsHtml || completedRowsHtml
        ? `${activeRowsHtml}${completedRowsHtml}`
        : `<div class="empty-line">No moves queued for today.</div>`;

    const loggedCount = completedSessions.length;
    const loggedSummaryHtml =
      logged > 0
        ? `<div class="quiet-footnote mono">Completed today: ${logged}m across ${loggedCount} session${loggedCount === 1 ? "" : "s"}</div>`
        : "";

    // Right Column: Next Anchors & Nearest Exam
    const nextAnchors = selectNextAnchors(plan.anchors);
    const anchorsHtml = nextAnchors.length
      ? nextAnchors
          .map(
            (a) => `
            <div class="anchor-line">
              <span class="anchor-time mono">${escapeHtml(a.start_time)} &ndash; ${escapeHtml(a.end_time)}</span>
              <span class="anchor-name">${escapeHtml(a.title)}</span>
            </div>`
          )
          .join("")
      : `<div class="empty-line">No fixed anchors today.</div>`;

    const nearestExam = selectNearestExam(plan.upcoming_exams);
    const examHtml = nearestExam
      ? `
        <div class="nearest-exam-line">
          <div class="exam-countdown ${Number(nearestExam.days_left) <= 1 ? "is-soon" : ""}">${escapeHtml(
            formatExamCountdown(nearestExam.days_left)
          )}</div>
          <div class="row-copy">
            <div class="row-title">${escapeHtml(nearestExam.subject)} &mdash; ${escapeHtml(nearestExam.title)}</div>
            <div class="row-meta mono">${escapeHtml(nearestExam.exam_date)}</div>
          </div>
        </div>`
      : `<div class="empty-line">No upcoming exams on the radar.</div>`;

    // Right Column: 12-Week Dark-Mint Heatmap
    const heatmap = App().state.heatmapData || {};
    const hmDays = (heatmap.days || []).slice(-84);
    const hmCells = hmDays.length
      ? hmDays
          .map((d) => {
            const lvl = Math.max(0, Math.min(4, Number(d.level || 0)));
            const mins = Number(d.minutes || 0);
            return `<div class="heatmap-cell hm-${lvl}" title="${escapeHtml(d.date)}: ${mins}m"></div>`;
          })
          .join("")
      : `<span class="muted-text">No adherence history yet.</span>`;

    const streak = Number(heatmap.streak || 0);
    const activeDays = Number(heatmap.active_days || 0);
    const totalHours = (Number(heatmap.total_minutes || 0) / 60).toFixed(1);

    // Right Column: Horizon Snapshot
    const horizon = summarizeHorizon(plan, App().state.metroData);

    el.innerHTML = `
      <header class="page-header">
        <div class="page-title-group">
          <h1 class="page-title">${escapeHtml(plan.weekday_name)}, ${escapeHtml(formatPrettyDate(plan.date).replace(/^[A-Za-z]+,\s*/, ""))}</h1>
          <p class="page-subtitle mono">${escapeHtml(modeObj.label)} &middot; ${avail}m capacity${logged > 0 ? ` &middot; ${logged}m logged` : ""}</p>
        </div>
        <button type="button" class="btn-elevated" data-hub-jump="today">Execution Mode &rarr;</button>
      </header>

      <div class="hub-grid">
        <section class="hub-col-do" aria-label="What to Do">
          ${focusHtml}

          <div class="open-section">
            <div class="section-head">
              <span class="section-label">Today's Shortlist</span>
              <span class="mono muted-num">${completedSessions.length} done &middot; ${shortlist.length} left</span>
            </div>
            <div class="hairline-list">${shortlistHtml}</div>
            ${loggedSummaryHtml}
          </div>
        </section>

        <aside class="hub-col-check" aria-label="What to Check">
          <div class="open-section">
            <div class="section-head">
              <span class="section-label">Next Anchors</span>
              <button type="button" class="text-link" data-hub-jump="today">Day spine</button>
            </div>
            <div class="anchor-stack">${anchorsHtml}</div>
          </div>

          <div class="open-section hairline-top">
            <div class="section-head">
              <span class="section-label">Nearest Exam</span>
            </div>
            ${examHtml}
          </div>

          <div class="open-section hairline-top">
            <div class="section-head">
              <span class="section-label">12-Week Adherence</span>
              <span class="mono muted-num">${streak}d streak &middot; ${activeDays}d &middot; ${totalHours}h</span>
            </div>
            <button type="button" class="heatmap-trigger" id="btnHubHeatmapLogs" title="Open Logs &amp; Plans">
              <div class="heatmap-grid">${hmCells}</div>
            </button>
          </div>

          <div class="open-section hairline-top">
            <div class="section-head">
              <span class="section-label">Horizon Snapshot</span>
            </div>
            <div class="horizon-lines">
              <button type="button" class="horizon-line-btn" data-hub-jump="week">${escapeHtml(horizon.weeklyLine)}</button>
              <button type="button" class="horizon-line-btn" data-hub-jump="longrun">${escapeHtml(horizon.longRunLine)}</button>
            </div>
          </div>
        </aside>
      </div>
    `;

    document.getElementById("btnHubStartFocus")?.addEventListener("click", () => {
      toggleFocusTimer(focusBlock);
    });
    document.getElementById("btnHubMarkDone")?.addEventListener("click", () => {
      markBlockDone(0);
    });
    el.querySelectorAll("[data-hub-done]").forEach((btn) => {
      btn.addEventListener("click", () => {
        markBlockDone(parseInt(btn.getAttribute("data-hub-done"), 10));
      });
    });
    el.querySelectorAll("[data-hub-undo]").forEach((btn) => {
      btn.addEventListener("click", () => {
        undoSession(parseInt(btn.getAttribute("data-hub-undo"), 10));
      });
    });
    el.querySelectorAll("[data-hub-jump]").forEach((btn) => {
      btn.addEventListener("click", () => {
        App().switchView(btn.getAttribute("data-hub-jump"));
      });
    });
    document.getElementById("btnHubHeatmapLogs")?.addEventListener("click", () => {
      App().switchView("logs");
    });
  }

  global.HarnessHubView = { load, render };
})(typeof window !== "undefined" ? window : globalThis);
