"""Offline VM/controller lifecycle checks with synthetic clocks and AWS state."""
from contextlib import nullcontext
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from deploy.aws.source_rotation import contract, controller, remote, signing
from tests.test_source_rotation_contract import firewall, target


class Clock:
    def __init__(self):
        self.value = 1800000000.0

    def now(self):
        return self.value

    def sleep(self, seconds):
        self.value += seconds


def state(clock):
    return {
        "run_id": "a" * 32, "target": target(), "baseline": firewall(), "final": firewall(),
        "phase": "active", "generation": 0, "boot": "synthetic-boot", "scope": None,
        "seconds": 300, "deadline": clock.now() + 300, "deadline_epoch": clock.now() + 300,
        "lease_until": clock.now() + 120, "lease_until_epoch": clock.now() + 120,
        "controller": "192.0.2.2", "admissions": [], "stale_days": 5, "pruned": [],
        "bundle": {"read": {}, "restore": {}, "issued_at": clock.now()},
    }


class EnvelopeTests(unittest.TestCase):
    def test_fresh_bundle_allows_only_existing_five_second_clock_skew(self):
        clock = Clock()
        value = state(clock)
        for offset, accepted in ((-5, True), (-0.5, True), (0, True),
                                 (29, True), (-5.01, False), (30, False)):
            envelope = signing.bundle(
                {"AccessKeyId": "SYNTHETIC", "SecretAccessKey": "synthetic-only"},
                target(), firewall(), now=datetime.fromtimestamp(clock.now(), timezone.utc))
            with self.subTest(offset=offset), \
                    patch.object(remote.time, "time", return_value=clock.now() + offset):
                if accepted:
                    remote.validate_bundle(value, envelope, firewall())
                else:
                    with self.assertRaisesRegex(ValueError, "Fresh signed requests"):
                        remote.validate_bundle(value, envelope, firewall())

    def test_only_exact_bound_payload_endpoint_headers_and_time_are_admitted(self):
        clock = Clock()
        body = {"instanceName": target()["instance"], "portInfos": firewall()}
        envelope = signing.sign(
            {"AccessKeyId": "SYNTHETIC", "SecretAccessKey": "synthetic-only"}, "ap-south-1",
            "PutInstancePublicPorts", body,
            now=datetime.fromtimestamp(clock.now(), timezone.utc),
        )
        with patch.object(remote.time, "time", clock.now):
            self.assertEqual(json.loads(remote.validate_envelope(envelope, target(), "PutInstancePublicPorts", body)), body)
            variants = []
            for key, value in (("url", "https://example.com/"), ("body", "e30=")):
                bad = deepcopy(envelope)
                bad[key] = value
                variants.append(bad)
            for key, value in (("host", "example.com"), ("x-amz-target", "Lightsail_20161128.DeleteInstance"),
                               ("unexpected", "header"), ("authorization", "unsigned"),
                               ("x-amz-security-token", "value\ninjected")):
                bad = deepcopy(envelope)
                bad["headers"][key] = value
                variants.append(bad)
            for bad in variants:
                with self.subTest(keys=list(bad)), self.assertRaises(ValueError):
                    remote.validate_envelope(bad, target(), "PutInstancePublicPorts", body)
            clock.sleep(241)
            with self.assertRaisesRegex(ValueError, "lifetime"):
                remote.validate_envelope(envelope, target(), "PutInstancePublicPorts", body)

    def test_lease_timestamp_cannot_extend_an_older_signature(self):
        clock = Clock()
        value = state(clock)
        envelope = signing.bundle({"AccessKeyId": "SYNTHETIC", "SecretAccessKey": "synthetic-only"},
                                  target(), firewall(),
                                  now=datetime.fromtimestamp(clock.now(), timezone.utc))
        clock.sleep(60)
        envelope["issued_at"] = clock.now()
        with patch.object(remote.time, "time", clock.now), self.assertRaisesRegex(ValueError, "timestamp"):
            remote.validate_bundle(value, envelope, firewall())


