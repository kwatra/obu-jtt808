from __future__ import annotations

from dataclasses import replace
from html.parser import HTMLParser
import json
from pathlib import Path
import shutil
import subprocess
import unittest

from jtt808_server.dashboard import DashboardQueries
from jtt808_server.protocol import build_frame, parse_frame
from tests.fixtures import TERMINAL_ID
from tests.test_dashboard import DashboardFixture, NOW, SECOND_TERMINAL_ID


class BusStatusQueryTests(DashboardFixture):
    def test_latest_ping_and_location_are_per_terminal_unpaged_and_read_only(self):
        self._record_location(
            NOW.replace(hour=9),
            "2026-08-27T09:00:05.000Z",
            serial=40,
            terminal_id=SECOND_TERMINAL_ID,
            latitude=13.1,
            longitude=77.7,
        )
        self._record_message(
            0x0002, b"", "2026-08-27T12:00:00.000Z", accepted=True
        )
        self._record_message(
            0x0102, b"do-not-expose", "2026-08-27T12:00:00.000Z",
            accepted=False, error_code="authentication_failed",
        )
        before = list(self.store.connection.iterdump())
        queries = DashboardQueries(self.database_path, self.config)
        result = queries.snapshot(
            {"from": ["2026-08-27T11:55:00Z"], "limit": ["1"], "before_id": ["2"]},
            self.metrics, self.readiness, now=NOW,
        )
        self.assertEqual(result["locations"], [])
        statuses = result["bus_status"]
        self.assertEqual(
            [item["terminal_id"] for item in statuses],
            sorted([TERMINAL_ID, SECOND_TERMINAL_ID]),
        )
        by_id = {item["terminal_id"]: item for item in statuses}
        self.assertEqual(by_id[TERMINAL_ID]["last_ping"], {
            "received_at": "2026-08-27T12:00:00.000Z",
            "message_id": "0x0102",
            "accepted": False,
            "error_code": "authentication_failed",
        })
        latest = by_id[TERMINAL_ID]["latest_location"]
        self.assertTrue(latest["flags"]["zero_coordinate"])
        self.assertEqual(latest["received_at"], "2026-08-27T11:59:30.000Z")
        second = by_id[SECOND_TERMINAL_ID]
        self.assertEqual(second["last_ping"]["received_at"], "2026-08-27T09:00:05.000Z")
        self.assertEqual(second["latest_location"]["latitude"], 13.1)
        self.assertTrue(second["latest_location"]["flags"]["stale"])
        selected = queries.snapshot(
            {"terminal_id": [SECOND_TERMINAL_ID]}, self.metrics, self.readiness, now=NOW
        )
        self.assertEqual(selected["bus_status"], [second])
        all_selected = queries.snapshot(
            {"terminal_id": [TERMINAL_ID, SECOND_TERMINAL_ID]},
            self.metrics, self.readiness, now=NOW,
        )
        self.assertEqual(all_selected["bus_status"], statuses)
        serialized = json.dumps(statuses)
        for forbidden in (
            "do-not-expose", "live-device-secret", "raw_hex", "parsed_json",
            "body_sha256", "peer_ip", "peer_port", "error_detail",
        ):
            self.assertNotIn(forbidden, serialized)
        self.assertEqual(list(self.store.connection.iterdump()), before)

    def test_no_location_and_clock_correction_do_not_change_ping_time(self):
        message = parse_frame(build_frame(0x0002, SECOND_TERMINAL_ID, 1, b""))
        self.store.record_message(
            message, {}, listener="plain", peer_ip="192.0.2.50", peer_port=1234,
            accepted=True, message_name="heartbeat",
        )
        queries = DashboardQueries(self.database_path, self.config)
        result = queries.snapshot(
            {"terminal_id": [SECOND_TERMINAL_ID]}, self.metrics, self.readiness, now=NOW
        )
        status = result["bus_status"][0]
        self.assertIsNone(status["latest_location"])
        self.assertEqual(status["last_ping"]["message_id"], "0x0002")
        self.assertTrue(status["last_ping"]["accepted"])

        corrected = DashboardQueries(
            self.database_path, replace(self.config, gps_utc_offsets={TERMINAL_ID: 330})
        ).snapshot({"terminal_id": [TERMINAL_ID]}, self.metrics, self.readiness, now=NOW)
        baseline = queries.snapshot(
            {"terminal_id": [TERMINAL_ID]}, self.metrics, self.readiness, now=NOW
        )
        self.assertEqual(
            corrected["bus_status"][0]["last_ping"], baseline["bus_status"][0]["last_ping"]
        )
        location = corrected["bus_status"][0]["latest_location"]
        self.assertEqual(location["gps_time"], "2026-08-27T06:29:30.000Z")
        self.assertTrue(location["gps_timezone_configured"])
        self.assertTrue(location["flags"]["stale"])


class BusStatusAssetTests(unittest.TestCase):
    def test_bus_card_follows_map_and_is_expanded_without_opening_other_cards(self):
        class Tags(HTMLParser):
            def __init__(self):
                super().__init__()
                self.tags = []
                self.ancestors = []
                self.stack = []

            def handle_starttag(self, tag, attrs):
                self.tags.append((tag, dict(attrs)))
                self.ancestors.append(list(self.stack))
                if tag not in {"meta", "link", "input", "br"}:
                    self.stack.append(tag)

            def handle_endtag(self, tag):
                if tag in self.stack:
                    del self.stack[len(self.stack) - 1 - self.stack[::-1].index(tag):]

        assets = Path(__file__).parents[1] / "jtt808_server" / "dashboard_assets"
        parser = Tags()
        parser.feed((assets / "index.html").read_text(encoding="utf-8"))
        # The approved layout places a permanently visible bus rail beside the map.
        for control in ("map-canvas", "fleet-list"):
            index = next(i for i, (_, attrs) in enumerate(parser.tags) if attrs.get("id") == control)
            self.assertNotIn("hidden", parser.tags[index][1])
            self.assertNotIn("details", parser.ancestors[index])
            self.assertNotIn("dialog", parser.ancestors[index])
        secondary = [attrs for tag, attrs in parser.tags if tag in {"details", "dialog"}]
        self.assertTrue(secondary)
        self.assertTrue(all("open" not in attrs for attrs in secondary))
        self.assertTrue(any(attrs.get("id") == "report-dialog" for attrs in secondary))
        self.assertTrue(any(attrs.get("id") == "diagnostics-dialog" for attrs in secondary))

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for dashboard JavaScript tests")
    def test_bus_table_labels_age_timer_missing_data_warnings_and_safe_text(self):
        assets = Path(__file__).parents[1] / "jtt808_server" / "dashboard_assets"
        runner = Path(__file__).with_name("dashboard_controls.js")
        completed = subprocess.run(
            ["node", str(runner), str(assets), "bus-status"],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
