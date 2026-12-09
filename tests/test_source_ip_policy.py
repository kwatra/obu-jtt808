from contextlib import ExitStack, nullcontext, redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from deploy.aws.dashboard import can_deploy, can_release as can, remote_release as remote, settings
from tests import test_apc_deployment as apc


class SourceIPAdmissionTests(unittest.TestCase):
    def setUp(self):
        apc.APCAdmissionTests.setUp(self)
        self.acceptance = apc.APCAcceptanceAdmissionTests.build(self)[0]
        self.acceptance_commit = self.commit
        self.commit = "d" * 40
        self.h.trees[self.commit] = self.h.trees[self.acceptance_commit].copy()
        self.h.trees[self.commit]["jtt808_server/service.py"] = b"source-IP-independent admission\n"
        self.chain = [self.previous, *self.ancestors]

    def build(self, **flags):
        return can.build_apc(
            self.commit, self.acceptance_commit, self.acceptance_commit,
            self.h.config(self.acceptance_commit), self.acceptance,
            ancestry_specs=self.chain, require_readback=False,
            **({"binary_decoder": True, "accept_binary": True, "source_ip_independent": True} | flags))

    def test_exact_service_payload_preserves_all_assets_and_requires_explicit_remote_admission(self):
        spec, archive, payloads = self.build()
        self.assertEqual(list(payloads), ["jtt808_server/service.py"])
        self.assertEqual(can.additions(spec), set())
        self.assertEqual(can.release_type(spec), "source_ip_independent_v1_overlay")
        self.assertEqual(spec["served_files"], self.acceptance["served_files"])
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as source:
            self.assertEqual(source.getnames(), ["jtt808_server/service.py"])
        self.assertIs(remote.admitted_spec(spec, **can.admission_flags(spec)), spec)
        with self.assertRaisesRegex(AssertionError, "separate explicit admission"):
            remote.admitted_spec(spec, can_profile=True, apc=True, binary_decoder=True, accept_binary=True)
        with self.assertRaises(AssertionError):
            self.build(source_ip_independent=False)
        can.validate_ancestry(spec, ancestry_specs=[self.acceptance, *self.chain])

    def test_unrelated_runtime_and_incorrect_predecessor_fail_closed(self):
        original = deepcopy(self.h.trees[self.commit])
        for path in ("jtt808_server/config.py", "jtt808_server/protocol.py",
                     "jtt808_server/storage.py", can.OLD_JS, can.PREFIX + "apc.js", "config/devices.json"):
            self.h.trees[self.commit][path] = b"unexpected\n"
            with self.subTest(path=path), self.assertRaises(AssertionError):
                self.build()
            self.h.trees[self.commit] = original.copy()
        self.acceptance["archive_sha256"] = "0" * 64
        with self.assertRaises(AssertionError):
            self.build()

    def test_reviewed_runtime_source_excludes_later_authority_changes(self):
        reviewed = self.commit
        self.commit = "e" * 40
        self.h.trees[self.commit] = self.h.trees[reviewed] | {
            "jtt808_server/authority_api.py": b"undeployed authority API\n",
            "jtt808_server/config.py": b"undeployed authority settings\n",
            "jtt808_server/service.py": b"undeployed authority wiring\n",
        }
        with self.assertRaises(AssertionError):
            self.build()
        spec, archive, payloads = self.build(runtime_source=reviewed)
        self.assertEqual(payloads, {"jtt808_server/service.py": self.h.trees[reviewed]["jtt808_server/service.py"]})
        self.assertEqual(spec["runtime_source"], reviewed)
        self.assertEqual(list(spec["files"]), can.SOURCE_IP_FILES)
        self.assertNotIn("jtt808_server/authority_api.py", spec["baseline_backend_sha256_lf"])
        can.validate_ancestry(spec, ancestry_specs=[self.acceptance, *self.chain])
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as source:
            self.assertEqual(source.getnames(), can.SOURCE_IP_FILES)

    def test_browser_reuse_requires_exact_assets_and_passing_evidence(self):
        previous = self.build()[0]
        self.commit = "e" * 40
        self.h.trees[self.commit] = self.h.trees[previous["commit"]].copy()
        spec = self.build()[0]
        text = json.dumps(previous)
        evidence = {
            "browser_seconds": 30, "location": {"browser_errors": 0},
            "can": {key: True for key in (
                "actual_can_browser", "numeric_signal_browser", "source_identity_browser",
                "source_scoped_map_browser", "fleet_browser", "vidya_browser", "apc_browser")},
            "files": {"spec.json": can.sha(text.encode())} | {
                "assets/" + Path(path).name: value["sha256"]
                for path, value in previous["served_files"].items()},
        }
        proof = {"spec_json": text, "preparation_json": json.dumps(evidence)}
        with patch.object(can_deploy.deploy, "command"):
            self.assertEqual(can_deploy.reused_browser_evidence(proof, spec)["browser_reused_from"],
                             previous["commit"])
            for change in ("asset", "failed_browser", "receipt"):
                altered, candidate = deepcopy(proof), deepcopy(spec)
                if change == "asset":
                    candidate["served_files"][can.OLD_JS]["sha256"] = "0" * 64
                elif change == "failed_browser":
                    failed = deepcopy(evidence)
                    failed["can"]["apc_browser"] = False
                    altered["preparation_json"] = json.dumps(failed)
                else:
                    altered["spec_json"] += " "
                with self.subTest(change=change), self.assertRaises(AssertionError):
                    can_deploy.reused_browser_evidence(altered, candidate)

    def test_browser_proof_preserves_windows_receipt_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            text = b'{\r\n  "commit": "synthetic"\r\n}'
            (root / "spec.json").write_bytes(text)
            (root / "preparation.json").write_text(json.dumps({
                "files": {"spec.json": can.sha(text)}}))
            proof = can_deploy.read_browser_proof(root)
            self.assertEqual(proof["spec_json"].encode(), text)
            (root / "spec.json").write_bytes(text.replace(b"\r\n", b"\n"))
            with self.assertRaisesRegex(AssertionError, "Prior browser evidence changed"):
                can_deploy.read_browser_proof(root)

    def test_remote_source_ip_timer_uses_the_same_doubled_window(self):
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack, redirect_stdout(io.StringIO()):
            work = Path(folder)
            state = {"commit": self.commit, "can_spec": self.build()[0],
                     "previous_release": str(work / "old"), "new_release": str(work / "new"),
                     "rollback_unit": "synthetic-rollback"}
            stack.enter_context(patch.object(remote, "APP", work))
            stack.enter_context(patch.object(remote, "staged_state", return_value=state))
            stack.enter_context(patch.object(remote, "lifecycle_lock", return_value=nullcontext()))
            stack.enter_context(patch.object(remote, "CURRENT"))
            remote.CURRENT.resolve.return_value = work / "old"
            for name in ("chdir", "symlink", "replace"):
                stack.enter_context(patch.object(remote.os, name))
            stack.enter_context(patch.object(remote.time, "time", return_value=1000))
            run = stack.enter_context(patch.object(remote, "run", return_value=b"active"))
            stack.enter_context(patch.object(remote, "http_bytes", return_value=b"{}"))
            stack.enter_context(patch.object(remote, "verify", return_value={
                "database": {}, "currently_active_approved_ingest": {}, "approved_fleet_ingest": {}}))
            stack.enter_context(patch.object(remote, "save"))
            remote.activate(work)
            self.assertEqual(state["rollback_deadline_epoch"], 1960)
            self.assertTrue(any("--on-active=960s" in call.args for call in run.call_args_list))

    def test_browser_skip_still_checks_served_bytes_without_starting_browsers(self):
        spec = self.build()[0]
        blobs = {path: path.encode() for path in spec["served_files"]}
        spec["served_files"] = {path: {"sha256": can.sha(blob), "bytes": len(blob)}
                                for path, blob in blobs.items()}
        before = {"inherited_vendor_sha256": {
            path: can.sha(blobs[path]) for path in blobs if Path(path).name in ("leaflet.js", "leaflet.css")},
            "live_asset_sha256": {can.OLD_JS: can.sha(blobs[can.OLD_JS])}}
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack, redirect_stdout(io.StringIO()):
            root = Path(folder)
            (root / "source-browser-evidence.json").write_text("{}")
            stack.enter_context(patch.object(can_deploy.time, "monotonic", return_value=0))
            stack.enter_context(patch.object(can_deploy.guard, "ROOT", root / "window"))
            (root / "window").mkdir()
            read = stack.enter_context(patch.object(can_deploy.deploy, "read_command",
                                                   side_effect=list(blobs.values())))
            stack.enter_context(patch.object(can_deploy, "reused_browser_evidence",
                                            return_value={"browser_reused_from": "d" * 40}))
            browsers = [stack.enter_context(patch.object(owner, name)) for owner, name in (
                (can_deploy.deploy, "run_browser"), (can_deploy, "profile_browser"))]
            can_deploy.served_check(root, spec, before, 960, adaptive=True, skip_browser=True)
            self.assertEqual(read.call_count, len(blobs))
            for browser in browsers:
                browser.assert_not_called()
            can_deploy.guard.ROOT = root / "mismatch-window"
            can_deploy.guard.ROOT.mkdir()
            read.side_effect = [b"unexpected served bytes"]
            with self.assertRaisesRegex(AssertionError, "Served asset mismatch"):
                can_deploy.served_check(root, spec, before, 960, adaptive=True, skip_browser=True)

    def test_finalization_requires_installed_policy_evidence(self):
        state = {"can_spec": self.build()[0]}
        result = {"can": {"source_identity": {}, "vidya": {}, "apc": {},
                          "apc_acceptance": {"isolated_socket_acceptance_verified": True}}}
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            (work / "state.json").write_text(json.dumps(state))
            with patch.object(remote, "verify", return_value=result), \
                    patch.object(can.identity_module(), "require_evidence"):
                with self.assertRaisesRegex(AssertionError, "source-IP policy evidence"):
                    remote.finalize(work)
            self.assertFalse((work / "finalized").exists())

    def test_controller_carries_policy_opt_in_and_restores_guard(self):
        spec = self.build()[0]
        work = "/var/backups/obu-jtt808/live-dashboard-" + self.commit[:12] + "-20261209T000000Z"

        def action(operation, shell, **kwargs):
            self.assertEqual(operation, "stage")
            self.assertIn("--source-ip-independent", shell)
            self.assertIn("--allow-quiet-fleet", shell)
            return [{"kind": "preflight", "inherited_vendor_sha256": {}},
                    {"kind": "staged_not_activated", "work": work}]

        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack, redirect_stdout(io.StringIO()):
            validate = stack.enter_context(patch.object(can_deploy, "validate_prepared",
                                                        return_value=(Path(folder), spec)))
            stack.enter_context(patch.object(can_deploy.deploy, "command", return_value=self.commit.encode()))
            for name in ("trust_files", "verify_inherited_vendor"):
                stack.enter_context(patch.object(can_deploy.deploy, name))
            for name, value in (("HOST", "synthetic"), ("SSH", [])):
                stack.enter_context(patch.object(can_deploy.deploy, name, value, create=True))
            for name, value in (("ROOT", Path(folder)), ("NETWORK", True), ("MUTATIONS", True)):
                stack.enter_context(patch.object(can_deploy.guard, name, value))
            for name in ("open_window", "check", "require_watchdog"):
                stack.enter_context(patch.object(can_deploy.guard, name))
            restore = stack.enter_context(patch.object(can_deploy.guard, "restore"))
            retire = stack.enter_context(patch.object(can_deploy.guard, "retire_watchdog"))
            stack.enter_context(patch.object(can_deploy.guard, "public_checks",
                                            return_value={"reachable": {22: False}}))
            stack.enter_context(patch.object(can_deploy, "remote_action", side_effect=action))
            can_deploy.execute(self.commit, self.acceptance_commit, self.acceptance_commit, "e" * 32,
                               source_identity=True, apc=True, binary_decoder=True, accept_binary=True,
                               source_ip_independent=True, allow_quiet_fleet=True, stage_only=True)
            self.assertTrue(validate.call_args.kwargs["source_ip_independent"])
            restore.assert_called_once()
            retire.assert_called_once()


