from datetime import timedelta
from html.parser import HTMLParser
import json
from pathlib import Path
import shutil
import subprocess
import unittest

from jtt808_server.dashboard import DashboardQueries, DashboardQueryError, DashboardServer
from jtt808_server.protocol import build_frame, parse_frame
from tests.test_can_dashboard import CANFixture, CANPreviewQueries
from tests.test_can_protocol import can_body
from tests.test_can_signals import signal_body
from tests.test_dashboard import NOW
from tests.test_dashboard_viewport_browser import BROWSER

IDS = [f"{index:012d}" for index in range(1, 5)]


class CANFleetFixture(CANFixture):
    def _seed(self):
        anchor = NOW - timedelta(days=4, hours=2)
        for index, terminal in enumerate(IDS[:3]):
            for minute in (0, 10):
                when = anchor + timedelta(minutes=minute)
                self._record_location(when, when.isoformat(), serial=minute + index,
                                      terminal_id=terminal, speed_kph=10)
            for second in (20, 80, 140):
                self.add_can(signal_body(source=0x45 + index), terminal=terminal,
                             when=anchor + timedelta(seconds=second), accepted=index != 1)
        self.add_can(can_body([(0x98F00445, b"\xff" * 8)]), when=anchor + timedelta(seconds=80))
        for index, terminal in enumerate(IDS[:2]):
            when = NOW - timedelta(hours=1)
            self._record_location(when, when.isoformat(), serial=20 + index,
                                  terminal_id=terminal, speed_kph=20)
            self.add_can(signal_body(source=0x45 + index), terminal=terminal, when=when)
        self.store.record_message(parse_frame(build_frame(0x0002, IDS[3], 1)), {},
                                  listener="plain", peer_ip="192.0.2.1", peer_port=1,
                                  accepted=False, message_name="heartbeat")


