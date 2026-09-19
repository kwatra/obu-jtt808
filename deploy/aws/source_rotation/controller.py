"""Run one bounded source discovery window; default is a read-only plan."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
import uuid

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from deploy.aws.dashboard import cloud_guard as ssh_guard, settings
from deploy.aws.source_rotation.contract import (
    LEASE_SECONDS, RENEW_SECONDS, admit_sources, canonical, controller_ssh,
    discovery, ingest_rule, prune_sources, require, restricted, stale_days, validate_target, window_seconds,
)
from deploy.aws.source_rotation.signing import bundle

ROOT = settings.REPO / "deploy" / "aws" / ".state" / "source-rotation"
CODE = Path(__file__).resolve().parent
DEFAULT_SETTINGS = ROOT / "settings.json"


def load_config(path):
    path = Path(path).resolve()
    raw = json.loads(path.read_text(encoding="utf-8"))
    firewall = restricted(raw["reviewedFirewall"])
    # Reuse strict target/trust schema; the dashboard loader requires an ingest rule.
    validation = {**raw, "reviewedFirewall": firewall if len(firewall) == 3
                  else firewall + [ingest_rule(["192.0.2.1/32"])]}
    result = settings.validate(validation, path.parent)
    result["reviewedFirewall"] = firewall
    return result


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix(".pending")
    pending.write_text(json.dumps(value, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(pending, path)


def aws(config, *arguments):
    response = subprocess.run(
        ["aws", *arguments, "--profile", config["profile"], "--region", config["region"],
         "--no-cli-pager", "--output", "json"],
        capture_output=True, text=True, timeout=30,
        env={**os.environ, "AWS_MAX_ATTEMPTS": "1"}, cwd=settings.REPO,
    )
    require(response.returncode == 0, "AWS " + " ".join(arguments[:2]) + " failed; read back before retrying")
    return json.loads(response.stdout)


def identity(config):
    target = validate_target({key: config[key] for key in (
        "account", "region", "instance", "instanceArn", "ip", "staticIpResource")})
    who = aws(config, "sts", "get-caller-identity")
    instance = aws(config, "lightsail", "get-instance", "--instance-name", target["instance"])["instance"]
    static = aws(config, "lightsail", "get-static-ip", "--static-ip-name", target["staticIpResource"])["staticIp"]
    require(who["Account"] == target["account"], "AWS account mismatch")
    require(instance["arn"] == target["instanceArn"] and instance["name"] == target["instance"]
            and instance["location"]["regionName"] == target["region"]
            and instance["state"]["name"] == "running" and instance["isStaticIp"]
            and instance["publicIpAddress"] == target["ip"], "AWS instance identity/state mismatch")
    require(static["attachedTo"] == target["instance"] and static["ipAddress"] == target["ip"]
            and static["isAttached"], "Static-IP attachment mismatch")
    return target


def ports(config):
    return canonical(aws(config, "lightsail", "get-instance-port-states",
                         "--instance-name", config["instance"])["portStates"])


def put(config, rules):
    response = aws(config, "lightsail", "put-instance-public-ports",
                   "--instance-name", config["instance"], "--port-infos", json.dumps(rules))
    require(ports(config) == rules, "Complete firewall readback does not match requested restoration")
    return response


def credentials(config, minimum_lifetime):
    response = subprocess.run(
        ["aws", "configure", "export-credentials", "--profile", config["profile"], "--format", "process"],
        capture_output=True, text=True, timeout=20,
    )
    require(response.returncode == 0, "AWS credential resolution failed; no contents emitted")
    value = json.loads(response.stdout)
    require(value.get("AccessKeyId") and value.get("SecretAccessKey"), "AWS credentials are unavailable")
    if value.get("Expiration"):
        expiry = datetime.fromisoformat(value["Expiration"].replace("Z", "+00:00")).timestamp()
        require(expiry - time.time() >= minimum_lifetime, "AWS credentials expire before cleanup budget")
    return value


def signed(config, target, final, *, opening=None, conservative=None):
    return bundle(credentials(config, LEASE_SECONDS + 120), target, final,
                  opening=opening, conservative=conservative)


def ssh_args(config):
    key, hosts = Path(config["keyPath"]), Path(config["knownHostsPath"])
    require(key.is_file() and hosts.is_file(), "Operator SSH key/trust file is absent")
    require(hashlib.sha256(hosts.read_bytes()).hexdigest() == config["knownHostsSha256"],
            "SSH trust file digest changed")
    return [
        "ssh", "-i", str(key), "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
        "-o", "StrictHostKeyChecking=yes", "-o", "HostKeyAlgorithms=ssh-ed25519",
        "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=2",
        "-o", "GlobalKnownHostsFile=" + os.devnull, "-o", "UserKnownHostsFile=" + str(hosts),
        config["sshUser"] + "@" + config["ip"],
    ]


def remote(config, work, action, request=None, *, timeout=35):
    response = subprocess.run(
        [*ssh_args(config), f"sudo /usr/bin/python3 {work}/deploy/aws/source_rotation/remote.py --work {work} {action}"],
        input=json.dumps(request or {}).encode(), capture_output=True, timeout=timeout,
    )
    require(response.returncode == 0, "Remote " + action + " failed; private diagnostics suppressed; check cleanup")
    lines = [json.loads(line) for line in response.stdout.decode().splitlines() if line.startswith("{")]
    require(lines and "failure" not in lines[-1], "Remote guardian reported failure")
    return lines[-1]


def start_channel(config, work, action):
    process = subprocess.Popen(
        [*ssh_args(config), f"sudo /usr/bin/python3 {work}/deploy/aws/source_rotation/remote.py --work {work} {action}"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    ready = queue.Queue(maxsize=1)
    threading.Thread(target=lambda: ready.put(process.stdout.readline(65536)), daemon=True).start()
    try:
        require(json.loads(ready.get(timeout=15)).get("input_ready") is True,
                "Guarded control channel did not become ready")
        return process
    except (queue.Empty, ValueError, OSError):
        process.kill()
        process.communicate(timeout=5)
        raise RuntimeError("Could not prepare existing SSH channel; no handoff attempted") from None


def finish_channel(process, request, *, timeout=35):
    output, _ = process.communicate(input=json.dumps(request).encode(), timeout=timeout)
    require(process.returncode == 0, "Guardian channel failed; verify its final firewall receipt")
    lines = [json.loads(line) for line in output.decode().splitlines() if line.startswith("{")]
    require(lines and "failure" not in lines[-1], "Guardian response was not confirmed")
    return lines[-1]


BOOTSTRAP = r"""
import base64,json,os,pathlib,re,subprocess,sys
os.umask(0o077)
p=json.load(sys.stdin)
assert os.geteuid()==0 and re.fullmatch('[0-9a-f]{32}',p['run_id'])
work=pathlib.Path('/var/backups/obu-jtt808/source-rotation-'+p['run_id'])
assert not work.exists()
work.mkdir(mode=0o700)
allowed={'deploy/aws/source_rotation/'+n for n in ('__init__.py','contract.py','registry.py','remote.py')}
allowed.add('deploy/aws/dashboard/remote_release.py')
assert set(p['files'])==allowed
for name,data in p['files'].items():
    path=work.joinpath(*name.split('/'))
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    path.write_bytes(base64.b64decode(data,validate=True))
    path.chmod(0o600)
