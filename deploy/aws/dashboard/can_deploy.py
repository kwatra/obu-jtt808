"""Prepare/deploy the explicitly authorized initial CAN overlay on the existing pilot."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import time

try:
    from . import can_release as profile, cloud_guard as guard, deploy_window as deploy, settings
except ImportError:
    import can_release as profile
    import cloud_guard as guard
    import deploy_window as deploy
    import settings


def git_blob(commit, path):
    return deploy.command(["git", "show", commit + ":" + path])


def artifact_root(commit, *, source_identity=False, vidya=False, apc=False):
    assert settings.sha(commit, 40)
    return settings.STATE / (("apc-" if apc else "vidya-" if vidya else "source-identity-" if source_identity else "can-") + commit)


def can_browser(assets, commit, *, signals=False, plots=False, identity=False, vidya=False, apc=False,
                deadline=None):
    assert not plots or signals
    assert not identity or plots
    paths = ["tests/test_can_dashboard.py", "tests/can_dashboard_browser.js",
             "jtt808_server/protocol.py", "jtt808_server/dashboard.py"]
    cases = ["tests.test_can_dashboard.CANBrowserTests"]
    if signals:
        paths.extend(["jtt808_server/can_signals.py", "tests/test_can_signal_dashboard.py",
                      "tests/test_can_signals.py", "tests/test_can_protocol.py",
                      "tests/test_dashboard.py", "tests/test_dashboard_viewport_browser.py",
                      "tests/can_signals_browser.js", "tests/dashboard_cdp_support.js",
                      "tests/test_can_history.py", "tests/can_history_browser.js",
                      "tests/test_can_plots.py", "tests/can_plots_browser.js"])
        cases.append("tests.test_can_signal_dashboard.CANSignalBrowserTests")
        cases.append("tests.test_can_history.CANHistoryBrowserTests")
        cases.append("tests.test_can_plots.CANPlotBrowserTests")
    if plots:
        paths.extend(["tests/test_can_fleet_ui.py", "tests/can_fleet_browser.js"])
        cases.append("tests.test_can_fleet_ui.CANFleetBrowserTests")
    if identity:
        paths.extend(["tests/test_source_identity_browser.py", "tests/source_identity_browser.js",
                      "tests/test_source_bus_browser.py", "tests/source_bus_browser.js",
                      "tests/test_source_bus_identity.py", "jtt808_server/storage.py"])
        cases.append("tests.test_source_identity_browser.SourceIdentityBrowserTests")
        cases.append("tests.test_source_bus_browser.SourceBusBrowserTests")
    if vidya:
        assert identity
        paths.extend(["tests/test_vidya_signals.py", "tests/vidya_browser.js"])
        cases.append("tests.test_vidya_signals.VidyaBrowserTests")
        if b'id="can-dbc-source"' in (assets / "can.html").read_bytes():
            cases.append("tests.test_vidya_signals.VidyaDashboardTests."
                         "test_can_page_names_the_vidya_source_and_distinguishes_legacy")
    if apc:
        assert vidya
        paths.extend(["jtt808_server/apc.py", "tests/test_apc.py", "tests/apc_browser.js"])
        cases.append("tests.test_apc.APCBrowserTests")
    for path in paths:
        assert (settings.REPO / path).read_bytes().replace(b"\r\n", b"\n") == git_blob(commit, path)
    script = (
        "from pathlib import Path; from unittest.mock import patch; import unittest; "
        "from jtt808_server import dashboard\n"
        "with patch.object(dashboard,'ASSET_DIRECTORY',Path(" + repr(str(assets)) + ")):\n"
        " result=unittest.TextTestRunner(verbosity=1).run("
        "unittest.defaultTestLoader.loadTestsFromNames(" + repr(cases) + "))\n"
        " assert result.wasSuccessful() and result.testsRun==" + str(len(cases)) + " and not result.skipped\n"
    )
    environment = {"env": {**os.environ, "JTT808_TEST_BROWSER": settings.browser(deploy.CONFIG)}} if identity else {}
    deploy.command(["python", "-c", script],
                   timeout=deploy.remaining_timeout(deadline, 120) if deadline is not None else 120,
                   **environment)
    return {"actual_can_browser": True, "numeric_signal_browser": signals, "source_identity_browser": identity,
            "source_scoped_map_browser": identity,
            "fleet_browser": plots, "synthetic_only": True, **({"vidya_browser": True} if vidya else {}),
            **({"apc_browser": True} if apc else {})}


def identity_tools():
    try:
        from . import source_identity_deploy
    except ImportError:
        import source_identity_deploy
    return source_identity_deploy


def profile_browser(assets, spec, *, deadline=None):
    timing = {"deadline": deadline} if deadline is not None else {}
    if spec["release_profile"] in profile.APC_PROFILES:
        identity_tools().pin_sources(spec["commit"])
        return can_browser(assets, spec["commit"], signals=True, plots=True, identity=True, vidya=True,
                           apc=True, **timing)
    if spec["release_profile"] == profile.VIDYA_PROFILE:
        identity_tools().pin_sources(spec["commit"])
        return can_browser(assets, spec["commit"], signals=True, plots=True, identity=True, vidya=True)
    if spec["release_profile"] == profile.IDENTITY_PROFILE:
        identity_tools().pin_sources(spec["commit"])
        return can_browser(assets, spec["commit"], signals=True, plots=True, identity=True)
    return can_browser(assets, spec["commit"], signals=profile.numeric_profile(spec),
                       plots=spec["release_profile"] == profile.PLOTS_PROFILE)


def read_browser_proof(source):
    source = Path(source)
    prior = json.loads((source / "preparation.json").read_text(encoding="utf-8"))
    actual = {path.relative_to(source).as_posix() for path in source.rglob("*") if path.is_file()}
    assert actual == set(prior["files"]) | {"preparation.json"}
    for path, expected in prior["files"].items():
        assert profile.sha((source / path).read_bytes()) == expected, "Prior browser evidence changed"
    return {"spec_json": (source / "spec.json").read_bytes().decode("utf-8"),
            "preparation_json": (source / "preparation.json").read_bytes().decode("utf-8")}


def reused_browser_evidence(proof, spec):
    assert profile.source_ip_profile(spec), "Browser reuse is restricted to source-IP maintenance"
    previous = json.loads(proof["spec_json"])
    evidence = json.loads(proof["preparation_json"])
    profile.runtime().admitted_spec(previous, **profile.admission_flags(previous))
    assert profile.source_ip_profile(previous)
    assert evidence["files"]["spec.json"] == profile.sha(proof["spec_json"].encode())
    assert previous["served_files"] == spec["served_files"], "Previously tested assets differ"
    for path, value in spec["served_files"].items():
        assert evidence["files"]["assets/" + Path(path).name] == value["sha256"]
    assert evidence["location"]["browser_errors"] == 0
    assert all(evidence["can"].get(key) is True for key in (
        "actual_can_browser", "numeric_signal_browser", "source_identity_browser",
        "source_scoped_map_browser", "fleet_browser", "vidya_browser", "apc_browser"))
    assert evidence["browser_seconds"] < 60
    deploy.command(["git", "merge-base", "--is-ancestor", previous["commit"], spec["commit"]])
    return {key: evidence[key] for key in ("location", "can", "browser_seconds")} | {
        "browser_reused_from": previous["commit"]}


def prepare(commit, base, feature_base, *, published=True, previous_spec=None, ancestor_spec=None,
            ancestry_specs=(), source_identity=False, vidya=False, apc=False, binary_decoder=False,
            accept_binary=False, source_ip_independent=False, runtime_source=None,
            reuse_browser_evidence=None):
    assert not (vidya or apc) or source_identity
    assert not (vidya and apc)
    assert not binary_decoder or apc
    assert not accept_binary or binary_decoder
    assert not source_ip_independent or accept_binary
    assert previous_spec is not None or (ancestor_spec is None and not ancestry_specs)
    if source_identity:
        assert previous_spec is not None
        identity_tools().pin_sources(commit)
    builder = profile.build_apc if apc else profile.build_vidya if vidya else profile.build_source_identity if source_identity else profile.build_signals if previous_spec else profile.build
    extra = {"previous_spec": previous_spec} if previous_spec else {}
    if binary_decoder:
        extra["binary_decoder"] = True
    if accept_binary:
        extra["accept_binary"] = True
    if source_ip_independent:
        extra["source_ip_independent"] = True
    if runtime_source:
        extra["runtime_source"] = runtime_source
    if ancestor_spec:
        extra["ancestor_spec"] = ancestor_spec
    if ancestry_specs:
        extra["ancestry_specs"] = ancestry_specs
    spec, archive, payloads = builder(commit, base, feature_base, deploy.CONFIG,
                                      require_readback=published, **extra)
    root = artifact_root(commit, source_identity=source_identity, **({"vidya": True} if vidya else {}),
                         **({"apc": True} if apc else {}))
    assert not root.exists(), "CAN preparation is immutable; inspect previous attempt"
    root.mkdir()
    assets, tests, helpers = root / "assets", root / "base-tests", root / "helpers"
    assets.mkdir()
    tests.mkdir()
    helpers.mkdir()
    for path in spec["served_files"]:
        blob = payloads[path] if path in payloads else (
            git_blob(base, path) if source_identity and path in (
                profile.NEW_FILES | (profile.APC_ASSETS if source_ip_independent else set())) else
            profile.inherited_asset(previous_spec, path, ancestor_spec, ancestry_specs)
            if previous_spec else git_blob(base, path))
        assert profile.sha(blob) == spec["served_files"][path]["sha256"]
        (assets / Path(path).name).write_bytes(blob)
    map_base = (profile.spec_chain(previous_spec, ancestor_spec, ancestry_specs)[-1]["baseline_commit"]
                if previous_spec else base)
    paths = deploy.command(["git", "ls-tree", "-r", "--name-only", map_base, "--", "tests"]).decode().splitlines()
    for path in paths:
        if path.endswith(".js"):
            target = tests / Path(path).relative_to("tests")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(git_blob(map_base, path))
    helper_names = ["remote_release.py", "can_release.py"] + (["source_identity.py"] if source_identity else [])
    for name in helper_names:
        (helpers / name).write_bytes(git_blob(commit, "deploy/aws/dashboard/" + name))
    identity_unit_evidence = identity_tools().run_identity_tests(commit) if source_identity else None
    decoder_evidence = identity_tools().run_decoder_tests(commit) if binary_decoder else None
    source_ip_evidence = identity_tools().run_source_ip_tests(commit) if source_ip_independent else None
    if reuse_browser_evidence:
        proof = read_browser_proof(reuse_browser_evidence)
        evidence = reused_browser_evidence(proof, spec)
        (root / "source-browser-evidence.json").write_text(json.dumps(proof), encoding="utf-8")
    else:
        started = time.monotonic()
        evidence = {"location": deploy.run_browser(tests, assets, 120),
                    "can": profile_browser(assets, spec)}
        evidence["browser_seconds"] = time.monotonic() - started
    assert evidence["browser_seconds"] < 60, "Browser verification exceeds CAN rollback budget"
    (root / "payload.tar.gz").write_bytes(archive)
    (root / "spec.json").write_text(json.dumps(spec, indent=2), encoding="utf-8")
    if previous_spec:
        (root / "previous-can-spec.json").write_text(json.dumps(previous_spec, indent=2), encoding="utf-8")
    if ancestor_spec:
        (root / "initial-can-spec.json").write_text(json.dumps(ancestor_spec, indent=2), encoding="utf-8")
    if ancestry_specs:
        (root / "ancestor-can-specs.json").write_text(json.dumps(list(ancestry_specs), indent=2), encoding="utf-8")
    if source_identity:
        evidence["settings_sha256"] = settings.settings_digest(deploy.CONFIG)
        evidence["source_identity_profile"] = True
        evidence["source_identity_tests"] = identity_unit_evidence
    if binary_decoder:
        evidence["binary_decoder_tests"] = decoder_evidence
    if source_ip_independent:
        evidence["source_ip_policy_tests"] = source_ip_evidence
    evidence["files"] = {path.relative_to(root).as_posix(): profile.sha(path.read_bytes())
                         for path in root.rglob("*") if path.is_file()}
    (root / "preparation.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    print(json.dumps({"kind": "can_prepared", "commit": commit, "artifact_directory": str(root),
                      "browser_seconds": evidence["browser_seconds"], "runtime_files": spec["runtime_changed_files"]}), flush=True)


def validate_prepared(commit, base, feature_base, *, previous_spec=None, ancestor_spec=None, ancestry_specs=(),
                      source_identity=False, vidya=False, apc=False, binary_decoder=False, accept_binary=False,
                      source_ip_independent=False, runtime_source=None):
    assert not (vidya or apc) or source_identity
    assert not (vidya and apc)
    assert not binary_decoder or apc
    assert not accept_binary or binary_decoder
    assert not source_ip_independent or accept_binary
    assert previous_spec is not None or (ancestor_spec is None and not ancestry_specs)
    root = artifact_root(commit, source_identity=source_identity, **({"vidya": True} if vidya else {}),
                         **({"apc": True} if apc else {}))
    builder = profile.build_apc if apc else profile.build_vidya if vidya else profile.build_source_identity if source_identity else profile.build_signals if previous_spec else profile.build
    extra = {"previous_spec": previous_spec} if previous_spec else {}
    if binary_decoder:
        extra["binary_decoder"] = True
    if accept_binary:
        extra["accept_binary"] = True
    if source_ip_independent:
        extra["source_ip_independent"] = True
    if runtime_source:
        extra["runtime_source"] = runtime_source
    if ancestor_spec:
        extra["ancestor_spec"] = ancestor_spec
    if ancestry_specs:
        extra["ancestry_specs"] = ancestry_specs
    spec, archive, _ = builder(commit, base, feature_base, deploy.CONFIG, **extra)
    if previous_spec:
        assert json.loads((root / "previous-can-spec.json").read_text()) == previous_spec
    if ancestor_spec:
        assert json.loads((root / "initial-can-spec.json").read_text()) == ancestor_spec
    if ancestry_specs:
        assert json.loads((root / "ancestor-can-specs.json").read_text()) == list(ancestry_specs)
    assert json.loads((root / "spec.json").read_text()) == spec
    assert (root / "payload.tar.gz").read_bytes() == archive, "Prepared archive differs from frozen source"
    evidence = json.loads((root / "preparation.json").read_text())
    assert evidence["browser_seconds"] < 60
    actual = {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()}
    assert actual == set(evidence["files"]) | {"preparation.json"}
    for path, expected in evidence["files"].items():
        assert profile.sha((root / path).read_bytes()) == expected
    if "browser_reused_from" in evidence:
        proof = json.loads((root / "source-browser-evidence.json").read_text(encoding="utf-8"))
        assert all(evidence[key] == value for key, value in reused_browser_evidence(proof, spec).items())
    assert evidence["can"]["actual_can_browser"] and evidence["location"]["browser_errors"] == 0
    if previous_spec:
        assert evidence["can"]["numeric_signal_browser"]
    if spec["release_profile"] == profile.PLOTS_PROFILE:
        assert evidence["can"]["fleet_browser"], "Fleet/window browser verification is required"
    if source_identity:
        assert evidence["source_identity_profile"] is True
        assert evidence["settings_sha256"] == settings.settings_digest(deploy.CONFIG), "Prepared settings changed"
        assert evidence["can"]["source_identity_browser"] is True and evidence["can"]["fleet_browser"] is True
        assert evidence["can"]["source_scoped_map_browser"] is True
        assert evidence["source_identity_tests"] == {
            "tests_run": identity_tools().identity_test_count(commit), "failures": 0, "skipped": 0}
        identity_tools().validate_frozen(root, spec, previous_spec, ancestor_spec, ancestry_specs)
    if vidya or apc:
        assert evidence["can"]["vidya_browser"] is True
        if spec["runtime_changed_files"] == profile.VIDYA_NOTICE_FILES:
            assert b'id="can-dbc-source"' in (root / "assets" / "can.html").read_bytes()
    if apc:
        assert evidence["can"]["apc_browser"] is True
    if binary_decoder:
        assert evidence["binary_decoder_tests"] == {
            "tests_run": identity_tools().decoder_test_count(commit), "failures": 0, "skipped": 0}
    if source_ip_independent:
        assert evidence["source_ip_policy_tests"]["roaming_source_verified"] is True
    return root, spec


def served_check(root, spec, previous, deadline, *, adaptive=False, skip_browser=False):
    deploy.budget(deadline, 0 if adaptive else 280)
    timing = {"deadline": deadline} if adaptive else {}
    folder = guard.ROOT / "served-can-assets"
    folder.mkdir()
    inherited = {**previous["inherited_vendor_sha256"], profile.OLD_JS: previous["live_asset_sha256"][profile.OLD_JS]}
    for path, value in spec["served_files"].items():
        name = Path(path).name
        route = ("/apc" if name == "apc.html" else "/can" if name == "can.html"
                 else "/" if name == "index.html" else "/assets/" + name)
        code = "import sys,urllib.request;sys.stdout.buffer.write(urllib.request.urlopen(" + repr(
            "http://127.0.0.1:9110" + route) + ",timeout=15).read())"
        blob = deploy.read_command(["ssh", *deploy.SSH, deploy.HOST, "python3 -c " + shlex.quote(code)],
                                   30, **timing)
        assert profile.sha(blob) == inherited.get(path, value["sha256"]), "Served asset mismatch: " + name
        (folder / name).write_bytes(blob)
    if skip_browser:
        proof = json.loads((root / "source-browser-evidence.json").read_text(encoding="utf-8"))
        reused = reused_browser_evidence(proof, spec)
        result = {"kind": "can_served_assets_verified", "browser_checks_skipped": True,
                  "browser_reused_from": reused["browser_reused_from"], "live_payload_exported": False}
        (guard.ROOT / "served-assets.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result), flush=True)
        return
    result = {"kind": "can_served_browser_verified",
              "location": deploy.run_browser(
                  root / "base-tests", folder,
                  deploy.remaining_timeout(deadline, 90) if adaptive else 90),
              "can": profile_browser(folder, spec, **timing),
              "live_payload_exported": False}
    (guard.ROOT / "served-browser.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps({"kind": result["kind"], "location_browser_errors": result["location"]["browser_errors"],
                      "actual_can_browser": True, "live_payload_exported": False}), flush=True)


def remote_action(operation, shell, *, timeout, read_only=False, source_identity=False, deadline=None):
    started = time.monotonic()
    try:
        timing = {"deadline": deadline} if deadline is not None else {}
        result = deploy.remote(shell, timeout=timeout, read_only=read_only, **timing)
    except subprocess.TimeoutExpired as error:
        if source_identity:
            phases = []
            for line in (error.stdout or b"").splitlines():
                try:
                    value = json.loads(line)
                except (ValueError, UnicodeDecodeError):
                    continue
                if (isinstance(value, dict) and value.get("kind") == "verification_phase"
                        and value.get("phase") in {"runtime_integrity", "dashboard_api",
                                                   "database_preservation", "profile_api",
                                                   "continuity_observation", "complete"}
                        and isinstance(value.get("elapsed_seconds"), (int, float))):
                    phases.append({name: value[name] for name in ("phase", "elapsed_seconds")})
            print(json.dumps({"kind": "source_identity_command_timeout", "operation": operation,
                              "timeout_seconds": error.timeout,
                              "elapsed_seconds": round(time.monotonic() - started, 3),
                              "verification_phases": phases}), flush=True)
        raise
    if source_identity:
        print(json.dumps({"kind": "source_identity_command_completed", "operation": operation,
                          "elapsed_seconds": round(time.monotonic() - started, 3)}), flush=True)
    return result


def execute(commit, base, feature_base, watchdog_run, *, previous_spec=None, historical_data=False,
            ancestor_spec=None, ancestry_specs=(), source_identity=False, vidya=False, apc=False,
            stage_only=False, staged_work=None, binary_decoder=False, accept_binary=False,
            allow_quiet_fleet=False, source_ip_independent=False, runtime_source=None,
            skip_browser_checks=False):
    assert not (stage_only and staged_work), "Choose staging or staged activation, not both"
    assert not (stage_only or staged_work) or (source_identity and not historical_data)
    assert not allow_quiet_fleet or (apc and binary_decoder and accept_binary)
    assert not skip_browser_checks or source_ip_independent, (
        "Skipping browsers is restricted to source-IP maintenance")
    if staged_work:
        assert re.fullmatch(r"/var/backups/obu-jtt808/live-dashboard-" + re.escape(commit[:12])
                            + r"-\d{8}T\d{6}Z", staged_work), "Staged work must name this frozen source"
    root, spec = validate_prepared(commit, base, feature_base, previous_spec=previous_spec,
                                   ancestor_spec=ancestor_spec, ancestry_specs=ancestry_specs,
                                   source_identity=source_identity, **({"vidya": True} if vidya else {}),
                                   **({"apc": True} if apc else {}),
                                   **({"binary_decoder": True} if binary_decoder else {}),
                                   **({"accept_binary": True} if accept_binary else {}),
                                   **({"source_ip_independent": True} if source_ip_independent else {}),
                                   **({"runtime_source": runtime_source} if runtime_source else {}))
    if skip_browser_checks:
        reused_browser_evidence(json.loads((root / "source-browser-evidence.json").read_text()), spec)
    assert not historical_data or profile.numeric_profile(spec)
    deploy.trust_files()
    assert guard.NETWORK and guard.MUTATIONS
    assert deploy.command(["gh", "api", "repos/" + settings.REPOSITORY + "/git/ref/heads/main",
                           "--jq", ".object.sha"]).decode().strip() == commit
    guard.require_watchdog(watchdog_run)
    upload = ".can-release-" + commit[:12]
    controller = "/var/backups/obu-jtt808/controller-can-" + commit[:12]
    script = controller + "/remote_release.py"
    work = None
    attempted_activation = False
    try:
        guard.open_window(watchdog_run)
        if staged_work:
            ready = remote_action("staged-status",
                f"sudo python3 {script} staged-status --work {shlex.quote(staged_work)}",
                timeout=45, read_only=True, source_identity=True)[-1]
            assert ready["kind"] == "staged_ready" and ready["work"] == staged_work
            assert ready["commit"] == commit and ready["can_spec"] == spec, "Staged source/spec differs"
            work, previous = staged_work, ready["before"]
        else:
            deploy.command(["ssh", *deploy.SSH, deploy.HOST, f"umask 077; mkdir {upload}"])
            helpers = ["remote_release.py", "can_release.py"] + (["source_identity.py"] if source_identity else [])
            deploy.command(["scp", *deploy.SSH, *[str(root / "helpers" / name) for name in helpers], str(root / "payload.tar.gz"),
                            str(root / "spec.json"), deploy.HOST + ":" + upload + "/"])
            deploy.command(["ssh", *deploy.SSH, deploy.HOST,
                            f"sudo install -d -m 700 {controller} && "
                            "sudo install -m 700 " + " ".join(upload + "/" + name for name in helpers) + f" {controller}/ && "
                            f"sudo install -m 600 {upload}/payload.tar.gz {upload}/spec.json {controller}/"])
            staged = remote_action("stage",
                f"sudo python3 {script} stage --commit {commit} --archive {controller}/payload.tar.gz "
                f"--spec {controller}/spec.json "
                + ("--apc-profile" if apc else "--vidya-profile" if vidya else "--source-identity-profile" if source_identity else "--can-profile")
                + (" --binary-decoder" if binary_decoder else "")
                + (" --accept-binary" if accept_binary else "") + " --authorize-change"
                + (" --source-ip-independent" if source_ip_independent else "")
                + (" --allow-quiet-fleet" if allow_quiet_fleet else "")
                + (" --historical-data" if historical_data else ""), timeout=300, source_identity=source_identity)
            work = next(row["work"] for row in staged if row["kind"] == "staged_not_activated")
            previous = next(row for row in staged if row["kind"] == "preflight")
        assert work.startswith("/var/backups/obu-jtt808/live-dashboard-" + commit[:12] + "-")
        if source_identity:
            deploy.verify_inherited_vendor(spec, previous["inherited_vendor_sha256"])
        guard.check("temporary")
        if stage_only:
            receipt = {"kind": "can_staging_complete", "commit": commit, "work": work,
                       "application_activated": False}
            (guard.ROOT / "can-staged.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
            print(json.dumps(receipt), flush=True)
            return
        seconds = profile.verification_seconds(spec)
        guard.require_watchdog(watchdog_run, minimum_remaining=seconds + 60)
        deadline = time.monotonic() + seconds
        timing = {"deadline": deadline} if accept_binary else {}
        attempted_activation = True
        remote_action("activate", f"sudo python3 {script} activate --work {work} --authorize-change",
                      timeout=None if accept_binary else 90, source_identity=source_identity, **timing)
        served_check(root, spec, previous, deadline, **({"adaptive": True} if accept_binary else {}),
                     **({"skip_browser": True} if skip_browser_checks else {}))
        for _ in range(1 if historical_data else 4):
            # Include all three read-only SSH attempts plus their retry pauses.
            deploy.budget(deadline, 0 if accept_binary else 170 if source_identity else 70)
            time.sleep(30)
            result = remote_action("observe" if source_identity else "verify",
                                   f"sudo python3 {script} verify --work {work}"
                                   + (" --observation-only" if source_identity else ""),
                                   timeout=45, read_only=True, source_identity=source_identity, **timing)[-1]
        profile.require_ingest(result)
        if not historical_data and not source_identity:
            assert deploy.ingest_observed(result, False)
        deploy.budget(deadline, 0 if accept_binary else 130 if source_identity else 80)
        guard.check("temporary")
        guard.public_checks()
        guard.require_watchdog(watchdog_run, minimum_remaining=150 if source_identity else 120)
        if source_identity:
            assert deploy.command(["gh", "api", "repos/" + settings.REPOSITORY + "/git/ref/heads/main",
                                   "--jq", ".object.sha"],
                                  timeout=deploy.remaining_timeout(deadline, 20) if accept_binary else 20
                                  ).decode().strip() == commit, (
                "Published main moved during source-identity verification")
            deploy.budget(deadline, 0 if accept_binary else 90)
        finalized = remote_action("finalize", f"sudo python3 {script} finalize --work {work} --authorize-change",
                                  timeout=None if accept_binary else 90 if source_identity else 60,
                                  source_identity=source_identity, **timing)[-1]
        (guard.ROOT / "can-finalized.json").write_text(json.dumps(finalized, indent=2), encoding="utf-8")
        print(json.dumps({"kind": "can_deployment_complete", "commit": commit, "work": work,
                          "release_profile": spec["release_profile"],
                          "can": finalized["can"], "manifest_sha256": finalized["manifest_sha256"]}), flush=True)
    except Exception:
        if attempted_activation and work:
            try:
                deploy.command(["ssh", *deploy.SSH, deploy.HOST, f"sudo bash {work}/rollback.sh"], timeout=120)
                deploy.remote(f"sudo python3 {script} recovery-status --work {work}", timeout=60, read_only=True)
            except Exception:
                print(json.dumps({"kind": "can_recovery_unconfirmed", "work": work,
                                  "action": "Inspect independent VM rollback before retrying"}), flush=True)
        raise
    finally:
        guard.restore()
        final = guard.public_checks()
        assert not final["reachable"][22]
        guard.retire_watchdog(watchdog_run)
        (guard.ROOT / "can-firewall-final.json").write_text(json.dumps(final, indent=2), encoding="utf-8")
        print(json.dumps({"kind": "can_firewall_restored", **final}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("commit")
    parser.add_argument("--base", required=True)
    parser.add_argument("--feature-base", required=True)
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--local-only-prepare", action="store_true")
    parser.add_argument("--watchdog-run")
    parser.add_argument("--historical-data", action="store_true",
                        help="Explicit debug rollout verified using retained numeric CAN rather than live buses")
    parser.add_argument("--previous-can-spec", type=Path,
                        help="Immediate initial-CAN, numeric or plot predecessor spec")
    parser.add_argument("--initial-can-spec", type=Path,
                        help="Original CAN map provenance (legacy alias for the oldest ancestry spec)")
    parser.add_argument("--ancestor-can-spec", type=Path, action="append", default=[],
                        help="Repeat ancestors newest-to-oldest after the predecessor; end at initial CAN "
                             "(at most 16 specs including predecessor and --initial-can-spec)")
    settings.arguments(parser, network=True, mutation=True, window=True)
    args = parser.parse_args()
    if not args.prepare:
        settings.permissions(args, mutation=True)
        assert args.window and args.watchdog_run
        assert not args.local_only_prepare
    deploy.configure(settings.load(args.settings), args.window,
                     network=args.allow_network, mutations=args.authorize_change)
    deploy.SSH += ["-o", "HostKeyAlgorithms=ssh-ed25519"]
    previous_spec = json.loads(args.previous_can_spec.read_text()) if args.previous_can_spec else None
    ancestor_spec = json.loads(args.initial_can_spec.read_text()) if args.initial_can_spec else None
    ancestry_specs = [json.loads(path.read_text()) for path in args.ancestor_can_spec]
    if args.prepare:
        prepare(args.commit, args.base, args.feature_base, published=not args.local_only_prepare,
                previous_spec=previous_spec, ancestor_spec=ancestor_spec, ancestry_specs=ancestry_specs)
    else:
        execute(args.commit, args.base, args.feature_base, args.watchdog_run, previous_spec=previous_spec,
                historical_data=args.historical_data, ancestor_spec=ancestor_spec, ancestry_specs=ancestry_specs)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(json.dumps({"kind": "can_release_failed", "category": type(error).__name__,
                          "message": str(error) if isinstance(error, AssertionError) else
                          "Check retained evidence; do not blindly retry cloud mutations"}), flush=True)
        raise SystemExit(1)
