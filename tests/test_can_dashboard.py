from datetime import timedelta
import http.client
import json
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch

from jtt808_server.dashboard import DashboardQueries, DashboardQueryError, DashboardServer
from jtt808_server.protocol import build_frame, parse_frame, parse_message_body
from tests.test_can_protocol import can_body
from tests.test_dashboard import DashboardFixture, NOW
from tests.test_dashboard_viewport_browser import BROWSER


FIRST = "000000000001"
SECOND = "000000000002"
NO_CAN = "000000000099"


class CANFixture(DashboardFixture):
    def _seed(self):
        self._record_message(0x0102, b"live-device-secret", NOW.isoformat(), accepted=True)
        self._record_message(0x0102, b"wrong-secret", NOW.isoformat(), accepted=False,
                             error_code="authentication_failed")
        message = parse_frame(build_frame(0x0002, NO_CAN, 1))
        self.store.record_message(message, {}, listener="plain", peer_ip="192.0.2.200",
                                  peer_port=41000, accepted=True, message_name="heartbeat")
        for index in range(26):
            self.add_can(
                can_body([(0x18F00400, bytes.fromhex("FFFFFF803EFFFFFF")),
                          (0x58FF1200, bytes.fromhex("1020304050607080"))]),
                when=NOW - timedelta(seconds=(25-index)*15), serial=index,
                terminal=FIRST if index % 2 else SECOND, accepted=index % 4 != 0,
            )

    def add_can(self, body, *, when=NOW, terminal=FIRST, serial=100, accepted=True,
                version=None, encrypted=0, package=False, stored_parsed=None):
        frame = build_frame(0x0705, terminal, serial, body, protocol_version=version,
                            encryption=encrypted, package_total=1 if package else None,
                            package_number=1 if package else None)
        message = parse_frame(frame)
        parsed = {"raw_hex": body.hex()} if stored_parsed is None else stored_parsed
        result = self.store.record_message(
            message, parsed, listener="plain", peer_ip="198.51.100.77", peer_port=41000,
            accepted=accepted, message_name="can_bus_upload" if accepted else "unknown",
            error_code=None if accepted else "message_unsupported",
            error_detail=None if accepted else "sensitive diagnostic must not leave server",
        )
        self.store.connection.execute(
            "UPDATE raw_frames SET received_at=? WHERE id=?",
            (when.isoformat(timespec="milliseconds").replace("+00:00", "Z"), result.raw_frame_id),
        )
        self.store.connection.commit()
        return result.raw_frame_id

    def snapshot(self, **query):
        return DashboardQueries(self.database_path, self.config).can_snapshot(
            {key: [str(value)] for key, value in query.items()}, now=NOW,
        )


