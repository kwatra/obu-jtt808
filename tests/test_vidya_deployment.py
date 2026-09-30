from contextlib import nullcontext
from copy import deepcopy
import io
import json
from pathlib import Path
import tarfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from deploy.aws.dashboard import can_release as can, package_release, remote_release as remote, settings
from jtt808_server.dashboard import DashboardQueries
from tests.test_source_identity_deployment import IdentityHistory
from tests.test_vidya_signals import VidyaFixture


class VidyaAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.h = h = IdentityHistory()
        self.feature, self.commit = "b" * 40, "c" * 40
        h.trees[self.feature] = h.trees[h.identity].copy()
        h.trees[self.commit] = h.trees[h.identity].copy()
        for path in can.VIDYA_FILES:
            h.trees[self.commit][path] = ("vidya " + path + "\n").encode()
        self.addCleanup(patch.stopall)
        patch.object(package_release, "git", side_effect=h.git).start()
        plots, numeric, initial = h.specs()
        latest = can.build_signals(h.next, h.plots, h.docs, h.config(h.plots), plots,
                                   ancestry_specs=[numeric, initial], require_readback=False)[0]
        self.ancestors = [latest, plots, numeric, initial]
        self.previous = can.build_source_identity(
            h.identity, h.next, h.feature_identity, h.config(h.next), latest,
            ancestry_specs=[plots, numeric, initial], require_readback=False)[0]

    def build(self):
        return can.build_vidya(self.commit, self.h.identity, self.feature, self.h.config(self.h.identity),
                               self.previous, ancestry_specs=self.ancestors, require_readback=False)

    def test_exact_four_modified_files_full_chain_and_no_generic_admission(self):
        spec, archive, payloads = self.build()
        self.assertEqual(spec["runtime_changed_files"], can.VIDYA_FILES)
        self.assertEqual(set(payloads), set(can.VIDYA_FILES))
        self.assertEqual(can.additions(spec), set())
        self.assertFalse(can.numeric_profile(spec), "Cannot use the generic historical bypass")
        self.assertIs(remote.admitted_spec(spec, can_profile=True, vidya=True), spec)
        for flags in ({}, {"can_profile": True}, {"can_profile": True, "source_identity": True},
                      {"vidya": True}, {"can_profile": True, "source_identity": True, "vidya": True}):
            with self.subTest(flags=flags), self.assertRaises(AssertionError):
                remote.admitted_spec(spec, **flags)
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as stream:
            self.assertEqual(stream.getnames(), can.VIDYA_FILES)
        for path in settings.SERVED:
            self.assertEqual(spec["served_files"][path], self.previous["served_files"][path])
        self.assertEqual(spec["served_files"][can.PREFIX + "can.css"], self.previous["served_files"][can.PREFIX + "can.css"])
        self.assertEqual(self.build()[1], archive)

    def test_missing_extra_runtime_change_or_altered_lineage_fails_closed(self):
        original = deepcopy(self.h.trees)
        for path in ("jtt808_server/storage.py", "jtt808_server/protocol.py", "jtt808_server/config.py",
                     can.OLD_JS, can.PREFIX + "can.css", "jtt808_server/new.py"):
            self.h.trees[self.commit][path] = b"unexpected\n"
            with self.subTest(path=path), self.assertRaises(AssertionError):
                self.build()
            self.h.trees = deepcopy(original)
        for path in can.VIDYA_FILES:
            self.h.trees[self.commit][path] = self.h.trees[self.h.identity][path]
            with self.subTest(missing=path), self.assertRaises(AssertionError):
                self.build()
            self.h.trees = deepcopy(original)
        self.previous["archive_sha256"] = "f" * 64
        with self.assertRaises(AssertionError):
            self.build()

    def test_missing_vidya_spec_cannot_fall_back_to_dashboard_validation(self):
        from tests.test_dashboard_deployment_guards import TemporaryDirectory
        with TemporaryDirectory() as directory:
            work = Path(directory)
            (work / "state.json").write_text(json.dumps({"manifest": {"release_type": "vidya_dbc_v1_overlay"}}))
            with self.assertRaises(AssertionError):
                remote.verify(work)

    def test_active_or_failed_rotation_blocks_stage_and_other_workloads_are_only_observed(self):
        spec = self.build()[0]
        for active in ("active", "activating", "failed", "inactive"):
            units = [{"unit": "obu-source-rotation-synthetic.service", "load": "loaded", "active": active, "sub": "dead"},
                     {"unit": "aftersales-synthetic.timer", "load": "loaded", "active": "active", "sub": "waiting"}]
            with patch.object(remote, "run", return_value=json.dumps(units).encode()) as run, \
                    patch.object(remote, "save"), patch.object(can.identity_module(), "before_stage") as stage:
                if active != "inactive":
                    with self.assertRaisesRegex(AssertionError, "rotation"):
                        can.before_stage(Path("synthetic"), {}, spec)
                    stage.assert_not_called()
                else:
                    can.before_stage(Path("synthetic"), {}, spec)
                    stage.assert_called_once()
                self.assertEqual(run.call_args.args[:2], ("systemctl", "list-units"))

    def notice_inputs(self):
        previous = self.build()[0]
        base = self.commit
        feature, commit = "d" * 40, "e" * 40
        self.h.trees[feature] = self.h.trees[base].copy()
        self.h.trees[commit] = self.h.trees[base].copy()
        self.h.trees[commit][can.VIDYA_NOTICE_FILES[0]] += b"source notice\n"
        return (commit, base, feature, self.h.config(base), previous), [self.previous, *self.ancestors]

    def test_vidya_notice_is_exactly_html_and_preserves_all_other_bytes(self):
        args, ancestors = self.notice_inputs()
        spec, archive, payloads = can.build_vidya(*args, ancestry_specs=ancestors, require_readback=False)
        self.assertEqual(spec["runtime_changed_files"], can.VIDYA_NOTICE_FILES)
        self.assertEqual(list(payloads), can.VIDYA_NOTICE_FILES)
        self.assertTrue(can.identity_checks(spec))
        self.assertFalse(can.numeric_profile(spec))
        self.assertIs(remote.admitted_spec(spec, can_profile=True, vidya=True), spec)
        with self.assertRaises(AssertionError):
            remote.admitted_spec(spec, can_profile=True)
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as source:
            self.assertEqual(source.getnames(), can.VIDYA_NOTICE_FILES)
        for path, value in args[-1]["served_files"].items():
            if path not in can.VIDYA_NOTICE_FILES:
                self.assertEqual(spec["served_files"][path], value)
        for path, digest in spec["baseline_backend_sha256_lf"].items():
            self.assertEqual(digest, can.sha(self.h.trees[args[1]][path]))
        can.validate_ancestry(spec, ancestry_specs=[args[-1], *ancestors])

    def test_vidya_notice_rejects_extra_missing_and_tampered_predecessors(self):
        args, ancestors = self.notice_inputs()
        original = deepcopy(self.h.trees)
        for path in ("jtt808_server/can_signals.py", "jtt808_server/dashboard.py",
                     "jtt808_server/storage.py", can.PREFIX + "can.js", can.PREFIX + "can.css",
                     can.OLD_JS, "config/devices.json"):
            self.h.trees[args[0]][path] = b"unexpected\n"
            with self.subTest(path=path), self.assertRaises(AssertionError):
                can.build_vidya(*args, ancestry_specs=ancestors, require_readback=False)
            self.h.trees = deepcopy(original)
        self.h.trees[args[0]] = self.h.trees[args[1]].copy()
        with self.assertRaises(AssertionError):
            can.build_vidya(*args, ancestry_specs=ancestors, require_readback=False)
        self.h.trees = deepcopy(original)
        args[-1]["archive_sha256"] = "f" * 64
        with self.assertRaises(AssertionError):
            can.build_vidya(*args, ancestry_specs=ancestors, require_readback=False)

    def test_html_only_stage_requires_a_vidya_runtime_manifest(self):
        args, ancestors = self.notice_inputs()
        spec = can.build_vidya(*args, ancestry_specs=ancestors, require_readback=False)[0]
        for release_type in ("source_identity_v1_overlay", "vidya_dbc_v1_overlay"):
            with patch.object(Path, "read_text", return_value=json.dumps({"release_type": release_type})), \
                    patch.object(remote, "run", return_value=b"[]"), patch.object(remote, "save"), \
                    patch.object(can.identity_module(), "before_stage") as stage:
                if release_type != "vidya_dbc_v1_overlay":
                    with self.assertRaisesRegex(AssertionError, "already deployed Vidya"):
                        can.before_stage(Path("synthetic"), {"previous_release": "previous"}, spec)
                    stage.assert_not_called()
                else:
                    can.before_stage(Path("synthetic"), {"previous_release": "previous"}, spec)
                    stage.assert_called_once()


