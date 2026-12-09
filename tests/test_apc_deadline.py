from contextlib import ExitStack, redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from deploy.aws.dashboard import can_deploy, can_release, deploy_window


class APCDeadlineTests(unittest.TestCase):
    def run_lifecycle(self, *, activation_seconds, source_ip=False, skip_browser=False,
                      finalization_seconds=105):
        commit, clock, operations = "b" * 40, [0.0], []
        spec = {"release_profile": can_release.APC_ACCEPT_PROFILE,
                "runtime_changed_files": can_release.SOURCE_IP_FILES if source_ip else can_release.APC_ACCEPT_FILES}
        window = 960 if source_ip else 480
        work = "/var/backups/obu-jtt808/live-dashboard-" + commit[:12] + "-20261209T000000Z"

        def advance(seconds):
            clock[0] += seconds

        def command(args, timeout=300, **kwargs):
            if args[0] == "gh":
                return commit.encode()
            if args[0] != "ssh":
                return b""
            shell = args[-1]
            if "rollback.sh" in shell:
                operations.append(("rollback", timeout))
                return b""
            if " stage " in shell:
                return ("\n".join(json.dumps(value) for value in (
                    {"kind": "staged_not_activated", "work": work},
                    {"kind": "preflight", "inherited_vendor_sha256": {}},
                )) + "\n").encode()
            if " activate " in shell:
                operation, duration = "activate", activation_seconds
            elif " finalize " in shell:
                operation, duration = "finalize", finalization_seconds
            elif " verify " in shell:
                self.assertIn("--observation-only", shell)
                operation, duration = "observe", 2
            elif " recovery-status " in shell:
                return b'{"kind":"recovery_status","outcome":"rolled_back"}\n'
            else:
                return b""
            operations.append((operation, timeout))
            advance(min(duration, timeout))
            if duration > timeout:
                raise subprocess.TimeoutExpired("synthetic command", timeout)
            return (json.dumps({"can": {}, "manifest_sha256": "d" * 64}) + "\n").encode()

        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            root = Path(directory)
            if skip_browser:
                (root / "source-browser-evidence.json").write_text("{}")
                stack.enter_context(patch.object(can_deploy, "reused_browser_evidence"))
            stack.enter_context(redirect_stdout(io.StringIO()))
            stack.enter_context(patch.object(can_deploy, "validate_prepared", return_value=(
                root, spec)))
            served = stack.enter_context(patch.object(can_deploy, "served_check",
                                                     side_effect=lambda *a, **k: advance(0 if skip_browser else 45)))
            stack.enter_context(patch.object(can_release, "require_ingest"))
            for name in ("trust_files", "verify_inherited_vendor"):
                stack.enter_context(patch.object(deploy_window, name))
            stack.enter_context(patch.object(deploy_window, "command", side_effect=command))
            for name, value in (("HOST", "synthetic"), ("SSH", []), ("LOG", root / "events.jsonl")):
                stack.enter_context(patch.object(deploy_window, name, value))
            stack.enter_context(patch.object(can_deploy.time, "monotonic", side_effect=lambda: clock[0]))
            stack.enter_context(patch.object(can_deploy.time, "sleep", side_effect=advance))
            for name, value in (("ROOT", root), ("NETWORK", True), ("MUTATIONS", True)):
                stack.enter_context(patch.object(can_deploy.guard, name, value))
            guards = {name: stack.enter_context(patch.object(can_deploy.guard, name))
                      for name in ("open_window", "require_watchdog", "check", "restore", "retire_watchdog")}
            stack.enter_context(patch.object(can_deploy.guard, "public_checks",
                                            return_value={"reachable": {22: False}}))
            arguments = {"source_identity": True, "apc": True, "binary_decoder": True,
                         "accept_binary": True, "allow_quiet_fleet": True}
            if source_ip:
                arguments["source_ip_independent"] = True
            if skip_browser:
                arguments["skip_browser_checks"] = True
            if activation_seconds > window - 60:
                with self.assertRaises(subprocess.TimeoutExpired):
                    can_deploy.execute(commit, "c" * 40, "c" * 40, "e" * 32, **arguments)
                self.assertFalse((root / "can-finalized.json").exists())
            else:
                can_deploy.execute(commit, "c" * 40, "c" * 40, "e" * 32, **arguments)
                self.assertTrue((root / "can-finalized.json").is_file())
                served.assert_called_once_with(root, spec,
                                               {"kind": "preflight", "inherited_vendor_sha256": {}},
                                               window, adaptive=True,
                                               **({"skip_browser": True} if skip_browser else {}))
            guards["require_watchdog"].assert_any_call("e" * 32, minimum_remaining=window + 60)
            guards["restore"].assert_called_once()
            guards["retire_watchdog"].assert_called_once_with("e" * 32)
        return clock[0], operations

    def test_full_audits_can_exceed_ninety_seconds_without_dropping_observations(self):
        elapsed, operations = self.run_lifecycle(activation_seconds=120)
        self.assertEqual([name for name, _ in operations],
                         ["activate", *["observe"] * 4, "finalize"])
        self.assertEqual([limit for name, limit in operations if name == "activate"], [420])
        self.assertEqual([limit for name, limit in operations if name == "finalize"], [127])
        self.assertTrue(all(limit == 45 for name, limit in operations if name == "observe"))
        self.assertEqual(elapsed, 398)
        self.assertGreater(480 - elapsed, 60)

    def test_exhausted_outer_budget_still_rolls_back_and_closes_the_window(self):
        elapsed, operations = self.run_lifecycle(activation_seconds=421)
        self.assertEqual(elapsed, 420)
        self.assertEqual([name for name, _ in operations], ["activate", "rollback"])

    def test_read_only_retries_cannot_restart_a_full_timeout_past_the_deadline(self):
        clock, limits = [0.0], []

        def command(args, timeout):
            limits.append(timeout)
            if len(limits) == 1:
                clock[0] += 40
                raise deploy_window.SSHTransportError("synthetic interrupted read")
            clock[0] += 10
            return b"verified read"

        with patch.object(deploy_window, "command", side_effect=command), \
                patch.object(deploy_window.time, "monotonic", side_effect=lambda: clock[0]), \
                patch.object(deploy_window.time, "sleep", side_effect=lambda seconds: clock.__setitem__(0, clock[0] + seconds)), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(deploy_window.read_command(["ssh", "synthetic"], 45, deadline=120),
                             b"verified read")
        self.assertEqual(limits, [45, 18])
        self.assertGreater(120 - clock[0], 60)

    def test_source_ip_retry_doubles_budget_skips_browsers_and_retains_four_observations(self):
        elapsed, operations = self.run_lifecycle(
            activation_seconds=240, source_ip=True, skip_browser=True, finalization_seconds=240)
        self.assertEqual([name for name, _ in operations],
                         ["activate", *["observe"] * 4, "finalize"])
        self.assertEqual([limit for name, limit in operations if name == "activate"], [900])
        self.assertEqual([limit for name, limit in operations if name == "finalize"], [532])
        self.assertEqual(elapsed, 608)
        self.assertGreater(960 - elapsed, 60)

    def test_doubled_source_ip_budget_still_rolls_back_on_exhaustion(self):
        elapsed, operations = self.run_lifecycle(activation_seconds=901, source_ip=True)
        self.assertEqual(elapsed, 900)
        self.assertEqual([name for name, _ in operations], ["activate", "rollback"])

    def test_browser_skip_cannot_be_used_for_other_profiles(self):
        with self.assertRaisesRegex(AssertionError, "restricted to source-IP"):
            can_deploy.execute("b" * 40, "c" * 40, "c" * 40, "e" * 32,
                               skip_browser_checks=True)
