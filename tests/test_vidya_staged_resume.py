from contextlib import ExitStack, redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from deploy.aws.dashboard import can_deploy as controller, can_release, remote_release as remote
from tests.test_dashboard_deployment_guards import TemporaryDirectory


COMMIT = "b" * 40
WORK = "/var/backups/obu-jtt808/live-dashboard-" + COMMIT[:12] + "-20260930T000000Z"


class StagedStateTests(unittest.TestCase):
    def test_fresh_stage_checks_both_trees_protected_files_manifest_and_backup_age(self):
        for drift in (None, "state", "current", "previous_tree", "candidate_tree",
                      "protected", "manifest", "payload", "expired"):
            with self.subTest(drift=drift), TemporaryDirectory() as folder, ExitStack() as stack:
                work = Path(folder)
                new = work / "candidate"
                new.mkdir()
                previous = work / "previous"
                manifest = {"files": {"can.html": {"sha256": "a" * 64}}}
                state = {"state": "staged", "previous_release": str(previous), "new_release": str(new),
                         "backup": {"created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
                         "manifest": manifest}
                if drift == "state":
                    state["state"] = "activated"
                if drift == "expired":
                    state["backup"]["created_utc"] = "2000-01-01T00:00:00Z"
                for name, value in (("state.json", state), ("previous-tree.json", {}),
                                    ("staged-tree.json", {}), ("protected-before.json", {})):
                    (work / name).write_text(json.dumps(value))
                (new / remote.MANIFEST).write_text(json.dumps({} if drift == "manifest" else manifest))
                stack.enter_context(patch.object(remote, "CURRENT", SimpleNamespace(
                    resolve=lambda: new if drift == "current" else previous)))
                stack.enter_context(patch.object(remote, "tree", side_effect=lambda path: (
                    {"changed": True} if (path == previous and drift == "previous_tree")
                    or (path == new and drift == "candidate_tree") else {})))
                stack.enter_context(patch.object(remote, "protected_snapshot",
                                                return_value={"changed": True} if drift == "protected" else {}))
                stack.enter_context(patch.object(remote, "digest", return_value="f" * 64 if drift == "payload" else "a" * 64))
                if drift:
                    with self.assertRaises(AssertionError):
                        remote.staged_state(work)
                else:
                    self.assertEqual(remote.staged_state(work), state)

    def test_resume_status_requires_same_source_profile_and_application_pid(self):
        spec = {"commit": COMMIT, "release_profile": can_release.VIDYA_PROFILE,
                "runtime_changed_files": can_release.VIDYA_NOTICE_FILES,
                "expected_previous_release": "/previous", "files": {"can.html": "hash"}}
        original = {"commit": COMMIT, "can_spec": spec, "previous_release": "/previous",
                    "new_release": "/candidate", "before": {"services": {"obu-jtt808": {"MainPID": "123"}}},
                    "manifest": {"files": spec["files"], "release_type": "vidya_dbc_v1_overlay"}}
        for drift in (None, "commit", "previous", "files", "profile", "pid", "rotation"):
            state = deepcopy(original)
            if drift == "commit":
                state["commit"] = "c" * 40
            if drift == "previous":
                state["previous_release"] = "/different"
            if drift == "files":
                state["manifest"]["files"] = {}
            if drift == "profile":
                state["manifest"]["release_type"] = "other"
            with self.subTest(drift=drift), patch.object(remote, "staged_state", return_value=state), \
                    patch.object(remote, "admitted_spec", side_effect=lambda value, **kwargs: value), \
                    patch.object(remote, "service", return_value={"MainPID": "456" if drift == "pid" else "123"}), \
                    patch.object(remote, "run", return_value=b'[{"active":"active"}]' if drift == "rotation" else b"[]"), \
                    patch.object(remote, "digest", return_value="d" * 64), patch.object(remote, "emit") as emit:
                if drift:
                    with self.assertRaises(AssertionError):
                        remote.staged_status(Path(WORK))
                    emit.assert_not_called()
                else:
                    remote.staged_status(Path(WORK))
                    self.assertEqual(emit.call_args.args[0], "staged_ready")
                    self.assertEqual(emit.call_args.kwargs["can_spec"], spec)


class StagedControllerTests(unittest.TestCase):
    def run_lifecycle(self, folder, *, stage_only=False, drift=None):
        spec = {"commit": COMMIT, "release_profile": can_release.VIDYA_PROFILE}
        previous = {"inherited_vendor_sha256": {}}
        operations = []
        ready = {"kind": "staged_ready", "work": WORK, "commit": COMMIT,
                 "can_spec": spec, "before": previous}
        if drift:
            ready["can_spec"] = {"changed": True}

        def action(operation, shell, **kwargs):
            operations.append(operation)
            if operation == "stage":
                return [{"kind": "preflight", **previous}, {"kind": "staged_not_activated", "work": WORK}]
            if operation == "staged-status":
                self.assertTrue(kwargs["read_only"])
                return [ready]
            return [{"can": {}, "manifest_sha256": "d" * 64}]

        with ExitStack() as stack, redirect_stdout(io.StringIO()):
            stack.enter_context(patch.object(controller, "validate_prepared", return_value=(Path(folder), spec)))
            command = stack.enter_context(patch.object(controller.deploy, "command", return_value=COMMIT.encode()))
            for name in ("trust_files", "verify_inherited_vendor"):
                stack.enter_context(patch.object(controller.deploy, name))
            for name, value in (("HOST", "synthetic"), ("SSH", [])):
                stack.enter_context(patch.object(controller.deploy, name, value, create=True))
            for name, value in (("ROOT", Path(folder)), ("NETWORK", True), ("MUTATIONS", True)):
                stack.enter_context(patch.object(controller.guard, name, value))
            for name in ("open_window", "check"):
                stack.enter_context(patch.object(controller.guard, name))
            require = stack.enter_context(patch.object(controller.guard, "require_watchdog"))
            restore = stack.enter_context(patch.object(controller.guard, "restore"))
            retire = stack.enter_context(patch.object(controller.guard, "retire_watchdog"))
            stack.enter_context(patch.object(controller.guard, "public_checks", return_value={"reachable": {22: False}}))
            stack.enter_context(patch.object(controller, "remote_action", side_effect=action))
            stack.enter_context(patch.object(controller, "served_check"))
            stack.enter_context(patch.object(controller.profile, "require_ingest"))
            stack.enter_context(patch.object(controller.time, "sleep"))
            args = {"source_identity": True, "vidya": True,
                    "stage_only": stage_only, "staged_work": None if stage_only else WORK}
            if drift:
                with self.assertRaisesRegex(AssertionError, "Staged source/spec differs"):
                    controller.execute(COMMIT, "a" * 40, "a" * 40, "e" * 32, **args)
            else:
                controller.execute(COMMIT, "a" * 40, "a" * 40, "e" * 32, **args)
            restore.assert_called_once()
            retire.assert_called_once_with("e" * 32)
            if not stage_only:
                self.assertTrue(all(call.args[0][0] == "gh" for call in command.call_args_list))
            if not drift and not stage_only:
                require.assert_any_call("e" * 32, minimum_remaining=540)
            return operations

    def test_stage_only_closes_without_activation(self):
        with TemporaryDirectory() as folder:
            self.assertEqual(self.run_lifecycle(folder, stage_only=True), ["stage"])
            self.assertFalse(json.loads((Path(folder) / "can-staged.json").read_text())["application_activated"])
            self.assertFalse((Path(folder) / "can-finalized.json").exists())

    def test_fresh_window_resume_retains_all_observations_and_finalization(self):
        with TemporaryDirectory() as folder:
            self.assertEqual(self.run_lifecycle(folder),
                             ["staged-status", "activate", "observe", "observe", "observe", "observe", "finalize"])
            self.assertTrue((Path(folder) / "can-finalized.json").exists())

    def test_mismatched_stage_closes_without_activation_or_rollback(self):
        with TemporaryDirectory() as folder:
            self.assertEqual(self.run_lifecycle(folder, drift=True), ["staged-status"])
            self.assertFalse((Path(folder) / "can-finalized.json").exists())

    def test_wrong_work_source_and_combined_modes_are_rejected_before_cloud(self):
        with patch.object(controller, "validate_prepared") as validate:
            for options in ({"staged_work": WORK.replace(COMMIT[:12], "c" * 12)},
                            {"stage_only": True, "staged_work": WORK}):
                with self.subTest(options=options), self.assertRaises(AssertionError):
                    controller.execute(COMMIT, "a" * 40, "a" * 40, "e" * 32,
                                       source_identity=True, vidya=True, **options)
            validate.assert_not_called()