class GuardianTests(unittest.TestCase):
    def save(self, path, value):
        path.write_text(json.dumps(value), encoding="utf-8")

    def lifecycle(self, renew):
        clock = Clock()
        initial = state(clock)
        m = Mock()
        m.scan.return_value = {"candidates": []}
        m.stale_sources.return_value = {"prunable": [], "retained_unknown_age": []}
        m.summary.return_value = {"accepted_locations": 0, "traffic": "unverified"}
        cloud = {"ports": contract.discovery(initial["final"], initial["controller"])}
        restores = []
        with TemporaryDirectory() as directory:
            work = Path(directory)
            self.save(work / "private-state.json", initial)

            def put(s, envelope, rules):
                restores.append((clock.now(), deepcopy(rules)))
                cloud["ports"] = deepcopy(rules)
                return ["synthetic-restore"]

            def sleep(seconds):
                clock.sleep(seconds)
                active = json.loads((work / "private-state.json").read_text())
                if (renew and active["phase"] == "active" and clock.now() < active["deadline"]
                        and int(clock.now() - 1800000000) % 20 == 0):
                    remote.change(work, active, "tick", {
                        "generation": active["generation"], "candidates": [], "prune": [],
                        "bundle": {"read": {}, "restore": {}, "issued_at": clock.now()},
                    })

            with patch.object(remote, "save", side_effect=self.save), \
                    patch.object(remote, "locked", return_value=nullcontext()), \
                    patch.object(remote, "boot_id", return_value="synthetic-boot"), \
                    patch.object(remote.time, "time", clock.now), \
                    patch.object(remote.time, "monotonic", clock.now), \
                    patch.object(remote.time, "sleep", sleep), \
                    patch.object(remote, "monitor", return_value=m), \
                    patch.object(remote, "get_ports", side_effect=lambda *_: deepcopy(cloud["ports"])), \
                    patch.object(remote, "put_ports", side_effect=put), \
                    patch.object(remote, "validate_bundle"), \
                    patch.object(remote, "peers", return_value=set()), \
                    patch.object(remote, "drop_peers", return_value=0), \
                    patch.object(remote.subprocess, "run"):
                remote.watch(work)
            result = json.loads((work / "private-state.json").read_text())
        return restores, m, result, cloud

    def test_five_minute_window_monitors_in_parallel_and_renewals_cannot_extend_deadline(self):
        restores, monitor, result, cloud = self.lifecycle(renew=True)
        self.assertEqual(restores, [(1800000300.0, firewall())])
        self.assertGreaterEqual(monitor.scan.call_count, 300)
        self.assertEqual(result["phase"], "closed")
        self.assertNotIn("bundle", result)
        self.assertEqual(cloud["ports"], firewall())
        self.assertEqual(result["summary"]["traffic"], "unverified")

    def test_controller_disappearing_closes_early_at_lease_not_at_five_minutes(self):
        restores, monitor, result, _ = self.lifecycle(renew=False)
        self.assertEqual(restores, [(1800000120.0, firewall())])
        self.assertGreaterEqual(monitor.scan.call_count, 120)
        self.assertEqual(result["phase"], "closed")

    def test_expiry_and_stale_generation_reject_admission(self):
        clock = Clock()
        value = state(clock)
        with patch.object(remote, "boot_id", return_value="synthetic-boot"), \
                patch.object(remote.time, "monotonic", clock.now):
            with self.assertRaisesRegex(ValueError, "generation"):
                remote.require_active(value, {"generation": 1})
            clock.sleep(120)
            with self.assertRaisesRegex(ValueError, "ended"):
                remote.require_active(value, {"generation": 0})
        with patch.object(remote, "boot_id", return_value="different-boot"):
            self.assertTrue(remote.expired(value))

    def test_admission_cannot_use_only_controller_claims(self):
        clock = Clock()
        value = state(clock)
        m = Mock()
        m.stale_sources.return_value = {"prunable": []}
        m.scan.return_value = {"candidates": []}
        with patch.object(remote, "boot_id", return_value="synthetic-boot"), \
                patch.object(remote.time, "monotonic", clock.now), \
                patch.object(remote, "monitor", return_value=m), \
                patch.object(remote, "validate_bundle"), \
                patch.object(remote, "get_ports", return_value=contract.discovery(firewall(), value["controller"])):
            with self.assertRaisesRegex(ValueError, "authentication evidence"):
                remote.change(Path("."), value, "tick", {
                    "generation": 0, "candidates": [{"terminal_id": "000000000001", "cidr": "9.9.9.9/32"}],
                    "bundle": {},
                })
        m.admit.assert_not_called()

    def test_stale_pruning_reverified_on_vm_before_committing_final_target(self):
        clock = Clock()
        value = state(clock)
        m = Mock()
        m.stale_sources.return_value = {"prunable": []}
        with patch.object(remote, "boot_id", return_value="synthetic-boot"), \
                patch.object(remote.time, "monotonic", clock.now), \
                patch.object(remote, "monitor", return_value=m):
            with self.assertRaisesRegex(ValueError, "stale evidence"):
                remote.change(Path("."), value, "tick", {
                    "generation": 0, "candidates": [], "prune": ["8.8.8.8/32"], "bundle": {},
                })
        self.assertEqual(value["final"], firewall())

    def test_final_target_is_durable_before_registry_admission(self):
        clock = Clock()
        value = state(clock)
        candidate = {"terminal_id": "000000000001", "cidr": "9.9.9.9/32"}
        m = Mock()
        m.stale_sources.return_value = {"prunable": []}
        m.scan.return_value = {"candidates": [candidate]}
        m.admit.return_value = {"admitted": [candidate]}
        m.summary.return_value = {"accepted": 0}
        with TemporaryDirectory() as directory:
            work = Path(directory)
            def admit(candidates):
                durable = json.loads((work / "private-state.json").read_text())
                self.assertIn(candidate["cidr"], contract.ingest_sources(durable["final"]))
                self.assertEqual(durable["bundle"]["restore"], {"signed": "new-target"})
                return {"admitted": candidates}
            m.admit.side_effect = admit
            with patch.object(remote, "boot_id", return_value="synthetic-boot"), \
                    patch.object(remote.time, "monotonic", clock.now), \
                    patch.object(remote.time, "time", clock.now), \
                    patch.object(remote, "monitor", return_value=m), \
                    patch.object(remote, "save", side_effect=self.save), \
                    patch.object(remote, "validate_bundle"), \
                    patch.object(remote, "get_ports", return_value=contract.discovery(firewall(), value["controller"])):
                remote.change(work, value, "tick", {
                    "generation": 0, "candidates": [candidate], "prune": [],
                    "bundle": {"read": {}, "restore": {"signed": "new-target"}},
                })
            m.admit.assert_called_once_with([candidate])

    def test_aws_failure_is_not_reported_as_closed(self):
        clock = Clock()
        value = state(clock)
        with TemporaryDirectory() as directory:
            work = Path(directory)
            with patch.object(remote, "save", side_effect=self.save), \
                    patch.object(remote, "put_ports", side_effect=RuntimeError("synthetic AWS failure")):
                with self.assertRaises(RuntimeError):
                    remote.close(work, value)
            self.assertEqual(json.loads((work / "status.json").read_text())["phase"], "closing")
            self.assertIn("bundle", json.loads((work / "private-state.json").read_text()))

    def test_whitelist_closure_disconnects_only_nonwhitelisted_ingest_peers(self):
        clock = Clock()
        value = state(clock)
        value["summary"] = {}
        with TemporaryDirectory() as directory:
            with patch.object(remote, "save", side_effect=self.save), \
                    patch.object(remote, "put_ports", return_value=["restore"]), \
                    patch.object(remote, "get_ports", return_value=firewall()), \
                    patch.object(remote, "peers", side_effect=lambda port: {"8.8.8.8", "9.9.9.9"} if port == 6807 else set()), \
                    patch.object(remote, "drop_peers", return_value=1) as drop, \
                    patch.object(remote, "monitor", return_value=Mock(summary=lambda: {}, scan=lambda: {"candidates": []})), \
                    patch.object(remote.time, "sleep"), patch.object(remote.subprocess, "run"):
                remote.close(Path(directory), value)
        self.assertEqual(drop.call_args_list[0].args, (6807, {"9.9.9.9"}))

    def test_failed_ssh_cleanup_retains_retry_state_and_never_claims_closed(self):
        value = state(Clock())
        with TemporaryDirectory() as directory:
            work = Path(directory)
            with patch.object(remote, "save", side_effect=self.save), \
                    patch.object(remote, "put_ports", return_value=["restore"]) as put, \
                    patch.object(remote, "get_ports", return_value=firewall()), \
                    patch.object(remote, "peers", return_value=set()), \
                    patch.object(remote, "drop_peers", side_effect=[0, RuntimeError("socket failure"), 0, 0]), \
                    patch.object(remote, "monitor", return_value=Mock(summary=lambda: {}, scan=lambda: {"candidates": []})), \
                    patch.object(remote.time, "sleep"), patch.object(remote.subprocess, "run"):
                with self.assertRaisesRegex(RuntimeError, "socket failure"):
                    remote.close(work, value)
                pending = json.loads((work / "private-state.json").read_text())
                self.assertEqual(pending["phase"], "firewall_closed")
                self.assertIn("bundle", pending)
                self.assertNotIn("closed_epoch", pending)
                # Retrying host cleanup does not depend on an AWS signature that may have expired.
                remote.close(work, pending)
                put.assert_called_once()
            completed = json.loads((work / "private-state.json").read_text())
            self.assertEqual(completed["phase"], "closed")
            self.assertNotIn("bundle", completed)

    def test_evidence_failure_does_not_prevent_host_cleanup_or_claim_verified_evidence(self):
        for operation in ("scan", "summary"):
            with self.subTest(operation=operation), TemporaryDirectory() as directory:
                value = state(Clock())
                value.update(scan={"candidates": []}, summary={"old_rows_preserved": True})
                monitor = Mock()
                monitor.scan.return_value = {"candidates": []}
                monitor.summary.return_value = {"old_rows_preserved": True}
                getattr(monitor, operation).side_effect = RuntimeError("private diagnostic")
                with patch.object(remote, "save", side_effect=self.save), \
                        patch.object(remote, "put_ports", return_value=["restore"]), \
                        patch.object(remote, "get_ports", return_value=firewall()), \
                        patch.object(remote, "peers", return_value=set()), \
                        patch.object(remote, "drop_peers", return_value=0) as drop, \
                        patch.object(remote, "monitor", return_value=monitor), \
                        patch.object(remote.time, "sleep"), \
                        patch.object(remote.subprocess, "run") as systemctl:
                    remote.close(Path(directory), value)
                completed = json.loads((Path(directory) / "status.json").read_text())
                self.assertEqual(completed["phase"], "closed")
                self.assertNotIn(operation, completed)
                self.assertEqual(completed["evidence_errors"],
                                 {operation: "RuntimeError: final evidence unverified"})
                self.assertNotIn("private diagnostic", json.dumps(completed))
                self.assertEqual(drop.call_args_list[-1].args[0], 22)
                systemctl.assert_called_once()
                self.assertNotIn("bundle", value)
                monitor.scan.assert_called_once()
                monitor.summary.assert_called_once()

    def test_pruned_source_reviving_before_or_during_closure_is_retained(self):
        for revived_during_put in (False, True):
            with self.subTest(revived_during_put=revived_during_put), TemporaryDirectory() as directory:
                value = state(Clock())
                value.update(conservative=firewall(), pruned=["1.1.1.1/32"],
                             final=contract.prune_sources(firewall(), ["1.1.1.1/32"]))
                value["bundle"] = {"read": {}, "restore": {"signed": "pruned"},
                                   "retain": {"signed": "conservative"}}
                m = Mock(summary=lambda: {}, scan=lambda: {"candidates": []})
                m.stale_sources.side_effect = (
                    [{"prunable": ["1.1.1.1/32"]}, {"prunable": []}]
                    if revived_during_put else [{"prunable": []}])
                restored = []
                def put(_state, envelope, rules):
                    restored.append((deepcopy(envelope), deepcopy(rules)))
                    return ["restore"]
                with patch.object(remote, "save", side_effect=self.save), \
                        patch.object(remote, "monitor", return_value=m), \
                        patch.object(remote, "peers", return_value=set()), \
                        patch.object(remote, "drop_peers", return_value=0), \
                        patch.object(remote, "put_ports", side_effect=put), \
                        patch.object(remote, "get_ports", side_effect=lambda *_: restored[-1][1]), \
                        patch.object(remote.time, "sleep"), patch.object(remote.subprocess, "run"):
                    remote.close(Path(directory), value)
                self.assertEqual(value["final"], firewall())
                self.assertTrue(value["pruning_deferred"])
                self.assertEqual(restored[-1], ({"signed": "conservative"}, firewall()))
                self.assertEqual(len(restored), 2 if revived_during_put else 1)
                self.assertTrue(all(call.args[0] == contract.ingest_sources(firewall())
                                    for call in m.stale_sources.call_args_list))

    def test_future_ticks_can_retain_previously_pruned_source_without_new_authentication(self):
        value = state(Clock())
        value.update(conservative=firewall(), final=contract.prune_sources(firewall(), ["1.1.1.1/32"]),
                     pruned=["1.1.1.1/32"])
        m = Mock()
        m.stale_sources.return_value = {"prunable": []}
        m.scan.return_value = {"candidates": []}
        m.summary.return_value = {}
        with TemporaryDirectory() as directory, \
                patch.object(remote, "save", side_effect=self.save), \
                patch.object(remote, "expired", return_value=False), \
                patch.object(remote, "monitor", return_value=m), \
                patch.object(remote, "validate_bundle"), \
                patch.object(remote, "get_ports",
                             return_value=contract.discovery(firewall(), value["controller"])):
            remote.change(Path(directory), value, "tick", {
                "generation": 0, "candidates": [], "prune": [], "bundle": {}})
        self.assertEqual(value["final"], firewall())
        self.assertEqual(value["pruned"], [])
        m.admit.assert_not_called()


