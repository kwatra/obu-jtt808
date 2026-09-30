from contextlib import closing
from datetime import timedelta
import time
import unittest

from jtt808_server.dashboard import DashboardQueries
from jtt808_server.protocol import build_frame, parse_frame, parse_message_body
from jtt808_simulator.client import build_location_body
from jtt808_simulator.config import SimulatorConfig, TrafficConfig
from tests.test_dashboard import NOW
from tests.test_source_identity_browser import SourceIdentityFixture


class CANInventoryTests(SourceIdentityFixture):
    def test_batched_status_matches_existing_observed_latest_even_when_invalid_or_rejected(self):
        simulator = SimulatorConfig(traffic=TrafficConfig(latitude=0, longitude=0))
        for terminal in ("000000000123", "0" * 12):
            message = parse_frame(build_frame(512, terminal, 500, build_location_body(simulator, NOW, 1)))
            result = self.store.record_message(message, parse_message_body(message), listener="plain",
                                               peer_ip="192.0.2.11", peer_port=41000, accepted=True, message_name="location")
            self.store.connection.execute("UPDATE raw_frames SET received_at=? WHERE id=?",
                                          (NOW.isoformat(), result.raw_frame_id))
            self.store.connection.execute("UPDATE locations SET first_received_at=? WHERE raw_frame_id=?",
                                          (NOW.isoformat(), result.raw_frame_id))
        rejected = parse_frame(build_frame(2, "0"*12, 501, b""))
        result = self.store.record_message(rejected, {}, listener="plain", peer_ip="192.0.2.11",
                                           peer_port=41000, accepted=False, message_name="heartbeat",
                                           error_code="device_not_allowed")
        self.store.connection.execute("UPDATE raw_frames SET received_at=? WHERE id=?",
                                      (NOW.isoformat(), result.raw_frame_id))
        self.store.connection.commit()
        queries = DashboardQueries(str(self.path), self.config)
        with closing(queries._connect()) as con:
            ids = [row[0] for row in con.execute("SELECT DISTINCT terminal_id FROM dashboard_frames ORDER BY terminal_id")]
            self.assertEqual(queries._can_bus_status(con, ids, NOW),
                             queries._bus_status(con, [{"terminal_id": key} for key in ids], [], NOW))
            self.assertEqual(queries._can_bus_status(con, [], NOW), [])
            self.assertEqual(queries._can_bus_status(con, ["9" * 12], NOW),
                             [{"terminal_id": "9"*12, "last_ping": None, "latest_location": None}])

    def test_28_buses_and_54000_arrivals_fit_unchanged_two_second_can_deadline(self):
        con = self.store.connection
        simulator = SimulatorConfig(traffic=TrafficConfig(speed_kph=20))
        # 22 source-scoped zero IDs plus six ordinary IDs, including no-location sources.
        for index in range(12, 32):
            message = parse_frame(build_frame(2, "0"*12, index, b""))
            self.store.record_message(message, {}, listener="plain", peer_ip=f"192.0.2.{index+1}",
                                      peer_port=41000, accepted=False, message_name="heartbeat")
        for terminal in (f"{value:012}" for value in range(124, 129)):
            message = parse_frame(build_frame(512, terminal, 1, build_location_body(simulator, NOW, 0)))
            self.store.record_message(message, parse_message_body(message), listener="plain",
                                      peer_ip="192.0.2.100", peer_port=41000, accepted=True, message_name="location")
        # Bulk synthetic storage rows avoid timing filesystem fsync or traffic generation.
        source = con.execute("SELECT * FROM raw_frames WHERE terminal_id='000000000123' AND message_id=512 LIMIT 1").fetchone()
        columns = [row[1] for row in con.execute("PRAGMA table_info(raw_frames)") if row[1] != "id"]
        first = con.execute("SELECT MAX(id) FROM raw_frames").fetchone()[0] + 1
        rows = []
        for index in range(54000):
            item = dict(source)
            item["terminal_id"] = f"{123 + index % 6:012}"
            item["received_at"] = (NOW - timedelta(seconds=54000-index)).isoformat()
            rows.append(tuple(item[column] for column in columns))
        con.executemany(f"INSERT INTO raw_frames({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})", rows)
        seed = con.execute("SELECT * FROM locations WHERE terminal_id='000000000123' LIMIT 1").fetchone()
        columns = [row[1] for row in con.execute("PRAGMA table_info(locations)")]
        locations = []
        for index in range(27000):
            item = dict(seed)
            item.update(event_key=f"synthetic-scale-{index}", raw_frame_id=first+index,
                        terminal_id=f"{123 + index % 6:012}", first_received_at=rows[index][0])
            locations.append(tuple(item[column] for column in columns))
        con.executemany(f"INSERT INTO locations({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})", locations)
        con.commit()
        queries = DashboardQueries(str(self.path), self.config)
        started = time.monotonic()
        result = queries.can_snapshot({"scope": ["all"], "fleet": ["all"], "limit": ["1"]}, now=NOW)
        elapsed = time.monotonic() - started
        self.assertEqual(len(result["observed_buses"]), 28)
        self.assertLess(elapsed, 2.0, f"Actual CAN request exceeded its unchanged deadline: {elapsed:.3f}s")
        self.assertFalse(result["terminals_truncated"])
        started = time.monotonic()
        result = queries.can_snapshot({"fleet": ["all"], "activity": ["1"], "active_min": ["3"],
                                       "decoder": ["vidya-v1"], "signals": ["1"], "history": ["1"],
                                       "series": ["1"]}, now=NOW)
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertEqual(len(result["observed_buses"]), 28)


if __name__ == "__main__":
    unittest.main()
