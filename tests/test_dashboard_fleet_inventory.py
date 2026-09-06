from __future__ import annotations

from contextlib import closing
from dataclasses import replace
import json
import sqlite3
from unittest.mock import patch

from jtt808_server.dashboard import DashboardQueries, DashboardQueryError
from jtt808_server.protocol import build_frame, parse_frame
from tests.fixtures import TERMINAL_ID
from tests.test_dashboard import DashboardFixture, NOW, SECOND_TERMINAL_ID


HEARTBEAT_TERMINAL_ID = "000000000003"
REJECTED_TERMINAL_ID = "00000000000000000004"


class DashboardFleetInventoryTests(DashboardFixture):
    def setUp(self):
        super().setUp()
        for serial, hour in ((40, 9), (41, 11)):
            timestamp = NOW.replace(hour=hour)
            self._record_location(
                timestamp,
                timestamp.isoformat(timespec="milliseconds"),
                serial=serial,
                terminal_id=SECOND_TERMINAL_ID,
                latitude=13.1,
                longitude=77.7,
            )
        self._record_contact(
            HEARTBEAT_TERMINAL_ID, "2026-08-27T11:59:50.000Z", accepted=True
        )
        self._record_contact(
            REJECTED_TERMINAL_ID, "2026-08-27T11:59:55.000Z", accepted=False
        )
        self.queries = DashboardQueries(self.database_path, self.config)

    def _record_contact(self, terminal_id, received_at, *, accepted, serial=80):
        message = parse_frame(build_frame(
            0x0002 if accepted else 0x0102,
            terminal_id,
            serial,
            b"" if accepted else b"inventory-only-secret",
            protocol_version=1 if len(terminal_id) == 20 else None,
        ))
        result = self.store.record_message(
            message,
            {"private_payload": "inventory-private-payload"},
            listener="plain",
            peer_ip="192.0.2.88",
            peer_port=41088,
            accepted=accepted,
            message_name="heartbeat" if accepted else "authentication",
            error_code=None if accepted else "device_not_allowed",
            error_detail=None if accepted else "inventory-private-diagnostic",
        )
        self.store.connection.execute(
            "UPDATE raw_frames SET received_at = ? WHERE id = ?",
            (received_at, result.raw_frame_id),
        )
        self.store.connection.commit()

    def _snapshot(self, query):
        return self.queries.snapshot(query, self.metrics, self.readiness, now=NOW)

    def test_omitted_and_empty_fleet_preserve_response_shape_and_values(self):
        query = {"terminal_id": [SECOND_TERMINAL_ID], "playback": ["all"]}
        ordinary = self._snapshot(query)
        self.assertNotIn("observed_buses", ordinary)
        self.assertEqual(self._snapshot({**query, "fleet": [""]}), ordinary)
        full = self._snapshot({"scope": ["all"]})
        requested = self._snapshot({"scope": ["all"], "fleet": ["all"]})
        self.assertEqual(requested.pop("observed_buses"), full["bus_status"])
        self.assertEqual(requested, full)

    def test_selected_reports_counts_and_replay_remain_selected(self):
        for playback_scope in ("all", "window"):
            with self.subTest(playback=playback_scope):
                query = {
                    "terminal_id": [SECOND_TERMINAL_ID],
                    "from": ["2026-08-27T10:00:00Z"],
                    "to": ["2026-08-27T12:00:00Z"],
                    "limit": ["1"],
                    "playback": [playback_scope],
                }
                ordinary = self._snapshot(query)
                result = self._snapshot({**query, "fleet": ["all"]})
                inventory = result.pop("observed_buses")
                self.assertEqual(result, ordinary)
                self.assertEqual(result["counts"]["received"], 1)
                self.assertEqual(result["counts"]["locations"], 1)
                self.assertEqual(len(result["locations"]), 1)
                self.assertEqual(
                    len(result["playback"]["locations"]),
                    2 if playback_scope == "all" else 1,
                )
                for field in ("bus_status", "locations"):
                    self.assertEqual(
                        {item["terminal_id"] for item in result[field]},
                        {SECOND_TERMINAL_ID},
                    )
                for field in ("buses", "locations"):
                    self.assertEqual(
                        {item["terminal_id"] for item in result["playback"][field]},
                        {SECOND_TERMINAL_ID},
                    )
                self.assertEqual(
                    {item["terminal_id"] for item in inventory},
                    {TERMINAL_ID, SECOND_TERMINAL_ID,
                     HEARTBEAT_TERMINAL_ID, REJECTED_TERMINAL_ID},
                )

    def test_inventory_ignores_selection_receive_window_and_report_pagination(self):
        full = self._snapshot({"scope": ["all"]})["bus_status"]
        queries = (
            {"terminal_id": [TERMINAL_ID], "scope": ["all"], "limit": ["1"]},
            {
                "terminal_id": [HEARTBEAT_TERMINAL_ID, SECOND_TERMINAL_ID],
                "from": ["2026-08-27T11:55:00Z"],
                "to": ["2026-08-27T11:56:00Z"],
                "limit": ["1"],
                "before_id": ["1"],
            },
        )
        for query in queries:
            with self.subTest(query=query):
                ordinary = self._snapshot(query)
                result = self._snapshot({**query, "fleet": ["all"]})
                self.assertEqual(result.pop("observed_buses"), full)
                self.assertEqual(result, ordinary)
        self.assertEqual(result["locations"], [])
        self.assertEqual(result["counts"]["received"], 0)
        self.assertEqual(result["counts"]["locations"], 0)

    def test_unselected_contacts_and_latest_invalid_fix_keep_safe_status_semantics(self):
        self.queries = DashboardQueries(
            self.database_path, replace(self.config, gps_utc_offsets={TERMINAL_ID: 330})
        )
        result = self._snapshot({
            "terminal_id": [SECOND_TERMINAL_ID], "fleet": ["all"],
        })
        statuses = {item["terminal_id"]: item for item in result["observed_buses"]}
        for terminal_id, time, message_id, accepted, error_code in (
            (HEARTBEAT_TERMINAL_ID, "2026-08-27T11:59:50.000Z", "0x0002", True, None),
            (REJECTED_TERMINAL_ID, "2026-08-27T11:59:55.000Z",
             "0x0102", False, "device_not_allowed"),
        ):
            with self.subTest(terminal=terminal_id):
                self.assertEqual(statuses[terminal_id]["last_ping"], {
                    "received_at": time, "message_id": message_id,
                    "accepted": accepted, "error_code": error_code,
                })
                self.assertIsNone(statuses[terminal_id]["latest_location"])
        latest = statuses[TERMINAL_ID]["latest_location"]
        self.assertEqual(latest["received_at"], "2026-08-27T11:59:30.000Z")
        self.assertEqual(latest["gps_time"], "2026-08-27T06:29:30.000Z")
        self.assertTrue(latest["gps_timezone_configured"])
        self.assertTrue(latest["flags"]["zero_coordinate"])
        self.assertTrue(latest["flags"]["stale"])
        self.assertEqual(
            statuses[TERMINAL_ID]["last_ping"]["received_at"],
            "2026-08-27T11:59:30.000Z",
        )

    def test_successive_polls_refresh_unselected_buses_and_discover_new_identity(self):
        query = {
            "terminal_id": [SECOND_TERMINAL_ID], "fleet": ["all"], "playback": ["all"],
        }
        first = self._snapshot(query)
        for terminal_id, accepted in (
            (HEARTBEAT_TERMINAL_ID, True), (REJECTED_TERMINAL_ID, False),
        ):
            self._record_contact(
                terminal_id, "2026-08-27T12:00:00.000Z", accepted=accepted, serial=81
            )
            self._record_contact(
                terminal_id, "2026-08-27T10:00:00.000Z", accepted=accepted, serial=82
            )
        new_terminal = "000000000005"
        self._record_contact(
            new_terminal, "2026-08-27T11:59:59.000Z", accepted=True
        )
        second = self._snapshot(query)
        statuses = {item["terminal_id"]: item for item in second["observed_buses"]}
        for terminal_id in (HEARTBEAT_TERMINAL_ID, REJECTED_TERMINAL_ID):
            self.assertEqual(
                statuses[terminal_id]["last_ping"]["received_at"],
                "2026-08-27T12:00:00.000Z",
            )
        self.assertIn(new_terminal, statuses)
        self.assertEqual(len(second["observed_buses"]), len(first["observed_buses"]) + 1)
        for field in ("bus_status", "counts", "locations", "playback", "device_activity"):
            self.assertEqual(second[field], first[field])

    def test_inventory_is_sanitized_and_uses_read_only_connection(self):
        before = list(self.store.connection.iterdump())
        result = self._snapshot({
            "terminal_id": [SECOND_TERMINAL_ID], "fleet": ["all"], "playback": ["all"],
        })
        serialized = json.dumps(result)
        for forbidden in (
            "inventory-only-secret", "inventory-private-payload",
            "inventory-private-diagnostic", "live-device-secret", "wrong-secret",
            "192.0.2.88", "198.51.100.77", "raw_hex", "raw_bytes", "body_hex",
            "body_sha256", "event_key", "parsed_json", "private_payload",
            "peer_ip", "peer_port", "error_detail", "authentication_code",
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, serialized)
        for status in result["observed_buses"]:
            self.assertEqual(set(status), {"terminal_id", "last_ping", "latest_location"})
            self.assertEqual(
                set(status["last_ping"]),
                {"received_at", "message_id", "accepted", "error_code"},
            )
        with closing(self.queries._connect()) as connection:
            self.assertEqual(connection.execute("PRAGMA query_only").fetchone()[0], 1)
            with self.assertRaises(sqlite3.OperationalError):
                connection.execute("UPDATE raw_frames SET accepted = 0")
        self.assertEqual(list(self.store.connection.iterdump()), before)

    def test_bus_status_is_loaded_only_once_with_requested_scope(self):
        for fleet in (None, "", "all"):
            with self.subTest(fleet=fleet):
                query = {"terminal_id": [SECOND_TERMINAL_ID]}
                if fleet is not None:
                    query["fleet"] = [fleet]
                with patch.object(
                    self.queries, "_bus_status", wraps=self.queries._bus_status
                ) as statuses, patch.object(
                    self.queries, "_connect", wraps=self.queries._connect
                ) as connect:
                    self._snapshot(query)
                statuses.assert_called_once()
                connect.assert_called_once()
                self.assertEqual(
                    statuses.call_args.args[2],
                    [] if fleet == "all" else [SECOND_TERMINAL_ID],
                )

    def test_invalid_or_repeated_fleet_values_are_rejected_before_database_read(self):
        for values in (["selected"], ["none"], ["ALL"], ["1"], ["all", "all"]):
            with self.subTest(values=values), patch.object(self.queries, "_connect") as connect:
                with self.assertRaisesRegex(DashboardQueryError, "fleet"):
                    self._snapshot({"fleet": values})
                connect.assert_not_called()
