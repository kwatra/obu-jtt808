"""Unknown identities are temporary test participants, never approved buses."""
import asyncio
from contextlib import ExitStack, redirect_stdout
from dataclasses import replace
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from deploy.aws.source_rotation import controller, registry, remote
from jtt808_server.config import DeviceRegistry
from jtt808_server.protocol import build_frame, parse_frame
from jtt808_server.service import JT808Service, ConnectionSession
from tests.fixtures import CAPTURED_LOCATION
from tests.test_source_rotation_contract import firewall, target
from tests import test_source_rotation_registry as fixtures
from tests.test_source_rotation_registry import TERMINAL, SECOND, SECRET, PEER
from tests.test_source_rotation_remote import Clock, state
from tests.test_source_rotation_controller import arguments, config


UNKNOWN = "000000000000"
VERSIONED_UNKNOWN = "00000000000000000099"


class UnknownRegistryTests(unittest.TestCase):
    write_registry = fixtures.RegistryMonitorTests.write_registry
    new_monitor = fixtures.RegistryMonitorTests.new_monitor
    add_auth = fixtures.RegistryMonitorTests.add_auth
    add_frame = fixtures.RegistryMonitorTests.add_frame
    candidates = fixtures.RegistryMonitorTests.candidates

    def setUp(self):
        fixtures.RegistryMonitorTests.setUp(self)
        actual_metadata = registry._metadata

        def metadata(path):
            value = actual_metadata(path)
            if path.name.endswith(".test-secret"):
                value.update(uid=0, gid=self.helper.runtime["gid"], mode=0o640)
            return value

        metadata_patch = patch.object(registry, "_metadata", side_effect=metadata)
        metadata_patch.start()
        self.addCleanup(metadata_patch.stop)
        original_snapshot = self.helper.protected_snapshot

        def snapshot():
            return {**original_snapshot(), **{
                str(path): {"sha256": self.helper.digest(path), **metadata(path)}
                for path in self.root.glob("*.test-secret")}}

        self.helper.protected_snapshot = snapshot
        self.monitor = self.new_monitor(allow_unknown_terminals=True)
        self.monitor.start()

    def registration(self, terminal=UNKNOWN, peer=PEER, *, body=None, **kwargs):
        versioned = len(terminal) == 20
        body = body if body is not None else bytes(76 if versioned else 37)
        return self.add_frame(build_frame(0x0100, terminal, 7, body,
                                          protocol_version=1 if versioned else None, **kwargs),
                              peer=peer)

    def registration_candidates(self, terminal=UNKNOWN, peer=PEER):
        self.registration(terminal, peer)
        self.registration(terminal, peer)
        return self.monitor.scan()["test_candidates"]

    def enroll(self, terminal=UNKNOWN, peer=PEER):
        return self.monitor.admit_tests(self.registration_candidates(terminal, peer))

    def test_two_matching_registrations_enroll_zero_and_versioned_ids_only_temporarily(self):
        for terminal in (UNKNOWN, VERSIONED_UNKNOWN):
            self.enroll(terminal)
        value = json.loads(self.path.read_text())
        for terminal in (UNKNOWN, VERSIONED_UNKNOWN):
            record = value["devices"][terminal]
            token = Path(record["auth_code_file"]).read_bytes()
            self.assertEqual(len(token), 32)
            self.assertNotEqual(token, SECRET.encode())
            self.assertEqual(record["source_cidrs"], [PEER + "/32"])
            self.assertNotIn(token.decode(), self.monitor.state_path.read_text())
        self.assertEqual({k: v for k, v in value["devices"].items()
                          if k in self.data["devices"]}, self.data["devices"])
        self.assertTrue(self.monitor.summary()["protected_preserved"])
        result = self.new_monitor(allow_unknown_terminals=True).revoke_tests()
        self.assertTrue(result["revoked"])
        self.assertEqual(json.loads(self.path.read_text()), self.data)
        self.assertEqual(list(self.root.glob("*.test-secret")), [])
        self.assertTrue(self.monitor.summary()["test_access_revoked"])

    def test_default_mode_cannot_resume_or_enroll_test_policy(self):
        with self.assertRaisesRegex(registry.RegistryError, "test_policy_changed"):
            self.new_monitor().scan()
        with self.assertRaisesRegex(registry.RegistryError, "not_authorized"):
            self.new_monitor().admit_tests([])

    def test_disabled_known_identity_and_authentication_only_are_not_enrolled(self):
        for _ in range(2):
            self.registration(SECOND)
            self.add_auth(terminal="000000000099")
        result = self.monitor.scan()
        self.assertEqual(result["test_candidates"], [])
        self.assertEqual(result["candidates"], [])
        self.assertEqual(json.loads(self.path.read_text()), self.data)

    def test_inconsistent_registration_bodies_reset_evidence(self):
        self.registration(body=bytes(37))
        self.registration(body=bytes(37) + b"changed")
        self.assertEqual(self.monitor.scan()["test_candidates"], [])
        self.registration(body=bytes(37) + b"changed")
        self.assertEqual(len(self.monitor.scan()["test_candidates"]), 1)

    def test_malformed_encrypted_and_subpackaged_registrations_do_not_qualify(self):
        for _ in range(2):
            self.registration(body=b"short")
            self.registration(encryption=1)
            self.registration(package_total=2, package_number=1)
        result = self.monitor.scan()
        self.assertEqual(result["test_candidates"], [])
        self.assertEqual(result["rejected"]["malformed_registration"], 2)
        self.assertEqual(result["rejected"]["encryption_unsupported"], 2)
        self.assertEqual(result["rejected"]["subpackaging_unsupported"], 2)

    def test_tampered_evidence_cannot_enroll_and_silently_replace_known_records(self):
        candidates = self.registration_candidates()
        self.store.connection.execute("UPDATE raw_frames SET terminal_id=?", (TERMINAL,))
        self.store.connection.commit()
        with self.assertRaises(registry.RegistryError):
            self.monitor.admit_tests(candidates)
        self.assertEqual(json.loads(self.path.read_text()), self.data)
        self.assertEqual(list(self.root.glob("*.test-secret")), [])

    def test_multiple_sources_share_only_the_new_test_identity_and_cleanup_is_idempotent(self):
        self.enroll()
        self.enroll(peer="1.1.1.1")
        sources = json.loads(self.path.read_text())["devices"][UNKNOWN]["source_cidrs"]
        self.assertEqual(sources, ["1.1.1.1/32", PEER + "/32"])
        self.assertEqual(len(list(self.root.glob("*.test-secret"))), 1)
        self.monitor.revoke_tests()
        self.monitor.revoke_tests()
        with self.assertRaisesRegex(registry.RegistryError, "test_window_closed"):
            self.monitor.admit_tests([])

    def test_five_source_churn_bound_remains_in_force(self):
        for number in range(1, 7):
            self.registration(peer=f"8.8.8.{number}")
            self.registration(peer=f"8.8.8.{number}")
        result = self.monitor.scan()
        self.assertEqual(len(result["test_candidates"]), 5)
        self.assertTrue(result["new_source_churn"])

    def test_cleanup_after_scan_expiry_preserves_known_source_admission(self):
        self.monitor.admit(self.candidates())
        self.enroll()
        active = json.loads(self.monitor.state_path.read_text())
        active["expires_at"] = 1
        active["deadline_monotonic"] = 1
        self.monitor._save(active)
        self.assertTrue(self.monitor.revoke_tests()["revoked"])
        result = json.loads(self.path.read_text())
        self.assertNotIn(UNKNOWN, result["devices"])
        self.assertIn(PEER + "/32", result["devices"][TERMINAL]["source_cidrs"])
        self.assertEqual(result["devices"][SECOND], self.data["devices"][SECOND])

    def test_failed_test_reload_rolls_back_then_removes_orphan_secret(self):
        candidates = self.registration_candidates()
        self.helper.reload_failures = 1
        with self.assertRaisesRegex(registry.RegistryError, "rolled_back"):
            self.monitor.admit_tests(candidates)
        self.assertEqual(json.loads(self.path.read_text()), self.data)
        self.assertTrue(self.monitor.revoke_tests()["revoked"])
        self.assertEqual(list(self.root.glob("*.test-secret")), [])

    def test_failed_revocation_reload_remains_retryable(self):
        self.enroll()
        self.helper.reload_failures = 1
        with self.assertRaisesRegex(registry.RegistryError, "rolled_back"):
            self.monitor.revoke_tests()
        self.assertIn(UNKNOWN, json.loads(self.path.read_text())["devices"])
        self.assertTrue(self.new_monitor(allow_unknown_terminals=True).revoke_tests()["revoked"])
        self.assertEqual(json.loads(self.path.read_text()), self.data)

    def test_tampered_registry_is_not_overwritten_during_revocation(self):
        self.enroll()
        value = json.loads(self.path.read_text())
        value["devices"][UNKNOWN]["description"] = "operator changed"
        self.path.write_text(json.dumps(value))
        with self.assertRaisesRegex(registry.RegistryError, "compare_and_swap"):
            self.monitor.revoke_tests()
        self.assertEqual(json.loads(self.path.read_text()), value)

    def test_real_service_authenticates_test_registration_and_revokes_existing_session(self):
        config = replace(self.monitor.config, device_registry_path=str(self.path),
                         database_path=str(self.database))
        service = JT808Service(config, registry=self.monitor._registry_at(self.path))
        service.store = self.store
        session = ConnectionSession()

        def reload():
            service.reload()
            self.helper.reload_count += 1
            return self.helper.reload_count

        async def exchange(message_id, serial, body=b""):
            result = await service._process_frame(
                build_frame(message_id, UNKNOWN, serial, body), session, "plain", PEER, 1234)
            return parse_frame(result.response)

        async def exercise():
            for serial in (1, 2):
                result = await exchange(0x0100, serial, bytes(37))
                self.assertNotEqual(result.body[2], 0)
            candidates = self.monitor.scan()
            self.assertEqual(candidates["candidates"], [])
            self.monitor.admit_tests(candidates["test_candidates"])
            result = await exchange(0x0100, 3, bytes(37))
            self.assertEqual(result.body[2], 0)
            token = result.body[3:]
            self.assertEqual(len(token), 32)
            result = await exchange(0x0102, 4, token)
            self.assertEqual(result.body[4], 0)
            location = parse_frame(CAPTURED_LOCATION).body
            result = await exchange(0x0200, 5, location)
            self.assertEqual(result.body[4], 0)
            self.monitor.revoke_tests()
            result = await exchange(0x0200, 6, location)
            self.assertNotEqual(result.body[4], 0)
            summary = self.monitor.summary()
            self.assertEqual(summary["sources"], [])
            self.assertEqual(summary["test_sources"][0]["accepted_locations"], 1)
            self.assertEqual(summary["test_sources"][0]["accepted_authentications"], 1)
            self.assertFalse(summary["test_sources"][0]["identity_verified"])
            self.assertTrue(summary["test_access_revoked"])
            self.assertTrue(summary["old_rows_preserved"])

        with patch.dict(os.environ, {"SYNTHETIC_AUTH": SECRET}), \
                patch.object(self.monitor, "_reload", side_effect=reload):
            asyncio.run(exercise())


