"""Selected-period fitting regressions, independent of Leaflet geometry tests."""

from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which("node"), "Node.js required")
class DashboardFitPeriodTests(unittest.TestCase):
    def run_case(self, name):
        root = Path(__file__).parents[1]
        result = subprocess.run(
            ["node", str(root / "tests" / "dashboard_fit_period.js"),
             str(root / "jtt808_server" / "dashboard_assets"), name],
            cwd=root, capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_trim_does_not_fit_outside_range_bus_references(self):
        self.run_case("trim")

    def test_report_preset_applies_to_fitting_immediately(self):
        self.run_case("preset")

    def test_fit_applies_custom_period_and_rejects_invalid_bounds(self):
        self.run_case("custom")

    def test_pending_period_respects_newer_manual_inspection(self):
        self.run_case("pending")

    def test_empty_period_keeps_view_and_explains_why(self):
        self.run_case("empty")
