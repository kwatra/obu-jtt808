"""Active-only camera coverage with synthetic data, never AWS or vehicle traffic."""
import json
import os
from pathlib import Path
import subprocess
import unittest

from tests.test_dashboard_rewrite import BROWSER, NODE


ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "jtt808_server" / "dashboard_assets"


class DashboardActiveFitTests(unittest.TestCase):
    @unittest.skipUnless(NODE, "Node.js required")
    def test_movement_window_controller_and_animation(self):
        for zone in ("UTC", "Asia/Kolkata", "America/Los_Angeles"):
            with self.subTest(timezone=zone):
                result = subprocess.run(
                    [NODE, str(ROOT / "tests" / "dashboard_active_fit.js"), str(ASSETS)],
                    cwd=ROOT, env={**os.environ, "TZ": zone},
                    capture_output=True, text=True, encoding="utf-8", timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertTrue(json.loads(result.stdout)["passed"])

    @unittest.skipUnless(NODE and BROWSER, "Real Chromium and Node.js required")
    def test_actual_checkbox_and_dynamic_leaflet_camera(self):
        result = subprocess.run(
            [NODE, str(ROOT / "tests" / "dashboard_active_fit_browser.js"), str(ASSETS), BROWSER],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=90,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        evidence = json.loads(result.stdout)
        self.assertEqual(evidence["viewports"], ["desktop", "mobile"])
        self.assertEqual(evidence["browser_errors"], 0)