class CANDashboardTests(CANFixture):
    def test_historical_rejections_decode_without_database_changes_or_sensitive_fields(self):
        before = "\n".join(self.store.connection.iterdump())
        snapshot = self.snapshot(scope="all")
        self.assertEqual(snapshot["counts"]["received"], 26)
        self.assertEqual(snapshot["counts"]["accepted"], 19)
        self.assertEqual(snapshot["counts"]["rejected"], 7)
        rejected = next(item for item in snapshot["uploads"] if not item["accepted"])
        self.assertEqual(rejected["error_code"], "message_unsupported")
        self.assertEqual(rejected["decoded"]["item_count"], 2)
        self.assertEqual(rejected["decoded"]["items"][0]["warnings"], ["standard_flag_with_extended_identifier"])
        self.assertEqual(before, "\n".join(self.store.connection.iterdump()))
        encoded = json.dumps(snapshot)
        for forbidden in ("live-device-secret", "wrong-secret", "198.51.100.77", "192.0.2.200",
                          "sensitive diagnostic", "parsed_json", "peer_ip", '"raw":', '"raw_hex":'):
            self.assertNotIn(forbidden, encoded)
        self.assertEqual(set(rejected), {
            "raw_frame_id", "received_at", "terminal_id", "serial", "protocol_edition",
            "accepted", "valid", "error_code", "decoded", "decode_error",
        })

    def test_keyset_pages_preserve_arrivals_with_identical_serial_and_body(self):
        first = self.snapshot(scope="all", limit=5)
        ids = [item["raw_frame_id"] for item in first["uploads"]]
        totals = first["counts"].copy()
        cursor = first["pagination"]["next_before_id"]
        while cursor is not None:
            page = self.snapshot(scope="all", limit=5, before_id=cursor)
            self.assertEqual(page["counts"], totals)
            ids.extend(item["raw_frame_id"] for item in page["uploads"])
            cursor = page["pagination"]["next_before_id"]
        self.assertEqual(len(ids), 26)
        self.assertEqual(len(set(ids)), 26)
        self.assertEqual(ids, sorted(ids, reverse=True))
        a, b = self.add_can(can_body()), self.add_can(can_body())
        snapshot = self.snapshot(scope="all", limit=2)
        self.assertEqual([item["raw_frame_id"] for item in snapshot["uploads"]], [b, a])
        self.assertEqual(snapshot["counts"]["received"], 28)
        self.assertEqual(self.store.counts()["duplicates"], 0)

    def test_terminal_outcome_time_filters_and_empty_results(self):
        selected = self.snapshot(scope="all", terminal_id=SECOND, outcome="rejected")
        self.assertEqual(selected["counts"]["received"], 7)
        self.assertTrue(all(item["terminal_id"] == SECOND and not item["accepted"] for item in selected["uploads"]))
        self.assertEqual(self.snapshot(scope="all", terminal_id=NO_CAN)["uploads"], [])
        self.assertEqual(self.snapshot(scope="all", terminal_id="000000000088")["counts"]["received"], 0)
        params = {"from": (NOW - timedelta(seconds=15)).isoformat(), "to": NOW.isoformat()}
        self.assertEqual(self.snapshot(**params)["counts"]["received"], 2, "inclusive bounds work for Z rows")
        last_id = self.snapshot(scope="all", limit=1)["uploads"][0]["raw_frame_id"]
        self.store.connection.execute("UPDATE raw_frames SET received_at=? WHERE id=?", (NOW.isoformat(), last_id))
        self.store.connection.commit()
        self.assertEqual(self.snapshot(**params)["counts"]["received"], 2, "+00:00 rows use the same instant")
        old = self.add_can(can_body(), when=NOW - timedelta(days=35))
        self.assertNotIn(old, [item["raw_frame_id"] for item in self.snapshot(limit=50)["uploads"]])
        self.assertEqual(self.snapshot(scope="all")["counts"]["received"], 27)

    def test_invalid_queries_are_safe_errors_and_limits_are_enforced(self):
        cases = [
            {"scope": "unknown"}, {"scope": "all", "hours": "1"}, {"hours": "nan"},
            {"hours": "24", "from": NOW.isoformat()}, {"limit": "0"}, {"limit": "51"},
            {"limit": "invalid"}, {"before_id": "0"}, {"before_id": str(2**63)},
            {"before_id": "1.5"}, {"terminal_id": "'); DROP TABLE raw_frames;--"},
            {"outcome": "invalid"}, {"sql": "SELECT 1"}, {"from": "2026-08-27"},
            {"from": NOW.isoformat(), "to": NOW.isoformat()},
            {"from": (NOW - timedelta(days=32)).isoformat(), "to": NOW.isoformat()},
            {"to": "0001-01-01T00:00:00Z"}, {"to": "0001-01-01T00:00:00+14:00"},
        ]
        for query in cases:
            with self.subTest(query=query), self.assertRaises(DashboardQueryError):
                self.snapshot(**query)
        with self.assertRaises(DashboardQueryError):
            DashboardQueries(self.database_path, self.config).can_snapshot({"limit": ["1", "2"]}, now=NOW)
        self.assertEqual(len(self.snapshot(scope="all", limit=50, before_id=2**63-1)["uploads"]), 26)

    def test_malformed_encrypted_subpackaged_and_oversized_data_is_explicitly_not_decoded(self):
        for body, options, error in [
            (b"short", {}, "message_body"),
            (can_body(), {"encrypted": 1}, "application_encryption_unsupported"),
            (can_body(), {"package": True}, "subpackaging_unsupported"),
        ]:
            with self.subTest(error=error):
                self.add_can(body, accepted=False, **options)
                item = self.snapshot(scope="all", limit=1)["uploads"][0]
                self.assertIsNone(item["decoded"])
                self.assertEqual(item["decode_error"], error)
        raw_id = self.add_can(can_body())
        self.store.connection.execute("UPDATE raw_frames SET raw=? WHERE id=?", (b"\x00"*2101, raw_id))
        self.store.connection.commit()
        item = self.snapshot(scope="all", limit=1)["uploads"][0]
        self.assertIsNone(item["decoded"])
        self.assertEqual(item["decode_error"], "invalid_envelope")

    def test_corrupt_or_misclassified_envelopes_never_expose_an_authentication_body(self):
        raw_id = self.add_can(can_body(), stored_parsed={"authentication_code": "injected-secret"})
        auth = build_frame(0x0102, FIRST, 1, b"other-authentication-secret")
        self.store.connection.execute("UPDATE raw_frames SET raw=? WHERE id=?", (auth, raw_id))
        self.store.connection.commit()
        result = self.snapshot(scope="all", limit=1)
        self.assertEqual(result["uploads"][0]["decode_error"], "envelope_mismatch")
        self.assertNotIn("secret", json.dumps(result))
        bad = bytearray(build_frame(0x0705, FIRST, 1, can_body()))
        bad[-2] ^= 1
        self.store.connection.execute("UPDATE raw_frames SET raw=? WHERE id=?", (bytes(bad), raw_id))
        self.store.connection.commit()
        self.assertIsNone(self.snapshot(scope="all", limit=1)["uploads"][0]["decoded"])

    def test_2019_maximum_batch_and_zero_records_remain_bounded(self):
        self.add_can(can_body([(0x7FF, bytes(8))]*84), terminal="00000000000000000001", version=1)
        item = self.snapshot(scope="all", limit=1)["uploads"][0]
        self.assertEqual(item["protocol_edition"], "2019")
        self.assertEqual(len(item["decoded"]["items"]), 84)
        self.add_can(can_body([]), accepted=False)
        zero = self.snapshot(scope="all", limit=1)["uploads"][0]
        self.assertIsNone(zero["decoded"])
        self.assertEqual(zero["decode_error"], "message_body")

    def test_api_and_assets_use_read_only_host_and_security_headers(self):
        server = DashboardServer(self.config, self.database_path, self.metrics, self.readiness)
        server.start()
        self.addCleanup(server.stop)
        connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=4)
        self.addCleanup(connection.close)
        for path, mime in [("/can", "text/html"), ("/can.html", "text/html"),
                           ("/assets/can.js", "text/javascript"), ("/assets/can.css", "text/css"),
                           ("/api/can?scope=all", "application/json")]:
            connection.request("GET", path)
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            self.assertIn(mime, response.getheader("Content-Type"))
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            self.assertEqual(response.getheader("X-Frame-Options"), "DENY")
            self.assertIn("default-src 'self'", response.getheader("Content-Security-Policy"))
            self.assertIn("script-src 'self'", response.getheader("Content-Security-Policy"))
            self.assertIn("object-src 'none'", response.getheader("Content-Security-Policy"))
            self.assertTrue(response.read())
        for method, path, headers, status in [
            ("HEAD", "/can", {}, 200), ("HEAD", "/api/can?scope=all", {}, 200),
            ("GET", "/api/can?limit=51", {}, 400),
            ("GET", "/api/can", {"Host": "attacker.example"}, 421),
            ("GET", "/assets/../protocol.py", {}, 404), ("POST", "/api/can", {}, 405),
        ]:
            connection.request(method, path, headers=headers)
            response = connection.getresponse()
            self.assertEqual(response.status, status)
            body = response.read()
            if method == "HEAD":
                self.assertEqual(body, b"")
        self.store.connection.executemany(
            """INSERT INTO raw_frames(received_at,listener,peer_ip,peer_port,terminal_id,
                                      message_id,raw,valid,accepted) VALUES(?,?,?,?,?,?,?,?,?)""",
            [(NOW.isoformat(), "plain", "192.0.2.1", 41000, FIRST, 0x0705,
              build_frame(0x0705, FIRST, 1, can_body()), 1, 1)] * 500,
        )
        self.store.connection.commit()
        with patch("jtt808_server.dashboard.time.monotonic", side_effect=[0] + [100]*20):
            connection.request("GET", "/api/can?scope=all")
            response = connection.getresponse()
            self.assertEqual(response.status, 503)
            self.assertEqual(json.loads(response.read()), {"error": "CAN data unavailable"})


class CANPreviewQueries(DashboardQueries):
    def can_snapshot(self, query, **kwargs):
        result = super().can_snapshot(query, now=NOW)
        result["preview"] = True
        return result


class CANBrowserTests(CANFixture):
    @unittest.skipUnless(BROWSER and shutil.which("node"), "Real Chromium and Node.js required")
    def test_real_can_page_filters_pagination_failures_and_mobile(self):
        server = DashboardServer(self.config, self.database_path, self.metrics, self.readiness)
        server.queries = CANPreviewQueries(self.database_path, self.config)
        server.start()
        self.addCleanup(server.stop)
        root = Path(__file__).parents[1]
        result = subprocess.run(
            ["node", str(root / "tests" / "can_dashboard_browser.js"), BROWSER,
             f"http://127.0.0.1:{server.port}"],
            cwd=root, capture_output=True, text=True, encoding="utf-8", timeout=100,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        evidence = json.loads(result.stdout.strip())
        self.assertEqual(evidence["maximum_concurrent_can_requests"], 1)
        self.assertEqual(evidence["browser_errors"], 0)
        self.assertEqual(evidence["viewports"], ["desktop", "mobile"])


if __name__ == "__main__":
    unittest.main()
