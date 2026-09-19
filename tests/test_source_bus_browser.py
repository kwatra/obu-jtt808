"""Real management UI against synthetic source-scoped zero-ID history."""
from dataclasses import replace
import json
from pathlib import Path
import shutil
import subprocess
import unittest

from jtt808_server.dashboard import DashboardQueries, DashboardServer
from jtt808_server.observability import Metrics
from tests.test_dashboard_viewport_browser import BROWSER
from tests import test_source_bus_identity as fixtures
from tests.test_can_protocol import can_body


class SourceBusBrowserTests(unittest.TestCase):
    setUp = fixtures.SourceBusIdentityTests.setUp
    record = fixtures.SourceBusIdentityTests.record

    @unittest.skipUnless(BROWSER and shutil.which("node"), "Real Chromium and Node.js required")
    def test_source_pairs_stay_separate_in_map_selection_and_can_series(self):
        for peer in fixtures.PEERS[:3]:
            self.record(peer)
            self.record(peer, body=can_body([(0x18F00400, bytes.fromhex("FFFFFF803EFFFFFF"))]),
                        message_id=1797)
        config = replace(self.config, port=0)

        class FixedQueries(DashboardQueries):
            def snapshot(self, query, metrics, readiness, **kwargs):
                return super().snapshot(query, metrics, readiness, now=fixtures.NOW)

            def can_snapshot(self, query, **kwargs):
                return super().can_snapshot(query, now=fixtures.NOW)

        server = DashboardServer(config, self.path, Metrics(), lambda: (True, {"database": "open"}))
        server.queries = FixedQueries(self.path, config)
        server.start()
        self.addCleanup(server.stop)
        root = Path(__file__).parents[1]
        result = subprocess.run(
            ["node", str(root / "tests" / "source_bus_browser.js"), BROWSER,
             f"http://127.0.0.1:{server.port}"], cwd=root, capture_output=True, text=True,
            encoding="utf-8", timeout=90)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout),
                         {"source_scoped_map": True, "source_scoped_can": True, "errors": 0})
