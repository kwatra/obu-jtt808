"""Offline CAN maintenance provenance and controller checks; no cloud or live data."""
from contextlib import redirect_stdout
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import tarfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from deploy.aws.dashboard import can_deploy, can_release as can, package_release, settings
from tests.test_dashboard_deployment_guards import TemporaryDirectory


class History:
    base, feature, initial, numeric, plots, docs, next = [str(n) * 40 for n in range(1, 8)]

    def __init__(self):
        tree = {path: b"original static asset\n" for path in settings.SERVED}
        tree[can.PREFIX + "index.html"] = b'<title>map</title>\n  <main id="workspace" tabindex="-1">\n'
        tree[can.PREFIX + "dashboard.css"] = b".masthead button.quiet:hover { color: var(--ink); }\n"
        tree.update({f"jtt808_server/{name}.py": b"original backend\n"
                     for name in ("dashboard", "service", "protocol", "config")})
        self.trees = {self.base: tree.copy()}
        tree[can.PREFIX + "index.html"] += b"undeployed active-only control\n"
        tree[can.PREFIX + "dashboard.css"] += b".undeployed-active-only {}\n"
        tree[can.OLD_JS] = b"undeployed active-only javascript\n"
        self.trees[self.feature] = tree.copy()
        tree[can.PREFIX + "index.html"] += b'  <nav class="page-links"><a href="/">Map</a><a href="/can">CAN</a></nav>\n'
        tree[can.PREFIX + "dashboard.css"] += b".page-links {}\n.page-links a {}\n"
        for path in set(can.FILES) - can.NAV_FILES:
            tree[path] = ("initial " + path + "\n").encode()
        self.trees[self.initial] = tree.copy()
        for pin, files in ((self.numeric, can.SIGNAL_FILES), (self.plots, can.PLOT_FILES),
                           (self.docs, []), (self.next, can.PLOT_FILES)):
            for path in files:
                tree[path] = (pin[:1] + " " + path + "\n").encode()
            self.trees[pin] = tree.copy()

    @staticmethod
    def config(base):
        return {"expectedPrevious": {
            "sourceCommit": base, "release": f"/opt/obu-jtt808/releases/live-{base}-20260915T120000Z",
            "manifestSha256": "a" * 64,
        }}

    def git(self, *args):
        if args[0] == "show":
            commit, path = args[1].split(":", 1)
            return self.trees[commit][path]
        if args[0] == "merge-base":
            assert list(self.trees).index(args[2]) <= list(self.trees).index(args[3]), "Not a Git ancestor"
            return b""
        if args[0] == "rev-parse":
            if args[1] == "origin/main":
                return self.next.encode()
            blob = self.git("show", args[1])
            return hashlib.sha1(b"blob " + str(len(blob)).encode() + b"\0" + blob).hexdigest().encode()
        if args[0] == "ls-tree":
            if args[-1] == "tests":
                return b"tests/dashboard_old.js\n"
            return "\n".join(sorted(self.trees[args[3]])).encode()
        if args[0] == "diff":
            index = args.index("--")
            before, after = (self.trees[pin] for pin in args[index - 2:index])
            names = sorted(path for path in set(before) | set(after) if before.get(path) != after.get(path))
            if "--name-status" not in args:
                return "\n".join(names).encode()
            return "".join(("A" if path not in before else "D" if path not in after else "M")
                           + "\0" + path + "\0" for path in names).encode()
        raise AssertionError(args)

    def specs(self):
        initial = can.build(self.initial, self.base, self.feature, self.config(self.base),
                            require_readback=False)[0]
        numeric = can.build_signals(self.numeric, self.initial, self.initial, self.config(self.initial),
                                    initial, require_readback=False)[0]
        plots = can.build_signals(self.plots, self.numeric, self.numeric, self.config(self.numeric),
                                  numeric, ancestor_spec=initial, require_readback=False)[0]
        return plots, numeric, initial