class CANFleetAPITests(CANFleetFixture):
    def query(self, **params):
        query = {"signals": ["1"], "history": ["1"], "series": ["1"], "fleet": ["all"], "activity": ["1"]}
        query.update({key: value if isinstance(value, list) else [str(value)] for key, value in params.items()})
        return DashboardQueries(self.database_path, self.config).can_snapshot(query, now=NOW)

    def test_active_period_matches_location_exactly_for_all_thresholds_and_selections(self):
        before = "\n".join(self.store.connection.iterdump())
        queries = DashboardQueries(self.database_path, self.config)
        for minimum in (1, 2, 3):
            for selected in (None, IDS[:2], IDS[:1]):
                params = {"active_min": [str(minimum)], "activity": ["1"], "fleet": ["all"]}
                if selected:
                    params["terminal_id"] = selected
                location = queries.snapshot(params, self.metrics, self.readiness, now=NOW)
                can = self.query(**params)
                self.assertEqual(can["activity"]["resolved"], location["activity"]["resolved"])
                self.assertEqual(can["activity"]["receive"], location["activity"]["receive"])
                self.assertEqual(can["filters"]["scope"], location["filters"]["scope"])
                self.assertEqual(can["filters"]["from"], location["filters"]["from"])
                self.assertEqual(can["filters"]["to"], location["filters"]["to"])
                self.assertEqual(can["observed_buses"], location["observed_buses"])
                if location["filters"]["scope"] == "empty":
                    self.assertEqual(can["uploads"], [])
                    self.assertEqual(can["history"]["series"], [])
                    self.assertEqual(can["counts"]["received"], 0)
        self.assertEqual(before, "\n".join(self.store.connection.iterdump()))

    def test_repeated_terminal_filters_none_empty_and_inventory_are_independent(self):
        data = self.query(scope="all", terminal_id=IDS[:2])
        self.assertEqual({group["terminal_id"] for group in data["history"]["series"]}, set(IDS[:2]))
        self.assertEqual({bus["terminal_id"] for bus in data["observed_buses"]}, set(IDS))
        for params in ({"selection": "none"}, {"scope": "empty"}, {"active_min": 3, "selection": "none"}):
            with self.subTest(params=params):
                empty = self.query(**params)
                self.assertEqual(empty["counts"]["received"], 0)
                self.assertEqual(empty["uploads"], [])
                self.assertEqual(empty["history"]["readings"], [])
                self.assertEqual(empty["history"]["series"], [])
                self.assertEqual(len(empty["observed_buses"]), 4)
        self.assertNotIn("observed_buses", self.snapshot())
        self.assertNotIn("activity", self.snapshot())

    def test_hours_custom_and_active_pagination_remain_bounded(self):
        for hours in (0.25, 1, 6, 24, 168, 720):
            data = self.query(hours=hours)
            self.assertEqual(data["filters"]["from"],
                             (NOW - timedelta(hours=hours)).isoformat(timespec="milliseconds").replace("+00:00", "Z"))
        first = self.query(active_min=3, limit=1)
        bounds = {field: first["filters"][field] for field in ("scope", "from", "to")}
        next_page = self.query(**bounds, limit=1, before_id=first["pagination"]["next_before_id"])
        self.assertLess(next_page["uploads"][0]["raw_frame_id"], first["uploads"][0]["raw_frame_id"])
        self.assertEqual(next_page["counts"], first["counts"])
        selected = self.query(**{"from": "2026-08-23T15:30:00+05:30", "to": "2026-08-23T15:40:00+05:30"})
        self.assertEqual(selected["counts"]["received"], 10)
        for query in ({"active_min": 3, "hours": 24}, {"active_min": 3, "scope": "all"},
                      {"active_min": 3, "before_id": 1}, {"active_min": 3, "history_before_id": 1},
                      {"active_min": 4}, {"active_min": 3, "activity": ""},
                      {"selection": "none", "terminal_id": IDS[:1]}, {"selection": "all"},
                      {"fleet": "some"}, {"activity": "yes"}, {"scope": "empty", "hours": 1}):
            with self.subTest(query=query), self.assertRaises(DashboardQueryError):
                self.query(**query)

    def test_exact_location_window_and_sort_options_are_used(self):
        class Options(HTMLParser):
            def __init__(self):
                super().__init__()
                self.select = None
                self.option = None
                self.values = {}
                self.defaults = {}

            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                if tag == "select":
                    self.select = attrs.get("id")
                if tag == "option" and self.select:
                    self.option = [attrs["value"], ""]
                    self.values.setdefault(self.select, []).append(self.option)
                    if "selected" in attrs:
                        self.defaults[self.select] = attrs["value"]

            def handle_endtag(self, tag):
                if tag == "select":
                    self.select = None
                if tag == "option":
                    self.option = None

            def handle_data(self, data):
                if self.option:
                    self.option[1] += data

        assets = Path(__file__).parents[1] / "jtt808_server" / "dashboard_assets"
        location, can = Options(), Options()
        location.feed((assets / "index.html").read_text(encoding="utf-8"))
        can.feed((assets / "can.html").read_text(encoding="utf-8"))
        self.assertEqual(can.values["can-window"], location.values["history-window"])
        self.assertEqual(can.defaults["can-window"], location.defaults["history-window"])
        for selector in ("fleet-sort", "fleet-order"):
            self.assertEqual(can.values[selector], location.values[selector])


class CANFleetBrowserTests(CANFleetFixture):
    @unittest.skipUnless(BROWSER and shutil.which("node"), "Real Chromium and Node.js required")
    def test_shared_metrics_fleet_selection_active_periods_and_custom_ist(self):
        server = DashboardServer(self.config, self.database_path, self.metrics, self.readiness)
        server.queries = CANPreviewQueries(self.database_path, self.config)
        server.start()
        self.addCleanup(server.stop)
        root = Path(__file__).parents[1]
        result = subprocess.run(
            ["node", str(root / "tests" / "can_fleet_browser.js"), BROWSER, f"http://127.0.0.1:{server.port}"],
            cwd=root, capture_output=True, text=True, encoding="utf-8", timeout=90)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(json.loads(result.stdout)["shared_metric_plots"])


if __name__ == "__main__":
    unittest.main()
