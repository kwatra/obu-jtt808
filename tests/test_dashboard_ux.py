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
            "mode-live", "mode-playback", "fleet-sort", "fleet-order",
            "auto-sync", "fit-view", "replay-reset", "preview-notice",
            "range-start-time", "range-end-time", "replay-cursor",
            "selection-all", "selection-none", "selection-summary", "report-dialog", "diagnostics-dialog", "events-dialog",
        }.issubset(controls.ids))
        source = html.read_text(encoding="utf-8")
        self.assertIn('class="skip" href="#workspace"', source)
        self.assertIn('id="workspace" tabindex="-1"', source)
        self.assertIn('id="auto-sync" type="checkbox" checked', source)
        self.assertIn('id="preview-notice" class="preview-notice" hidden', source)
        self.assertIn('role="region" aria-label="Interactive map', source)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for dashboard JavaScript tests")
    def test_refresh_range_validation_and_playback_controls(self):
        assets = Path(__file__).parents[1] / "jtt808_server" / "dashboard_assets"
        runner = Path(__file__).with_name("dashboard_controls.js")
        result = subprocess.run(
            ["node", str(runner), str(assets), "usability"],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
