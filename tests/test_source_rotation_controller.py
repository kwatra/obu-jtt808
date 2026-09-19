"""Offline command workflow tests; no real AWS or SSH subprocesses."""
import argparse
from contextlib import ExitStack, redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from deploy.aws.source_rotation import contract, controller
from tests.test_source_rotation_contract import firewall, target
from tests.test_source_rotation_remote import Clock


def config():
    return {**target(), "profile": "synthetic", "reviewedFirewall": firewall(),
            "expectedPrevious": {"release": "synthetic"},
            "sshUser": "ubuntu", "keyPath": "synthetic", "knownHostsPath": "synthetic",
            "knownHostsSha256": "a" * 64}


def arguments(**overrides):
    result = dict(window_minutes=5, stale_days=5, terminal_id=None, execute=True, yes=True)
    result.update(overrides)
    return argparse.Namespace(**result)


class ControllerTests(unittest.TestCase):
    def test_incomplete_evidence_saves_closure_but_fails_without_requesting_another_close(self):
        clock = Clock()
        errors = {"summary": "RegistryError: final evidence unverified"}
        receipt = {"phase": "closed", "final": firewall(), "evidence_errors": errors}
        response = Mock()
        response.__enter__ = Mock(return_value=Mock(read=lambda *_: b"192.0.2.1"))
        response.__exit__ = Mock(return_value=False)
        observer = Mock()
        observer.poll.return_value = 0
        console = io.StringIO()
        with TemporaryDirectory() as directory, ExitStack() as stack:
            root = Path(directory)
            for context in (
                patch.object(controller, "ROOT", root),
                patch.object(controller, "os", SimpleNamespace(name="nt", replace=controller.os.replace)),
                patch.object(controller, "identity", return_value=target()),
                patch.object(controller, "ports", return_value=firewall()),
                patch("urllib.request.urlopen", return_value=response),
                patch.object(controller, "credentials", return_value={}),
                patch.object(controller, "signed", return_value={}),
                patch.object(controller, "ssh_args", return_value=[]),
                patch.object(controller.ssh_guard, "configure"),
                patch.object(controller, "install", return_value={}),
                patch.object(controller, "start_channel", return_value=observer),
                patch.object(controller, "finish_channel", return_value=receipt),
                patch.object(controller.time, "time", clock.now),
                redirect_stdout(console),
            ):
                stack.enter_context(context)
            control = stack.enter_context(patch.object(controller, "remote", side_effect=[
                {"phase": "prepared", "heartbeat_epoch": clock.now()},
                {"phase": "active", "deadline_epoch": clock.now()},
            ]))
            with self.assertRaisesRegex(ValueError, "final evidence is incomplete"):
                controller.run(config(), arguments())
            path = next(root.glob("*/run.json"))
            record = json.loads(path.read_text())
            self.assertTrue(record["cloud_firewall_closed"])
            self.assertTrue(record["host_ssh_cleanup_verified"])
            self.assertEqual(record["last_observation"]["evidence_errors"], errors)
            self.assertEqual(json.loads(path.with_name("next-settings.json").read_text())
                             ["reviewedFirewall"], firewall())
            self.assertEqual(json.loads(path.with_name("final-status.json").read_text()), receipt)
            self.assertEqual([call.args[2] for call in control.call_args_list], ["status", "begin"])
        event = json.loads(console.getvalue().splitlines()[-1])
        self.assertEqual(event["event"], "finished_with_incomplete_evidence")
        self.assertEqual(event["evidence_errors"], errors)
        self.assertIsNone(event["last_observation"])

    def test_prepare_failure_reports_callsites_without_private_error_contents(self):
        failure = {
            "failure": "ValueError",
            "trace": [{"file": "remote.py", "line": 167, "function": "checked_release"}],
            "message": "synthetic-private-value-must-not-be-printed",
        }
        response = SimpleNamespace(returncode=1, stdout=json.dumps(failure).encode(),
                                   stderr=b"synthetic-private-stderr")
        output = io.StringIO()
        with patch.object(controller, "ssh_args", return_value=[]), \
                patch.object(controller.subprocess, "run", return_value=response), \
                redirect_stdout(output):
            with self.assertRaisesRegex(ValueError, "Guardian preparation failed"):
                controller.install(config(), "a" * 32, {})
        event = json.loads(output.getvalue())
        self.assertEqual(event["event"], "guardian_preparation_failed")
        self.assertEqual(event["trace"], failure["trace"])
        self.assertNotIn("synthetic-private", output.getvalue())

    def test_default_plan_performs_no_mutation_or_credential_export(self):
        response = Mock()
        response.__enter__ = Mock(return_value=Mock(read=lambda *_: b"192.0.2.1\n"))
        response.__exit__ = Mock(return_value=False)
        with patch.object(controller, "identity", return_value=target()), \
                patch.object(controller, "ports", return_value=firewall()), \
                patch("urllib.request.urlopen", return_value=response), \
                patch.object(controller, "credentials") as credentials, \
                patch.object(controller, "install") as install, \
                patch.object(controller, "remote") as remote, redirect_stdout(io.StringIO()):
            controller.run(config(), arguments(execute=False, yes=False))
        credentials.assert_not_called()
        install.assert_not_called()
        remote.assert_not_called()

    def test_single_command_admits_prunes_monitors_and_obtains_final_receipt(self):
        self.successful_flow(bootstrap_owned=False)

    def test_bootstrap_closes_and_retires_before_reopening_ssh_under_vm_guardian(self):
        self.successful_flow(bootstrap_owned=True)

    def test_handoff_expiry_never_reopens_a_closed_guardian(self):
        self.successful_flow(bootstrap_owned=True, expire_handoff=True)

    def test_candidate_at_second_285_is_admitted_before_fixed_deadline(self):
        self.successful_flow(bootstrap_owned=False, late_candidate=True)

    def test_expiry_pending_candidates_are_not_reported_as_enabled(self):
        self.successful_flow(bootstrap_owned=False, pending_at_expiry=True)

    def successful_flow(self, bootstrap_owned, expire_handoff=False, late_candidate=False,
                        pending_at_expiry=False):
        clock = Clock()
        cloud = {"rules": firewall()}
        client = "192.0.2.2" if bootstrap_owned else "192.0.2.1"
        candidate = {"terminal_id": "000000000001", "cidr": "9.9.9.9/32", "matches": 2}
        state = {"phase": "prepared", "heartbeat_epoch": clock.now(), "generation": 0,
                 "final": firewall(), "conservative": firewall(), "scan": {"candidates": [candidate]},
                 "stale": {"prunable": ["1.1.1.1/32"]}, "summary": {"accepted_locations": 0}}
        calls = []

        def remote(_config, work, action, request=None, **kwargs):
            calls.append((clock.now(), action))
            if action == "begin":
                if state["phase"] != "prepared":
                    raise ValueError("Prepared lease has expired")
                self.assertEqual(cloud["rules"], firewall())
                state.update(phase="active", deadline_epoch=clock.now() + 300)
                cloud["rules"] = contract.discovery(state["final"], client)
            elif action == "tick":
                self.assertEqual(request["generation"], state["generation"])
                state["conservative"] = contract.admit_sources(state["conservative"], request["candidates"])
                state["final"] = contract.prune_sources(state["conservative"], request["prune"])
                state["generation"] += 1
                state["scan"] = {"candidates": []}
                state["summary"] = {"accepted_authentications": 1, "accepted_locations": 3}
            elif action == "status" and late_candidate and clock.now() >= 1800000285:
                if "4.4.4.4/32" not in contract.ingest_sources(state["final"]):
                    state["scan"] = {"candidates": [{**candidate, "cidr": "4.4.4.4/32"}]}
            elif action == "observe":
                clock.value = state["deadline_epoch"] + 1
                state["phase"] = "closed"
                cloud["rules"] = deepcopy(state["final"])
                if pending_at_expiry:
                    state["scan"] = {"candidates": [{**candidate, "cidr": "4.4.4.4/32"}]}
            return deepcopy(state)

        def open_bootstrap(*_):
            cloud["rules"] = contract.controller_ssh(firewall(), client)

        def restore_bootstrap():
            self.assertEqual(calls[-1][1], "status")
            cloud["rules"] = firewall()

        def retire_bootstrap(*_):
            if expire_handoff:
                clock.sleep(200)
                state["phase"] = "closed"

        def start_channel(_config, _work, action):
            if action == "begin":
                self.assertEqual(cloud["rules"], contract.controller_ssh(firewall(), client))
            channel = Mock()
            channel.action = action
            channel.poll.return_value = 0
            return channel

        response = Mock()
        response.__enter__ = Mock(return_value=Mock(read=lambda *_: client.encode()))
        response.__exit__ = Mock(return_value=False)
        console = io.StringIO()
        with TemporaryDirectory() as directory:
            root = Path(directory)
            with ExitStack() as stack:
                for context in (
                    patch.object(controller, "ROOT", root),
                    patch.object(controller, "os", SimpleNamespace(name="nt", replace=controller.os.replace)),
                    patch.object(controller, "identity", return_value=target()),
                    patch.object(controller, "ports", side_effect=lambda _: deepcopy(cloud["rules"])),
                    patch("urllib.request.urlopen", return_value=response),
                    patch.object(controller, "credentials", return_value={}),
                    patch.object(controller, "signed", return_value={}),
                    patch.object(controller, "ssh_args", return_value=[]),
                    patch.object(controller.ssh_guard, "configure"),
                    patch.object(controller.ssh_guard, "capture"),
                    patch.object(controller.ssh_guard, "open_window", side_effect=open_bootstrap),
                    patch.object(controller.ssh_guard, "restore", side_effect=restore_bootstrap),
                    patch.object(controller, "wait_bootstrap"),
                    patch.object(controller.subprocess, "Popen"),
                    patch.object(controller.subprocess, "CREATE_NEW_PROCESS_GROUP", 512, create=True),
                    patch.object(controller.subprocess, "DETACHED_PROCESS", 8, create=True),
                    patch.object(controller, "aws", side_effect=AssertionError("Controller must not reopen SSH")),
                    patch.object(controller, "start_channel", side_effect=start_channel),
                    patch.object(controller, "finish_channel",
                                 side_effect=lambda channel, request, **kw: remote(None, None, channel.action, request)),
                    patch.object(controller, "install", return_value={}),
                    patch.object(controller, "remote", side_effect=remote),
                    patch.object(controller.time, "time", clock.now),
                    patch.object(controller.time, "monotonic", clock.now),
                    patch.object(controller.time, "sleep", clock.sleep),
                    redirect_stdout(console),
                ):
                    stack.enter_context(context)
                retire = stack.enter_context(patch.object(controller.ssh_guard, "retire_watchdog",
                                                         side_effect=retire_bootstrap))
                if expire_handoff:
                    with self.assertRaisesRegex(ValueError, "lease has expired"):
                        controller.run(config(), arguments())
                    self.assertEqual(cloud["rules"], firewall())
                    return
                controller.run(config(), arguments())
            self.assertEqual(retire.call_count, int(bootstrap_owned))
            records = list(root.glob("*/run.json"))
            self.assertEqual(len(records), 1)
            record = json.loads(records[0].read_text())
            receipt = json.loads(records[0].with_name("final-status.json").read_text())
        self.assertTrue(record["cloud_firewall_closed"])
        self.assertEqual(record["final"][2]["cidrs"],
                         (["4.4.4.4/32"] if late_candidate else []) + ["8.8.8.8/32", "9.9.9.9/32"])
        self.assertEqual(record["final"][:2], firewall()[:2])
        self.assertEqual(receipt["summary"]["accepted_locations"], 3)
        self.assertGreaterEqual(sum(action == "tick" for _, action in calls), 10)
        self.assertEqual([action for _, action in calls if action != "status"][:2], ["begin", "tick"])
        self.assertEqual(calls[-1][1], "observe")
        if pending_at_expiry:
            final_event = json.loads(console.getvalue().splitlines()[-1])
            self.assertEqual(final_event["event"], "finished_with_pending_candidates")
            self.assertEqual(final_event["pending_candidates"][0]["cidr"], "4.4.4.4/32")
            self.assertNotIn("4.4.4.4/32", record["final"][2]["cidrs"])

    def test_recovery_refuses_unrelated_firewall_drift(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / ("a" * 32) / "run.json"
            path.parent.mkdir()
            path.write_text(json.dumps({"target": target(), "baseline": firewall(), "final": firewall(),
                                        "controller": "192.0.2.2"}))
            drift = firewall()
            drift[0]["cidrs"].append("192.0.2.3/32")
            with patch.object(controller, "ROOT", root), \
                    patch.object(controller, "identity", return_value=target()), \
                    patch.object(controller, "ports", return_value=drift), \
                    patch.object(controller, "put") as put:
                with self.assertRaisesRegex(ValueError, "drift"):
                    controller.recover(config(), "a" * 32)
            put.assert_not_called()

    def test_lost_pruning_receipt_recovery_does_not_speculatively_remove_old_ip(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / ("a" * 32) / "run.json"
            path.parent.mkdir()
            pending = contract.prune_sources(firewall(), ["1.1.1.1/32"])
            path.write_text(json.dumps({"target": target(), "baseline": firewall(), "final": firewall(),
                                        "pending_final": pending, "controller": "192.0.2.2"}))
            with patch.object(controller, "ROOT", root), \
                    patch.object(controller, "identity", return_value=target()), \
                    patch.object(controller, "ports", return_value=contract.discovery(firewall(), "192.0.2.2")), \
                    patch.object(controller, "put", return_value={}) as put, redirect_stdout(io.StringIO()):
                controller.recover(config(), "a" * 32)
            self.assertEqual(put.call_args.args[1], firewall())


if __name__ == "__main__":
    unittest.main()
