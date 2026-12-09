"""Keep expensive live-data audits at finalization, not at every phase."""
from contextlib import ExitStack, nullcontext
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from deploy.aws.dashboard import can_release as can, remote_release as remote
from jtt808_server.protocol import parse_frame, parse_message_body
from tests import test_source_identity_observation as fixtures


class DeploymentAuditPhaseTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.IdentityObservationEvidenceTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def add_arrivals(self):
        fixture = self.fixture.fixture
        rows = fixture.store.connection.execute(
            "SELECT raw FROM raw_frames WHERE terminal_id=? AND message_id IN (512,1797) "
            "GROUP BY message_id", (fixture.ids[-1],)).fetchall()
        for raw, in rows:
            message = parse_frame(raw)
            fixture.store.record_message(
                message, parse_message_body(message), listener="plain",
                peer_ip="192.0.2.13", peer_port=41000, accepted=True, message_name="synthetic")

    def test_activation_observations_and_finalization_run_each_full_audit_once(self):
        for source_ip in (False, True):
            with self.subTest(source_ip=source_ip), self.fixture.remote_state() as (work, state, services, mocks), \
                    ExitStack() as stack:
                state["state"] = "staged"
                state["rollback_unit"] = "synthetic-rollback"
                state.pop("verification")
                state.pop("post_restart_baseline")
                if source_ip:
                    state["can_spec"].update(
                        release_profile=can.APC_ACCEPT_PROFILE, runtime_changed_files=can.SOURCE_IP_FILES)
                    state["manifest"]["release_type"] = can.release_type(state["can_spec"])
                audits = {
                    name: stack.enter_context(patch.object(can, name, return_value=value))
                    for name, value in (
                        ("vidya_summary", {"numeric_readings": 1, "independent_comparison": True}),
                        ("apc_summary", {"read_only_snapshot_verified": True, "live_payload_exported": False}),
                        ("apc_acceptance_summary", {"isolated_socket_acceptance_verified": True}),
                        ("source_ip_summary", {"roaming_source_verified": True}),
                    )
                }
                stack.enter_context(patch.object(remote, "lifecycle_lock", return_value=nullcontext()))
                with ExitStack() as activation:
                    activation.enter_context(patch.object(remote, "staged_state", return_value=state))
                    activation.enter_context(patch.object(remote, "APP", work))
                    activation.enter_context(patch.object(remote, "CURRENT", SimpleNamespace(
                        resolve=unittest.mock.Mock(side_effect=[
                            Path(state["previous_release"]), Path(state["new_release"])]))))
                    for name in ("chdir", "symlink", "replace"):
                        activation.enter_context(patch.object(remote.os, name))
                    run = activation.enter_context(patch.object(remote, "run", return_value=b"active"))
                    remote.activate(work)
                    run.assert_any_call("systemctl", "restart", "obu-jtt808")
                baseline = state["verification"]
                self.assertTrue(baseline["activation_only"])
                self.assertFalse(baseline["full_preservation_check"])
                self.assertNotIn("old_database_rows_unchanged", baseline)
                self.assertNotIn("api", baseline)
                self.assertEqual(state["post_restart_baseline"]["database"], baseline["database"])
                self.assertEqual(baseline["services"], services)
                for name in ("api_summary", "crypt", "verify_prefix"):
                    mocks[name].assert_not_called()
                for audit in audits.values():
                    audit.assert_not_called()

                self.add_arrivals()
                for _ in range(4):
                    observation = remote.verify(work, observation_only=True)
                    self.assertTrue(observation["observation_only"])
                    can.require_ingest(observation)
                for name in ("api_summary", "crypt", "verify_prefix"):
                    mocks[name].assert_not_called()

                stack.enter_context(patch.object(remote.os, "O_DIRECTORY", 0, create=True))
                stack.enter_context(patch.object(remote.os, "open", return_value=999))
                stack.enter_context(patch.object(remote.os, "fsync"))
                stack.enter_context(patch.object(remote.os, "close"))
                run = stack.enter_context(patch.object(remote, "run"))
                stack.enter_context(patch.object(remote.subprocess, "run",
                                                return_value=SimpleNamespace(stdout=b"inactive")))
                remote.finalize(work)
                self.assertEqual((work / "finalized").read_text(), state["commit"] + "\n")
                run.assert_called_once_with("systemctl", "stop", state["rollback_unit"] + ".timer")
                self.assertEqual(mocks["save"].call_args.args[1]["state"], "finalized")
                for name in ("api_summary", "crypt", "verify_prefix"):
                    self.assertEqual(mocks[name].call_count, 1, name)
                for name, audit in audits.items():
                    self.assertEqual(audit.call_count, int(source_ip), name)
                (work / "finalized").unlink()

    def test_activation_phase_is_limited_to_staged_identity_profiles(self):
        with self.fixture.remote_state() as (work, state, _, mocks):
            for status in ("activated", "finalized", "rolled_back"):
                state["state"] = status
                with self.subTest(state=status), self.assertRaisesRegex(AssertionError, "staged"):
                    remote.verify(work, activation_only=True)
            state["state"] = "staged"
            with self.assertRaisesRegex(AssertionError, "mutually exclusive"):
                remote.verify(work, activation_only=True, observation_only=True)
            state["can_spec"]["release_profile"] = can.PLOTS_PROFILE
            state["manifest"]["release_type"] = can.release_type(state["can_spec"])
            with self.assertRaisesRegex(AssertionError, "source-identity"):
                remote.verify(work, activation_only=True)
            mocks["api_summary"].assert_not_called()

    def test_activation_baseline_still_rejects_runtime_config_health_and_service_drift(self):
        for target in ("protected_snapshot", "tree", "http_bytes", "service"):
            with self.subTest(target=target), self.fixture.remote_state() as (work, state, _, mocks):
                state["state"] = "staged"
                values = {
                    "protected_snapshot": {"changed": True}, "tree": {"unexpected": True},
                    "http_bytes": b"{}", "service": {"MainPID": "unexpected"},
                }
                with patch.object(remote, target, return_value=values[target]), self.assertRaises(AssertionError):
                    remote.verify(work, activation_only=True)
                mocks["api_summary"].assert_not_called()

    def test_late_row_corruption_or_api_failure_prevents_finalization(self):
        for target, message in (("verify_prefix", "Previously retained rows changed"),
                                ("api_summary", "Dashboard regression")):
            with self.subTest(target=target), self.fixture.remote_state() as (work, _, _, _):
                with patch.object(remote, target, side_effect=AssertionError(message)), \
                        patch.object(remote, "run") as run:
                    with self.assertRaisesRegex(AssertionError, message):
                        remote.finalize(work)
                self.assertFalse((work / "finalized").exists())
                run.assert_not_called()

    def test_final_audit_rechecks_the_activation_process_identity(self):
        with self.fixture.remote_state() as (work, _, services, mocks):
            services["obu-jtt808"]["MainPID"] = "restarted"
            with self.assertRaisesRegex(AssertionError, "Application restarted"):
                remote.finalize(work)
            self.assertFalse((work / "finalized").exists())
            mocks["verify_prefix"].assert_not_called()

    def test_partial_receipts_cannot_finalize_even_if_they_have_other_evidence(self):
        with self.fixture.remote_state() as (work, state, _, _):
            for flag in ("activation_only", "observation_only"):
                result = deepcopy(state["verification"]) | {flag: True}
                with self.subTest(flag=flag), patch.object(remote, "verify", return_value=result):
                    with self.assertRaisesRegex(AssertionError, "Full preservation/API"):
                        remote.finalize(work)
                self.assertFalse((work / "finalized").exists())

    def test_completed_release_can_be_fully_audited_after_a_later_restart(self):
        with self.fixture.remote_state() as (work, state, services, mocks):
            state["state"] = "finalized"
            services["obu-jtt808"]["MainPID"] = "later-restart"
            result = remote.verify(work)
            self.assertTrue(result["old_database_rows_unchanged"])
            self.assertIn("retained", result["can"]["source_identity"])
            mocks["api_summary"].assert_called_once_with(require_playback=True)
            mocks["verify_prefix"].assert_called_once()
