import os
from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).parents[1]
BROWSER = next((path for path in (
    os.environ.get("JTT808_TEST_BROWSER", ""),
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
) if path and Path(path).is_file()), None)


class DashboardViewportBrowserTests(unittest.TestCase):
    @unittest.skipUnless(BROWSER and shutil.which("node"), "Real Chromium and Node.js required")
    def test_live_viewport_matches_real_leaflet_playback_fit(self):
        result = subprocess.run(
            ["node", str(ROOT / "tests" / "dashboard_viewport_browser.js"),
             str(ROOT / "jtt808_server" / "dashboard_assets"), BROWSER],
            capture_output=True, text=True, encoding="utf-8", timeout=90,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
