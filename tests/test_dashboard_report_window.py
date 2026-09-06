import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest

from tests.test_dashboard_viewport_browser import BROWSER


ROOT = Path(__file__).parents[1]
ASSETS = ROOT / "jtt808_server" / "dashboard_assets"


@unittest.skipUnless(shutil.which("node"), "Node.js required")
class DashboardReportWindowTests(unittest.TestCase):
    def run_case(self, case):
        result = subprocess.run(
            ["node", str(ROOT / "tests" / "dashboard_report_window.js"), str(ASSETS), case],
            cwd=ROOT, env={**os.environ, "TZ": "America/Los_Angeles"},
            capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(json.loads(result.stdout)["passed"])

    def test_all_observed_contact_landmarks_and_invalid_times(self):
        self.run_case("landmarks")

    def test_exact_dates_and_sliders_synchronize_without_requests(self):
        self.run_case("synchronization")

    def test_ordering_crossing_and_keyboard_steps(self):
        self.run_case("crossing")

    def test_custom_initializes_from_current_applied_or_pending_period(self):
        self.run_case("initialization")

    def test_contact_poll_preserves_draft_domain_and_dragged_bounds(self):
        self.run_case("polling")

    def test_31_day_limit_without_restricting_historical_domain(self):
        self.run_case("validation")

    def test_apply_exact_receive_bounds_resets_replay_override(self):
        self.run_case("exact")

    @unittest.skipUnless(BROWSER, "Real Chromium required")
    def test_real_chromium_desktop_mobile_native_handles(self):
        result = subprocess.run(
            ["node", str(ROOT / "tests" / "dashboard_report_window_browser.js"), str(ASSETS), BROWSER],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        evidence = json.loads(result.stdout)
        self.assertEqual(evidence["browser_errors"], 0)
        self.assertEqual(evidence["maximum_concurrent_dashboard_requests"], 1)
        self.assertEqual(evidence["viewports"], ["desktop", "mobile"])
        self.assertEqual(evidence["native_input_checks"], 8)
