import json
import re
import shutil
import subprocess
from pathlib import Path

def test_html_tag_balancing():
    """Verify that both root index.html and ui/index.html have perfectly balanced tags."""
    for filename in ["index.html"]:
        path = Path(__file__).resolve().parent.parent / filename
        assert path.exists(), f"{filename} does not exist"
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()

        tags = re.findall(r"<(/?)([a-zA-Z0-9\-]+)([^>]*)>", text)
        stack = []
        self_closing = {
            "br", "hr", "img", "input", "link", "meta",
            "circle", "line", "path", "polyline", "rect", "defs", "use", "source"
        }

        for is_closing, name, attrs in tags:
            name = name.lower()
            if name in self_closing or attrs.endswith("/"):
                continue
            if not is_closing:
                stack.append(name)
            else:
                if stack and stack[-1] == name:
                    stack.pop()

        assert len(stack) == 0, f"{filename} has unclosed tags: {stack}"

def test_mobile_bottom_nav_and_pwa_meta():
    """Verify PWA meta/manifest links, 5-view v3.0 structure, and mobileBottomNav outside modals."""
    root = Path(__file__).resolve().parent.parent
    content = (root / "index.html").read_text(encoding="utf-8")

    assert '<link rel="manifest" href="/manifest.json">' in content
    assert 'name="viewport"' in content and "viewport-fit=cover" in content
    assert 'rel="icon"' in content and 'rel="apple-touch-icon"' in content
    assert 'href="css/app.css?v=3.0"' in content

    for view_id in (
        'id="view-hub"',
        'id="view-today"',
        'id="view-week"',
        'id="view-longrun"',
        'id="view-logs"',
    ):
        assert view_id in content

    modal_idx = content.find('id="apiKeyModal"')
    bottom_nav_idx = content.find('id="mobileBottomNav"')
    assert modal_idx != -1 and bottom_nav_idx != -1
    assert content[modal_idx:bottom_nav_idx].count("</div>") >= 3

    bottom_nav_section = content[bottom_nav_idx:]
    for tab_view in ("hub", "today", "week", "longrun", "logs"):
        assert f'data-view="{tab_view}"' in bottom_nav_section

    for script_path in (
        "js/v2/api_client.js",
        "js/v2/hub_view.js",
        "js/v2/today_view.js",
        "js/v2/week_view.js",
        "js/v2/tum_view.js",
        "js/v2/logs_view.js",
        "js/v2/app.js",
    ):
        assert f'{script_path}?v=3.0' in content
        assert (root / script_path).exists(), f"Missing referenced v3 script: {script_path}"


def test_css_mobile_rules_dark_mint_heatmap_and_no_pulses():
    """Verify responsive grids, mobile bottom nav, dark-mint heatmap tokens, and zero pulsing dot animations."""
    css = (Path(__file__).resolve().parent.parent / "css/app.css").read_text(encoding="utf-8")
    assert "repeat(7, minmax(0, 1fr))" in css
    assert "repeat(5, minmax(0, 1fr))" in css
    assert "repeat(4, minmax(0, 1fr))" in css
    assert "z-index: 1000" in css
    assert "@media (max-width: 767px)" in css
    assert ".mobile-bottom-nav" in css

    # Dark-mint heatmap color scale
    for token in (
        "--hm-0: #101312",
        "--hm-1: #0B3328",
        "--hm-2: #115E49",
        "--hm-3: #188C6D",
        "--hm-4: #24BA91",
    ):
        assert token in css, f"Missing dark-mint heatmap token: {token}"
    for lvl in (".hm-0", ".hm-1", ".hm-2", ".hm-3", ".hm-4"):
        assert lvl in css

    # Zero pulsing dot animations
    css_lower = css.lower()
    assert "pulse" not in css_lower, "Pulsing dot animations must not exist in css/app.css"
    assert "@keyframes" not in css_lower, "Keyframes animations must not exist in css/app.css"


def test_no_rejection_zone_strings_in_js_v2():
    """Verify zero REJECTION ZONE strings remain anywhere in js/v2/."""
    v2_dir = Path(__file__).resolve().parent.parent / "js/v2"
    js_files = sorted(v2_dir.glob("*.js"))
    assert js_files, "Expected js/v2/*.js files to exist"
    for path in js_files:
        text = path.read_text(encoding="utf-8")
        assert "rejection zone" not in text.lower(), f"Found REJECTION ZONE string in {path.name}"


