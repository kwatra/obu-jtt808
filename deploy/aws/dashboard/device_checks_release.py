"""Exact three-file admission overlay and reversible systemd override for the existing pilot."""
import argparse
import calendar
import difflib
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import time
import traceback

try:
    from . import remote_release as remote
except ImportError:
    import remote_release as remote

FILES = tuple("jtt808_server/" + name + ".py" for name in ("cli", "config", "service"))
DROPIN = Path("/etc/systemd/system/obu-jtt808.service.d/90-disable-device-checks.conf")
OVERRIDE = b"[Service]\nEnvironment=JTT808_DISABLE_DEVICE_CHECKS=true\n"
SECONDS = 960
PROFILE = "device-checks-bypass-v1"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def apply_delta(baseline, before, after):
    """Apply only uniquely anchored feature hunks, preserving unrelated inherited code."""
    assert all(b"\r" not in data for data in (baseline, before, after))
    old, new = before.splitlines(keepends=True), after.splitlines(keepends=True)
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    result = baseline
    for group in reversed(list(matcher.get_grouped_opcodes(3))):
        source = b"".join(old[group[0][1]:group[-1][2]])
        replacement = b"".join(new[group[0][3]:group[-1][4]])
        assert source and result.count(source) == 1, "Feature hunk lacks a unique unchanged baseline anchor"
        result = result.replace(source, replacement, 1)
    assert result != baseline
    return result


def prepare(commit, feature_base, config, inspection, destination):
    try:
        from . import package_release as package, settings
    except ImportError:
        import package_release as package
        import settings
    git = package.git
    assert all(re.fullmatch(r"[0-9a-f]{40}", pin) for pin in (commit, feature_base))
    git("merge-base", "--is-ancestor", feature_base, commit)
    changes = git("diff", "--name-only", feature_base, commit, "--", *package.RUNTIME_PATHS).decode().splitlines()
    assert changes == list(FILES), "Only the three reviewed application files may change"
    proof = package.readback(commit)
    assert proof["base"] == feature_base
    assert git("rev-parse", "origin/main").decode().strip() == commit
    assert inspection["release"] == config["expectedPrevious"]["release"]
    assert inspection["manifest_sha256"] == config["expectedPrevious"]["manifestSha256"]
    assert inspection["source_commit"] == config["expectedPrevious"]["sourceCommit"]
    assert not inspection["override_present"], "Do not replace an existing admission override"
    payloads, derivations = {}, {}
    for path in FILES:
        origin = inspection["runtime_sources"][path]
        assert re.fullmatch(r"[0-9a-f]{40}", origin)
        git("merge-base", "--is-ancestor", origin, feature_base)
        baseline = git("show", origin + ":" + path)
        assert sha(baseline) == inspection["files"][path]
        before, after = (git("show", pin + ":" + path) for pin in (feature_base, commit))
        assert sha(after) == proof["files"][path]["sha256"]
        payloads[path] = apply_delta(baseline, before, after)
        compile(payloads[path], path, "exec")
        assert b"authority_api" not in payloads[path], "Undeployed Authority API must remain excluded"
        derivations[path] = {"baseline_source": origin, "baseline_sha256": sha(baseline),
                             "feature_base_sha256": sha(before), "feature_sha256": sha(after)}
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as archive:
        for path, blob in payloads.items():
            member = tarfile.TarInfo(path)
            member.size, member.mode, member.mtime = len(blob), 0o644, 0
            archive.addfile(member, io.BytesIO(blob))
    archive = gzip.compress(data.getvalue(), mtime=0)
    helpers = {name: git("show", commit + ":deploy/aws/dashboard/" + name)
               for name in ("remote_release.py", "device_checks_release.py", "device_checks_probe.py")}
    for name, blob in helpers.items():
        if name != "remote_release.py":
            assert sha(blob) == proof["files"][f"deploy/aws/dashboard/{name}"]["sha256"]
        assert blob == (Path(__file__).parent / name).read_bytes().replace(b"\r\n", b"\n")
    spec = {"profile": PROFILE, "commit": commit, "feature_base": feature_base,
            "expected_previous_release": inspection["release"],
            "expected_previous_manifest": inspection["manifest_sha256"],
            "files": {path: {"sha256": sha(blob), "bytes": len(blob)} for path, blob in payloads.items()},
            "derivations": derivations, "baseline_tree": inspection["tree"],
            "archive_sha256": sha(archive), "override_sha256": sha(OVERRIDE),
            "helper_sha256": {name: sha(blob) for name, blob in helpers.items()}}
    validate_spec(spec)
    destination.mkdir(parents=True, exist_ok=False)
    (destination / "payload.tar.gz").write_bytes(archive)
    remote.save(destination / "spec.json", spec)
    for name, blob in helpers.items():
        (destination / name).write_bytes(blob)
    return spec


