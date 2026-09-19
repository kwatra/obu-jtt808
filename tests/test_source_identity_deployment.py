"""Offline admission, provenance and retained-data rollout checks; never contacts AWS."""
from contextlib import ExitStack, redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from deploy.aws.dashboard import (
    can_deploy, can_release as can, package_release, remote_release as remote,
    settings, source_identity as identity, source_identity_deploy as controller,
)
from jtt808_server.dashboard import DashboardQueries
from jtt808_server.protocol import build_frame, parse_frame, parse_message_body
from tests.test_can_fleet_deployment import History
from tests.test_dashboard import NOW
from tests.test_dashboard_deployment_guards import TemporaryDirectory
from tests.test_source_identity_browser import SourceIdentityFixture


class IdentityHistory(History):
    feature_identity, identity = "8" * 40, "9" * 40

    def __init__(self):
        super().__init__()
        for tree in self.trees.values():
            tree["jtt808_server/storage.py"] = b"inherited storage\n"
        self.trees[self.feature_identity] = self.trees[self.next].copy()
        self.trees[self.identity] = self.trees[self.next].copy()
        for path in can.IDENTITY_FILES:
            self.trees[self.identity][path] = ("identity " + path + "\n").encode()

    def git(self, *args):
        if args == ("rev-parse", "origin/main"):
            return self.identity.encode()
        return super().git(*args)


class SourceIdentityAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.history = IdentityHistory()
        self.git = patch.object(package_release, "git", side_effect=self.history.git).start()
        self.addCleanup(patch.stopall)
        plots, numeric, initial = self.history.specs()
        self.ancestors = [plots, numeric, initial]
        h = self.history
        self.previous = can.build_signals(
            h.next, h.plots, h.docs, h.config(h.plots), plots,
            ancestry_specs=[numeric, initial], require_readback=False)[0]

    def build(self, **kwargs):
        h = self.history
        return can.build_source_identity(
            h.identity, h.next, h.feature_identity, h.config(h.next), self.previous,
            ancestry_specs=self.ancestors, require_readback=False, **kwargs)

    def test_only_exact_three_modified_paths_and_no_runtime_additions_are_admitted(self):
        spec, archive, blobs = self.build()
        self.assertEqual(spec["release_profile"], "source-identity-v1")
        self.assertEqual(spec["runtime_changed_files"], can.IDENTITY_FILES)
        self.assertEqual(set(blobs), set(can.IDENTITY_FILES))
        self.assertEqual(can.additions(spec), set())
        self.assertFalse(can.numeric_profile(spec), "Identity may not use the numeric quiet-fleet bypass")
        self.assertEqual(can.release_type(spec), "source_identity_v1_overlay")
        self.assertIs(remote.admitted_spec(spec, can_profile=True, source_identity=True), spec)
        for args in ({}, {"can_profile": True}, {"source_identity": True}):
            with self.subTest(args=args), self.assertRaises(AssertionError):
                remote.admitted_spec(spec, **args)
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as source:
            self.assertEqual(source.getnames(), can.IDENTITY_FILES)
            for member in source.getmembers():
                self.assertEqual(source.extractfile(member).read(), blobs[member.name])
                self.assertEqual((member.mode, member.mtime), (0o644, 0))
        self.assertEqual(self.build()[1], archive)

    def test_rebuilds_full_two_chart_numeric_initial_chain_and_preserves_old_map(self):
        spec, _, _ = self.build()
        for path in settings.SERVED:
            inherited = can.inherited_asset(self.previous, path, ancestry_specs=self.ancestors)
            self.assertNotIn(b"undeployed", inherited)
            self.assertEqual(spec["served_files"][path], {"sha256": can.sha(inherited), "bytes": len(inherited)})
        for name in ("can.html", "can.css"):
            path = can.PREFIX + name
            previous = self.history.trees[self.history.next][path]
            self.assertEqual(spec["served_files"][path], {"sha256": can.sha(previous), "bytes": len(previous)})
        self.assertEqual(spec["baseline_backend_sha256_lf"]["jtt808_server/storage.py"],
                         can.sha(b"inherited storage\n"))
        for index in range(3):
            old = deepcopy(self.ancestors)
            self.ancestors[index]["archive_sha256"] = "f" * 64
            with self.subTest(ancestor=index), self.assertRaises(AssertionError):
                self.build()
            self.ancestors = old
        self.ancestors.reverse()
        with self.assertRaises(AssertionError):
            self.build()

    def test_no_other_runtime_change_addition_deletion_or_stale_feature_base_is_allowed(self):
        h = self.history
        original = deepcopy(h.trees)
        for path in ("jtt808_server/config.py", "jtt808_server/protocol.py", "jtt808_server/service.py",
                     "config/devices.json", can.OLD_JS, can.PREFIX + "index.html", can.PREFIX + "can.css",
                     "jtt808_server/new_identity.py"):
            h.trees[h.identity][path] = b"unexpected\n"
            with self.subTest(path=path), self.assertRaises(AssertionError):
                self.build()
            h.trees = deepcopy(original)
        for path in can.IDENTITY_FILES:
            for mode in ("missing", "unchanged"):
                if mode == "missing":
                    del h.trees[h.identity][path]
                else:
                    h.trees[h.identity][path] = h.trees[h.next][path]
                with self.subTest(path=path, mode=mode), self.assertRaises(AssertionError):
                    self.build()
                h.trees = deepcopy(original)
        h.trees[h.feature_identity]["jtt808_server/storage.py"] = b"unreviewed pre-feature change\n"
        with self.assertRaises(AssertionError):
            self.build()

    def test_previous_static_and_backend_provenance_are_not_trusted_without_rebuilding(self):
        original = deepcopy(self.previous)
        for target in ("served", "backend", "archive"):
            if target == "served":
                self.previous["served_files"][can.PREFIX + "can.css"]["sha256"] = "e" * 64
            elif target == "backend":
                self.previous["baseline_backend_sha256_lf"]["jtt808_server/storage.py"] = "e" * 64
            else:
                self.previous["archive_sha256"] = "e" * 64
            with self.subTest(target=target), self.assertRaises(AssertionError):
                self.build()
            self.previous = deepcopy(original)

    def test_prepared_settings_helpers_ancestry_assets_and_source_identity_browser_are_immutable(self):
        h = self.history
        fake_blob = lambda commit, path: h.git("show", commit + ":" + path) if path in h.trees[commit] else b"frozen helper\n"
        config = {**h.config(h.next), "reviewedFirewall": ["synthetic"]}
        evidence = {"actual_can_browser": True, "numeric_signal_browser": True,
                    "fleet_browser": True, "source_identity_browser": True, "source_scoped_map_browser": True}
        with TemporaryDirectory() as folder, patch.object(settings, "STATE", Path(folder)), \
                patch.object(can_deploy.deploy, "CONFIG", config), \
                patch.object(controller, "pin_sources"), \
                patch.object(controller, "identity_test_count", return_value=11), \
                patch.object(controller, "run_identity_tests", return_value={"tests_run": 11, "failures": 0, "skipped": 0}), \
                patch.object(can_deploy, "git_blob", side_effect=fake_blob), \
                patch.object(can_deploy.deploy, "command", return_value=b"tests/dashboard_old.js\n"), \
                patch.object(can_deploy.deploy, "run_browser", return_value={"browser_errors": 0}), \
                patch.object(can_deploy, "can_browser", return_value=evidence) as browser, \
                redirect_stdout(io.StringIO()):
            inputs = {"previous_spec": self.previous, "ancestry_specs": self.ancestors, "source_identity": True}
            can_deploy.prepare(h.identity, h.next, h.feature_identity, published=False, **inputs)
            root = can_deploy.artifact_root(h.identity, source_identity=True)
            browser.assert_called_once_with(root / "assets", h.identity, signals=True, plots=True, identity=True)
            self.assertEqual((root / "helpers" / "source_identity.py").read_bytes(), b"frozen helper\n")
            proof = {"base": h.next, "files": json.loads((root / "spec.json").read_text())["files"]}
            with patch.object(package_release, "readback", return_value=proof):
                can_deploy.validate_prepared(h.identity, h.next, h.feature_identity, **inputs)
                config["reviewedFirewall"] = ["drift"]
                with self.assertRaisesRegex(AssertionError, "settings"):
                    can_deploy.validate_prepared(h.identity, h.next, h.feature_identity, **inputs)
                config["reviewedFirewall"] = ["synthetic"]
                for target in ("helpers/source_identity.py", "ancestor-can-specs.json", "assets/can.css"):
                    original = (root / target).read_bytes()
                    (root / target).write_bytes(b"drift")
                    with self.subTest(target=target), self.assertRaises((AssertionError, ValueError)):
                        can_deploy.validate_prepared(h.identity, h.next, h.feature_identity, **inputs)
                    (root / target).write_bytes(original)
                receipt_path = root / "preparation.json"
                receipt = json.loads(receipt_path.read_text())
                receipt["can"]["source_identity_browser"] = False
                receipt_path.write_text(json.dumps(receipt))
                with self.assertRaises(AssertionError):
                    can_deploy.validate_prepared(h.identity, h.next, h.feature_identity, **inputs)
            with self.assertRaisesRegex(AssertionError, "immutable"):
                can_deploy.prepare(h.identity, h.next, h.feature_identity, published=False, **inputs)

    def test_ordinary_can_admission_is_not_relaxed_by_identity_profile(self):
        with self.assertRaises(AssertionError):
            can.build_signals(self.history.identity, self.history.next, self.history.feature_identity,
                              self.history.config(self.history.next), self.previous,
                              ancestry_specs=self.ancestors, require_readback=False)
        for spec in [self.previous, *self.ancestors]:
            remote.admitted_spec(spec, can_profile=True)
            with self.assertRaises(AssertionError):
                remote.admitted_spec(spec, can_profile=True, source_identity=True)

    def test_missing_identity_spec_cannot_fall_back_to_default_verification(self):
        with TemporaryDirectory() as folder:
            work = Path(folder)
            (work / "state.json").write_text(json.dumps({"manifest": {"release_type": "source_identity_v1_overlay"}}))
            with self.assertRaises(AssertionError):
                remote.verify(work)

    def test_browser_admission_requires_all_seven_suites_without_skips(self):
        with patch.object(Path, "read_bytes", return_value=b"frozen\n"), \
                patch.object(can_deploy, "git_blob", return_value=b"frozen\n"), \
                patch.object(settings, "browser", return_value="synthetic-browser"), \
                patch.object(can_deploy.deploy, "command", return_value=b"") as command:
            result = can_deploy.can_browser(Path("assets"), self.history.identity,
                                            signals=True, plots=True, identity=True)
            script = command.call_args.args[0][-1]
            self.assertIn("result.testsRun==7", script)
            self.assertIn("not result.skipped", script)
            self.assertIn("tests.test_source_identity_browser.SourceIdentityBrowserTests", script)
            self.assertIn("tests.test_source_bus_browser.SourceBusBrowserTests", script)
            self.assertEqual(command.call_args.kwargs["env"]["JTT808_TEST_BROWSER"], "synthetic-browser")
            self.assertTrue(result["source_identity_browser"])
            self.assertTrue(result["source_scoped_map_browser"])

    def test_identity_unit_admission_runs_all_eleven_frozen_cases_without_skips(self):
        with patch.object(controller, "pin_sources") as pinned, \
                patch.object(controller, "identity_test_count", return_value=11), \
                patch.object(can_deploy.deploy, "command", return_value=b'{"tests_run":11,"failures":0,"skipped":0}') as command:
            self.assertEqual(controller.run_identity_tests(self.history.identity),
                             {"tests_run": 11, "failures": 0, "skipped": 0})
            pinned.assert_called_once_with(self.history.identity)
            script = command.call_args.args[0][-1]
            self.assertIn("tests.test_source_bus_identity.SourceBusIdentityTests", script)
            self.assertIn("result.testsRun==11 and not result.skipped", script)

    def test_unit_count_is_derived_from_the_frozen_class_including_added_cases(self):
        for count in (11, 12, 13):
            source = "class SourceBusIdentityTests:\n" + "".join(
                f"    def test_case_{index}(self): pass\n" for index in range(count))
            with patch.object(can_deploy, "git_blob", return_value=source.encode()) as blob:
                self.assertEqual(controller.identity_test_count(self.history.identity), count)
                blob.assert_called_once_with(self.history.identity, "tests/test_source_bus_identity.py")
        with patch.object(can_deploy, "git_blob", return_value=b"class SourceBusIdentityTests: pass\n"):
            with self.assertRaisesRegex(AssertionError, "coverage"):
                controller.identity_test_count(self.history.identity)

    def test_frozen_dependency_pin_covers_complete_tests_and_simulator_imports(self):
        paths = ["tests/test_source_bus_browser.py", "tests/test_source_bus_identity.py",
                 "tests/test_can_protocol.py", "tests/test_dashboard_viewport_browser.py",
                 "tests/source_bus_browser.js", "jtt808_simulator/client.py",
                 "jtt808_simulator/config.py", "jtt808_server/storage.py"]
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w") as archive:
            for path in paths:
                data = ("frozen " + path + "\n").encode()
                member = tarfile.TarInfo(path)
                member.size = len(data)
                archive.addfile(member, io.BytesIO(data))
        with TemporaryDirectory() as folder, patch.object(settings, "REPO", Path(folder)), \
                patch.object(package_release, "git", return_value=buffer.getvalue()) as git:
            for path in paths:
                file = Path(folder) / path
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(("frozen " + path + "\n").encode())
            controller.pin_sources(self.history.identity)
            self.assertIn("jtt808_simulator", git.call_args.args)
            self.assertIn("tests", git.call_args.args)
            for path in paths:
                file = Path(folder) / path
                expected = file.read_bytes()
                file.write_bytes(b"uncommitted dependency")
                with self.subTest(path=path), self.assertRaisesRegex(AssertionError, "differs from frozen"):
                    controller.pin_sources(self.history.identity)
                file.write_bytes(expected)

    def test_source_candidate_uses_actual_service_identity_and_preserves_all_map_bytes(self):
        spec = self.build()[0]
        with TemporaryDirectory() as folder:
            prior, new = Path(folder) / "prior", Path(folder) / "new"
            for tree in (prior, new):
                (tree / can.PREFIX).mkdir(parents=True)
                for path in set(settings.SERVED):
                    blob = can.inherited_asset(self.previous, path, ancestry_specs=self.ancestors)
                    (tree / path).write_bytes(blob)
            with patch.object(remote, "run", side_effect=[b"User=service-user\nGroup=service-group\n", b""]) as run:
                can.candidate(new, prior, spec)
                arguments = run.call_args.args
                self.assertIn("--uid=service-user", arguments)
                self.assertIn("--gid=service-group", arguments)
                self.assertIn("--property=EnvironmentFile=/etc/obu-jtt808/server.env", arguments)
                self.assertIn("--property=Environment=PYTHONDONTWRITEBYTECODE=1", arguments)
                self.assertEqual(arguments[-1], "--check-config")
            (new / can.OLD_JS).write_bytes(b"active-only map")
            with self.assertRaises(AssertionError):
                can.candidate(new, prior, spec)

    def test_controller_keeps_independent_guards_source_readback_and_rollback_on_failure(self):
        spec = self.build()[0]
        h = self.history
        work = "/var/backups/obu-jtt808/live-dashboard-" + h.identity[:12] + "-20260919T120000Z"
        for fail in (False, True):
            calls = []
            def remote_call(command, **kwargs):
                calls.append(command)
                if " stage " in command:
                    return [{"kind": "staged_not_activated", "work": work},
                            {"kind": "preflight", "inherited_vendor_sha256": {}}]
                if " verify " in command and fail:
                    raise RuntimeError("synthetic failed verification")
                return [{"can": {"source_identity": {}}, "manifest_sha256": "d" * 64}]
            with TemporaryDirectory() as folder, ExitStack() as stack, redirect_stdout(io.StringIO()):
                root = Path(folder)
                validation = stack.enter_context(patch.object(can_deploy, "validate_prepared", return_value=(root, spec)))
                stack.enter_context(patch.object(can_deploy, "served_check"))
                stack.enter_context(patch.object(can, "require_ingest"))
                for name in ("trust_files", "budget", "verify_inherited_vendor"):
                    stack.enter_context(patch.object(can_deploy.deploy, name))
                stack.enter_context(patch.object(can_deploy.deploy, "ingest_observed", side_effect=AssertionError("legacy gate used")))
                command = stack.enter_context(patch.object(can_deploy.deploy, "command", return_value=h.identity.encode()))
                stack.enter_context(patch.object(can_deploy.deploy, "HOST", "synthetic"))
                stack.enter_context(patch.object(can_deploy.deploy, "SSH", []))
                stack.enter_context(patch.object(can_deploy.deploy, "remote", side_effect=remote_call))
                stack.enter_context(patch.object(can_deploy.time, "sleep"))
                stack.enter_context(patch.object(can_deploy.guard, "ROOT", root))
                stack.enter_context(patch.object(can_deploy.guard, "NETWORK", True))
                stack.enter_context(patch.object(can_deploy.guard, "MUTATIONS", True))
                guard_mocks = {name: stack.enter_context(patch.object(can_deploy.guard, name))
                               for name in ("open_window", "require_watchdog", "check", "restore", "retire_watchdog")}
                stack.enter_context(patch.object(can_deploy.guard, "public_checks", return_value={"reachable": {22: False}}))
                if fail:
                    with self.assertRaisesRegex(RuntimeError, "synthetic"):
                        can_deploy.execute(h.identity, h.next, h.feature_identity, "a" * 32, source_identity=True)
                else:
                    can_deploy.execute(h.identity, h.next, h.feature_identity, "a" * 32, source_identity=True)
                    self.assertEqual(sum(" verify " in call for call in calls), 4)
                    self.assertTrue((root / "can-finalized.json").is_file())
                self.assertTrue(validation.call_args.kwargs["source_identity"])
                self.assertIn("--source-identity-profile", calls[0])
                self.assertNotIn("--historical-data", calls[0])
                commands = [call.args[0] for call in command.call_args_list]
                self.assertEqual(sum(argv[0] == "gh" for argv in commands), 1 if fail else 2)
                upload = next(argv for argv in commands if argv[0] == "scp")
                self.assertTrue(any("source_identity.py" in arg for arg in upload))
                self.assertEqual(any("rollback.sh" in " ".join(argv) for argv in commands), fail)
                guard_mocks["open_window"].assert_called_once_with("a" * 32)
                guard_mocks["restore"].assert_called_once()
                guard_mocks["retire_watchdog"].assert_called_once_with("a" * 32)
                self.assertTrue((root / "can-firewall-final.json").is_file())

    def test_remote_helpers_import_standalone_without_controller_or_settings(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("can_release.py", "remote_release.py", "source_identity.py"):
                (root / name).write_bytes((settings.CODE / name).read_bytes())
            result = subprocess.run(
                [sys.executable, "-c", "import can_release, remote_release, source_identity; "
                 "assert can_release.identity_module() is source_identity; "
                 "assert source_identity.remote_module() is remote_release"],
                cwd=root, capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_controller_help_is_local_only_and_has_no_quiet_or_unknown_enrollment_switch(self):
        result = subprocess.run([sys.executable, str(settings.CODE / "source_identity_deploy.py"), "--help"],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("--previous-can-spec", result.stdout)
        self.assertNotIn("--historical-data", result.stdout)
        self.assertNotIn("--allow-quiet-fleet", result.stdout)
        self.assertNotIn("--allow-unknown", result.stdout)


class SourceIdentityEvidenceTests(SourceIdentityFixture):
    def setUp(self):
        super().setUp()
        self.queries = DashboardQueries(str(self.path), self.config)
        self.queries_seen = []
        self.mutate = None
        real_connection = remote.connection
        patch.object(remote, "connection", side_effect=lambda: real_connection(self.path)).start()
        patch.object(remote, "http_bytes", side_effect=self.http).start()
        self.addCleanup(patch.stopall)

    def http(self, url, port=9110):
        parsed = urlsplit(url)
        query = parse_qs(parsed.query)
        self.queries_seen.append((parsed.path, query))
        if parsed.path == "/api/dashboard":
            data = self.queries.snapshot(query, self.metrics, self.readiness, now=NOW)
        elif parsed.path == "/api/can":
            data = self.queries.can_snapshot(query, now=NOW)
        elif parsed.path == "/api/logs":
            data = self.queries.event_log(query)
        else:
            raise AssertionError(parsed.path)
        if self.mutate:
            self.mutate(parsed.path, query, data)
        return json.dumps(data).encode()

    def test_actual_retained_location_can_log_activity_filters_match_independent_raw_sources_without_writes(self):
        before = "\n".join(self.store.connection.iterdump())
        with remote.connection() as con:
            groups = identity.retained_groups(con)
        result = identity.retained_api_summary(groups)
        self.assertEqual(result["source_groups"], 2)
        self.assertTrue(result["inventory_split_verified"])
        self.assertEqual([row["location_reports"] for row in result["groups"]], [2, 2])
        self.assertEqual([row["retained_can_uploads"] for row in result["groups"]], [2, 2])
        self.assertNotIn("192.0.2.", json.dumps(result))
        self.assertEqual(before, "\n".join(self.store.connection.iterdump()))
        self.assertTrue(any(query.get("terminal_id") == [self.ids[0]] for _, query in self.queries_seen))

    def remove_synthetic_zero_can(self, source=None):
        clause = "terminal_id=? AND message_id=1797" + (" AND peer_ip=?" if source else "")
        parameters = ("0" * 12, source) if source else ("0" * 12,)
        self.store.connection.execute(
            "DELETE FROM messages WHERE raw_frame_id IN (SELECT id FROM raw_frames WHERE " + clause + ")",
            parameters)
        self.store.connection.execute("DELETE FROM raw_frames WHERE " + clause, parameters)
        self.store.connection.commit()

    def test_zero_can_absence_and_registration_only_group_are_legitimate_without_borrowing_known_can(self):
        self.remove_synthetic_zero_can()
        registration = parse_frame(build_frame(256, "0" * 12, 123, bytes(37)))
        self.store.record_message(registration, parse_message_body(registration), listener="plain",
                                  peer_ip="192.0.2.14", peer_port=41000, accepted=True,
                                  message_name="terminal_registration")
        before = "\n".join(self.store.connection.iterdump())
        with remote.connection() as con:
            self.assertGreater(con.execute(
                "SELECT COUNT(*) FROM raw_frames WHERE message_id=1797 AND terminal_id=?",
                (self.ids[-1],)).fetchone()[0], 0, "Known buses still supply retained CAN")
            groups = identity.retained_groups(con)
        self.assertEqual([group["locations"] for group in groups], [2, 2, 0])
        self.assertEqual([group["can_uploads"] for group in groups], [0, 0, 0])
        result = identity.retained_api_summary(groups)
        self.assertEqual(result["source_groups"], 3)
        self.assertTrue(all(row["can_absence_verified"] for row in result["groups"]))
        self.assertTrue(all(row["recorded_source_filters_verified"] for row in result["groups"]))
        self.assertEqual(before, "\n".join(self.store.connection.iterdump()))

    def test_exact_22_source_inventory_preserves_3_authenticated_location_and_19_rejected_groups(self):
        self.remove_synthetic_zero_can()
        body = bytes(self.store.connection.execute(
            "SELECT body FROM raw_frames WHERE terminal_id=? AND message_id=512 LIMIT 1",
            ("0" * 12,)).fetchone()[0])
        serial = 1000
        def record(terminal, source, message_id, body, accepted):
            nonlocal serial
            serial += 1
            message = parse_frame(build_frame(message_id, terminal, serial, body))
            self.store.record_message(message, parse_message_body(message), listener="plain",
                                      peer_ip=source, peer_port=41000, accepted=accepted,
                                      message_name="synthetic",
                                      error_code=None if accepted else "device_not_allowed")
        for source, extra_locations in (("192.0.2.11", 212), ("192.0.2.12", 212), ("192.0.2.13", 215)):
            record("0" * 12, source, 258, b"synthetic-test-token", True)
            for _ in range(extra_locations):
                record("0" * 12, source, 512, body, True)
        for index in range(1, 20):
            record("0" * 12, f"198.51.100.{index}", 256, bytes(37), False)
        for index in range(124, 129):
            record(f"{index:012d}", "203.0.113.7", 2, b"", True)
        self.store.connection.execute("UPDATE raw_frames SET received_at=?", (NOW.isoformat(),))
        self.store.connection.execute("UPDATE locations SET first_received_at=?", (NOW.isoformat(),))
        self.store.connection.commit()
        before = "\n".join(self.store.connection.iterdump())
        with remote.connection() as con:
            groups = identity.retained_groups(con)
        self.assertEqual(len(groups), 22)
        self.assertEqual(sum(group["accepted_authentications"] > 0 for group in groups), 3)
        self.assertEqual(sum(group["accepted_location_frames"] for group in groups), 643)
        result = identity.retained_api_summary(groups)
        self.assertEqual(result["source_groups"], 22)
        self.assertEqual(result["total_bus_inventory"], 28)
        self.assertEqual(result["historically_authenticated_source_groups"], 3)
        self.assertEqual(result["location_bearing_source_groups"], 3)
        self.assertEqual(result["rejection_only_source_groups"], 19)
        self.assertEqual(result["accepted_location_frames"], 643)
        self.assertEqual(len(result["groups"]), 22, "Every source receives full checks, not a truncated sample")
        self.assertTrue(all(row["can_absence_verified"] for row in result["groups"]))
        self.assertTrue(all(not row["historical_authentication_observed"] for row in result["groups"]
                            if row["rejection_only"]))
        selected_log_sources = {query["terminal_id"][0] for route, query in self.queries_seen if route == "/api/logs"}
        self.assertEqual(selected_log_sources, {group["bus_key"] for group in groups})
        self.assertEqual(before, "\n".join(self.store.connection.iterdump()))

    def test_total_inventory_bounds_fail_with_actual_counts_instead_of_truncating_sources(self):
        added = 0
        for total in (51, 101):
            while added < total - 3:
                added += 1
                message = parse_frame(build_frame(2, f"{1000 + added:012d}", added))
                self.store.record_message(message, {}, listener="plain", peer_ip="203.0.113.1",
                                          peer_port=40000, accepted=False, message_name="heartbeat")
            with remote.connection() as con, self.subTest(total=total), self.assertRaisesRegex(
                    AssertionError, f"zero_source_groups=2, total_bus_inventory={total}, "
                                    "activity_replay_limit=50, can_inventory_limit=100"):
                identity.retained_groups(con)

    def test_multiple_contact_pairs_cannot_replace_two_location_bearing_pairs_for_same_zero_id(self):
        self.store.connection.execute("""
            DELETE FROM locations WHERE raw_frame_id IN
            (SELECT id FROM raw_frames WHERE peer_ip='192.0.2.12' AND message_id=512)
        """)
        self.store.connection.execute("""
            UPDATE raw_frames SET accepted=0 WHERE peer_ip='192.0.2.12' AND message_id=512
        """)
        self.store.connection.commit()
        with remote.connection() as con, self.assertRaisesRegex(
                AssertionError, "two location-bearing source pairs.*location_source_groups=1, zero_source_groups=2"):
            identity.retained_groups(con)

    def test_mixed_sources_validate_absence_and_retained_can_independently(self):
        self.remove_synthetic_zero_can("192.0.2.11")
        with remote.connection() as con:
            groups = identity.retained_groups(con)
        result = identity.retained_api_summary(groups)
        self.assertEqual([row["retained_can_uploads"] for row in result["groups"]], [0, 2])
        self.assertEqual([row["can_absence_verified"] for row in result["groups"]], [True, False])
        self.assertGreater(result["groups"][1]["history_scanned_uploads"], 0)

    def test_absent_zero_can_rejects_invented_counts_history_and_continuation(self):
        self.remove_synthetic_zero_can()
        with remote.connection() as con:
            groups = identity.retained_groups(con)
            raw_id = con.execute(
                "SELECT id FROM raw_frames WHERE terminal_id=? AND peer_ip=? LIMIT 1",
                ("0" * 12, "192.0.2.11")).fetchone()[0]
        row = {"terminal_id": self.ids[0], "bus_key": self.ids[0], "wire_terminal_id": "0" * 12,
               "identity_basis": "source_ip_and_terminal", "raw_frame_id": raw_id}
        mutations = (
            lambda data: data["counts"].update(received=1),
            lambda data: data["counts"].update(rejected=1),
            lambda data: data["history"].update(scanned_uploads=1),
            lambda data: data["history"].update(decode_errors=1),
            lambda data: data["history"].update(has_more=True),
            lambda data: data["pagination"].update(has_more=True),
            lambda data: data["history"].update(next_before_id=1),
            lambda data: data["pagination"].update(next_before_id=1),
            lambda data: data["uploads"].append(dict(row)),
            lambda data: data["history"]["readings"].append({"upload": dict(row)}),
            lambda data: data["history"]["series"].append({**row, "points": [[raw_id]]}),
        )
        for mutation in mutations:
            self.mutate = lambda route, query, data: (
                mutation(data) if route == "/api/can" and "terminal_id" in query else None)
            with self.subTest(mutation=mutations.index(mutation)), self.assertRaises(AssertionError):
                identity.retained_api_summary(groups)

    def test_canonical_ipv4_ipv6_and_known_ids_use_independent_source_oracle(self):
        self.assertEqual(identity.source_key("0" * 12, "::ffff:192.0.2.11"), self.ids[0])
        self.assertEqual(identity.source_key("0" * 20, "2001:0db8::11"), "0" * 20 + "@2001:db8::11")
        self.assertEqual(identity.source_key("000000000123", "192.0.2.11"), "000000000123")
        with self.assertRaises(ValueError):
            identity.source_key("0" * 12, "not-an-ip")

    def test_retained_legacy_cross_source_duplicates_are_verified_without_rewriting_old_rows(self):
        self.store.connection.execute("""
            DELETE FROM locations WHERE raw_frame_id IN
            (SELECT id FROM raw_frames WHERE peer_ip='192.0.2.12' AND message_id=512)
        """)
        self.store.connection.execute("""
            UPDATE raw_frames SET duplicate=1 WHERE peer_ip='192.0.2.12' AND message_id=512
        """)
        self.store.connection.commit()
        before = "\n".join(self.store.connection.iterdump())
        with remote.connection() as con:
            result = identity.retained_api_summary(identity.retained_groups(con))
        self.assertEqual([row["location_reports"] for row in result["groups"]], [2, 2])
        self.assertEqual(before, "\n".join(self.store.connection.iterdump()))

    def test_wrong_source_arrival_missing_metadata_merged_inventory_and_bad_activity_fail_closed(self):
        with remote.connection() as con:
            groups = identity.retained_groups(con)
        wrong_raw = self.store.connection.execute(
            "SELECT id FROM raw_frames WHERE peer_ip='192.0.2.12' AND message_id=1797 LIMIT 1").fetchone()[0]
        def wrong_source(route, query, data):
            if route == "/api/can" and query.get("terminal_id") == [self.ids[0]]:
                data["uploads"][0]["raw_frame_id"] = wrong_raw
        def metadata(route, query, data):
            if route == "/api/logs":
                data["entries"][0]["bus_key"] = self.ids[1]
        def inventory(route, query, data):
            if "fleet" in query:
                data["observed_buses"].append({"terminal_id": "0" * 12})
        def activity(route, query, data):
            if route == "/api/dashboard" and "terminal_id" in query:
                data["activity"]["receive"]["bins"] = [["2026-08-27T11:50:00Z", 2]]
        for mutation in (wrong_source, metadata, inventory, activity):
            self.mutate = mutation
            with self.subTest(mutation=mutation.__name__), self.assertRaises(AssertionError):
                identity.retained_api_summary(groups)

    def test_revoked_enrollment_is_required_for_both_zero_widths_and_scoped_records(self):
        identity.require_revoked({"000000000123": {}, "0" * 12: {"enabled": False}})
        for terminal in ("0" * 12, "0" * 20, self.ids[0]):
            for enabled in (None, True, "true"):
                with self.subTest(terminal=terminal, enabled=enabled), self.assertRaises(AssertionError):
                    identity.require_revoked({terminal: {"enabled": enabled}})

    def test_summary_retains_own_post_restart_fence_and_refuses_new_zero_acceptance(self):
        with remote.connection() as con:
            groups = identity.retained_groups(con)
            fence = con.execute("SELECT MAX(id) FROM raw_frames").fetchone()[0]
        baseline = {"groups": groups, "raw_fence": fence, "zero_enrollment_revoked": True,
                    "known_targets": [{"terminal_id": self.ids[-1], "required_message_ids": [512, 1797]}]}
        work = self.path.parent
        (work / "source-identity-baseline.json").write_text(json.dumps(baseline))
        state = {"backup": {"database": {"raw_max": 0}},
                 "post_restart_baseline": {"database": {"raw_max": fence}}}
        original_read = Path.read_bytes
        registry = Path("/etc/obu-jtt808/devices.json")
        with patch.object(Path, "read_bytes", autospec=True, side_effect=lambda path:
                          b'{"devices":{"000000000123":{"enabled":true}}}' if path == registry else original_read(path)):
            report = identity.summary(work, state)["source_identity"]
            self.assertEqual(report["fence_raw_id"], fence)
            self.assertEqual(report["known_targets"][0]["new_accepted"], 0,
                             "Old accepted frames cannot satisfy the per-known-terminal fence")
            with self.assertRaisesRegex(AssertionError, "did not resume"):
                identity.require_evidence(report)
            self.store.connection.execute("""
                INSERT INTO raw_frames(received_at,listener,peer_ip,peer_port,terminal_id,message_id,
                                       valid,accepted,duplicate,raw)
                VALUES ('2026-08-27T12:00:00Z','plain','192.0.2.11',40000,?,2,1,1,0,X'')
            """, ("0" * 12,))
            self.store.connection.commit()
            with self.assertRaisesRegex(AssertionError, "became accepted"):
                identity.summary(work, state)

    def test_every_previously_active_known_terminal_and_message_class_must_resume(self):
        with remote.connection() as con:
            retained = identity.retained_api_summary(identity.retained_groups(con))
        value = {"profile": can.IDENTITY_PROFILE, "retained": retained,
                 "zero_enrollment_revoked": True, "new_accepted_zero_frames": 0,
                 "zero_live_traffic_required": False, "physical_ingest_continuity_verified": False,
                 "live_payload_exported": False, "known_targets_required": 2,
                 "known_targets": [{"terminal_id": "000000000123", "new_accepted": 2,
                                    "required_message_ids": [512, 1797],
                                    "new_accepted_by_message": {"512": 1, "1797": 1}},
                                   {"terminal_id": "000000000456", "new_accepted": 1,
                                    "required_message_ids": [], "new_accepted_by_message": {"2": 1}}]}
        can.require_ingest({"can": {"source_identity": value}})
        for mutate in (lambda x: x["known_targets"][1].update(new_accepted=0),
                       lambda x: x["known_targets"][0]["new_accepted_by_message"].update({"1797": 0}),
                       lambda x: x["known_targets"].pop(),
                       lambda x: x.update(zero_enrollment_revoked=False),
                       lambda x: x.update(new_accepted_zero_frames=1),
                       lambda x: x.update(physical_ingest_continuity_verified=True),
                       lambda x: x["retained"].update(source_groups=1)):
            bad = deepcopy(value)
            mutate(bad)
            with self.subTest(mutation=mutate), self.assertRaises(AssertionError):
                can.require_ingest({"can": {"source_identity": bad}})
        value.update(known_targets=[], known_targets_required=0)
        identity.require_evidence(value)


if __name__ == "__main__":
    unittest.main()
