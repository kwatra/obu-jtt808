"""Offline controller tests: no AWS, SSH, GitHub, browser, or credential access."""
from contextlib import redirect_stdout
from copy import deepcopy
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from deploy.aws.dashboard import cloud_guard as guard
from deploy.aws.dashboard import deploy_window as deploy
from deploy.aws.dashboard import package_release as package
from deploy.aws.dashboard import remote_release as remote
from deploy.aws.dashboard import settings, verify_main
from deploy.aws.dashboard import inspect_window
from tests.test_dashboard_deployment_guards import TemporaryDirectory

BASE, COMMIT = "a" * 40, "b" * 40
PREVIOUS = "/opt/obu-jtt808/releases/live-" + BASE + "-20260101T000000Z"


def config():
    value = json.loads((settings.CODE / "local-settings.example.json").read_text())
    value.update(reviewed=True, account="123456789012", region="ap-south-1",
                 profile="synthetic", instance="synthetic-pilot", staticIpResource="synthetic-ip",
                 instanceArn="arn:aws:lightsail:ap-south-1:123456789012:Instance/" + "1" * 8 + "-1111-1111-1111-" + "1" * 12,
                 keyPath=str(Path.home() / ".ssh" / "synthetic-not-read"),
                 knownHostsPath=str(Path.home() / ".ssh" / "synthetic-known-hosts-not-read"),
                 knownHostsSha256="c" * 64,
                 expectedPrevious={"sourceCommit": BASE, "release": PREVIOUS, "manifestSha256": "d" * 64})
    return settings.validate(value, settings.CODE)


def baseline(value):
    original = deepcopy(value["reviewedFirewall"])
    temporary = deepcopy(original)
    next(p for p in temporary if p["fromPort"] == 22)["cidrs"].append("203.0.113.10/32")
    return {"account": value["account"], "region": value["region"], "instance": value["instance"],
            "ip": value["ip"], "controller": "203.0.113.10", "captured_epoch": 100,
            "settings_sha256": settings.settings_digest(value), "baseline": original, "temporary": temporary}