def validate_spec(spec):
    assert set(spec) == {"profile", "commit", "feature_base", "expected_previous_release",
                         "expected_previous_manifest", "files", "derivations", "baseline_tree",
                         "archive_sha256", "override_sha256", "helper_sha256"}
    assert spec["profile"] == PROFILE and spec["override_sha256"] == sha(OVERRIDE)
    assert set(spec["files"]) == set(spec["derivations"]) == set(FILES)
    assert re.fullmatch(r"/opt/obu-jtt808/releases/live-[0-9a-f]{40}-\d{8}T\d{6}Z",
                        spec["expected_previous_release"])
    for key in ("commit", "feature_base"):
        assert re.fullmatch(r"[0-9a-f]{40}", spec[key])
    for key in ("expected_previous_manifest", "archive_sha256", "override_sha256"):
        assert re.fullmatch(r"[0-9a-f]{64}", spec[key])
    assert set(spec["helper_sha256"]) == {"remote_release.py", "device_checks_release.py", "device_checks_probe.py"}
    assert all(re.fullmatch(r"[0-9a-f]{64}", digest) for digest in spec["helper_sha256"].values())
    for name, value in spec["baseline_tree"].items():
        assert name and not name.startswith("/") and ".." not in Path(name).parts
        assert re.fullmatch(r"[0-9a-f]{64}", value)
    for path in FILES:
        value = spec["files"][path]
        assert set(value) == {"sha256", "bytes"} and re.fullmatch(r"[0-9a-f]{64}", value["sha256"])
        assert type(value["bytes"]) is int and 0 < value["bytes"] < 1024 * 1024
        derivation = spec["derivations"][path]
        assert set(derivation) == {"baseline_source", "baseline_sha256", "feature_base_sha256", "feature_sha256"}
        assert re.fullmatch(r"[0-9a-f]{40}", derivation["baseline_source"])
        assert all(re.fullmatch(r"[0-9a-f]{64}", derivation[key])
                   for key in ("baseline_sha256", "feature_base_sha256", "feature_sha256"))
        assert derivation["baseline_sha256"] == spec["baseline_tree"][path]
    return spec


def installed_probe(release):
    user = remote.run("systemctl", "show", "obu-jtt808", "--property=User", "--value").decode().strip()
    assert re.fullmatch(r"[a-z_][a-z0-9_-]*", user) and user != "root"
    script = (Path(__file__).parent / "device_checks_probe.py").read_text()
    result = json.loads(remote.run("runuser", "-u", user, "--", "/usr/bin/python3", "-B", "-c",
                                   script, str(release)))
    assert result["isolated_bypass_verified"] and result["default_enforcement_verified"]
    assert result["production_database_written"] is False
    return result