class CANFleetDeploymentTests(unittest.TestCase):
    def setUp(self):
        self.history = History()
        self.git = patch.object(package_release, "git", side_effect=self.history.git).start()
        self.addCleanup(patch.stopall)
        self.plots, self.numeric, self.initial = self.history.specs()

    def build_next(self, **kwargs):
        return can.build_signals(self.history.next, self.history.plots, self.history.docs,
                                  self.history.config(self.history.plots), self.plots,
                                  require_readback=False, ancestry_specs=[self.numeric, self.initial], **kwargs)

    def test_plot_to_plot_rederives_every_asset_and_keeps_exact_four_file_scope(self):
        spec, archive, payloads = self.build_next()
        self.assertEqual(spec["release_profile"], can.PLOTS_PROFILE)
        self.assertEqual(spec["runtime_changed_files"], can.PLOT_FILES)
        self.assertEqual(set(payloads), set(can.PLOT_FILES))
        self.assertEqual(can.additions(spec), set())
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as source:
            self.assertEqual(source.getnames(), can.PLOT_FILES)
            for member in source.getmembers():
                self.assertEqual(source.extractfile(member).read(), payloads[member.name])
                self.assertEqual((member.mode, member.mtime), (0o644, 0))
        for path in set(settings.SERVED):
            data = can.inherited_asset(self.plots, path, ancestry_specs=[self.numeric, self.initial])
            self.assertNotIn(b"undeployed", data)
            self.assertEqual(spec["served_files"][path], {"sha256": can.sha(data), "bytes": len(data)})
        self.assertEqual(self.build_next()[1], archive)
        next_inherited = can.validate_ancestry(spec, ancestry_specs=[self.plots, self.numeric, self.initial])
        self.assertEqual(next_inherited[can.OLD_JS], self.history.trees[self.history.base][can.OLD_JS])

    def test_initial_and_numeric_profiles_and_legacy_initial_argument_are_preserved(self):
        self.assertEqual(self.initial["runtime_changed_files"], can.FILES)
        self.assertEqual(self.numeric["runtime_changed_files"], can.SIGNAL_FILES)
        self.assertEqual(can.additions(self.numeric), can.SIGNAL_ADDITIONS)
        rebuilt = can.build_signals(
            self.history.plots, self.history.numeric, self.history.numeric,
            self.history.config(self.history.numeric), self.numeric,
            ancestor_spec=self.initial, require_readback=False)[0]
        self.assertEqual(rebuilt, self.plots)
        self.assertEqual(can.validate_ancestry(self.plots, self.initial, [self.numeric]),
                         can.validate_ancestry(self.plots, ancestry_specs=[self.numeric, self.initial]))

    def test_missing_reordered_repeated_extra_and_overlong_ancestry_is_rejected(self):
        for ancestors in ([], [self.initial], [self.initial, self.numeric],
                          [self.numeric, self.numeric, self.initial],
                          [self.numeric, self.initial, self.initial], [self.numeric] * can.MAX_SPEC_CHAIN):
            with self.subTest(ancestors=len(ancestors)), self.assertRaises(AssertionError):
                can.validate_ancestry(self.plots, ancestry_specs=ancestors)
        invalid = deepcopy(self.numeric)
        invalid["release_profile"] = can.PLOTS_PROFILE
        invalid["files"] = {path: invalid["files"][path] for path in can.PLOT_FILES}
        invalid["runtime_changed_files"] = can.PLOT_FILES.copy()
        with self.assertRaises(AssertionError):
            can.spec_chain(self.plots, ancestry_specs=[invalid, self.initial])

    def test_every_ancestor_payload_archive_backend_and_navigation_hash_is_recomputed(self):
        mutations = (
            lambda s: s.update(archive_sha256="f" * 64),
            lambda s: s.update(archive_bytes=s["archive_bytes"] + 1),
            lambda s: s["files"]["jtt808_server/dashboard.py"].update(sha256="f" * 64),
            lambda s: s["files"]["jtt808_server/dashboard.py"].update(git_blob="f" * 40),
            lambda s: s["files"]["jtt808_server/dashboard.py"].update(bytes=17),
            lambda s: s["baseline_backend_sha256_lf"].update({"jtt808_server/config.py": "f" * 64}),
            lambda s: s["served_files"][can.OLD_JS].update(sha256="f" * 64),
            lambda s: s["served_files"][can.PREFIX + "leaflet.js"].update(bytes=17),
            lambda s: s["derivations"][can.PREFIX + "index.html"].update(source_sha256="f" * 64),
        )
        for index in range(3):
            for mutation in mutations:
                chain = deepcopy([self.plots, self.numeric, self.initial])
                mutation(chain[index])
                with self.subTest(link=index, mutation=mutations.index(mutation)), self.assertRaises(AssertionError):
                    can.validate_ancestry(chain[0], ancestry_specs=chain[1:])

    def test_runtime_drift_scope_changes_and_non_ancestor_feature_base_fail_closed(self):
        original = deepcopy(self.history.trees)
        for target, path, operation in (
            (self.history.docs, "jtt808_server/config.py", "change"),
            (self.history.next, "jtt808_server/can_signals.py", "change"),
            (self.history.next, can.OLD_JS, "change"),
            (self.history.next, "config/devices.json", "change"),
            (self.history.next, can.PREFIX + "leaflet.js", "change"),
            (self.history.next, can.PREFIX + "can.js", "delete"),
            (self.history.next, can.PREFIX + "can.css", "unchanged"),
        ):
            self.history.trees = deepcopy(original)
            if operation == "delete":
                del self.history.trees[target][path]
            else:
                self.history.trees[target][path] = (original[self.history.plots][path]
                                                    if operation == "unchanged" else b"unexpected\n")
            with self.subTest(path=path, operation=operation), self.assertRaises(AssertionError):
                self.build_next()
        self.history.trees = original
        with self.assertRaises(AssertionError):
            can.build_signals(self.history.next, self.history.plots, self.history.numeric,
                              self.history.config(self.history.plots), self.plots,
                              ancestry_specs=[self.numeric, self.initial], require_readback=False)

    def test_preparation_freezes_chain_and_requires_fleet_browser_evidence(self):
        h = self.history
        fake_blob = lambda commit, path: h.git("show", commit + ":" + path) if path in h.trees[commit] else b"frozen helper\n"
        with TemporaryDirectory() as folder, patch.object(can_deploy.settings, "STATE", Path(folder)), \
                patch.object(can_deploy.deploy, "CONFIG", h.config(h.plots), create=True), \
                patch.object(can_deploy, "git_blob", side_effect=fake_blob), \
                patch.object(can_deploy.deploy, "command", return_value=b"tests/dashboard_old.js\n"), \
                patch.object(can_deploy.deploy, "run_browser", return_value={"browser_errors": 0}) as old_browser, \
                patch.object(can_deploy, "can_browser", return_value={
                    "actual_can_browser": True, "numeric_signal_browser": True, "fleet_browser": True}) as browser, \
                redirect_stdout(io.StringIO()):
            can_deploy.prepare(h.next, h.plots, h.docs, published=False,
                               previous_spec=self.plots, ancestry_specs=[self.numeric, self.initial])
            root = can_deploy.artifact_root(h.next)
            self.assertEqual(json.loads((root / "ancestor-can-specs.json").read_text()), [self.numeric, self.initial])
            browser.assert_called_once_with(root / "assets", h.next, signals=True, plots=True)
            old_browser.assert_called_once()
            proof = {"base": h.plots, "files": json.loads((root / "spec.json").read_text())["files"]}
            with patch.object(package_release, "readback", return_value=proof):
                can_deploy.validate_prepared(h.next, h.plots, h.docs, previous_spec=self.plots,
                                             ancestry_specs=[self.numeric, self.initial])
                evidence_file = root / "preparation.json"
                evidence = json.loads(evidence_file.read_text())
                evidence["can"]["fleet_browser"] = False
                evidence_file.write_text(json.dumps(evidence))
                with self.assertRaisesRegex(AssertionError, "Fleet/window"):
                    can_deploy.validate_prepared(h.next, h.plots, h.docs, previous_spec=self.plots,
                                                 ancestry_specs=[self.numeric, self.initial])
                evidence["can"]["fleet_browser"] = True
                evidence_file.write_text(json.dumps(evidence))
                (root / "ancestor-can-specs.json").write_text("[]")
                with self.assertRaises(AssertionError):
                    can_deploy.validate_prepared(h.next, h.plots, h.docs, previous_spec=self.plots,
                                                 ancestry_specs=[self.numeric, self.initial])

    def test_plot_browser_pins_fleet_harness_and_runs_exactly_five_cases(self):
        with patch.object(Path, "read_bytes", return_value=b"frozen\n"), \
                patch.object(can_deploy, "git_blob", return_value=b"frozen\n") as blob, \
                patch.object(can_deploy.deploy, "command", return_value=b"") as command:
            evidence = can_deploy.can_browser(Path("synthetic-assets"), self.history.next, signals=True, plots=True)
            script = command.call_args.args[0][-1]
            self.assertIn("tests.test_can_fleet_ui.CANFleetBrowserTests", script)
            self.assertIn("result.testsRun==5", script)
            for name in ("CANBrowserTests", "CANSignalBrowserTests", "CANHistoryBrowserTests", "CANPlotBrowserTests"):
                self.assertIn(name, script)
            self.assertIn(unittest.mock.call(self.history.next, "tests/can_fleet_browser.js"), blob.call_args_list)
            self.assertTrue(evidence["fleet_browser"])
            blob.side_effect = lambda commit, path: b"changed\n" if path.endswith("can_fleet_browser.js") else b"frozen\n"
            command.reset_mock()
            with self.assertRaises(AssertionError):
                can_deploy.can_browser(Path("synthetic-assets"), self.history.next, signals=True, plots=True)
            command.assert_not_called()

    def test_served_checks_include_fleet_case_and_preserve_exact_vendor_bytes(self):
        spec = self.build_next()[0]
        inherited = can.validate_ancestry(self.plots, ancestry_specs=[self.numeric, self.initial])
        blobs = {Path(path).name: data for path, data in inherited.items()}
        blobs.update({Path(path).name: self.history.trees[self.history.next][path] for path in can.NEW_FILES})
        previous = {"inherited_vendor_sha256": {
            can.PREFIX + name: can.sha(blobs[name]) for name in ("leaflet.js", "leaflet.css")},
            "live_asset_sha256": {can.OLD_JS: can.sha(blobs["dashboard.js"])}}

        def read(command, timeout):
            script = command[-1]
            for name in blobs:
                route = "/can" if name == "can.html" else "/" if name == "index.html" else "/assets/" + name
                if "http://127.0.0.1:9110" + route + "'" in script:
                    return blobs[name]
            raise AssertionError(script)

        with TemporaryDirectory() as folder, patch.object(can_deploy.guard, "ROOT", Path(folder)), \
                patch.object(can_deploy.deploy, "SSH", [], create=True), \
                patch.object(can_deploy.deploy, "HOST", "synthetic", create=True), \
                patch.object(can_deploy.deploy, "budget"), \
                patch.object(can_deploy.deploy, "read_command", side_effect=read), \
                patch.object(can_deploy.deploy, "run_browser", return_value={"browser_errors": 0}), \
                patch.object(can_deploy, "can_browser", return_value={"actual_can_browser": True}) as browser, \
                redirect_stdout(io.StringIO()):
            can_deploy.served_check(Path(folder), spec, previous, 1000)
            browser.assert_called_once_with(Path(folder) / "served-can-assets", self.history.next,
                                            signals=True, plots=True)


