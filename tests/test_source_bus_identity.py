"""Source-scoped test identities preserve wire evidence and known-bus behavior."""
import asyncio
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from jtt808_server import storage
from jtt808_server.config import DashboardConfig, DeviceRecord, DeviceRegistry, ServerConfig
from jtt808_server.dashboard import DashboardQueries, DashboardQueryError, _terminal_ids
from jtt808_server.observability import Metrics
from jtt808_server.protocol import build_frame, parse_frame, parse_message_body
from jtt808_server.service import ConnectionSession, JT808Service
from jtt808_simulator.client import build_location_body
from jtt808_simulator.config import SimulatorConfig, TrafficConfig
from tests.fixtures import TERMINAL_ID
from tests.test_can_protocol import can_body


ZERO = "0" * 12
PEERS = ("192.0.2.11", "192.0.2.12", "192.0.2.13", "192.0.2.14")
NOW = datetime(2026, 8, 1, tzinfo=timezone.utc)
RECEIVED = "2026-07-31T12:34:40.000+00:00"
BODY = build_location_body(
    SimulatorConfig(traffic=TrafficConfig(latitude=12.9, longitude=77.5, speed_kph=18)),
    datetime(2026, 7, 31, 12, 34, 38, tzinfo=timezone.utc), 0)


class SourceBusIdentityTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = str(Path(self.temp.name) / "identity.sqlite3")
        self.store = storage.SQLiteStore(self.path)
        self.store.open()
        self.addCleanup(self.store.close)
        self.config = DashboardConfig(enabled=True)
        self.queries = DashboardQueries(self.path, self.config)
        self.serial = 0

    def record(self, peer=PEERS[0], terminal=ZERO, body=BODY, message_id=512, accepted=True, port=41000):
        self.serial += 1
        message = parse_frame(build_frame(message_id, terminal, self.serial, body,
                                          protocol_version=1 if len(terminal) == 20 else None))
        parsed = parse_message_body(message)
        result = self.store.record_message(message, parsed, listener="plain", peer_ip=peer,
                                          peer_port=port, accepted=accepted, message_name="synthetic",
                                          error_code=None if accepted else "device_not_allowed")
        self.store.connection.execute("UPDATE raw_frames SET received_at=? WHERE id=?",
                                      (RECEIVED, result.raw_frame_id))
        self.store.connection.execute("UPDATE locations SET first_received_at=? WHERE raw_frame_id=?",
                                      (RECEIVED, result.raw_frame_id))
        self.store.connection.commit()
        return result

    def snapshot(self, **query):
        return self.queries.snapshot(
            {key: [str(value)] for key, value in query.items()}, Metrics(),
            lambda: (True, {"database": "open", "listeners": ["plain"]}), now=NOW)

    def test_same_zero_body_is_distinct_by_source_but_retransmissions_still_deduplicate(self):
        first = self.record()
        second = self.record(PEERS[1])
        replay = self.record(PEERS[0], port=42000)
        self.assertFalse(first.duplicate)
        self.assertFalse(second.duplicate)
        self.assertFalse(second.timestamp_conflict)
        self.assertTrue(replay.duplicate)
        self.assertEqual(self.store.counts(), {"raw_frames": 3, "messages": 3, "locations": 2, "duplicates": 1})
        for row in self.store.connection.execute("SELECT terminal_id,raw FROM raw_frames"):
            self.assertEqual(row["terminal_id"], ZERO)
            self.assertEqual(parse_frame(row["raw"]).header.terminal_id, ZERO)

    def test_known_terminal_keeps_identity_across_ip_rotation(self):
        self.record(terminal=TERMINAL_ID)
        replay = self.record(PEERS[1], terminal=TERMINAL_ID)
        self.assertTrue(replay.duplicate)
        result = self.snapshot(scope="all", playback="all")
        self.assertEqual([bus["terminal_id"] for bus in result["bus_status"]], [TERMINAL_ID])
        self.assertEqual(result["counts"]["locations"], 1)
        self.assertNotIn(PEERS[0], json.dumps(result))
        self.assertNotIn(PEERS[1], json.dumps(result))

    def test_timestamp_conflicts_are_source_local(self):
        changed = bytearray(BODY)
        changed[19] ^= 1
        self.record()
        self.assertFalse(self.record(PEERS[1], body=bytes(changed)).timestamp_conflict)
        self.assertTrue(self.record(PEERS[0], body=bytes(changed)).timestamp_conflict)
        self.assertEqual(self.snapshot(scope="all")["counts"]["timestamp_conflicts"], 1)

    def test_historical_cross_source_dedup_is_recovered_without_rewriting_any_rows(self):
        with patch.object(storage, "bus_identity", side_effect=lambda terminal, peer: terminal):
            self.record()
            self.assertTrue(self.record(PEERS[1]).duplicate)
        before = "\n".join(self.store.connection.iterdump())
        result = self.snapshot(scope="all", fleet="all", playback="all", activity=1)
        self.assertEqual(result["counts"]["locations"], 2)
        self.assertEqual(result["counts"]["duplicates"], 0)
        self.assertEqual(len(result["bus_status"]), 2)
        self.assertEqual({bus["terminal_id"] for bus in result["bus_status"]},
                         {ZERO + "@" + peer for peer in PEERS[:2]})
        self.assertEqual(len(result["playback"]["buses"]), 2)
        self.assertEqual([bus["loaded_reports"] for bus in result["playback"]["buses"]], [1, 1])
        self.assertEqual(before, "\n".join(self.store.connection.iterdump()))
        self.assertEqual(self.store.counts()["locations"], 1, "legacy table is not rewritten")
        self.assertTrue(self.record(PEERS[1]).duplicate, "new ingest also sees retained legacy evidence")
        self.assertEqual(self.snapshot(scope="all")["counts"]["locations"], 2)

    def test_selected_bus_location_log_can_and_history_never_mix_sources(self):
        for peer in PEERS[:3]:
            self.record(peer)
            self.record(peer, body=bytes(37), message_id=256)
            self.record(peer, body=can_body([(0x18F00400, bytes.fromhex("FFFFFF803EFFFFFF"))]),
                        message_id=1797)
        self.record(PEERS[3], body=bytes(37), message_id=256, accepted=False)
        key = ZERO + "@" + PEERS[1]
        result = self.snapshot(scope="all", terminal_id=key, fleet="all", playback="all")
        self.assertEqual(len(result["observed_buses"]), 4)
        self.assertEqual(len(result["bus_status"]), 1)
        self.assertEqual(result["counts"]["locations"], 1)
        self.assertEqual(result["counts"]["received"], 3)
        self.assertEqual(len(result["device_details"]), 1)
        self.assertEqual(result["device_details"][0]["bus_key"], key)
        self.assertEqual(result["device_details"][0]["wire_terminal_id"], ZERO)
        self.assertFalse(result["device_details"][0]["physical_identity_verified"])
        self.assertTrue(all(row["terminal_id"] == key for row in result["locations"]))
        logs = self.queries.event_log({"terminal_id": [key]})
        self.assertEqual(len(logs["entries"]), 3)
        self.assertTrue(all(row["bus_key"] == key for row in logs["entries"]))
        can = self.queries.can_snapshot(
            {"scope": ["all"], "terminal_id": [key], "signals": ["1"], "history": ["1"],
             "series": ["1"], "fleet": ["all"]}, now=NOW)
        self.assertEqual(can["counts"]["received"], 1)
        self.assertIsNone(can["uploads"][0]["decode_error"])
        self.assertTrue(can["history"]["series"])
        self.assertTrue(all(row["bus_key"] == key for row in can["history"]["series"]))
        self.assertNotIn(PEERS[0], json.dumps(logs))
        missing = next(bus for bus in result["observed_buses"] if bus["terminal_id"].endswith(PEERS[3]))
        self.assertIsNone(missing["latest_location"])
        self.assertFalse(missing["last_ping"]["accepted"])

    def test_activity_counts_three_source_pairs_not_one_zero_terminal(self):
        for peer in PEERS[:3]:
            self.record(peer)
        result = self.snapshot(activity=1, active_min=3, playback="window")
        self.assertTrue(result["activity"]["resolved"]["matched"])
        self.assertEqual(max(bin[1] for bin in result["activity"]["receive"]["bins"]), 3)
        selected = self.snapshot(scope="all", terminal_id=ZERO + "@" + PEERS[0], activity=1)
        self.assertEqual(max(bin[1] for bin in selected["activity"]["receive"]["bins"]), 1)
        none = self.snapshot(scope="all", selection="none", activity=1, fleet="all")
        self.assertEqual(none["locations"], [])
        self.assertEqual(none["activity"]["receive"]["bins"], [])
        self.assertEqual(len(none["observed_buses"]), 3)

    def test_versioned_zero_identity_and_ipv4_mapped_canonicalization(self):
        terminal = "0" * 20
        self.record(terminal=terminal)
        self.assertTrue(self.record("::ffff:" + PEERS[0], terminal=terminal).duplicate)
        self.record("2001:db8::11", terminal=terminal)
        result = self.snapshot(scope="all")
        self.assertEqual({bus["terminal_id"] for bus in result["bus_status"]},
                         {terminal + "@" + PEERS[0], terminal + "@2001:db8::11"})

    def test_filter_validation_never_falls_back_to_merged_zero_identity(self):
        for value in (ZERO, ZERO + "@hostname", ZERO + "@192.0.2.999", ZERO + "@192.0.2.1@extra",
                      ZERO + "@::ffff:192.0.2.1", TERMINAL_ID + "@" + PEERS[0], "０" * 12):
            with self.subTest(value=value), self.assertRaises(DashboardQueryError):
                _terminal_ids({"terminal_id": [value]})
        key = ZERO + "@" + PEERS[0]
        self.assertEqual(_terminal_ids({"terminal_id": [key, key]}), [key])

    def test_query_only_main_database_and_schema_preserved(self):
        self.record()
        before = "\n".join(self.store.connection.iterdump())
        with closing(self.queries._connect()) as connection:
            self.assertEqual(connection.execute("PRAGMA query_only").fetchone()[0], 1)
            with self.assertRaises(sqlite3.OperationalError):
                connection.execute("DELETE FROM raw_frames")
            with self.assertRaises(sqlite3.OperationalError):
                connection.execute("CREATE TABLE forbidden(x)")
        self.snapshot(scope="all", playback="all", activity=1, fleet="all")
        self.assertEqual(before, "\n".join(self.store.connection.iterdump()))

    def test_ordinary_bus_filters_keep_existing_terminal_indexes(self):
        with closing(self.queries._connect()) as connection:
            for table, index in (("dashboard_frames", "raw_frames_terminal_idx"),
                                 ("dashboard_locations", "locations_terminal_time_idx")):
                plan = [row[3] for row in connection.execute(
                    f"EXPLAIN QUERY PLAN SELECT terminal_id FROM {table} WHERE terminal_id=?", (TERMINAL_ID,))]
                self.assertTrue(any("SEARCH main." in row and index in row
                                    and "terminal_id=?" in row for row in plan), plan)

    def test_wire_clock_override_is_retained_for_each_source(self):
        self.record()
        queries = DashboardQueries(self.path, replace(self.config, gps_utc_offsets={ZERO: 330}))
        result = queries.snapshot({"scope": ["all"]}, Metrics(), lambda: (True, {}), now=NOW)
        self.assertEqual(result["locations"][0]["gps_utc_offset_minutes"], 330)
        self.assertTrue(result["locations"][0]["gps_timezone_configured"])

    def test_service_authentication_is_connection_local_and_revocation_still_applies(self):
        config = ServerConfig(database_path=self.path)
        service = JT808Service(config, registry=DeviceRegistry({
            ZERO: DeviceRecord(ZERO, b"synthetic-token", enabled=True, source_networks=())
        }))
        service.store = self.store
        sessions = [ConnectionSession(), ConnectionSession()]

        async def exchange(index, message, body):
            response = await service._process_frame(
                build_frame(message, ZERO, 1, body), sessions[index], "plain", PEERS[index], 1234)
            return parse_frame(response.response)

        async def run():
            self.assertEqual((await exchange(0, 258, b"synthetic-token")).body[-1], 0)
            self.assertNotEqual((await exchange(1, 512, BODY)).body[-1], 0)
            self.assertEqual((await exchange(1, 258, b"synthetic-token")).body[-1], 0)
            for index in (0, 1):
                self.assertEqual((await exchange(index, 512, BODY)).body[-1], 0)
            self.assertEqual(self.store.counts()["locations"], 2)
            service.registry = DeviceRegistry({})
            self.assertNotEqual((await exchange(0, 512, BODY)).body[-1], 0)

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