def inspect(runtime_sources):
    previous = remote.CURRENT.resolve()
    manifest = json.loads((previous / remote.MANIFEST).read_text())
    assert previous.parent == remote.APP / "releases"
    assert not DROPIN.exists() and not DROPIN.is_symlink()
    # The EnvironmentFile takes precedence over Environment= in a systemd unit.
    assert "JTT808_DISABLE_DEVICE_CHECKS" not in Path("/etc/obu-jtt808/server.env").read_text()
    existing_environment = remote.run("systemctl", "show", "obu-jtt808", "--property=Environment", "--value")
    assert b"JTT808_DISABLE_DEVICE_CHECKS" not in existing_environment
    registry = json.loads(Path("/etc/obu-jtt808/devices.json").read_text())["devices"]
    with remote.connection() as con:
        start = con.execute("SELECT COALESCE(MAX(id),0) FROM raw_frames").fetchone()[0]
        active = con.execute("""
            SELECT terminal_id,message_id,COUNT(*) FROM raw_frames
            WHERE accepted=1 AND julianday(received_at)>=julianday('now','-180 seconds')
            AND message_id IN (512,1797) GROUP BY terminal_id,message_id
        """).fetchall()
    return {"release": str(previous), "source_commit": manifest["source_commit"],
            "manifest_sha256": remote.digest(previous / remote.MANIFEST),
            "files": {path: remote.digest(previous / path) for path in FILES},
            "tree": remote.tree(previous), "runtime_sources": runtime_sources,
            "override_present": False, "registry_enabled": sum(remote.registry_enabled(r.get("enabled"))
                                                               for r in registry.values()),
            "raw_fence": start, "active_targets": [list(row) for row in active],
            "service": remote.service("obu-jtt808"), "listeners": remote.listeners()}


def stage(spec, archive):
    validate_spec(spec)
    assert os.geteuid() == 0 and not DROPIN.exists() and not DROPIN.is_symlink()
    assert remote.CURRENT.resolve() == Path(spec["expected_previous_release"])
    assert remote.digest(remote.CURRENT / remote.MANIFEST) == spec["expected_previous_manifest"]
    assert remote.tree(remote.CURRENT.resolve()) == spec["baseline_tree"]
    assert remote.digest(archive) == spec["archive_sha256"]
    for name, expected in spec["helper_sha256"].items():
        assert remote.digest(Path(__file__).parent / name) == expected
    work = remote.BASE / ("device-checks-" + spec["commit"][:12] + "-" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()))
    work.mkdir(mode=0o700)
    before = remote.preflight(work, inspection_only=True, api_request_timeout=60)
    assert before["currently_active_approved_ingest"]["accepted"] > 0, "Need fresh approved traffic before this restart"
    prior = inspect({path: value["baseline_source"] for path, value in spec["derivations"].items()})
    remote.save(work / "traffic-before.json", prior)
    backup = remote.backup(work, before)
    previous = remote.CURRENT.resolve()
    new = remote.APP / "releases" / ("live-" + spec["commit"] + "-" + work.name.rsplit("-", 1)[1])
    assert not new.exists()
    shutil.copytree(previous, new, copy_function=shutil.copy2)
    with tarfile.open(archive, "r:gz") as source:
        members = source.getmembers()
        assert sorted(member.name for member in members) == list(FILES)
        assert all(member.isfile() for member in members)
        for member in members:
            blob = source.extractfile(member).read()
            assert spec["files"][member.name] == {"sha256": sha(blob), "bytes": len(blob)}
            (new / member.name).write_bytes(blob)
            (new / member.name).chmod(0o644)
    candidate = remote.tree(new)
    assert set(candidate) == set(spec["baseline_tree"])
    assert sorted(name for name in candidate if candidate[name] != spec["baseline_tree"][name]) == list(FILES)
    probe = installed_probe(new)
    manifest = {"release_type": PROFILE, "source_commit": spec["commit"],
                "base_release": str(previous), "prior_manifest_sha256": spec["expected_previous_manifest"],
                "runtime_changed_files": list(FILES), "files": spec["files"],
                "derivations": spec["derivations"], "created_utc": remote.utc()}
    remote.save(new / remote.MANIFEST, manifest)
    (new / remote.MANIFEST).chmod(0o644)
    state = {"commit": spec["commit"], "spec": spec, "previous_release": str(previous),
             "new_release": str(new), "before": before, "backup": backup, "probe": probe,
             "new_tree": remote.tree(new), "state": "staged",
             "rollback_unit": "obu-device-checks-rollback-" + spec["commit"][:12] + "-" + work.name.rsplit("-", 1)[1]}
    remote.save(work / "state.json", state)
    rollback = (
        "#!/usr/bin/env bash\nset -euo pipefail\n"
        f"exec 9>'{work}/lifecycle.lock'\nflock -x 9\n"
        f"if test -f '{work}/finalized' && [ \"$(cat '{work}/finalized')\" = '{spec['commit']}' ]; then exit 0; fi\n"
        f"current=\"$(readlink -f '{remote.CURRENT}')\"\n"
        f"test \"$current\" = '{new}' || test \"$current\" = '{previous}'\n"
        f"if test -e '{DROPIN}'; then\n"
        f"test \"$(sha256sum '{DROPIN}' | cut -d' ' -f1)\" = '{sha(OVERRIDE)}'\n"
        f"rm -- '{DROPIN}'\nfi\n"
        f"ln -s '{previous}' '{work}/restore-link'\n"
        f"mv -Tf '{work}/restore-link' '{remote.CURRENT}'\n"
        "systemctl daemon-reload\nsystemctl restart obu-jtt808\n"
        f"systemctl stop '{state['rollback_unit']}.timer'\n"
        "curl --retry 20 --retry-connrefused --retry-delay 1 --max-time 2 --fail --silent "
        "http://127.0.0.1:9108/readyz >/dev/null\n"
    )
    (work / "rollback.sh").write_text(rollback, encoding="utf-8")
    (work / "rollback.sh").chmod(0o700)
    remote.run("bash", "-n", str(work / "rollback.sh"))
    assert remote.CURRENT.resolve() == previous
    remote.emit("device_checks_staged", work=str(work), release=str(new), probe=probe)
    return state