class SourceIPInstalledCheckTests(unittest.TestCase):
    def test_installed_policy_check_uses_real_sockets_and_disposable_database(self):
        def run(*args):
            if args[0] == "systemctl":
                return b"synthetic-service-user\n"
            self.assertEqual(args[:6], ("runuser", "-u", "synthetic-service-user", "--", "/usr/bin/python3", "-B"))
            result = subprocess.run([sys.executable, "-B", *args[6:]], cwd=settings.REPO,
                                    capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr.decode())
            return result.stdout

        with patch.object(remote, "CURRENT", settings.REPO), patch.object(remote, "run", side_effect=run):
            result = can.source_ip_summary()
        self.assertEqual(result["retained_arrivals"], 24)
        self.assertTrue(result["commit_before_ack_verified"])
        self.assertFalse(result["production_database_written"])

    def test_check_detects_restored_source_filter_and_disabled_authentication(self):
        for mutation in (
            "original_get = DeviceRegistry.get\n"
            "DeviceRegistry.get = lambda self, terminal: (record if record and record.permits_source('127.0.0.1') "
            "else None) if (record := original_get(self, terminal)) else None\n",
            "original_init = JT808Service.__init__\n"
            "def unsafe_init(self, config, **kwargs):\n"
            " from dataclasses import replace\n"
            " original_init(self, replace(config, require_authentication=False), **kwargs)\n"
            "JT808Service.__init__ = unsafe_init\n",
        ):
            script = can.SOURCE_IP_CHECK.replace("asyncio.run(main())", mutation + "asyncio.run(main())")
            result = subprocess.run([sys.executable, "-B", "-c", script, str(settings.REPO)],
                                    cwd=settings.REPO, capture_output=True, timeout=30)
            self.assertNotEqual(result.returncode, 0, result.stdout.decode())
            self.assertIn(b"AssertionError", result.stderr)
            self.assertNotIn(b'"roaming_source_verified": true', result.stdout)
