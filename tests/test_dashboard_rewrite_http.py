"""Exercise the unchanged real HTTP privacy boundary with the rewritten assets."""

import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from jtt808_server.dashboard import DashboardServer
from tests.test_dashboard import DashboardFixture


class DashboardRewriteHttpTests(DashboardFixture):
    def test_new_assets_keep_the_real_read_only_http_contract(self):
        server = DashboardServer(
            self.config, self.database_path, self.metrics, self.readiness
        )
        server.start()
        base = f"http://127.0.0.1:{server.port}"
        try:
            for resource, content_type in (
                ("/", "text/html"),
                ("/assets/dashboard.js", "text/javascript"),
                ("/assets/dashboard.css", "text/css"),
                ("/assets/leaflet.js", "text/javascript"),
                ("/assets/leaflet.css", "text/css"),
                ("/api/dashboard?scope=all", "application/json"),
                ("/api/logs?limit=1", "application/json"),
            ):
                with self.subTest(resource=resource), urlopen(base + resource) as response:
                    self.assertEqual(response.status, 200)
                    self.assertEqual(response.headers.get_content_type(), content_type)
                    self.assertEqual(response.headers["Cache-Control"], "no-store")
                    self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
                    self.assertEqual(response.headers["X-Frame-Options"], "DENY")
                    self.assertIsNone(response.headers.get("Access-Control-Allow-Origin"))
                    policy = response.headers["Content-Security-Policy"]
                    self.assertIn("script-src 'self'", policy)
                    self.assertIn("connect-src 'self'", policy)
                    self.assertNotIn("unsafe-inline", policy)
                    body = response.read().decode("utf-8")
                    if resource == "/":
                        self.assertIn('id="map-canvas"', body)
                        self.assertIn('id="preview-notice"', body)
                    if resource.startswith("/api/"):
                        payload = json.loads(body)
                        for forbidden in (
                            "live-device-secret",
                            "wrong-secret",
                            "198.51.100.77",
                            "sensitive diagnostic",
                        ):
                            self.assertNotIn(forbidden, body)
                        if resource.startswith("/api/dashboard"):
                            self.assertEqual(payload["map"]["tile_url"], "")
                            self.assertTrue(payload["bus_status"][0]["latest_location"]["flags"]["zero_coordinate"])
                        else:
                            self.assertEqual(len(payload["entries"]), 1)
                            self.assertTrue(payload["pagination"]["has_older"])
                            self.assertEqual(
                                set(payload["entries"][0]),
                                {
                                    "id", "received_at", "listener", "terminal_id",
                                    "message_id", "message_name", "serial",
                                    "protocol_edition", "checksum_ok", "valid",
                                    "accepted", "duplicate", "error_code",
                                },
                            )
            for request, status in (
                (Request(base + "/api/dashboard", method="POST"), 405),
                (Request(base + "/", headers={"Host": "untrusted.example"}), 421),
                (Request(base + "/assets/../dashboard.py"), 404),
            ):
                with self.subTest(status=status), self.assertRaises(HTTPError) as error:
                    urlopen(request)
                self.assertEqual(error.exception.code, status)
        finally:
            server.stop()