def state_at(work):
    assert re.fullmatch(r"device-checks-[0-9a-f]{12}-\d{8}T\d{6}Z", work.name)
    assert work.parent == remote.BASE and work.stat().st_uid == 0
    state = json.loads((work / "state.json").read_text())
    validate_spec(state["spec"])
    return state


def protected_expected(work, state, enabled):
    expected = json.loads((work / "protected-before.json").read_text())
    if enabled:
        expected[str(DROPIN)] = {"sha256": sha(OVERRIDE), "mode": 0o644, "uid": 0, "gid": 0}
    assert remote.protected_snapshot() == expected, "Protected files changed beyond the single approved override"
    assert remote.tree(Path(state["previous_release"])) == state["spec"]["baseline_tree"]


def verify(work, full=False):
    state = state_at(work)
    assert remote.CURRENT.resolve() == Path(state["new_release"])
    protected_expected(work, state, True)
    assert remote.tree(remote.CURRENT.resolve()) == state["new_tree"]
    assert json.loads(remote.http_bytes("/readyz", 9108)) == {
        "database": "open", "listeners": ["plain"], "status": "ready"}
    application = remote.service("obu-jtt808")
    assert remote.service("caddy")["MainPID"] == state["before"]["services"]["caddy"]["MainPID"]
    if state.get("application_pid"):
        assert application["MainPID"] == state["application_pid"], "Unexpected application restart"
    environment = Path("/proc/" + application["MainPID"] + "/environ").read_bytes().split(b"\0")
    assert b"JTT808_DISABLE_DEVICE_CHECKS=true" in environment
    assert "jtt808_device_checks_disabled 1" in remote.http_bytes("/metrics", 9108).decode().splitlines()
    with remote.connection() as con:
        summary = remote.db_summary(con)
        fence = state["post_restart_raw_max"]
        traffic = con.execute("""
            SELECT message_id,accepted,error_code,COUNT(*),MAX(received_at)
            FROM raw_frames WHERE id>? GROUP BY message_id,accepted,error_code ORDER BY message_id,accepted
        """, (fence,)).fetchall()
        targets = json.loads((work / "traffic-before.json").read_text())["active_targets"]
        resumed = [con.execute(
            "SELECT COUNT(*) FROM raw_frames WHERE id>? AND terminal_id=? AND message_id=? AND accepted=1",
            (fence, terminal, message_id)).fetchone()[0] for terminal, message_id, _ in targets]
    assert summary["schema_sha256"] == state["backup"]["database"]["schema_sha256"]
    assert all(summary["counts"][key] >= count for key, count in state["backup"]["database"]["counts"].items())
    result = {"service": application, "device_checks_disabled": True, "database": summary,
              "traffic_since_preflight": [list(row) for row in traffic], "target_resumed_counts": resumed,
              "listeners": remote.listeners(), "manifest_sha256": remote.digest(remote.CURRENT / remote.MANIFEST)}
    if full:
        restored = work / "verify-history.sqlite3"
        try:
            remote.crypt(work / "application.sqlite3.enc", restored, work / "backup.key", decrypt=True)
            with remote.connection() as con:
                assert remote.verify_prefix(con, restored)
        finally:
            restored.unlink(missing_ok=True)
        result["api"] = remote.api_summary(require_playback=True, request_timeout=60)
        result["probe"] = installed_probe(remote.CURRENT.resolve())
        assert targets and all(resumed), "A previously active message stream did not resume"
        assert all(not (row[0] in (256,258,512,1797,2841) and row[1] == 0
                        and row[2] in ("device_not_allowed", "authentication_failed", "session_not_authenticated"))
                   for row in traffic), "Admission checks still reject new arrivals"
        result["old_rows_unchanged"] = result["schema_unchanged"] = True
    remote.save(work / ("full-verification.json" if full else "latest-observation.json"), result)
    return result


