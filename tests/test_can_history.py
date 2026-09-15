from datetime import timedelta
import json
from pathlib import Path
import shutil
import subprocess
import unittest

from jtt808_server.dashboard import DashboardQueryError
from deploy.aws.dashboard import can_release
from tests.test_can_dashboard import CANFixture, FIRST, SECOND
from tests.test_can_protocol import can_body
from tests.test_can_signals import signal_body
from tests.test_dashboard import NOW
from tests.test_can_dashboard import CANPreviewQueries
from tests.test_dashboard_viewport_browser import BROWSER
from jtt808_server.dashboard import DashboardServer


class CANHistoryTests(CANFixture):
    def test_recorded_numbers_outside_raw_page_are_found_without_rewriting_history(self):
        known = self.add_can(signal_body(), when=NOW - timedelta(days=4), accepted=False)
        for index in range(22):
            self.add_can(can_body([(0x18FF4100, bytes(8))]), serial=index)
        before = "\n".join(self.store.connection.iterdump())
        data = self.snapshot(scope="all", signals=1, history=1, limit=1)
        self.assertEqual(data["uploads"][0]["readings"], [])
        values = [item for item in data["history"]["readings"] if item["upload"]["raw_frame_id"] == known]
        self.assertEqual({item["reading"]["spn"]: item["reading"]["value"] for item in values},
                         {190: 2000, 110: 60, 183: 5, 184: 5, 84: 50})
        self.assertTrue(all(not item["upload"]["accepted"] for item in values))
        self.assertEqual(before, "\n".join(self.store.connection.iterdump()))
        self.assertFalse(data["history"]["has_more"])
        self.assertEqual(data["history"]["scanned_uploads"], 49)
        self.assertIsNone(data["history"]["next_before_id"])
        window = self.snapshot(signals=1, history=1, limit=1)
        self.assertNotIn(known, [item["upload"]["raw_frame_id"] for item in window["history"]["readings"]])
        self.assertNotIn("history", self.snapshot(signals=1))

    def test_scans_have_exclusive_cursor_and_latest_null_is_not_hidden(self):
        known = self.add_can(signal_body())
        missing = self.add_can(can_body([(0x18F00445, b"\xff"*8)]))
        for index in range(501):
            self.add_can(can_body([(0x18FF4100, bytes(8))]), serial=index)
        first = self.snapshot(scope="all", signals=1, history=1, limit=1)
        self.assertEqual(first["history"]["scanned_uploads"], 500)
        self.assertTrue(first["history"]["has_more"])
        self.assertEqual(first["history"]["readings"], [])
        page = self.snapshot(scope="all", signals=1, history=1,
                             history_before_id=first["history"]["next_before_id"], limit=1)
        self.assertEqual(page["history"]["scanned_uploads"], 29)
        self.assertFalse(page["history"]["has_more"])
        rpm = next(item for item in page["history"]["readings"]
                   if item["reading"]["spn"] == 190 and item["reading"]["source_address"] == 0x45)
        self.assertEqual(rpm["upload"]["raw_frame_id"], missing)
        self.assertIsNone(rpm["reading"]["value"])
        self.assertTrue(any(item["upload"]["raw_frame_id"] == known for item in page["history"]["readings"]))

    def test_history_filters_and_invalid_queries(self):
        self.add_can(signal_body(), terminal=FIRST, accepted=False)
        self.add_can(signal_body(source=0x46), terminal=SECOND)
        data = self.snapshot(scope="all", terminal_id=SECOND, outcome="accepted", signals=1, history=1)
        self.assertTrue(all(item["upload"]["terminal_id"] == SECOND and item["upload"]["accepted"]
                            for item in data["history"]["readings"]))
        for query in ({"history": 1}, {"signals": 1, "history": 2},
                      {"signals": 1, "history_before_id": 1},
                      {"signals": 1, "history": 1, "history_before_id": 0},
                      {"signals": 1, "history": 1, "history_before_id": 2**63}):
            with self.subTest(query=query), self.assertRaises(DashboardQueryError):
                self.snapshot(**query)

    def test_explicit_historical_finalization_needs_numeric_values_not_live_arrivals(self):
        result = {"can": {"targets": [], "historical_verification": [{"numeric_readings": 2}],
                          "numeric_interpretation_checked": True,
                          "physical_ingest_continuity_verified": False}}
        can_release.require_ingest(result)
        result["can"]["historical_verification"][0]["numeric_readings"] = 0
        with self.assertRaises(AssertionError):
            can_release.require_ingest(result)
        with self.assertRaises(AssertionError):
            can_release.require_ingest({"can": {"targets": []}})


class CANHistoryBrowserTests(CANFixture):
    @unittest.skipUnless(BROWSER and shutil.which("node"), "Real Chromium and Node.js required")
    def test_retained_readings_show_without_raw_paging_or_live_traffic(self):
        self.add_can(signal_body(), when=NOW - timedelta(hours=2), accepted=False)
        for index in range(501):
            self.add_can(can_body([(0x18FF4100, bytes(8))]), serial=index)
        server = DashboardServer(self.config, self.database_path, self.metrics, self.readiness)
        server.queries = CANPreviewQueries(self.database_path, self.config)
        server.start()
        self.addCleanup(server.stop)
        root = Path(__file__).parents[1]
        result = subprocess.run(
            ["node", str(root / "tests" / "can_history_browser.js"), BROWSER, f"http://127.0.0.1:{server.port}"],
            cwd=root, capture_output=True, text=True, encoding="utf-8", timeout=90)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(json.loads(result.stdout)["historical_values_visible"])


if __name__ == "__main__":
    unittest.main()
