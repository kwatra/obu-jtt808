"""Activity is retained movement evidence, independent of bounded replay/report pages."""
from contextlib import closing
from dataclasses import replace
from datetime import timedelta
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from jtt808_server.dashboard import DashboardQueries, DashboardQueryError, DashboardServer
from tests.test_dashboard import DashboardFixture, NOW
from tests.test_dashboard_viewport_browser import BROWSER


IDS = [f"{index:012d}" for index in range(1, 5)]
BIN = timedelta(minutes=10)


class ActivityFixture(DashboardFixture):
    def setUp(self):
        directory = tempfile.TemporaryDirectory
        with patch("tests.test_dashboard.tempfile.TemporaryDirectory",
                   side_effect=lambda: directory(prefix=".activity-case-", dir=Path.cwd())):
            super().setUp()


class DashboardActivityTests(ActivityFixture):
    def _seed(self):
        self.serial = 0

    def add(self, when, terminal=0, *, gps=None, **extra):
        self.serial += 1
        return self._record_location(
            gps or when, when.isoformat(timespec="milliseconds"),
            serial=self.serial, terminal_id=IDS[terminal], **extra,
        )

    def snapshot(self, **params):
        return DashboardQueries(self.database_path, self.config).snapshot(
            {"activity": ["1"], "scope": ["all"], **{key: [str(value)] for key, value in params.items()}},
            self.metrics, self.readiness, now=NOW,
        )

    def counts(self):
        with closing(DashboardQueries(self.database_path, self.config)._connect()) as connection:
            return DashboardQueries(self.database_path, self.config)._activity_counts(connection, IDS, NOW)

    def test_distinct_counts_zero_and_exact_ten_minute_boundaries(self):
        start = NOW - 5 * BIN
        for index, count in enumerate([0, 1, 2, 3, 4]):
            for bus in range(max(count, 1)):
                self.add(start + index * BIN, bus, speed_kph=12 if count else 0)
        self.add(start + BIN + timedelta(seconds=1), speed_kph=13)
        self.add(start + 2 * BIN - timedelta(milliseconds=1), speed_kph=14)
        value = self.snapshot(playback="all", limit=1)
        self.assertEqual([count for _, count in value["activity"]["receive"]["bins"]], [1, 2, 3, 4])
        self.assertEqual(value["activity"]["receive"]["bins"][0][0], "2026-08-27T11:20:00.000Z")
        self.assertEqual(len(value["locations"]), 1)
        self.assertEqual(value["activity"]["bucket_seconds"], 600)
        self.assertIsNone(value["activity"]["receive"]["coverage_from"])
        self.assertFalse(value["activity"]["receive"]["truncated"])
        before = json.dumps(value["activity"])
        self.add(start + BIN, speed_kph=12)  # Same body, new serial: no second logical movement.
        self.assertEqual(json.dumps(self.snapshot(playback="all", limit=1)["activity"]), before)

    def test_invalid_speeds_fixes_times_and_rejected_contacts_are_not_movement(self):
        changes = [
            ("speed_kph", 0), ("speed_kph", -1), ("speed_kph", float("inf")),
            ("speed_kph", "not-a-speed"), ("latitude", 91), ("longitude", 181),
            ("status", 0), ("parsed_json", '{"positioned": false}'),
            ("gps_time", "bad"), ("gps_time", "2026-02-30T12:00:00Z"),
            ("gps_time", "2026-08-27T12:00:00"), ("first_received_at", "bad"),
            ("gps_time", (NOW + BIN).isoformat()), ("first_received_at", (NOW + BIN).isoformat()),
        ]
        for index, (column, value) in enumerate(changes):
            raw_id = self.add(NOW - BIN + timedelta(seconds=index))
            self.store.connection.execute(f"UPDATE locations SET {column}=? WHERE raw_frame_id=?", (value, raw_id))
        self.add(NOW - 2 * BIN, latitude=0, longitude=0)
        self._record_message(0x0002, b"", NOW.isoformat(), accepted=False, error_code="device_not_allowed")
        self.store.connection.commit()
        self.assertEqual(self.counts()["bins"], {})
        self.add(NOW - 3 * BIN, speed_kph=.1)
        self.assertEqual(list(self.counts()["bins"].values()), [{IDS[0]}])

    def test_latest_consecutive_run_quiet_gap_and_selection(self):
        start = NOW - timedelta(days=40)
        for index in [0, 1, 3, 4]:
            for bus in range(3):
                self.add(start + index * BIN, bus)
        self.add(start + 5 * BIN, speed_kph=0)
        value = self.snapshot(scope="window", active_min=3, playback="window", fleet="all")
        resolved = value["activity"]["resolved"]
        self.assertEqual(resolved["from"], "2026-07-18T12:30:00.000Z")
        self.assertEqual(resolved["to"], "2026-07-18T12:49:59.999Z")
        self.assertEqual(value["counts"]["locations"], 6, "next inactive boundary is excluded")
        self.assertTrue(resolved["matched"])
        selected = self.snapshot(scope="window", active_min=2, terminal_id=IDS[0], playback="window", fleet="all")
        self.assertFalse(selected["activity"]["resolved"]["matched"])
        self.assertEqual(selected["filters"]["scope"], "empty")
        self.assertEqual(selected["locations"], [])
        self.assertEqual(selected["playback"]["locations"], [])
        self.assertEqual(selected["counts"]["locations"], 0)
        self.assertIsNotNone(selected["bus_status"][0]["latest_location"], "Live remains independent")
        self.assertEqual(len(selected["observed_buses"]), 3)
        self.assertTrue(self.snapshot(scope="window", active_min=1, terminal_id=IDS[0])["activity"]["resolved"]["matched"])
        none = self.snapshot(scope="window", active_min=1, selection="none", playback="window", fleet="all")
        self.assertEqual(none["bus_status"], [])
        self.assertEqual(none["activity"]["receive"]["bins"], [])
        self.assertEqual(len(none["observed_buses"]), 3)
        self.assertEqual(self.snapshot(scope="empty", playback="window")["locations"], [])
        override = self.snapshot(scope="empty", playback="all")
        self.assertEqual(override["locations"], [])
        self.assertEqual(override["counts"]["locations"], 0)
        self.assertTrue(override["playback"]["locations"], "explicit replay override is not a report fallback")
        self.assertTrue(override["activity"]["playback"]["bins"])

    def test_old_activity_beyond_latest_200_and_pagination(self):
        old = NOW - timedelta(days=45)
        for bus in range(3):
            self.add(old, bus)
            for index in range(205):
                self.add(NOW - BIN + timedelta(seconds=index), bus, speed_kph=0)
        value = self.snapshot(scope="window", active_min=3, playback="window", limit=1)
        self.assertEqual(value["activity"]["resolved"]["from"], "2026-07-13T12:00:00.000Z")
        self.assertEqual(value["counts"]["locations"], 3)
        all_time = self.snapshot(playback="all", limit=1)
        self.assertTrue(all(bus["has_more"] for bus in all_time["playback"]["buses"]))
        self.assertTrue(all(point["speed_kph"] == 0 for point in all_time["playback"]["locations"]))
        self.assertEqual(all_time["activity"]["playback"]["bins"], [["2026-07-13T12:00:00.000Z", 3]])
        older = self.snapshot(playback="all", limit=1, before_id=all_time["pagination"]["next_before_id"])
        self.assertEqual(all_time["activity"], older["activity"])

    def test_31_day_run_is_explicitly_clamped_not_rejected_or_unbounded(self):
        end = int(NOW.timestamp())
        bins = {time: set(IDS[:3]) for time in range(end - 40 * 86400, end, 600)}
        resolution = DashboardQueries._active_period(bins, 3, NOW)
        self.assertTrue(resolution["clamped"])
        self.assertEqual(resolution["run_from"], "2026-07-18T12:00:00.000Z")
        self.assertEqual(resolution["from"], "2026-07-27T12:00:00.000Z")
        self.assertEqual(resolution["to"], "2026-08-27T11:59:59.999Z")
        with patch.object(DashboardQueries, "_activity_counts", return_value={"bins": bins, "first": NOW - timedelta(days=40)}):
            value = self.snapshot(scope="window", active_min=3)
        self.assertEqual(value["filters"]["from"], resolution["from"])
        self.assertEqual(value["filters"]["to"], resolution["to"])
        partial = DashboardQueries._active_period({end - 600: set(IDS[:3]), end: set(IDS[:3])}, 3, NOW)
        self.assertEqual(partial["to"], "2026-08-27T12:00:00.000Z", "ongoing run pins the snapshot, not future arrivals")
        self.assertTrue(partial["partial_last_bucket"])
        single = DashboardQueries._active_period({end: set(IDS[:3])}, 3, NOW)
        self.assertEqual(single["from"], "2026-08-27T12:00:00.000Z")
        self.assertEqual(single["to"], "2026-08-27T12:00:00.001Z", "lone boundary remains an ordered millisecond request")

    def test_gps_offset_and_buffered_reports_use_different_axes(self):
        self.config = replace(self.config, gps_utc_offsets={IDS[0]: 330})
        received = NOW - BIN
        self.add(received, gps=received + timedelta(minutes=330))
        self.add(received, 1, gps=NOW - timedelta(days=2))
        value = self.snapshot(scope="window", **{"from": (NOW - timedelta(hours=1)).isoformat(), "to": NOW.isoformat()},
                              playback="window")
        self.assertEqual(value["activity"]["receive"]["bins"], [["2026-08-27T11:50:00.000Z", 2]])
        self.assertEqual(value["activity"]["playback"]["bins"], [["2026-08-27T11:50:00.000Z", 1]])
        all_time = self.snapshot(playback="all")
        self.assertEqual(all_time["activity"]["playback"]["bins"],
                         [["2026-08-25T12:00:00.000Z", 1], ["2026-08-27T11:50:00.000Z", 1]])
        other_window = self.snapshot(scope="window", **{"from": (NOW - timedelta(hours=3)).isoformat(),
                                                      "to": (NOW - timedelta(hours=2)).isoformat()}, playback="window")
        self.assertEqual(other_window["activity"]["playback"]["bins"], [])

    def test_opt_in_safe_contract_query_only_and_truncation_coverage(self):
        self.add(NOW - BIN)
        queries = DashboardQueries(self.database_path, self.config)
        baseline = queries.snapshot({}, self.metrics, self.readiness, now=NOW)
        self.assertNotIn("activity", baseline)
        self.assertEqual(baseline["filters"]["from"], "2026-08-27T06:00:00.000Z", "API config default unchanged")
        value = self.snapshot()
        for forbidden in ["terminal_id", "latitude", "longitude", "raw", "parsed", "auth", "peer"]:
            self.assertNotIn(f'"{forbidden}', json.dumps(value["activity"]))
        with closing(queries._connect()) as connection:
            self.assertEqual(connection.execute("PRAGMA query_only").fetchone()[0], 1)
        for index in range(3):
            self.add(NOW - (index + 2) * BIN)
        with patch("jtt808_server.dashboard.ACTIVITY_MAX_BINS", 2):
            series = self.snapshot()["activity"]["receive"]
        self.assertTrue(series["truncated"])
        self.assertEqual(len(series["bins"]), 2)
        self.assertEqual(series["coverage_from"], series["bins"][0][0])
        for params in [dict(activity="yes"), dict(active_min=4), dict(scope="window", active_min=3, activity=""),
                       dict(scope="window", active_min=3, before_id=1), dict(selection="none", terminal_id=IDS[0])]:
            with self.assertRaises(DashboardQueryError):
                self.snapshot(**params)