class CANFleetSummaryTests(unittest.TestCase):
    def response(self, url):
        parsed = urlsplit(url)
        query = parse_qs(parsed.query)
        self.queries.append((parsed.path, query))
        resolved = {"minimum_buses": int(query.get("active_min", ["3"])[0]), "matched": False,
                    "from": None, "to": None, "clamped": False, "partial_last_bucket": False}
        selected = query.get("terminal_id", [])
        filters = {"scope": "all" if query.get("scope") == ["all"] else "empty",
                   "from": None, "to": None, "terminal_ids": selected}
        if query.get("selection") == ["none"]:
            filters["selection"] = "none"
        response = {"filters": filters, "activity": {"bucket_seconds": 600, "resolved": resolved,
                    "receive": {"bins": []}}, "observed_buses": [{"terminal_id": terminal} for terminal in self.ids],
                    "counts": {"received": 0, "accepted": 0, "rejected": 0}, "uploads": [],
                    "history": {"readings": [], "series": [], "has_more": False},
                    "pagination": {"has_more": False}}
        if self.mutate:
            self.mutate(parsed.path, query, response)
        return json.dumps(response).encode()

    def setUp(self):
        self.ids = ["000000000001", "000000000002", "000000000003"]
        self.queries = []
        self.mutate = None
        self.http = patch.object(can.runtime(), "http_bytes", side_effect=self.response).start()
        self.addCleanup(patch.stopall)

    def test_quiet_historical_fleet_checks_presets_none_empty_and_repeated_selection_without_payload_export(self):
        result = can.fleet_window_summary()
        self.assertEqual([row["minimum_buses"] for row in result["presets"]], [1, 2, 3])
        self.assertTrue(result["active3_matches_location"])
        self.assertEqual(result["selected_terminals_checked"], 2)
        self.assertFalse(result["live_payload_exported"])
        self.assertEqual(self.queries[-1][1]["terminal_id"], self.ids[:2])
        self.assertIn(("/api/dashboard", {"fleet": ["all"], "activity": ["1"],
                                         "active_min": ["3"], "limit": ["1"]}), self.queries)
        self.assertNotIn(self.ids[0], json.dumps(result))

    def test_wrong_location_period_nonempty_none_and_unselected_history_are_rejected(self):
        def mismatched(path, query, data):
            if path == "/api/dashboard":
                data["activity"]["resolved"]["matched"] = True

        def nonempty(path, query, data):
            if "selection" in query:
                data["counts"]["received"] = 1

        def wrong_subset(path, query, data):
            if "terminal_id" in query:
                data["history"]["series"] = [{"terminal_id": self.ids[-1]}]

        for mutation in (mismatched, nonempty, wrong_subset):
            self.mutate = mutation
            with self.subTest(mutation=mutation.__name__), self.assertRaises(AssertionError):
                can.fleet_window_summary()

    def test_matching_completed_and_ongoing_periods_allow_only_snapshot_end_differences(self):
        def matching(path, query, data):
            if "active_min" in query and "selection" not in query:
                end = "2026-09-15T12:19:59.999Z"
                data["activity"]["resolved"].update(
                    matched=True, **{"from": "2026-09-15T12:00:00.000Z", "to": end},
                    end_exclusive="2026-09-15T12:20:00.000Z", run_from="2026-09-15T12:00:00.000Z",
                    partial_last_bucket=self.partial)
                if self.different_end and path == "/api/dashboard":
                    data["activity"]["resolved"]["to"] = "2026-09-15T12:19:59.998Z"
                data["filters"].update(scope="window", **{
                    key: data["activity"]["resolved"][key] for key in ("from", "to")})

        self.mutate = matching
        self.partial = self.different_end = False
        self.assertTrue(can.fleet_window_summary()["presets"][-1]["matched"])
        self.different_end = True
        with self.assertRaisesRegex(AssertionError, "active3 end differs"):
            can.fleet_window_summary()
        self.partial = True
        self.assertTrue(can.fleet_window_summary()["active3_matches_location"])


if __name__ == "__main__":
    unittest.main()
