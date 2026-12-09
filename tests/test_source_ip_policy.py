from contextlib import ExitStack, redirect_stdout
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
