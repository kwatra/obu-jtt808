"""Synthetic-only registry admission tests; no root, AWS, SSH or live payloads."""

from __future__ import annotations

import copy
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import unittest
from unittest.mock import patch
import uuid

from deploy.aws.dashboard import remote_release
from deploy.aws.source_rotation import registry as module
from jtt808_server.protocol import build_frame, parse_frame, parse_message_body
from jtt808_server.storage import SQLiteStore


TERMINAL = "000000000001"
SECOND = "000000000002"
VERSIONED = "00000000000000000003"
SECRET = "synthetic-private-token-A"
PEER = "8.8.8.8"
STALE_NOW = datetime(2026, 9, 14, 12, tzinfo=timezone.utc).timestamp()


class FakeHelper:
    """Use real online SQLite snapshots and prefix comparison; mock encryption."""

    save = staticmethod(remote_release.save)
    digest = staticmethod(remote_release.digest)
    verify_prefix = staticmethod(remote_release.verify_prefix)

    def __init__(self, registry, database, protected):
        self.registry = registry
        self.database = database
        self.protected = protected
        self.backups = 0
        self.backup_failure = False

    def protected_snapshot(self):
        return {
            str(path): {"sha256": self.digest(path), **module._metadata(path)}
            for path in (self.registry, self.protected)
        }

    def backup(self, work, before):
        self.backups += 1
        if self.backup_failure:
            raise RuntimeError(SECRET)
        if before["registry_records"] != len(json.loads(self.registry.read_bytes())["devices"]):
            raise AssertionError("wrong registry count")
        for filename in ("active-terminals.json", "approved-terminals.json", "protected-before.json"):
            if not (work / filename).is_file():
                raise AssertionError("backup prerequisite missing")
        snapshot = work / "application.sqlite3.enc"
        with closing(sqlite3.connect(self.database)) as source, closing(sqlite3.connect(snapshot)) as target:
            source.backup(target)
        (work / "protected.tar.enc").write_bytes(b"mock encrypted protected archive")
        (work / "backup.key").write_bytes(b"synthetic mock key")
        result = {
            "sqlite_integrity": "ok", "decrypt_byte_match": True,
            "config_decrypt_byte_match": True, "registry_archive_inspected": True,
            "root_only_key_and_directory_verified": True,
            "ciphertext_sha256": {
                "database": self.digest(snapshot),
                "protected": self.digest(work / "protected.tar.enc"),
            },
        }
        self.save(work / "backup-verification.json", result)
        return result

    @staticmethod
    def crypt(source, target, key, decrypt=False):
        if not decrypt:
            raise AssertionError("only mock decrypt expected")
        shutil.copyfile(source, target)


class SyntheticMonitor(module.RegistryMonitor):
    def _runtime(self):
        return copy.deepcopy(self.helper.runtime)

    def _check_paths(self):
        self.registry_path = self.helper.registry
        self.database_path = self.helper.database

    def _health(self):
        return {"ready": True, "reloads": self.helper.reload_count}

    @staticmethod
    def _private_file(path):
        if not path.is_file() or path.is_symlink():
            raise module.RegistryError("state_file_not_private")

    def _validate_candidate(self, path):
        self._registry_at(path)
        if self.helper.validation_failure:
            raise RuntimeError(SECRET)
        if self.helper.validation_hook:
            self.helper.validation_hook()

    def _reload(self):
        self._check_runtime()
        self.helper.reload_count += 1
        if self.helper.reload_failures:
            self.helper.reload_failures -= 1
            raise RuntimeError(SECRET)
        return self.helper.reload_count

    def _decrypt_backup(self, encrypted, verified):
        self.helper.crypt(encrypted, verified, self.work / "backup.key", decrypt=True)

    @staticmethod
    def _sync_directory(path):
        pass

    @staticmethod
    def _write_file(path, content, metadata):
        with path.open("xb") as output:
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        path.chmod(metadata["mode"])