class VidyaEvidenceTests(VidyaFixture):
    def evidence(self, tamper=None):
        queries = DashboardQueries(self.database_path, self.config)

        def http(route):
            data = queries.can_snapshot(parse_qs(urlsplit(route).query))
            if tamper:
                tamper(data)
            return json.dumps(data).encode()

        with patch.object(remote, "connection", side_effect=lambda: nullcontext(self.store.connection)), \
                patch.object(remote, "http_bytes", side_effect=http):
            return can.vidya_summary()

    def test_retained_values_are_compared_independently_to_body_without_payload_export(self):
        before = "\n".join(self.store.connection.iterdump())
        result = self.evidence()
        self.assertGreater(result["numeric_readings"], 0)
        self.assertGreater(result["compared_points"], 0)
        self.assertTrue(result["independent_comparison"])
        self.assertFalse(result["live_payload_exported"])
        self.assertNotIn("data_hex", json.dumps(result))
        self.assertEqual(before, "\n".join(self.store.connection.iterdump()))

    def test_wrong_scalar_source_outcome_and_fake_spn_fail(self):
        for mode in ("value", "terminal", "accepted", "spn"):
            def tamper(data):
                group = next(row for row in data["history"]["series"] if row["reading"]["dbc_signal"] == "MotorSpeed")
                if mode == "value":
                    group["points"][0][3] += 1
                elif mode == "terminal":
                    group["terminal_id"] = "9" * 12
                elif mode == "accepted":
                    group["points"][0][5] = not group["points"][0][5]
                else:
                    group["reading"]["spn"] = 190
            with self.subTest(mode=mode), self.assertRaises(AssertionError):
                self.evidence(tamper)


if __name__ == "__main__":
    unittest.main()