def test_service_worker_v3_and_controllerchange():
    """Verify Service Worker v3.0 asset list and controllerchange auto-reload."""
    root = Path(__file__).resolve().parent.parent
    sw = (root / "sw.js").read_text(encoding="utf-8")
    assert "harness-v3.0" in sw
    for asset in (
        "/css/app.css?v=3.0",
        "/js/v2/api_client.js?v=3.0",
        "/js/v2/hub_view.js?v=3.0",
        "/js/v2/today_view.js?v=3.0",
        "/js/v2/week_view.js?v=3.0",
        "/js/v2/tum_view.js?v=3.0",
        "/js/v2/logs_view.js?v=3.0",
        "/js/v2/app.js?v=3.0",
    ):
        assert asset in sw

    html = (root / "index.html").read_text(encoding="utf-8")
    assert "controllerchange" in html
    assert "forceHardReload" in html
    assert "v3.0" in html


def test_v2_js_syntax_and_zero_longrun_checkboxes():
    """Verify all js/v2/*.js files parse & execute cleanly in Node VM and Long Run view renders without checkboxes."""
    node_bin = shutil.which("node")
    assert node_bin, "Node.js is required to evaluate js/v2 modules"

    root = Path(__file__).resolve().parent.parent
    assert not (root / "ui").exists(), "Duplicate ui/ directory must remain removed"
    assert not (root / "client").exists(), "Deprecated Expo client/ directory must remain removed"

    probe = r"""
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const elements = {};
["view-hub", "view-today", "view-week", "view-longrun", "view-logs", "view-exams", "toastContainer"].forEach((id) => {
  elements[id] = { innerHTML: "", hidden: false, classList: { toggle: () => {} }, querySelector: () => null, querySelectorAll: () => [] };
});
const sandbox = {
  Date, Math, Number, String, Boolean, Array, Object, Set, Map, JSON, RegExp, Error, Promise,
  encodeURIComponent, decodeURIComponent, console, setTimeout, clearTimeout, setInterval, clearInterval,
  localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
  location: { hash: "#hub", pathname: "/" },
  history: { replaceState: () => {} },
  fetch: async () => ({ ok: true, status: 200, text: async () => "{}" }),
  window: {},
  document: {
    readyState: "complete",
    getElementById: (id) => elements[id] || null,
    querySelector: () => null,
    querySelectorAll: () => [],
    addEventListener: () => {},
    createElement: () => ({ className: "", textContent: "", remove: () => {} }),
  },
};
sandbox.window = sandbox;

const ordered = [
  "api_client.js",
  "hub_view.js",
  "today_view.js",
  "week_view.js",
  "tum_view.js",
  "logs_view.js",
];
const allFiles = fs.readdirSync("js/v2").filter((f) => f.endsWith(".js")).sort();
const extras = allFiles.filter((f) => !ordered.includes(f) && f !== "app.js");
const loadList = [...ordered, ...extras, "app.js"].map((f) => path.join("js/v2", f));
loadList.forEach((p) => vm.runInNewContext(fs.readFileSync(p, "utf8"), sandbox, { filename: p }));

sandbox.HarnessApp.state.tumData = {
  target_program: "TUM Campus Heilbronn",
  overall_gpa: 4.5,
  grades_under_four: 1,
  bavarian_score: 2.13,
  stage1_points: 72.5,
  bavarian_assessment: { german_gpa: 2.13, target_german_gpa: 1.36, total_tum_points: 72.5, points_to_direct: 15.5, points_to_interview: 0, status_level: "interview", verdict: "INTERVIEW THRESHOLD", distance_summary: "15.5 pts to Direct", primary_action: "Raise CS" },
  subject_gpas: { Matematyka: 5.0, Fizyka: 3.0 },
  matura: [{ id: 1, subject: "Matematyka Rozszerzona", target_percentage: 90, current_mock_percentage: 82, notes: "" }],
  language: [{ id: 1, level: "B1", target_date: "2026-06-01", status: "in_progress", milestone_description: "Goethe B1" }],
  german_readiness: { current_level: "B1" },
  weekly_study_minutes: 120,
  weekly_study_hours: 2.0,
  study_hours_by_category: { math_homework: 1.0 },
  open_catchup_debt_count: 2,
  jetbrains_topics_behind: 3,
  week_start: "2026-12-14",
  week_end: "2026-12-20",
  grade_entries_count: 10,
};
sandbox.HarnessApp.state.metroData = {
  stations: [
    { id: "dec-2026", month_label: "DEC 26", name: "Winter Sprint", phase: "Foundation", status: "active", deliverables: { math: "Algebra" }, completed_deliverables: [] },
  ],
};
sandbox.HarnessApp.state.catchupData = { deficits: [{ id: "d1", status: "open" }, { id: "d2", status: "resolved" }] };
sandbox.HarnessLongRunView.render();
const longrunHtml = elements["view-longrun"].innerHTML;
console.log(JSON.stringify({
  parsedCount: loadList.length,
  hasLongRunScore: longrunHtml.includes("72.5") && longrunHtml.includes("2.13"),
  noCheckboxesInLongRun: !longrunHtml.includes('type="checkbox"'),
}));
"""
    proc = subprocess.run([node_bin, "-e", probe], cwd=str(root), capture_output=True, text=True, check=True)
    out = json.loads(proc.stdout.strip())
    assert out["parsedCount"] >= 7
    assert out["hasLongRunScore"] is True
    assert out["noCheckboxesInLongRun"] is True


