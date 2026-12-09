"""Publish-readback-gated controller for an explicitly authorized device-check bypass."""
import argparse
import json
from pathlib import Path
import re
import shlex
import time

from . import cloud_guard as guard, deploy_window as deploy, device_checks_release as profile
from . import package_release as package, settings


def deploy_release(commit, feature_base, runtime_sources, window, run_id):
    settings.unoptimized()
    assert settings.sha(commit, 40) and settings.sha(feature_base, 40)
    assert re.fullmatch(r"[0-9a-f]{32}", window) and re.fullmatch(r"[0-9a-f]{32}", run_id)
    proof = package.readback(commit)
    assert proof["base"] == feature_base
    for name in ("device_checks_deploy.py", "device_checks_release.py", "device_checks_probe.py",
                 "remote_release.py", "cloud_guard.py", "deploy_window.py", "package_release.py", "settings.py"):
        assert (Path(__file__).parent / name).read_bytes().replace(b"\r\n", b"\n") == package.git(
            "show", commit + ":deploy/aws/dashboard/" + name)
    assert set(runtime_sources) == set(profile.FILES)
    assert all(settings.sha(value, 40) for value in runtime_sources.values())
    guard.require_watchdog(run_id, minimum_remaining=1350)
    deploy.trust_files()
    root = settings.STATE / ("device-checks-" + run_id)
    root.mkdir(exist_ok=False)
    remote_root = "/tmp/obu-device-checks-" + run_id
    script = remote_root + "/device_checks_release.py"
    work = None
    activated = finalized = False

    def command(action, *args, timeout=180, mutation=False):
        argv = ["sudo", "python3", "-B", script, action, *args]
        if mutation:
            argv.append("--authorize-change")
        output = deploy.command(["ssh", *deploy.SSH, deploy.HOST, shlex.join(argv)], timeout=timeout)
        objects = [json.loads(line) for line in output.decode().splitlines()]
        with (root / "remote-results.jsonl").open("a", encoding="utf-8") as log:
            for value in objects:
                log.write(json.dumps(value) + "\n")
        assert objects
        return objects[-1]

    try:
        guard.open_window(run_id)
        for attempt in range(20):
            if guard.probe(22)[1]:
                break
            time.sleep(2)
        else:
            raise RuntimeError("The guarded SSH listener is not reachable")
        deploy.command(["ssh", *deploy.SSH, deploy.HOST, "umask 077; mkdir " + remote_root])
        for name in ("remote_release.py", "device_checks_release.py", "device_checks_probe.py"):
            blob = package.git("show", commit + ":deploy/aws/dashboard/" + name)
            deploy.command(["ssh", *deploy.SSH, deploy.HOST,
                            "cat > " + remote_root + "/" + name], input_bytes=blob)
        deploy.command(["ssh", *deploy.SSH, deploy.HOST,
                        "sudo chown -R root:root " + remote_root + " && sudo chmod 700 " + remote_root])
        inspection = command("inspect", "--runtime-sources", json.dumps(runtime_sources))
        (root / "inspection.json").write_text(json.dumps(inspection, indent=2), encoding="utf-8")
        prepared = root / "prepared"
        spec = profile.prepare(commit, feature_base, deploy.CONFIG, inspection, prepared)
        for name in ("spec.json", "payload.tar.gz"):
            deploy.command(["ssh", *deploy.SSH, deploy.HOST,
                            "sudo tee " + remote_root + "/" + name + " >/dev/null"],
                           input_bytes=(prepared / name).read_bytes())
        staged = command("stage", "--spec", remote_root + "/spec.json",
                         "--archive", remote_root + "/payload.tar.gz", timeout=360, mutation=True)
        work = staged["work"]
        assert re.fullmatch(r"/var/backups/obu-jtt808/device-checks-[0-9a-f]{12}-\d{8}T\d{6}Z", work)
        print(json.dumps({"kind": "device_checks_staged", "commit": commit, "work": work,
                          "files": spec["files"], "authority_api_excluded": True}), flush=True)
        guard.require_watchdog(run_id, minimum_remaining=1080)
        # A failed/ambiguous activation also needs recovery inspection; never retry it.
        activated = True
        command("activate", "--work", work, timeout=180, mutation=True)
        for number in range(4):
            time.sleep(30)
            observation = command("observe", "--work", work, timeout=120)
            print(json.dumps({"kind": "device_checks_observation", "number": number + 1,
                              "resumed_streams": sum(n > 0 for n in observation["target_resumed_counts"]),
                              "total_streams": len(observation["target_resumed_counts"]),
                              "traffic": observation["traffic_since_preflight"]}), flush=True)
        guard.require_watchdog(run_id, minimum_remaining=420)
        result = command("finalize", "--work", work, timeout=420, mutation=True)
        finalized = True
        (root / "finalized.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result), flush=True)
        return result
    except Exception:
        if activated and not finalized:
            print(json.dumps({"kind": "device_checks_recovery_required", "work": work,
                              "automatic_rollback_seconds": profile.SECONDS,
                              "message": "Do not retry activation or finalization; inspect the durable marker first."}),
                  flush=True)
            # This reads the durable marker first; a finalized release is never rolled back.
            command("recover", "--work", work, timeout=180, mutation=True)
        raise
    finally:
        guard.restore()
        print(json.dumps({"kind": "firewall_restored", **guard.public_checks()}), flush=True)
        guard.retire_watchdog(run_id)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    settings.arguments(parser, network=True, mutation=True)
    parser.add_argument("commit")
    parser.add_argument("--feature-base", required=True)
    parser.add_argument("--runtime-sources", required=True, help="JSON file of freshly hash-matched historical source pins")
    parser.add_argument("--window", required=True)
    parser.add_argument("--watchdog-run", required=True)
    args = parser.parse_args()
    settings.permissions(args, mutation=True)
    deploy.configure(settings.load(args.settings), args.window, network=True, mutations=True)
    deploy_release(args.commit, args.feature_base, json.loads(Path(args.runtime_sources).read_text()),
                   args.window, args.watchdog_run)


if __name__ == "__main__":
    main()
