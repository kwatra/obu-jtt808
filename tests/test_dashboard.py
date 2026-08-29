from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
import http.client
import json
from pathlib import Path
import tempfile
import unittest
import urllib.error
import urllib.request

from jtt808_server.config import DashboardConfig, ServerConfig
from jtt808_server.dashboard import (
    DashboardQueryError,
    DashboardQueries,
    DashboardServer,
    build_route_trails,
)
from jtt808_server.observability import Metrics
from jtt808_server.protocol import build_frame, parse_frame, parse_message_body
from jtt808_server.storage import SQLiteStore
from jtt808_simulator.client import build_location_body
from jtt808_simulator.config import SimulatorConfig, TrafficConfig
from tests.fixtures import TERMINAL_ID


NOW = datetime(2026, 8, 27, 12, 0, tzinfo=timezone.utc)


class DashboardFixture(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.database_path = str(Path(self.temporary.name) / "dashboard.sqlite3")
        self.store = SQLiteStore(self.database_path)
        self.store.open()
        self.config = DashboardConfig(
            enabled=True,
            host="127.0.0.1",
            port=0,
            stale_after_seconds=300,
            clock_skew_seconds=60,
            default_history_hours=6,
            max_locations=500,
        )
        self.metrics = Metrics()
        self.metrics.set_gauge("active_connections", 1)
        self.metrics.set_gauge("configured_devices", 1)
        self.metrics.increment("connections_total", 3, listener="plain")
        self._seed()

    def tearDown(self):
        self.store.close()
        self.temporary.cleanup()

    def _record_location(
        self,
        gps_time: datetime,
        received_at: str,
        *,
        serial: int,
        latitude: float = 12.9716,
        longitude: float = 77.5946,
        speed_kph: float = 18.0,
    ) -> int:
        simulator = SimulatorConfig(
            traffic=TrafficConfig(
                location_count=1,
                latitude=latitude,
                longitude=longitude,
                speed_kph=speed_kph,
                include_chemito_extensions=True,
            )
        )
        message = parse_frame(
            build_frame(
                0x0200,
                TERMINAL_ID,
                serial,
                build_location_body(simulator, gps_time, 0),
            )
        )
        result = self.store.record_message(
            message,
            parse_message_body(message),
            listener="plain",
            peer_ip="198.51.100.77",
            peer_port=40000 + serial,
            accepted=True,
            message_name="location_report",
        )
        assert self.store.connection is not None
        self.store.connection.execute(
            "UPDATE raw_frames SET received_at = ? WHERE id = ?",
            (received_at, result.raw_frame_id),
        )
        self.store.connection.execute(
            "UPDATE locations SET first_received_at = ? WHERE raw_frame_id = ?",
            (received_at, result.raw_frame_id),
        )
        self.store.connection.commit()
        return result.raw_frame_id

    def _record_message(
        self,
        message_id: int,
        body: bytes,
        received_at: str,
        *,
        accepted: bool,
        error_code: str | None = None,
    ) -> None:
        message = parse_frame(build_frame(message_id, TERMINAL_ID, message_id, body))
        result = self.store.record_message(
            message,
            {"authentication_code_length": len(body), "matched": accepted},
            listener="plain",
            peer_ip="198.51.100.77",
            peer_port=41000,
            accepted=accepted,
            message_name="authentication" if message_id == 0x0102 else "heartbeat",
            error_code=error_code,
            error_detail="sensitive diagnostic must not leave server" if error_code else None,
        )
        assert self.store.connection is not None
        self.store.connection.execute(
            "UPDATE raw_frames SET received_at = ? WHERE id = ?",
            (received_at, result.raw_frame_id),
        )
        self.store.connection.commit()

    def _seed(self) -> None:
        self._record_message(
            0x0102,
            b"live-device-secret",
            "2026-08-27T11:58:00.000Z",
            accepted=True,
        )
        self._record_message(0x0002, b"", "2026-08-27T11:58:30.000Z", accepted=True)
        self._record_message(
            0x0102,
            b"wrong-secret",
            "2026-08-27T11:58:40.000Z",
            accepted=False,
            error_code="authentication_failed",
        )
        self._record_location(
            datetime(2026, 8, 27, 11, 59, tzinfo=timezone.utc),
            "2026-08-27T11:59:10.000Z",
            serial=1,
        )
        self._record_location(
            datetime(2026, 8, 27, 11, 59, tzinfo=timezone.utc),
            "2026-08-27T11:59:12.000Z",
            serial=5,
        )
        self._record_location(
            datetime(2026, 8, 27, 11, 59, tzinfo=timezone.utc),
            "2026-08-27T11:59:15.000Z",
            serial=2,
            speed_kph=19.0,
        )
        self._record_location(
            datetime(2026, 8, 27, 11, 50, tzinfo=timezone.utc),
            "2026-08-27T11:59:20.000Z",
            serial=3,
        )
        self._record_location(
            datetime(2026, 8, 27, 11, 59, 30, tzinfo=timezone.utc),
            "2026-08-27T11:59:30.000Z",
            serial=4,
            latitude=0,
            longitude=0,
        )

    @staticmethod
    def readiness():
        return True, {"database": "open", "listeners": ["plain"]}


class DashboardQueryTests(DashboardFixture):
    def test_route_trails_use_gps_order_group_terminals_and_break_gaps(self):
        def location(
            terminal_id: str,
            gps_time: str,
            received_at: str,
            latitude: float,
            *,
            positioned: bool = True,
        ) -> dict[str, object]:
            return {
                "terminal_id": terminal_id,
                "gps_time": gps_time,
                "received_at": received_at,
                "latitude": latitude,
                "longitude": 77.5,
                "positioned": positioned,
                "flags": {"zero_coordinate": False, "clock_skewed": True},
            }

        locations = [
            location(TERMINAL_ID, "2026-08-27T00:01:00Z", "2026-08-27T02:00:05Z", 12.2),
            location(TERMINAL_ID, "2026-08-27T00:00:00Z", "2026-08-27T02:00:06Z", 12.0),
            location(TERMINAL_ID, "2026-08-27T00:01:00Z", "2026-08-27T02:00:04Z", 12.1),
            location(TERMINAL_ID, "2026-08-27T00:20:00Z", "2026-08-27T02:00:01Z", 13.0),
            location(TERMINAL_ID, "2026-08-27T00:21:00Z", "2026-08-27T02:00:02Z", 13.1),
            location("000000000002", "2026-08-27T00:00:00Z", "2026-08-27T02:00:03Z", 14.0),
            location("000000000002", "2026-08-27T00:01:00Z", "2026-08-27T02:00:07Z", 14.1),
            location("000000000002", "2026-08-27T00:02:00Z", "2026-08-27T02:00:08Z", 15.0, positioned=False),
        ]

        trails = build_route_trails(locations, gap_seconds=300)

        self.assertEqual(len(trails), 3)
        terminal_trails = [
            trail for trail in trails if trail["terminal_id"] == TERMINAL_ID
        ]
        self.assertEqual(len(terminal_trails), 2)
        self.assertEqual(terminal_trails[0]["points"][0]["latitude"], 12.0)
        self.assertEqual(terminal_trails[0]["points"][1]["latitude"], 12.1)
        self.assertTrue(
            all(
                point["speed_source"] == "inferred" and point["speed_kph"] > 0
                for point in terminal_trails[0]["points"]
            )
        )
        self.assertEqual(
            terminal_trails[0]["points"][0]["received_at"],
            "2026-08-27T02:00:06Z",
        )
        self.assertEqual(
            [point["latitude"] for point in terminal_trails[1]["points"]],
            [13.0, 13.1],
        )

    def test_route_trails_split_and_label_route_changes(self):
        def location(minute: int, latitude: float, route_number: str) -> dict[str, object]:
            timestamp = f"2026-08-27T00:0{minute}:00Z"
            return {
                "terminal_id": TERMINAL_ID,
                "gps_time": timestamp,
                "received_at": timestamp,
                "latitude": latitude,
                "longitude": 77.5,
                "positioned": True,
                "route_number": route_number,
                "flags": {"zero_coordinate": False},
            }

        trails = build_route_trails(
            [
                location(0, 12.0, "A1"),
                location(1, 12.1, "A1"),
                location(2, 12.2, "B7"),
                location(3, 12.3, "B7"),
            ],
            gap_seconds=300,
        )

        self.assertEqual([trail["route_number"] for trail in trails], ["A1", "B7"])
        self.assertEqual(
            [[point["latitude"] for point in trail["points"]] for trail in trails],
            [[12.0, 12.1], [12.2, 12.3]],
        )

    def test_route_trails_preserve_reported_speed_over_inference(self):
        def location(minute: int, latitude: float, speed_kph: float | None):
            timestamp = f"2026-08-27T00:0{minute}:00Z"
            return {
                "terminal_id": TERMINAL_ID,
                "gps_time": timestamp,
                "received_at": timestamp,
                "latitude": latitude,
                "longitude": 77.5,
                "positioned": True,
                "speed_kph": speed_kph,
                "direction_degrees": 45,
                "flags": {"zero_coordinate": False},
            }

        trail = build_route_trails(
            [location(0, 12.0, 12.5), location(1, 12.1, None)], gap_seconds=300
        )[0]

        self.assertEqual(trail["points"][0]["speed_kph"], 12.5)
        self.assertEqual(trail["points"][0]["speed_source"], "obu")
        self.assertGreater(trail["points"][1]["speed_kph"], 0)
        self.assertEqual(trail["points"][1]["speed_source"], "inferred")

    def test_snapshot_is_bounded_safe_and_flags_critical_edge_cases(self):
        result = DashboardQueries(self.database_path, self.config).snapshot(
            {
                "terminal_id": [TERMINAL_ID],
                "from": ["2026-08-27T11:45:00Z"],
                "to": ["2026-08-27T12:00:00Z"],
                "limit": ["20"],
            },
            self.metrics,
            self.readiness,
            now=NOW,
        )

        self.assertEqual(result["counts"]["received"], 8)
        self.assertEqual(result["counts"]["accepted"], 7)
        self.assertEqual(result["counts"]["rejected"], 1)
        self.assertEqual(result["counts"]["duplicates"], 1)
        self.assertEqual(result["counts"]["auth_successes"], 1)
        self.assertEqual(result["counts"]["auth_failures"], 1)
        self.assertEqual(result["counts"]["heartbeats"], 1)
        self.assertEqual(result["counts"]["timestamp_conflicts"], 1)
        self.assertEqual(result["connections"]["active"], 1)
        self.assertEqual(result["connections"]["opened_since_start"], 3)

        self.assertTrue(result["latest_observed_location"]["flags"]["zero_coordinate"])
        self.assertNotEqual(result["latest_valid_location"]["latitude"], 0)
        latest = result["latest_valid_location"]
        self.assertIsNotNone(latest["mileage_km"])
        self.assertIsNotNone(latest["recorder_speed_kph"])
        self.assertIsNotNone(latest["satellite_count"])
        self.assertIsNotNone(latest["signal_strength"])
        self.assertIsNotNone(latest["supply_voltage_v"])
        self.assertIsNone(latest["route_number"])
        self.assertTrue(latest["location_extensions"])
        self.assertTrue(result["message_breakdown"])
        out_of_order = next(
            item for item in result["locations"] if item["gps_time"].startswith("2026-08-27T11:50")
        )
        self.assertTrue(out_of_order["flags"]["out_of_order"])
        self.assertTrue(out_of_order["flags"]["clock_skewed"])
        self.assertTrue(out_of_order["flags"]["stale"])
        # The only distinct positioned fixes are separated by nine minutes,
        # so the five-minute route-gap policy correctly draws no connecting line.
        self.assertEqual(result["trails"], [])

        serialized = json.dumps(result)
        self.assertNotIn("live-device-secret", serialized)
        self.assertNotIn("wrong-secret", serialized)
        self.assertNotIn("198.51.100.77", serialized)
        self.assertNotIn("sensitive diagnostic", serialized)
        self.assertNotIn("raw_hex", serialized)

    def test_device_details_allowlist_vendor_data_and_exclude_raw_payloads(self):
        def record(
            message_id: int,
            body: bytes,
            parsed: dict[str, object],
            name: str,
        ) -> None:
            message = parse_frame(build_frame(message_id, TERMINAL_ID, message_id, body))
            self.store.record_message(
                message,
                parsed,
                listener="plain",
                peer_ip="198.51.100.99",
                peer_port=42000,
                accepted=True,
                message_name=name,
            )

        record(
            0x0100,
            b"\x00" * 37,
            {
                "province": 7,
                "city": 9,
                "manufacturer": "Chemito",
                "terminal_model": "Pilot OBU",
                "terminal_hardware_id": "HW-123",
                "plate_colour": 2,
                "plate": "BUS-42",
            },
            "registration",
        )
        record(
            0x0B12,
            b'{"ES":3}',
            {"text": '{"ES":3}', "raw_hex": "AUTH-SHOULD-NOT-LEAK"},
            "chemito_json_status",
        )
        record(
            0x0FF0,
            b"\x00" * 24,
            {
                "window_start": "2026-08-27T00:00:00Z",
                "window_end": "2026-08-27T01:00:00Z",
                "counters": [1, 2, 3],
                "meaning_unverified": True,
            },
            "chemito_time_window",
        )
        assert self.store.connection is not None
        self.store.connection.commit()

        result = DashboardQueries(self.database_path, self.config).snapshot(
            {"terminal_id": [TERMINAL_ID], "scope": ["all"]},
            self.metrics,
            self.readiness,
            now=NOW,
        )

        detail = result["device_details"][0]
        self.assertEqual(detail["registration"]["manufacturer"], "Chemito")
        self.assertEqual(detail["registration"]["terminal_hardware_id"], "HW-123")
        self.assertEqual(detail["vendor_status"]["es"], 3)
        self.assertEqual(detail["time_window"]["counters"], [1, 2, 3])
        serialized = json.dumps(result)
        self.assertNotIn("AUTH-SHOULD-NOT-LEAK", serialized)
        self.assertNotIn("198.51.100.99", serialized)
        self.assertNotIn("raw_hex", serialized)

    def test_event_log_is_bounded_paginated_and_excludes_sensitive_fields(self):
        queries = DashboardQueries(self.database_path, self.config)
        first = queries.event_log(
            {"terminal_id": [TERMINAL_ID], "status": ["all"], "limit": ["2"]}
        )

        self.assertEqual(len(first["entries"]), 2)
        self.assertTrue(first["pagination"]["has_older"])
        self.assertIsNotNone(first["pagination"]["next_before_id"])
        entry = first["entries"][0]
        self.assertIn("message_id", entry)
        self.assertIn("checksum_ok", entry)
        self.assertNotIn("raw", entry)
        self.assertNotIn("body", entry)
        self.assertNotIn("peer_ip", entry)
        self.assertNotIn("peer_port", entry)
        self.assertNotIn("error_detail", entry)
        serialized = json.dumps(first)
        self.assertNotIn("192.0.2.10", serialized)
        self.assertNotIn("sensitive diagnostic", serialized)

        second = queries.event_log(
            {
                "terminal_id": [TERMINAL_ID],
                "status": ["all"],
                "limit": ["2"],
                "before_id": [str(first["pagination"]["next_before_id"])],
            }
        )
        self.assertTrue(
            {item["id"] for item in first["entries"]}.isdisjoint(
                {item["id"] for item in second["entries"]}
            )
        )

        with self.assertRaisesRegex(DashboardQueryError, "status"):
            queries.event_log({"status": ["unknown"]})
        with self.assertRaisesRegex(DashboardQueryError, "between 1 and 500"):
            queries.event_log({"limit": ["501"]})

    def test_query_rejects_unsafe_or_unbounded_filters(self):
        queries = DashboardQueries(self.database_path, self.config)
        with self.assertRaisesRegex(ValueError, "terminal_id"):
            queries.snapshot(
                {"terminal_id": ["../../data"], "from": ["2026-08-27T11:00:00Z"]},
                self.metrics,
                self.readiness,
                now=NOW,
            )
        with self.assertRaisesRegex(ValueError, "31 days"):
            queries.snapshot(
                {
                    "from": ["2026-01-01T00:00:00Z"],
                    "to": ["2026-08-27T12:00:00Z"],
                },
                self.metrics,
                self.readiness,
                now=NOW,
            )
        with self.assertRaisesRegex(ValueError, "limit"):
            queries.snapshot(
                {"limit": ["501"]}, self.metrics, self.readiness, now=NOW
            )

    def test_all_retained_data_is_browsable_in_bounded_pages(self):
        queries = DashboardQueries(self.database_path, self.config)
        first = queries.snapshot(
            {"scope": ["all"], "limit": ["2"]},
            self.metrics,
            self.readiness,
            now=NOW,
        )
        self.assertIsNone(first["filters"]["from"])
        self.assertEqual(first["counts"]["received"], 8)
        self.assertEqual(first["counts"]["locations"], 4)
        self.assertEqual(len(first["locations"]), 2)
        self.assertTrue(first["pagination"]["has_more"])

        second = queries.snapshot(
            {
                "scope": ["all"],
                "limit": ["2"],
                "before_id": [str(first["pagination"]["next_before_id"])],
            },
            self.metrics,
            self.readiness,
            now=NOW,
        )
        self.assertEqual(len(second["locations"]), 2)
        first_times = {item["received_at"] for item in first["locations"]}
        second_times = {item["received_at"] for item in second["locations"]}
        self.assertTrue(first_times.isdisjoint(second_times))


class DashboardHttpTests(DashboardFixture):
    def setUp(self):
        super().setUp()
        self.server = DashboardServer(
            self.config, self.database_path, self.metrics, self.readiness
        )
        self.server.start()

    def tearDown(self):
        self.server.stop()
        super().tearDown()

    def test_dashboard_and_api_have_security_headers_and_no_cors(self):
        base = f"http://127.0.0.1:{self.server.port}"
        with urllib.request.urlopen(f"{base}/", timeout=2) as response:
            html = response.read().decode("utf-8")
            self.assertEqual(response.status, 200)
            self.assertIn("JT/T 808 Pilot Operations", html)
            self.assertIn('id="warning-dots-toggle"', html)
            self.assertIn('id="warning-dots-toggle" type="checkbox">', html)
            self.assertIn('id="play-route"', html)
            self.assertIn('id="playback-speed"', html)
            self.assertIn('id="advanced-menu"', html)
            self.assertIn('id="log-viewer"', html)
            self.assertIn('class="panel-disclosure" open', html)
            self.assertIn('id="map-panel" open', html)
            self.assertIn('class="detail-disclosure" open', html)
            self.assertIn("default-src 'self'", response.headers["Content-Security-Policy"])
            self.assertEqual(response.headers["X-Frame-Options"], "DENY")
            self.assertIsNone(response.headers["Access-Control-Allow-Origin"])

        with urllib.request.urlopen(f"{base}/assets/dashboard.js", timeout=2) as response:
            javascript = response.read().decode("utf-8")
            self.assertIn("function toggleWarningDots()", javascript)
            self.assertIn("function togglePlayback()", javascript)
            self.assertIn("function speedColor(speedKph)", javascript)
            self.assertIn("state.warningMarkerLayer", javascript)

        url = (
            f"{base}/api/dashboard?from=2026-08-27T11%3A45%3A00Z"
            "&to=2026-08-27T12%3A00%3A00Z"
        )
        with urllib.request.urlopen(url, timeout=2) as response:
            payload = json.load(response)
            self.assertEqual(payload["counts"]["received"], 8)
            self.assertEqual(response.headers["Cache-Control"], "no-store")

        with urllib.request.urlopen(f"{base}/api/logs?limit=2", timeout=2) as response:
            payload = json.load(response)
            self.assertEqual(len(payload["entries"]), 2)
            self.assertIn("raw_frame", payload["redacted_fields"])
            self.assertEqual(response.headers["Cache-Control"], "no-store")

    def test_dns_rebinding_host_and_mutating_methods_are_rejected(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=2)
        connection.putrequest("GET", "/api/dashboard", skip_host=True)
        connection.putheader("Host", "attacker.example")
        connection.endheaders()
        response = connection.getresponse()
        self.assertEqual(response.status, 421)
        response.read()
        connection.close()

        request = urllib.request.Request(
            f"http://127.0.0.1:{self.server.port}/api/dashboard",
            method="POST",
        )
        with self.assertRaises(urllib.error.HTTPError) as raised:
            urllib.request.urlopen(request, timeout=2)
        self.assertEqual(raised.exception.code, 405)


class DashboardConfigTests(unittest.TestCase):
    def test_dashboard_is_disabled_by_default_and_must_stay_on_loopback(self):
        self.assertFalse(ServerConfig.from_environment().dashboard.enabled)
        with self.assertRaisesRegex(ValueError, "loopback"):
            ServerConfig.from_environment(
                {
                    "JTT808_PLAIN_ENABLED": "true",
                    "JTT808_DASHBOARD_ENABLED": "true",
                    "JTT808_DASHBOARD_HOST": "0.0.0.0",
                }
            )

    def test_tile_configuration_requires_secure_url_and_attribution(self):
        base = ServerConfig.from_environment().dashboard
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            replace(
                ServerConfig.from_environment(),
                dashboard=replace(
                    base,
                    enabled=True,
                    tile_url="http://tiles.example/{z}/{x}/{y}.png",
                    tile_attribution="Map data",
                    tile_attribution_url="https://tiles.example/copyright",
                ),
            ).validate()
        with self.assertRaisesRegex(ValueError, "attribution"):
            replace(
                ServerConfig.from_environment(),
                dashboard=replace(
                    base,
                    enabled=True,
                    tile_url="https://tile.openstreetmap.org/{z}/{x}/{y}.png",
                    tile_attribution_url="https://www.openstreetmap.org/copyright",
                ),
            ).validate()

        configured = ServerConfig.from_environment(
            {
                "JTT808_PLAIN_ENABLED": "true",
                "JTT808_DASHBOARD_ENABLED": "true",
                "JTT808_DASHBOARD_TILE_URL": "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
                "JTT808_DASHBOARD_TILE_ATTRIBUTION": "© OpenStreetMap contributors",
                "JTT808_DASHBOARD_TILE_ATTRIBUTION_URL": "https://www.openstreetmap.org/copyright",
            }
        )
        self.assertEqual(
            configured.dashboard.tile_url,
            "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
        )
        with self.assertRaisesRegex(ValueError, "query parameters"):
            replace(
                configured,
                dashboard=replace(
                    configured.dashboard,
                    tile_url="https://tiles.example/{z}/{x}/{y}.png?token=secret",
                ),
            ).validate()


if __name__ == "__main__":
    unittest.main()
