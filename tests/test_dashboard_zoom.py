from pathlib import Path
import shutil
import subprocess
import unittest


class DashboardZoomTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js is required for dashboard JavaScript tests")
    def test_effective_zoom_through_mode_transitions_and_pending_polls(self):
        root = Path(__file__).parents[1]
        result = subprocess.run(
            ["node", str(root / "tests" / "dashboard_zoom.js"),
             str(root / "jtt808_server" / "dashboard_assets")],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
