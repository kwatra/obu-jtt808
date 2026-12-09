"""Local-only regression cases for the deployment admission decisions."""
import ast
from contextlib import contextmanager, nullcontext, redirect_stdout
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import secrets
import shutil
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from deploy.aws.dashboard import cloud_guard, deploy_window, settings


@contextmanager
def TemporaryDirectory():
    """Keep disposable synthetic cases in ignored repository state."""
    root = settings.STATE / "test-cases" / secrets.token_hex(16)
    root.mkdir(parents=True)
    try:
        yield str(root)
    finally:
        shutil.rmtree(root)


class GuardCases(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Native watchdog process identity requires Windows")
    def test_process_identity_is_live_and_creation_specific(self):
        self.assertGreater(cloud_guard.process_identity(os.getpid()), 0)
        with self.assertRaises(AssertionError):
            cloud_guard.process_identity(0)

    def test_registry_enablement_matches_runtime_defaults_and_strings(self):
        source = settings.CODE / "remote_release.py"
        function = next(node for node in ast.parse(source.read_text()).body
                        if isinstance(node, ast.FunctionDef) and node.name == "registry_enabled")
        namespace = {}
        exec(compile(ast.Module(body=[function], type_ignores=[]), str(source), "exec"), namespace)
        enabled = namespace["registry_enabled"]
        for value in (None, True, "true", "  YES ", "1", "on"):
            self.assertTrue(enabled(value))
        for value in (False, "false", " OFF ", "0", "no"):
            self.assertFalse(enabled(value))
        for value in ([], 1, "maybe"):
            with self.assertRaises(AssertionError):
                enabled(value)

    def test_post_restart_growth_and_quiet_exception(self):
        zero = {"raw_frames": 0, "accepted": 0, "approved_fleet_raw": 0,
                "approved_fleet_accepted": 0, "currently_active_raw": 0,
                "currently_active_accepted": 0}
        quiet = {"growth_since_restart": zero, "growth_since_backup": {"raw_frames": 0},
                 "preflight_ingest_state": "quiet_no_recent_traffic"}
        self.assertFalse(deploy_window.ingest_observed(quiet, True))
        with self.assertRaises(AssertionError):
            deploy_window.ingest_observed(quiet, False)
        prereboot_only = deepcopy(quiet)
        prereboot_only["growth_since_backup"]["raw_frames"] = 10
        with self.assertRaises(AssertionError):
            deploy_window.ingest_observed(prereboot_only, True)
        rejected = deepcopy(quiet)
        rejected["growth_since_restart"]["raw_frames"] = 1
        with self.assertRaises(AssertionError):
            deploy_window.ingest_observed(rejected, True)
        working = deepcopy(quiet)
        working["growth_since_restart"] = {key: 1 for key in zero}
        self.assertTrue(deploy_window.ingest_observed(working, False))
        working["preflight_ingest_state"] = "active"
        self.assertTrue(deploy_window.ingest_observed(working, False))
        working["growth_since_restart"]["currently_active_accepted"] = 0
        with self.assertRaises(AssertionError):
            deploy_window.ingest_observed(working, True)

    def test_budget_keeps_sixty_seconds_for_recovery(self):
        with patch.object(deploy_window.time, "monotonic", return_value=100):
            deploy_window.budget(251, 90)
            with self.assertRaises(AssertionError):
                deploy_window.budget(250, 90)

    def test_heartbeat_write_failure_still_attempts_restoration(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            baseline = root / "baseline.json"
            baseline.write_text("{}")
            real_replace = os.replace
            writes = [0]
            clock = [0.0]
            def replace(source, target):
                writes[0] += 1
                if writes[0] > 1:
                    raise PermissionError("simulated heartbeat sharing failure")
                real_replace(source, target)
            def sleep(seconds):
                clock[0] += seconds
            with patch.object(cloud_guard, "ROOT", root), patch.object(cloud_guard, "BASELINE", baseline), \
                    patch.object(cloud_guard, "process_identity", return_value=1), \
                    patch.object(cloud_guard, "log"), patch.object(cloud_guard, "restore") as restore, \
                    patch.object(cloud_guard.os, "replace", side_effect=replace), \
                    patch.object(cloud_guard.time, "monotonic", side_effect=lambda: clock[0]), \
                    patch.object(cloud_guard.time, "sleep", side_effect=sleep), redirect_stdout(io.StringIO()):
                with self.assertRaises(PermissionError):
                    cloud_guard.watchdog(720, "a" * 32)
                restore.assert_called_once_with({})

    def test_retirement_acknowledgement_prevents_later_restore(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            baseline = root / "baseline.json"
            baseline.write_text("{}")
            run_id = "b" * 32
            (root / ("retire-" + run_id)).write_text(run_id)
            with patch.object(cloud_guard, "ROOT", root), patch.object(cloud_guard, "BASELINE", baseline), \
                    patch.object(cloud_guard, "process_identity", return_value=1), \
                    patch.object(cloud_guard, "log"), patch.object(cloud_guard, "check"), \
                    patch.object(cloud_guard, "restore") as restore, redirect_stdout(io.StringIO()):
                cloud_guard.watchdog(720, run_id)
                self.assertEqual(json.loads((root / ("watchdog-" + run_id + ".json")).read_text())["state"], "retired")
                restore.assert_not_called()

    def test_new_window_rejects_an_unretired_old_watchdog(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "watchdog-old.json").write_text(json.dumps({"run_id": "old", "state": "armed"}))
            with patch.object(cloud_guard, "ROOT", root), patch.object(cloud_guard, "require_watchdog"), \
                    patch.object(cloud_guard, "check") as check:
                with self.assertRaises(AssertionError):
                    cloud_guard.open_window("c" * 32)
                check.assert_not_called()

    def test_doubled_watchdog_remains_process_pinned_and_requires_sufficient_time(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            baseline = root / "baseline.json"
            baseline.write_text("{}")
            run_id = "d" * 32
            state = {"run_id": run_id, "state": "armed", "seconds": 1440,
                     "pid": 123, "process_created": 456, "heartbeat_monotonic": 100,
                     "deadline_monotonic": 1540,
                     "baseline_sha256": cloud_guard.hashlib.sha256(b"{}").hexdigest()}
            path = root / ("watchdog-" + run_id + ".json")
            with patch.object(cloud_guard, "ROOT", root), patch.object(cloud_guard, "BASELINE", baseline), \
                    patch.object(cloud_guard, "process_identity", return_value=456), \
                    patch.object(cloud_guard.time, "monotonic", return_value=100):
                path.write_text(json.dumps(state))
                self.assertEqual(cloud_guard.require_watchdog(run_id, minimum_remaining=1020), state)
                for key, value in (("process_created", 999), ("heartbeat_monotonic", 80),
                                   ("deadline_monotonic", 1000), ("seconds", 2880)):
                    path.write_text(json.dumps(state | {key: value}))
                    with self.subTest(key=key), self.assertRaises(AssertionError):
                        cloud_guard.require_watchdog(run_id, minimum_remaining=1020)
            (root / ("retire-" + run_id)).write_text(run_id)
            path.unlink()
            with patch.object(cloud_guard, "ROOT", root), patch.object(cloud_guard, "BASELINE", baseline), \
                    patch.object(cloud_guard, "process_identity", return_value=456), \
                    patch.object(cloud_guard, "log"), patch.object(cloud_guard, "check"), \
                    patch.object(cloud_guard, "restore") as restore, redirect_stdout(io.StringIO()):
                cloud_guard.watchdog(1440, run_id)
                self.assertEqual(json.loads(path.read_text())["state"], "retired")
                restore.assert_not_called()

    def test_finalization_deadline_and_atomic_marker_order(self):
        source = settings.CODE / "remote_release.py"
        function = next(node for node in ast.parse(source.read_text()).body
                        if isinstance(node, ast.FunctionDef) and node.name == "finalize")
        for expired in (True, False):
            with self.subTest(expired=expired), TemporaryDirectory() as temporary:
                work = Path(temporary)
                state = {"state": "activated", "commit": "d" * 40, "rollback_deadline_epoch": 999,
                         "new_release": str(work / "release"), "rollback_unit": "test"}
                (work / "state.json").write_text(json.dumps(state))
                stop = Mock(side_effect=RuntimeError("simulated stop failure"))
                namespace = {
                    "verify": lambda _: {}, "json": json, "Path": Path,
                    "lifecycle_lock": lambda _: nullcontext(), "run": stop,
                    "time": SimpleNamespace(time=lambda: 1000 if expired else 100),
                    "CURRENT": SimpleNamespace(resolve=lambda: Path(state["new_release"])),
                    "os": SimpleNamespace(replace=os.replace, fsync=lambda _: None,
                                          open=lambda *_: 999, close=lambda _: None, O_RDONLY=0, O_DIRECTORY=0),
                }
                exec(compile(ast.Module(body=[function], type_ignores=[]), str(source), "exec"), namespace)
                with self.assertRaises(AssertionError if expired else RuntimeError):
                    namespace["finalize"](work)
                if expired:
                    self.assertFalse((work / "finalized").exists())
                    stop.assert_not_called()
                else:
                    self.assertEqual((work / "finalized").read_bytes(), (state["commit"] + "\n").encode())
                    self.assertFalse((work / "finalized.pending").exists())
                    stop.assert_called_once()


if __name__ == "__main__":
    unittest.main(verbosity=2)
