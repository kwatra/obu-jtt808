from dataclasses import replace
from datetime import timedelta
import http.client
import json
from pathlib import Path

from jtt808_server.authority_api import (
    AuthorityAPIServer,
    AuthorityClients,
    generate_token,
    load_vehicles,
)
from jtt808_server.config import AuthorityAPIConfig, ServerConfig
from jtt808_server.protocol import build_frame, parse_frame, parse_message_body
from tests.fixtures import TERMINAL_ID
from tests.test_can_protocol import can_body
from tests.test_dashboard import NOW, SECOND_TERMINAL_ID, DashboardFixture


FULL_TOKEN, FULL_HASH = generate_token()
LIMITED_TOKEN, LIMITED_HASH = generate_token()
AUTHORITY_IP = "203.0.113.10"
APC_BODY = parse_frame(bytes.fromhex(
    (Path(__file__).parent / "data" / "chemito-apc-0b19-synthetic.hex").read_text(encoding="ascii")
)).body


class AuthorityAPITests(DashboardFixture):
    def _seed(self):
        stamp = lambda value: value.isoformat(timespec="milliseconds")
        self.old_location = self._record_location(
            NOW - timedelta(days=100), stamp(NOW - timedelta(days=100)), serial=1)
        self.first_location = self._record_location(
            NOW - timedelta(hours=1), stamp(NOW - timedelta(hours=1)), serial=2)
        self.second_location = self._record_location(
            NOW - timedelta(minutes=30), stamp(NOW - timedelta(minutes=30)), serial=3,
            terminal_id=SECOND_TERMINAL_ID)
        self.third_location = self._record_location(
            NOW - timedelta(minutes=2), stamp(NOW - timedelta(minutes=2)), serial=4)
        body = can_body([(0x18F00400, bytes.fromhex("FFFFFF803EFFFFFF"))])
        self.can_ids = [self._record(0x0705, body, serial, NOW - timedelta(minutes=5))
                        for serial in (10, 11)]
        self.apc_ids = [self._record(0x0B19, APC_BODY, serial, NOW - timedelta(minutes=4))
                        for serial in (20, 21)]
        directory = Path(self.temporary.name)
        self.clients_path = directory / "clients.json"
        self.clients_path.write_text(json.dumps({"clients": {
            "authority": {"token_sha256": FULL_HASH, "terminals": "*",
                          "datasets": ["vehicles", "device_status", "locations", "can",
                                       "apc", "route_events"],
                          "source_cidrs": ["203.0.113.0/24"]},
            "depot-view": {"token_sha256": LIMITED_HASH, "terminals": [SECOND_TERMINAL_ID],
                           "datasets": ["locations"], "source_cidrs": ["0.0.0.0/0"]},
        }}), encoding="utf-8")
        self.vehicles_path = directory / "vehicles.json"
        self.vehicles_path.write_text(json.dumps({"vehicles": {
            TERMINAL_ID: {"registration_number": "DL1PC0001", "can_decoder": "j1939"},
        }}), encoding="utf-8")
        self.api_config = AuthorityAPIConfig(
            enabled=True, port=0, clients_path=str(self.clients_path),
            vehicles_path=str(self.vehicles_path), rate_limit_per_minute=60)
        self.api = AuthorityAPIServer(self.api_config, self.config, self.database_path, self.metrics)

    def _record(self, message_id, body, serial, when):
        message = parse_frame(build_frame(message_id, TERMINAL_ID, serial, body))
        result = self.store.record_message(
            message, parse_message_body(message), listener="plain", peer_ip="198.51.100.77",
            peer_port=41000, accepted=True, message_name="test")
        self.store.connection.execute("UPDATE raw_frames SET received_at=? WHERE id=?",
                                      (when.isoformat(timespec="milliseconds"), result.raw_frame_id))
        self.store.connection.commit()
        return result.raw_frame_id

    def get(self, path, token=FULL_TOKEN, peer=AUTHORITY_IP, method="GET", headers=None):
        merged = {"Authorization": f"Bearer {token}"} if token else {}
        merged.update(headers or {})
        return self.api.handle(method, path, merged, peer, now=NOW)

    def test_authentication_source_allowlist_and_proxy_trust(self):
        status, document, headers = self.get("/authority/v1/locations", token=None)
        self.assertEqual((status, document["error"]), (401, "unauthorized"))
        self.assertIn("Bearer", headers["WWW-Authenticate"])
        self.assertEqual(self.get("/authority/v1/locations", token="jtt808a_wrong")[0], 401)
        self.assertEqual(self.get("/authority/v1/locations", peer="198.51.100.9")[1]["error"],
                         "source_not_permitted")
        # Behind the loopback proxy, only the proxy-appended last hop is trusted.
        forwarded = {"X-Forwarded-For": "198.51.100.9, " + AUTHORITY_IP}
        self.assertEqual(self.get("/authority/v1/locations", peer="127.0.0.1", headers=forwarded)[0], 200)
        spoofed = {"X-Forwarded-For": AUTHORITY_IP + ", 198.51.100.9"}
        self.assertEqual(self.get("/authority/v1/locations", peer="127.0.0.1", headers=spoofed)[0], 403)
        # A non-loopback peer cannot claim an allowlisted address through the header.
        self.assertEqual(self.get("/authority/v1/locations", peer="198.51.100.9",
                                  headers={"X-Forwarded-For": AUTHORITY_IP})[0], 403)

    def test_repeated_failed_authentication_is_throttled_per_source(self):
        for _ in range(20):
            self.assertEqual(self.get("/authority/v1", token="jtt808a_guess")[0], 401)
        status, document, headers = self.get("/authority/v1")
        self.assertEqual((status, document["error"]), (429, "too_many_failed_authentications"))
        self.assertIn("Retry-After", headers)

    def test_dataset_and_terminal_scope(self):
        status, document, _ = self.get("/authority/v1/locations", token=LIMITED_TOKEN)
        self.assertEqual(status, 200)
        self.assertEqual({row["terminal_id"] for row in document["data"]}, {SECOND_TERMINAL_ID})
        status, document, _ = self.get(f"/authority/v1/locations?terminal_id={TERMINAL_ID}",
                                       token=LIMITED_TOKEN)
        self.assertEqual((status, document["error"]), (403, "terminal_not_permitted"))
        self.assertEqual(self.get("/authority/v1/can", token=LIMITED_TOKEN)[1]["error"],
                         "dataset_not_permitted")
        self.assertEqual(self.get("/authority/v1", token=LIMITED_TOKEN)[1]["datasets"], ["locations"])

    def test_location_cursor_paging_and_retention_window(self):
        seen, after = [], 0
        while True:
            status, document, _ = self.get(f"/authority/v1/locations?after={after}&limit=1")
            self.assertEqual(status, 200)
            seen.extend(row["record_id"] for row in document["data"])
            after = document["next_after"]
            if not document["has_more"]:
                break
        self.assertEqual(seen, [self.first_location, self.second_location, self.third_location])
        self.assertNotIn(self.old_location, seen)
        self.assertEqual(document["window_start"], "2026-05-29T12:00:00.000Z")
        status, document, _ = self.get(f"/authority/v1/locations?after={after}")
        self.assertEqual((document["data"], document["next_after"], document["has_more"]),
                         ([], after, False))
        first = self.get("/authority/v1/locations?limit=1")[1]["data"][0]
        self.assertEqual(first["registration_number"], "DL1PC0001")
        self.assertEqual(first["gps_time_basis"], "device clock assumed UTC (unverified)")

    def test_can_and_apc_mark_retransmissions_and_unverified_semantics(self):
        can = self.get("/authority/v1/can")[1]["data"]
        self.assertEqual([row["record_id"] for row in can], self.can_ids)
        self.assertEqual([row["repeat_of_record_id"] for row in can], [None, self.can_ids[0]])
        self.assertEqual(can[0]["decoder"], "j1939")
        self.assertIsInstance(can[0]["readings"], list)
        apc = self.get("/authority/v1/apc")[1]["data"]
        self.assertEqual([row["repeat_of_record_id"] for row in apc], [None, self.apc_ids[0]])
        self.assertEqual(apc[0]["count_semantics"], "as_received_unverified")
        self.assertIsNone(apc[0]["decode_error"])
        self.assertIsNone(apc[0]["device_timezone"])

    def test_vehicles_device_status_and_unavailable_route_events(self):
        vehicles = self.get("/authority/v1/vehicles")[1]["data"]
        self.assertEqual([row["terminal_id"] for row in vehicles], [SECOND_TERMINAL_ID, TERMINAL_ID])
        status = {row["terminal_id"]: row for row in self.get("/authority/v1/device-status")[1]["data"]}
        self.assertTrue(status[TERMINAL_ID]["online"])
        self.assertFalse(status[SECOND_TERMINAL_ID]["online"])
        self.assertEqual(status[TERMINAL_ID]["latest_location"]["record_id"], self.third_location)
        status_code, document, _ = self.get("/authority/v1/route-events")
        self.assertEqual((status_code, document["error"]), (501, "dataset_not_available"))

    def test_request_validation(self):
        self.assertEqual(self.get("/authority/v1/locations?since=1")[0], 400)
        self.assertEqual(self.get("/authority/v1/locations?limit=1001")[0], 400)
        self.assertEqual(self.get("/authority/v1/can?limit=201")[0], 400)
        self.assertEqual(self.get("/authority/v1/locations?after=-1")[0], 400)
        self.assertEqual(self.get("/authority/v1/unknown")[0], 404)
        self.assertEqual(self.get("/dashboard")[0], 404)
        status, _, headers = self.get("/authority/v1/locations", method="POST")
        self.assertEqual((status, headers["Allow"]), (405, "GET, HEAD"))

    def test_rate_limit_returns_retry_after(self):
        self.api = AuthorityAPIServer(replace(self.api_config, rate_limit_per_minute=2),
                                      self.config, self.database_path, self.metrics)
        self.assertEqual([self.get("/authority/v1")[0] for _ in range(2)], [200, 200])
        status, document, headers = self.get("/authority/v1")
        self.assertEqual((status, document["error"], headers["Retry-After"]), (429, "rate_limited", "30"))

    def test_real_http_listener(self):
        # The live listener uses the wall clock, so the fixed fixture dates may sit outside the window.
        self.api.start()
        try:
            connection = http.client.HTTPConnection("127.0.0.1", self.api.port, timeout=5)
            connection.request("GET", "/authority/v1/vehicles", headers={
                "Authorization": f"Bearer {FULL_TOKEN}", "X-Forwarded-For": AUTHORITY_IP})
            response = connection.getresponse()
            payload = json.loads(response.read())
            self.assertEqual(response.status, 200)
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            self.assertEqual(response.getheader("Content-Type"), "application/json; charset=utf-8")
            self.assertEqual(payload["dataset"], "vehicles")
            connection.close()
        finally:
            self.api.stop()

    def test_client_file_and_server_config_validation(self):
        root = Path(__file__).resolve().parents[1] / "config"
        self.assertEqual(len(AuthorityClients.load(root / "authority-clients.example.json")), 0)
        self.assertEqual(set(load_vehicles(str(root / "vehicles.example.json"))), {"000000000001"})
        document = json.loads(self.clients_path.read_text(encoding="utf-8"))
        document["clients"]["authority"]["source_cidrs"] = []
        self.clients_path.write_text(json.dumps(document), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "source_cidrs"):
            AuthorityClients.load(self.clients_path)
        with self.assertRaisesRegex(ValueError, "loopback"):
            ServerConfig.from_environment({"JTT808_AUTHORITY_API_ENABLED": "true",
                                           "JTT808_AUTHORITY_API_HOST": "0.0.0.0"})


if __name__ == "__main__":
    import unittest
    unittest.main()