class RequestInputTests(unittest.TestCase):
    def test_request_timeout_and_size_are_bounded(self):
        with patch.object(remote.sys, "stdin", Mock(fileno=lambda: 3)), \
                patch.object(remote.select, "select", return_value=([], [], [])), \
                self.assertRaisesRegex(ValueError, "timed out"):
            remote.read_request(10)
        with patch.object(remote.sys, "stdin", Mock(fileno=lambda: 3)), \
                patch.object(remote.select, "select", return_value=([3], [], [])), \
                patch.object(remote.os, "read", side_effect=[b'{"ok":true}', b""]):
            self.assertEqual(remote.read_request(10), {"ok": True})
        with patch.object(remote.sys, "stdin", Mock(fileno=lambda: 3)), \
                patch.object(remote.select, "select", return_value=([3], [], [])), \
                patch.object(remote, "MAX_RESPONSE", 4), \
                patch.object(remote.os, "read", return_value=b"12345"), \
                self.assertRaisesRegex(ValueError, "exceeds bound"):
            remote.read_request(10)

    def test_stalled_input_never_acquires_guardian_cleanup_lock(self):
        with TemporaryDirectory() as directory:
            base = Path(directory)
            with patch.object(remote, "BASE", base), \
                    patch.object(remote.os, "geteuid", return_value=0, create=True), \
                    patch.object(remote.os, "umask"), \
                    patch.object(remote, "read_request", side_effect=ValueError("Request input timed out")), \
                    patch.object(remote, "locked") as lock:
                with self.assertRaisesRegex(ValueError, "timed out"):
                    remote.main(["--work", str(base / ("source-rotation-" + "a" * 32)), "tick"])
            lock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
