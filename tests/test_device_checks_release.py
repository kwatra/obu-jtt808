from contextlib import nullcontext
import copy
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import MagicMock, Mock, patch

from deploy.aws.dashboard import device_checks_deploy as controller, device_checks_release as profile
from deploy.aws.dashboard import package_release as package


class DeviceChecksReleaseTests(unittest.TestCase):
    def setUp(self):
        self.commit, self.base, self.origin = "c" * 40, "b" * 40, "a" * 40
        self.before = b"first = 1\nsecond = 2\nthird = 3\nfourth = 4\n"
        self.after = self.before.replace(b"second = 2", b"second = 20")
        self.inspection = {
            "release": "/opt/obu-jtt808/releases/live-" + self.origin + "-20261209T085241Z",
            "manifest_sha256": "1" * 64, "source_commit": self.origin,
            "runtime_sources": dict.fromkeys(profile.FILES, self.origin), "override_present": False,
            "files": dict.fromkeys(profile.FILES, profile.sha(self.before)),
            "tree": dict.fromkeys(profile.FILES, profile.sha(self.before)),
        }
        self.config = {"expectedPrevious": {
            "release": self.inspection["release"], "manifestSha256": "1" * 64, "sourceCommit": self.origin}}
        self.helpers = {name: (Path(profile.__file__).parent / name).read_bytes().replace(b"\r\n", b"\n")
                        for name in ("remote_release.py", "device_checks_release.py", "device_checks_probe.py")}
        self.proof = {"base": self.base, "files": {
            **{name: {"sha256": profile.sha(self.after)} for name in profile.FILES},
            **{"deploy/aws/dashboard/" + name: {"sha256": profile.sha(blob)}
               for name, blob in self.helpers.items() if name != "remote_release.py"}}}

    def git(self, *args):
        if args[0] == "merge-base":
            return b""
        if args[0] == "diff":
            return ("\n".join(profile.FILES) + "\n").encode()
        if args[0] == "rev-parse":
            return self.commit.encode()
        pin, path = args[1].split(":", 1)
        if path.startswith("deploy/aws/dashboard/"):
            return self.helpers[path.rsplit("/", 1)[1]]
        return self.after if pin == self.commit else self.before

    def prepare(self, directory):
        with patch.object(package, "git", side_effect=self.git), patch.object(package, "readback", return_value=self.proof):
            return profile.prepare(self.commit, self.base, self.config, self.inspection, directory)

    def test_derivation_preserves_unrelated_old_runtime_and_rejects_nonunique_context(self):
        baseline = self.before + b"older_only = True\n"
        derived = profile.apply_delta(baseline, self.before, self.after)
        self.assertEqual(derived, self.after + b"older_only = True\n")
        with self.assertRaises(AssertionError):
            profile.apply_delta(baseline + baseline, self.before, self.after)
        with self.assertRaises(AssertionError):
            profile.apply_delta(b"unrelated = True\n", self.before, self.after)

    def test_package_is_exact_three_file_feature_not_whole_current_main(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "prepared"
            spec = self.prepare(target)
            self.assertEqual(set(spec["files"]), set(profile.FILES))
            self.assertEqual(spec["baseline_tree"], self.inspection["tree"])
            self.assertEqual(profile.sha((target / "payload.tar.gz").read_bytes()), spec["archive_sha256"])
            self.assertEqual((target / "device_checks_release.py").read_bytes(), self.helpers["device_checks_release.py"])

    def test_baseline_drift_and_existing_override_abort_before_packaging(self):
        for mutation in ("hash", "override", "manifest"):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as directory:
                original = copy.deepcopy(self.inspection)
                if mutation == "hash":
                    self.inspection["files"][profile.FILES[0]] = "2" * 64
                elif mutation == "override":
                    self.inspection["override_present"] = True
                else:
                    self.inspection["manifest_sha256"] = "2" * 64
                with self.assertRaises(AssertionError):
                    self.prepare(Path(directory) / "prepared")
                self.inspection = original

    def test_fourth_runtime_change_and_unpublished_helper_are_rejected(self):
        original = self.git
        def extra_change(*args):
            return original(*args) + b"jtt808_server/authority_api.py\n" if args[0] == "diff" else original(*args)
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(package, "git", side_effect=extra_change), patch.object(package, "readback", return_value=self.proof):
                with self.assertRaises(AssertionError):
                    profile.prepare(self.commit, self.base, self.config, self.inspection, Path(directory) / "extra")
            self.proof["files"]["deploy/aws/dashboard/device_checks_probe.py"]["sha256"] = "f" * 64
            with self.assertRaises(AssertionError):
                self.prepare(Path(directory) / "helper-drift")

    def test_protected_snapshot_allows_only_the_exact_new_override(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            protected = {"/etc/obu-jtt808/server.env": {"sha256": "a" * 64, "uid": 0, "gid": 0, "mode": 0o600}}
            (work / "protected-before.json").write_text(json.dumps(protected))
            state = {"previous_release": str(work), "spec": {"baseline_tree": {"unchanged.py": "b" * 64}}}
            actual = {**protected, str(profile.DROPIN): {
                "sha256": profile.sha(profile.OVERRIDE), "uid": 0, "gid": 0, "mode": 0o644}}
            with patch.object(profile.remote, "tree", return_value=state["spec"]["baseline_tree"]):
                with patch.object(profile.remote, "protected_snapshot", return_value=actual):
                    profile.protected_expected(work, state, True)
                    with self.assertRaises(AssertionError):
                        profile.protected_expected(work, state, False)
                    actual["/etc/obu-jtt808/server.env"]["sha256"] = "c" * 64
                    with self.assertRaises(AssertionError):
                        profile.protected_expected(work, state, True)

    def test_recovery_honors_finalization_marker_and_rejects_wrong_marker(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            state = {"commit": self.commit}
            marker = work / "finalized"
            marker.write_text(self.commit + "\n")
            with patch.object(profile, "state_at", return_value=state), \
                    patch.object(profile, "verify", return_value={}) as verify, \
                    patch.object(profile.remote, "run") as run, patch.object(profile.remote, "emit"):
                profile.recover(work)
                verify.assert_called_once_with(work)
                run.assert_not_called()
                marker.write_text("d" * 40)
                with self.assertRaises(AssertionError):
                    profile.recover(work)
                run.assert_not_called()

    def test_finalize_cannot_disarm_rollback_without_successful_audit(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            with patch.object(profile, "state_at", return_value={"state": "activated"}), \
                    patch.object(profile, "verify", side_effect=AssertionError("history changed")), \
                    patch.object(profile.remote, "run") as run:
                with self.assertRaises(AssertionError):
                    profile.finalize(work)
                self.assertFalse((work / "finalized").exists())
                run.assert_not_called()

    def test_finalize_durably_marks_success_before_disarming_timer(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            state = {"state": "activated", "commit": self.commit, "new_release": str(work),
                     "application_pid": "123", "rollback_unit": "test-rollback",
                     "rollback_deadline_epoch": time.time() + 960}
            current = Mock()
            current.resolve.return_value = work
            def command(*args):
                if args[1] == "is-active":
                    self.assertFalse((work / "finalized").exists())
                    return b"active\n"
                self.assertEqual(args, ("systemctl", "stop", "test-rollback.timer"))
                self.assertEqual((work / "finalized").read_text(), self.commit + "\n")
                return b""
            with patch.object(profile, "state_at", return_value=state), \
                    patch.object(profile, "verify", return_value={"verified": True}), \
                    patch.object(profile, "protected_expected"), \
                    patch.object(profile.remote, "CURRENT", current), \
                    patch.object(profile.remote, "lifecycle_lock", return_value=nullcontext()), \
                    patch.object(profile.remote, "service", return_value={"MainPID": "123"}), \
                    patch.object(profile.remote, "run", side_effect=command), \
                    patch.object(profile.remote, "emit"), \
                    patch.object(profile.os, "O_DIRECTORY", 0, create=True), \
                    patch.object(profile.os, "open", return_value=12345), \
                    patch.object(profile.os, "close"), patch.object(profile.os, "fsync"), \
                    patch.object(profile.subprocess, "run", return_value=Mock(stdout=b"inactive\n")):
                profile.finalize(work)
            self.assertEqual(json.loads((work / "state.json").read_text())["state"], "finalized")

    def test_controller_requires_explicit_network_and_mutation_flags(self):
        with tempfile.TemporaryDirectory() as directory:
            sources = Path(directory) / "sources.json"
            sources.write_text(json.dumps(self.inspection["runtime_sources"]))
            args = ["device_checks_deploy", self.commit, "--feature-base", self.base,
                    "--runtime-sources", str(sources), "--window", "a" * 32,
                    "--watchdog-run", "b" * 32]
            with patch("sys.argv", args + ["--allow-network", "--authorize-change"]), \
                    patch.object(controller.settings, "load", return_value=self.config), \
                    patch.object(controller.deploy, "configure"), \
                    patch.object(controller, "deploy_release") as deploy:
                controller.main()
                deploy.assert_called_once_with(self.commit, self.base, self.inspection["runtime_sources"],
                                               "a" * 32, "b" * 32)
            with patch("sys.argv", args), patch.object(controller, "deploy_release") as deploy:
                with self.assertRaises(ValueError):
                    controller.main()
                deploy.assert_not_called()

    def test_remote_failure_reports_location_without_exception_payload(self):
        with patch.object(profile, "main", side_effect=RuntimeError("private exception payload")), \
                patch.object(profile.remote, "emit") as emit:
            with self.assertRaises(SystemExit) as failure:
                profile.entrypoint()
        self.assertEqual(failure.exception.code, 1)
        name, = emit.call_args.args
        self.assertEqual(name, "device_checks_failure")
        self.assertEqual(emit.call_args.kwargs["error_type"], "RuntimeError")
        self.assertTrue(emit.call_args.kwargs["frames"])
        self.assertNotIn("private exception payload", json.dumps(emit.call_args.kwargs))

    def test_explicit_verification_read_timeout_preserves_existing_default_and_api_assertions(self):
        response = MagicMock()
        response.__enter__.return_value.status = 200
        response.__enter__.return_value.read.return_value = b"{}"
        with patch.object(profile.remote.urllib.request, "urlopen", return_value=response) as request:
            profile.remote.http_bytes("/readyz", 9108)
            request.assert_called_once_with("http://127.0.0.1:9108/readyz", timeout=15)
            request.reset_mock()
            profile.remote.http_bytes("/api/dashboard?limit=1", timeout=60)
            request.assert_called_once_with("http://127.0.0.1:9110/api/dashboard?limit=1", timeout=60)
        data = {"bus_status": [], "map": {"external_tiles_enabled": False}}
        with patch.object(profile.remote, "http_bytes", return_value=json.dumps(data).encode()) as fetch:
            self.assertTrue(profile.remote.api_summary(request_timeout=60)["safe_key_check"])
            fetch.assert_called_once_with("/api/dashboard?limit=1", timeout=60)
            fetch.reset_mock()
            profile.remote.api_summary()
            fetch.assert_called_once_with("/api/dashboard?limit=1")
            data["raw_hex"] = "must still fail"
            fetch.return_value = json.dumps(data).encode()
            with self.assertRaises(AssertionError):
                profile.remote.api_summary(request_timeout=60)


if __name__ == "__main__":
    unittest.main()