class DashboardActivityFrontendTests(unittest.TestCase):
    def test_activity_controller_startup_races_freeze_and_both_tracks(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js unavailable")
        root = Path(__file__).resolve().parents[1]
        result = subprocess.run([node, str(root / "tests" / "dashboard_activity.js"),
                                 str(root / "jtt808_server" / "dashboard_assets")],
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class DashboardActivityBrowserTests(ActivityFixture):
    add = DashboardActivityTests.add

    def _seed(self):
        self.serial = 0
        base = NOW - timedelta(hours=1)
        for index, count in enumerate([0, 1, 2, 0, 3, 4]):
            for bus in range(max(count, 1)):
                self.add(base + index * BIN + timedelta(seconds=30), bus,
                         speed_kph=15 if count else 0, latitude=12 + bus / 10)
        # This accepted report was received in the final bucket but has older GPS evidence.
        self.add(base + 5 * BIN + timedelta(minutes=1), 3, gps=base + BIN + timedelta(seconds=40))

    @unittest.skipUnless(BROWSER and shutil.which("node"), "Real Chromium and Node.js required")
    def test_real_startup_api_and_desktop_mobile_activity_strips(self):
        server = DashboardServer(self.config, self.database_path, self.metrics, self.readiness)
        original = server.queries.snapshot
        requests = []

        def snapshot(query, *args, **kwargs):
            requests.append(query)
            return original(query, *args, **kwargs, now=NOW)

        server.queries.snapshot = snapshot
        server.start()
        try:
            root = Path(__file__).resolve().parents[1]
            result = subprocess.run(
                ["node", str(root / "tests" / "dashboard_activity_browser.js"),
                 BROWSER, f"http://127.0.0.1:{server.port}/"],
                cwd=root, capture_output=True, text=True, encoding="utf-8", timeout=90,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            evidence = json.loads(result.stdout)
            self.assertEqual(evidence["viewports"], ["desktop", "mobile"])
            self.assertEqual(evidence["browser_errors"], 0)
            self.assertEqual(requests[0]["active_min"], ["3"])
            self.assertNotIn("from", requests[0])
            self.assertEqual(requests[0]["playback"], ["window"])
            self.assertNotIn("terminal_id", requests[0], "actual startup includes all observed buses")
        finally:
            server.stop()
