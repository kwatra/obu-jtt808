"""Bounded, additive SSH window for the approved single Lightsail instance."""
import argparse
import ctypes
from ctypes import wintypes
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import ssl
import subprocess
import sys
import time
import urllib.request

try:
    from . import settings
except ImportError:
    import settings

ROOT = settings.STATE
PROFILE = REGION = ACCOUNT = INSTANCE = IP = None
CONFIG = None
NETWORK = MUTATIONS = False
BASELINE = ROOT / "cloud-baseline.json"
EVENTS = ROOT / "cloud-events.jsonl"


def configure(value, window, *, network=False, mutations=False):
    global CONFIG, ROOT, PROFILE, REGION, ACCOUNT, INSTANCE, IP, BASELINE, EVENTS, NETWORK, MUTATIONS
    settings.unoptimized()
    CONFIG = value
    ROOT = settings.window_path(window)
    ROOT.mkdir(parents=True, exist_ok=True)
    PROFILE, REGION, ACCOUNT, INSTANCE, IP = (value[name] for name in (
        "profile", "region", "account", "instance", "ip"))
    BASELINE, EVENTS = ROOT / "cloud-baseline.json", ROOT / "cloud-events.jsonl"
    NETWORK, MUTATIONS = network, mutations


def aws(*args):
    settings.require(CONFIG is not None and NETWORK, "Configured network authorization required")
    allowed = {("sts", "get-caller-identity"),
               ("lightsail", "get-instance"), ("lightsail", "get-static-ip"),
               ("lightsail", "get-instance-port-states"),
               ("lightsail", "open-instance-public-ports"),
               ("lightsail", "close-instance-public-ports")}
    settings.require(tuple(args[:2]) in allowed, "AWS operation is not admitted")
    if args[1] in {"open-instance-public-ports", "close-instance-public-ports"}:
        settings.require(MUTATIONS, "Explicit authorization for bounded SSH change required")
    result = subprocess.run(
        ["aws", *args, "--profile", PROFILE, "--region", REGION,
         "--no-cli-pager", "--output", "json"],
        capture_output=True, text=True, timeout=45, cwd=settings.REPO,
        env={**os.environ, "AWS_MAX_ATTEMPTS": "1"},
    )
    if result.returncode:
        raise RuntimeError("AWS operation failed: " + " ".join(args[:2]))
    return json.loads(result.stdout or "{}")


def canonical(ports):
    return settings.canonical(ports)


def identity():
    who = aws("sts", "get-caller-identity")
    instance = aws("lightsail", "get-instance", "--instance-name", INSTANCE)["instance"]
    static = aws("lightsail", "get-static-ip", "--static-ip-name", CONFIG["staticIpResource"])["staticIp"]
    configured = subprocess.check_output(
        ["aws", "configure", "get", "region", "--profile", PROFILE],
        text=True, stderr=subprocess.DEVNULL, timeout=15, cwd=settings.REPO).strip()
    assert who["Account"] == ACCOUNT and configured == REGION
    assert instance["name"] == INSTANCE and instance["location"]["regionName"] == REGION
    assert instance["arn"] == CONFIG["instanceArn"]
    assert instance["publicIpAddress"] == IP and instance["isStaticIp"]
    assert instance["state"]["name"] == "running"
    assert static["name"] == CONFIG["staticIpResource"]
    assert static["ipAddress"] == IP and static["attachedTo"] == INSTANCE
    assert static["isAttached"] and static["location"]["regionName"] == REGION
    return {"account": ACCOUNT, "region": REGION, "instance": INSTANCE, "ip": IP,
            "principal": who["Arn"], "state": "running"}


def ports():
    return canonical(aws("lightsail", "get-instance-port-states",
                         "--instance-name", INSTANCE)["portStates"])


