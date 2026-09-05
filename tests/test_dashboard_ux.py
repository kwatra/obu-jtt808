from __future__ import annotations

from datetime import datetime, timezone
from html.parser import HTMLParser
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from urllib.request import urlopen

from jtt808_server.config import DashboardConfig
from jtt808_server.dashboard import DashboardServer
from jtt808_server.observability import Metrics
from jtt808_server.storage import SQLiteStore
from tools.preview_dashboard import PreviewQueries, preview_config, seed_preview


class DashboardPreviewTests(unittest.TestCase):
    def test_preview_tiles_are_opt_in_and_have_attribution_and_browser_permission(self):
        for enabled in (False, True):
            with self.subTest(map_tiles=enabled), tempfile.TemporaryDirectory() as temporary:
                store = SQLiteStore(str(Path(temporary) / "demo.sqlite3"))
                store.open()
                config = preview_config(0, map_tiles=enabled)
                self.assertEqual(config.host, "127.0.0.1")
                server = DashboardServer(config, store.path, Metrics(), lambda: (True, {}))
                server.queries = PreviewQueries(store.path, config)
                try:
                    server.start()
                    with urlopen(f"http://127.0.0.1:{server.port}/api/dashboard", timeout=5) as response:
                        result = json.load(response)
                        policy = response.headers["Content-Security-Policy"]
                        self.assertEqual(
                            response.headers["Referrer-Policy"], "strict-origin-when-cross-origin"
                        )
                    self.assertTrue(result["preview"])
                    self.assertEqual(result["map"]["external_tiles_enabled"], enabled)
                    if enabled:
                        self.assertEqual(
                            result["map"]["tile_url"],
                            "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
                        )
                        self.assertIn("OpenStreetMap contributors", result["map"]["tile_attribution"])
                        self.assertEqual(
                            result["map"]["tile_attribution_url"],
                            "https://www.openstreetmap.org/copyright",
                        )
                        self.assertIn("https://tile.openstreetmap.org", policy)
                    else:
                        self.assertEqual(result["map"]["tile_url"], "")
                        self.assertNotIn("https://tile.openstreetmap.org", policy)
                finally:
                    server.stop()
                    store.close()

    def test_preview_uses_synthetic_read_only_snapshots_without_external_tiles(self):
        now = datetime(2026, 9, 5, 8, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as temporary:
            store = SQLiteStore(str(Path(temporary) / "demo.sqlite3"))
            store.open()
            try:
                seed_preview(store, now)
                before = list(store.connection.iterdump())
                result = PreviewQueries(store.path, DashboardConfig()).snapshot(
                    {"limit": ["500"]}, Metrics(), lambda: (True, {"database": "open"}), now=now,
                )
                self.assertTrue(result["preview"])
                self.assertFalse(result["map"]["external_tiles_enabled"])
                self.assertEqual(
                    [item["terminal_id"] for item in result["bus_status"]],
                    [f"{number:012d}" for number in range(1, 5)],
                )
                self.assertTrue(result["bus_status"][2]["latest_location"]["flags"]["stale"])
                self.assertFalse(result["bus_status"][3]["last_ping"]["accepted"])
                self.assertIsNone(result["bus_status"][3]["latest_location"])
                self.assertTrue(all(item["route_number"] is None for item in result["trails"]))
                self.assertGreaterEqual(len(result["trails"]), 6)
                self.assertEqual(list(store.connection.iterdump()), before)
            finally:
                store.close()


class DashboardUsabilityTests(unittest.TestCase):
    def test_combined_dashboard_controls_have_unique_ids(self):
        class Controls(HTMLParser):
            def __init__(self):
                super().__init__()
                self.ids = []

            def handle_starttag(self, tag, attrs):
                for name, value in attrs:
                    if name == "id":
                        self.ids.append(value)

        controls = Controls()
        html = Path(__file__).parents[1] / "jtt808_server" / "dashboard_assets" / "index.html"
        controls.feed(html.read_text(encoding="utf-8"))
        self.assertEqual(len(controls.ids), len(set(controls.ids)))
        self.assertTrue({
            "live-mode", "playback-mode", "bus-status-sort", "bus-status-direction",
            "auto-refresh-toggle", "fit-map", "reset-playback-range", "preview-banner",
            "playback-start-label", "playback-end-label",
        }.issubset(controls.ids))

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for dashboard JavaScript tests")
    def test_refresh_range_validation_and_playback_controls(self):
        assets = Path(__file__).parents[1] / "jtt808_server" / "dashboard_assets"
        script = r"""
const fs = require("fs");
const vm = require("vm");
const assert = require("assert/strict");
class Element {
  constructor() {
    this.children = [];
    this.listeners = {};
    this.style = {};
    this.value = "";
    this.classList = {toggle() {}, add() {}, remove() {}};
  }
  appendChild(child) { this.children.push(child); }
  replaceChildren() { this.children = []; }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  querySelectorAll() { return []; }
}
const elements = new Map();
const get = id => {
  if (!elements.has(id)) elements.set(id, new Element());
  return elements.get(id);
};
let initialize;
const intervals = [];
const context = {
  Date, Intl, URLSearchParams, console,
  document: {getElementById: get, createElement: () => new Element(),
    addEventListener: (_name, callback) => { initialize = callback; }},
  window: {setInterval: (callback, delay) => { intervals.push({callback, delay}); return intervals.length; },
    clearInterval() {}, setTimeout},
};
vm.createContext(context);
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), context);
const run = code => vm.runInContext(code, context);
run("const requestDashboard = loadDashboard; let loads = 0; loadDashboard = () => { loads += 1; };");
get("auto-refresh-toggle").checked = true;
initialize();
assert.equal(run("loads"), 1);
assert.equal(intervals.filter(item => item.delay === 30000).length, 1);
intervals.find(item => item.delay === 30000).callback();
assert.equal(run("loads"), 2);
get("auto-refresh-toggle").checked = false;
get("auto-refresh-toggle").listeners.change();
assert.equal(get("refresh-status").textContent, "Auto-refresh paused");
run("autoRefreshDashboard()");
assert.equal(run("loads"), 2);
get("auto-refresh-toggle").checked = true;
run("state.liveMode = false; state.playbackTimer = 7; updateRefreshStatus(); autoRefreshDashboard()");
assert.match(get("refresh-status").textContent, /playback stays fixed/);
assert.equal(run("loads"), 3);
assert.equal(run("state.playbackTimer"), 7);
run("stopPlayback(); autoRefreshDashboard()");
assert.equal(run("loads"), 4);
get("details-link").listeners.click();
assert.equal(get("telemetry-panel").open, true);

get("range-filter").value = "custom";
get("from-filter").value = "";
get("to-filter").value = "";
assert.throws(() => run("queryParameters()"), /Choose both/);
get("server-label").textContent = "Server ready";
run("requestDashboard()");
assert.equal(get("server-label").textContent, "Server ready");
assert.match(get("error-banner").textContent, /Choose both/);
get("from-filter").value = "2026-09-05T15:00";
get("to-filter").value = "2026-09-05T14:00";
assert.throws(() => run("queryParameters()"), /earlier/);
get("to-filter").value = "2026-10-07T15:00";
assert.throws(() => run("queryParameters()"), /31 days/);
get("to-filter").value = "2026-09-05T16:00";
assert.equal(run("queryParameters().get('from')"), "2026-09-05T09:30:00.000Z");
get("range-filter").value = "all";
assert.equal(run("queryParameters().has('from')"), false);

run(`
  renderPlaybackFrame = index => { state.playbackIndex = index; };
  preparePlayback([{terminal_id: "000000000001", points: [
    {gps_time:"2026-09-05T08:00:00Z", latitude:12, longitude:77},
    {gps_time:"2026-09-05T08:01:00Z", latitude:12.01, longitude:77.01},
    {gps_time:"2026-09-05T08:02:00Z", latitude:12.02, longitude:77.02},
  ]}], []);
`);
assert.equal(get("fit-map").disabled, false);
assert.match(get("playback-start-label").textContent, /IST/);
assert.equal(get("playback-range-start").ariaValueText, get("playback-start-label").textContent);
get("playback-range-start").value = "1";
get("playback-range-start").listeners.input();
assert.equal(run("state.playbackRangeStart"), 1);
get("reset-playback-range").listeners.click();
assert.equal(run("state.playbackRangeStart"), 0);
assert.equal(run("state.playbackRangeEnd"), 2);
const revision = run("state.viewportRevision");
run("state.liveAutoFit = false");
get("fit-map").listeners.click();
assert.equal(run("state.viewportRevision"), revision + 1);
assert.equal(run("state.liveAutoFit"), true);
run("preparePlayback([], [])");
assert.equal(get("play-route").disabled, true);
assert.equal(get("reset-playback-range").disabled, true);
assert.equal(get("fit-map").disabled, true);
assert.match(get("playback-hint").textContent, /No positioned fixes/);
assert.equal(get("playback-start-label").textContent, "No fixes");
const html = fs.readFileSync(process.argv[2], "utf8");
assert.ok(html.includes('class="skip-link"'));
assert.ok(html.includes('id="auto-refresh-toggle" type="checkbox" checked'));
assert.ok(html.includes('id="preview-banner" class="preview-banner" hidden'));
assert.ok(html.includes('role="region" aria-label="Interactive map'));
"""
        result = subprocess.run(
            ["node", "-e", script, str(assets / "dashboard.js"), str(assets / "index.html")],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
