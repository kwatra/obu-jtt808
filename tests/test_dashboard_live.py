from __future__ import annotations

from dataclasses import replace
from datetime import datetime
import json
from pathlib import Path
import shutil
import subprocess
import unittest
import urllib.request
from unittest.mock import patch

from jtt808_server.dashboard import DashboardServer
from tests.fixtures import TERMINAL_ID
from tests.test_dashboard import DashboardFixture, NOW, SECOND_TERMINAL_ID


class LiveDashboardHttpTests(DashboardFixture):
    def test_repeated_http_snapshots_expose_new_ping_without_inventing_a_fix(self):
        config = replace(self.config, gps_utc_offsets={TERMINAL_ID: 330})
        server = DashboardServer(config, self.database_path, self.metrics, self.readiness)
        server.start()
        self.addCleanup(server.stop)
        base = f"http://127.0.0.1:{server.port}"

        def snapshot(selection=""):
            with urllib.request.urlopen(
                f"{base}/api/dashboard?scope=all&limit=1&before_id=1{selection}",
                timeout=2,
            ) as response:
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                return json.load(response)

        with patch("jtt808_server.dashboard.datetime") as clock:
            clock.now.return_value = NOW
            clock.fromisoformat.side_effect = datetime.fromisoformat
            initial = snapshot()
            self.assertEqual(initial["locations"], [])
            initial_location = initial["bus_status"][0]["latest_location"]
            self.assertTrue(initial_location["flags"]["zero_coordinate"])
            self._record_message(
                0x0002, b"", "2026-08-27T11:59:00.000Z", accepted=True,
            )
            self._record_message(
                0x0102, b"never-export-this", "2026-08-27T12:00:00.000Z",
                accepted=False, error_code="authentication_failed",
            )
            self._record_location(
                NOW, "2026-08-27T11:59:00.000Z",
                serial=60, terminal_id=SECOND_TERMINAL_ID,
            )
            before = list(self.store.connection.iterdump())
            updated = snapshot()
            selected = snapshot(f"&terminal_id={TERMINAL_ID}")
            all_selected = snapshot(
                f"&terminal_id={TERMINAL_ID}&terminal_id={SECOND_TERMINAL_ID}"
            )
            self.assertEqual(list(self.store.connection.iterdump()), before)

        self.assertEqual(updated["bus_status"], all_selected["bus_status"])
        self.assertEqual(selected["bus_status"][0]["latest_location"], initial_location)
        self.assertEqual(selected["bus_status"][0]["last_ping"], {
            "received_at": "2026-08-27T12:00:00.000Z",
            "message_id": "0x0102",
            "accepted": False,
            "error_code": "authentication_failed",
        })
        self.assertEqual(initial_location["gps_time"], "2026-08-27T06:29:30.000Z")
        second = next(s for s in updated["bus_status"] if s["terminal_id"] == SECOND_TERMINAL_ID)
        self.assertEqual(second["last_ping"]["received_at"], "2026-08-27T11:59:00.000Z")
        self.assertEqual(updated["generated_at"], "2026-08-27T12:00:00.000Z")
        for forbidden in ("never-export-this", "peer_ip", "raw_hex", "body_sha256", "parsed_json"):
            self.assertNotIn(forbidden, json.dumps(updated))
        for asset in ("/", "/assets/dashboard.js", "/assets/dashboard.css"):
            with urllib.request.urlopen(base + asset, timeout=2) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                self.assertIsNone(response.headers["Access-Control-Allow-Origin"])


class LiveDashboardJavaScriptTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js is required for dashboard JavaScript tests")
    def test_live_boundary_updates_polling_sorting_and_playback_dom(self):
        root = Path(__file__).parents[1]
        result = subprocess.run(
            ["node", str(root / "tests" / "dashboard_live.js"),
             str(root / "jtt808_server" / "dashboard_assets")],
            capture_output=True, text=True, encoding="utf-8",
            cwd=root, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        evidence = json.loads(result.stdout.strip())
        self.assertEqual(evidence["maximum_concurrent_dashboard_requests"], 1)
        self.assertIn("playback-pinning", evidence["live_cases"])
        self.assertIn("latest-fix-validation", evidence["live_cases"])
