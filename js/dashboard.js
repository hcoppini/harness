/**
 * Layer 0: DASHBOARD CONTROLLER (Executive Cockpit)
 * Features:
 * - Top Executive Cockpit Trajectory Gauges
 * - Daily Execution Activity Heatmap with Tooltips
 * - Upcoming 7-Day Schedule Forecast
 * - Priority Radar (Homework & Exams)
 */

window.Dashboard = {
  data: null,
  tooltipEl: null,

  async init() {
    this.tooltipEl = document.getElementById("heatmapTooltip");
    this.bindEvents();
    await this.load();
  },

  bindEvents() {
    const btnRefresh = document.getElementById("btnRefreshDashboard");
    if (btnRefresh) {
      btnRefresh.addEventListener("click", async () => {
        await this.load();
        if (window.HarnessApp) window.HarnessApp.showToast("Dashboard refreshed");
      });
    }

    const btnGoToday = document.getElementById("btnJumpToTodayFromDash");
    if (btnGoToday) {
      btnGoToday.addEventListener("click", () => {
        if (window.HarnessApp) window.HarnessApp.switchView("today");
      });
    }

    const btn7Day = document.getElementById("btnView7DaySchedule");
    if (btn7Day) {
      btn7Day.addEventListener("click", () => {
        this.openDetailedScheduleModal();
      });
    }

    const btnJumpToday = document.getElementById("btnDetailedJumpToday");
    if (btnJumpToday) {
      btnJumpToday.addEventListener("click", () => {
        const targetDate = this.selectedForecastDate || this.getLocalDateStr();
        this.closeDetailedScheduleModal();
        if (window.HarnessApp) {
          window.HarnessApp.switchView("today");
          if (window.Today) {
            window.Today.selectDate(targetDate);
          }
        }
      });
    }
  },

  getLocalDateStr(d = new Date()) {
    const year = d.getFullYear();
    const month = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return `${year}-${month}-${day}`;
  },

  async load() {
    try {
      if (!window.pywebview || !window.pywebview.api || typeof window.pywebview.api.get_dashboard !== "function") {
        return;
      }
      this.data = await window.pywebview.api.get_dashboard(this.getLocalDateStr());
      this.render();
    } catch (err) {
      console.error("Error loading dashboard data:", err);
    }
  },

  render() {
    if (!this.data) return;

    this.renderCockpitGauges();
    this.renderWeeklyMathTracker();
    this.renderHeatmap();
    this.renderUpcoming();
    this.renderRadar();
    this.renderJetBrains();
  },

  renderWeeklyMathTracker() {
    if (!this.data) return;
    const deliverables = this.data.station_deliverables || [];
    const mathDeliv = deliverables.find(d => 
      (d.deliverable_id && d.deliverable_id.includes("acad")) || 
      (d.title && d.title.toLowerCase().includes("math"))
    );
    if (mathDeliv && window.HarnessApp && typeof window.HarnessApp.updateMathHomeworkUI === "function") {
      window.HarnessApp.updateMathHomeworkUI(mathDeliv.completed_count, mathDeliv.total_required);
    }
  },

  renderCockpitGauges() {
    const metrics = this.data.metrics || {};
    const velocity = this.data.today_velocity || {};
    const acBalance = this.data.academic_balance || {};

    // Streak
    const streakVal = document.getElementById("streakCountVal");
    if (streakVal) {
      streakVal.textContent = metrics.current_streak || 0;
    }

    // 1. Today's Execution Velocity
    const todayPctVal = document.getElementById("dashTodayProgressVal");
    const todayBar = document.getElementById("dashTodayProgressBar");
    const todayArc = document.getElementById("dashTodayRadialArc");
    const todayRoutineLabel = document.getElementById("dashTodayRoutineLabel");

    const pct = Math.min(100, Math.max(0, Number(velocity.percentage || 0)));
    if (todayPctVal) todayPctVal.textContent = `${pct}%`;
    if (todayBar) todayBar.style.width = `${pct}%`;
    if (todayArc) {
      const circ = 2 * Math.PI * 20; // r=20 -> 125.66
      todayArc.style.strokeDashoffset = (circ * (1 - pct / 100)).toFixed(2);
    }
    if (todayRoutineLabel) {
      const schedShort = (velocity.schedule_name || "Routine").split("(")[0].trim();
      todayRoutineLabel.textContent = `${velocity.checked_boxes || 0}/${velocity.total_boxes || 0} checked · ${schedShort}`;
    }

    // 2. Academic Balance Status (School vs Matura)
    const modeBadge = document.getElementById("dashWorkloadModeBadge");
    const nearestExamEl = document.getElementById("dashNearestExamVal");
    const obligationsEl = document.getElementById("dashSchoolObligationsVal");
    const workloadDescEl = document.getElementById("dashWorkloadDesc");

    if (modeBadge) {
      const mode = acBalance.mode || "CRUISE";
      modeBadge.textContent = mode === "SURGE_RECOVERY" ? "LOW ENERGY" : mode;
      const badgeCls = (mode === "DEFENSE" || mode === "SURGE") ? "rose" : (acBalance.badge_class || "optimal");
      modeBadge.className = `mono-chip ${badgeCls}`;
    }
    if (nearestExamEl) {
      if (acBalance.nearest_exam) {
        const ex = acBalance.nearest_exam;
        const dueText = ex.days_left === 0 ? "TODAY" : ex.days_left === 1 ? "TOMORROW" : `in ${ex.days_left}d`;
        nearestExamEl.textContent = `${ex.subject} · ${dueText}`;
        nearestExamEl.title = `${ex.title} (${ex.exam_date})`;
      } else {
        nearestExamEl.textContent = "None";
      }
    }
    if (obligationsEl) {
      const examsCount = acBalance.total_exams_count || 0;
      const hwCount = acBalance.urgent_homework_count || 0;
      obligationsEl.textContent = `${examsCount} Tests · ${hwCount} HW`;
    }
    if (workloadDescEl) {
      workloadDescEl.textContent = "";
      workloadDescEl.style.display = "none";
    }

    // 3. TUM '28 Admissions Velocity
    const gpaEl = document.getElementById("dashOverallGpa");
    const tumScoreEl = document.getElementById("dashTumScoreVal");
    const germanEl = document.getElementById("dashGermanLevel");
    const stName = document.getElementById("dashActiveStationName");

    if (gpaEl) {
      const pl = (metrics.overall_gpa || 0.0).toFixed(2);
      const de = metrics.bavarian_gpa ? ` · DE ${Number(metrics.bavarian_gpa).toFixed(2)}` : "";
      gpaEl.textContent = `${pl}${de}`;
    }
    const tumScore = metrics.tum_score !== undefined ? Number(metrics.tum_score) : 0.0;
    const isRejection = Boolean(metrics.tum_rejection_breached || tumScore < 67.0);
    if (tumScoreEl) {
      tumScoreEl.textContent = `${tumScore.toFixed(1)} pts`;
      tumScoreEl.style.color = isRejection ? "var(--color-red)" : (tumScore >= 88.0 ? "var(--color-green-light)" : "");
    }
    if (germanEl) germanEl.textContent = metrics.german_stage || "A2 Active";
    if (stName) {
      if (isRejection) {
        const gap = Math.max(0, 67.0 - tumScore).toFixed(1);
        stName.innerHTML = `<span style="color: var(--color-red); font-weight: 600;">${gap} pts below 67 cutoff</span>`;
      } else if (tumScore < 88.0) {
        const gap = Math.max(0, 88.0 - tumScore).toFixed(1);
        stName.textContent = `${gap} pts to Direct Admit (88)`;
      } else {
        stName.textContent = `Direct Admit safe · ${metrics.active_station?.name || ""}`;
      }
    }
  },

  renderHeatmap() {
    const heatmap = this.data.heatmap;
    if (!heatmap) return;

    const countEl = document.getElementById("heatmapContributionsCount");
    if (countEl) {
      const count = heatmap.total_contributions || 0;
      countEl.textContent = `${count} ${count === 1 ? "box" : "boxes"} completed since cycle start`;
    }

    const container = document.getElementById("heatmapContainer");
    if (!container) return;

    const weeks = heatmap.weeks || [];
    const months = heatmap.months || [];

    let html = `
      <div class="heatmap-day-labels">
        <span></span>
        <span>Mon</span>
        <span></span>
        <span>Wed</span>
        <span></span>
        <span>Fri</span>
        <span></span>
      </div>
      <div class="heatmap-grid-area">
        <div class="heatmap-months-row">
    `;

    const totalWeeks = Math.max(1, weeks.length);
    months.forEach((m) => {
      const leftPct = (m.week_index / totalWeeks) * 100;
      html += `<span class="heatmap-month-label" style="left: ${leftPct.toFixed(2)}%;">${m.name}</span>`;
    });

    html += `</div><div class="heatmap-weeks-grid">`;

    weeks.forEach((week) => {
      html += `<div class="heatmap-week-col">`;
      week.days.forEach((day) => {
        if (!day) {
          html += `<div class="heatmap-cell empty"></div>`;
        } else {
          const level = day.level || 0;
          const count = day.count || 0;
          const totalBoxes = day.total_boxes || 0;
          const unchecked = day.unchecked_count || 0;
          const dateStr = day.date || "";
          const isTodayClass = day.is_today ? " cell-today" : "";
          const isFutureClass = day.is_future ? " cell-future" : "";
          const hasExamClass = day.has_exam ? " has-exam" : "";
          const hasHwClass = day.has_homework ? " has-homework" : "";
          const outingClass = day.outing_type === "travel" ? " has-travel" : (day.outing_type === "break" ? " has-break" : "");

          html += `
            <div 
              class="heatmap-cell lvl-${level}${isTodayClass}${isFutureClass}${hasExamClass}${hasHwClass}${outingClass}" 
              data-date="${dateStr}"
              data-count="${count}"
              data-total="${totalBoxes}"
              data-unchecked="${unchecked}"
              data-level="${level}"
              data-is-future="${day.is_future ? "1" : "0"}"
              data-has-exam="${day.has_exam ? "1" : "0"}"
              data-has-hw="${day.has_homework ? "1" : "0"}"
              data-outing="${day.outing_type || ""}"
              data-display="${day.display_date || dateStr}"
            ></div>
          `;
        }
      });
      html += `</div>`;
    });

    html += `</div></div>`;
    container.innerHTML = html;

    const scrollWrap = document.getElementById("heatmapScrollWrap");
    if (scrollWrap) {
      setTimeout(() => {
        const todayCell = container.querySelector(".cell-today");
        if (todayCell) {
          const cellLeft = todayCell.offsetLeft;
          scrollWrap.scrollLeft = Math.max(0, cellLeft - 60);
        } else {
          scrollWrap.scrollLeft = 0;
        }
      }, 50);
    }

    this.attachHeatmapTooltips();
  },

  attachHeatmapTooltips() {
    const tooltip = this.tooltipEl || document.getElementById("heatmapTooltip");
    if (!tooltip) return;

    const cells = document.querySelectorAll(".heatmap-cell:not(.empty)");
    const dayMap = new Map();
    const weeks = this.data.heatmap?.weeks || [];
    weeks.forEach((w) => {
      (w.days || []).forEach((d) => {
        if (d && d.date) {
          dayMap.set(d.date, d);
        }
      });
    });

    cells.forEach((cell) => {
      cell.addEventListener("mouseenter", (e) => {
        const dateStr = cell.getAttribute("data-date");
        const dayInfo = dayMap.get(dateStr);
        if (!dayInfo) return;

        const count = dayInfo.count || 0;
        const total = dayInfo.total_boxes || 0;
        const unchecked = dayInfo.unchecked_count || 0;
        const displayDate = dayInfo.display_date || dateStr;
        const activities = dayInfo.activities || [];
        const isFuture = dayInfo.is_future;

        let statusBadge = "";
        if (isFuture) {
          if (dayInfo.outing_type === "travel") {
            statusBadge = `<span style="color: #60a5fa; font-weight: 700; font-size: 10px;">[Travel Window]</span>`;
          } else if (dayInfo.outing_type === "break") {
            statusBadge = `<span style="color: var(--accent-lavender); font-weight: 700; font-size: 10px;">[Break Sprint]</span>`;
          } else if (dayInfo.has_exam || dayInfo.has_homework) {
            statusBadge = `<span style="color: var(--text-primary); font-weight: 700; font-size: 10px;">[Exam / Deadline Scheduled]</span>`;
          } else {
            statusBadge = `<span style="color: var(--text-tertiary); font-size: 10px;">(Future Date)</span>`;
          }
        } else if (total > 0 && unchecked === 0) {
          statusBadge = `<span style="color: var(--text-primary); font-weight: 700; font-size: 11px;">100% Done (0 unchecked)</span>`;
        } else if (total > 0) {
          statusBadge = `<span style="color: var(--text-secondary); font-size: 11px;">${count}/${total} checked (${unchecked} unchecked)</span>`;
        } else {
          statusBadge = `<span style="color: var(--text-secondary); font-size: 11px;">${count} completed</span>`;
        }

        let tipContent = `
          <div style="font-family: var(--font-mono); font-size: 11px; font-weight: 600; color: var(--text-primary); margin-bottom: 4px; border-bottom: 1px solid var(--border-hairline); padding-bottom: 2px;">
            ${displayDate} ${statusBadge}
          </div>
        `;

        if (activities.length > 0) {
          tipContent += activities
            .slice(0, 6)
            .map((act) => `<div style="font-size: 11px; color: var(--text-secondary); margin-top: 2px;">${this.escapeHtml(act)}</div>`)
            .join("");
          if (activities.length > 6) {
            tipContent += `<div style="font-size: 10px; color: var(--text-tertiary); margin-top: 2px;">+ ${activities.length - 6} more</div>`;
          }
        } else {
          tipContent += `<div style="font-size: 11px; color: var(--text-tertiary); margin-top: 2px;">${isFuture ? "Clean horizon" : "No activity recorded"}</div>`;
        }

        tooltip.innerHTML = tipContent;
        tooltip.classList.add("visible");
        this.positionTooltip(e, tooltip);
      });

      cell.addEventListener("mousemove", (e) => {
        this.positionTooltip(e, tooltip);
      });

      cell.addEventListener("mouseleave", () => {
        tooltip.classList.remove("visible");
      });
    });
  },

  positionTooltip(e, tooltip) {
    const offset = 12;
    let x = e.clientX + offset;
    let y = e.clientY - offset;

    const tooltipWidth = tooltip.offsetWidth || 220;
    const tooltipHeight = tooltip.offsetHeight || 80;

    if (x + tooltipWidth > window.innerWidth - 10) {
      x = e.clientX - tooltipWidth - offset;
    }
    if (y + tooltipHeight > window.innerHeight - 10) {
      y = window.innerHeight - tooltipHeight - 10;
    }
    if (y < 10) y = 10;

    tooltip.style.left = `${x}px`;
    tooltip.style.top = `${y}px`;
  },

  renderUpcoming() {
    const upcoming = this.data.upcoming || [];
    const container = document.getElementById("upcomingReelContainer");
    if (!container) return;

    container.innerHTML = upcoming
      .map((day) => {
        const isTomorrow = day.is_tomorrow;
        const schedKey = (day.schedule_key || "").toLowerCase();
        let badgeClass = "sched-a";
        if (schedKey.includes("b")) badgeClass = "sched-b";
        if (schedKey.includes("c")) badgeClass = "sched-c";

        const shortSched = day.schedule_key
          ? day.schedule_key.replace("C_", "").replace("_", " ")
          : "ROUTINE";

        const highlight = (day.key_highlight || "").trim();
        const cutoff = (day.cutoff_info || "").trim();
        // Avoid repeating cutoff text if key_highlight already mentions it
        const showCutoff = cutoff && !highlight.toLowerCase().includes(cutoff.toLowerCase().slice(0, 12));

        let gymSnippet = "";
        if (day.gym_routine) {
          const liftShort = (day.gym_routine.name.split("—")[1] || day.gym_routine.name).trim();
          gymSnippet = `
            <div style="margin-top: 6px; font-size: 10px; color: var(--accent-lavender); font-family: var(--font-mono); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;" title="${this.escapeHtml(liftShort)}">
              Lift · ${this.escapeHtml(liftShort)}
            </div>
          `;
        }

        const gcalCount = (day.calendar_events || []).length;
        const gcalHtml = gcalCount > 0
          ? `<div style="font-family: var(--font-mono); font-size: 9.5px; color: #34d399; margin-top: 4px;">GCal · ${gcalCount} event${gcalCount === 1 ? "" : "s"}</div>`
          : "";

        const klCount = (day.kill_list_items || []).length;
        const taskCount = day.task_count || 0;
        const extraTag = klCount > 0
          ? `<div style="margin-top: 6px; font-size: 10px; color: var(--accent-lavender); font-family: var(--font-mono);">${klCount} kill · ${taskCount} tasks</div>`
          : (taskCount > 0 ? `<div style="margin-top: 6px; font-size: 10px; color: var(--text-tertiary); font-family: var(--font-mono);">${taskCount} task${taskCount === 1 ? "" : "s"}</div>` : "");

        return `
          <div 
            class="forecast-day-card ${isTomorrow ? "tomorrow-highlight" : ""}" 
            onclick="Dashboard.openDetailedScheduleModal('${day.date}')"
            title="Click to inspect ${day.day_name}"
            style="cursor: pointer; justify-content: flex-start;"
          >
            <div class="forecast-header" style="margin-bottom: 8px;">
              <div class="forecast-day-name">
                <span>${day.day_name.slice(0, 3)}</span>
                ${isTomorrow ? '<span class="forecast-tag-tomorrow">NEXT</span>' : ""}
              </div>
              <div class="forecast-date">${(day.display_date || "").replace(/^[A-Za-z]+,\s*/, "")}</div>
            </div>

            <span class="forecast-schedule-badge ${badgeClass}" style="margin-bottom: 6px;">${this.escapeHtml(shortSched)}</span>
            <div class="forecast-highlight-text" style="font-size: 11.5px; color: var(--text-primary); line-height: 1.35;">${this.escapeHtml(highlight)}</div>
            ${showCutoff ? `<div class="forecast-cutoff-text" style="font-size: 10.5px; margin-top: 4px;">${this.escapeHtml(cutoff)}</div>` : ""}
            ${gcalHtml}
            ${gymSnippet}
            ${extraTag}
          </div>
        `;
      })
      .join("");
  },

  openDetailedScheduleModal(selectedDate = null) {
    const modal = document.getElementById("detailedScheduleModal");
    if (!modal || !this.data || !this.data.upcoming) return;

    const upcoming = this.data.upcoming;
    if (upcoming.length === 0) return;

    this.selectedForecastDate = selectedDate || upcoming[0].date;

    // Render day tabs
    const tabsContainer = document.getElementById("detailedScheduleDayTabs");
    if (tabsContainer) {
      tabsContainer.innerHTML = upcoming
        .map((day) => {
          const isSelected = day.date === this.selectedForecastDate;
          return `
            <button 
              class="btn-ghost-icon ${isSelected ? "active" : ""}" 
              onclick="Dashboard.selectDetailedDay('${day.date}')"
              style="white-space: nowrap; font-size: 11px; padding: 4px 8px; ${isSelected ? "border-color: var(--accent-lavender); color: var(--accent-lavender); font-weight: 700;" : ""}"
            >
              <span>${day.day_name.slice(0, 3)}</span> 
              <span style="font-family: var(--font-mono); font-size: 10px; opacity: 0.75;">${day.display_date.split(",")[1] || day.display_date}</span>
            </button>
          `;
        })
        .join("");
    }

    const currentDay = upcoming.find((d) => d.date === this.selectedForecastDate) || upcoming[0];
    this.renderDetailedScheduleDay(currentDay);

    modal.classList.add("open");
  },

  selectDetailedDay(dateStr) {
    this.selectedForecastDate = dateStr;
    const upcoming = this.data.upcoming || [];
    const currentDay = upcoming.find((d) => d.date === dateStr);

    const tabs = document.querySelectorAll("#detailedScheduleDayTabs button");
    tabs.forEach((btn) => {
      if (btn.textContent.includes(currentDay ? currentDay.day_name.slice(0, 3) : "")) {
        btn.classList.add("active");
        btn.style.borderColor = "var(--accent-lavender)";
        btn.style.color = "var(--accent-lavender)";
        btn.style.fontWeight = "700";
      } else {
        btn.classList.remove("active");
        btn.style.borderColor = "";
        btn.style.color = "";
        btn.style.fontWeight = "normal";
      }
    });

    if (currentDay) {
      this.renderDetailedScheduleDay(currentDay);
    }
  },

  renderDetailedScheduleDay(day) {
    const content = document.getElementById("detailedScheduleContent");
    if (!content || !day) return;

    const schedKey = (day.schedule_key || "").toLowerCase();
    let badgeClass = "sched-a";
    if (schedKey.includes("b")) badgeClass = "sched-b";
    if (schedKey.includes("c")) badgeClass = "sched-c";

    // 1. Day Banner
    const bannerHtml = `
      <div style="background: rgba(196, 181, 253, 0.05); border: 1px solid rgba(196, 181, 253, 0.18); border-radius: 6px; padding: 12px; margin-bottom: 14px;">
        <div style="display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 4px;">
          <div style="display: flex; align-items: center; gap: 8px;">
            <span class="forecast-schedule-badge ${badgeClass}" style="font-size: 10px; padding: 2px 6px;">
              ${day.schedule_key ? `SCHEDULE ${day.schedule_key}` : "ROUTINE"}
            </span>
            <span style="font-size: 14px; font-weight: 700; color: var(--text-primary);">${day.day_name}, ${day.display_date}</span>
          </div>
          <span style="font-family: var(--font-mono); font-size: 10px; color: var(--accent-lavender);">
            ${day.is_tomorrow ? "TOMORROW" : `in ${day.days_away} days`}
          </span>
        </div>
        <div style="font-size: 12px; color: var(--text-secondary); line-height: 1.4; margin-top: 2px;">
          ${this.escapeHtml(day.schedule_name)}
        </div>
        ${day.cutoff_info ? `<div style="font-family: var(--font-mono); font-size: 10px; color: #f59e0b; margin-top: 4px;">Cutoff Target: ${this.escapeHtml(day.cutoff_info)}</div>` : ""}
      </div>
    `;

    // 2. Timeline Blocks
    const blocks = day.blocks || [];
    let blocksHtml = "";
    if (blocks.length > 0) {
      blocksHtml = `
        <div style="margin-bottom: 14px;">
          <div class="card-label" style="margin-bottom: 8px;">PRE-CALIBRATED ROUTINE TIMELINE</div>
          <div style="display: flex; flex-direction: column; gap: 6px;">
            ${blocks
              .map((b) => `
                <div style="display: flex; align-items: baseline; justify-content: space-between; padding: 7px 10px; background: rgba(255,255,255,0.02); border: 1px solid var(--border-hairline); border-radius: 4px;">
                  <div style="display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap;">
                    <span style="font-family: var(--font-mono); font-size: 10px; color: var(--accent-lavender); flex-shrink: 0; min-width: 85px;">
                      ${this.escapeHtml(b.time || "")}
                    </span>
                    <span style="font-size: 12px; font-weight: 500; color: var(--text-primary);">
                      ${this.escapeHtml(b.focus || "")}
                    </span>
                    ${b.gcal_optimized ? `<span class="mono-chip" style="font-size: 8.5px; background: rgba(16, 185, 129, 0.14); color: #34d399; border: 1px solid rgba(52, 211, 153, 0.35);">GCal OPT &bull; was ${this.escapeHtml(b.original_time || "")}</span>` : ""}
                  </div>
                  ${b.cutoff ? `<span style="font-family: var(--font-mono); font-size: 9px; color: var(--text-tertiary);">${this.escapeHtml(b.cutoff)}</span>` : ""}
                </div>
              `)
              .join("")}
          </div>
          ${day.calendar_events && day.calendar_events.length > 0 ? `
            <div style="margin-top: 8px; padding: 8px 10px; background: rgba(16, 185, 129, 0.06); border: 1px solid rgba(16, 185, 129, 0.2); border-radius: 4px;">
              <div style="font-family: var(--font-mono); font-size: 9px; font-weight: 700; color: #34d399; margin-bottom: 4px;">EXTERNAL GOOGLE CALENDAR EVENTS (${day.calendar_events.length})</div>
              <div style="display: flex; flex-wrap: wrap; gap: 6px;">
                ${day.calendar_events.map((ev) => `
                  <span style="font-family: var(--font-mono); font-size: 10px; color: var(--text-primary); background: rgba(255,255,255,0.03); padding: 2px 6px; border-radius: 3px;">
                    ${ev.is_all_day ? "All Day" : `${this.escapeHtml(ev.start_time || "")}-${this.escapeHtml(ev.end_time || "")}`} ${this.escapeHtml(ev.summary || "")}
                  </span>
                `).join("")}
              </div>
            </div>
          ` : ""}
        </div>
      `;
    }

    // 3. Gym Protocol
    let gymHtml = "";
    if (day.gym_routine) {
      const g = day.gym_routine;
      const exercises = g.exercises || [];
      gymHtml = `
        <div style="margin-bottom: 14px; background: var(--color-rose-subtle); border: 1px solid var(--color-rose-border); border-radius: 6px; padding: 12px;">
          <div class="card-label" style="color: var(--color-rose); font-weight: 700; margin-bottom: 6px;">STRUCTURED HYPERTROPHY PROTOCOL</div>
          <div style="font-size: 12px; font-weight: 600; color: var(--text-primary); margin-bottom: 6px;">
            ${this.escapeHtml(g.name)}
          </div>
          ${exercises.length > 0 ? `
            <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 6px;">
              ${exercises
                .map((ex) => `
                  <div style="font-size: 11px; padding: 4px 8px; background: var(--bg-surface); border-radius: 3px; border: 1px solid var(--border-hairline);">
                    <span style="font-weight: 600; color: var(--text-primary);">${this.escapeHtml(ex.name)}</span>
                    <span style="font-family: var(--font-mono); font-size: 9px; color: var(--text-tertiary); margin-left: 4px;">${this.escapeHtml(ex.sets || "")}</span>
                  </div>
                `)
                .join("")}
            </div>
          ` : ""}
        </div>
      `;
    }

    // 4. Scheduled Tasks & Kill Items
    const tasks = day.tasks || [];
    const killItems = day.kill_list_items || [];
    let itemsHtml = "";
    if (tasks.length > 0 || killItems.length > 0) {
      itemsHtml = `
        <div style="margin-bottom: 10px;">
          <div class="card-label" style="margin-bottom: 6px;">SCHEDULED TASKS &amp; KILL ITEMS (${tasks.length + killItems.length})</div>
          <div style="display: flex; flex-direction: column; gap: 4px;">
            ${killItems
              .map((k) => `
                <div style="font-size: 11px; padding: 6px 10px; background: rgba(196,181,253,0.06); border: 1px solid rgba(196,181,253,0.18); border-radius: 4px; display: flex; align-items: center; justify-content: space-between;">
                  <span><strong>[${this.escapeHtml(k.category)}]</strong> ${this.escapeHtml(k.title)}</span>
                  <span class="mono-chip lavender" style="font-size: 8px;">Kill Item</span>
                </div>
              `)
              .join("")}
            ${tasks
              .map((t) => `
                <div style="font-size: 11px; padding: 6px 10px; background: rgba(255,255,255,0.02); border: 1px solid var(--border-hairline); border-radius: 4px; display: flex; align-items: center; justify-content: space-between;">
                  <span>${this.escapeHtml(t.title)}</span>
                  <span style="font-family: var(--font-mono); font-size: 9px; color: var(--text-tertiary);">${this.escapeHtml(t.category || "Task")}</span>
                </div>
              `)
              .join("")}
          </div>
        </div>
      `;
    }

    content.innerHTML = bannerHtml + blocksHtml + gymHtml + itemsHtml;
  },

  closeDetailedScheduleModal() {
    const modal = document.getElementById("detailedScheduleModal");
    if (modal) modal.classList.remove("open");
  },

  renderRadar() {
    const hwContainer = document.getElementById("dashHomeworkList");
    const examContainer = document.getElementById("dashExamsList");
    const radar = this.data.radar || {};

    const hwItems = radar.homework || [];
    const examItems = radar.exams || [];

    if (hwContainer) {
      if (hwItems.length === 0) {
        hwContainer.innerHTML = `<div style="font-size: 11px; color: var(--text-tertiary); padding: 6px 0;">All assignments cleared.</div>`;
      } else {
        hwContainer.innerHTML = hwItems
          .map((h) => {
            let dueBadge = `${h.due_date}`;
            if (h.days_left === 0) dueBadge = "Today";
            else if (h.days_left === 1) dueBadge = "Tomorrow";
            else if (h.days_left < 0) dueBadge = `${Math.abs(h.days_left)}d overdue`;
            else dueBadge = `in ${h.days_left}d`;

            const isOverdue = h.days_left < 0;

            return `
              <div class="radar-card-item" style="display: flex; justify-content: space-between; align-items: flex-start; background: var(--bg-surface-elevated); border: 1px solid var(--border-hairline); border-radius: var(--radius-sm); padding: 7px 10px; gap: 8px;">
                <div class="radar-card-content" style="display: flex; flex-direction: column; gap: 2px; flex: 1; min-width: 0;">
                  <span style="font-size: 10px; font-family: var(--font-mono); color: var(--accent-purple-light); font-weight: 700;">[${this.escapeHtml(h.subject)}]</span>
                  <span class="radar-card-title" style="font-size: 12px; color: var(--text-primary); line-height: 1.35; word-break: break-word;">${this.escapeHtml(h.title)}</span>
                </div>
                <span class="key-pill radar-card-badge" style="font-size: 9px; flex-shrink: 0; margin-top: 1px; ${isOverdue ? "border-color: #ef4444; color: #ef4444;" : ""}">${dueBadge}</span>
              </div>
            `;
          })
          .join("");
      }
    }

    if (examContainer) {
      if (examItems.length === 0) {
        examContainer.innerHTML = `<div style="font-size: 11px; color: var(--text-tertiary); padding: 6px 0;">No upcoming tests scheduled.</div>`;
      } else {
        examContainer.innerHTML = examItems
          .map((e) => {
            let countdown = `${e.days_left}d left`;
            if (e.days_left === 0) countdown = "TODAY";
            else if (e.days_left === 1) countdown = "TOMORROW";

            return `
              <div class="radar-card-item" style="display: flex; justify-content: space-between; align-items: flex-start; background: var(--bg-surface-elevated); border: 1px solid var(--border-hairline); border-radius: var(--radius-sm); padding: 7px 10px; gap: 8px;">
                <div class="radar-card-content" style="display: flex; flex-direction: column; gap: 2px; flex: 1; min-width: 0;">
                  <span style="font-size: 10px; font-family: var(--font-mono); color: var(--accent-purple-light); font-weight: 700;">[${this.escapeHtml(e.subject)}]</span>
                  <span class="radar-card-title" style="font-size: 12px; color: var(--text-primary); line-height: 1.35; word-break: break-word;">${this.escapeHtml(e.title)}</span>
                </div>
                <span class="key-pill radar-card-badge" style="font-size: 9px; flex-shrink: 0; margin-top: 1px; color: var(--accent-purple-light);">${countdown}</span>
              </div>
            `;
          })
          .join("");
      }
    }
  },

  async renderJetBrains() {
    const card = document.getElementById("dashJetBrainsCard");
    if (!card) return;

    let jb = null;
    try {
      if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.get_jetbrains_tracker === "function") {
        jb = await window.pywebview.api.get_jetbrains_tracker();
      }
    } catch (e) {
      console.warn("[Dashboard] get_jetbrains_tracker notice:", e.message);
    }
    if (!jb) return;

    this.jbData = jb;

    const badge = document.getElementById("jbStatusBadge");
    if (badge) {
      if (jb.status === "active") {
        badge.textContent = "ACTIVE CONTEST";
        badge.className = "mono-chip optimal";
      } else {
        badge.textContent = "WAITING ADMIN";
        badge.className = "mono-chip";
      }
    }

    const backlogBadge = document.getElementById("jbBacklogBadge");
    if (backlogBadge) {
      const behind = parseInt(jb.topics_behind || 0, 10);
      if (behind > 0) {
        backlogBadge.style.display = "inline-flex";
        backlogBadge.textContent = `${behind} TOPIC${behind === 1 ? "" : "S"} BEHIND • 1H+/WK ALLOCATED`;
        backlogBadge.title = `${behind} topics behind on JetBrains Youth Coding Club. Dedicated 75m Friday session (15:45-17:00) allocated.`;
      } else {
        backlogBadge.style.display = "none";
      }
    }

    const catchupBtn = document.getElementById("jbCatchupTopicBtn");
    if (catchupBtn) {
      const behind = parseInt(jb.topics_behind || 0, 10);
      catchupBtn.style.display = behind > 0 ? "inline-flex" : "none";
    }

    const notesEl = document.getElementById("jbTopicNotes");
    if (notesEl) {
      const behind = parseInt(jb.topics_behind || 0, 10);
      const behindNotice = behind > 0 
        ? `<div style="margin-top: 4px; color: var(--color-rose, #ef4444); font-weight: 600;">[Backlog: ${behind} topics behind • Friday 15:45 (75m) + weekend buffer allocated in Week Plan]</div>` 
        : "";
      notesEl.innerHTML = `Rule: New topic every Thursday (2-week solve window). Advance to Sem 2 requires: <strong style="color: var(--text-primary);">≥50% solved problems</strong> + <strong style="color: var(--text-primary);">1 TA Solution Interview</strong>.${behindNotice}`;
    }

    const countdown = document.getElementById("jbDeadlineCountdown");
    if (countdown) {
      if (jb.penalty_active) {
        countdown.textContent = "LATE (40% penalty)";
        countdown.style.color = "var(--color-rose, #ef4444)";
      } else if (jb.days_left !== undefined) {
        countdown.textContent = `T-${jb.days_left}d (40% penalty)`;
        countdown.style.color = "var(--accent-lavender)";
      }
    }

    const titleEl = document.getElementById("jbContestTitle");
    if (titleEl && jb.current_contest) {
      titleEl.textContent = `${jb.current_contest}: ${jb.current_topic || "Codeforces Round"}`;
    }

    const groupEl = document.getElementById("jbGroupLabel");
    if (groupEl && jb.group_name) {
      groupEl.textContent = jb.group_name;
    }

    const progLabel = document.getElementById("jbProblemsProgressLabel");
    if (progLabel) {
      progLabel.textContent = `Problems Solved: ${jb.problems_solved || 0} / ${jb.problems_total || 6} (${jb.progress_percentage || 0}%)`;
    }

    const targetLabel = document.getElementById("jbTargetLabel");
    if (targetLabel) {
      targetLabel.textContent = `Pass Quota: ≥ ${jb.pass_threshold_problems || 3} / ${jb.problems_total || 6}`;
      targetLabel.style.color = jb.meets_problem_quota ? "#10b981" : "var(--accent-lavender)";
    }

    const pBar = document.getElementById("jbProgressBar");
    if (pBar) {
      const pct = Math.min(100, jb.progress_percentage || 0);
      pBar.style.width = `${pct}%`;
      pBar.style.background = jb.meets_problem_quota ? "#10b981" : "var(--accent-lavender)";
    }

    const ivBtn = document.getElementById("jbInterviewBtn");
    const ivIcon = document.getElementById("jbInterviewIcon");
    if (ivBtn && ivIcon) {
      if (jb.interview_completed) {
        ivIcon.textContent = "✓";
        ivBtn.style.borderColor = "#10b981";
        ivBtn.style.color = "#10b981";
        ivBtn.title = "TA Solution Interview Completed";
      } else {
        ivIcon.textContent = "○";
        ivBtn.style.borderColor = "var(--border-hairline)";
        ivBtn.style.color = "var(--text-secondary)";
        ivBtn.title = "TA Solution Interview Pending";
      }
    }

    const approveBtn = document.getElementById("jbApproveBtn");
    if (approveBtn) {
      if (jb.status === "active") {
        approveBtn.style.display = "none";
      } else {
        approveBtn.style.display = "inline-flex";
      }
    }

    const cfLink = document.getElementById("jbCodeforcesLink");
    if (cfLink && jb.codeforces_url) {
      cfLink.href = jb.codeforces_url;
    }
  },

  async adjustJetBrainsSolved(delta) {
    if (!this.jbData) return;
    const current = parseInt(this.jbData.problems_solved || 0, 10);
    const nextCount = Math.max(0, current + delta);
    try {
      if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.set_jetbrains_problems_solved === "function") {
        await window.pywebview.api.set_jetbrains_problems_solved(nextCount);
        await this.renderJetBrains();
      }
    } catch (e) {
      console.error("Error updating JetBrains solved count:", e);
    }
  },

  async adjustJetBrainsBacklog(delta) {
    if (!this.jbData) return;
    const current = parseInt(this.jbData.topics_behind || 0, 10);
    const nextCount = Math.max(0, current + delta);
    try {
      if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.set_jetbrains_topics_behind === "function") {
        await window.pywebview.api.set_jetbrains_topics_behind(nextCount);
        await this.renderJetBrains();
      }
    } catch (e) {
      console.error("Error updating JetBrains topics behind count:", e);
    }
  },

  async toggleJetBrainsInterview() {
    if (!this.jbData) return;
    const current = Boolean(this.jbData.interview_completed);
    try {
      if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.toggle_jetbrains_interview === "function") {
        await window.pywebview.api.toggle_jetbrains_interview(!current);
        await this.renderJetBrains();
      }
    } catch (e) {
      console.error("Error toggling JetBrains interview:", e);
    }
  },

  async promptApproveJetBrains() {
    const groupName = window.prompt("Enter your JetBrains Greek Letter Group name (e.g. 'Omega Group'):", (this.jbData && this.jbData.group_name) || "Omega Group");
    if (!groupName) return;
    const taName = window.prompt("Enter your assigned TA name (optional):", (this.jbData && this.jbData.ta_name) || "TA");
    try {
      if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.approve_jetbrains_admin === "function") {
        await window.pywebview.api.approve_jetbrains_admin(groupName.trim(), (taName || "").trim());
        await this.renderJetBrains();
      }
    } catch (e) {
      console.error("Error approving JetBrains group:", e);
    }
  },

  escapeHtml(str) {
    if (!str) return "";
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  },
};
