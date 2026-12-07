from __future__ import annotations

import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
import urllib.error
import urllib.request

from jtt808_server.apc import APCError, MAX_INPUT_BYTES, import_apc, parse_apc
from jtt808_server.config import DashboardConfig
from jtt808_server.dashboard import DashboardQueries, DashboardQueryError, DashboardServer
from jtt808_server.observability import Metrics
from jtt808_server.storage import SQLiteStore
from tests.test_dashboard_viewport_browser import BROWSER


def packet(**changes):
    payload = {
        "Vendor ID": "SYNTHETIC", "15 Digit IMEI number": "000000000000001",
        "Vehicle number": "TEST-BUS", "GPS Fix": 1, "Date value": "260123",
        "Time in UTC format": "123435", "Latitude value": "17.8998765",
        "Latitude Direction": "N", "Longitude value": "78.8998765",
        "Longitude Direction": "E", "Front Door People IN": 23,
        "Front Door People OUT": 22, "Back Door People IN": 45,
        "Back Door People OUT": 43, "Route No": "1", "Stop Name": "TEST STOP",
        "Source Name": "TEST SOURCE", "Destination Name": "TEST DESTINATION",
    }
    payload.update(changes)
    return payload


def encode(payload):
    return json.dumps(payload).encode("utf-8")


class APCParserTests(unittest.TestCase):
    def test_payload_and_tender_envelope_with_whitespace_and_numeric_strings(self):
        payload = packet(**{"Front Door People IN": "0", "GPS Fix": "0"})
        envelope = [{"Fixed Header": {"Header": 50, "Length of the Packet": 113},
                     "Variable Header": {"Topic Name": " its/vehicle/psgcount ", "Message ID": 999999},
                     "Payload": {f" {key} ": value for key, value in payload.items()}}]
        direct = parse_apc(encode(payload))
        wrapped = parse_apc(encode(envelope))
        self.assertEqual(wrapped["source_format"], "tender_envelope")
        self.assertEqual(direct["imei"], "000000000000001")
        self.assertEqual(direct["reported_at"], "2023-01-26T12:34:35Z")
        self.assertEqual(direct["front_in"], 0)
        self.assertFalse(direct["gps_fix"])
        self.assertEqual({k: v for k, v in wrapped.items() if k != "source_format"},
                         {k: v for k, v in direct.items() if k != "source_format"})

    def test_south_west_and_invalid_fix_preserve_counts_without_occupancy(self):
        parsed = parse_apc(encode(packet(**{"Latitude Direction": "S", "Longitude Direction": "W",
                                           "GPS Fix": 0})))
        self.assertLess(parsed["latitude"], 0)
        self.assertLess(parsed["longitude"], 0)
        self.assertEqual(parsed["back_in"], 45)
        self.assertNotIn("occupancy", parsed)
        self.assertNotIn("total_passengers", parsed)

    def test_rejects_document_longitude_typo_and_malformed_values(self):
        for changes, code in [
            ({"Longitude Direction": "N"}, "invalid_coordinate_direction"),
            ({"Date value": "310223"}, "invalid_timestamp"),
            ({"Time in UTC format": "246001"}, "invalid_timestamp"),
            ({"15 Digit IMEI number": "123"}, "invalid_imei"),
            ({"Front Door People IN": True}, "invalid_integer_field"),
            ({"Back Door People OUT": -1}, "invalid_integer_field"),
            ({"Front Door People OUT": 1.5}, "invalid_integer_field"),
            ({"Front Door People IN": str(2**53)}, "invalid_integer_field"),
            ({"GPS Fix": 2}, "invalid_integer_field"),
            ({"Longitude value": "NaN"}, "invalid_coordinate"),
            ({"Latitude value": 91}, "invalid_coordinate"),
            ({"Longitude value": -78}, "invalid_coordinate"),
            ({"Latitude value": 10**400}, "invalid_coordinate"),
            ({"Stop Name": ""}, "invalid_text_field"),
        ]:
            with self.subTest(changes=changes), self.assertRaisesRegex(APCError, code):
                parse_apc(encode(packet(**changes)))
        missing = packet()
        del missing["Back Door People IN"]
        with self.assertRaisesRegex(APCError, "invalid_integer_field"):
            parse_apc(encode(missing))

    def test_bad_json_duplicate_keys_wrong_topic_and_bounds(self):
        for raw, code in [
            (b'{"Payload": NaN}', "nonfinite_json_number"),
            (b'{"x":1," x ":2}', "duplicate_json_key"),
            (b"\xff", "invalid_json"),
            (b'{"x":1,}', "invalid_json"),
            (b"[" * 2000, "invalid_json"),
            (encode([packet(), packet()]), "expected_one_packet"),
            (encode({"Payload": packet(), "Variable Header": {"Topic Name": "other"}}), "wrong_topic"),
            (b"x" * (MAX_INPUT_BYTES + 1), "input_too_large"),
        ]:
            with self.subTest(code=code), self.assertRaisesRegex(APCError, code):
                parse_apc(raw)