def activate(work):
    state = state_at(work)
    assert state["state"] == "staged" and not DROPIN.exists() and not DROPIN.is_symlink()
    assert remote.CURRENT.resolve() == Path(state["previous_release"])
    assert remote.tree(Path(state["new_release"])) == state["new_tree"]
    protected_expected(work, state, False)
    assert time.time() - calendar.timegm(time.strptime(
        state["backup"]["created_utc"], "%Y-%m-%dT%H:%M:%SZ")) < 900
    state["rollback_deadline_epoch"] = time.time() + SECONDS
    remote.save(work / "state.json", state)
    remote.run("systemd-run", "--unit=" + state["rollback_unit"], f"--on-active={SECONDS}s",
               "--timer-property=AccuracySec=1s", "/bin/bash", str(work / "rollback.sh"))
    assert remote.run("systemctl", "is-active", state["rollback_unit"] + ".timer").strip() == b"active"
    try:
        with remote.lifecycle_lock(work):
            DROPIN.parent.mkdir(mode=0o755, exist_ok=True)
            assert DROPIN.parent.stat().st_uid == 0 and not DROPIN.parent.is_symlink()
            with DROPIN.open("xb") as target:
                target.write(OVERRIDE)
                target.flush()
                os.fsync(target.fileno())
            DROPIN.chmod(0o644)
            link = work / "activate-link"
            os.symlink(state["new_release"], link)
            os.replace(link, remote.CURRENT)
        remote.run("systemctl", "daemon-reload")
        remote.run("systemctl", "restart", "obu-jtt808")
        for attempt in range(30):
            try:
                remote.http_bytes("/readyz", 9108)
                break
            except OSError:
                if attempt == 29:
                    raise
                time.sleep(1)
        state["state"], state["activated_utc"] = "activated", remote.utc()
        state["application_pid"] = remote.service("obu-jtt808")["MainPID"]
        with remote.connection() as con:
            state["post_restart_raw_max"] = con.execute("SELECT COALESCE(MAX(id),0) FROM raw_frames").fetchone()[0]
        remote.save(work / "state.json", state)
        remote.emit("device_checks_activated", work=str(work), **verify(work))
    except Exception:
        remote.run("bash", str(work / "rollback.sh"))
        raise


