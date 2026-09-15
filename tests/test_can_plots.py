from copy import deepcopy
from datetime import timedelta
import json
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch

from deploy.aws.dashboard import can_release as release, remote_release
from jtt808_server.dashboard import DashboardQueryError, DashboardServer
from tests.test_can_dashboard import CANFixture, CANPreviewQueries, FIRST, SECOND
from tests.test_can_protocol import can_body
from tests.test_can_signals import signal_body
from tests.test_dashboard import NOW
from tests.test_dashboard_viewport_browser import BROWSER
from tests.test_can_signal_deployment import signal_spec


class CANPlotTests(CANFixture):
    def test_series_keep_every_occurrence_receipt_outcome_and_null_without_mutation(self):
        body = can_body([(0x18F00445, bytes.fromhex("FFFFFF0000FFFFFF")),
                         (0x18F00445, bytes.fromhex("FFFFFF803EFFFFFF"))])
        older = self.add_can(body, when=NOW - timedelta(days=4), accepted=False)
        null = self.add_can(can_body([(0x18F00445, b"\xff" * 8)]), when=NOW - timedelta(days=3))
        repeated = self.add_can(body, when=NOW - timedelta(days=4), accepted=False)
        before = "\n".join(self.store.connection.iterdump())
        data = self.snapshot(scope="all", signals=1, history=1, series=1, limit=1)
        group = next(group for group in data["history"]["series"]
                     if group["terminal_id"] == FIRST and group["reading"]["source_address"] == 0x45)
        self.assertEqual(len(group["points"]), 5)
        self.assertEqual({(p[0], p[1], p[3], p[4], p[5]) for p in group["points"]}, {
            (older, 0, 0, "valid", False), (older, 1, 2000, "valid", False),
            (null, 0, None, "not_available", True),
            (repeated, 0, 0, "valid", False), (repeated, 1, 2000, "valid", False),
        })
        self.assertTrue(all(
            p[2] == (NOW - timedelta(days=4)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            for p in group["points"] if p[0] == older))
        self.assertEqual(before, "\n".join(self.store.connection.iterdump()))
        self.assertFalse(group["reading"]["vehicle_mapping_verified"])
        self.assertNotIn("data_hex", json.dumps(data["history"]["series"]))
        self.assertNotIn("series", self.snapshot(signals=1, history=1)["history"])
        self.assertNotIn("series", self.snapshot(signals=1, history=1, series=0)["history"])

    def test_series_filters_preserve_source_and_channel_identity(self):
        self.add_can(signal_body(source=0x45), terminal=FIRST, accepted=False)
        self.add_can(signal_body(source=0x46), terminal=SECOND)
        self.add_can(can_body([(0x98F00445, bytes.fromhex("FFFFFF803EFFFFFF"))]), terminal=FIRST, accepted=False)
        data = self.snapshot(scope="all", signals=1, history=1, series=1, terminal_id=FIRST, outcome="rejected")
        groups = data["history"]["series"]
        self.assertTrue(all(group["terminal_id"] == FIRST and not point[5] for group in groups for point in group["points"]))
        rpm = [g for g in groups if g["reading"]["spn"] == 190 and g["reading"]["source_address"] == 0x45]
        self.assertEqual({g["reading"]["channel"] for g in rpm}, {0, 1})
        self.assertTrue(all(g["reading"]["source_address"] != 0x46 for g in groups))
        self.add_can(signal_body(), when=NOW - timedelta(days=4))
        window = self.snapshot(signals=1, history=1, series=1, **{
            "from": (NOW - timedelta(days=5)).isoformat(), "to": (NOW - timedelta(days=3)).isoformat(),
        })
        self.assertEqual(sum(len(g["points"]) for g in window["history"]["series"]), 5)
        empty = self.snapshot(signals=1, history=1, series=1, terminal_id="000000000099")
        self.assertEqual(empty["history"]["series"], [])

    def test_bounded_series_pages_have_no_lost_or_duplicated_occurrences(self):
        ids = {self.add_can(can_body([(0x18FEF245, bytes(8))] * 84), serial=index) for index in range(501)}
        first = self.snapshot(scope="all", signals=1, history=1, series=1, limit=1)["history"]
        points = [p for g in first["series"] for p in g["points"]]
        self.assertEqual(len(points), 84000)
        self.assertTrue(first["has_more"])
        second = self.snapshot(scope="all", signals=1, history=1, series=1, limit=1,
                               history_before_id=first["next_before_id"])["history"]
        points.extend(p for g in second["series"] if g["reading"]["pgn"] == 0xFEF2 for p in g["points"])
        self.assertEqual(len(points), 501 * 84 * 2)
        self.assertEqual({p[0] for p in points}, ids)
        self.assertFalse(second["has_more"])

    def test_series_requires_explicit_signal_history_and_rejects_bad_modes(self):
        for query in ({"series": 1}, {"signals": 1, "series": 1}, {"signals": 1, "history": 1, "series": 2}):
            with self.subTest(query=query), self.assertRaises(DashboardQueryError):
                self.snapshot(**query)


class CANPlotDeploymentTests(unittest.TestCase):
    def test_exact_maintenance_scope_excludes_decoder_and_location_changes(self):
        value = signal_spec()
        value["release_profile"] = release.PLOTS_PROFILE
        value["runtime_changed_files"] = release.PLOT_FILES.copy()
        value["files"] = {p: value["files"][p] for p in release.PLOT_FILES}
        self.assertIs(remote_release.admitted_spec(value, can_profile=True), value)
        self.assertEqual(release.additions(value), set())
        self.assertEqual(release.release_type(value), "can_plots_v1_overlay")
        self.assertTrue(release.numeric_profile(value))
        with self.assertRaises(AssertionError):
            remote_release.admitted_spec(value)
        for path in ("jtt808_server/can_signals.py", release.OLD_JS, "jtt808_server/service.py"):
            bad = deepcopy(value)
            bad["files"][path] = {"sha256": "3" * 64, "bytes": 40, "git_blob": "4" * 40}
            bad["runtime_changed_files"] = sorted([*bad["runtime_changed_files"], path])
            with self.subTest(path=path), self.assertRaises(AssertionError):
                remote_release.admitted_spec(bad, can_profile=True)

    def test_chart_finalization_requires_numeric_points_at_distinct_instants(self):
        row = {"numeric_readings": 1, "plot_numeric_samples": 2, "plot_receipt_instants": 2}
        result = {"can": {"plots_checked": True, "historical_verification": [row],
                          "numeric_interpretation_checked": True, "physical_ingest_continuity_verified": False}}
        release.require_ingest(result)
        for field in ("plot_numeric_samples", "plot_receipt_instants"):
            bad = deepcopy(result)
            bad["can"]["historical_verification"][0][field] = 1
            with self.subTest(field=field), self.assertRaises(AssertionError):
                release.require_ingest(bad)

    def test_numeric_predecessor_needs_matching_initial_map_ancestry(self):
        previous = signal_spec()
        from tests.test_can_deployment import spec
        initial = spec()
        initial["commit"] = previous["baseline_commit"]
        blob = b"unchanged map"
        initial["served_files"][release.OLD_JS]["sha256"] = release.sha(blob)
        previous["served_files"][release.OLD_JS]["sha256"] = release.sha(blob)
        with patch("deploy.aws.dashboard.package_release.git", return_value=blob):
            self.assertEqual(release.inherited_asset(previous, release.OLD_JS, initial), blob)
            bad = deepcopy(initial)
            bad["commit"] = "c" * 40
            with self.assertRaises(AssertionError):
                release.inherited_asset(previous, release.OLD_JS, bad)
            previous["served_files"][release.OLD_JS]["sha256"] = "0" * 64
            with self.assertRaises(AssertionError):
                release.inherited_asset(previous, release.OLD_JS, initial)


class CANPlotBrowserTests(CANFixture):
    @unittest.skipUnless(BROWSER and shutil.which("node"), "Real Chromium and Node.js required")
    def test_plots_render_historical_points_gaps_constants_zero_and_inspection(self):
        anchor = NOW - timedelta(hours=2)
        for second, raw in ((0, 0), (60, 8000), (120, 0xFFFF), (180, 16000), (240, 16000), (900, 8000)):
            self.add_can(can_body([(0x18F00445, b"\xff" * 3 + raw.to_bytes(2, "little") + b"\xff" * 3)]),
                         when=anchor + timedelta(seconds=second), accepted=False)
        self.add_can(signal_body(source=0x46), terminal=SECOND, when=anchor)
        self.add_can(can_body([(0x98F00445, b"\xff" * 8)]), when=anchor)
        for index in range(501):
            self.add_can(can_body([(0x18FF4100, bytes(8))]), serial=index)
        server = DashboardServer(self.config, self.database_path, self.metrics, self.readiness)
        server.queries = CANPreviewQueries(self.database_path, self.config)
        server.start()
        self.addCleanup(server.stop)
        root = Path(__file__).parents[1]
        result = subprocess.run(
            ["node", str(root / "tests" / "can_plots_browser.js"), BROWSER, f"http://127.0.0.1:{server.port}"],
            cwd=root, capture_output=True, text=True, encoding="utf-8", timeout=90)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(json.loads(result.stdout)["plots_visible"])


if __name__ == "__main__":
    unittest.main()