class SettingsTests(unittest.TestCase):
    def test_existing_public_ingest_requires_explicit_preserve_only_opt_in(self):
        value = config()
        next(p for p in value["reviewedFirewall"] if p["fromPort"] == 6807)["cidrs"] = ["0.0.0.0/0"]
        with self.assertRaises(ValueError):
            settings.validate(value, settings.CODE)
        value["preservePublicIngest"] = True
        loaded = settings.validate(value, settings.CODE)
        record = baseline(loaded)
        with patch.object(guard, "CONFIG", loaded):
            guard.validate_baseline(record)
            changed = deepcopy(record)
            next(p for p in changed["temporary"] if p["fromPort"] == 6807)["cidrs"] = ["192.0.2.1/32"]
            with self.assertRaises(AssertionError):
                guard.validate_baseline(changed)
        for port, cidrs in ((22, ["0.0.0.0/0"]), (6807, ["0.0.0.0/0", "192.0.2.1/32"]),
                            (6807, ["192.0.2.0/24"])):
            candidate = deepcopy(value)
            next(p for p in candidate["reviewedFirewall"] if p["fromPort"] == port)["cidrs"] = cidrs
            with self.subTest(port=port, cidrs=cidrs), self.assertRaises(ValueError):
                settings.validate(candidate, settings.CODE)
        value["preservePublicIngest"] = "true"
        with self.assertRaises(ValueError):
            settings.validate(value, settings.CODE)

    def test_example_is_not_cloud_authorization(self):
        with self.assertRaisesRegex(ValueError, "reviewed"):
            settings.load(settings.CODE / "local-settings.example.json")

    def test_schema_rejects_unknown_credentials_bad_arn_and_public_ingest(self):
        value = config()
        for field, replacement in (("awsSecretAccessKey", "never-output-this-secret"),
                                   ("instanceArn", "arn:aws:lightsail:wrong:target"),
                                   ("account", "invalid")):
            candidate = deepcopy(value)
            candidate[field] = replacement
            with self.subTest(field=field), self.assertRaises(ValueError):
                settings.validate(candidate, settings.CODE)
        for port in (22, 6807):
            candidate = deepcopy(value)
            next(p for p in candidate["reviewedFirewall"] if p["fromPort"] == port)["cidrs"] = ["0.0.0.0/0"]
            with self.assertRaises(ValueError):
                settings.validate(candidate, settings.CODE)

    def test_paths_are_settings_relative_and_git_is_location_independent(self):
        value = config()
        value["keyPath"] = "synthetic-key"
        value["knownHostsPath"] = "synthetic-hosts"
        base = Path.home() / ".ssh"
        loaded = settings.validate(value, base)
        self.assertEqual(Path(loaded["keyPath"]), (base / "synthetic-key").resolve())
        self.assertEqual(settings.REPO, Path(__file__).resolve().parents[1])
        result = SimpleNamespace(returncode=0, stdout=b"ok")
        with patch.object(package.subprocess, "run", return_value=result) as run:
            self.assertEqual(package.git("status", "--short"), b"ok")
            self.assertEqual(run.call_args.kwargs["cwd"], settings.REPO)
        value["keyPath"] = str(settings.REPO / "key.pem")
        with self.assertRaises(ValueError):
            settings.validate(value, base)

    def test_remote_admission_never_contains_controller_credentials_or_paths(self):
        value = config()
        admission = settings.admission(value)
        self.assertEqual(set(admission), {"expected_previous_release", "expected_previous_source",
                                         "expected_previous_manifest"})
        serialized = json.dumps(admission)
        for key in ("keyPath", "knownHostsPath", "profile", "browserPath"):
            self.assertNotIn(key, serialized)
            if value[key]:
                self.assertNotIn(value[key], serialized)

    def test_network_and_mutation_authorization_are_independent(self):
        for network, mutation in ((False, False), (True, False), (False, True)):
            args = SimpleNamespace(allow_network=network, authorize_change=mutation)
            with self.assertRaises(ValueError):
                settings.permissions(args, mutation=True)
        settings.permissions(SimpleNamespace(allow_network=True, authorize_change=True), mutation=True)
        with self.assertRaises(ValueError):
            settings.window_path("../outside")

    def test_browser_explicit_override_and_fail_closed(self):
        with TemporaryDirectory() as folder:
            browser = Path(folder) / "browser.exe"
            browser.write_bytes(b"synthetic-not-executed")
            self.assertEqual(settings.browser({"browserPath": str(browser)}), str(browser))
            # Avoid clearing/repopulating native Windows environment variables.
            with patch.object(settings.os, "environ", {**os.environ, "JTT808_TEST_BROWSER": str(browser)}):
                self.assertEqual(settings.browser(), str(browser))
            with self.assertRaises(ValueError):
                settings.browser({"browserPath": str(browser) + ".absent"})

    def test_help_and_imports_never_load_settings_or_start_operations(self):
        modules = ("cloud_guard", "deploy_window", "remote_release", "package_release",
                   "inspect_window", "verify_main", "settings")
        with TemporaryDirectory() as folder:
            for name in modules:
                with self.subTest(module=name):
                    result = subprocess.run(
                        [sys.executable, str(settings.CODE / (name + ".py")), "--help"],
                        cwd=folder, capture_output=True, text=True, timeout=15)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIn("usage:", result.stdout)
            code = (
                "from unittest.mock import patch; import importlib; "
                "mods=" + repr(modules) + "; "
                "\nwith patch('subprocess.run',side_effect=AssertionError('subprocess on import')), "
                "patch('urllib.request.urlopen',side_effect=AssertionError('network on import')), "
                "patch('pathlib.Path.read_text',side_effect=AssertionError('config on import')), "
                "patch('pathlib.Path.read_bytes',side_effect=AssertionError('keys on import')):"
                "\n for name in mods: importlib.import_module('deploy.aws.dashboard.'+name)"
            )
            result = subprocess.run([sys.executable, "-c", code], cwd=settings.REPO,
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_cli_failure_does_not_echo_private_settings(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "operator.json"
            value = config()
            value["awsSecretAccessKey"] = "synthetic-must-not-appear"
            path.write_text(json.dumps(value))
            result = subprocess.run([sys.executable, str(settings.CODE / "settings.py"),
                                     "--settings", str(path)], cwd=folder,
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 1)
            self.assertNotIn("synthetic-must-not-appear", result.stdout + result.stderr)
            self.assertNotIn(str(path), result.stdout + result.stderr)


class FirewallTests(unittest.TestCase):
    def test_exact_aws_identity_static_attachment_and_region_are_pinned(self):
        value = config()
        who = {"Account": value["account"], "Arn": "synthetic-principal"}
        instance = {"name": value["instance"], "arn": value["instanceArn"],
                    "location": {"regionName": value["region"]}, "publicIpAddress": value["ip"],
                    "isStaticIp": True, "state": {"name": "running"}}
        static = {"name": value["staticIpResource"], "ipAddress": value["ip"],
                  "attachedTo": value["instance"], "isAttached": True,
                  "location": {"regionName": value["region"]}}
        for drift in (None, "account", "arn", "attachment", "region", "ip"):
            identity, vm, address = deepcopy(who), deepcopy(instance), deepcopy(static)
            if drift == "account": identity["Account"] = "0" * 12
            if drift == "arn": vm["arn"] = vm["arn"].replace("11111111", "22222222")
            if drift == "attachment": address["attachedTo"] = "another-instance"
            if drift == "region": vm["location"]["regionName"] = "another-region"
            if drift == "ip": address["ipAddress"] = "192.0.2.11"
            with self.subTest(drift=drift), patch.multiple(
                    guard, CONFIG=value, ACCOUNT=value["account"], INSTANCE=value["instance"],
                    PROFILE=value["profile"], REGION=value["region"], IP=value["ip"]), \
                    patch.object(guard, "aws", side_effect=[identity, {"instance": vm}, {"staticIp": address}]), \
                    patch.object(guard.subprocess, "check_output", return_value=value["region"]):
                if drift is None:
                    self.assertEqual(guard.identity()["ip"], value["ip"])
                else:
                    with self.assertRaises(AssertionError):
                        guard.identity()

    def test_stale_settings_baseline_and_non_ssh_delta_rejected(self):
        value = config()
        record = baseline(value)
        with patch.object(guard, "CONFIG", value), patch.object(guard.time, "time", return_value=1001):
            with self.assertRaisesRegex(AssertionError, "Stale"):
                guard.validate_baseline(record, fresh=True)
            guard.validate_baseline(record)
            changed = deepcopy(record)
            changed["temporary"][1]["cidrs"] = ["0.0.0.0/0", "203.0.113.10/32"]
            with self.assertRaises(AssertionError):
                guard.validate_baseline(changed)
            changed = deepcopy(record)
            changed["settings_sha256"] = "0" * 64
            with self.assertRaises(AssertionError):
                guard.validate_baseline(changed)

    def test_open_only_adds_controller_ssh_after_identity_and_fresh_readback(self):
        value, record = config(), baseline(config())
        with TemporaryDirectory() as folder, patch.object(guard, "ROOT", Path(folder)), \
                patch.object(guard, "CONFIG", value), patch.object(guard, "INSTANCE", value["instance"]), \
                patch.object(guard, "require_watchdog"), patch.object(guard, "check", return_value=record), \
                patch.object(guard.time, "time", return_value=200), patch.object(guard, "log"), \
                patch.object(guard, "ports", return_value=record["temporary"]), \
                patch.object(guard.urllib.request, "urlopen") as public_ip, \
                patch.object(guard, "aws", return_value={"operations": [{"id": "synthetic-open"}]}) as aws, \
                redirect_stdout(io.StringIO()):
            public_ip.return_value.read.return_value = b"203.0.113.10"
            guard.open_window("e" * 32)
            request = json.loads((Path(folder) / "ssh-add.json").read_text())
            self.assertEqual(request, {"instanceName": value["instance"], "portInfo": {
                "fromPort": 22, "toPort": 22, "protocol": "tcp", "cidrs": ["203.0.113.10/32"]}})
            self.assertEqual(aws.call_args.args[:2], ("lightsail", "open-instance-public-ports"))

    def test_restore_removes_only_owned_delta_and_reports_unrelated_drift(self):
        value, record = config(), baseline(config())
        drift = deepcopy(record["temporary"])
        next(p for p in drift if p["fromPort"] == 6807)["cidrs"] += ["203.0.113.55/32"]
        after = deepcopy(drift)
        next(p for p in after if p["fromPort"] == 22)["cidrs"].remove("203.0.113.10/32")
        with patch.object(guard, "CONFIG", value), patch.object(guard, "INSTANCE", value["instance"]), \
                patch.object(guard, "identity"), patch.object(guard, "log"), \
                patch.object(guard.time, "sleep"), patch.object(guard, "ports", side_effect=[drift] + [after] * 12), \
                patch.object(guard, "aws", return_value={}) as aws:
            with self.assertRaisesRegex(RuntimeError, "NOT"):
                guard.restore(record)
            aws.assert_called_once()
            args = aws.call_args.args
            self.assertEqual(args[:2], ("lightsail", "close-instance-public-ports"))
            self.assertEqual(json.loads(args[3])["portInfo"],
                             {"fromPort": 22, "toPort": 22, "protocol": "tcp", "cidrs": ["203.0.113.10/32"]})
        with patch.object(guard, "CONFIG", value), patch.object(guard, "identity"), \
                patch.object(guard, "ports", return_value=after), patch.object(guard, "aws") as aws:
            with self.assertRaisesRegex(RuntimeError, "absent"):
                guard.restore(record)
            aws.assert_not_called()

    def test_mutations_are_not_retried_and_unapproved_aws_actions_are_refused(self):
        with patch.object(guard, "CONFIG", config()), patch.object(guard, "NETWORK", True), \
                patch.object(guard, "MUTATIONS", True), \
                patch.object(guard.subprocess, "run", return_value=SimpleNamespace(returncode=1, stdout="secret")) as run:
            with self.assertRaises(RuntimeError):
                guard.aws("lightsail", "close-instance-public-ports")
            run.assert_called_once()
            self.assertEqual(run.call_args.kwargs["env"]["AWS_MAX_ATTEMPTS"], "1")
            with self.assertRaises(ValueError):
                guard.aws("lightsail", "put-instance-public-ports")
            self.assertEqual(run.call_count, 1)

    def test_watchdog_creation_heartbeat_deadline_and_baseline_pins(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            record = root / "baseline.json"
            record.write_text("{}")
            state = {"run_id": "e" * 32, "state": "armed", "seconds": 720, "pid": 123,
                     "process_created": 111, "heartbeat_monotonic": 99,
                     "deadline_monotonic": 720, "baseline_sha256": hashlib.sha256(b"{}").hexdigest()}
            target = root / ("watchdog-" + state["run_id"] + ".json")
            with patch.object(guard, "ROOT", root), patch.object(guard, "BASELINE", record), \
                    patch.object(guard, "process_identity", return_value=111), \
                    patch.object(guard.time, "monotonic", return_value=100):
                target.write_text(json.dumps(state))
                guard.require_watchdog(state["run_id"])
                for key, bad in (("process_created", 222), ("heartbeat_monotonic", 80),
                                 ("deadline_monotonic", 699), ("baseline_sha256", "0" * 64)):
                    modified = {**state, key: bad}
                    target.write_text(json.dumps(modified))
                    with self.subTest(key=key), self.assertRaises(AssertionError):
                        guard.require_watchdog(state["run_id"])


class PackageTests(unittest.TestCase):
    def blobs(self):
        return {name: (name + "\n").encode() for name in (*settings.SERVED, "jtt808_server/dashboard.py",
                                                       "jtt808_server/storage.py")}

    def git_fake(self, root, changed, *, bad_status="M", crlf=False):
        blobs = self.blobs()
        calls = []
        def git(*args):
            calls.append(args)
            if args[0] == "merge-base":
                return b""
            if args[0] == "rev-parse":
                return (COMMIT if ":" not in args[1] else "f" * 40).encode()
            if args[0] == "diff":
                return "".join(bad_status + "\0" + path + "\0" for path in changed).encode()
            if args[0] == "ls-tree":
                return b"jtt808_server/dashboard.py\njtt808_server/storage.py\n"
            if args[0] == "show":
                return blobs[args[1].split(":", 1)[1]]
            if "archive" in args:
                archive = Path(args[args.index("-o") + 1])
                with tarfile.open(archive, "w:gz") as target:
                    for name in changed:
                        data = blobs[name].replace(b"\n", b"\r\n") if crlf else blobs[name]
                        info = tarfile.TarInfo(name)
                        info.size = len(data)
                        target.addfile(info, io.BytesIO(data))
                return b""
            raise AssertionError(args)
        proof = {"commit": COMMIT, "base": BASE, "main_start": COMMIT, "main_end": COMMIT,
                 "reference_read": "main", "all_changed_files_byte_equal": True,
                 "files": {name: {"sha256": hashlib.sha256(data).hexdigest()} for name, data in blobs.items()}}
        (root / ("main-readback-" + COMMIT + ".json")).write_text(json.dumps(proof))
        return git, calls

    def test_original_four_and_css_only_packages_keep_baseline_backend_hashes(self):
        for changed in (sorted(settings.ASSETS), ["jtt808_server/dashboard_assets/dashboard.css"]):
            with self.subTest(changed=changed), TemporaryDirectory() as folder:
                root = Path(folder)
                fake, calls = self.git_fake(root, changed)
                with patch.object(package, "ROOT", root), patch.object(package, "git", side_effect=fake), \
                        redirect_stdout(io.StringIO()):
                    spec = package.package(COMMIT, BASE, config())
                self.assertEqual(spec["runtime_changed_files"], changed)
                self.assertEqual(set(spec["files"]), set(changed))
                self.assertEqual(set(spec["baseline_backend_sha256_lf"]),
                                 {"jtt808_server/dashboard.py", "jtt808_server/storage.py"})
                remote.admitted_spec(spec)
                for args in calls:
                    self.assertNotIn(args[0], {"config", "checkout", "reset", "add", "commit", "update-index"})
                self.assertFalse(any(p.name.endswith(".key") for p in root.iterdir()))

    def test_docs_only_is_explicit_no_deployment_and_has_no_archive(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            fake, calls = self.git_fake(root, [])
            output = io.StringIO()
            with patch.object(package, "ROOT", root), patch.object(package, "git", side_effect=fake), redirect_stdout(output):
                self.assertIsNone(package.package(COMMIT, BASE, config()))
            self.assertFalse(json.loads(output.getvalue())["deployment_required"])
            self.assertFalse(list(root.glob("assets-*")))
            self.assertFalse(any("archive" in args for args in calls))

    def test_forbidden_runtime_add_delete_and_crlf_archive_fail_closed(self):
        for changed, status, crlf in ((["jtt808_server/storage.py"], "M", False),
                                     ([settings.ASSETS[0]], "A", False),
                                     ([settings.ASSETS[0]], "D", False),
                                     ([settings.ASSETS[0]], "M", True)):
            with self.subTest(changed=changed, status=status, crlf=crlf), TemporaryDirectory() as folder:
                root = Path(folder)
                fake, _ = self.git_fake(root, changed, bad_status=status, crlf=crlf)
                with patch.object(package, "ROOT", root), patch.object(package, "git", side_effect=fake), \
                        self.assertRaises(AssertionError):
                    package.package(COMMIT, BASE, config())

    def test_stale_expected_baseline_and_remote_unknown_fields_are_rejected(self):
        with self.assertRaisesRegex(AssertionError, "Base differs"):
            package.package(COMMIT, "e" * 40, config())
        expected = settings.admission(config())
        remote.previous_matches(Path(PREVIOUS), "d" * 64, BASE, expected)
        for previous, manifest, source in ((PREVIOUS + "-stale", "d" * 64, BASE),
                                           (PREVIOUS, "0" * 64, BASE), (PREVIOUS, "d" * 64, "0" * 40)):
            with self.assertRaises(AssertionError):
                remote.previous_matches(Path(previous), manifest, source, expected)
        with self.assertRaises(AssertionError):
            remote.admitted_spec({"keyPath": "should-never-transfer"})


class MainReadbackTests(unittest.TestCase):
    def test_non_utf8_blob_fallback_preserves_bytes_and_rejects_drift(self):
        payload = b"DBC \xd6\xd0\r\n"
        blob_sha = hashlib.sha1(b"blob " + str(len(payload)).encode() + b"\0" + payload).hexdigest()
        for drift in (None, "main_blob", "blob_bytes", "size", "moving_main"):
            heads = [COMMIT.encode(), (("c" * 40) if drift == "moving_main" else COMMIT).encode()]
            def output(*args):
                if args[:2] == ("git", "merge-base"):
                    return b""
                if args[:2] == ("git", "diff"):
                    return b"A\0dbc/vendor.dbc\0"
                if args[:2] == ("git", "show"):
                    return payload
                if args[-2:] == ("--jq", ".object.sha"):
                    return heads.pop(0)
                if "-H" in args:
                    return b"re-encoded response"
                if "/contents/" in args[-1]:
                    return json.dumps({"sha": "f" * 40 if drift == "main_blob" else blob_sha,
                                       "size": len(payload) + (drift == "size")}).encode()
                self.assertTrue(args[-1].endswith("/git/blobs/" + blob_sha))
                data = b"altered bytes" if drift == "blob_bytes" else payload
                return json.dumps({"sha": blob_sha, "size": len(data), "encoding": "base64",
                                   "content": base64.b64encode(data).decode() + "\n"}).encode()
            with self.subTest(drift=drift), TemporaryDirectory() as folder, \
                    patch.object(settings, "STATE", Path(folder)), \
                    patch.object(verify_main, "output", side_effect=output), redirect_stdout(io.StringIO()):
                if drift:
                    with self.assertRaises(AssertionError):
                        verify_main.verify(BASE, COMMIT)
                    self.assertFalse((Path(folder) / ("main-readback-" + COMMIT + ".json")).exists())
                else:
                    result = verify_main.verify(BASE, COMMIT)
                    self.assertEqual(result["files"]["dbc/vendor.dbc"]["sha256"], hashlib.sha256(payload).hexdigest())

    def test_main_start_end_byte_readback_and_safe_url_encoding(self):
        payload = b"synthetic\n"
        calls = []
        def output(*args):
            calls.append(args)
            if args[:2] == ("git", "merge-base"):
                return b""
            if args[:2] == ("git", "diff"):
                return b"M\0docs/a #b.md\0"
            if args[:2] == ("git", "show"):
                return payload
            if args[-2:] == ("--jq", ".object.sha"):
                return COMMIT.encode()
            return payload
        with TemporaryDirectory() as folder, patch.object(settings, "STATE", Path(folder)), \
                patch.object(verify_main, "output", side_effect=output), redirect_stdout(io.StringIO()):
            evidence = verify_main.verify(BASE, COMMIT)
            self.assertEqual(evidence["main_start"], evidence["main_end"])
            self.assertTrue((Path(folder) / ("main-readback-" + COMMIT + ".json")).is_file())
        self.assertTrue(any("/contents/docs/a%20%23b.md?ref=main" in str(args) for args in calls))

    def test_destructive_changes_and_moving_main_produce_no_success_artifact(self):
        for destructive in (True, False):
            heads = [COMMIT.encode(), ("c" * 40).encode()]
            def output(*args):
                if args[:2] == ("git", "merge-base"):
                    return b""
                if args[:2] == ("git", "diff"):
                    return b"D\0deleted.md\0" if destructive else b"A\0added.md\0"
                if args[-2:] == ("--jq", ".object.sha"):
                    return heads.pop(0)
                return b"same bytes"
            with self.subTest(destructive=destructive), TemporaryDirectory() as folder, \
                    patch.object(settings, "STATE", Path(folder)), \
                    patch.object(verify_main, "output", side_effect=output):
                with self.assertRaises(AssertionError):
                    verify_main.verify(BASE, COMMIT)
                self.assertFalse((Path(folder) / ("main-readback-" + COMMIT + ".json")).exists())


class HarnessTests(unittest.TestCase):
    def test_frozen_dependency_membership_and_hashes_are_checked_against_git(self):
        names = ["tests/" + name for name in (
            "dashboard_rewrite_core.js", "dashboard_rewrite_browser.js",
            "dashboard_report_window_browser.js", "dashboard_report_window_fixture.js",
            "dashboard_cdp_support.js", "dashboard_activity.js", "dashboard_activity_fixture.js",
            "another_committed_dependency.js")]
        frozen = {name: (name + "\n").encode() for name in names}
        frozen.update({name: (name + "\n").encode() for name in settings.SERVED})
        def command(args):
            if args[1] == "ls-tree":
                return "\n".join(names).encode()
            return frozen[args[2].split(":", 1)[1]]
        with TemporaryDirectory() as folder:
            root = Path(folder)
            prepared = root / ("prepared-" + COMMIT)
            hashes = {}
            for source, data in frozen.items():
                name = source if source.startswith("tests/") else "assets/" + source.rsplit("/", 1)[-1]
                path = prepared / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
                hashes[name] = hashlib.sha256(data).hexdigest()
            evidence = {"commit": COMMIT, "browser_seconds": 1, "files": hashes}
            (prepared / "evidence.json").write_text(json.dumps(evidence))
            with patch.object(deploy, "ROOT", root), patch.object(deploy, "command", side_effect=command):
                self.assertEqual(deploy.prepared_harnesses(COMMIT), prepared / "tests")
                name = "tests/dashboard_activity_fixture.js"
                (prepared / name).write_bytes(b"tampered")
                evidence["files"][name] = hashlib.sha256(b"tampered").hexdigest()
                (prepared / "evidence.json").write_text(json.dumps(evidence))
                with self.assertRaises(AssertionError):
                    deploy.prepared_harnesses(COMMIT)
                (prepared / name).unlink()
                with self.assertRaisesRegex(AssertionError, "missing"):
                    deploy.prepared_harnesses(COMMIT)

    def test_broad_native_and_activity_contracts_are_not_relaxed(self):
        broad = {"semantic_checks": "passed", "real_leaflet_viewports": [{}] * 27,
                 "viewport_failures": [], "browser_errors": 0, "csp_violations": 0,
                 "maximum_concurrent_dashboard_requests": 1, "synthetic_only": True}
        slider = {"browser_errors": 0, "maximum_concurrent_dashboard_requests": 1,
                  "viewports": ["desktop", "mobile"], "native_input_checks": 8}
        activity = {"passed": True, "default": "active3", "maximumActive": 1}
        for case in (None, "viewport", "errors", "concurrency", "native", "activity"):
            first, second, third = deepcopy(broad), deepcopy(slider), deepcopy(activity)
            if case == "viewport": first["real_leaflet_viewports"] = [{}] * 26
            if case == "errors": first["browser_errors"] = 1
            if case == "concurrency": first["maximum_concurrent_dashboard_requests"] = 2
            if case == "native": second["native_input_checks"] = 7
            if case == "activity": third["default"] = "active1"
            with self.subTest(case=case), patch.object(settings, "browser", return_value="synthetic-browser"), \
                    patch.object(deploy, "command", side_effect=[json.dumps(x).encode() for x in (first, second, third)]):
                if case is None:
                    self.assertEqual(deploy.run_browser(Path("tests"), Path("assets"), 90)["activity_controller"], activity)
                else:
                    with self.assertRaises(AssertionError):
                        deploy.run_browser(Path("tests"), Path("assets"), 90)

    def test_inspection_transport_failure_still_restores_and_checks_public_boundary(self):
        with patch.object(deploy, "trust_files"), patch.object(guard, "require_watchdog"), \
                patch.object(guard, "open_window"), patch.object(guard, "probe", return_value=(22, True)), \
                patch.object(deploy, "command", side_effect=RuntimeError("synthetic connection failure")), \
                patch.object(guard, "restore") as restore, patch.object(guard, "public_checks",
                    return_value={"reachable": {22: False}}) as public, redirect_stdout(io.StringIO()):
            with self.assertRaises(RuntimeError):
                inspect_window.inspect("a" * 32)
            restore.assert_called_once()
            public.assert_called_once()


if __name__ == "__main__":
    unittest.main()
