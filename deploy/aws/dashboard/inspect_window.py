"""Guarded inspection/recovery readback; no application activation or rollback."""
import argparse
import json
import re
import shlex
import time

try:
    from . import cloud_guard as guard, deploy_window as deploy, settings
except ImportError:
    import cloud_guard as guard
    import deploy_window as deploy
    import settings


def inspect(watchdog_run, recovery_work=None):
    deploy.trust_files()
    guard.require_watchdog(watchdog_run)
    if recovery_work:
        assert re.fullmatch(r"/var/backups/obu-jtt808/live-dashboard-[0-9a-f]{12}-\d{8}T\d{6}Z", recovery_work)
    try:
        guard.open_window(watchdog_run)
        for _ in range(15):
            if guard.probe(22)[1]:
                break
            time.sleep(2)
        else:
            raise RuntimeError("Approved SSH window is not reachable")
        action = "recovery-status --work " + shlex.quote(recovery_work) if recovery_work else "inspect"
        output = deploy.command(
            ["ssh", *deploy.SSH, deploy.HOST, "sudo python3 - " + action],
            timeout=180, input_bytes=(settings.CODE / "remote_release.py").read_bytes(),
        ).decode("utf-8")
        observations = [json.loads(line) for line in output.splitlines()]
        (guard.ROOT / "live-inspection.json").write_text(json.dumps(observations, indent=2), encoding="utf-8")
        print(json.dumps(observations, indent=2), flush=True)
    finally:
        guard.restore()
        result = guard.public_checks()
        assert not result["reachable"][22]
        print(json.dumps({"inspection_firewall_restored": True, **result}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--watchdog-run", required=True)
    parser.add_argument("--recovery-work", help="Read back a previous attempt's rollback/finalization outcome")
    settings.arguments(parser, network=True, mutation=True, window=True)
    args = parser.parse_args()
    settings.permissions(args, mutation=True)
    settings.window_path(args.window)
    deploy.configure(settings.load(args.settings), args.window, network=True, mutations=True)
    inspect(args.watchdog_run, args.recovery_work)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(json.dumps({"failure": type(error).__name__, "message": "Inspection failed; confirm firewall restoration"}))
        raise SystemExit(1)