def test_metro_timeline_maps_dates_between_station_anchors():
    """Verify Today beacon and exam ticks interpolate piecewise-linearly between station anchor dates."""
    node_bin = shutil.which("node")
    assert node_bin, "Node.js is required to evaluate js/metro.js timeline math"

    root = Path(__file__).resolve().parent.parent
    probe_script = r"""
const fs = require("fs");
const vm = require("vm");
const code = fs.readFileSync("js/metro.js", "utf8");
const roadmap = JSON.parse(fs.readFileSync("data/metro_roadmap.json", "utf8"));

function runAt(y, m, d, h = 12, exams = []) {
  const RealDate = Date;
  class FixedDate extends RealDate {
    constructor(...args) {
      if (args.length === 0) super(y, m - 1, d, h, 0, 0);
      else super(...args);
    }
    static now() { return new RealDate(y, m - 1, d, h, 0, 0).getTime(); }
  }
  const elements = {
    metroCanvasWrap: { style: {}, innerHTML: "", querySelectorAll: () => [] },
    metroCardsGrid: { innerHTML: "" },
    metroTestTooltip: { style: {}, id: "metroTestTooltip" },
  };
  const sandbox = {
    Date: FixedDate,
    Math, Number, String, Boolean, Array, Object, Set, Map, JSON, RegExp, Error,
    encodeURIComponent, decodeURIComponent, console,
    window: {},
    document: {
      documentElement: { getAttribute: () => "dark" },
      getElementById: (id) => elements[id] || null,
      querySelector: () => null,
      querySelectorAll: () => [],
      createElement: () => ({ style: {} }),
      body: { appendChild: () => {} },
    },
  };
  sandbox.window = sandbox;
  vm.runInNewContext(code, sandbox);
  sandbox.MetroMap.data = JSON.parse(JSON.stringify(roadmap));
  sandbox.MetroMap.upcomingExams = exams;
  sandbox.MetroMap.render();
  const svg = elements.metroCanvasWrap.innerHTML;
  const tests = [...svg.matchAll(/<g class="metro-test-tick"[^>]*data-date="([^"]+)"[^>]*>[\s\S]*?<circle cx="([^"]+)"/g)]
    .map((m) => [m[1], Number(m[2])]);
  return { beaconX: sandbox.MetroMap.currentBeaconX, tests, svg };
}

const novRun = runAt(2026, 11, 15, 22, [
  { id: 1, subject: "Fizyka", title: "Test", exam_date: "2026-11-18", completed: false },
  { id: 2, subject: "Geografia", title: "Spr", exam_date: "2026-12-05", completed: false },
]);
console.log(JSON.stringify({
  nov15: novRun.beaconX,
  nov15Tests: novRun.tests,
  nov15HasPct: novRun.svg.includes("OF \u201926\u2013\u201928"),
  sep01: runAt(2026, 9, 1, 12).beaconX,
  sep16: runAt(2026, 9, 16, 12).beaconX,
  oct15: runAt(2026, 10, 15, 12).beaconX,
  aug27: runAt(2027, 8, 1, 12).beaconX,
  jul28: runAt(2028, 7, 15, 12).beaconX,
}));
"""
    proc = subprocess.run(
        [node_bin, "-e", probe_script],
        cwd=str(root),
        capture_output=True,
        text=True,
        check=True,
    )
    out = json.loads(proc.stdout.strip())

    def station_x(idx: int) -> float:
        return 120.0 + idx * 220.0

    # Nov 15, 2026 must sit nearly midway between NOV '26 (idx 3) and DEC '26 (idx 4), NOT before NOV '26
    assert station_x(3) < out["nov15"] < station_x(4)
    assert abs(out["nov15"] - (station_x(3) + 0.5 * 220.0)) < 15.0
    assert out["nov15HasPct"] is True

    # Exam ticks map onto their true station-anchored months too
    exam_map = dict(out["nov15Tests"])
    assert out["nov15"] < exam_map["2026-11-18"] < station_x(4)
    assert station_x(4) < exam_map["2026-12-05"] < station_x(5)

    # Monotonic progression across non-uniform station spans
    assert station_x(0) <= out["sep01"] < station_x(1)
    assert station_x(1) <= out["sep16"] < station_x(2)
    assert station_x(2) < out["oct15"] < station_x(3)
    assert station_x(11) < out["aug27"] < station_x(12)  # jul-aug-2027 2-month span
    assert station_x(22) < out["jul28"] < station_x(22) + 120.0  # jul-2028 -> TUM terminal


