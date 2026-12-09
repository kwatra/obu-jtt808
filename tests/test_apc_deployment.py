from contextlib import ExitStack, closing, nullcontext, redirect_stdout
from copy import deepcopy
import asyncio
import io
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
import urllib.request
from types import SimpleNamespace

from deploy.aws.dashboard import can_deploy, can_release as can, package_release, remote_release as remote, settings
from jtt808_server.config import DashboardConfig
from jtt808_server.dashboard import DashboardQueries
from jtt808_server.storage import SQLiteStore
from tests.test_source_identity_deployment import IdentityHistory
from tests import test_server
from tests.fixtures import AUTH_CODE, TERMINAL_ID
from jtt808_server.config import DeviceRecord, DeviceRegistry
from jtt808_server.protocol import build_frame, parse_frame
from jtt808_server.service import ConnectionSession


class APCAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.h = h = IdentityHistory()
        self.addCleanup(patch.stopall)
        patch.object(package_release, "git", side_effect=h.git).start()
        plots, numeric, initial = h.specs()
        latest = can.build_signals(h.next, h.plots, h.docs, h.config(h.plots), plots,
                                  ancestry_specs=[numeric, initial], require_readback=False)[0]
        identity = can.build_source_identity(
            h.identity, h.next, h.feature_identity, h.config(h.next), latest,
            ancestry_specs=[plots, numeric, initial], require_readback=False)[0]
        self.vidya, self.commit = "b" * 40, "c" * 40
        h.trees[self.vidya] = h.trees[h.identity].copy()
        for path in can.VIDYA_FILES:
            h.trees[self.vidya][path] = ("vidya " + path + "\n").encode()
        self.ancestors = [identity, latest, plots, numeric, initial]
        self.previous = can.build_vidya(
            self.vidya, h.identity, h.identity, h.config(h.identity), identity,
            ancestry_specs=self.ancestors[1:], require_readback=False)[0]
        h.trees[self.commit] = h.trees[self.vidya].copy()
        for path in can.APC_FILES:
            h.trees[self.commit][path] = ("apc " + path + "\n").encode()

    def build(self):
        return can.build_apc(
            self.commit, self.vidya, self.vidya, self.h.config(self.vidya), self.previous,
            ancestry_specs=self.ancestors, require_readback=False)

    def test_exact_payload_and_explicit_admission_preserve_map_and_decoder(self):
        spec, archive, payloads = self.build()
        expected = {"jtt808_server/apc.py", "jtt808_server/dashboard.py",
                    *{can.PREFIX + name for name in ("can.html", "apc.html", "apc.js", "apc.css")}}
        self.assertEqual(set(payloads), expected)
        self.assertEqual(spec["runtime_changed_files"], sorted(expected))
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as source:
            self.assertEqual(source.getnames(), sorted(expected))
            for name in source.getnames():
                self.assertEqual(source.extractfile(name).read(), self.h.trees[self.commit][name])
        self.assertEqual(can.additions(spec), expected - {"jtt808_server/dashboard.py", can.PREFIX + "can.html"})
        self.assertIs(remote.admitted_spec(spec, can_profile=True, apc=True), spec)
        for flags in ({}, {"can_profile": True}, {"can_profile": True, "vidya": True},
                      {"apc": True}, {"can_profile": True, "source_identity": True, "apc": True}):
            with self.subTest(flags=flags), self.assertRaises(AssertionError):
                remote.admitted_spec(spec, **flags)
        for path in settings.SERVED:
            self.assertEqual(spec["served_files"][path], self.previous["served_files"][path])
        for path in (can.PREFIX + "can.js", can.PREFIX + "can.css"):
            self.assertEqual(spec["served_files"][path], self.previous["served_files"][path])
        decoder = "jtt808_server/can_signals.py"
        self.assertEqual(spec["baseline_backend_sha256_lf"][decoder],
                         can.sha(self.h.trees[self.commit][decoder]))
        can.validate_ancestry(spec, ancestry_specs=[self.previous, *self.ancestors])
        self.assertEqual(self.build()[1], archive)

    def test_extra_missing_or_tampered_runtime_is_rejected(self):
        original = deepcopy(self.h.trees)
        for path in ("jtt808_server/storage.py", "jtt808_server/protocol.py",
                     "jtt808_server/can_signals.py", "config/devices.json", can.OLD_JS,
                     can.PREFIX + "index.html", can.PREFIX + "can.js"):
            self.h.trees[self.commit][path] = b"unexpected\n"
            with self.subTest(extra=path), self.assertRaises(AssertionError):
                self.build()
            self.h.trees = deepcopy(original)
        for path in can.APC_FILES:
            if path in can.APC_ADDITIONS:
                del self.h.trees[self.commit][path]
            else:
                self.h.trees[self.commit][path] = self.h.trees[self.vidya][path]
            with self.subTest(missing=path), self.assertRaises(AssertionError):
                self.build()
            self.h.trees = deepcopy(original)
        self.previous["archive_sha256"] = "f" * 64
        with self.assertRaises(AssertionError):
            self.build()

    def test_generic_verify_cannot_accept_apc_manifest_without_its_spec(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            (work / "state.json").write_text(json.dumps({
                "manifest": {"release_type": "apc_snapshots_v1_overlay"}}))
            with self.assertRaises(AssertionError):
                remote.verify(work)

    def test_initial_stage_rejects_existing_apc_data_before_backup(self):
        spec = self.build()[0]
        with closing(sqlite3.connect(":memory:")) as con:
            con.execute("CREATE TABLE apc_imports(id INTEGER)")
            with patch.object(Path, "read_text", return_value=json.dumps({
                    "release_type": "vidya_dbc_v1_overlay"})), \
                    patch.object(remote, "connection", return_value=nullcontext(con)), \
                    patch.object(can.identity_module(), "before_stage") as stage:
                with self.assertRaisesRegex(AssertionError, "existing imported data"):
                    can.before_stage(Path("synthetic"), {"previous_release": "previous"}, spec)
                stage.assert_not_called()

    def test_apc_profile_requires_frozen_vidya_and_apc_browser(self):
        spec = self.build()[0]
        with patch.object(can_deploy.identity_tools(), "pin_sources") as pin, \
                patch.object(can_deploy, "can_browser", return_value={"apc_browser": True}) as browser:
            self.assertTrue(can_deploy.profile_browser(Path("synthetic"), spec)["apc_browser"])
            pin.assert_called_once_with(self.commit)
            self.assertTrue(browser.call_args.kwargs["vidya"])
            self.assertTrue(browser.call_args.kwargs["apc"])

    def test_finalization_requires_apc_evidence_not_only_inherited_audits(self):
        state = {"can_spec": {"release_profile": can.APC_PROFILE}}
        result = {"can": {"source_identity": {}, "vidya": {}}}
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            (work / "state.json").write_text(json.dumps(state))
            with patch.object(remote, "verify", return_value=result), \
                    patch.object(can.identity_module(), "require_evidence"):
                with self.assertRaisesRegex(AssertionError, "read-only APC audit"):
                    remote.finalize(work)
            self.assertFalse((work / "finalized").exists())

    def test_controller_retains_explicit_admission_deadlines_observations_and_cleanup(self):
        spec = self.build()[0]
        work = "/var/backups/obu-jtt808/live-dashboard-" + self.commit[:12] + "-20261208T000000Z"
        operations = []

        def action(operation, shell, **kwargs):
            operations.append(operation)
            if operation == "stage":
                self.assertIn("--apc-profile --authorize-change", shell)
                self.assertNotIn("--historical-data", shell)
                return [{"kind": "preflight", "inherited_vendor_sha256": {}},
                        {"kind": "staged_not_activated", "work": work}]
            if operation == "activate":
                self.assertEqual(kwargs["timeout"], 90)
            if operation == "observe":
                self.assertEqual(kwargs["timeout"], 45)
                self.assertTrue(kwargs["read_only"])
                self.assertIn("--observation-only", shell)
            if operation == "finalize":
                self.assertEqual(kwargs["timeout"], 90)
            return [{"can": {}, "manifest_sha256": "d" * 64}]

        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack, redirect_stdout(io.StringIO()):
            stack.enter_context(patch.object(can_deploy, "validate_prepared", return_value=(Path(folder), spec)))
            stack.enter_context(patch.object(can_deploy.deploy, "command", return_value=self.commit.encode()))
            for name in ("trust_files", "verify_inherited_vendor", "budget"):
                stack.enter_context(patch.object(can_deploy.deploy, name))
            for name, value in (("HOST", "synthetic"), ("SSH", [])):
                stack.enter_context(patch.object(can_deploy.deploy, name, value, create=True))
            for name, value in (("ROOT", Path(folder)), ("NETWORK", True), ("MUTATIONS", True)):
                stack.enter_context(patch.object(can_deploy.guard, name, value))
            for name in ("open_window", "check"):
                stack.enter_context(patch.object(can_deploy.guard, name))
            require = stack.enter_context(patch.object(can_deploy.guard, "require_watchdog"))
            restore = stack.enter_context(patch.object(can_deploy.guard, "restore"))
            retire = stack.enter_context(patch.object(can_deploy.guard, "retire_watchdog"))
            stack.enter_context(patch.object(can_deploy.guard, "public_checks",
                                            return_value={"reachable": {22: False}}))
            stack.enter_context(patch.object(can_deploy, "remote_action", side_effect=action))
            stack.enter_context(patch.object(can_deploy, "served_check"))
            stack.enter_context(patch.object(can, "require_ingest"))
            stack.enter_context(patch.object(can_deploy.time, "sleep"))
            can_deploy.execute(self.commit, self.vidya, self.vidya, "e" * 32,
                               source_identity=True, apc=True)
            self.assertEqual(operations, ["stage", "activate", *["observe"] * 4, "finalize"])
            require.assert_any_call("e" * 32, minimum_remaining=540)
            restore.assert_called_once()
            retire.assert_called_once_with("e" * 32)


class APCLiveReadOnlyAuditTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.database = str(Path(self.directory.name) / "synthetic.sqlite3")
        self.store = SQLiteStore(self.database)
        self.store.open()
        self.addCleanup(self.store.close)
        self.queries = DashboardQueries(self.database, DashboardConfig())

    def evidence(self, tamper=None):
        def http(route):
            data = self.queries.apc_snapshot(parse_qs(urlsplit(route).query))
            if tamper:
                tamper(data)
            return json.dumps(data).encode()

        with patch.object(remote, "connection", side_effect=lambda: nullcontext(self.store.connection)), \
                patch.object(remote, "http_bytes", side_effect=http):
            return can.apc_summary()

    def test_actual_api_remains_empty_without_schema_or_data_changes(self):
        before = "\n".join(self.store.connection.iterdump())
        result = self.evidence()
        self.assertTrue(result["read_only_snapshot_verified"])
        self.assertFalse(result["storage_available"])
        self.assertFalse(result["live_payload_exported"])
        self.assertFalse(result["live_import_performed"])
        self.assertEqual(before, "\n".join(self.store.connection.iterdump()))

    def test_false_availability_and_unverified_aggregation_claims_fail_closed(self):
        for key, value in (("available", True), ("count_semantics", "passenger_total"),
                           ("reset_rule_verified", True), ("device_mapping_verified", True),
                           ("rows", [{"data": {"front_in": 9}}])):
            with self.subTest(key=key), self.assertRaises(AssertionError):
                self.evidence(lambda data: data.update({key: value}))

    def test_read_only_inspection_can_observe_rejected_traffic_without_authorizing_deployment(self):
        class ActivityReadReached(Exception):
            pass

        self.store.record_invalid(b"synthetic", listener="plain", peer_ip="127.0.0.1",
                                  peer_port=41000, error_code="checksum", error_detail="synthetic")
        previous = remote.APP / "releases" / ("live-" + "b" * 40 + "-20261209T000000Z")
        with ExitStack() as stack:
            stack.enter_context(patch.object(remote.os, "geteuid", return_value=0, create=True))
            stack.enter_context(patch.object(remote, "CURRENT", SimpleNamespace(
                is_symlink=lambda: True, resolve=lambda: previous)))
            stack.enter_context(patch.object(remote, "emit"))
            stack.enter_context(patch.object(remote, "deployed_marker", return_value={}))
            stack.enter_context(patch.object(Path, "is_file", return_value=False))
            stack.enter_context(patch.object(Path, "read_bytes", return_value=json.dumps({
                "devices": {"000000000001": {"enabled": True}}}).encode()))
            stack.enter_context(patch.object(remote, "http_bytes", return_value=json.dumps({
                "database": "open", "listeners": ["plain"], "status": "ready"}).encode()))
            stack.enter_context(patch.object(remote, "connection", return_value=nullcontext(self.store.connection)))
            stack.enter_context(patch.object(remote, "db_summary", return_value={}))
            stack.enter_context(patch.object(remote, "active_counts", side_effect=ActivityReadReached))
            with self.assertRaises(ActivityReadReached):
                remote.preflight(Path(self.directory.name), allow_quiet_fleet=True, inspection_only=True)
            stack.enter_context(patch.object(remote, "previous_matches"))
            stack.enter_context(patch.object(remote, "admitted_spec"))
            with self.assertRaisesRegex(AssertionError, "No currently active"):
                remote.preflight(Path(self.directory.name), allow_quiet_fleet=True)


class APCDecoderAdmissionTests(unittest.TestCase):
    setUp = APCAdmissionTests.setUp

    def build(self):
        self.h.trees[self.commit]["jtt808_server/protocol.py"] = b"reviewed APC decoder\n"
        return can.build_apc(
            self.commit, self.vidya, self.vidya, self.h.config(self.vidya), self.previous,
            ancestry_specs=self.ancestors, require_readback=False, binary_decoder=True)

    def test_exact_seven_file_profile_requires_separate_controller_and_vm_opt_in(self):
        spec, archive, payloads = self.build()
        self.assertEqual(set(payloads), {*can.APC_FILES, "jtt808_server/protocol.py"})
        self.assertEqual(spec["release_profile"], "apc-snapshots-decoder-v1")
        self.assertEqual(can.release_type(spec), "apc_snapshots_decoder_v1_overlay")
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as source:
            self.assertEqual(source.getnames(), sorted(payloads))
            for name in source.getnames():
                self.assertEqual(source.extractfile(name).read(), self.h.trees[self.commit][name])
        self.assertIs(remote.admitted_spec(
            spec, can_profile=True, apc=True, binary_decoder=True), spec)
        for flags in ({}, {"can_profile": True}, {"can_profile": True, "apc": True},
                      {"can_profile": True, "binary_decoder": True}):
            with self.subTest(flags=flags), self.assertRaises(AssertionError):
                remote.admitted_spec(spec, **flags)
        with self.assertRaises(AssertionError):
            can.build_apc(self.commit, self.vidya, self.vidya, self.h.config(self.vidya),
                          self.previous, ancestry_specs=self.ancestors, require_readback=False)
        can.validate_ancestry(spec, ancestry_specs=[self.previous, *self.ancestors])
        for path in settings.SERVED:
            self.assertEqual(spec["served_files"][path], self.previous["served_files"][path])
        self.assertEqual(can.additions(spec), can.APC_ADDITIONS)
        for path in ("jtt808_server/service.py", "jtt808_server/storage.py", "jtt808_server/can_signals.py"):
            self.assertEqual(spec["baseline_backend_sha256_lf"][path],
                             can.sha(self.h.trees[self.commit][path]))

    def test_decoder_profile_still_rejects_missing_decoder_or_additional_runtime_changes(self):
        self.build()
        original = deepcopy(self.h.trees)
        for path in ("jtt808_server/service.py", "jtt808_server/storage.py",
                     "jtt808_server/can_signals.py", "config/devices.json", can.OLD_JS):
            self.h.trees[self.commit][path] = b"unexpected\n"
            with self.subTest(path=path), self.assertRaises(AssertionError):
                self.build()
            self.h.trees = deepcopy(original)
        self.h.trees[self.commit]["jtt808_server/protocol.py"] = self.h.trees[self.vidya]["jtt808_server/protocol.py"]
        with self.assertRaises(AssertionError):
            can.build_apc(self.commit, self.vidya, self.vidya, self.h.config(self.vidya),
                          self.previous, ancestry_specs=self.ancestors,
                          require_readback=False, binary_decoder=True)

    def test_decoder_profile_cannot_finalize_without_the_full_apc_audit(self):
        state = {"can_spec": self.build()[0]}
        result = {"can": {"source_identity": {}, "vidya": {}}}
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            (work / "state.json").write_text(json.dumps(state))
            with patch.object(remote, "verify", return_value=result), \
                    patch.object(can.identity_module(), "require_evidence"):
                with self.assertRaisesRegex(AssertionError, "read-only APC audit"):
                    remote.finalize(work)
            self.assertFalse((work / "finalized").exists())

    def test_decoder_manifest_cannot_use_generic_verification_without_its_spec(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            (work / "state.json").write_text(json.dumps({
                "manifest": {"release_type": "apc_snapshots_decoder_v1_overlay"}}))
            with self.assertRaises(AssertionError):
                remote.verify(work)

    def test_controller_carries_decoder_admission_to_remote_stage_and_closes_window(self):
        spec = self.build()[0]
        work = "/var/backups/obu-jtt808/live-dashboard-" + self.commit[:12] + "-20261208T000000Z"

        def action(operation, shell, **kwargs):
            self.assertEqual(operation, "stage")
            self.assertIn("--apc-profile --binary-decoder --authorize-change", shell)
            self.assertEqual(kwargs["timeout"], 300)
            return [{"kind": "preflight", "inherited_vendor_sha256": {}},
                    {"kind": "staged_not_activated", "work": work}]

        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack, redirect_stdout(io.StringIO()):
            validate = stack.enter_context(patch.object(
                can_deploy, "validate_prepared", return_value=(Path(folder), spec)))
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
            stage = stack.enter_context(patch.object(can_deploy, "remote_action", side_effect=action))
            can_deploy.execute(self.commit, self.vidya, self.vidya, "e" * 32,
                               source_identity=True, apc=True, binary_decoder=True, stage_only=True)
            self.assertTrue(validate.call_args.kwargs["binary_decoder"])
            stage.assert_called_once()
            restore.assert_called_once()
            retire.assert_called_once_with("e" * 32)


class APCDecoderServiceTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = test_server.ServerTests.asyncSetUp
    asyncTearDown = test_server.ServerTests.asyncTearDown

    async def test_valid_decoded_apc_is_accepted_and_committed_before_success_ack(self):
        versioned = "00000000000000000001"
        self.service.registry = DeviceRegistry({
            terminal: DeviceRecord(terminal, AUTH_CODE, enabled=True, source_networks=())
            for terminal in (TERMINAL_ID, versioned)
        })
        body = parse_frame(bytes.fromhex((Path(__file__).parent / "data" /
            "chemito-apc-0b19-synthetic.hex").read_text(encoding="ascii"))).body
        for terminal, version in ((TERMINAL_ID, None), (versioned, 1)):
            session = ConnectionSession(terminal_id=terminal, authenticated=True)
            raw = build_frame(0x0B19, terminal, 2, body, protocol_version=version)
            for _ in range(2):
                decision = await self.service._process_frame(raw, session, "plain", "127.0.0.1", 41000)
                response = parse_frame(decision.response)
                self.assertEqual(response.header.protocol_version, version)
                self.assertEqual(response.body, b"\x00\x02\x0b\x19\x00")
                with closing(sqlite3.connect(self.service.config.database_path)) as con:
                    row = con.execute(
                        """SELECT r.raw,r.body,r.accepted,r.error_code,m.name,m.parsed_json
                           FROM raw_frames r JOIN messages m ON m.raw_frame_id=r.id
                           ORDER BY r.id DESC LIMIT 1""").fetchone()
                self.assertEqual(row[:5], (raw, body, 1, None, "chemito_apc_upload"))
                parsed = json.loads(row[5])
                self.assertEqual(parsed["current_passengers"], 25)
                self.assertEqual(parsed["count_semantics"], "unspecified_by_vendor_document")
                self.assertIsNone(parsed["timezone"])
        self.assertEqual(self.service.store.counts()["raw_frames"], 4)
        self.assertIsNone(self.service.store.connection.execute(
            "SELECT name FROM sqlite_master WHERE name='apc_imports'").fetchone())

    async def test_malformed_apc_stays_raw_and_negative_without_breaking_heartbeat(self):
        session = ConnectionSession(terminal_id=TERMINAL_ID, authenticated=True)
        for body, options, expected, error in (
            (b"short", {}, 2, "message_body"),
            (b"short", {"encryption": 1}, 3, "application_encryption_unsupported"),
            (b"short", {"package_total": 1, "package_number": 1}, 3, "subpackaging_unsupported"),
        ):
            raw = build_frame(0x0B19, TERMINAL_ID, 3, body, **options)
            decision = await self.service._process_frame(raw, session, "plain", "127.0.0.1", 41000)
            self.assertEqual(parse_frame(decision.response).body[4], expected)
            row = self.service.store.connection.execute(
                "SELECT raw,body,accepted,error_code FROM raw_frames ORDER BY id DESC LIMIT 1").fetchone()
            self.assertEqual(tuple(row), (raw, body, 0, error))
        decision = await self.service._process_frame(
            build_frame(0x0002, TERMINAL_ID, 4), session, "plain", "127.0.0.1", 41000)
        self.assertEqual(parse_frame(decision.response).body[4], 0)

    async def test_actual_vm_verifier_hashes_apc_html_at_its_real_served_route(self):
        class DashboardAuditReached(Exception):
            pass

        tls = self.service.servers.pop("tls")
        tls.close()
        await tls.wait_closed()
        payloads = {path: (settings.REPO / path).read_bytes()
                    for path in can.APC_DECODER_FILES}
        files = {path: {"sha256": can.sha(data), "bytes": len(data), "git_blob": "f" * 40}
                 for path, data in payloads.items()}
        spec = {
            "commit": "c" * 40, "baseline_commit": "b" * 40, "feature_base": "b" * 40,
            "release_profile": can.APC_DECODER_PROFILE,
            "runtime_changed_files": can.APC_DECODER_FILES, "files": files,
            "archive_sha256": "a" * 64, "archive_bytes": 1,
            "baseline_backend_sha256_lf": {},
            "served_files": {path: {"sha256": "a" * 64, "bytes": 1}
                             for path in {*settings.SERVED, *can.NEW_FILES, *can.APC_ASSETS}},
            "expected_previous_source": "b" * 40, "expected_previous_manifest": "a" * 64,
            "expected_previous_release": "/opt/obu-jtt808/releases/live-" + "b" * 40 + "-20261208T000000Z",
            "derivations": {path: {
                "operation": "preserve-existing-can-navigation", "baseline_sha256": "a" * 64,
                "feature_base_sha256": "a" * 64, "source_sha256": "a" * 64} for path in can.NAV_FILES},
        }
        manifest = {"release_type": can.release_type(spec), "files": files}
        requests = []

        def http(route, port=9110):
            requests.append(route)
            actual = self.service.bound_ports["metrics" if port == 9108 else "dashboard"]
            with urllib.request.urlopen(f"http://127.0.0.1:{actual}" + route, timeout=3) as response:
                return response.read()

        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack, redirect_stdout(io.StringIO()):
            work = Path(folder)
            previous, new = work / "previous", work / "new"
            previous.mkdir()
            new.mkdir()
            for path, data in payloads.items():
                target = new / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            (new / remote.MANIFEST).write_text(json.dumps(manifest))
            old_tree = {path: "a" * 64 for path in payloads if path not in can.APC_ADDITIONS}
            new_tree = {path: value["sha256"] for path, value in files.items()}
            new_tree[remote.MANIFEST] = remote.digest(new / remote.MANIFEST)
            for name, value in (
                ("state.json", {"can_spec": spec, "commit": spec["commit"], "manifest": manifest,
                                "previous_release": str(previous), "new_release": str(new)}),
                ("protected-before.json", {}), ("previous-tree.json", old_tree),
                ("staged-tree.json", new_tree),
            ):
                (work / name).write_text(json.dumps(value))
            (work / "backup.key").touch()
            (work / "rollback.sh").touch()
            stack.enter_context(patch.object(remote, "CURRENT", new))
            stack.enter_context(patch.object(remote, "tree", side_effect=lambda path:
                                            old_tree if path == previous else new_tree))
            stack.enter_context(patch.object(remote, "protected_snapshot", return_value={}))
            stack.enter_context(patch.object(remote.stat, "S_IMODE", side_effect=(0o600, 0o700)))
            stack.enter_context(patch.object(remote, "http_bytes", side_effect=http))
            audit = stack.enter_context(patch.object(remote, "api_summary", side_effect=DashboardAuditReached))
            with self.assertRaises(DashboardAuditReached):
                await asyncio.to_thread(remote.verify, work)
            audit.assert_called_once_with(require_playback=True)
        self.assertIn("/apc", requests)
        self.assertIn("/assets/apc.js", requests)
        self.assertIn("/assets/apc.css", requests)
        self.assertNotIn("/assets/apc.html", requests)


class APCAcceptanceAdmissionTests(unittest.TestCase):
    setUp = APCAdmissionTests.setUp

    def build(self, **flags):
        self.h.trees[self.commit]["jtt808_server/protocol.py"] = b"reviewed APC decoder\n"
        self.h.trees[self.commit]["jtt808_server/service.py"] = b"reviewed APC acceptance\n"
        return can.build_apc(
            self.commit, self.vidya, self.vidya, self.h.config(self.vidya), self.previous,
            ancestry_specs=self.ancestors, require_readback=False,
            **({"binary_decoder": True, "accept_binary": True} | flags))

    def test_acceptance_is_an_exact_eight_file_separately_admitted_profile(self):
        spec, archive, payloads = self.build()
        self.assertEqual(set(payloads), {*can.APC_DECODER_FILES, "jtt808_server/service.py"})
        self.assertEqual(spec["release_profile"], "apc-acceptance-v1")
        self.assertEqual(can.release_type(spec), "apc_acceptance_v1_overlay")
        self.assertIs(remote.admitted_spec(
            spec, can_profile=True, apc=True, binary_decoder=True, accept_binary=True), spec)
        can.validate_ancestry(spec, ancestry_specs=[self.previous, *self.ancestors])
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as source:
            self.assertEqual(source.getnames(), sorted(payloads))
        for flags in ({"accept_binary": False}, {"binary_decoder": False},
                      {"accept_binary": False, "binary_decoder": False}):
            with self.subTest(flags=flags), self.assertRaises(AssertionError):
                self.build(**flags)
        for flags in ({}, {"can_profile": True, "apc": True, "binary_decoder": True},
                      {"can_profile": True, "apc": True, "accept_binary": True}):
            with self.subTest(flags=flags), self.assertRaises(AssertionError):
                remote.admitted_spec(spec, **flags)
        self.h.trees[self.commit]["jtt808_server/storage.py"] = b"unexpected migration\n"
        with self.assertRaises(AssertionError):
            self.build()

    def test_finalization_requires_deployed_socket_evidence(self):
        state = {"can_spec": self.build()[0]}
        result = {"can": {"source_identity": {}, "vidya": {}, "apc": {}}}
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            (work / "state.json").write_text(json.dumps(state))
            with patch.object(remote, "verify", return_value=result), \
                    patch.object(can.identity_module(), "require_evidence"):
                with self.assertRaisesRegex(AssertionError, "socket acceptance evidence"):
                    remote.finalize(work)
            self.assertFalse((work / "finalized").exists())

    def test_controller_carries_acceptance_and_quiet_approval_only_to_exact_stage(self):
        spec = self.build()[0]
        work = "/var/backups/obu-jtt808/live-dashboard-" + self.commit[:12] + "-20261209T000000Z"

        def action(operation, shell, **kwargs):
            self.assertEqual(operation, "stage")
            self.assertIn("--apc-profile --binary-decoder --accept-binary --authorize-change --allow-quiet-fleet", shell)
            return [{"kind": "preflight", "inherited_vendor_sha256": {}},
                    {"kind": "staged_not_activated", "work": work}]

        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack, redirect_stdout(io.StringIO()):
            validate = stack.enter_context(patch.object(
                can_deploy, "validate_prepared", return_value=(Path(folder), spec)))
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
            can_deploy.execute(self.commit, self.vidya, self.vidya, "e" * 32,
                               source_identity=True, apc=True, binary_decoder=True,
                               accept_binary=True, allow_quiet_fleet=True, stage_only=True)
            self.assertTrue(validate.call_args.kwargs["accept_binary"])
            restore.assert_called_once()
            retire.assert_called_once_with("e" * 32)
        with self.assertRaises(AssertionError):
            can_deploy.execute(self.commit, self.vidya, self.vidya, "e" * 32, allow_quiet_fleet=True)


class APCDeployedAcceptanceCheckTests(unittest.TestCase):
    def test_actual_deployed_socket_check_uses_only_a_disposable_database(self):
        def run(*args):
            if args[0] == "systemctl":
                return b"synthetic-service-user\n"
            self.assertEqual(args[:6], ("runuser", "-u", "synthetic-service-user", "--", "/usr/bin/python3", "-B"))
            process = subprocess.run([sys.executable, "-B", *args[6:]],
                                     capture_output=True, timeout=15, cwd=settings.REPO)
            self.assertEqual(process.returncode, 0, process.stderr.decode())
            return process.stdout

        with patch.object(remote, "CURRENT", settings.REPO), patch.object(remote, "run", side_effect=run):
            result = can.apc_acceptance_summary()
        self.assertTrue(result["commit_before_ack_verified"])
        self.assertFalse(result["production_database_written"])

    def test_actual_check_fails_if_the_original_unsupported_behavior_returns(self):
        script = can.APC_ACCEPTANCE_CHECK.replace(
            "asyncio.run(main())",
            "from jtt808_server.service import SUPPORTED_UPLINKS\n"
            "SUPPORTED_UPLINKS.discard(0x0B19)\nasyncio.run(main())")
        process = subprocess.run([sys.executable, "-B", "-c", script, str(settings.REPO)],
                                 capture_output=True, timeout=15, cwd=settings.REPO)
        self.assertNotEqual(process.returncode, 0)
        self.assertNotIn(b'"isolated_socket_acceptance_verified": true', process.stdout)
        self.assertIn(b"AssertionError", process.stderr)


if __name__ == "__main__":
    unittest.main()
