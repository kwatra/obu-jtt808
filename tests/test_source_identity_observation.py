"""Bounded identity observations without weakening final preservation/source audits."""
from contextlib import ExitStack, closing, contextmanager, redirect_stdout
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from deploy.aws.dashboard import can_deploy, can_release as can, remote_release as remote, source_identity as identity
from jtt808_server.protocol import parse_frame, parse_message_body
from tests.test_dashboard_deployment_guards import TemporaryDirectory
from tests import test_source_identity_deployment as fixtures


class IdentityObservationEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.SourceIdentityEvidenceTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    @contextmanager
    def baseline(self):
        f = self.fixture
        with remote.connection() as con:
            groups = identity.retained_groups(con)
            fence = con.execute("SELECT MAX(id) FROM raw_frames").fetchone()[0]
            arrivals = con.execute(
                "SELECT raw FROM raw_frames WHERE terminal_id=? AND message_id IN (512,1797) "
                "GROUP BY message_id", (f.ids[-1],)).fetchall()
        for raw, in arrivals:
            message = parse_frame(raw)
            f.store.record_message(message, parse_message_body(message), listener="plain",
                                   peer_ip="192.0.2.13", peer_port=41000, accepted=True, message_name="synthetic")
        work = f.path.parent
        (work / "source-identity-baseline.json").write_text(json.dumps({
            "groups": groups, "raw_fence": fence, "zero_enrollment_revoked": True,
            "known_targets": [{"terminal_id": f.ids[-1], "required_message_ids": [512, 1797]}],
        }))
        original = Path.read_bytes
        registry = Path("/etc/obu-jtt808/devices.json")
        with patch.object(Path, "read_bytes", autospec=True, side_effect=lambda path:
                          b'{"devices":{"000000000123":{"enabled":true}}}' if path == registry else original(path)):
            yield work, {"backup": {"database": {"raw_max": 0}},
                         "post_restart_baseline": {"database": {"raw_max": fence}}}

    def test_all_22_sources_remain_checked_but_observations_make_no_api_requests(self):
        f = self.fixture
        f.test_exact_22_source_inventory_preserves_3_authenticated_location_and_19_rejected_groups()
        with self.baseline() as (work, state):
            before = "\n".join(f.store.connection.iterdump())
            f.queries_seen.clear()
            with patch.object(identity, "retained_api_summary", side_effect=AssertionError("Repeated deep audit")):
                value = identity.summary(work, state, observation_only=True)["source_identity"]
            self.assertEqual(f.queries_seen, [])
            self.assertNotIn("retained", value)
            self.assertEqual(value["known_targets"][0]["new_accepted"], 2)
            can.require_ingest({"can": {"source_identity": value}})
            with self.assertRaisesRegex(AssertionError, "Full retained-source"):
                identity.require_evidence(value)
            full = identity.summary(work, state)["source_identity"]
            identity.require_evidence(full)
            self.assertEqual(full["retained"]["source_groups"], 22)
            self.assertEqual(full["retained"]["total_bus_inventory"], 28)
            self.assertTrue(all(row["can_absence_verified"] for row in full["retained"]["groups"]))
            self.assertEqual(len(f.queries_seen), 69, "22*3 source requests, two inventories, one known terminal")
            self.assertEqual(before, "\n".join(f.store.connection.iterdump()))

    def test_observations_keep_revocation_and_each_known_message_class_gate(self):
        with self.baseline() as (work, state):
            good = identity.summary(work, state, observation_only=True)["source_identity"]
            for mutate in (lambda row: row.update(zero_enrollment_revoked=False),
                           lambda row: row.update(new_accepted_zero_frames=1),
                           lambda row: row["known_targets"][0].update(new_accepted=0),
                           lambda row: row["known_targets"][0]["new_accepted_by_message"].update({"1797": 0}),
                           lambda row: row["known_targets"].clear(),
                           lambda row: row.update(retained={})):
                bad = deepcopy(good)
                mutate(bad)
                with self.subTest(mutation=mutate), self.assertRaises(AssertionError):
                    identity.require_observation(bad)
            f = self.fixture
            raw = f.store.connection.execute(
                "SELECT raw FROM raw_frames WHERE terminal_id=? LIMIT 1", ("0" * 12,)).fetchone()[0]
            message = parse_frame(raw)
            f.store.record_message(message, parse_message_body(message), listener="plain",
                                   peer_ip="192.0.2.11", peer_port=41000, accepted=True, message_name="synthetic")
            with self.assertRaisesRegex(AssertionError, "became accepted"):
                identity.summary(work, state, observation_only=True)

    @contextmanager
    def remote_state(self):
        with self.baseline() as (work, initial), ExitStack() as stack:
            old, new = work / "old-release", work / "new-release"
            blob = b"synthetic asset"
            digest = hashlib.sha256(blob).hexdigest()
            files = {name: {"sha256": digest, "bytes": len(blob)} for name in can.IDENTITY_FILES}
            manifest = {"files": files, "release_type": "source_identity_v1_overlay",
                        "preserved_location_javascript_sha256": digest}
            prior = {name: {"sha256": "old"} for name in [*files, can.OLD_JS, remote.MANIFEST]}
            staged = {**prior, **{name: info for name, info in files.items()},
                      remote.MANIFEST: {"sha256": "new"}}
            with remote.connection() as con:
                database = remote.db_summary(con)
                active = remote.active_counts(con, [self.fixture.ids[-1]])
            post = {"database": {**database, **initial["post_restart_baseline"]["database"]},
                    "currently_active_approved_ingest": active, "approved_fleet_ingest": active}
            services = {"caddy": {"MainPID": "1"}, "obu-jtt808": {"MainPID": "2"}}
            state = {"state": "activated", "commit": "9" * 40,
                     "new_release": str(new), "previous_release": str(old),
                     "can_spec": {"release_profile": can.IDENTITY_PROFILE, "commit": "9" * 40, "files": files},
                     "manifest": manifest, "before": {"services": services, "preflight_ingest_state": "active"},
                     "backup": {"database": database, "currently_active_approved_ingest": active,
                                "approved_fleet_ingest": active},
                     "post_restart_baseline": post, "verification": {"services": deepcopy(services)}}
            documents = {work / "state.json": state, work / "protected-before.json": {},
                         work / "previous-tree.json": prior, work / "staged-tree.json": staged,
                         work / "active-terminals.json": [self.fixture.ids[-1]],
                         work / "approved-terminals.json": [self.fixture.ids[-1]], new / remote.MANIFEST: manifest}
            read, stat = Path.read_text, Path.stat
            stack.enter_context(patch.object(Path, "read_text", autospec=True, side_effect=lambda path, *a, **kw:
                                            json.dumps(documents[path]) if path in documents else read(path, *a, **kw)))
            stack.enter_context(patch.object(Path, "stat", autospec=True, side_effect=lambda path, *a, **kw:
                                            SimpleNamespace(st_uid=0, st_mode=0o600 if path.name == "backup.key" else 0o700)
                                            if path.name in {"backup.key", "rollback.sh"} else stat(path, *a, **kw)))
            stack.enter_context(patch.object(remote, "CURRENT", SimpleNamespace(resolve=lambda: new)))
            stack.enter_context(patch.object(remote, "admitted_spec"))
            stack.enter_context(patch.object(remote, "tree", side_effect=lambda path: prior if path == old else staged))
            stack.enter_context(patch.object(remote, "protected_snapshot", return_value={}))
            stack.enter_context(patch.object(remote, "digest", return_value=digest))
            stack.enter_context(patch.object(remote, "service", side_effect=lambda name: services[name]))
            stack.enter_context(patch.object(remote, "deployed_marker", return_value="8" * 40))
            stack.enter_context(patch.object(remote, "listeners", return_value={"synthetic": True}))
            stack.enter_context(patch.object(remote, "http_bytes", side_effect=lambda url, port=9110:
                                            blob if url == "/assets/can.js" else
                                            b'{"database":"open","listeners":["plain"],"status":"ready"}'
                                            if url == "/readyz" else self.fixture.http(url, port)))
            mocks = {name: stack.enter_context(patch.object(remote, name, return_value=value))
                     for name, value in (("crypt", None), ("verify_prefix", True), ("api_summary", {}),
                                         ("save", None), ("emit", None))}
            yield work, state, services, mocks

    def test_full_audits_still_run_prefix_and_source_api_checks_on_each_side_of_observations(self):
        with self.remote_state() as (work, state, services, mocks):
            for _ in range(2):
                full = remote.verify(work)
                self.assertTrue(full["old_database_rows_unchanged"])
                self.assertIn("retained", full["can"]["source_identity"])
                can.require_ingest(full)
                observation = remote.verify(work, observation_only=True)
                self.assertTrue(observation["runtime_and_protected_files_checked"])
                self.assertFalse(observation["full_preservation_check"])
                self.assertNotIn("old_database_rows_unchanged", observation)
                can.require_ingest(observation)
            self.assertEqual(mocks["crypt"].call_count, 2)
            self.assertEqual(mocks["verify_prefix"].call_count, 2)
            self.assertEqual(mocks["api_summary"].call_count, 2)
            with patch.object(remote, "verify", return_value=observation) as verify:
                with self.assertRaisesRegex(AssertionError, "Full preservation/API"):
                    remote.finalize(work)
                verify.assert_called_once_with(work)
            with patch.object(remote, "verify", return_value={**observation, "observation_only": False}):
                with self.assertRaisesRegex(AssertionError, "Full retained-source"):
                    remote.finalize(work)
            with patch.object(remote, "verify_prefix", side_effect=AssertionError("Previously retained rows changed")):
                with self.assertRaisesRegex(AssertionError, "Previously retained rows"):
                    remote.verify(work)
            services["obu-jtt808"]["MainPID"] = "3"
            with self.assertRaisesRegex(AssertionError, "Application restarted"):
                remote.verify(work, observation_only=True)
            services["obu-jtt808"]["MainPID"] = "2"
            state["state"] = "staged"
            with self.assertRaisesRegex(AssertionError, "activated"):
                remote.verify(work, observation_only=True)
            state["state"] = "activated"
            state["can_spec"]["release_profile"] = can.PLOTS_PROFILE
            state["manifest"]["release_type"] = can.release_type(state["can_spec"])
            with self.assertRaisesRegex(AssertionError, "Observations require"):
                remote.verify(work, observation_only=True)

    def test_exact_prefix_comparison_still_detects_changed_old_bytes_with_same_schema_and_counts(self):
        with TemporaryDirectory() as folder:
            old = Path(folder) / "backup.sqlite3"
            with closing(sqlite3.connect(old)) as source, closing(sqlite3.connect(":memory:", uri=True)) as live:
                for table in ("raw_frames", "messages", "locations", "schema_migrations"):
                    source.execute(f"CREATE TABLE {table}(id INTEGER PRIMARY KEY, body BLOB)")
                    source.executemany(f"INSERT INTO {table} VALUES (?,?)", ((1, b"retained"), (2, None)))
                source.commit()
                source.backup(live)
                live.execute("INSERT INTO raw_frames VALUES (3,X'01')")
                live.commit()
                self.assertTrue(remote.verify_prefix(live, old))
                live.execute("UPDATE raw_frames SET body=X'02' WHERE id=1")
                live.commit()
                with self.assertRaisesRegex(AssertionError, "Previously retained rows changed in raw_frames"):
                    remote.verify_prefix(live, old)