def log(event, **data):
    with EVENTS.open("a", encoding="utf-8") as file:
        file.write(json.dumps({"time_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                               "event": event, **data}, sort_keys=True) + "\n")


def probe(port):
    settings.require(NETWORK, "Explicit network authorization required")
    try:
        with socket.create_connection((IP, port), 4):
            return port, True
    except OSError:
        return port, False


def public_checks():
    settings.require(NETWORK, "Explicit network authorization required")
    status = dict(probe(port) for port in [22, 80, 443, 9108, 9110])
    with socket.create_connection((IP, 443), 10) as sock:
        with ssl.create_default_context().wrap_socket(sock, server_hostname=IP) as tls:
            cert = tls.getpeercert()
            tls.sendall(f"GET / HTTP/1.1\r\nHost: {IP}\r\nConnection: close\r\n\r\n".encode())
            response = tls.recv(4096).split(b"\r\n", 1)[0].decode("ascii")
            result = {"reachable": status, "tls_verified": True, "tls": tls.version(),
                      "certificate_not_after": cert["notAfter"], "https": response}
    assert status[443] and not any(status[p] for p in [80, 9108, 9110])
    assert " 401 " in response
    return result


def capture():
    assert not BASELINE.exists(), "Do not overwrite the recorded firewall baseline"
    target = identity()
    current = ports()
    assert current == CONFIG["reviewedFirewall"], "Reviewed complete firewall drift"
    controller = urllib.request.urlopen("https://checkip.amazonaws.com", timeout=15).read().decode().strip()
    assert ipaddress.ip_address(controller).version == 4
    temporary = json.loads(json.dumps(current))
    ssh = next(p for p in temporary if p["fromPort"] == 22)
    assert controller + "/32" not in ssh["cidrs"]
    ssh["cidrs"] = sorted(ssh["cidrs"] + [controller + "/32"])
    value = {**target, "controller": controller, "baseline": current,
             "captured_epoch": time.time(), "settings_sha256": settings.settings_digest(CONFIG),
             "temporary": temporary, "public": public_checks()}
    assert not value["public"]["reachable"][22], "Baseline controller SSH must be closed"
    with BASELINE.open("x", encoding="utf-8") as handle:
        json.dump(value, handle, indent=2)
    log("baseline", controller=controller, ports=current)
    print(json.dumps(value, indent=2))


def check(expected="baseline"):
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    validate_baseline(baseline)
    identity()
    assert ports() == baseline[expected], "Firewall drift; abort"
    return baseline


def validate_baseline(baseline, *, fresh=False):
    assert CONFIG is not None
    assert baseline["settings_sha256"] == settings.settings_digest(CONFIG), "Settings/baseline drift"
    assert all(baseline[key] == CONFIG[key] for key in ("account", "region", "instance", "ip"))
    assert baseline["baseline"] == CONFIG["reviewedFirewall"]
    controller = ipaddress.ip_address(baseline["controller"])
    assert controller.version == 4
    temporary = json.loads(json.dumps(baseline["baseline"]))
    ssh = next(p for p in temporary if p["fromPort"] == 22)
    assert str(controller) + "/32" not in ssh["cidrs"]
    ssh["cidrs"] = sorted(ssh["cidrs"] + [str(controller) + "/32"])
    assert baseline["temporary"] == temporary, "Only additive controller SSH /32 is admitted"
    if fresh:
        assert 0 <= time.time() - baseline["captured_epoch"] <= 900, "Stale baseline; capture a new window"


def open_window(run_id):
    require_watchdog(run_id)
    paths = set(ROOT.glob("watchdog-*.json")) | set(settings.STATE.glob("windows/*/watchdog-*.json"))
    for path in paths:
        state = json.loads(path.read_text())
        if state["run_id"] != run_id:
            assert state["state"] in {"retired", "completed"}, "Previous watchdog has not acknowledged retirement"
    baseline = check()
    validate_baseline(baseline, fresh=True)
    current_ip = urllib.request.urlopen("https://checkip.amazonaws.com", timeout=15).read().decode().strip()
    assert current_ip == baseline["controller"], "Controller IPv4 drift"
    request = ROOT / "ssh-add.json"
    request.write_text(json.dumps({"instanceName": INSTANCE, "portInfo": {
        "fromPort": 22, "toPort": 22, "protocol": "tcp",
        "cidrs": [baseline["controller"] + "/32"],
    }}), encoding="utf-8")
    reply = aws("lightsail", "open-instance-public-ports", "--cli-input-json", "file://" + str(request))
    operations = reply.get("operations", [reply["operation"]] if "operation" in reply else [])
    log("ssh_open_requested", operations=[operation["id"] for operation in operations])
    for _ in range(12):
        if ports() == baseline["temporary"]:
            log("ssh_open_verified")
            print("Temporary controller-only SSH window verified")
            return
        time.sleep(2)
    raise RuntimeError("Temporary firewall did not match exactly")


def restore(baseline=None):
    if baseline is None:
        baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    validate_baseline(baseline)
    identity()
    current = ports()
    if current == baseline["baseline"]:
        log("baseline_already_restored")
        return
    drifted = current != baseline["temporary"]
    ssh = next((rule for rule in current if rule["protocol"] == "tcp"
                and rule["fromPort"] == rule["toPort"] == 22), None)
    if not ssh or baseline["controller"] + "/32" not in ssh["cidrs"]:
        raise RuntimeError("Unrelated firewall drift and temporary SSH delta absent; no mutation attempted")
    request = {"instanceName": INSTANCE, "portInfo": {
        "fromPort": 22, "toPort": 22, "protocol": "tcp",
        "cidrs": [baseline["controller"] + "/32"],
    }}
    reply = aws("lightsail", "close-instance-public-ports", "--cli-input-json", json.dumps(request))
    operations = reply.get("operations", [reply["operation"]] if "operation" in reply else [])
    for _ in range(12):
        current = ports()
        if current == baseline["baseline"]:
            print("Exact baseline firewall restored")
            log("ssh_close_requested", operations=[operation["id"] for operation in operations], drift_detected=drifted)
            log("baseline_restored_exact")
            return
        time.sleep(2)
    raise RuntimeError("Firewall is NOT the recorded exact baseline")


def process_identity(pid):
    assert os.name == "nt", "Controller watchdog requires Windows process creation identity"
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x1000, False, pid)
    assert handle, "Watchdog process is not alive"
    try:
        code = wintypes.DWORD()
        times = [wintypes.FILETIME() for _ in range(4)]
        assert kernel.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value == 259
        assert kernel.GetProcessTimes(handle, *(ctypes.byref(value) for value in times))
        return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
    finally:
        kernel.CloseHandle(handle)


def require_watchdog(run_id, minimum_remaining=600):
    assert re.fullmatch(r"[0-9a-f]{32}", run_id)
    state = json.loads((ROOT / ("watchdog-" + run_id + ".json")).read_text())
    assert state["run_id"] == run_id and state["state"] == "armed" and state["seconds"] in {720, 1440}
    assert state["baseline_sha256"] == hashlib.sha256(BASELINE.read_bytes()).hexdigest()
    assert state["process_created"] == process_identity(state["pid"])
    assert 0 <= time.monotonic() - state["heartbeat_monotonic"] < 15
    assert state["deadline_monotonic"] - time.monotonic() >= minimum_remaining
    return state


def retire_watchdog(run_id):
    assert re.fullmatch(r"[0-9a-f]{32}", run_id)
    check()
    state_path = ROOT / ("watchdog-" + run_id + ".json")
    state = json.loads(state_path.read_text())
    if state["state"] in {"retired", "completed"}:
        print(json.dumps({"watchdog_retired": run_id, "state": state["state"]}), flush=True)
        return
    require_watchdog(run_id, minimum_remaining=0)
    (ROOT / ("retire-" + run_id)).write_text(run_id, encoding="ascii")
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        state = json.loads(state_path.read_text())
        if state["state"] in {"retired", "completed"}:
            print(json.dumps({"watchdog_retired": run_id, "state": state["state"]}), flush=True)
            return
        time.sleep(0.5)
    raise RuntimeError("Watchdog retirement not acknowledged; do not reopen SSH")


def watchdog(seconds, run_id):
    assert seconds in {720, 1440} and re.fullmatch(r"[0-9a-f]{32}", run_id)
    path = ROOT / ("watchdog-" + run_id + ".json")
    assert not path.exists(), "Watchdog run must be unique"
    assert not any(settings.STATE.glob("windows/*/watchdog-" + run_id + ".json")), "Watchdog ID already used"
    baseline_snapshot = json.loads(BASELINE.read_text(encoding="utf-8"))
    state = {"run_id": run_id, "pid": os.getpid(), "process_created": process_identity(os.getpid()),
             "state": "armed", "seconds": seconds, "deadline_monotonic": time.monotonic() + seconds,
             "baseline_sha256": hashlib.sha256(BASELINE.read_bytes()).hexdigest()}
    def record():
        state["heartbeat_monotonic"] = time.monotonic()
        temporary = path.with_suffix(".tmp")
        for attempt in range(3):
            try:
                temporary.write_text(json.dumps(state), encoding="utf-8")
                os.replace(temporary, path)
                return
            except OSError:
                if attempt == 2:
                    raise
                time.sleep(0.1)
    retired = False
    try:
        record()
        log("watchdog_armed", run_id=run_id, pid=state["pid"], deadline_seconds=seconds)
        print(json.dumps({"watchdog_armed": state}), flush=True)
        while time.monotonic() < state["deadline_monotonic"]:
            retirement = ROOT / ("retire-" + run_id)
            if retirement.exists() and retirement.read_text() == run_id:
                check()
                retired = True
                state["state"] = "retired"
                record()
                log("watchdog_retired", run_id=run_id)
                return
            time.sleep(max(0, min(5, state["deadline_monotonic"] - time.monotonic())))
            record()
    finally:
        if not retired:
            restored = False
            try:
                restore(baseline_snapshot)
                restored = True
            except Exception:
                state["state"] = "restoration_unconfirmed"
                try:
                    record()
                except OSError:
                    pass
            if not restored:
                raise RuntimeError("Watchdog restoration unconfirmed; operator action required")
            log("watchdog_completed", run_id=run_id)
    state["state"] = "completed"
    record()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["capture", "check", "open", "restore", "public", "watchdog", "status", "retire"])
    parser.add_argument("--seconds", type=int, default=720)
    parser.add_argument("--run-id")
    settings.arguments(parser, network=True, mutation=True, window=True)
    args = parser.parse_args()
    if args.action != "status":
        settings.permissions(args, mutation=args.action in {"open", "restore", "watchdog", "retire"})
    configure(settings.load(args.settings), args.window, network=args.allow_network, mutations=args.authorize_change)
    if args.action == "watchdog":
        assert os.name == "nt", "Watchdog controller is Windows-only"
        validate_baseline(check(), fresh=True)
    if args.action == "capture": capture()
    elif args.action == "check": print(json.dumps(check()))
    elif args.action == "open": open_window(args.run_id)
    elif args.action == "restore": restore()
    elif args.action == "public": print(json.dumps(public_checks()))
    elif args.action == "retire": retire_watchdog(args.run_id)
    elif args.action == "status": print(json.dumps(require_watchdog(args.run_id)))
    else: watchdog(args.seconds, args.run_id)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(json.dumps({"failure": type(error).__name__,
                          "message": "Guard failed closed; inspect private state; no automatic mutation retry"}))
        raise SystemExit(1)