class APCFixture(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.database = str(Path(self.directory.name) / "synthetic.sqlite3")
        self.store = SQLiteStore(self.database)
        self.store.open()
        self.addCleanup(self.store.close)
        self.config = DashboardConfig(enabled=True, port=0)
        self.queries = DashboardQueries(self.database, self.config)

    def start_server(self):
        server = DashboardServer(self.config, self.database, Metrics(),
                                 lambda: (True, {"database": "open"}))
        server.start()
        self.addCleanup(server.stop)
        return f"http://127.0.0.1:{server.port}"


class APCImportTests(APCFixture):
    def test_absent_table_is_explicit_and_dashboard_does_not_create_it(self):
        self.assertFalse(self.queries.apc_snapshot({})["available"])
        self.assertIsNone(self.store.connection.execute(
            "SELECT name FROM sqlite_master WHERE name='apc_imports'").fetchone())

    def test_exact_raw_duplicates_rejections_and_existing_ingest_preserved(self):
        counts = self.store.counts()
        raw = encode(packet(**{"private_extra": "do-not-expose"}))
        import_apc(self.database, raw)
        import_apc(self.database, raw)
        invalid = encode(packet(**{"Longitude Direction": "N"}))
        result = import_apc(self.database, invalid)
        self.assertFalse(result["valid"])
        rows = self.store.connection.execute("SELECT raw FROM apc_imports ORDER BY id").fetchall()
        self.assertEqual([row[0] for row in rows], [raw, raw, invalid])
        self.assertEqual(self.store.counts(), counts)
        snapshot = self.queries.apc_snapshot({})
        self.assertEqual(len(snapshot["rows"]), 3)
        self.assertEqual(snapshot["rows"][0]["data"], {})
        serialized = json.dumps(snapshot)
        for absent in ("do-not-expose", "private_extra", "raw_hex", "total_passengers", "occupancy"):
            self.assertNotIn(absent, serialized)
        self.assertEqual([row["data"]["front_in"] for row in snapshot["rows"][1:]], [23, 23])

    def test_bounded_raw_and_cli_failure_exit_are_persistent(self):
        source = Path(self.directory.name) / "invalid.json"
        source.write_bytes(b"x" * (MAX_INPUT_BYTES + 20))
        result = subprocess.run(
            ["python", "-m", "jtt808_server.apc", "--database", self.database, "--input", str(source)],
            capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertTrue(json.loads(result.stdout)["raw_truncated"])
        row = self.store.connection.execute("SELECT length(raw), error_code FROM apc_imports").fetchone()
        self.assertEqual(tuple(row), (MAX_INPUT_BYTES, "input_too_large"))

    def test_pagination_imei_outcomes_and_offset_time_filters(self):
        for number in range(4):
            import_apc(self.database, encode(packet(**{
                "15 Digit IMEI number": f"{number % 2 + 1:015d}",
                "Time in UTC format": f"1234{number:02d}",
            })))
        first = self.queries.apc_snapshot({"limit": ["2"]})
        second = self.queries.apc_snapshot({"limit": ["2"], "before_id": [str(first["next_before_id"])]})
        self.assertTrue(first["has_more"])
        self.assertFalse(second["has_more"])
        self.assertEqual([r["id"] for r in first["rows"] + second["rows"]], [4, 3, 2, 1])
        filtered = self.queries.apc_snapshot({
            "imei": ["000000000000001"], "outcome": ["valid"],
            "from": ["2023-01-26T18:04:02+05:30"], "to": ["2023-01-26T12:34:02Z"],
        })
        self.assertEqual([r["id"] for r in filtered["rows"]], [3])
        self.assertEqual(self.queries.apc_snapshot({"outcome": ["rejected"]})["rows"], [])

    def test_invalid_queries_and_read_only_connection(self):
        for query in ({"limit": ["0"]}, {"limit": ["501"]}, {"before_id": ["0"]},
                      {"limit": ["9" * 5000]}, {"imei": ["123"]}, {"outcome": ["accepted"]},
                      {"from": ["2023-01-26"]}, {"from": ["bad"]},
                      {"from": ["2023-01-27T00:00:00Z"], "to": ["2023-01-26T00:00:00Z"]},
                      {"limit": ["1", "2"]}, {"terminal_id": ["000000000001"]}):
            with self.subTest(query=query), self.assertRaises(DashboardQueryError):
                self.queries.apc_snapshot(query)
        connection = self.queries._connect()
        self.addCleanup(connection.close)
        with self.assertRaises(sqlite3.OperationalError):
            connection.execute("CREATE TABLE forbidden(id INTEGER)")

    def test_http_page_api_host_guard_and_post_rejection(self):
        import_apc(self.database, encode(packet()))
        base = self.start_server()
        for endpoint in ("/apc", "/assets/apc.js", "/assets/apc.css", "/api/apc"):
            with urllib.request.urlopen(base + endpoint) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.headers["Cache-Control"], "no-store")
        for request, status in (
            (urllib.request.Request(base + "/api/apc", method="POST"), 405),
            (urllib.request.Request(base + "/api/apc", headers={"Host": "evil.example"}), 421),
            (urllib.request.Request(base + "/api/apc?limit=0"), 400),
        ):
            with self.assertRaises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(request)
            self.assertEqual(error.exception.code, status)


class APCBrowserTests(APCFixture):
    @unittest.skipUnless(BROWSER and shutil.which("node"), "Real Chromium and Node.js required")
    def test_real_apc_page_counts_filters_csv_errors_and_mobile(self):
        for number in range(102):
            import_apc(self.database, encode(packet(**{
                "Front Door People IN": number,
                "Stop Name": "<script>window.injected=true</script>",
                "Source Name": "=1+1",
            })))
        base = self.start_server()
        root = Path(__file__).parents[1]
        result = subprocess.run(
            ["node", str(root / "tests" / "apc_browser.js"), BROWSER, base],
            cwd=root, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(json.loads(result.stdout)["apc_browser"])