class IdentityObservationControllerTests(unittest.TestCase):
    def test_measured_scale_audits_fit_unchanged_guard_with_light_observations_and_failure_still_rolls_back(self):
        fixture = fixtures.SourceIdentityAdmissionTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        spec = fixture.build()[0]
        h = fixture.history
        work = "/var/backups/obu-jtt808/live-dashboard-" + h.identity[:12] + "-20260919T120000Z"
        for fail in (False, True):
            clock, operations = [0.0], []
            def advance(seconds):
                clock[0] += seconds
            def remote_call(command, *, timeout, read_only=False):
                operations.append((command, timeout))
                if " stage " in command:
                    return [{"kind": "staged_not_activated", "work": work},
                            {"kind": "preflight", "inherited_vendor_sha256": {}}]
                if " recovery-status " in command:
                    return [{"kind": "recovery_status", "outcome": "rolled_back"}]
                duration = 2 if "--observation-only" in command else 63
                if fail and " verify " in command:
                    duration = timeout + 1
                advance(min(duration, timeout))
                if duration > timeout:
                    raise subprocess.TimeoutExpired("ssh private arguments", timeout)
                return [{"can": {"source_identity": {}}, "manifest_sha256": "d" * 64}]
            with TemporaryDirectory() as folder, ExitStack() as stack, redirect_stdout(io.StringIO()) as output:
                root = Path(folder)
                stack.enter_context(patch.object(can_deploy, "validate_prepared", return_value=(root, spec)))
                stack.enter_context(patch.object(can_deploy, "served_check", side_effect=lambda *a: advance(50)))
                stack.enter_context(patch.object(can, "require_ingest"))
                for name in ("trust_files", "verify_inherited_vendor"):
                    stack.enter_context(patch.object(can_deploy.deploy, name))
                command = stack.enter_context(patch.object(can_deploy.deploy, "command", return_value=h.identity.encode()))
                stack.enter_context(patch.object(can_deploy.deploy, "HOST", "synthetic"))
                stack.enter_context(patch.object(can_deploy.deploy, "SSH", []))
                stack.enter_context(patch.object(can_deploy.deploy, "remote", side_effect=remote_call))
                stack.enter_context(patch.object(can_deploy.time, "sleep", side_effect=advance))
                stack.enter_context(patch.object(can_deploy.time, "monotonic", side_effect=lambda: clock[0]))
                stack.enter_context(patch.object(can_deploy.guard, "ROOT", root))
                stack.enter_context(patch.object(can_deploy.guard, "NETWORK", True))
                stack.enter_context(patch.object(can_deploy.guard, "MUTATIONS", True))
                guards = {name: stack.enter_context(patch.object(can_deploy.guard, name))
                          for name in ("open_window", "require_watchdog", "check", "restore", "retire_watchdog")}
                stack.enter_context(patch.object(can_deploy.guard, "public_checks", return_value={"reachable": {22: False}}))
                if fail:
                    with self.assertRaises(subprocess.TimeoutExpired):
                        can_deploy.execute(h.identity, h.next, h.feature_identity, "a" * 32, source_identity=True)
                    self.assertFalse((root / "can-finalized.json").exists())
                    self.assertIn('"operation": "observe"', output.getvalue())
                else:
                    can_deploy.execute(h.identity, h.next, h.feature_identity, "a" * 32, source_identity=True)
                    self.assertEqual(clock[0], 304)
                    self.assertGreater(480 - clock[0], 60)
                    observations = [(text, limit) for text, limit in operations if " verify " in text]
                    self.assertEqual(len(observations), 4)
                    self.assertTrue(all("--observation-only" in text and limit == 45 for text, limit in observations))
                    self.assertEqual([limit for text, limit in operations if " finalize " in text], [90])
                    self.assertIn(unittest.mock.call("a" * 32, minimum_remaining=150),
                                  guards["require_watchdog"].call_args_list)
                    self.assertTrue((root / "can-finalized.json").exists())
                self.assertEqual(any("rollback.sh" in " ".join(call.args[0]) for call in command.call_args_list), fail)
                guards["restore"].assert_called_once()
                guards["retire_watchdog"].assert_called_once_with("a" * 32)

    def test_timeout_preserves_phase_and_operation_without_echoing_secrets_or_payloads(self):
        phases = (
            b'{"kind":"verification_phase","phase":"runtime_integrity","elapsed_seconds":0.01}\n'
            b'{"kind":"verification_phase","phase":"database_preservation","elapsed_seconds":12.5,'
            b'"private":"DO-NOT-PRINT"}\n'
            b'{"kind":"payload","secret":"DO-NOT-PRINT"}\nnot-json\n'
        )
        error = subprocess.TimeoutExpired(["ssh", "DO-NOT-PRINT"], 45, output=phases, stderr=b"DO-NOT-PRINT")
        with patch.object(can_deploy.deploy, "remote", side_effect=error), redirect_stdout(io.StringIO()) as output:
            with self.assertRaises(subprocess.TimeoutExpired) as raised:
                can_deploy.remote_action("observe", "DO-NOT-PRINT", timeout=45, source_identity=True)
        self.assertIs(raised.exception, error)
        self.assertNotIn("DO-NOT-PRINT", output.getvalue())
        value = json.loads(output.getvalue())
        self.assertEqual(value["operation"], "observe")
        self.assertEqual(value["timeout_seconds"], 45)
        self.assertEqual(value["verification_phases"][-1],
                         {"phase": "database_preservation", "elapsed_seconds": 12.5})


if __name__ == "__main__":
    unittest.main()
