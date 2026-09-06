"""Focused coverage for the shared bus selection and all-bus playback display."""
import subprocess
import unittest

from tests.test_dashboard_rewrite import ASSETS, NODE, ROOT


class DashboardSelectionTests(unittest.TestCase):
    @unittest.skipUnless(NODE, "Node.js required")
    def test_selection_and_playback_reference_positions(self):
        result = subprocess.run(
            [NODE, str(ROOT / "tests" / "dashboard_selection.js"), str(ASSETS)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