result=subprocess.run(['/usr/bin/python3',str(work/'deploy/aws/source_rotation/remote.py'),
                      '--work',str(work),'prepare'],input=json.dumps(p['request']).encode())
sys.exit(result.returncode)
"""


def install(config, run_id, request):
    import base64
    paths = [CODE / name for name in ("__init__.py", "contract.py", "registry.py", "remote.py")]
    paths.append(settings.CODE / "remote_release.py")
    files = {path.relative_to(settings.REPO).as_posix(): base64.b64encode(path.read_bytes()).decode()
             for path in paths}
    command = "sudo /usr/bin/python3 -c \"import base64;exec(base64.b64decode('" + (
        base64.b64encode(BOOTSTRAP.encode()).decode()) + "'))\""
    response = subprocess.run(
        [*ssh_args(config), command], input=json.dumps({"run_id": run_id, "files": files, "request": request}).encode(),
        capture_output=True, timeout=120,
    )
    lines = [json.loads(line) for line in response.stdout.decode().splitlines() if line.startswith("{")]
    if response.returncode != 0:
        failure = next((line for line in reversed(lines) if "failure" in line), {})
        print(json.dumps({"event": "guardian_preparation_failed", "failure": failure.get("failure"),
                          "trace": failure.get("trace", [])}), flush=True)
        raise ValueError("Guardian preparation failed; public discovery was not opened")
    require(lines and lines[-1].get("phase") == "prepared", "Cloud guardian not prepared")
    return lines[-1]


def wait_bootstrap(config_path, window, run, process):
    until = time.monotonic() + 35
    while time.monotonic() < until:
        require(process.poll() is None, "SSH bootstrap watchdog exited before opening")
        try:
            return ssh_guard.require_watchdog(run)
        except (FileNotFoundError, json.JSONDecodeError):
            time.sleep(0.2)
    raise RuntimeError("SSH bootstrap watchdog did not arm")


def recover(config, run_id):
    require(repr(run_id) and len(run_id) == 32 and all(c in "0123456789abcdef" for c in run_id),
            "Recovery run ID must be 32 lowercase hex digits")
    record = json.loads((ROOT / run_id / "run.json").read_text())
    require(identity(config) == record["target"], "Recovery target mismatch")
    final = restricted(record["final"])
    current = ports(config)
    conservative = restricted(record.get("pending_conservative", record.get("conservative", final)))
    known_finals = [restricted(record[key]) for key in (
        "final", "pending_final", "confirmed_final", "conservative", "pending_conservative") if record.get(key) is not None]
    allowed = [record["baseline"], controller_ssh(record["baseline"], record["controller"]),
               discovery(conservative, record["controller"]), controller_ssh(conservative, record["controller"]),
               *known_finals]
    require(current in allowed, "Unrelated firewall drift: recovery refuses to overwrite it")
    final = current if current in known_finals else conservative
    response = put(config, final) if current != final else None
    record.update(final=final, recovery_firewall_verified=True, recovery_operation=response)
    write(ROOT / run_id / "run.json", record)
    print(json.dumps({"restricted_firewall_verified": final,
                      "notice": "Cloud firewall recovered. Inspect VM guardian status before starting another rotation."}))


def run(config, args):
    seconds = window_seconds(args.window_minutes)
    allow_unknown = getattr(args, "allow_unknown_terminals", False)
    require(not allow_unknown or not args.terminal_id,
            "Test enrollment cannot be combined with a terminal scope")
    target = identity(config)
    baseline = restricted(ports(config))
    # Repeated rotations use the fresh firewall, not a stale historical list in a settings file.
    config = {**config, "reviewedFirewall": baseline}
    import urllib.request
    with urllib.request.urlopen("https://checkip.amazonaws.com", timeout=10) as response:
        controller = response.read(128).decode().strip()
    controller_ssh(baseline, controller)
    plan = {
        "target": target, "window_seconds": seconds, "baseline": baseline,
        "stale_days": stale_days(args.stale_days),
        "temporary_controller_ssh": controller + "/32",
        "scope": args.terminal_id or "enabled registry terminals",
        "allow_unknown_terminals": allow_unknown,
        "unknown_terminal_policy": (
            "TEST ONLY: two matching valid registrations; temporary credentials and exact source /32; "
            "revoke all new records at expiry; identity is NOT verified"
            if allow_unknown else "reject unknown terminal identities"),
        "admission": "two valid matching 0x0102 authentication attempts; add exact /32 only",
        "expiry": "close public TCP6807 and owned temporary SSH; retain accumulated whitelist",
        "controller_loss": f"close early within the {LEASE_SECONDS}-second lease, plus AWS response time",
    }
    print(json.dumps({"plan": plan}, indent=2), flush=True)
    if not args.execute:
        return
    require(os.name == "nt", "Controller bootstrap guard currently requires Windows")
    if not args.yes:
        require(input("Apply this exact target and bounded discovery plan? Type yes: ").strip() == "yes",
                "No changes authorized")
    ssh_args(config)
    credentials(config, seconds + 240)
    run_id, window, watchdog = uuid.uuid4().hex, uuid.uuid4().hex, uuid.uuid4().hex
    directory = ROOT / run_id
    directory.mkdir(parents=True)
    config_path = directory / "settings.json"
    write(config_path, config)
    record = {"run_id": run_id, "target": target, "baseline": baseline, "final": baseline,
              "confirmed_final": baseline, "conservative": baseline,
              "controller": controller, "window": window, "bootstrap_watchdog": watchdog, "plan": plan}
    write(directory / "run.json", record)
    print(json.dumps({"run_id": run_id, "recovery": f"--settings <settings> --recover {run_id} --execute"}), flush=True)
    ssh_guard.configure(config, window, network=True, mutations=True)
    bootstrap_owned = controller + "/32" not in baseline[0]["cidrs"]
    process = None
    cloud_prepared = False
    bootstrap_retired = False
    begin_channel = None
    observer = None
    work = "/var/backups/obu-jtt808/source-rotation-" + run_id
    try:
        if bootstrap_owned:
            ssh_guard.capture()
            with (directory / "bootstrap.stdout.log").open("wb") as output, (
                directory / "bootstrap.stderr.log").open("wb") as errors:
                process = subprocess.Popen(
                    [sys.executable, str(CODE / "controller.py"), "--bootstrap-guard",
                     "--settings", str(config_path), "--window", window, "--run-id", watchdog,
                     "--execute"],
                    stdout=output, stderr=errors, close_fds=True,
                    creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS,
                )
            wait_bootstrap(config_path, window, watchdog, process)
            ssh_guard.open_window(watchdog)
        request = {
            "run_id": run_id, "target": target, "baseline": baseline, "controller": controller,
            "minutes": args.window_minutes, "scope": args.terminal_id or None,
            "stale_days": args.stale_days,
            "allow_unknown_terminals": allow_unknown,
            "previous": config["expectedPrevious"],
            "bundle": signed(config, target, baseline, opening=controller_ssh(baseline, controller)),
        }
        install(config, run_id, request)
        cloud_prepared = True
        for _ in range(10):
            status = remote(config, work, "status")
            if status.get("heartbeat_epoch"):
                break
            time.sleep(0.25)
        require(status["phase"] == "prepared" and status.get("heartbeat_epoch")
                and 0 <= time.time() - status["heartbeat_epoch"] < 5, "Cloud watchdog is not running")
        if bootstrap_owned:
            # Keep one authenticated channel across baseline restoration; only the VM may reopen.
            begin_channel = start_channel(config, work, "begin")
            ssh_guard.restore()
            ssh_guard.retire_watchdog(watchdog)
            process.wait(timeout=15)
            bootstrap_retired = True
        require(ports(config) == (baseline if bootstrap_owned else controller_ssh(baseline, controller)),
                "SSH handoff firewall mismatch")
        begin_request = {
            "bundle": signed(config, target, baseline, opening=discovery(baseline, controller)),
        }
        status = (finish_channel(begin_channel, begin_request) if begin_channel is not None
                  else remote(config, work, "begin", begin_request))
        require(status["phase"] == "active", "Guardian did not activate discovery")
        observer = start_channel(config, work, "observe")
        write(directory / "last-status.json", status)
        print(json.dumps({"event": "discovery_started", **status}), flush=True)
        next_renew = 0
        while time.time() < status["deadline_epoch"]:
            try:
                status = remote(config, work, "status")
            except (ValueError, OSError, subprocess.SubprocessError):
                if time.time() < status["deadline_epoch"]:
                    raise
                record["deadline_status_receipt_lost"] = True
                break
            if status["phase"] != "active" or time.time() >= status["deadline_epoch"]:
                break
            candidates = [{"terminal_id": row["terminal_id"], "cidr": row["cidr"]}
                          for row in status.get("scan", {}).get("candidates", [])][:8]
            test_candidates = [{"terminal_id": row["terminal_id"], "cidr": row["cidr"]}
                               for row in status.get("scan", {}).get("test_candidates", [])][:8 - len(candidates)]
            to_prune = [cidr for cidr in status.get("stale", {}).get("prunable", [])
                        if cidr not in {row["cidr"] for row in candidates}]
            conservative = admit_sources(record["conservative"], candidates)
            final = prune_sources(conservative, to_prune)
            if not candidates and not test_candidates and final == record["confirmed_final"] and time.time() < next_renew:
                time.sleep(min(2, max(0, status["deadline_epoch"] - time.time())))
                continue
            # Ambiguous admission may safely retain an old IP, never speculatively prune one.
            record["final"] = conservative
            record["pending_final"] = final
            record["pending_conservative"] = conservative
            write(directory / "run.json", record)
            try:
                status = remote(config, work, "tick", {
                    "generation": status["generation"], "candidates": candidates, "prune": to_prune,
                    "test_candidates": test_candidates,
                    "bundle": signed(config, target, final, conservative=conservative),
                })
            except (ValueError, OSError, subprocess.SubprocessError):
                if time.time() < status["deadline_epoch"]:
                    raise
                record["deadline_tick_receipt_lost"] = True
                break
            if status.get("tick_not_applied"):
                break
            require(status["final"] == final, "Guardian committed an unexpected whitelist")
            record["final"] = final
            record["confirmed_final"] = final
            record["conservative"] = conservative
            record.pop("pending_final")
            record.pop("pending_conservative")
            next_renew = time.time() + RENEW_SECONDS
            write(directory / "run.json", record)
            write(directory / "last-status.json", status)
            print(json.dumps({"event": "monitoring", **status}), flush=True)
            remaining = status["deadline_epoch"] - time.time()
            if remaining <= 0:
                break
            time.sleep(min(2, remaining))
        # The existing SSH channel returns a final sanitized receipt before the VM severs it.
        # The cloud guardian, not this waiting command, owns expiry and firewall restoration.
        receipt = finish_channel(observer, {},
                                 timeout=max(35, status["deadline_epoch"] - time.time() + 40))
        known_finals = [record.get(key) for key in (
            "final", "confirmed_final", "pending_final", "conservative", "pending_conservative")]
        require(receipt["phase"] in {"closed", "firewall_closed"} and receipt["final"] in known_finals,
                "Cloud guardian receipt differs from the approved final whitelist")
        record["final"] = receipt["final"]
        write(directory / "final-status.json", receipt)
        for _ in range(8):
            if ports(config) == record["final"]:
                break
            time.sleep(2)
        require(ports(config) == record["final"], "Cloud cleanup not verified; use the printed recovery command")
        write(directory / "next-settings.json", {**config, "reviewedFirewall": record["final"]})
        record.update(cloud_firewall_closed=True, host_ssh_cleanup_verified=receipt["phase"] == "closed",
                      finished_epoch=time.time(), last_observation=receipt)
        write(directory / "run.json", record)
        pending = receipt.get("scan", {}).get("candidates", [])
        pending_test = receipt.get("scan", {}).get("test_candidates", [])
        evidence_errors = receipt.get("evidence_errors", {})
        event = ("finished_with_incomplete_evidence" if evidence_errors else
                 "finished_with_pending_candidates" if pending else "finished")
        print(json.dumps({"event": event, "evidence_errors": evidence_errors,
                          "pending_candidates": pending, "pruning_deferred": receipt.get("pruning_deferred", False),
                          "pending_test_candidates": pending_test,
                          "test_cleanup": receipt.get("test_cleanup"),
                          "run_id": run_id, "firewall": record["final"],
                          "host_ssh_cleanup_verified": record["host_ssh_cleanup_verified"],
                          "last_observation": receipt.get("summary"),
                          "vm_final_evidence": work + "/status.json",
                          "next_settings": str(directory / "next-settings.json")}), flush=True)
        require(not evidence_errors,
                "Firewall closure verified but final evidence is incomplete; inspect VM status")
    except BaseException:
        if cloud_prepared and not record.get("cloud_firewall_closed"):
            try:
                remote(config, work, "request-close", timeout=12)
            except (ValueError, OSError, subprocess.SubprocessError):
                print("Cloud close request unconfirmed; independent lease remains armed.", file=sys.stderr, flush=True)
        raise
    finally:
        for channel in (begin_channel, observer):
            if channel is not None and channel.poll() is None:
                channel.kill()
                channel.communicate(timeout=5)
        if bootstrap_owned and process is not None and not bootstrap_retired:
            ssh_guard.restore()
            ssh_guard.retire_watchdog(watchdog)
            process.wait(timeout=15)
        if cloud_prepared and not record.get("cloud_firewall_closed"):
            # Do not race a cloud promotion: request-close serializes with the VM lock;
            # the exact signed restoration target is journalled before every admission.
            deadline = time.monotonic() + LEASE_SECONDS + 30
            while time.monotonic() < deadline:
                current = ports(config)
                if current in [record.get(key) for key in (
                    "final", "confirmed_final", "pending_final", "conservative", "pending_conservative")]:
                    break
                time.sleep(3)
            else:
                print(f"RESTORATION UNCONFIRMED. Run --recover {run_id} --execute.", file=sys.stderr, flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", type=Path, default=DEFAULT_SETTINGS)
    parser.add_argument("--window-minutes", type=int, default=5, help="Fixed discovery duration, 1-15 (default 5)")
    parser.add_argument("--stale-days", type=int, default=5, help="Prune firewall /32s with last accepted data older than this (default 5)")
    parser.add_argument("--terminal-id", action="append", help="Limit automatic admission to selected enabled IDs")
    parser.add_argument("--allow-unknown-terminals", action="store_true",
                        help="TEST ONLY: temporarily enroll unknown registrations; revoke at expiry")
    parser.add_argument("--execute", action="store_true", help="Authorize firewall discovery and authenticated /32 additions")
    parser.add_argument("--yes", action="store_true", help="Accept the printed plan without an interactive prompt")
    parser.add_argument("--recover", help="Restore a previous run's journalled restricted firewall, without opening discovery")
    parser.add_argument("--bootstrap-guard", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--window", help=argparse.SUPPRESS)
    parser.add_argument("--run-id", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    settings.unoptimized()
    window_seconds(args.window_minutes)
    stale_days(args.stale_days)
    require(not args.yes or args.execute, "--yes requires --execute")
    config = load_config(args.settings)
    if args.bootstrap_guard:
        require(args.execute and os.name == "nt", "Bootstrap watchdog requires explicit Windows execution")
        ssh_guard.configure(config, args.window, network=True, mutations=True)
        ssh_guard.validate_baseline(ssh_guard.check(), fresh=True)
        ssh_guard.watchdog(720, args.run_id)
    elif args.recover:
        require(args.execute, "Recovery is a firewall mutation and requires --execute")
        recover(config, args.recover)
    else:
        run(config, args)


if __name__ == "__main__":
    try:
        main()
    except (Exception, KeyboardInterrupt) as error:
        print(json.dumps({"failure": type(error).__name__,
                          "message": "Rotation did not complete successfully. Inspect run evidence and verify firewall cleanup."}),
              file=sys.stderr)
        raise SystemExit(1)