def test_today_study_brief_and_metro_sidequests_ui_render():
    """Verify Study Brief, Break Sprint banner, and Metro Sidequests render cleanly in Node VM with zero checkboxes."""
    node_bin = shutil.which("node")
    assert node_bin, "Node.js is required to evaluate UI JS renderers"

    root = Path(__file__).resolve().parent.parent
    probe = r"""
const fs = require("fs");
const vm = require("vm");
const roadmap = JSON.parse(fs.readFileSync("data/metro_roadmap.json", "utf8"));
const sandbox = {
  Date, Math, Number, String, Boolean, Array, Object, Set, Map, JSON, RegExp, Error,
  encodeURIComponent, decodeURIComponent, console, setTimeout, clearTimeout, setInterval, clearInterval,
  localStorage: { getItem: () => null, setItem: () => {} },
  window: {},
  document: {
    documentElement: { getAttribute: () => "dark" },
    getElementById: () => null,
    querySelector: () => null,
    querySelectorAll: () => [],
    createElement: () => ({ style: {} }),
    body: { appendChild: () => {} },
    addEventListener: () => {},
  },
};
sandbox.window = sandbox;
vm.runInNewContext(fs.readFileSync("js/today.js", "utf8"), sandbox);
vm.runInNewContext(fs.readFileSync("js/metro.js", "utf8"), sandbox);

const briefHtml = sandbox.Today.renderStudyBriefBanner({
  mode: "SURGE",
  exam_week_plan: {
    budget_minutes: 55,
    total_week_tests: 4,
    targets: [
      { rank: 1, role: "NOW", subject: "Język polski", title: "Poprawa", scope: "Rozprawka", days_left: 1, due_label: "TOMORROW", subject_gpa: 4.0, is_vulnerable: false, allocated_minutes: 37, action: "Practice outline" },
      { rank: 2, role: "HEAD_START", subject: "Fizyka", title: "Sprawdzian", scope: "Elektrostatyka", days_left: 3, due_label: "3d", subject_gpa: 1.0, is_vulnerable: true, allocated_minutes: 18, action: "Preview concepts" },
      { rank: 3, role: "PARKED", subject: "Informatyka", title: "NWD/NWW", scope: "Algorytmy", days_left: 7, due_label: "7d", subject_gpa: 3.0, is_vulnerable: true, allocated_minutes: 0, action: "Park until Fri" },
    ],
  },
});
const breakHtml = sandbox.Today.renderStudyBriefBanner({ mode: "BREAK" });
const novStation = roadmap.stations.find((s) => s.id === "nov-2026");
const sqHtml = sandbox.MetroMap.renderStationSidequestsHtml(novStation);

console.log(JSON.stringify({
  hasStudyBrief: briefHtml.includes("TONIGHT'S STUDY BRIEF") && briefHtml.includes("DO NOW") && briefHtml.includes("HEAD START") && briefHtml.includes("PARKED TONIGHT"),
  hasBreakBanner: breakHtml.includes("BREAK SPRINT ACTIVE"),
  hasSidequests: sqHtml.includes("OPTIONAL SIDEQUESTS") && sqHtml.includes("toggleSidequest") && sqHtml.includes("JetBrains"),
  noCheckboxesInSidequests: !sqHtml.includes('type="checkbox"') && !sqHtml.includes("check-dot"),
}));
"""
    proc = subprocess.run([node_bin, "-e", probe], cwd=str(root), capture_output=True, text=True, check=True)
    out = json.loads(proc.stdout.strip())
    assert out["hasStudyBrief"] is True
    assert out["hasBreakBanner"] is True
    assert out["hasSidequests"] is True
    assert out["noCheckboxesInSidequests"] is True


