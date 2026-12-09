"""Run the approved release inside a finally-restored bounded SSH window."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time

try:
    from . import cloud_guard as guard, settings, package_release, remote_release
except ImportError:
    import cloud_guard as guard
    import settings
    import package_release
    import remote_release

ROOT = settings.STATE
REPO = settings.REPO
CONFIG = KEY = HOSTS = HOST = None
SSH = []
LOG = ROOT / "release-results.jsonl"


def configure(value, window=None, *, network=False, mutations=False):
    global CONFIG, KEY, HOSTS, SSH, HOST
    settings.unoptimized()
    CONFIG = value
    ROOT.mkdir(parents=True, exist_ok=True)
    KEY, HOSTS = Path(value["keyPath"]), Path(value["knownHostsPath"])
    SSH = ["-i", str(KEY), "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
           "-o", "ConnectTimeout=12", "-o", "StrictHostKeyChecking=yes",
           "-o", "GlobalKnownHostsFile=" + os.devnull,
           "-o", "UserKnownHostsFile=" + str(HOSTS)]
    HOST = value["sshUser"] + "@" + value["ip"]
    if window:
        guard.configure(value, window, network=network, mutations=mutations)


def trust_files():
    assert CONFIG is not None and KEY.is_file() and HOSTS.is_file(), "Operator SSH files absent"
    assert hashlib.sha256(HOSTS.read_bytes()).hexdigest() == CONFIG["knownHostsSha256"], "SSH trust pin drift"


class SSHTransportError(RuntimeError):
    pass


def command(args, timeout=300, *, env=None, input_bytes=None, cwd=None):
    result = subprocess.run(args, capture_output=True, timeout=timeout, cwd=cwd or REPO,
                            env=env, input=input_bytes)
    if result.returncode:
        text = result.stdout.decode("utf-8", errors="replace")
        for line in text.splitlines():
            if line.startswith("{"):
                try:
                    value = json.loads(line)
                    if value.get("kind"):
                        print(json.dumps(value), flush=True)
                        with LOG.open("a", encoding="utf-8") as file:
                            file.write(json.dumps(value) + "\n")
                except ValueError: pass
        diagnostic = result.stderr.decode("utf-8", errors="replace").lower()
        if args[0] == "ssh" and result.returncode == 255 and any(
            message in diagnostic for message in (
                "connection reset", "connection closed", "connection timed out",
                "connection refused", "network is unreachable", "broken pipe",
            )
        ):
            raise SSHTransportError("SSH transport interrupted during readback")
        raise RuntimeError(f"{args[0]} failed with code {result.returncode}; stderr not emitted")
    return result.stdout


def read_command(args, timeout, *, deadline=None):
    for attempt in range(3):
        try:
            limit = remaining_timeout(deadline, timeout) if deadline is not None else timeout
            return command(args, limit)
        except SSHTransportError:
            if attempt == 2:
                raise
            print(json.dumps({"kind": "read_only_ssh_retry", "attempt": attempt + 1}), flush=True)
            time.sleep(2)


def remote(shell, timeout=300, *, read_only=False, deadline=None):
    assert timeout is not None or deadline is not None, "A command timeout or rollback deadline is required"
    runner = read_command if read_only else command
    timing = {"deadline": deadline} if read_only and deadline is not None else {}
    if deadline is not None:
        timeout = remaining_timeout(deadline, timeout)
    output = runner(["ssh", *SSH, HOST, shell], timeout, **timing).decode("utf-8")
    objects = []
    for line in output.splitlines():
        value = json.loads(line)
        objects.append(value)
        print(json.dumps(value), flush=True)
        with LOG.open("a", encoding="utf-8") as file:
            file.write(json.dumps(value) + "\n")
    return objects


def fetch_static(name):
    url_path = "/" if name == "index.html" else "/assets/" + name
    code = ("import sys,urllib.request;"
            f"sys.stdout.buffer.write(urllib.request.urlopen('http://127.0.0.1:9110{url_path}',timeout=15).read())")
    return read_command(["ssh", *SSH, HOST, "python3 -c " + shlex.quote(code)], timeout=30)


def verify_inherited_vendor(spec, hashes):
    evidence = {}
    for asset, sha in hashes.items():
        name = asset.rsplit("/", 1)[-1]
        data = fetch_static(name)
        blob = command(["git", "show", "origin/main:" + asset])
        assert hashlib.sha256(data).hexdigest() == sha, "Inherited served/disk asset mismatch: " + name
        assert data.replace(b"\r\n", b"\n") == blob, "Inherited vendor differs beyond CRLF: " + name
        evidence[asset] = {"served_sha256": sha, "main_sha256": spec["served_files"][asset]["sha256"],
                           "difference": "none" if data == blob else "CRLF only; runtime preserved unchanged",
                           "bytes": len(data)}
    value = {"kind": "inherited_vendor_verified_before_activation", "files": evidence}
    print(json.dumps(value), flush=True)
    with LOG.open("a", encoding="utf-8") as file:
        file.write(json.dumps(value) + "\n")
    return hashes


def prepare(commit):
    assert re.fullmatch(r"[0-9a-f]{40}", commit)
    assert command(["git", "rev-parse", "origin/main"]).decode().strip() == commit
    prepared = ROOT / ("prepared-" + commit)
    prepared.mkdir()
    harnesses, target = prepared / "tests", prepared / "assets"
    harnesses.mkdir()
    target.mkdir()
    paths = command(["git", "ls-tree", "-r", "--name-only", commit, "--", "tests"]).decode().splitlines()
    required = {"tests/dashboard_rewrite_core.js", "tests/dashboard_rewrite_browser.js",
                "tests/dashboard_report_window_browser.js", "tests/dashboard_report_window_fixture.js",
                "tests/dashboard_cdp_support.js", "tests/dashboard_activity.js",
                "tests/dashboard_activity_fixture.js"}
    assert required.issubset(paths), "Required harnesses are absent from the frozen commit"
    hashes = {}
    for path in paths:
        if not path.endswith(".js"):
            continue
        relative = Path(path).relative_to("tests")
        assert ".." not in relative.parts
        blob = command(["git", "show", commit + ":" + path])
        assert blob == command(["git", "show", "origin/main:" + path])
        destination = harnesses / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(blob)
        hashes[destination.relative_to(prepared).as_posix()] = hashlib.sha256(blob).hexdigest()
    for name in ("dashboard.js", "dashboard.css", "index.html", "leaflet.js", "leaflet.css"):
        blob = command(["git", "show", commit + ":jtt808_server/dashboard_assets/" + name])
        (target / name).write_bytes(blob)
        hashes["assets/" + name] = hashlib.sha256(blob).hexdigest()
    core_evidence = []
    for zone in ("UTC", "America/Los_Angeles", "Asia/Tokyo"):
        output = command(["node", str(harnesses / "dashboard_rewrite_core.js"), str(target)],
                         timeout=30, env={**os.environ, "TZ": zone})
        evidence = json.loads(output)
        assert evidence["core_cases"] >= 10 and evidence["synthetic_only"]
        core_evidence.append(evidence)
    started = time.monotonic()
    browser_evidence = run_browser(harnesses, target, 150)
    elapsed = time.monotonic() - started
    assert elapsed < 45, "Browser validation does not fit the approved release budget"
    evidence = {"commit": commit, "files": hashes, "core_evidence": core_evidence,
                "browser_seconds": elapsed, "real_browser_evidence": browser_evidence}
    (prepared / "evidence.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    print(json.dumps({"kind": "predeployment_harnesses_ready", **evidence}), flush=True)


def run_browser(harnesses, target, timeout):
    browser = settings.browser(CONFIG)
    output = command(["node", str(harnesses / "dashboard_rewrite_browser.js"), str(target),
                      browser], timeout=timeout, cwd=ROOT)
    browser_evidence = json.loads(output)
    assert browser_evidence["semantic_checks"] == "passed"
    assert len(browser_evidence["real_leaflet_viewports"]) >= 27
    assert browser_evidence["viewport_failures"] == []
    assert browser_evidence["browser_errors"] == browser_evidence["csp_violations"] == 0
    assert browser_evidence["maximum_concurrent_dashboard_requests"] == 1
    assert browser_evidence["synthetic_only"]
    slider_output = command(["node", str(harnesses / "dashboard_report_window_browser.js"), str(target),
                             browser], timeout=timeout, cwd=ROOT)
    slider = json.loads(slider_output)
    assert slider["browser_errors"] == 0
    assert slider["maximum_concurrent_dashboard_requests"] == 1
    assert slider["viewports"] == ["desktop", "mobile"]
    assert slider["native_input_checks"] == 8
    browser_evidence["custom_report_window"] = slider
    activity = json.loads(command(["node", str(harnesses / "dashboard_activity.js"), str(target)],
                                  timeout=30))
    assert activity["passed"] and activity["default"] == "active3" and activity["maximumActive"] == 1
    browser_evidence["activity_controller"] = activity
    return browser_evidence


def prepared_harnesses(commit):
    directory = ROOT / ("prepared-" + commit)
    evidence = json.loads((directory / "evidence.json").read_text())
    assert evidence["commit"] == commit and evidence["browser_seconds"] < 45
    required = {"tests/dashboard_rewrite_core.js", "tests/dashboard_rewrite_browser.js",
                "tests/dashboard_report_window_browser.js", "tests/dashboard_report_window_fixture.js",
                "tests/dashboard_cdp_support.js", "tests/dashboard_activity.js",
                "tests/dashboard_activity_fixture.js"}
    assert required.issubset(evidence["files"])
    committed_tests = command(["git", "ls-tree", "-r", "--name-only", commit, "--", "tests"]).decode().splitlines()
    expected = {path for path in committed_tests if path.endswith(".js")} | {
        "assets/" + path.rsplit("/", 1)[-1] for path in settings.SERVED}
    assert set(evidence["files"]) == expected, "Prepared set must contain every committed JS dependency"
    actual = {path.relative_to(directory).as_posix() for path in directory.rglob("*") if path.is_file()}
    assert actual == set(evidence["files"]) | {"evidence.json"}, "Unexpected or missing prepared file"
    for path, sha in evidence["files"].items():
        assert ".." not in Path(path).parts and not Path(path).is_absolute()
        assert hashlib.sha256((directory / path).read_bytes()).hexdigest() == sha
        frozen = ("tests/" + path[len("tests/"):]) if path.startswith("tests/") else (
            "jtt808_server/dashboard_assets/" + path[len("assets/"):])
        assert path.startswith(("tests/", "assets/"))
        assert hashlib.sha256(command(["git", "show", commit + ":" + frozen])).hexdigest() == sha
    return directory / "tests"


def budget(deadline, seconds):
    assert deadline - time.monotonic() > seconds + 60, "Validation budget exhausted; roll back with margin"


def remaining_timeout(deadline, maximum=None):
    remaining = deadline - time.monotonic() - 60
    assert remaining > 0, "Validation budget exhausted; roll back with margin"
    return remaining if maximum is None else min(maximum, remaining)


def ingest_observed(result, allow_quiet_fleet):
    growth = result["growth_since_restart"]
    required = ["raw_frames", "accepted", "approved_fleet_raw", "approved_fleet_accepted"]
    if result["preflight_ingest_state"] == "active":
        required.extend(["currently_active_raw", "currently_active_accepted"])
    if all(growth[name] > 0 for name in required):
        return True
    assert allow_quiet_fleet and result["preflight_ingest_state"] == "quiet_no_recent_traffic"
    assert growth["raw_frames"] == 0 and result["growth_since_backup"]["raw_frames"] == 0, (
        "Traffic arrived without verified post-restart approved ingestion; cannot use the quiet-fleet exception")
    return False


def fetch_assets(spec, inherited_hashes, harnesses, deadline):
    target = ROOT / ("served-" + spec["commit"] + "-" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()))
    target.mkdir()
    budget(deadline, 360)
    for path, expected in spec["served_files"].items():
        name = path.rsplit("/", 1)[-1]
        data = fetch_static(name)
        assert hashlib.sha256(data).hexdigest() == inherited_hashes.get(path, expected["sha256"]), name
        (target / name).write_bytes(data)
    browser_evidence = run_browser(harnesses, target, 90)
    return {"served_byte_hashes_verified": True, "committed_dom_harness_passed": True,
            "real_browser_evidence": browser_evidence,
            "live_payload_exported": False}


def deploy(commit, watchdog_run, allow_quiet_fleet=False, recovery_work=None):
    assert re.fullmatch(r"[0-9a-f]{40}", commit)
    assert command(["git", "rev-parse", "origin/main"]).decode().strip() == commit
    spec_path = ROOT / ("spec-" + commit + ".json")
    archive = ROOT / ("assets-" + commit + ".tar.gz")
    spec = json.loads(spec_path.read_text())
    assert spec["commit"] == commit
    trust_files()
    remote_release.admitted_spec(spec)
    assert all(spec[key] == value for key, value in settings.admission(CONFIG).items()), "Package baseline is stale"
    assert spec["runtime_changed_files"] == package_release.admitted_changes(spec["baseline_commit"], commit)
    proof = package_release.readback(commit)
    assert proof["base"] == spec["baseline_commit"]
    for name, info in spec["files"].items():
        blob = command(["git", "show", commit + ":" + name])
        assert info["sha256"] == hashlib.sha256(blob).hexdigest() == proof["files"][name]["sha256"]
    for name, sha in spec["baseline_backend_sha256_lf"].items():
        blob = command(["git", "show", spec["baseline_commit"] + ":" + name])
        assert hashlib.sha256(blob.replace(b"\r\n", b"\n")).hexdigest() == sha
    for name, info in spec["served_files"].items():
        assert hashlib.sha256(command(["git", "show", commit + ":" + name])).hexdigest() == info["sha256"]
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == spec["archive_sha256"]
    harnesses = prepared_harnesses(commit)
    assert guard.NETWORK and guard.MUTATIONS
    published = command(["gh", "api", "repos/" + settings.REPOSITORY + "/git/ref/heads/main",
                         "--jq", ".object.sha"], timeout=60).decode().strip()
    assert published == commit, "Published main moved after package admission"
    guard.require_watchdog(watchdog_run)
    work = None
    activated = False
    upload = ".live-dashboard-" + commit[:12]
    controller = "/var/backups/obu-jtt808/controller-" + commit[:12]
    script = controller + "/remote_release.py"
    try:
        guard.open_window(watchdog_run)
        for _ in range(15):
            if guard.probe(22)[1]: break
            time.sleep(2)
        else: raise RuntimeError("SSH not reachable after authorized window")
        if recovery_work:
            assert recovery_work.startswith("/var/backups/obu-jtt808/live-dashboard-" + commit[:12] + "-")
            recovery = remote(f"sudo python3 {script} recovery-status --work {shlex.quote(recovery_work)}",
                              timeout=60, read_only=True)[-1]
            assert recovery["outcome"] == "rolled_back", "Previous attempt was not confirmed rolled back"
        command(["ssh", *SSH, HOST, f"umask 077; mkdir -p {upload}; chmod 700 {upload}"])
        command(["scp", *SSH, str(settings.CODE / "remote_release.py"), str(archive), str(spec_path), HOST + ":" + upload + "/"])
        command(["ssh", *SSH, HOST,
                 f"sudo install -d -m 700 {controller} && "
                 f"sudo install -m 700 {upload}/remote_release.py {script} && "
                 f"sudo install -m 600 {upload}/{archive.name} {controller}/{archive.name} && "
                 f"sudo install -m 600 {upload}/{spec_path.name} {controller}/{spec_path.name}"])
        staged = remote(
            f"sudo python3 {script} stage --commit {commit} "
            f"--archive {controller}/{archive.name} --spec {controller}/{spec_path.name} --authorize-change"
            + (" --allow-quiet-fleet" if allow_quiet_fleet else ""), timeout=360)
        stage = next(item for item in staged if item["kind"] == "staged_not_activated")
        work = stage["work"]
        assert work.startswith("/var/backups/obu-jtt808/live-dashboard-" + commit[:12] + "-")
        preflight = next(item for item in staged if item["kind"] == "preflight")
        inherited_hashes = verify_inherited_vendor(spec, preflight["inherited_vendor_sha256"])
        guard.check("temporary")
        guard.require_watchdog(watchdog_run, minimum_remaining=540)
        deadline = time.monotonic() + 480
        remote(f"sudo python3 {script} activate --work {work} --authorize-change", timeout=90)
        activated = True
        dom = fetch_assets(spec, inherited_hashes, harnesses, deadline)
        print(json.dumps({"kind": "served_dom", **dom}), flush=True)
        with LOG.open("a", encoding="utf-8") as file: file.write(json.dumps({"kind": "served_dom", **dom}) + "\n")
        for attempt in range(4):
            budget(deadline, 60)
            time.sleep(30)
            result = remote(f"sudo python3 {script} verify --work {work}", timeout=30, read_only=True)[-1]
            growth = result["growth_since_restart"]
        ingest_verified = ingest_observed(result, allow_quiet_fleet)
        budget(deadline, 90)
        guard.check("temporary")
        guard.public_checks()
        guard.require_watchdog(watchdog_run, minimum_remaining=120)
        remote(f"sudo python3 {script} finalize --work {work} --authorize-change", timeout=60)
        outcome = {"kind": "deployment_complete", "commit": commit, "backup": work,
                   "accepted_and_raw_growth_verified": ingest_verified,
                   "ingest_continuity": "observed" if ingest_verified else
                       "post-deploy ingest continuity unverified because no approved bus traffic was present before or after",
                   "post_deploy_observation_seconds": 30 * (attempt + 1)}
        outcome["growth_since_restart"] = growth
        print(json.dumps(outcome), flush=True)
        with LOG.open("a", encoding="utf-8") as file:
            file.write(json.dumps(outcome) + "\n")
    except Exception:
        if activated and work:
            try:
                command(["ssh", *SSH, HOST, "sudo bash " + work + "/rollback.sh"], timeout=120)
                recovery = remote(f"sudo python3 {script} recovery-status --work {work}", timeout=60, read_only=True)[-1]
                print(json.dumps({"kind": "controller_recovery_confirmed", "work": work,
                                  "outcome": recovery["outcome"], "release": recovery["release"]}), flush=True)
            except Exception:
                print(json.dumps({"kind": "recovery_unconfirmed_operator_action_required", "work": work}), flush=True)
        raise
    finally:
        guard.restore()
        final = guard.public_checks()
        assert not final["reachable"][22], "Temporary controller SSH is still reachable"
        print(json.dumps({"kind": "final_firewall_exact_ssh_closed", **final}), flush=True)
        with LOG.open("a", encoding="utf-8") as file:
            file.write(json.dumps({"kind": "final_firewall_exact_ssh_closed", **final}) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("commit")
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--watchdog-run")
    parser.add_argument("--allow-quiet-fleet", action="store_true")
    parser.add_argument("--recovery-work")
    settings.arguments(parser, network=True, mutation=True, window=True)
    args = parser.parse_args()
    if not args.prepare:
        settings.permissions(args, mutation=True)
        assert args.watchdog_run and args.window, "Window and independent watchdog required"
    configure(settings.load(args.settings), args.window,
              network=args.allow_network, mutations=args.authorize_change)
    if args.prepare:
        prepare(args.commit)
    else:
        deploy(args.commit, args.watchdog_run, args.allow_quiet_fleet, args.recovery_work)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(json.dumps({"failure": type(error).__name__,
                          "message": "Release failed; check safe evidence and recovery before any retry"}))
        raise SystemExit(1)
