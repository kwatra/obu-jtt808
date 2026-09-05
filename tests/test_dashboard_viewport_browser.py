import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).parents[1]
BROWSER = next((path for path in (
    os.environ.get("JTT808_TEST_BROWSER", ""),
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    shutil.which("chromium") or "",
    shutil.which("google-chrome") or "",
) if path and Path(path).is_file()), None)


class DashboardViewportBrowserTests(unittest.TestCase):
    @unittest.skipUnless(BROWSER and shutil.which("node"), "Real Chromium and Node.js required")
    def test_live_viewport_matches_real_leaflet_playback_fit(self):
        result = subprocess.run(
            ["node", str(ROOT / "tests" / "dashboard_viewport_browser.js"),
             str(ROOT / "jtt808_server" / "dashboard_assets"), BROWSER, "500"],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=150,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        evidence = json.loads(result.stdout.strip())
        self.assertEqual(len(evidence["real_leaflet_viewports"]), 23)
        self.assertEqual(evidence["browser_errors"], 0)
        self.assertEqual(evidence["maximum_concurrent_dashboard_requests"], 1)
        self.assertEqual(evidence["fixture_receipt_delay_ms"], 500)
        self.assertGreater(evidence["delayed_dashboard_receipts"], 0)
