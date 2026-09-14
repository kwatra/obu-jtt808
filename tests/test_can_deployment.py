from copy import deepcopy
import gzip
import io
from pathlib import Path
import subprocess
import sys
import tarfile
import unittest
from unittest.mock import patch

from deploy.aws.dashboard import can_release as can
from deploy.aws.dashboard import package_release, remote_release as remote, settings
from tests import test_dashboard_deployment as old
from tests.test_dashboard_deployment_guards import TemporaryDirectory


def spec():
    value = {
        "commit": old.COMMIT, "baseline_commit": old.BASE,
        "feature_base": "e"*40, "release_profile": can.PROFILE,
        "runtime_changed_files": can.FILES.copy(), "archive_bytes": 100, "archive_sha256": "1"*64,
        "baseline_backend_sha256_lf": {"jtt808_server/dashboard.py": "2"*64},
        "files": {name: {"sha256": "3"*64, "bytes": 40, "git_blob": "4"*40} for name in can.FILES},
        "served_files": {name: {"sha256": "3"*64, "bytes": 40} for name in set(settings.SERVED) | can.NEW_FILES},
        "derivations": {name: {"operation": "add-can-navigation-only", "baseline_sha256": "5"*64,
                               "feature_base_sha256": "6"*64, "source_sha256": "7"*64} for name in can.NAV_FILES},
        **settings.admission(old.config()),
    }
    return value


class CANDeploymentTests(unittest.TestCase):
    def test_explicit_profile_accepts_only_complete_can_runtime_and_default_stays_locked(self):
        value = spec()
        self.assertIs(remote.admitted_spec(value, can_profile=True), value)
        with self.assertRaises(AssertionError):
            remote.admitted_spec(value)
        for change in ("missing", "extra", "credential", "profile", "served", "derivation"):
            candidate = deepcopy(value)
            if change == "missing":
                candidate["runtime_changed_files"].remove("jtt808_server/service.py")
            elif change == "extra":
                candidate["runtime_changed_files"].append("jtt808_server/config.py")
                candidate["runtime_changed_files"].sort()
            elif change == "credential":
                candidate["keyPath"] = "must-not-transfer"
            elif change == "profile":
                candidate["release_profile"] = "generic-backend"
            elif change == "served":
                candidate["served_files"].pop(can.PREFIX + "can.html")
            else:
                candidate["derivations"][can.PREFIX + "index.html"]["operation"] = "replace-live-ui"
            with self.subTest(change=change), self.assertRaises(AssertionError):
                remote.admitted_spec(candidate, can_profile=True)

    def test_navigation_projection_preserves_the_deployed_ui_not_undeployed_controls(self):
        base = "ddbae457434274a276908cc3db85f7e69fc5ea74"
        feature = "85e0a3e39a40d4557c8c3c5ba4cac696b2a13ead"
        for path in sorted(can.NAV_FILES):
            prior = package_release.git("show", base + ":" + path)
            parent = package_release.git("show", feature + ":" + path)
            source = (settings.REPO / path).read_bytes().replace(b"\r\n", b"\n")
            projected = can.navigation_overlay(path, prior, parent, source)
            self.assertEqual(can.strip_navigation(path, projected), prior)
            self.assertNotIn(b"fit-active-only", projected)
            self.assertNotIn(b".fit-controls", projected)
            with self.assertRaises(AssertionError):
                can.navigation_overlay(path, prior, parent, source.replace(b"fieldnotes", b"unreviewed", 1)
                                       if path.endswith(".html") else source + b"body {display:none}\n")

    def test_failed_or_zero_ingestion_cannot_finalize_and_all_targets_are_required(self):
        good = {"can": {"targets": [{"new_accepted_uploads": 1, "new_accepted_locations": 1,
                                     "latest_persisted_record_count": 39}]}}
        can.require_ingest(good)
        for key, value in (("new_accepted_uploads", 0), ("new_accepted_locations", 0),
                           ("latest_persisted_record_count", None), ("latest_persisted_record_count", 0),
                           ("latest_persisted_record_count", 85)):
            candidate = deepcopy(good)
            bad = candidate["can"]["targets"][0].copy()
            bad[key] = value
            candidate["can"]["targets"].append(bad)
            with self.subTest(key=key, value=value), self.assertRaises(AssertionError):
                can.require_ingest(candidate)
        with self.assertRaises(AssertionError):
            can.require_ingest({"can": {"targets": []}})

    def test_candidate_checks_actual_service_identity_and_cannot_change_location_javascript(self):
        with TemporaryDirectory() as folder:
            previous, new = Path(folder) / "previous", Path(folder) / "new"
            for root in (previous, new):
                (root / can.PREFIX).mkdir(parents=True)
                (root / can.OLD_JS).write_bytes(b"frozen map javascript\n")
            value = spec()
            for path in can.NAV_FILES:
                parent = package_release.git("show", "85e0a3e39a40d4557c8c3c5ba4cac696b2a13ead:" + path)
                baseline = package_release.git("show", "ddbae457434274a276908cc3db85f7e69fc5ea74:" + path)
                source = (settings.REPO / path).read_bytes().replace(b"\r\n", b"\n")
                (previous / path).write_bytes(baseline)
                (new / path).write_bytes(can.navigation_overlay(path, baseline, parent, source))
                value["derivations"][path]["baseline_sha256"] = can.sha(baseline)
            with patch.object(remote, "run", side_effect=[b"User=synthetic\nGroup=synthetic\n", b""]) as run:
                can.candidate(new, previous, value)
                command = run.call_args.args
                self.assertIn("--uid=synthetic", command)
                self.assertIn("--gid=synthetic", command)
                self.assertIn("--property=Environment=PYTHONDONTWRITEBYTECODE=1", command)
                self.assertEqual(command[-1], "--check-config")
            (new / can.OLD_JS).write_bytes(b"different map behavior")
            with self.assertRaises(AssertionError):
                can.candidate(new, previous, value)

    def test_fixed_tar_metadata_allows_repeatable_compression(self):
        outputs = []
        for _ in range(2):
            buffer = io.BytesIO()
            with tarfile.open(fileobj=buffer, mode="w") as archive:
                member = tarfile.TarInfo("jtt808_server/dashboard_assets/can.html")
                member.size, member.mtime, member.mode = 4, 0, 0o644
                archive.addfile(member, io.BytesIO(b"demo"))
            outputs.append(gzip.compress(buffer.getvalue(), mtime=0))
        self.assertEqual(outputs[0], outputs[1])
        self.assertTrue(settings.STATE.is_relative_to(settings.REPO))

    def test_new_controller_help_has_no_network_or_settings_side_effects(self):
        result = subprocess.run([sys.executable, str(settings.CODE / "can_deploy.py"), "--help"],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("--feature-base", result.stdout)
        self.assertIn("--local-only-prepare", result.stdout)


if __name__ == "__main__":
    unittest.main()
