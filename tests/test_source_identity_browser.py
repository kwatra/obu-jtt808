"""Synthetic source-identity fixtures also used against frozen/served CAN assets."""
from datetime import timedelta
import json
from pathlib import Path
import shutil
import subprocess
import unittest

from jtt808_server.config import DashboardConfig
from jtt808_server.dashboard import DashboardServer
from jtt808_server.observability import Metrics
from jtt808_server.protocol import build_frame, parse_frame, parse_message_body
from jtt808_server.storage import SQLiteStore
from jtt808_simulator.client import build_location_body
from jtt808_simulator.config import SimulatorConfig, TrafficConfig
from tests.test_can_dashboard import CANPreviewQueries
from tests.test_can_signals import signal_body
from tests.test_dashboard import NOW
from tests.test_dashboard_deployment_guards import TemporaryDirectory
from tests.test_dashboard_viewport_browser import BROWSER


class SourceIdentityFixture(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.path = Path(self.directory.__enter__()) / "synthetic.sqlite3"
        self.addCleanup(self.directory.__exit__, None, None, None)
        self.store = SQLiteStore(str(self.path))
        self.store.open()
        self.addCleanup(self.store.close)
        self.config = DashboardConfig(enabled=True, port=0)
        self.metrics = Metrics()
        self.readiness = lambda: (True, {"database": "open", "listeners": ["plain"]})
        self.ids = ["0" * 12 + "@" + ip for ip in ("192.0.2.11", "192.0.2.12")]
        self.ids.append("000000000123")
        self._seed()

    def _seed(self):
        simulator = SimulatorConfig(traffic=TrafficConfig(speed_kph=20))
        for index, identity in enumerate(self.ids):
            terminal, _, source = identity.partition("@")
            source = source or "192.0.2.13"
            for second in (240, 180):
                when = NOW - timedelta(seconds=second)
                body = build_location_body(simulator, when, 0)
                for message_id, payload in ((512, body), (1797, signal_body(source=0x45))):
                    message = parse_frame(build_frame(message_id, terminal, second + index, payload))
                    recorded = self.store.record_message(
                        message, parse_message_body(message), listener="plain", peer_ip=source,
                        peer_port=40000 + second, accepted=True, message_name="synthetic")
                    text = when.isoformat(timespec="milliseconds").replace("+00:00", "Z")
                    self.store.connection.execute("UPDATE raw_frames SET received_at=? WHERE id=?",
                                                  (text, recorded.raw_frame_id))
                    self.store.connection.execute("UPDATE locations SET first_received_at=? WHERE raw_frame_id=?",
                                                  (text, recorded.raw_frame_id))
        self.store.connection.commit()


class SourceIdentityBrowserTests(SourceIdentityFixture):
    @unittest.skipUnless(BROWSER and shutil.which("node"), "Real Chromium and Node.js required")
    def test_source_scoped_can_cards_filters_and_distinct_series(self):
        server = DashboardServer(self.config, str(self.path), self.metrics, self.readiness)
        server.queries = CANPreviewQueries(str(self.path), self.config)
        server.start()
        self.addCleanup(server.stop)
        root = Path(__file__).parents[1]
        result = subprocess.run(
            ["node", str(root / "tests" / "source_identity_browser.js"), BROWSER,
             f"http://127.0.0.1:{server.port}"],
            cwd=root, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(json.loads(result.stdout)["source_identity_browser"])


if __name__ == "__main__":
    unittest.main()
