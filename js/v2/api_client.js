/**
 * Harness vNext REST API Client (/api/v2/* + /api/metro)
 * Zero-dependency fetch wrapper with X-Harness-Key auth and toast error propagation.
 */
(function (global) {
  "use strict";

  const BASE = "/api/v2";

  function getApiKey() {
    try {
      return (global.localStorage && global.localStorage.getItem("harness_api_key")) || "";
    } catch (_) {
      return "";
    }
  }

  function notifyToast(message, durationMs = 2800) {
    if (global.HarnessApp && typeof global.HarnessApp.showToast === "function") {
      global.HarnessApp.showToast(message, durationMs);
    }
  }

  function buildQuery(params) {
    const entries = Object.entries(params || {}).filter(
      ([, v]) => v !== undefined && v !== null && String(v).trim() !== ""
    );
    if (!entries.length) return "";
    const qs = entries
      .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`)
      .join("&");
    return `?${qs}`;
  }

  async function fetchJson(url, options = {}) {
    const { method = "GET", body, silent = false, headers: extraHeaders = {} } = options;
    const headers = { Accept: "application/json", ...extraHeaders };
    const apiKey = getApiKey().trim();
    if (apiKey) {
      headers["X-Harness-Key"] = apiKey;
    }

    const fetchOpts = { method, headers };
    if (body !== undefined) {
      headers["Content-Type"] = "application/json";
      fetchOpts.body = JSON.stringify(body);
    }

    let response;
    let payload = null;
    try {
      response = await fetch(url, fetchOpts);
      const text = await response.text();
      payload = text ? JSON.parse(text) : null;
    } catch (networkErr) {
      const err = new Error(networkErr.message || "Network request failed");
      if (!silent) notifyToast(`API error: ${err.message}`, 3200);
      throw err;
    }

    if (!response.ok) {
      const msg = (payload && (payload.error || payload.message)) || `HTTP ${response.status}`;
      const err = new Error(msg);
      err.status = response.status;
      err.payload = payload;
      if (!silent) notifyToast(msg, 3200);
      throw err;
    }

    return payload;
  }

  function request(path, options = {}) {
    return fetchJson(`${BASE}${path}`, options);
  }

  const HarnessAPIv2 = {
    request,
    notifyToast,

    // Today & Week Planner
    getToday(date, opts) {
      return request(`/today${buildQuery({ date })}`, opts);
    },
    getWeek(date, opts) {
      return request(`/week${buildQuery({ date })}`, opts);
    },
    setDayOverride(payload, opts) {
      return request("/day-override", { ...opts, method: "POST", body: payload || {} });
    },
    clearDayOverride(date, opts) {
      return request("/day-override", { ...opts, method: "POST", body: { date, clear: true } });
    },
    setFocusExam(date, examId, opts) {
      return request("/focus-exam", {
        ...opts,
        method: "POST",
        body: { date, exam_id: examId ?? null },
      });
    },

    // Weekly Anchors
    getAnchors(weekday, opts) {
      return request(`/anchors${buildQuery({ weekday })}`, opts);
    },
    saveAnchor(anchor, opts) {
      return request("/anchors", { ...opts, method: "POST", body: anchor || {} });
    },
    deleteAnchor(anchorId, opts) {
      return request(`/anchors/${encodeURIComponent(anchorId)}`, { ...opts, method: "DELETE" });
    },
    resetAnchors(opts) {
      return request("/anchors/reset", { ...opts, method: "POST", body: {} });
    },

    // Weekly Quotas & Study Sessions
    updateQuotaProgress(payload, opts) {
      return request("/quotas/progress", { ...opts, method: "POST", body: payload || {} });
    },
    logStudySession(payload, opts) {
      return request("/study-sessions", { ...opts, method: "POST", body: payload || {} });
    },
    deleteStudySession(sessionId, opts) {
      return request(`/study-sessions/${encodeURIComponent(sessionId)}`, { ...opts, method: "DELETE" });
    },

    // Adherence Heatmap, Exceptions & Triage
    getHeatmap(days = 84, endDate, opts) {
      return request(`/heatmap${buildQuery({ days, end_date: endDate })}`, opts);
    },
    previewException(payload, opts) {
      return request("/exceptions/preview", { ...opts, method: "POST", body: payload || {} });
    },
    applyException(payload, opts) {
      return request("/exceptions/apply", { ...opts, method: "POST", body: payload || {} });
    },
    getTriage(date, opts) {
      return request(`/triage${buildQuery({ date })}`, opts);
    },
    triageExam(examId, payload, opts) {
      return request(`/triage/exam/${encodeURIComponent(examId)}`, {
        ...opts,
        method: "POST",
        body: payload || {},
      });
    },

    // Exams & Vulcan
    getExams(includeCompleted = false, opts) {
      const q = includeCompleted ? buildQuery({ include_completed: "true" }) : "";
      return request(`/exams${q}`, opts);
    },
    createExam(exam, opts) {
      return request("/exams", { ...opts, method: "POST", body: exam || {} });
    },
    updateExam(examId, patch, opts) {
      return request(`/exams/${encodeURIComponent(examId)}`, {
        ...opts,
        method: "PATCH",
        body: patch || {},
      });
    },
    deleteExam(examId, opts) {
      return request(`/exams/${encodeURIComponent(examId)}`, { ...opts, method: "DELETE" });
    },
    syncExams(date, opts) {
      return request("/exams/sync", { ...opts, method: "POST", body: date ? { date } : {} });
    },
    connectVulcan(token, opts) {
      return request("/exams/connect", { ...opts, method: "POST", body: { token } });
    },

    // Catch-Up Debt & JetBrains Club
    getCatchup(status, opts) {
      return request(`/catchup${buildQuery({ status })}`, opts);
    },
    upsertCatchup(item, opts) {
      return request("/catchup", { ...opts, method: "POST", body: item || {} });
    },
    updateCatchup(deficitId, patch, opts) {
      return request(`/catchup/${encodeURIComponent(deficitId)}`, {
        ...opts,
        method: "PATCH",
        body: patch || {},
      });
    },
    deleteCatchup(deficitId, opts) {
      return request(`/catchup/${encodeURIComponent(deficitId)}`, { ...opts, method: "DELETE" });
    },
    updateJetbrainsCatchup(payload, opts) {
      return request("/catchup/jetbrains", { ...opts, method: "POST", body: payload || {} });
    },

    // Honest TUM 2028 Scoreboard & Long Run Metro Roadmap
    getTumScoreboard(date, opts) {
      return request(`/tum${buildQuery({ date })}`, opts);
    },
    updateTum(payload, opts) {
      return request("/tum/update", { ...opts, method: "POST", body: payload || {} });
    },
    getMetro(opts) {
      return fetchJson("/api/metro", opts);
    },
    toggleMetroDeliverable(stationId, deliverableKey, opts) {
      return fetchJson(`/api/metro/${encodeURIComponent(stationId)}/deliverable`, {
        ...opts,
        method: "POST",
        body: { deliverable_key: deliverableKey },
      });
    },
    toggleMetroSidequest(stationId, sidequestId, opts) {
      return fetchJson(`/api/metro/${encodeURIComponent(stationId)}/sidequest`, {
        ...opts,
        method: "POST",
        body: { sidequest_id: sidequestId },
      });
    },
    advanceMetroStation(stationId, passOver = true, opts) {
      return fetchJson(`/api/metro/${encodeURIComponent(stationId)}/advance`, {
        ...opts,
        method: "POST",
        body: { pass_over_unfinished: Boolean(passOver) },
      });
    },
    setMetroStationStatus(stationId, status, opts) {
      return fetchJson(`/api/metro/${encodeURIComponent(stationId)}/status`, {
        ...opts,
        method: "POST",
        body: { status },
      });
    },
  };

  global.HarnessAPIv2 = HarnessAPIv2;
})(typeof window !== "undefined" ? window : globalThis);
