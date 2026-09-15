import http.client
import json
from pathlib import Path
import shutil
import subprocess
from datetime import timedelta
import unittest

from jtt808_server.dashboard import DashboardQueryError, DashboardServer
from tests.test_can_dashboard import CANFixture, CANPreviewQueries, FIRST, SECOND
from tests.test_can_protocol import can_body
from tests.test_can_signals import signal_body
from tests.test_dashboard import NOW
from tests.test_dashboard_viewport_browser import BROWSER


class CANSignalFixture(CANFixture):
    def _seed(self):
        super()._seed()
        self.good_signal_id = self.add_can(signal_body(), when=NOW - timedelta(seconds=30))
        self.second_signal_id = self.add_can(
            signal_body(rpm=0, coolant=90, source=0x46), terminal=SECOND, when=NOW - timedelta(seconds=15))
        self.unavailable_signal_id = self.add_can(
            can_body([(0x18F00445, b"\xff"*8)]), when=NOW, accepted=False)


class CANSignalDashboardTests(CANSignalFixture):
    def test_opt_in_adds_exact_numbers_without_changing_default_or_retained_data(self):
        before = "\n".join(self.store.connection.iterdump())
        legacy = self.snapshot(scope="all", limit=50)
        explicit_off = self.snapshot(scope="all", limit=50, signals=0)
        self.assertEqual(legacy, explicit_off)
        parsed = self.snapshot(scope="all", limit=50, signals=1)
        good = next(row for row in parsed["uploads"] if row["raw_frame_id"] == self.good_signal_id)
        self.assertEqual({r["spn"]: r["value"] for r in good["readings"]},
                         {190: 2000, 110: 60, 183: 5, 184: 5, 84: 50})
        rejected = parsed["uploads"][0]
        self.assertFalse(rejected["accepted"])
        self.assertIsNone(rejected["readings"][0]["value"])
        self.assertEqual(rejected["readings"][0]["status"], "not_available")
        for upload in parsed["uploads"]:
            del upload["readings"]
        self.assertEqual(parsed, legacy)
        self.assertEqual(before, "\n".join(self.store.connection.iterdump()))

    def test_invalid_flags_and_untrustworthy_envelopes_never_produce_numbers(self):
        for value in ("true", "yes", "2", "-1", "nan"):
            with self.subTest(value=value), self.assertRaises(DashboardQueryError):
                self.snapshot(signals=value)
        for options in ({"encrypted": 1}, {"package": True}):
            self.add_can(signal_body(), accepted=False, **options)
            latest = self.snapshot(scope="all", limit=1, signals=1)["uploads"][0]
            self.assertIsNone(latest["decoded"])
            self.assertTrue(latest["decode_error"])
            self.assertEqual(latest["readings"], [])
        self.add_can(b"short", accepted=False)
        self.assertEqual(self.snapshot(scope="all", limit=1, signals=1)["uploads"][0]["readings"], [])

    def test_reading_scope_follows_terminal_outcome_and_page_boundaries(self):
        snapshot = self.snapshot(scope="all", terminal_id=SECOND, outcome="accepted", limit=1, signals=1)
        self.assertEqual(snapshot["uploads"][0]["raw_frame_id"], self.second_signal_id)
        self.assertEqual(snapshot["uploads"][0]["readings"][0]["value"], 0)
        self.assertEqual(snapshot["uploads"][0]["readings"][0]["source_address"], 0x46)
        page = self.snapshot(scope="all", terminal_id=FIRST, before_id=self.unavailable_signal_id, limit=1, signals=1)
        self.assertEqual(page["uploads"][0]["raw_frame_id"], self.good_signal_id)
        self.assertEqual(page["uploads"][0]["readings"][0]["value"], 2000)

    def test_http_signal_response_preserves_privacy_and_headers(self):
        server = DashboardServer(self.config, self.database_path, self.metrics, self.readiness)
        server.start()
        self.addCleanup(server.stop)
        connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=4)
        self.addCleanup(connection.close)
        connection.request("GET", "/api/can?scope=all&signals=1")
        response = connection.getresponse()
        self.assertEqual(response.status, 200)
        self.assertEqual(response.getheader("Cache-Control"), "no-store")
        data = json.loads(response.read())
        self.assertTrue(any(row["readings"] for row in data["uploads"]))
        for forbidden in ("live-device-secret", "wrong-secret", "198.51.100.77", "peer_ip", "parsed_json"):
            self.assertNotIn(forbidden, json.dumps(data))
        connection.request("GET", "/api/can?signals=1&signals=0")
        self.assertEqual(connection.getresponse().status, 400)


class CANSignalBrowserTests(CANSignalFixture):
    @unittest.skipUnless(BROWSER and shutil.which("node"), "Real Chromium and Node.js required")
    def test_real_numeric_cards_sources_sentinels_freshness_and_scope(self):
        server = DashboardServer(self.config, self.database_path, self.metrics, self.readiness)
        server.queries = CANPreviewQueries(self.database_path, self.config)
        server.start()
        self.addCleanup(server.stop)
        root = Path(__file__).parents[1]
        result = subprocess.run(
            ["node", str(root / "tests" / "can_signals_browser.js"), BROWSER,
             f"http://127.0.0.1:{server.port}"],
            cwd=root, capture_output=True, text=True, encoding="utf-8", timeout=90,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        evidence = json.loads(result.stdout.strip())
        self.assertEqual(evidence["browser_errors"], 0)
        self.assertTrue(evidence["numeric_values_visible"])
        self.assertTrue(evidence["sentinel_does_not_reuse_older_value"])


if __name__ == "__main__":
    unittest.main()