def finalize(work):
    state = state_at(work)
    assert state["state"] == "activated"
    result = verify(work, full=True)
    with remote.lifecycle_lock(work):
        assert time.time() < state["rollback_deadline_epoch"] - 60
        assert remote.CURRENT.resolve() == Path(state["new_release"])
        assert remote.service("obu-jtt808")["MainPID"] == state["application_pid"]
        assert remote.run("systemctl", "is-active", state["rollback_unit"] + ".timer").strip() == b"active"
        protected_expected(work, state, True)
        marker = work / "finalized"
        assert not marker.exists()
        pending = work / "finalized.pending"
        with pending.open("xb") as target:
            target.write((state["commit"] + "\n").encode())
            target.flush()
            os.fsync(target.fileno())
        os.replace(pending, marker)
        directory = os.open(work, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    remote.run("systemctl", "stop", state["rollback_unit"] + ".timer")
    timer = subprocess.run(["systemctl", "is-active", state["rollback_unit"] + ".timer"],
                           capture_output=True, timeout=15)
    assert timer.stdout.strip() == b"inactive"
    state["state"] = "finalized"
    remote.save(work / "state.json", state)
    remote.emit("device_checks_finalized", work=str(work), **result)


def recover(work):
    state = state_at(work)
    marker = work / "finalized"
    if marker.exists():
        assert marker.read_text().strip() == state["commit"]
        remote.emit("device_checks_already_finalized", work=str(work), **verify(work))
        return
    remote.run("bash", str(work / "rollback.sh"))
    assert remote.CURRENT.resolve() == Path(state["previous_release"])
    protected_expected(work, state, False)
    remote.emit("device_checks_recovered", work=str(work), service=remote.service("obu-jtt808"),
                release=state["previous_release"], override_absent=not DROPIN.exists())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("inspect", "stage", "activate", "observe", "finalize", "recover", "recovery-status"))
    parser.add_argument("--spec", type=Path)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--work", type=Path)
    parser.add_argument("--runtime-sources", help="JSON map of freshly matched historical source pins; no credentials")
    parser.add_argument("--authorize-change", action="store_true")
    args = parser.parse_args()
    assert __debug__ and os.geteuid() == 0
    if args.action == "inspect":
        remote.emit("device_checks_inspection", **inspect(json.loads(args.runtime_sources)))
    elif args.action == "stage":
        assert args.authorize_change
        stage(json.loads(args.spec.read_text()), args.archive)
    elif args.action == "activate":
        assert args.authorize_change
        activate(args.work)
    elif args.action == "finalize":
        assert args.authorize_change
        finalize(args.work)
    elif args.action == "observe":
        remote.emit("device_checks_observation", **verify(args.work))
    elif args.action == "recover":
        assert args.authorize_change
        recover(args.work)
    else:
        state = state_at(args.work)
        assert remote.CURRENT.resolve() == Path(state["previous_release"])
        protected_expected(args.work, state, False)
        remote.emit("device_checks_recovered", service=remote.service("obu-jtt808"),
                    release=state["previous_release"], override_absent=not DROPIN.exists())


def entrypoint():
    try:
        main()
    except Exception as error:
        remote.emit("device_checks_failure", error_type=type(error).__name__,
                    http_status=error.code if isinstance(getattr(error, "code", None), int) else None,
                    frames=[{"file": Path(frame.filename).name, "line": frame.lineno, "function": frame.name}
                            for frame in traceback.extract_tb(error.__traceback__)])
        raise SystemExit(1)


if __name__ == "__main__":
    entrypoint()
