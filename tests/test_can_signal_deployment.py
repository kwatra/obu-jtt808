from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from deploy.aws.dashboard import can_release as can, package_release, remote_release as remote, settings
from tests.test_can_deployment import spec as initial_spec
from tests.test_dashboard_deployment_guards import TemporaryDirectory


def signal_spec():
    value = initial_spec()
    value["release_profile"] = can.SIGNALS_PROFILE
    value["runtime_changed_files"] = can.SIGNAL_FILES.copy()
    value["files"] = {name: {"sha256": "3"*64, "bytes": 40, "git_blob": "4"*40}
                      for name in can.SIGNAL_FILES}
    for proof in value["derivations"].values():
        proof["operation"] = "preserve-existing-can-navigation"
    return value


class CANSignalDeploymentTests(unittest.TestCase):
    def test_numeric_manifest_cannot_fall_back_to_dashboard_verification_without_its_spec(self):
        with TemporaryDirectory() as folder:
            work = Path(folder)
            (work / "state.json").write_text(json.dumps({
                "manifest": {"release_type": "can_signals_v1_overlay"},
            }), encoding="utf-8")
            with self.assertRaises(AssertionError):
                remote.verify(work)

    def test_numeric_evidence_excludes_old_uploads_and_never_exports_payloads(self):
        reading = {"name": "Synthetic RPM", "spn": 190, "pgn": 0xF004, "channel": 0,
                   "source_address": 0x45, "destination_address": None, "value": 0,
                   "unit": "rpm", "status": "valid", "vehicle_mapping_verified": False,
                   "data_hex": "must-not-export"}
        uploads = [{"raw_frame_id": 12, "received_at": "2026-09-14T12:00:00Z", "readings": [reading]},
                   {"raw_frame_id": 9, "received_at": "2026-09-14T11:00:00Z", "readings": [reading]}]
        result = can.numeric_summary(uploads, 10)
        self.assertEqual(result["numeric_reading_count"], 1)
        self.assertEqual(result["latest_readings"][0]["value"], 0)
        self.assertEqual(result["latest_readings"][0]["raw_frame_id"], 12)
        self.assertNotIn("data_hex", result["latest_readings"][0])
        bad = deepcopy(uploads)
        bad[0]["readings"][0].update(status="not_available", value=8191.875)
        with self.assertRaises(AssertionError):
            can.numeric_summary(bad, 10)
        row = {"new_accepted_uploads": 1, "new_accepted_locations": 1, "latest_persisted_record_count": 40,
               "signals": result}
        verified = {"can": {"targets": [row], "numeric_interpretation_checked": True}}
        can.require_ingest(verified)
        row["signals"]["numeric_reading_count"] = 0
        with self.assertRaises(AssertionError):
            can.require_ingest(verified)

    def test_numeric_profile_is_exact_and_does_not_widen_default_or_initial_admission(self):
        value = signal_spec()
        self.assertIs(remote.admitted_spec(value, can_profile=True), value)
        self.assertEqual(can.additions(value), {"jtt808_server/can_signals.py"})
        self.assertEqual(can.release_type(value), "can_signals_v1_overlay")
        with self.assertRaises(AssertionError):
            remote.admitted_spec(value)
        for mode in ("profile", "missing", "protocol", "config", "map", "new-assets", "navigation"):
            invalid = deepcopy(value)
            if mode == "profile":
                invalid["release_profile"] = can.PROFILE
            elif mode == "missing":
                invalid["runtime_changed_files"].remove("jtt808_server/can_signals.py")
            elif mode == "navigation":
                invalid["derivations"][can.PREFIX + "index.html"]["operation"] = "add-can-navigation-only"
            else:
                path = {
                    "protocol": "jtt808_server/protocol.py", "config": "jtt808_server/config.py",
                    "map": can.OLD_JS, "new-assets": can.PREFIX + "new.js",
                }[mode]
                invalid["runtime_changed_files"] = sorted(invalid["runtime_changed_files"] + [path])
                invalid["files"][path] = {"sha256": "3"*64, "bytes": 40, "git_blob": "4"*40}
            with self.subTest(mode=mode), self.assertRaises(AssertionError):
                remote.admitted_spec(invalid, can_profile=True)
        original = initial_spec()
        self.assertEqual(can.admitted_files(original), can.FILES)
        self.assertEqual(can.additions(original), can.NEW_FILES)
        self.assertEqual(can.release_type(original), "can_ingest_v1_overlay")

    def test_candidate_cannot_change_any_existing_location_ui_byte(self):
        with TemporaryDirectory() as folder:
            prior, new = Path(folder) / "prior", Path(folder) / "new"
            value = signal_spec()
            for root in (prior, new):
                (root / can.PREFIX).mkdir(parents=True)
                for path in can.NAV_FILES | {can.OLD_JS}:
                    (root / path).write_bytes(b"preserved map bytes\r\n")
            for proof in value["derivations"].values():
                proof["baseline_sha256"] = can.sha(b"preserved map bytes\n")
            with patch.object(remote, "run", side_effect=[b"User=synthetic\nGroup=synthetic\n", b""]):
                can.candidate(new, prior, value)
            for path in can.NAV_FILES | {can.OLD_JS}:
                (new / path).write_bytes(b"preserved map bytes\n")
                with self.subTest(path=path), self.assertRaises(AssertionError):
                    can.candidate(new, prior, value)
                (new / path).write_bytes((prior / path).read_bytes())

    def test_reconstructed_predecessor_assets_are_pinned_and_exclude_undeployed_map_controls(self):
        predecessor = initial_spec()
        predecessor["commit"] = "77ff6454175e1daee90ef596663ce9583f23ce6d"
        predecessor["baseline_commit"] = "ddbae457434274a276908cc3db85f7e69fc5ea74"
        predecessor["feature_base"] = "85e0a3e39a40d4557c8c3c5ba4cac696b2a13ead"
        predecessor["expected_previous_source"] = predecessor["baseline_commit"]
        predecessor["expected_previous_release"] = (
            "/opt/obu-jtt808/releases/live-" + predecessor["baseline_commit"] + "-20260906T163834Z"
        )
        for path in can.NAV_FILES | {can.OLD_JS, can.PREFIX + "leaflet.js", can.PREFIX + "leaflet.css"}:
            data = package_release.git("show", predecessor["baseline_commit"] + ":" + path)
            if path in can.NAV_FILES:
                data = can.navigation_overlay(
                    path, data,
                    package_release.git("show", predecessor["feature_base"] + ":" + path),
                    package_release.git("show", predecessor["commit"] + ":" + path),
                )
            predecessor["served_files"][path] = {"sha256": can.sha(data), "bytes": len(data)}
            self.assertEqual(can.inherited_asset(predecessor, path), data)
            if path in can.NAV_FILES:
                self.assertNotIn(b"fit-active-only", data)
                self.assertNotIn(b".fit-controls", data)
            invalid = deepcopy(predecessor)
            invalid["served_files"][path]["sha256"] = "0"*64
            with self.assertRaises(AssertionError):
                can.inherited_asset(invalid, path)
        with self.assertRaises(AssertionError):
            can.inherited_asset(predecessor, "jtt808_server/config.py")
        with self.assertRaises(AssertionError):
            can.inherited_asset(signal_spec(), can.OLD_JS)


if __name__ == "__main__":
    unittest.main()
