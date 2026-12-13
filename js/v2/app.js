/**
 * Harness Execution OS v3 — Core Router, State Store, Toasts & Keyboard Shortcuts
 */
(function (global) {
  "use strict";

  const VALID_VIEWS = ["hub", "today", "week", "longrun", "logs"];
  const DAY_MODES = [
    { key: "normal", label: "Standard", hint: "Default day capacity" },
    { key: "outing", label: "Outing", hint: "30m light" },
    { key: "party_late", label: "Party/Late", hint: "20m minimal" },
    { key: "compromised", label: "Compromised", hint: "25m low energy" },
    { key: "exam_crunch", label: "Exam Defense", hint: "135m surge" },
    { key: "rest", label: "Recovery", hint: "0m full recovery" },
  ];

  const CATEGORY_META = {
    exam_defense: { label: "Exam Defense", badge: "badge-amber" },
    math_homework: { label: "Math Homework", badge: "badge-indigo" },
    catchup_debt: { label: "Catch-Up Debt", badge: "badge-red" },
    coding_club: { label: "Coding Club", badge: "badge-blue" },
    homework: { label: "Homework", badge: "badge-indigo" },
    german: { label: "German", badge: "badge-emerald" },
    tum: { label: "TUM Horizon", badge: "badge-emerald" },
  };

  function localIsoDate(dateObj = new Date()) {
    const y = dateObj.getFullYear();
    const m = String(dateObj.getMonth() + 1).padStart(2, "0");
    const d = String(dateObj.getDate()).padStart(2, "0");
    return `${y}-${m}-${d}`;
  }

  function parseIsoDate(isoStr) {
    const clean = String(isoStr || localIsoDate()).slice(0, 10);
    const [y, m, d] = clean.split("-").map((n) => parseInt(n, 10));
    return new Date(y, (m || 1) - 1, d || 1, 12, 0, 0);
  }

  function shiftIsoDate(isoStr, deltaDays) {
    const dt = parseIsoDate(isoStr);
    dt.setDate(dt.getDate() + deltaDays);
    return localIsoDate(dt);
  }

  function formatPrettyDate(isoStr) {
    const dt = parseIsoDate(isoStr);
    return dt.toLocaleDateString("en-US", {
      weekday: "short",
      month: "short",
      day: "numeric",
    });
  }

  function formatShortDate(isoStr) {
    const dt = parseIsoDate(isoStr);
    return dt.toLocaleDateString("en-US", { month: "short", day: "numeric" });
  }

  function escapeHtml(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatTimestampShort(iso) {
    if (!iso) return "Never";
    const dt = new Date(iso);
    if (Number.isNaN(dt.getTime())) return String(iso).slice(0, 16);
    return dt.toLocaleString("en-US", {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    });
  }

  function formatCountdown(totalSeconds) {
    const secs = Math.max(0, Math.floor(Number(totalSeconds) || 0));
    const mins = Math.floor(secs / 60);
    const rem = secs % 60;
    return `${String(mins).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
  }

  const state = {
    activeView: "hub",
    selectedDate: localIsoDate(),
    weekDate: localIsoDate(),
    hubPlan: null,
    todayPlan: null,
    weekPlan: null,
    heatmapData: null,
    metroData: null,
    anchors: [],
    examsData: null,
    catchupData: null,
    tumData: null,
    vulcanStatus: null,
    selectedWeekDay: null,
  };

  function showToast(message, durationMs = 2800) {
    const container = document.getElementById("toastContainer");
    if (!container) return;
    const item = document.createElement("div");
    item.className = "toast-item";
    item.textContent = String(message || "");
    container.appendChild(item);
    setTimeout(() => {
      item.remove();
    }, Math.max(1200, durationMs));
  }

  function updateVulcanIndicator(status) {
    if (!status) return;
    state.vulcanStatus = status;

    const btn = document.getElementById("topbarVulcanBtn");
    if (!btn) return;

    let text = "Vulcan · Live";
    if (status.session_expired) {
      text = "Vulcan · Reconnect";
    } else if (status.mode === "demo_tm1") {
      text = "TM1 Demo";
    } else if (status.is_stale) {
      text = "Vulcan · Stale";
    }

    btn.textContent = text;
    btn.classList.toggle("is-warn", Boolean(status.session_expired || status.is_stale));
    btn.title = status.last_synced_at
      ? `Last synced ${formatTimestampShort(status.last_synced_at)}`
      : "Open Logs & Plans";
  }

  function getViewController(viewName) {
    if (viewName === "hub") return global.HarnessHubView;
    if (viewName === "today") return global.HarnessTodayView;
    if (viewName === "week") return global.HarnessWeekView;
    if (viewName === "longrun") return global.HarnessLongRunView || global.HarnessTumView;
    if (viewName === "logs") return global.HarnessLogsView;
    return null;
  }

  function renderFallbackPanel(viewName) {
    const panel = document.querySelector(`[data-view-panel="${viewName}"]`);
    if (!panel || panel.innerHTML.trim() !== "") return;
    const label = viewName === "longrun" ? "Long Run" : "Logs & Plans";
    const phaseNote =
      viewName === "longrun"
        ? "Milestone roadmap and trajectory view will activate here."
        : "Holiday exceptions, triage inbox, and full logs will activate here.";
    panel.innerHTML = `
      <div class="page-header">
        <div class="page-title-group">
          <h1 class="page-title">${escapeHtml(label)}</h1>
          <p class="page-subtitle">${escapeHtml(phaseNote)}</p>
        </div>
        <button type="button" class="btn-elevated" data-jump-view="hub">Back to Hub</button>
      </div>`;
    panel.querySelector("[data-jump-view]")?.addEventListener("click", () => switchView("hub"));
  }

  async function switchView(viewName, opts = {}) {
    const target = VALID_VIEWS.includes(viewName) ? viewName : "hub";
    state.activeView = target;

    try {
      localStorage.setItem("harness_v3_view", target);
    } catch (_) {}

    if (global.location && global.location.hash !== `#${target}`) {
      try {
        history.replaceState(null, "", `#${target}`);
      } catch (_) {
        global.location.hash = `#${target}`;
      }
    }

    document.querySelectorAll(".view-panel").forEach((el) => {
      const isMatch = el.getAttribute("data-view-panel") === target;
      el.classList.toggle("active", isMatch);
      el.hidden = !isMatch;
    });

    document.querySelectorAll(".nav-tab, .mobile-nav-tab").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-view") === target);
    });

    const ctrl = getViewController(target);
    if (ctrl && typeof ctrl.load === "function" && !opts.skipLoad) {
      await ctrl.load();
    }
    if (target === "longrun" || target === "logs") {
      renderFallbackPanel(target);
    }
  }

  async function refreshActiveView() {
    const ctrl = getViewController(state.activeView);
    if (ctrl && typeof ctrl.load === "function") {
      await ctrl.load();
    }
  }

  async function focusExamToday(examId) {
    try {
      const todayIso = localIsoDate();
      state.selectedDate = todayIso;
      const plan = await global.HarnessAPIv2.setFocusExam(todayIso, examId);
      state.todayPlan = plan;
      if (plan.vulcan_status) updateVulcanIndicator(plan.vulcan_status);
      showToast(examId ? "Focused Today on selected test" : "Cleared test focus");
      await switchView("today", { skipLoad: true });
      if (global.HarnessTodayView && typeof global.HarnessTodayView.render === "function") {
        global.HarnessTodayView.render();
      }
    } catch (_) {}
  }

  function openApiKeyModal() {
    const modal = document.getElementById("apiKeyModal");
    const input = document.getElementById("apiKeyInput");
    if (!modal || !input) return;
    try {
      input.value = localStorage.getItem("harness_api_key") || "";
    } catch (_) {
      input.value = "";
    }
    modal.hidden = false;
    input.focus();
  }

  function closeApiKeyModal() {
    const modal = document.getElementById("apiKeyModal");
    if (modal) modal.hidden = true;
  }

  function bindGlobalEvents() {
    document.querySelectorAll("[data-view]").forEach((btn) => {
      btn.addEventListener("click", () => {
        switchView(btn.getAttribute("data-view"));
      });
    });

    const brand = document.querySelector("[data-nav-home]");
    if (brand) {
      brand.addEventListener("click", () => switchView("hub"));
      brand.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          switchView("hub");
        }
      });
    }

    const vulcanBtn = document.getElementById("topbarVulcanBtn");
    if (vulcanBtn) {
      vulcanBtn.addEventListener("click", () => switchView("logs"));
    }

    const btnKey = document.getElementById("btnApiKeyModal");
    const btnCloseKey = document.getElementById("btnCloseApiKeyModal");
    const btnClearKey = document.getElementById("btnClearApiKey");
    const keyForm = document.getElementById("apiKeyForm");
    const keyModal = document.getElementById("apiKeyModal");

    if (btnKey) btnKey.addEventListener("click", openApiKeyModal);
    if (btnCloseKey) btnCloseKey.addEventListener("click", closeApiKeyModal);
    if (keyModal) {
      keyModal.addEventListener("click", (e) => {
        if (e.target === keyModal) closeApiKeyModal();
      });
    }
    if (btnClearKey) {
      btnClearKey.addEventListener("click", () => {
        try {
          localStorage.removeItem("harness_api_key");
        } catch (_) {}
        const inp = document.getElementById("apiKeyInput");
        if (inp) inp.value = "";
        closeApiKeyModal();
        showToast("API key cleared");
      });
    }
    if (keyForm) {
      keyForm.addEventListener("submit", (e) => {
        e.preventDefault();
        const val = (document.getElementById("apiKeyInput")?.value || "").trim();
        try {
          if (val) localStorage.setItem("harness_api_key", val);
          else localStorage.removeItem("harness_api_key");
        } catch (_) {}
        closeApiKeyModal();
        showToast(val ? "API key saved" : "API key removed");
        refreshActiveView();
      });
    }

    const btnHardReload = document.getElementById("btnHardReload");
    if (btnHardReload) {
      btnHardReload.addEventListener("click", () => {
        if (typeof global.forceHardReload === "function") {
          global.forceHardReload();
        } else {
          global.location.reload();
        }
      });
    }

    document.addEventListener("keydown", (e) => {
      const tag = (e.target && e.target.tagName ? e.target.tagName : "").toLowerCase();
      if (tag === "input" || tag === "textarea" || tag === "select" || (e.target && e.target.isContentEditable)) {
        if (e.key === "Escape") closeApiKeyModal();
        return;
      }
      if (e.metaKey || e.ctrlKey || e.altKey) return;

      if (e.key === "1") return switchView("hub");
      if (e.key === "2") return switchView("today");
      if (e.key === "3") return switchView("week");
      if (e.key === "4") return switchView("longrun");
      if (e.key === "5") return switchView("logs");
      if (e.key === "r" || e.key === "R") return refreshActiveView();
      if (e.key === "Escape") return closeApiKeyModal();

      if (state.activeView === "today") {
        if (e.key === "[" || e.key === "ArrowLeft") {
          state.selectedDate = shiftIsoDate(state.selectedDate, -1);
          refreshActiveView();
        } else if (e.key === "]" || e.key === "ArrowRight") {
          state.selectedDate = shiftIsoDate(state.selectedDate, 1);
          refreshActiveView();
        } else if (e.key === "t" || e.key === "T") {
          state.selectedDate = localIsoDate();
          refreshActiveView();
        }
      } else if (state.activeView === "week") {
        if (e.key === "[" || e.key === "ArrowLeft") {
          state.weekDate = shiftIsoDate(state.weekDate, -7);
          refreshActiveView();
        } else if (e.key === "]" || e.key === "ArrowRight") {
          state.weekDate = shiftIsoDate(state.weekDate, 7);
          refreshActiveView();
        } else if (e.key === "t" || e.key === "T") {
          state.weekDate = localIsoDate();
          refreshActiveView();
        }
      }
    });

    if (typeof global.addEventListener === "function") {
      global.addEventListener("hashchange", () => {
        const h = (global.location.hash || "").replace("#", "").trim();
        if (VALID_VIEWS.includes(h) && h !== state.activeView) {
          switchView(h);
        }
      });
    }
  }

  function resolveInitialView() {
    const h = (global.location.hash || "").replace("#", "").trim();
    if (VALID_VIEWS.includes(h)) return h;
    try {
      const saved = localStorage.getItem("harness_v3_view");
      if (VALID_VIEWS.includes(saved)) return saved;
    } catch (_) {}
    return "hub";
  }

  async function init() {
    bindGlobalEvents();
    const initial = resolveInitialView();
    await switchView(initial);
  }

  global.HarnessApp = {
    VALID_VIEWS,
    state,
    DAY_MODES,
    CATEGORY_META,
    localIsoDate,
    shiftIsoDate,
    formatPrettyDate,
    formatShortDate,
    formatTimestampShort,
    formatCountdown,
    escapeHtml,
    showToast,
    updateVulcanIndicator,
    switchView,
    refreshActiveView,
    focusExamToday,
    openApiKeyModal,
    init,
  };

  if (typeof document !== "undefined") {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", init);
    } else {
      init();
    }
  }
})(typeof window !== "undefined" ? window : globalThis);
