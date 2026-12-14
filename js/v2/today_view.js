/**
 * View 2: Micro · Today — Execution Mode (`js/v2/today_view.js`)
 * Date switcher, 3-state segmented control (Standard / Exam Defense / Recovery),
 * Day Spine (anchors + open free study windows), and Execution Queue (max 3 moves + inline timer).
 */
(function (global) {
  "use strict";

  const API = () => global.HarnessAPIv2;
  const App = () => global.HarnessApp;

  const SEGMENTED_MODES = [
    { key: "normal", label: "Standard" },
    { key: "exam_crunch", label: "Exam Defense" },
    { key: "rest", label: "Recovery" },
  ];

  const timerState = {
    blockKey: null,
    idx: null,
    totalSeconds: 0,
    remainingSeconds: 0,
    running: false,
    intervalId: null,
  };

  function container() {
    return document.getElementById("view-today");
  }

  function clearTimerInterval() {
    if (timerState.intervalId !== null) {
      clearInterval(timerState.intervalId);
      timerState.intervalId = null;
    }
  }

  function blockKey(date, block) {
    if (!block) return "";
    return `${date || ""}:${block.category || ""}:${block.title || ""}:${block.minutes || 0}`;
  }

  function hhmmToMin(hhmm) {
    const parts = String(hhmm || "").trim().slice(0, 5).split(":");
    if (parts.length !== 2) return null;
    const h = parseInt(parts[0], 10);
    const m = parseInt(parts[1], 10);
    if (Number.isNaN(h) || Number.isNaN(m)) return null;
    return h * 60 + m;
  }

  function minToHhmm(totalMin) {
    const h = Math.floor(totalMin / 60);
    const m = totalMin % 60;
    return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
  }

  function formatDuration(mins) {
    const m = Math.max(0, Math.round(mins));
    const h = Math.floor(m / 60);
    const rem = m % 60;
    if (h > 0 && rem > 0) return `${h}h ${rem}m`;
    if (h > 0) return `${h}h`;
    return `${rem}m`;
  }

  /**
   * Builds chronological Day Spine interleaving fixed anchors with actual free study windows (>= 30m).
   * Never auto-slices into fake 15m chunks.
   */
  function buildDaySpine(anchors) {
    const sorted = (anchors || [])
      .map((a) => ({
        ...a,
        _startMin: hhmmToMin(a.start_time),
        _endMin: hhmmToMin(a.end_time),
      }))
      .filter((a) => a._startMin !== null && a._endMin !== null && a._endMin > a._startMin)
      .sort((a, b) => a._startMin - b._startMin || a._endMin - b._endMin);

    const spine = [];
    const dayStart = 7 * 60; // 07:00
    const sleepAnchor = sorted.find((a) => a.category === "rest" && a._startMin >= 19 * 60);
    const dayEnd = sleepAnchor ? sleepAnchor._startMin : 22 * 60; // 22:00

    let cursor = dayStart;
    for (const anchor of sorted) {
      if (anchor._startMin > cursor) {
        const windowStart = Math.max(cursor, dayStart);
        const windowEnd = Math.min(anchor._startMin, dayEnd);
        if (windowEnd - windowStart >= 30) {
          spine.push({
            kind: "window",
            start_time: minToHhmm(windowStart),
            end_time: minToHhmm(windowEnd),
            minutes: windowEnd - windowStart,
          });
        }
      }
      spine.push({ kind: "anchor", ...anchor });
      cursor = Math.max(cursor, anchor._endMin);
    }

    if (dayEnd - cursor >= 30) {
      spine.push({
        kind: "window",
        start_time: minToHhmm(cursor),
        end_time: minToHhmm(dayEnd),
        minutes: dayEnd - cursor,
      });
    }

    return spine;
  }

  function updateActiveTimerDom() {
    if (timerState.idx === null) return;
    const disp = document.getElementById(`todayTimerDisplay_${timerState.idx}`);
    const prog = document.getElementById(`todayTimerProgress_${timerState.idx}`);
    const btn = document.querySelector(`[data-today-timer="${timerState.idx}"]`);
    if (disp) {
      disp.textContent = App().formatCountdown(timerState.remainingSeconds);
    }
    if (prog && timerState.totalSeconds > 0) {
      const pct = Math.min(
        100,
        Math.max(0, ((timerState.totalSeconds - timerState.remainingSeconds) / timerState.totalSeconds) * 100)
      );
      prog.style.width = `${pct.toFixed(1)}%`;
    }
    if (btn) {
      btn.textContent = timerState.running
        ? "Pause"
        : timerState.remainingSeconds < timerState.totalSeconds && timerState.remainingSeconds > 0
          ? "Resume"
          : "Start Timer";
    }
  }

  function toggleMoveTimer(idx, date, block) {
    if (!block) return;
    const key = blockKey(date, block);
    if (timerState.blockKey !== key) {
      clearTimerInterval();
      const secs = Math.max(60, (Number(block.minutes) || 25) * 60);
      timerState.blockKey = key;
      timerState.idx = idx;
      timerState.totalSeconds = secs;
      timerState.remainingSeconds = secs;
      timerState.running = false;
      render();
    }

    if (timerState.running) {
      clearTimerInterval();
      timerState.running = false;
      updateActiveTimerDom();
      return;
    }

    if (timerState.remainingSeconds <= 0) {
      timerState.remainingSeconds = timerState.totalSeconds;
    }
    timerState.running = true;
    timerState.idx = idx;
    updateActiveTimerDom();
    clearTimerInterval();
    timerState.intervalId = setInterval(() => {
      if (!timerState.running) return;
      timerState.remainingSeconds = Math.max(0, timerState.remainingSeconds - 1);
      updateActiveTimerDom();
      if (timerState.remainingSeconds === 0) {
        clearTimerInterval();
        timerState.running = false;
        updateActiveTimerDom();
        App().showToast("Move timer complete — mark Done to log.");
      }
    }, 1000);
  }

  async function load() {
    const el = container();
    if (!el) return;
    if (!App().state.todayPlan) {
      el.innerHTML = `<div class="empty-line">Loading today's execution plan...</div>`;
    }
    try {
      const plan = await API().getToday(App().state.selectedDate);
      App().state.todayPlan = plan;
      if (plan.date === App().localIsoDate()) {
        App().state.hubPlan = plan;
      }
      if (plan.vulcan_status) App().updateVulcanIndicator(plan.vulcan_status);
      render();
    } catch (err) {
      el.innerHTML = `
        <div class="inline-notice">
          <div>
            <strong>Failed to load Today plan</strong>
            <p class="muted-text">${App().escapeHtml(err.message || "API error")}</p>
          </div>
          <button type="button" class="btn-elevated" id="btnRetryToday">Retry</button>
        </div>`;
      document.getElementById("btnRetryToday")?.addEventListener("click", load);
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
      const label = (SEGMENTED_MODES.find((m) => m.key === mode) || {}).label || mode;
      App().showToast(`Day state: ${label}`);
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
      if (updated.date === App().localIsoDate()) App().state.hubPlan = updated;
      if (updated.vulcan_status) App().updateVulcanIndicator(updated.vulcan_status);
      App().showToast(examId ? "Test focus locked for today" : "Auto-priority restored");
      render();
    } catch (_) {}
  }

  async function handleMathIncrement(delta) {
    const plan = App().state.todayPlan;
    if (!plan) return;
    try {
      await API().logStudySession({
        date: plan.date,
        category: "math_homework",
        title: `Math Homework (+${delta} ex)`,
        minutes: delta * 3,
        subject: "Matematyka",
        exercises: delta,
      });
      App().showToast(`Logged +${delta} math exercises (+${delta * 3}m)`);
      await load();
    } catch (_) {}
  }

  async function handleLogBlockDone(idx) {
    const plan = App().state.todayPlan;
    if (!plan || !plan.blocks || !plan.blocks[idx]) return;
    const block = plan.blocks[idx];

    if (timerState.blockKey === blockKey(plan.date, block)) {
      clearTimerInterval();
      timerState.running = false;
      timerState.blockKey = null;
      timerState.idx = null;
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

  async function handleUndoSession(sessionId) {
    if (!sessionId) return;
    try {
      await API().deleteStudySession(sessionId);
      App().showToast("Restored move to queue");
      await load();
    } catch (_) {}
  }

  function render() {
    const el = container();
    const plan = App().state.todayPlan;
    if (!el || !plan) return;

    const { escapeHtml, formatPrettyDate, formatCountdown, localIsoDate, DAY_MODES } = App();
    const isRealToday = plan.date === localIsoDate();
    const avail = Number(plan.available_minutes || 0);
    const planned = Number(plan.scheduled_minutes || 0);
    const logged = Number(plan.logged_minutes || 0);
    const capPct = avail > 0 ? Math.min(100, Math.round((planned / avail) * 100)) : 0;

    const isCustomMode = !SEGMENTED_MODES.some((m) => m.key === plan.day_mode);
    const customModeLabel = (DAY_MODES.find((m) => m.key === plan.day_mode) || {}).label || plan.day_mode;

    const segmentedHtml = SEGMENTED_MODES.map((m) => {
      const active = plan.day_mode === m.key ? "active" : "";
      return `<button type="button" class="seg-btn ${active}" data-mode="${m.key}">${escapeHtml(m.label)}</button>`;
    }).join("");

    // Day Spine (Check)
    const spineItems = buildDaySpine(plan.anchors);
    const spineHtml = spineItems.length
      ? spineItems
          .map((item) => {
            if (item.kind === "window") {
              return `
                <div class="spine-window">
                  <span class="spine-time mono">${escapeHtml(item.start_time)} &ndash; ${escapeHtml(item.end_time)}</span>
                  <div class="spine-body">
                    <div class="spine-window-title">Open study window</div>
                    <div class="row-meta mono">${escapeHtml(formatDuration(item.minutes))} free</div>
                  </div>
                </div>`;
            }
            return `
              <div class="spine-anchor">
                <span class="spine-time mono">${escapeHtml(item.start_time)} &ndash; ${escapeHtml(item.end_time)}</span>
                <div class="spine-body">
                  <div class="spine-anchor-title">${escapeHtml(item.title)}</div>
                  ${item.notes ? `<div class="row-meta">${escapeHtml(item.notes)}</div>` : ""}
                </div>
              </div>`;
          })
          .join("")
      : `<div class="empty-line">No fixed anchors for ${escapeHtml(plan.weekday_name)}. Entire afternoon open.</div>`;

    // Execution Queue (Do) — max 3 moves
    const exams = (plan.upcoming_exams || []).filter((e) => !e.completed && Number(e.days_left ?? -1) >= 0);
    const focusExamId = plan.focus_exam_id != null ? String(plan.focus_exam_id) : "";
    const focusOptions = [
      `<option value="">Auto Priority</option>`,
      ...exams.map((ex) => {
        const sel = String(ex.id) === focusExamId ? "selected" : "";
        const dl = ex.days_left === 0 ? "Today" : ex.days_left === 1 ? "Tomorrow" : `T-${ex.days_left}d`;
        return `<option value="${ex.id}" ${sel}>${escapeHtml(ex.subject)}: ${escapeHtml(ex.title)} (${dl})</option>`;
      }),
    ].join("");

    const moves = (plan.blocks || []).slice(0, 3);
    const movesHtml = moves.length
      ? moves
          .map((b, idx) => {
            const key = blockKey(plan.date, b);
            const isTimerTarget = timerState.blockKey === key;
            const totalSecs = isTimerTarget ? timerState.totalSeconds : Math.max(60, (Number(b.minutes) || 25) * 60);
            const remSecs = isTimerTarget ? timerState.remainingSeconds : totalSecs;
            const elapsedPct = totalSecs > 0 ? Math.min(100, Math.max(0, ((totalSecs - remSecs) / totalSecs) * 100)) : 0;
            const timerBtnLabel =
              isTimerTarget && timerState.running
                ? "Pause"
                : isTimerTarget && remSecs < totalSecs && remSecs > 0
                  ? "Resume"
                  : "Start Timer";

            const metaLine = [b.subject, `${Number(b.minutes || 0)}m`, b.reason].filter(Boolean).join(" · ");
            const isElevated = isTimerTarget || idx === 0;

            return `
              <div class="${isElevated ? "focus-block" : "queue-row"}">
                <div class="queue-row-top">
                  <div class="row-copy">
                    <div class="queue-title">${escapeHtml(b.title)}</div>
                    <div class="row-meta">${escapeHtml(metaLine)}</div>
                  </div>
                  <div class="queue-timer mono" id="todayTimerDisplay_${idx}">${formatCountdown(remSecs)}</div>
                </div>
                <div class="queue-actions">
                  <button type="button" class="${idx === 0 ? "btn-elevated-primary" : "btn-elevated"}" data-today-timer="${idx}">${timerBtnLabel}</button>
                  <button type="button" class="btn-elevated-mint" data-log-block="${idx}">Done</button>
                  ${
                    b.category === "math_homework"
                      ? `<button type="button" class="btn-elevated" data-math-inc="5">+5 ex</button>`
                      : ""
                  }
                </div>
                ${
                  isTimerTarget
                    ? `<div class="hairline-track"><div class="hairline-fill" id="todayTimerProgress_${idx}" style="width: ${elapsedPct.toFixed(1)}%;"></div></div>`
                    : ""
                }
              </div>`;
          })
          .join("")
      : `<div class="empty-line">${
          avail <= 0
            ? "Recovery day active (0m scheduled). Rest without guilt."
            : "No remaining moves queued for today."
        }</div>`;

    const sessions = plan.logged_sessions || [];
    const sessionsHtml = sessions.length
      ? `
        <div class="open-section hairline-top">
          <div class="section-head">
            <span class="section-label">Completed Today</span>
            <span class="mono muted-num">${logged}m total</span>
          </div>
          <div class="hairline-list">
            ${sessions
              .map(
                (s) => `
              <div class="hairline-row is-done-row">
                <span class="done-check mono" aria-label="Completed">&#10003;</span>
                <div class="row-copy">
                  <div class="row-title is-done-title">${escapeHtml(s.title)}</div>
                  <div class="row-meta mono">${Number(s.minutes || 0)}m &middot; Done</div>
                </div>
                <button type="button" class="btn-elevated btn-elevated-sm" data-undo-session="${s.id}">Undo</button>
              </div>`
              )
              .join("")}
          </div>
        </div>`
      : "";

    el.innerHTML = `
      <header class="page-header">
        <div class="page-title-group">
          <h1 class="page-title">${escapeHtml(plan.weekday_name)} &mdash; ${escapeHtml(formatPrettyDate(plan.date))}</h1>
          <p class="page-subtitle">${escapeHtml(plan.capacity_reason || "")}${plan.is_friday_rule ? " · Light Friday rule (max 1 block)" : ""}</p>
        </div>

        <div class="today-controls">
          <div class="segmented-control" role="group" aria-label="Day State">
            ${segmentedHtml}
          </div>
          ${isCustomMode ? `<span class="row-meta mono">Override: ${escapeHtml(customModeLabel)}</span>` : ""}
          <div class="date-nav">
            <button type="button" class="btn-elevated btn-elevated-sm" id="btnPrevDay" title="Previous day ([)">&lt; Prev</button>
            <button type="button" class="btn-elevated btn-elevated-sm date-current" id="btnTodayDay" title="Jump to Today (T)">${isRealToday ? "Today" : escapeHtml(plan.date)}</button>
            <button type="button" class="btn-elevated btn-elevated-sm" id="btnNextDay" title="Next day (])">Next &gt;</button>
          </div>
        </div>
      </header>

      <div class="micro-grid">
        <section class="open-section" aria-label="Day Spine">
          <div class="section-head">
            <span class="section-label">Day Spine &middot; Check</span>
            <span class="mono muted-num">${(plan.anchors || []).length} anchors</span>
          </div>
          <div class="spine-list">${spineHtml}</div>
        </section>

        <section class="open-section" aria-label="Execution Queue">
          <div class="section-head">
            <span class="section-label">Execution Queue &middot; Do</span>
            <span class="mono muted-num">Planned ${planned}m / ${avail}m${logged > 0 ? ` &middot; ${logged}m done` : ""}</span>
          </div>
          <div class="hairline-track" style="margin-bottom: 14px;">
            <div class="hairline-fill" style="width: ${capPct}%;"></div>
          </div>

          <div class="focus-select-row">
            <label for="selectFocusExam" class="section-label">Exam Lock</label>
            <select id="selectFocusExam" class="select select-minimal">${focusOptions}</select>
          </div>

          <div class="queue-list">${movesHtml}</div>
          ${sessionsHtml}
        </section>
      </div>
    `;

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

    el.querySelectorAll("[data-today-timer]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const idx = parseInt(btn.getAttribute("data-today-timer"), 10);
        toggleMoveTimer(idx, plan.date, moves[idx]);
      });
    });

    el.querySelectorAll("[data-log-block]").forEach((btn) => {
      btn.addEventListener("click", () => {
        handleLogBlockDone(parseInt(btn.getAttribute("data-log-block"), 10));
      });
    });

    el.querySelectorAll("[data-undo-session]").forEach((btn) => {
      btn.addEventListener("click", () => {
        handleUndoSession(parseInt(btn.getAttribute("data-undo-session"), 10));
      });
    });

    el.querySelectorAll("[data-math-inc]").forEach((btn) => {
      btn.addEventListener("click", () => {
        handleMathIncrement(parseInt(btn.getAttribute("data-math-inc"), 10));
      });
    });
  }

  global.HarnessTodayView = { load, render };
})(typeof window !== "undefined" ? window : globalThis);
