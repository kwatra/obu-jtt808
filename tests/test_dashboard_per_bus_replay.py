"""Per-bus replay reads must not inherit the report table's global page."""
from dataclasses import replace
from datetime import timedelta
import json
from unittest.mock import patch

from jtt808_server.dashboard import DashboardQueries, DashboardQueryError
from jtt808_server.protocol import build_frame, parse_frame
from tests.fixtures import TERMINAL_ID
from tests.test_dashboard import DashboardFixture, NOW, SECOND_TERMINAL_ID


class PerBusReplayTests(DashboardFixture):
    def _seed(self):
        for index in range(2):
            when = NOW - timedelta(days=3) + timedelta(seconds=index * 30)
            self._record_location(
                when, when.isoformat(), serial=index + 1,
                terminal_id=SECOND_TERMINAL_ID, latitude=14 + index * 0.01,
            )
        for index in range(3):
            when = NOW - timedelta(minutes=5 - index)
            self._record_location(
                when, when.isoformat(), serial=index + 3,
                latitude=12 + index * 0.01,
            )
        self.store.record_message(
            parse_frame(build_frame(0x0002, "000000000003", 1, b"")),
            {}, listener="plain", peer_ip="198.51.100.9", peer_port=1234,
            accepted=True, message_name="heartbeat",
        )

    def _snapshot(self, **extra):
        query = {
            "from": [(NOW - timedelta(hours=1)).isoformat()],
            "to": [NOW.isoformat()],
            "limit": ["1"],
            **extra,
        }
        return DashboardQueries(self.database_path, replace(self.config, max_locations=2)).snapshot(
            query, self.metrics, lambda: (True, {"database": "open", "listeners": ["plain"]}), now=NOW,
        )

    def test_all_time_replay_is_bounded_per_bus_not_by_report_page(self):
        before = self.store.connection.execute("SELECT COUNT(*) FROM raw_frames").fetchone()[0]
        result = self._snapshot(playback=["all"])
        self.assertEqual(len(result["locations"]), 1)
        self.assertEqual(result["locations"][0]["terminal_id"], TERMINAL_ID)
        self.assertEqual(result["counts"]["locations"], 3)
        replay = result["playback"]
        self.assertEqual(replay["scope"], "all")
        self.assertEqual(replay["per_bus_limit"], 2)
        self.assertIsNone(replay["from"])
        self.assertEqual(len(replay["locations"]), 4)
        self.assertEqual({row["terminal_id"] for row in replay["locations"]}, {TERMINAL_ID, SECOND_TERMINAL_ID})
        buses = {bus["terminal_id"]: bus for bus in replay["buses"]}
        self.assertEqual(buses[SECOND_TERMINAL_ID]["loaded_reports"], 2)
        self.assertFalse(buses[SECOND_TERMINAL_ID]["has_more"])
        self.assertTrue(buses[TERMINAL_ID]["has_more"])
        self.assertEqual(buses["000000000003"]["loaded_reports"], 0)
        self.assertEqual({trail["terminal_id"] for trail in replay["trails"]}, {TERMINAL_ID, SECOND_TERMINAL_ID})
        encoded = json.dumps(replay)
        for forbidden in ("peer_ip", "peer_port", "parsed_json", "body_hex", "raw_hex", "auth_code"):
            self.assertNotIn(f'"{forbidden}"', encoded)
        self.assertEqual(self.store.connection.execute("SELECT COUNT(*) FROM raw_frames").fetchone()[0], before)

    def test_report_pagination_does_not_remove_other_bus_replay(self):
        newest = self._snapshot(playback=["all"])
        older = self._snapshot(playback=["all"], before_id=[str(newest["pagination"]["next_before_id"])])
        self.assertNotEqual(newest["locations"], older["locations"])
        self.assertEqual(newest["playback"], older["playback"])

    def test_replay_window_and_bus_selection_are_explicit(self):
        window = self._snapshot(playback=["window"])
        self.assertEqual({row["terminal_id"] for row in window["playback"]["locations"]}, {TERMINAL_ID})
        selected = self._snapshot(playback=["all"], terminal_id=[SECOND_TERMINAL_ID])
        self.assertEqual(selected["locations"], [])
        self.assertEqual({row["terminal_id"] for row in selected["playback"]["locations"]}, {SECOND_TERMINAL_ID})
        self.assertEqual(len(selected["playback"]["buses"]), 1)
        self.assertNotIn("playback", self._snapshot())

    def test_invalid_or_excessive_replay_scope_is_rejected(self):
        with self.assertRaisesRegex(DashboardQueryError, "playback must"):
            self._snapshot(playback=["invalid"])
        ids = [{"terminal_id": f"{index:012d}"} for index in range(51)]
        with patch.object(DashboardQueries, "_terminals", return_value=ids):
            with self.assertRaisesRegex(DashboardQueryError, "at most 50"):
                self._snapshot(playback=["all"])
