"""Playback clock follows the selected period without losing per-bus history."""

from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which("node"), "Node.js required")
class DashboardPlaybackPeriodTests(unittest.TestCase):
    def run_case(self, name):
        root = Path(__file__).parents[1]
        result = subprocess.run(
            ["node", str(root / "tests" / "dashboard_playback_period.js"),
             str(root / "jtt808_server" / "dashboard_assets"), name],
            cwd=root, capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_default_playback_uses_the_selected_period_for_every_bus(self):
        self.run_case("initial")

    def test_period_change_resets_explicit_all_time_override(self):
        self.run_case("override")

    def test_buffered_old_and_future_gps_times_cannot_extend_the_clock(self):
        self.run_case("gps")

    def test_empty_period_cannot_replay_older_history(self):
        self.run_case("empty")