class UnknownGuardianTests(unittest.TestCase):
    def test_controller_wires_opt_in_and_test_candidates_without_retaining_their_ip(self):
        clock = Clock()
        candidate = {"terminal_id": UNKNOWN, "cidr": "9.9.9.9/32"}
        active = {"phase": "active", "deadline_epoch": clock.now() + 300, "generation": 0,
                  "final": firewall(), "scan": {"candidates": [], "test_candidates": [candidate]},
                  "stale": {"prunable": []}}
        receipt = {"phase": "closed", "final": firewall(), "test_cleanup": {"revoked": True},
                   "summary": {"test_sources": [], "test_access_revoked": True},
                   "deadline_epoch": clock.now() + 300}
        response = Mock()
        response.__enter__ = Mock(return_value=Mock(read=lambda *_: b"192.0.2.1"))
        response.__exit__ = Mock(return_value=False)
        observer = Mock()
        observer.poll.return_value = 0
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
                patch.object(controller, "start_channel", return_value=observer),
                patch.object(controller, "finish_channel", return_value=receipt),
                patch.object(controller.time, "time", clock.now),
                patch.object(controller.time, "sleep", clock.sleep),
                redirect_stdout(io.StringIO()),
            ):
                stack.enter_context(context)
            install = stack.enter_context(patch.object(controller, "install", return_value={}))
            control = stack.enter_context(patch.object(controller, "remote", side_effect=[
                {"phase": "prepared", "heartbeat_epoch": clock.now()}, active, active,
                {**active, "generation": 1, "scan": {"candidates": [], "test_candidates": []}}, receipt,
            ]))
            controller.run(config(), arguments(allow_unknown_terminals=True))
            self.assertTrue(install.call_args.args[2]["allow_unknown_terminals"])
            tick = next(call.args[3] for call in control.call_args_list if call.args[2] == "tick")
            self.assertEqual(tick["candidates"], [])
            self.assertEqual(tick["test_candidates"], [candidate])
            record = json.loads(next(root.glob("*/run.json")).read_text())
            self.assertEqual(record["final"], firewall())
            self.assertTrue(record["last_observation"]["test_cleanup"]["revoked"])

    def test_unknown_candidate_never_enters_signed_final_firewall(self):
        value = state(Clock())
        value.update(allow_unknown_terminals=True, test_admissions=[])
        candidate = {"terminal_id": UNKNOWN, "cidr": "9.9.9.9/32"}
        monitor = Mock()
        monitor.stale_sources.return_value = {"prunable": []}
        monitor.scan.return_value = {"candidates": [], "test_candidates": [candidate]}
        monitor.admit_tests.return_value = {"test_admitted": [candidate]}
        with TemporaryDirectory() as directory, \
                patch.object(remote, "save", side_effect=lambda p, v: p.write_text(json.dumps(v))), \
                patch.object(remote, "expired", return_value=False), \
                patch.object(remote, "monitor", return_value=monitor), \
                patch.object(remote, "validate_bundle") as signed, \
                patch.object(remote, "get_ports", return_value=remote.discovery(firewall(), value["controller"])):
            remote.change(Path(directory), value, "tick", {
                "generation": 0, "candidates": [], "test_candidates": [candidate],
                "prune": [], "bundle": {},
            })
        self.assertEqual(value["final"], firewall())
        self.assertEqual(value["conservative"], firewall())
        self.assertEqual(signed.call_args.args[2], firewall())
        monitor.admit.assert_not_called()
        monitor.admit_tests.assert_called_once_with([candidate])

    def test_no_opt_in_refuses_test_candidates(self):
        with patch.object(remote, "expired", return_value=False), \
                self.assertRaisesRegex(ValueError, "not authorized"):
            remote.change(Path("."), state(Clock()), "tick", {
                "generation": 0, "test_candidates": [{"terminal_id": UNKNOWN, "cidr": PEER + "/32"}]})

    def test_revocation_failure_never_claims_closed_and_retries_without_reopening_cloud(self):
        value = state(Clock())
        value["allow_unknown_terminals"] = True
        monitor = Mock()
        monitor.revoke_tests.side_effect = [RuntimeError("revocation failed"), {"revoked": True}]
        monitor.scan.return_value = {"candidates": []}
        monitor.summary.return_value = {"test_access_revoked": True}
        with TemporaryDirectory() as directory, \
                patch.object(remote, "save", side_effect=lambda p, v: p.write_text(json.dumps(v))), \
                patch.object(remote, "monitor", return_value=monitor), \
                patch.object(remote, "put_ports", return_value=["restore"]) as put, \
                patch.object(remote, "get_ports", return_value=firewall()), \
                patch.object(remote, "peers", return_value=set()), \
                patch.object(remote, "drop_peers", return_value=0), \
                patch.object(remote.time, "sleep"), \
                patch.object(remote.subprocess, "run"):
            work = Path(directory)
            with self.assertRaisesRegex(RuntimeError, "revocation failed"):
                remote.close(work, value)
            self.assertNotEqual(json.loads((work / "status.json").read_text())["phase"], "closed")
            remote.close(work, value)
            self.assertEqual(value["phase"], "closed")
            self.assertTrue(value["test_cleanup"]["revoked"])
            put.assert_called_once()

    def test_cli_flag_is_explicit_and_defaults_off(self):
        with patch.object(controller.settings, "unoptimized"), \
                patch.object(controller, "load_config", return_value={}), \
                patch.object(controller, "run") as run:
            controller.main([])
            self.assertFalse(run.call_args.args[1].allow_unknown_terminals)
            controller.main(["--allow-unknown-terminals"])
            self.assertTrue(run.call_args.args[1].allow_unknown_terminals)


if __name__ == "__main__":
    unittest.main()
