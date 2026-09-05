"""Independent regression coverage for the new operator console.

Only synthetic reports are served. Chromium uses the vendored Leaflet and the
production dashboard's no-external-tiles CSP; no npm dependencies are required.
"""

import os
from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).parents[1]
ASSETS = ROOT / "jtt808_server" / "dashboard_assets"
NODE = shutil.which("node")
BROWSER = next(
    (
        candidate
        for candidate in (
            os.environ.get("JTT808_TEST_BROWSER", ""),
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            shutil.which("chromium"),
            shutil.which("google-chrome"),
        )
        if candidate and Path(candidate).is_file()
    ),
    None,
)


class DashboardRewriteTests(unittest.TestCase):
    @unittest.skipUnless(NODE, "Node.js required")
    def test_core_contract_in_independent_timezones(self):
        for timezone in ("UTC", "America/Los_Angeles", "Asia/Tokyo"):
            with self.subTest(timezone=timezone):
                result = subprocess.run(
                    [NODE, str(ROOT / "tests" / "dashboard_rewrite_core.js"), str(ASSETS)],
                    cwd=ROOT,
                    env={**os.environ, "TZ": timezone},
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(NODE and BROWSER, "Real Chromium and Node.js required")
    def test_rendered_semantics_and_exact_leaflet_views(self):
        result = subprocess.run(
            [
                NODE,
                str(ROOT / "tests" / "dashboard_rewrite_browser.js"),
                str(ASSETS),
                BROWSER,
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=150,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