class RegistryMonitorTests(unittest.TestCase):
    def setUp(self):
        self.root = (Path(__file__).resolve().parents[1] / "deploy" / "aws" / ".state"
                     / ("registry-tests-" + uuid.uuid4().hex))
        self.root.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.root)
        self.work = self.root / "work"
        self.work.mkdir(mode=0o700)
        self.path = self.root / "devices.json"
        self.database = self.root / "synthetic.sqlite3"
        self.other = self.root / "protected.txt"
        self.other.write_text("preserve configuration", encoding="utf-8")
        self.data = {
            "operator_metadata": {"retention": ["unchanged", 7]},
            "devices": {
                TERMINAL: {"enabled": True, "auth_code_env": "SYNTHETIC_AUTH",
                           "source_cidrs": ["9.9.9.0/24"], "extra": {"keep": True}},
                SECOND: {"enabled": "false", "auth_code": "synthetic-disabled",
                         "source_cidrs": ["9.9.9.1/32"]},
                VERSIONED: {"auth_code": "synthetic-versioned", "source_cidrs": ["9.9.9.2/32"]},
            },
        }
        self.write_registry()
        self.store = SQLiteStore(str(self.database))
        self.store.open()
        self.addCleanup(self.store.close)
        self.helper = FakeHelper(self.path, self.database, self.other)
        self.helper.runtime = {
            "pid": 234, "start_ticks": "100", "boot_id": "synthetic-boot",
            "uid": 123, "gid": 123, "groups": [123], "release": str(self.root),
            "executable": "synthetic-python",
            "environment": {
                "JTT808_DEVICE_REGISTRY": str(module.REGISTRY),
                "JTT808_DATABASE_PATH": str(module.DATABASE),
                "JTT808_ALLOW_INLINE_SECRETS": "true", "SYNTHETIC_AUTH": SECRET,
            },
        }
        self.helper.validation_failure = False
        self.helper.validation_hook = None
        self.helper.reload_failures = 0
        self.helper.reload_count = 0
        self.monitor = self.new_monitor()

    def write_registry(self):
        self.path.write_text(json.dumps(self.data, indent=3) + "\n", encoding="utf-8")

    def new_monitor(self, **kwargs):
        return SyntheticMonitor(self.work, self.helper, **kwargs)

    def add_auth(self, *, terminal=TERMINAL, peer=PEER, secret=SECRET, accepted=False,
                 serial=1, listener="plain", **options):
        raw = build_frame(0x0102, terminal, serial, secret.encode("latin-1"), **options)
        return self.add_frame(raw, peer=peer, accepted=accepted, listener=listener)

    def add_frame(self, raw, *, peer=PEER, accepted=False, listener="plain"):
        message = parse_frame(raw)
        return self.store.record_message(
            message, {"synthetic": True}, listener=listener, peer_ip=peer, peer_port=1234,
            accepted=accepted, message_name="synthetic",
        ).raw_frame_id

    def candidates(self):
        self.add_auth()
        self.add_auth()
        return self.monitor.scan()["candidates"]

    def assert_sanitized(self, value):
        serialized = json.dumps(value)
        self.assertNotIn(SECRET, serialized)
        self.assertNotIn(SECRET.encode().hex(), serialized.lower())
        self.assertNotIn("raw_hex", serialized)
        self.assertNotIn("authentication_code", serialized)

    def received_at(self, row, *, age_seconds=None, text=None):
        if text is None:
            text = datetime.fromtimestamp(STALE_NOW - age_seconds, timezone.utc).isoformat()
        self.store.connection.execute("UPDATE raw_frames SET received_at=? WHERE id=?", (text, row))
        self.store.connection.commit()

    def plan_stale(self, cidrs, stale_days=5, *, scope=None):
        with patch.object(module.time, "time", return_value=STALE_NOW):
            return self.new_monitor(scope=scope).stale_sources(cidrs, stale_days)

    def test_fresh_backup_and_immutable_baseline_resume(self):
        self.monitor = self.new_monitor(window_seconds=300)
        self.add_auth()
        self.add_auth()
        result = self.monitor.start()
        self.assertEqual(result["raw_start"], 2)
        self.assertEqual(result["window_seconds"], 300)
        self.assertEqual(result["enabled_count"], 2)
        self.assertTrue(result["backup_verified"])
        self.assertEqual(self.helper.backups, 1)
        self.assertEqual(self.monitor.scan()["candidates"], [])
        self.add_auth()
        self.assertEqual(self.monitor.scan()["candidates"], [])
        resumed = self.new_monitor()
        self.add_auth()
        scan = resumed.scan()
        self.assertEqual(scan["candidates"], [{"terminal_id": TERMINAL, "cidr": PEER + "/32", "matches": 2}])
        self.assertEqual(resumed.scan()["candidates"], scan["candidates"])
        with self.assertRaisesRegex(module.RegistryError, "already_started"):
            resumed.start()
        self.assert_sanitized(result)
        self.assert_sanitized(scan)
        self.assert_sanitized(json.loads(self.monitor.state_path.read_bytes()))

    def test_fail_closed_without_backup(self):
        with self.assertRaisesRegex(module.RegistryError, "not_started"):
            self.monitor.scan()
        self.helper.backup_failure = True
        with self.assertRaisesRegex(module.RegistryError, "backup_failed"):
            self.monitor.start()
        self.assertFalse(self.monitor.state_path.exists())

    def test_checksum_header_identity_and_declared_body_rejected(self):
        self.monitor.start()
        good = build_frame(0x0102, TERMINAL, 1, SECRET.encode())
        bad = good[:-2] + bytes((good[-2] ^ 1,)) + good[-1:]
        self.store.record_invalid(bad, listener="plain", peer_ip=PEER, peer_port=1,
                                  error_code="checksum", error_detail="synthetic")
        row = self.add_auth()
        self.store.connection.execute("UPDATE raw_frames SET terminal_id=? WHERE id=?", (SECOND, row))
        row = self.add_auth()
        self.store.connection.execute("UPDATE raw_frames SET message_id=512 WHERE id=?", (row,))
        self.store.connection.commit()
        self.store.record_invalid(good[:-4] + good[-1:], listener="plain", peer_ip=PEER,
                                  peer_port=1, error_code="body_length", error_detail="synthetic")
        scan = self.monitor.scan()
        self.assertEqual(scan["candidates"], [])
        self.assertEqual(scan["rejected"]["malformed_frame"], 2)
        self.assertEqual(scan["rejected"]["stored_header_mismatch"], 2)

    def test_encryption_subpackages_unknown_disabled_wrong_token_registration(self):
        self.monitor.start()
        self.add_auth(encryption=1)
        self.add_auth(package_total=2, package_number=1)
        self.add_auth(terminal="000000000099")
        self.add_auth(terminal=SECOND, secret="synthetic-disabled")
        self.add_auth(secret="wrong")
        self.add_auth(secret=SECRET + "\0")
        self.add_frame(build_frame(0x0100, TERMINAL, 1, b"registration-only"))
        scan = self.monitor.scan()
        self.assertEqual(scan["candidates"], [])
        self.assertEqual(scan["rejected"], {
            "encryption_unsupported": 1, "subpackaging_unsupported": 1,
            "unknown_or_disabled": 2, "authentication_mismatch": 2, "not_authentication": 1,
        })

    def test_unrestricted_skipped_and_preexisting_network_requires_two_matches(self):
        self.data["devices"][VERSIONED]["source_cidrs"] = []
        self.write_registry()
        start = self.monitor.start()
        self.assertEqual(start["unrestricted_skipped"], 1)
        self.add_auth(terminal=VERSIONED, secret="synthetic-versioned", protocol_version=1)
        self.add_auth(peer="9.9.9.55")
        scan = self.monitor.scan()
        self.assertEqual(scan["rejected"], {"unrestricted_skipped": 1})
        self.assertEqual(scan["candidates"], [])
        self.assertEqual(json.loads(self.path.read_bytes()), self.data)

    def test_later_run_can_recover_previously_prunable_registry_anchor(self):
        self.data["devices"][TERMINAL]["source_cidrs"] = [PEER + "/32"]
        self.write_registry()
        original = self.path.read_bytes()
        self.received_at(self.add_auth(accepted=True), age_seconds=6 * 86400)
        self.monitor.start()
        self.assertEqual(self.plan_stale([PEER + "/32"])["prunable"], [PEER + "/32"])
        later_work = self.root / "later-work"
        later_work.mkdir(mode=0o700)
        later = SyntheticMonitor(later_work, self.helper)
        later.start()
        self.add_auth()
        self.add_auth()
        scan = later.scan()
        self.assertEqual(scan["candidates"], [
            {"terminal_id": TERMINAL, "cidr": PEER + "/32", "matches": 2},
        ])
        result = later.admit([{"terminal_id": TERMINAL, "cidr": PEER + "/32"}])
        self.assertEqual(result["admitted"], [{"terminal_id": TERMINAL, "cidr": PEER + "/32"}])
        self.assertFalse(result["registry_changed"])
        self.assertEqual(result["reload_count"], 0)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.helper.reload_count, 0)
        self.assertEqual(SyntheticMonitor(later_work, self.helper).scan()["candidates"], [])
        with patch.object(module.time, "time", return_value=STALE_NOW):
            plan = SyntheticMonitor(later_work, self.helper).stale_sources([PEER + "/32"], 5)
        self.assertEqual(plan["prunable"], [])
        self.assertEqual(plan["retained_current_run"], [PEER + "/32"])

    def test_registry_network_permitted_source_can_recover_without_firewall_baseline(self):
        original = self.path.read_bytes()
        self.monitor.start()
        self.add_auth(peer="9.9.9.55")
        self.add_auth(peer="9.9.9.55")
        candidates = self.monitor.scan()["candidates"]
        self.assertEqual(candidates, [
            {"terminal_id": TERMINAL, "cidr": "9.9.9.55/32", "matches": 2},
        ])
        with patch.object(self.monitor, "_validate_candidate",
                          side_effect=AssertionError("no candidate file is needed")):
            result = self.monitor.admit(candidates)
        self.assertEqual(result["admitted"], [{"terminal_id": TERMINAL, "cidr": "9.9.9.55/32"}])
        self.assertFalse(result["registry_changed"])
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.helper.reload_count, 0)
        self.assertEqual(self.new_monitor().scan()["candidates"], [])
        self.assertTrue(self.new_monitor().summary()["protected_preserved"])

    def test_mixed_existing_and_new_sources_need_only_one_registry_reload(self):
        self.monitor.start()
        for peer in ("9.9.9.55", PEER):
            self.add_auth(peer=peer)
            self.add_auth(peer=peer)
        candidates = self.monitor.scan()["candidates"]
        self.assertEqual(len(candidates), 2)
        result = self.monitor.admit(candidates)
        self.assertEqual({item["cidr"] for item in result["admitted"]}, {"9.9.9.55/32", PEER + "/32"})
        self.assertTrue(result["registry_changed"])
        self.assertEqual(result["reload_count"], 1)
        self.assertEqual(json.loads(self.path.read_bytes())["devices"][TERMINAL]["source_cidrs"],
                         ["9.9.9.0/24", PEER + "/32"])
        self.assertEqual(self.new_monitor().scan()["candidates"], [])

    def test_default_secret_never_qualifies_even_when_configured(self):
        self.helper.runtime["environment"]["SYNTHETIC_AUTH"] = "123456"
        self.monitor = self.new_monitor()
        self.monitor.start()
        self.add_auth(secret="123456")
        self.add_auth(secret="123456")
        scan = self.monitor.scan()
        self.assertEqual(scan["candidates"], [])
        self.assertEqual(scan["rejected"], {"default_authentication_skipped": 2})

    def test_relative_secret_file_uses_service_cwd_and_cwd_is_restored(self):
        record = self.data["devices"][TERMINAL]
        del record["auth_code_env"]
        record["auth_code_file"] = "synthetic-auth.txt"
        (self.root / "synthetic-auth.txt").write_bytes(SECRET.encode() + b"\r\n")
        self.write_registry()
        before = Path.cwd()
        self.monitor.start()
        result = self.monitor.admit(self.candidates())
        self.assertEqual(len(result["admitted"]), 1)
        self.assertEqual(Path.cwd(), before)
        self.assert_sanitized(result)

    def test_public_unicast_ipv4_only_and_plain_only(self):
        self.monitor.start()
        for peer in ("10.0.0.1", "127.0.0.1", "100.64.0.1", "192.0.2.1", "224.0.0.1",
                     "240.0.0.1", "0.0.0.0", "255.255.255.255", "::ffff:8.8.8.8", "8.8.8.8:1"):
            self.add_auth(peer=peer)
        self.add_auth(listener="tls")
        scan = self.monitor.scan()
        self.assertEqual(scan["candidates"], [])
        self.assertEqual(scan["rejected"], {"not_public_ipv4": 10, "not_plain": 1})

    def test_2019_and_multiple_peers_need_two_arrivals_each(self):
        self.monitor.start()
        self.add_auth()
        self.add_auth(peer="8.8.4.4")
        self.add_auth(terminal=VERSIONED, secret="synthetic-versioned", protocol_version=1)
        self.assertEqual(self.monitor.scan()["candidates"], [])
        self.add_auth()
        self.add_auth(terminal=VERSIONED, secret="synthetic-versioned", protocol_version=1)
        candidates = self.monitor.scan()["candidates"]
        self.assertEqual({(item["terminal_id"], item["cidr"]) for item in candidates},
                         {(TERMINAL, PEER + "/32"), (VERSIONED, PEER + "/32")})

    def test_connection_identity_change_cannot_qualify(self):
        self.monitor.start()
        row = self.add_auth()
        self.store.connection.execute(
            "UPDATE raw_frames SET error_code='connection_identity_changed' WHERE id=?", (row,))
        self.store.connection.commit()
        scan = self.monitor.scan()
        self.assertEqual(scan["rejected"], {"connection_identity_changed": 1})

    def test_scan_is_bounded_and_does_not_recount_duplicate_arrivals(self):
        self.monitor.start()
        for _ in range(503):
            self.add_auth()
        first = self.monitor.scan()
        self.assertEqual(first["scanned"], 500)
        self.assertTrue(first["has_more"])
        self.assertEqual(first["candidates"][0]["matches"], 500)
        second = self.new_monitor().scan()
        self.assertEqual(second["scanned"], 3)
        self.assertFalse(second["has_more"])
        self.assertEqual(second["candidates"][0]["matches"], 503)
        state = json.loads(self.monitor.state_path.read_bytes())
        self.assertEqual(state["evidence"][0]["evidence_ids"], [1, 2])
        self.assertLess(self.monitor.state_path.stat().st_size, 10000)

    def test_oversized_raw_is_bounded_before_parser(self):
        self.monitor.start()
        self.store.record_invalid(b"x" * 100000, listener="plain", peer_ip=PEER, peer_port=1,
                                  error_code="oversized", error_detail="synthetic")
        with patch.object(module, "parse_frame", side_effect=AssertionError("should not parse")):
            self.assertEqual(self.monitor.scan()["rejected"], {"oversized": 1})

    def test_churn_bounds_per_terminal_and_overall(self):
        self.monitor.start()
        for index in range(8):
            self.add_auth(peer=f"8.8.8.{index + 1}")
            self.add_auth(peer=f"8.8.8.{index + 1}")
        scan = self.monitor.scan()
        self.assertEqual(len(scan["candidates"]), 5)
        self.assertTrue(scan["new_source_churn"])
        self.assertEqual(scan["rejected"]["new_source_churn"], 6)
        # Smaller patched total exercises the same fixed total-cap branch.
        with patch.object(module, "MAX_SOURCES", 5):
            self.add_auth(terminal=VERSIONED, secret="synthetic-versioned", protocol_version=1)
            self.assertEqual(self.monitor.scan()["rejected"]["new_source_churn"], 1)

    def test_actual_fifty_source_total_cap(self):
        terminals = [f"{value:012d}" for value in range(10, 21)]
        for terminal in terminals:
            self.data["devices"][terminal] = {
                "auth_code_env": "SYNTHETIC_AUTH", "source_cidrs": ["9.9.9.1/32"],
            }
        self.write_registry()
        self.monitor.start()
        for index, terminal in enumerate(terminals):
            for source in range(5):
                for _ in range(2):
                    self.add_auth(terminal=terminal, peer=f"8.8.{index + 1}.{source + 1}")
        scan = self.monitor.scan()
        self.assertEqual(len(scan["candidates"]), 50)
        self.assertEqual(scan["rejected"]["new_source_churn"], 10)
        self.assertTrue(scan["new_source_churn"])
        self.assertEqual(len(json.loads(self.monitor.state_path.read_bytes())["evidence"]), 50)

    def test_admission_preserves_all_values_old_rows_schema_and_metadata(self):
        self.add_frame(build_frame(0x0002, TERMINAL, 8), accepted=True)
        old_rows = self.store.connection.execute("SELECT * FROM raw_frames").fetchall()
        metadata = module._metadata(self.path)
        self.monitor.start()
        candidates = self.candidates()
        result = self.monitor.admit(candidates)
        expected = copy.deepcopy(self.data)
        expected["devices"][TERMINAL]["source_cidrs"].append(PEER + "/32")
        self.assertEqual(json.loads(self.path.read_bytes()), expected)
        self.assertEqual(module._metadata(self.path), metadata)
        self.assertEqual(self.store.connection.execute("SELECT * FROM raw_frames WHERE id=1").fetchall(),
                         old_rows)
        self.assertEqual(result["admitted"], [{"terminal_id": TERMINAL, "cidr": PEER + "/32"}])
        self.assertEqual(result["registry_sha256"], hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.assertEqual(result["reload_count"], 1)
        self.assertTrue(result["pid_unchanged"])
        summary = self.new_monitor().summary()
        for key in ("protected_preserved", "schema_preserved", "old_rows_preserved", "ready"):
            self.assertTrue(summary[key], key)
        self.assertEqual(summary["ingest"], "unverified")
        self.assertEqual(summary["sources"][0]["accepted_authentications"], 0)
        self.assertEqual(self.new_monitor().admit(candidates)["admitted"], [])
        self.assertEqual(self.helper.reload_count, 1)
        self.assert_sanitized(result)
        self.assert_sanitized(summary)

    def test_post_start_acceptance_counts_not_inferred_from_reload_or_rejections(self):
        self.monitor.start()
        self.monitor.admit(self.candidates())
        self.add_auth(accepted=True)
        raw = build_frame(0x0200, TERMINAL, 9, b"\0" * 22 + bytes.fromhex("260914123000"))
        self.store.record_message(parse_frame(raw), parse_message_body(parse_frame(raw)),
                                  listener="plain", peer_ip=PEER, peer_port=1,
                                  accepted=True, message_name="location_report")
        summary = self.monitor.summary()
        self.assertEqual(summary["sources"][0]["accepted_authentications"], 1)
        self.assertEqual(summary["sources"][0]["accepted_locations"], 1)
        self.assertEqual(summary["ingest"], "observed")

    def test_no_arrivals_at_closure_is_unverified(self):
        self.monitor.start()
        with patch.object(module.time, "time", return_value=99999999999):
            summary = self.monitor.summary()
        self.assertEqual(summary["post_start_raw_arrivals"], 0)
        self.assertEqual(summary["sources"], [])
        self.assertEqual(summary["ingest"], "unverified")

    def test_nominations_cannot_forge_threshold_or_source_or_scope(self):
        self.monitor.start()
        self.add_auth()
        self.monitor.scan()
        with self.assertRaisesRegex(module.RegistryError, "unverified_nomination"):
            self.monitor.admit([{"terminal_id": TERMINAL, "cidr": PEER + "/32", "matches": 999}])
        self.add_auth()
        self.monitor.scan()
        for candidate in (
            {"terminal_id": TERMINAL, "cidr": "8.8.4.4/32", "matches": 2},
            {"terminal_id": SECOND, "cidr": PEER + "/32", "matches": 2},
            {"terminal_id": TERMINAL, "cidr": "0.0.0.0/0", "matches": 2},
        ):
            with self.assertRaises(module.RegistryError):
                self.monitor.admit([candidate])
        self.assertEqual(self.helper.reload_count, 0)
        self.assertEqual(json.loads(self.path.read_bytes()), self.data)

    def test_admission_rechecks_its_own_raw_evidence(self):
        self.monitor.start()
        candidates = self.candidates()
        tampered = build_frame(0x0102, TERMINAL, 1, b"wrong")
        self.store.connection.execute("UPDATE raw_frames SET raw=? WHERE id=1", (tampered,))
        self.store.connection.commit()
        with self.assertRaises(module.RegistryError):
            self.monitor.admit(candidates)
        self.assertEqual(self.helper.reload_count, 0)

    def test_registry_digest_compare_and_swap_blocks_drift(self):
        self.monitor.start()
        candidates = self.candidates()
        self.path.write_bytes(self.path.read_bytes() + b"\n")
        changed = self.path.read_bytes()
        with self.assertRaisesRegex(module.RegistryError, "compare_and_swap"):
            self.monitor.admit(candidates)
        self.assertEqual(self.path.read_bytes(), changed)

    def test_validation_failure_leaves_original_bytes_and_no_reload(self):
        original = self.path.read_bytes()
        self.monitor.start()
        candidates = self.candidates()
        self.helper.validation_failure = True
        with self.assertRaisesRegex(module.RegistryError, "pre_activation_failed") as caught:
            self.monitor.admit(candidates)
        self.assertNotIn(SECRET, str(caught.exception))
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.helper.reload_count, 0)
        self.assertFalse((self.work / "registry-rollback.json").exists())
        self.assertFalse(self.path.with_name(".devices.source-rotation.candidate").exists())

    def test_validation_race_does_not_overwrite_concurrent_registry_edit(self):
        self.monitor.start()
        candidates = self.candidates()
        changed = self.path.read_bytes() + b"\n"
        self.helper.validation_hook = lambda: self.path.write_bytes(changed)
        with self.assertRaisesRegex(module.RegistryError, "pre_activation_failed"):
            self.monitor.admit(candidates)
        self.assertEqual(self.path.read_bytes(), changed)
        self.assertEqual(self.helper.reload_count, 0)

    def test_failed_reload_restores_original_bytes_and_verifies_second_reload(self):
        original = self.path.read_bytes()
        self.monitor.start()
        candidates = self.candidates()
        self.helper.reload_failures = 1
        with self.assertRaisesRegex(module.RegistryError, "activation_failed_rolled_back"):
            self.monitor.admit(candidates)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.helper.reload_count, 2)
        state = json.loads(self.monitor.state_path.read_bytes())
        self.assertEqual(state["admitted"], [])
        self.assertEqual(state["reloads"], 0)
        self.assertNotIn("transaction", state)
        self.assertEqual(len(self.new_monitor().admit(candidates)["admitted"]), 1)

    def test_failed_rollback_is_explicit_and_next_process_recovers_durable_intent(self):
        original = self.path.read_bytes()
        self.monitor.start()
        candidates = self.candidates()
        self.helper.reload_failures = 2
        with self.assertRaisesRegex(module.RegistryError, "rollback_unverified"):
            self.monitor.admit(candidates)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertIn("transaction", json.loads(self.monitor.state_path.read_bytes()))
        with self.assertRaisesRegex(module.RegistryError, "interrupted_activation_rolled_back"):
            self.new_monitor().scan()
        self.assertNotIn("transaction", json.loads(self.monitor.state_path.read_bytes()))
        self.assertEqual(len(self.new_monitor().scan()["candidates"]), 1)

    def test_lost_process_after_atomic_replace_recovers_original(self):
        original = self.path.read_bytes()
        self.monitor.start()
        candidates = self.candidates()
        with patch.object(self.monitor, "_reload", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.monitor.admit(candidates)
        self.assertNotEqual(self.path.read_bytes(), original)
        with self.assertRaisesRegex(module.RegistryError, "interrupted_activation_rolled_back"):
            self.new_monitor().scan()
        self.assertEqual(self.path.read_bytes(), original)

    def test_lost_process_after_success_state_preserves_completed_admission(self):
        self.monitor.start()
        candidates = self.candidates()
        unlink = Path.unlink

        def interrupt_rollback_cleanup(path, *args, **kwargs):
            if path.name == "registry-rollback.json":
                raise KeyboardInterrupt
            return unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", interrupt_rollback_cleanup):
            with self.assertRaises(KeyboardInterrupt):
                self.monitor.admit(candidates)
        expected = self.path.read_bytes()
        self.assertEqual(len(json.loads(self.monitor.state_path.read_bytes())["admitted"]), 1)
        resumed = self.new_monitor()
        self.assertEqual(resumed.admit(candidates)["admitted"], [])
        self.assertEqual(self.path.read_bytes(), expected)
        self.assertFalse((self.work / "registry-rollback.json").exists())
        self.assertEqual(self.helper.reload_count, 1)

    def test_pid_boot_and_environment_changes_fail_closed(self):
        self.monitor.start()
        for key, replacement in (("pid", 235), ("start_ticks", "101"), ("boot_id", "new-boot")):
            original = self.helper.runtime[key]
            self.helper.runtime[key] = replacement
            with self.assertRaisesRegex(module.RegistryError, "identity_changed"):
                self.new_monitor().scan()
            self.helper.runtime[key] = original
        self.helper.runtime["environment"]["SYNTHETIC_AUTH"] = "changed"
        with self.assertRaisesRegex(module.RegistryError, "running_process_changed"):
            self.monitor.scan()
        with self.assertRaisesRegex(module.RegistryError, "identity_changed"):
            self.new_monitor().scan()

    def test_deadline_wall_and_monotonic_clocks_are_not_renewed_on_resume(self):
        self.monitor.start()
        self.monitor.scan()
        state = json.loads(self.monitor.state_path.read_bytes())
        for clock, value in (("time", state["expires_at"]),
                             ("time", state["scan_started_at"] - 6),
                             ("monotonic", state["deadline_monotonic"])):
            with patch.object(module.time, clock, return_value=value):
                with self.assertRaisesRegex(module.RegistryError, "window_expired"):
                    self.new_monitor().scan()

    def test_preopening_backup_does_not_consume_discovery_window(self):
        self.monitor = self.new_monitor(window_seconds=300)
        start = self.monitor.start()
        self.assertIsNone(start["expires_at"])
        state = json.loads(self.monitor.state_path.read_bytes())
        wall = state["backup_completed_at"] + 400
        monotonic = state["backup_completed_monotonic"] + 400
        with patch.object(module.time, "time", return_value=wall), patch.object(
                module.time, "monotonic", return_value=monotonic):
            result = self.new_monitor().scan()
            self.assertEqual(result["expires_at"], wall + 300)
            resumed = self.new_monitor().scan()
            self.assertEqual(resumed["expires_at"], result["expires_at"])
        self.assertEqual(json.loads(self.monitor.state_path.read_bytes())["raw_start"], start["raw_start"])
        self.assertEqual(self.helper.backups, 1)

    def test_default_secondary_cap_supports_guardians_full_fifteen_minute_window(self):
        start = self.monitor.start()
        first = self.monitor.scan()
        state = json.loads(self.monitor.state_path.read_bytes())
        self.assertEqual(start["window_seconds"], 900)
        wall = state["scan_started_at"] + 899
        monotonic = state["scan_started_monotonic"] + 899
        with patch.object(module.time, "time", return_value=wall), patch.object(
                module.time, "monotonic", return_value=monotonic):
            resumed = self.new_monitor().scan()
            self.assertEqual(resumed["expires_at"], first["expires_at"])
            self.assertEqual(resumed["scanned_through"], first["scanned_through"])
        with patch.object(module.time, "monotonic", return_value=state["deadline_monotonic"]):
            with self.assertRaisesRegex(module.RegistryError, "window_expired"):
                self.new_monitor().scan()

    def test_repeated_separate_process_scans_omit_already_admitted_sources(self):
        self.monitor.start()
        self.monitor.admit(self.candidates())
        for _ in range(3):
            self.add_auth()
            scan = self.new_monitor().scan()
            self.assertEqual(scan["candidates"], [])
            self.assertEqual(scan["rejected"], {"already_admitted": 1})
        self.assertEqual(self.helper.reload_count, 1)
        state = json.loads(self.monitor.state_path.read_bytes())
        self.assertEqual(len(state["admitted"]), 1)
        self.assertEqual(len(state["evidence"]), 1)

    def test_explicit_scope_is_preserved_across_scan_and_admit_instances(self):
        self.new_monitor(scope=[VERSIONED]).start()
        self.add_auth()
        self.add_auth()
        self.add_auth(terminal=VERSIONED, secret="synthetic-versioned", protocol_version=1)
        self.add_auth(terminal=VERSIONED, secret="synthetic-versioned", protocol_version=1)
        scan = self.new_monitor(scope=[VERSIONED]).scan()
        self.assertEqual(scan["rejected"], {"outside_scope": 2})
        self.assertEqual(scan["candidates"], [
            {"terminal_id": VERSIONED, "cidr": PEER + "/32", "matches": 2},
        ])
        result = self.new_monitor(scope=[VERSIONED]).admit([
            {"terminal_id": VERSIONED, "cidr": PEER + "/32"},
        ])
        self.assertEqual(result["admitted"], [{"terminal_id": VERSIONED, "cidr": PEER + "/32"}])
        self.assertEqual(self.new_monitor(scope=[VERSIONED]).scan()["candidates"], [])
        self.assertEqual(json.loads(self.path.read_bytes())["devices"][TERMINAL],
                         self.data["devices"][TERMINAL])

    def test_first_scan_rejects_stale_backup_without_advancing_baseline(self):
        self.monitor.start()
        before = self.monitor.state_path.read_bytes()
        state = json.loads(before)
        with patch.object(module.time, "time", return_value=state["backup_completed_at"] + 900):
            with self.assertRaisesRegex(module.RegistryError, "backup_too_old"):
                self.monitor.scan()
        self.assertEqual(self.monitor.state_path.read_bytes(), before)

    def test_cumulative_budget_reserves_time_for_rollback(self):
        self.monitor._operation_deadline = 100
        self.monitor._rollback_reserve = 6
        with patch.object(module.time, "monotonic", return_value=89):
            self.assertEqual(self.monitor._timeout(8), 5)
            self.assertEqual(self.monitor._timeout(2), 2)
        with patch.object(module.time, "monotonic", return_value=95):
            with self.assertRaisesRegex(module.RegistryError, "time_budget_exhausted"):
                self.monitor._timeout(8)
            self.monitor._rollback_reserve = 0
            self.assertEqual(self.monitor._timeout(8), 5)

    def test_scope_empty_explicit_and_unknown_disabled_scope_rejected(self):
        empty = self.new_monitor(scope=[])
        empty.start()
        self.add_auth()
        self.assertEqual(empty.scan()["rejected"], {"outside_scope": 1})
        with self.assertRaisesRegex(module.RegistryError, "scope_changed"):
            self.new_monitor(scope=[TERMINAL]).scan()

    def test_plain_config_exact_paths_auth_and_metrics_checked(self):
        environment = self.helper.runtime["environment"]
        for key, value in (
            ("JTT808_DATABASE_PATH", "elsewhere.sqlite3"),
            ("JTT808_DEVICE_REGISTRY", "elsewhere.json"),
            ("JTT808_TLS_ENABLED", "true"), ("JTT808_REQUIRE_AUTH", "false"),
            ("JTT808_PLAIN_ENABLED", "false"), ("JTT808_METRICS_HOST", "0.0.0.0"),
        ):
            environment[key] = value
            with self.assertRaises(module.RegistryError):
                self.new_monitor()
            if key in ("JTT808_DATABASE_PATH", "JTT808_DEVICE_REGISTRY"):
                environment[key] = str(module.DATABASE if "DATABASE" in key else module.REGISTRY)
            else:
                del environment[key]

    def test_summary_detects_protected_file_or_old_row_changes(self):
        self.add_auth()
        self.monitor.start()
        self.other.write_text("changed", encoding="utf-8")
        self.assertFalse(self.monitor.summary()["protected_preserved"])
        self.store.connection.execute("UPDATE raw_frames SET raw=? WHERE id=1", (b"changed",))
        self.store.connection.commit()
        with self.assertRaisesRegex(module.RegistryError, "prefix_verification_failed"):
            self.monitor.summary()

    def test_changed_protected_configuration_blocks_admission(self):
        self.monitor.start()
        candidates = self.candidates()
        self.other.write_text("changed", encoding="utf-8")
        with self.assertRaisesRegex(module.RegistryError, "protected_configuration_changed"):
            self.monitor.admit(candidates)
        self.assertEqual(self.helper.reload_count, 0)

    def test_readonly_connection_cannot_write_or_migrate(self):
        with self.monitor._connection() as connection:
            with self.assertRaises(sqlite3.OperationalError):
                connection.execute("DELETE FROM raw_frames")

    def test_actual_validation_adapter_uses_service_identity_environment_and_suppresses_output(self):
        candidate = self.root / "candidate.json"
        with patch.object(module.subprocess, "run") as run:
            run.return_value.returncode = 0
            module.RegistryMonitor._validate_candidate(self.monitor, candidate)
        args, kwargs = run.call_args
        self.assertEqual(args[0][-3:], ["-m", "jtt808_server", "--check-config"])
        self.assertEqual(kwargs["user"], 123)
        self.assertEqual(kwargs["group"], 123)
        self.assertEqual(kwargs["extra_groups"], [123])
        self.assertEqual(kwargs["env"]["SYNTHETIC_AUTH"], SECRET)
        self.assertEqual(kwargs["env"]["JTT808_DEVICE_REGISTRY"], str(candidate))
        self.assertEqual(kwargs["stderr"], module.subprocess.DEVNULL)
        self.assertEqual(kwargs["stdout"], module.subprocess.DEVNULL)
        self.assertLessEqual(kwargs["timeout"], 4)

    def test_actual_summary_decryption_has_bounded_suppressed_subprocess(self):
        encrypted = self.root / "encrypted.sqlite3"
        encrypted.write_bytes(b"synthetic")
        (self.work / "backup.key").write_bytes(b"synthetic")
        verified = self.root / "verified.sqlite3"
        verified.write_bytes(b"synthetic")
        with patch.object(module.subprocess, "run") as run:
            module.RegistryMonitor._decrypt_backup(self.monitor, encrypted, verified)
        args, kwargs = run.call_args
        self.assertEqual(args[0][:4], ["openssl", "enc", "-d", "-aes-256-cbc"])
        self.assertEqual(kwargs["stderr"], module.subprocess.DEVNULL)
        self.assertEqual(kwargs["stdout"], module.subprocess.DEVNULL)
        self.assertLessEqual(kwargs["timeout"], 8)

    def test_actual_reload_requires_increased_metric_and_same_pid(self):
        with patch.object(self.monitor, "_health", side_effect=[
            {"reloads": 4, "ready": True}, {"reloads": 4, "ready": True},
            {"reloads": 5, "ready": True},
        ]), patch.object(module.signal, "SIGHUP", 1, create=True), patch.object(
                module.os, "kill") as kill, patch.object(module.time, "sleep"):
            self.assertEqual(module.RegistryMonitor._reload(self.monitor), 5)
            kill.assert_called_once_with(234, 1)

    def test_actual_atomic_writer_sets_original_uid_gid_and_mode_before_fsync(self):
        path = self.root / "atomic.json"
        with patch.object(module.os, "fchown", create=True) as chown, patch.object(
                module.os, "fchmod", create=True) as chmod, patch.object(
                module.os, "fsync", wraps=os.fsync) as fsync:
            module.RegistryMonitor._write_file(path, b"synthetic", {"uid": 21, "gid": 22, "mode": 0o640})
        self.assertEqual(path.read_bytes(), b"synthetic")
        self.assertEqual(chown.call_args.args[1:], (21, 22))
        self.assertEqual(chmod.call_args.args[1:], (0o640,))
        fsync.assert_called_once()
        with self.assertRaises(FileExistsError):
            module.RegistryMonitor._write_file(path, b"overwrite", {"uid": 21, "gid": 22, "mode": 0o640})
        self.assertEqual(path.read_bytes(), b"synthetic")

    def test_stale_threshold_is_strict_and_uses_latest_valid_accepted_receive(self):
        for peer, age in ((PEER, 5 * 86400 + 0.001),
                          ("8.8.4.4", 5 * 86400),
                          ("1.1.1.1", 5 * 86400 - 0.001)):
            self.received_at(self.add_auth(peer=peer, accepted=True), age_seconds=age)
        self.monitor.start()
        result = self.plan_stale([PEER + "/32", "8.8.4.4/32", "1.1.1.1/32"])
        self.assertEqual(result["prunable"], [PEER + "/32"])
        self.assertEqual(result["retained_recent"], ["1.1.1.1/32", "8.8.4.4/32"])
        self.assertEqual(result["retained_unknown_age"], [])
        self.assertEqual(result["stale_days"], 5)
        self.assert_sanitized(result)

    def test_stale_days_is_configurable_and_zero_or_nonnumeric_is_rejected(self):
        self.received_at(self.add_auth(accepted=True), age_seconds=2 * 86400)
        self.monitor.start()
        self.assertEqual(self.plan_stale([PEER + "/32"], 1)["prunable"], [PEER + "/32"])
        self.assertEqual(self.plan_stale([PEER + "/32"], 5)["prunable"], [])
        self.assertEqual(self.plan_stale([PEER + "/32"], 30)["prunable"], [])
        for value in (0, -1, True, 1.5, "5"):
            with self.assertRaisesRegex(module.RegistryError, "invalid_stale_days"):
                self.plan_stale([PEER + "/32"], value)

    def test_stale_shared_recent_source_outside_requested_scope_is_retained(self):
        self.received_at(self.add_auth(accepted=True), age_seconds=8 * 86400)
        self.received_at(self.add_auth(terminal=VERSIONED, secret="synthetic-versioned",
                                      protocol_version=1, accepted=True), age_seconds=86400)
        self.new_monitor(scope=[TERMINAL]).start()
        result = self.plan_stale([PEER + "/32"], scope=[TERMINAL])
        self.assertEqual(result["prunable"], [])
        self.assertEqual(result["retained_recent"], [PEER + "/32"])
        self.assertEqual(result["enabled_count"], 2)

    def test_stale_planner_does_not_treat_disabled_or_unknown_terminal_as_enabled(self):
        self.received_at(self.add_auth(accepted=True), age_seconds=8 * 86400)
        self.received_at(self.add_auth(terminal=SECOND, secret="synthetic-disabled",
                                      accepted=True), age_seconds=1)
        self.received_at(self.add_auth(terminal="000000000099", accepted=True), age_seconds=1)
        self.received_at(self.add_auth(terminal="000000000099", peer="8.8.4.4", accepted=True),
                         age_seconds=1)
        self.monitor.start()
        result = self.plan_stale([PEER + "/32", "8.8.4.4/32"])
        self.assertEqual(result["prunable"], [PEER + "/32"])
        self.assertEqual(result["retained_unknown_age"], ["8.8.4.4/32"])

    def test_stale_unknown_and_rejected_only_sources_are_retained(self):
        self.received_at(self.add_auth(accepted=False), age_seconds=20 * 86400)
        self.monitor.start()
        result = self.plan_stale([PEER + "/32", "8.8.4.4/32"])
        self.assertEqual(result["prunable"], [])
        self.assertEqual(result["retained_unknown_age"], ["8.8.4.4/32", PEER + "/32"])

    def test_stale_malformed_naive_nonpositive_and_future_times_do_not_establish_age(self):
        values = [
            "not a timestamp", "", "2026-99-14T12:00:00Z", "2026-09-14T12:00:00",
            "1969-12-31T23:59:59Z", "1970-01-01T00:00:00Z",
            datetime.fromtimestamp(STALE_NOW + 1, timezone.utc).isoformat(), "2" * 65,
        ]
        for text in values:
            self.received_at(self.add_auth(accepted=True), text=text)
        self.monitor.start()
        result = self.plan_stale([PEER + "/32"])
        self.assertEqual(result["prunable"], [])
        self.assertEqual(result["retained_unknown_age"], [PEER + "/32"])
        self.assertEqual(result["ignored_receive_timestamps"], len(values))

    def test_stale_future_timestamp_prevents_unverified_removal(self):
        self.received_at(self.add_auth(accepted=True), age_seconds=6 * 86400)
        self.received_at(self.add_auth(accepted=True), age_seconds=-86400)
        self.monitor.start()
        result = self.plan_stale([PEER + "/32"])
        self.assertEqual(result["prunable"], [])
        self.assertEqual(result["retained_unknown_age"], [PEER + "/32"])
        self.assertEqual(result["ignored_receive_timestamps"], 1)

    def test_stale_malformed_accepted_timestamp_prevents_unverified_removal(self):
        self.received_at(self.add_auth(accepted=True), age_seconds=6 * 86400)
        self.received_at(self.add_auth(accepted=True), text="not a timestamp")
        self.monitor.start()
        result = self.plan_stale([PEER + "/32"])
        self.assertEqual(result["prunable"], [])
        self.assertEqual(result["retained_unknown_age"], [PEER + "/32"])

    def test_stale_uses_newest_valid_timestamp_not_last_row_and_accepts_timezone_offsets(self):
        self.received_at(self.add_auth(accepted=True), text="2026-09-14T17:00:00+05:30")
        self.received_at(self.add_auth(accepted=True), age_seconds=20 * 86400)
        self.monitor.start()
        result = self.plan_stale([PEER + "/32"])
        self.assertEqual(result["prunable"], [])
        self.assertEqual(result["retained_recent"], [PEER + "/32"])

    def test_stale_any_accepted_message_counts_not_only_authentication_or_location(self):
        self.received_at(self.add_auth(accepted=True), age_seconds=20 * 86400)
        self.received_at(self.add_frame(build_frame(0x0002, TERMINAL, 10), accepted=True),
                         age_seconds=60)
        self.monitor.start()
        result = self.plan_stale([PEER + "/32"])
        self.assertEqual(result["prunable"], [])
        self.assertEqual(result["retained_recent"], [PEER + "/32"])

    def test_stale_current_run_admission_is_protected_even_with_only_old_accepted_evidence(self):
        self.received_at(self.add_auth(accepted=True), age_seconds=20 * 86400)
        self.monitor.start()
        self.monitor.admit(self.candidates())
        result = self.plan_stale([PEER + "/32"], 1)
        self.assertEqual(result["prunable"], [])
        self.assertEqual(result["retained_current_run"], [PEER + "/32"])

    def test_stale_planner_keeps_registry_anchors_and_database_unchanged(self):
        self.received_at(self.add_auth(peer="9.9.9.1", accepted=True), age_seconds=6 * 86400)
        self.monitor.start()
        registry = self.path.read_bytes()
        state = self.monitor.state_path.read_bytes()
        rows = self.store.connection.execute("SELECT * FROM raw_frames").fetchall()
        result = self.plan_stale(["9.9.9.1/32"])
        self.assertEqual(result["prunable"], ["9.9.9.1/32"])
        self.assertTrue(result["registry_anchors_preserved"])
        self.assertEqual(self.path.read_bytes(), registry)
        self.assertEqual(self.monitor.state_path.read_bytes(), state)
        self.assertEqual(self.store.connection.execute("SELECT * FROM raw_frames").fetchall(), rows)
        self.assertEqual(self.helper.reload_count, 0)

    def test_stale_planner_bounds_source_inputs_and_returns_empty_for_empty_input(self):
        self.monitor.start()
        self.assertEqual(self.plan_stale([])["prunable"], [])
        for value in ("8.8.8.8/32", ["0.0.0.0/0"], ["8.8.8.8/24"], ["10.0.0.1/32"],
                      ["8.8.8.8/32"] * 51):
            with self.assertRaises(module.RegistryError):
                self.plan_stale(value)


if __name__ == "__main__":
    unittest.main()
