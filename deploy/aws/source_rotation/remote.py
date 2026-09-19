"""Root-only VM guardian with a fixed discovery deadline and renewable close lease."""
import argparse
import base64
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import select
import sqlite3
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from deploy.aws.source_rotation.contract import (
    LEASE_SECONDS, admit_sources, canonical, controller_ssh, discovery, ingest_sources,
    preserve_baseline, prune_sources, require, restricted, stale_days, validate_target, window_seconds,
)
from deploy.aws.dashboard import remote_release as backup_helper

BASE = Path("/var/backups/obu-jtt808")
ACTIVE = BASE / "source-rotation-active.json"
LOCK = Path("/run/lock/obu-source-rotation.lock")
CURRENT = Path("/opt/obu-jtt808/current")
MAX_RESPONSE = 1024 * 1024


def save(path, value):
    pending = path.with_suffix(".pending")
    with pending.open("w", encoding="utf-8") as handle:
        json.dump(value, handle, sort_keys=True)
        handle.flush()
        os.fsync(handle.fileno())
    pending.chmod(0o600)
    os.replace(pending, path)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextmanager
def locked():
    import fcntl
    with LOCK.open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def boot_id():
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def validate_envelope(envelope, target, action, body):
    require(isinstance(envelope, dict) and set(envelope) == {"url", "headers", "body"}, "Invalid AWS envelope")
    host = f"lightsail.{target['region']}.amazonaws.com"
    require(envelope["url"] == "https://" + host + "/", "Unexpected AWS endpoint")
    headers = envelope["headers"]
    required = {"authorization", "content-type", "host", "x-amz-date", "x-amz-target"}
    require(isinstance(headers, dict) and set(headers) in (required, required | {"x-amz-security-token"}),
            "Invalid signed header set")
    require(all(isinstance(value, str) and "\n" not in value and "\r" not in value
                for value in headers.values()), "Invalid header value")
    require(headers["host"] == host and headers["content-type"] == "application/x-amz-json-1.1"
            and headers["x-amz-target"] == "Lightsail_20161128." + action, "Unexpected signed AWS action")
    require(headers["authorization"].startswith("AWS4-HMAC-SHA256 "), "Expected SigV4 signature")
    stamp = datetime.strptime(headers["x-amz-date"], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).timestamp()
    require(-5 <= time.time() - stamp <= 240, "Signed request is outside its restoration lifetime")
    payload = base64.b64decode(envelope["body"], validate=True)
    require(len(payload) < 65536 and json.loads(payload) == body, "Signed AWS payload mismatch")
    return payload


def aws(envelope, target, action, body):
    payload = validate_envelope(envelope, target, action, body)
    request = urllib.request.Request(envelope["url"], data=payload, headers=envelope["headers"], method="POST")
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            raw = response.read(MAX_RESPONSE + 1)
        require(len(raw) <= MAX_RESPONSE, "AWS response exceeds bound")
        return json.loads(raw)
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"AWS {action} returned HTTP {error.code}; signed material suppressed") from None
    except (urllib.error.URLError, TimeoutError):
        raise RuntimeError(f"AWS {action} transport failed; restoration must be verified") from None


def get_ports(state, bundle=None):
    bundle = bundle or state["bundle"]
    return canonical(aws(bundle["read"], state["target"], "GetInstancePortStates",
                         {"instanceName": state["target"]["instance"]})["portStates"])


def put_ports(state, envelope, ports):
    response = aws(envelope, state["target"], "PutInstancePublicPorts",
                   {"instanceName": state["target"]["instance"], "portInfos": ports})
    operations = response.get("operations", [response["operation"]] if "operation" in response else [])
    require(operations and all(op.get("status") not in {"Failed", "Error"} for op in operations),
            "AWS restore did not return a successful/pending operation")
    return [op["id"] for op in operations]


def validate_bundle(state, bundle, final, opening=None, conservative=None):
    require(isinstance(bundle, dict) and set(bundle) == (
        {"issued_at", "read", "restore", "retain", "open"} if opening is not None
        else {"issued_at", "read", "restore", "retain"}),
        "Invalid lease bundle")
    require(type(bundle["issued_at"]) in (int, float)
            and -5 <= time.time() - bundle["issued_at"] < 30, "Fresh signed requests are required")
    body = {"instanceName": state["target"]["instance"]}
    validate_envelope(bundle["read"], state["target"], "GetInstancePortStates", body)
    validate_envelope(bundle["restore"], state["target"], "PutInstancePublicPorts", {**body, "portInfos": final})
    validate_envelope(bundle["retain"], state["target"], "PutInstancePublicPorts", {
        **body, "portInfos": conservative if conservative is not None else final})
    if opening is not None:
        validate_envelope(bundle["open"], state["target"], "PutInstancePublicPorts", {**body, "portInfos": opening})
    dates = {envelope["headers"]["x-amz-date"] for key, envelope in bundle.items() if key != "issued_at"}
    require(len(dates) == 1, "Bundle signatures must share one timestamp")
    signed_at = datetime.strptime(next(iter(dates)), "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).timestamp()
    require(abs(signed_at - bundle["issued_at"]) < 1, "Bundle timestamp does not match signatures")


def expired(state):
    now = time.monotonic()
    return (state["boot"] != boot_id() or now >= state["lease_until"]
            or (state.get("deadline") is not None and now >= state["deadline"])
            or state.get("close_requested", False))


def report(state):
    return {key: state[key] for key in (
        "run_id", "phase", "generation", "deadline_epoch", "lease_until_epoch",
        "final", "scan", "admissions", "summary", "error", "close_operations",
        "closed_epoch", "connections_dropped", "stale", "pruned", "firewall_closed_epoch",
        "conservative", "pruning_deferred", "prune_recheck_error", "evidence_errors",
        "allow_unknown_terminals", "test_admissions", "test_cleanup",
    ) if key in state}


def persist(work, state):
    save(work / "private-state.json", state)
    save(work / "status.json", report(state))


def monitor(work, state):
    return registry_type(state["previous"])(
        work, backup_helper, scope=state["scope"],
        allow_unknown_terminals=state.get("allow_unknown_terminals", False))


def registry_type(previous):
    current = checked_release(previous)
    if str(current) not in sys.path:
        sys.path.insert(0, str(current))
    from deploy.aws.source_rotation.registry import RegistryMonitor
    return RegistryMonitor


def checked_release(previous):
    current = CURRENT.resolve()
    require(str(current) == previous["release"], "Live release drift from reviewed source")
    manifest = current / ".live-dashboard-manifest.json"
    require(hashlib.sha256(manifest.read_bytes()).hexdigest() == previous["manifestSha256"]
            and json.loads(manifest.read_text())["source_commit"] == previous["sourceCommit"],
            "Live source/manifest drift")
    return current


def prepare(work, request):
    require(re.fullmatch(r"[0-9a-f]{32}", request["run_id"]), "Invalid run ID")
    require(work == BASE / ("source-rotation-" + request["run_id"]), "Unexpected work path")
    if ACTIVE.exists():
        prior = json.loads(ACTIVE.read_text())
        previous = json.loads((Path(prior["work"]) / "status.json").read_text())
        require(previous["phase"] == "closed", "Previous rotation has not verified cleanup; recover it first")
    target = validate_target(request["target"])
    final = restricted(request["baseline"])
    scope = request.get("scope")
    require(scope is None or (isinstance(scope, list) and scope and len(scope) <= 50 and all(
        isinstance(value, str) and re.fullmatch(r"(?:[0-9]{12}|[0-9]{20})", value) for value in scope)),
        "Invalid terminal scope")
    previous = request["previous"]
    allow_unknown = request.get("allow_unknown_terminals", False)
    require(type(allow_unknown) is bool and (not allow_unknown or scope is None),
            "Invalid unknown-terminal test policy")
    checked_release(previous)
    state = {
        "run_id": request["run_id"], "target": target, "baseline": final, "final": final, "conservative": final,
        "controller": request["controller"], "scope": scope, "phase": "prepared", "generation": 0,
        "seconds": window_seconds(request["minutes"]), "boot": boot_id(), "deadline": None,
        "deadline_epoch": None, "lease_until": time.monotonic() + LEASE_SECONDS,
        "lease_until_epoch": time.time() + LEASE_SECONDS, "admissions": [],
        "stale_days": stale_days(request["stale_days"]), "pruned": [],
        "previous": previous,
        "allow_unknown_terminals": allow_unknown, "test_admissions": [],
    }
    bootstrap = controller_ssh(final, state["controller"])
    validate_bundle(state, request["bundle"], final, bootstrap)
    require(get_ports(state, request["bundle"]) == bootstrap, "Bootstrap firewall mismatch")
    put_ports(state, request["bundle"]["open"], bootstrap)
    require(get_ports(state, request["bundle"]) == bootstrap, "AWS restore self-test mismatch")
    state["bundle"] = {key: value for key, value in request["bundle"].items() if key != "open"}
    state["start"] = monitor(work, state).start()
    state["stale"] = monitor(work, state).stale_sources(ingest_sources(final), state["stale_days"])
    remaining = LEASE_SECONDS - (time.time() - state["bundle"]["issued_at"])
    require(remaining > 60, "Backup exceeded signed-lease preparation budget")
    state["lease_until"] = time.monotonic() + remaining
    state["lease_until_epoch"] = time.time() + remaining
    persist(work, state)
    save(ACTIVE, {"work": str(work), "run_id": state["run_id"]})
    unit = "obu-source-rotation-" + state["run_id"]
    unit_path = Path("/etc/systemd/system") / (unit + ".service")
    require(not unit_path.exists(), "Guardian unit already exists")
    unit_path.write_text(
        "[Unit]\nDescription=Bounded OBU source discovery cleanup\nAfter=network-online.target\n"
        "Wants=network-online.target\n[Service]\nType=exec\nUser=root\nUMask=0077\n"
        f"ExecStart=/usr/bin/python3 {work}/deploy/aws/source_rotation/remote.py --work {work} watch\n"
        "Restart=on-failure\nRestartSec=3\n[Install]\nWantedBy=multi-user.target\n",
        encoding="ascii",
    )
    subprocess.run(["systemctl", "daemon-reload"], check=True, capture_output=True, timeout=15)
    subprocess.run(["systemctl", "enable", "--now", unit], check=True, capture_output=True, timeout=15)
    return report(state)


def require_active(state, request):
    require(state["phase"] == "active" and not expired(state), "Discovery window/lease already ended")
    require(request["generation"] == state["generation"], "Stale admission generation; read status")


def change(work, state, action, request):
    if action == "begin":
        require(state["phase"] == "prepared" and not expired(state), "Prepared lease has expired")
        opening = discovery(state["final"], state["controller"])
        validate_bundle(state, request["bundle"], state["final"], opening)
        require(get_ports(state, request["bundle"]) in (
            state["final"], controller_ssh(state["final"], state["controller"])),
                "Unexpected firewall before discovery")
        state.update(phase="active", deadline=time.monotonic() + state["seconds"],
                     deadline_epoch=time.time() + state["seconds"])
        state["bundle"] = {key: value for key, value in request["bundle"].items() if key != "open"}
        state["lease_until"] = time.monotonic() + LEASE_SECONDS
        state["lease_until_epoch"] = time.time() + LEASE_SECONDS
        persist(work, state)
        state["open_operations"] = put_ports(state, request["bundle"]["open"], opening)
        require(get_ports(state) == opening, "Discovery firewall did not match readback")
    elif action == "tick":
        if expired(state) or state["phase"] in {"closing", "firewall_closed", "closed"}:
            return {**report(state), "tick_not_applied": "window-ended"}
        require_active(state, request)
        candidates = request.get("candidates", [])
        test_candidates = request.get("test_candidates", [])
        require(not test_candidates or state.get("allow_unknown_terminals", False),
                "Unknown-terminal test enrollment was not authorized")
        require(len(candidates) + len(test_candidates) <= 8, "At most eight admissions per tick")
        to_prune = request.get("prune", [])
        retained = state.get("conservative", state["baseline"])
        stale = monitor(work, state).stale_sources(ingest_sources(retained), state["stale_days"])
        require(set(to_prune) <= set(stale["prunable"]), "Source does not have verified stale evidence")
        require(not ({candidate["cidr"] for candidate in candidates} & set(to_prune)),
                "New authenticated sources must not be pruned")
        pruned = sorted(set(to_prune))
        conservative = admit_sources(retained, candidates)
        final = preserve_baseline(state["baseline"], prune_sources(conservative, to_prune), pruned)
        validate_bundle(state, request["bundle"], final, conservative=conservative)
        require(get_ports(state, request["bundle"]) == discovery(state["final"], state["controller"]),
                "Concurrent firewall drift; stop discovery")
        # Persist the authenticated-source cleanup target before changing registry bytes.
        if candidates or test_candidates:
            fresh = monitor(work, state).scan()
            eligible = {(row["terminal_id"], row["cidr"]) for row in fresh["candidates"]}
            require(all((row["terminal_id"], row["cidr"]) in eligible for row in candidates),
                    "Caller proposed a source without on-VM authentication evidence")
            test_eligible = {(row["terminal_id"], row["cidr"]) for row in fresh.get("test_candidates", [])}
            require(all((row["terminal_id"], row["cidr"]) in test_eligible for row in test_candidates),
                    "Caller proposed test enrollment without on-VM registration evidence")
        require(not expired(state), "Deadline elapsed while checking admission")
        state["bundle"] = request["bundle"]
        state["final"] = final
        state["conservative"] = conservative
        state["pruned"] = pruned
        state["generation"] += 1
        state["lease_until"] = time.monotonic() + LEASE_SECONDS
        state["lease_until_epoch"] = time.time() + LEASE_SECONDS
        persist(work, state)
        if candidates:
            state["admissions"].append(monitor(work, state).admit(candidates))
        if test_candidates:
            state["test_admissions"].append(monitor(work, state).admit_tests(test_candidates))
        state["scan"] = monitor(work, state).scan()
        state["stale"] = monitor(work, state).stale_sources(ingest_sources(conservative), state["stale_days"])
    elif action == "request-close":
        state["close_requested"] = True
    else:
        raise ValueError("Unknown guardian operation")
    persist(work, state)
    return report(state)


def peers(port):
    result = subprocess.run(
        ["ss", "-4Htn", "state", "established", f"( sport = :{port} )"],
        capture_output=True, text=True, check=True, timeout=5,
    )
    addresses = set()
    for line in result.stdout.splitlines():
        fields = line.split()
        require(len(fields) == 4 and fields[2].endswith(":" + str(port)), "Unexpected socket inventory format")
        addresses.add(str(ipaddress.IPv4Address(fields[3].rsplit(":", 1)[0])))
    return addresses


def drop_peers(port, addresses):
    for address in sorted(addresses):
        subprocess.run(["ss", "-4", "-K", "dst", address + "/32", "sport", "=", ":" + str(port)],
                       capture_output=True, check=True, timeout=5)
    require(not (peers(port) & addresses), "Unapproved established connections remain")
    return len(addresses)


def close(work, state):
    state["phase"] = "closing"
    persist(work, state)
    # Full exact restoration: Lightsail close(0.0.0.0/0) can remove the whole port.
    if "firewall_closed_epoch" not in state:
        recheck_pruning(work, state)
        state["close_operations"] = put_ports(state, state["bundle"]["restore"], state["final"])
        require(get_ports(state) == state["final"], "Complete restricted firewall restoration is unconfirmed")
        if recheck_pruning(work, state):
            state["close_operations"] += put_ports(state, state["bundle"]["restore"], state["final"])
            require(get_ports(state) == state["final"], "Conservative firewall restoration is unconfirmed")
        state["firewall_closed_epoch"] = time.time()
        persist(work, state)
    networks = [ipaddress.ip_network(cidr) for cidr in ingest_sources(state["final"])]
    denied = {peer for peer in peers(6807) if not any(ipaddress.ip_address(peer) in net for net in networks)}
    state["connections_dropped"] = state.get("connections_dropped", 0) + drop_peers(6807, denied)
    if state.get("allow_unknown_terminals"):
        state["test_cleanup"] = monitor(work, state).revoke_tests()
        persist(work, state)
    state["evidence_errors"] = {}
    for name in ("scan", "summary"):
        try:
            state[name] = getattr(monitor(work, state), name)()
        except (OSError, ValueError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as error:
            state.pop(name, None)
            state["evidence_errors"][name] = type(error).__name__ + ": final evidence unverified"
    state["phase"] = "firewall_closed"
    persist(work, state)
    # Receipt explicitly precedes SSH destruction, not a claim that host cleanup already finished.
    time.sleep(2)
    ssh_sources = state["baseline"][0]["cidrs"]
    if state["controller"] + "/32" not in ssh_sources:
        drop_peers(22, {state["controller"]} & peers(22))
    subprocess.run(["systemctl", "disable", "obu-source-rotation-" + state["run_id"]],
                   check=True, capture_output=True, timeout=10)
    state.update(phase="closed", closed_epoch=time.time())
    state.pop("bundle", None)
    state.pop("error", None)
    persist(work, state)


def recheck_pruning(work, state):
    if not state.get("pruned"):
        return False
    try:
        stale = monitor(work, state).stale_sources(
            ingest_sources(state["conservative"]), state["stale_days"])
        valid = set(state["pruned"]) <= set(stale["prunable"])
        # A connection could deliver accepted traffic between age check and cloud propagation.
        valid = valid and not ({cidr[:-3] for cidr in state["pruned"]} & peers(6807))
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
        state["prune_recheck_error"] = type(error).__name__
        valid = False
    if valid:
        return False
    state.update(final=state["conservative"], pruned=[], pruning_deferred=True)
    state["bundle"]["restore"] = state["bundle"]["retain"]
    persist(work, state)
    return True


def watch(work):
    while True:
        with locked():
            state = json.loads((work / "private-state.json").read_text())
            if state["phase"] == "closed":
                return
            try:
                if expired(state) or state["phase"] in {"closing", "failed", "firewall_closed"}:
                    close(work, state)
                    return
                if state["phase"] == "active":
                    state["scan"] = monitor(work, state).scan()
                state["heartbeat_epoch"] = time.time()
                persist(work, state)
            except Exception as error:
                state["phase"] = "failed"
                state["error"] = type(error).__name__ + ": cleanup requires verified readback"
                persist(work, state)
                # Restart keeps attempting cleanup; a stale signature remains a visible failure.
                raise RuntimeError("Guardian failed; close the public firewall using --recover") from None
        time.sleep(1)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("action", choices=["prepare", "begin", "tick", "request-close", "status", "observe", "watch"])
    args = parser.parse_args(argv)
    require(__debug__ and os.geteuid() == 0, "Non-optimized root Python is required")
    require(args.work.parent == BASE and re.fullmatch(r"source-rotation-[0-9a-f]{32}", args.work.name),
            "Unexpected work directory")
    os.umask(0o077)
    if args.action == "watch":
        watch(args.work)
        return
    if args.action == "observe":
        print(json.dumps({"input_ready": True}), flush=True)
        until = time.monotonic() + 1000
        while time.monotonic() < until:
            state = json.loads((args.work / "status.json").read_text())
            if state["phase"] in {"closed", "firewall_closed"}:
                print(json.dumps(state), flush=True)
                return
            time.sleep(0.1)
        raise RuntimeError("Final guardian report did not arrive")
    if args.action == "begin":
        print(json.dumps({"input_ready": True}), flush=True)
    request = read_request(90 if args.action == "begin" else 10) if args.action != "status" else None
    with locked():
        if args.action == "status":
            state = json.loads((args.work / "private-state.json").read_text())
            output = {**report(state), "heartbeat_epoch": state.get("heartbeat_epoch")}
        else:
            if args.action == "prepare":
                output = prepare(args.work, request)
            else:
                state = json.loads((args.work / "private-state.json").read_text())
                try:
                    output = change(args.work, state, args.action, request)
                except Exception:
                    state.update(close_requested=True, error="Control action failed; automatic cleanup requested")
                    persist(args.work, state)
                    raise
        print(json.dumps(output), flush=True)


def read_request(timeout):
    descriptor = sys.stdin.fileno()
    until = time.monotonic() + timeout
    chunks, size = [], 0
    while True:
        remaining = until - time.monotonic()
        require(remaining > 0 and select.select([descriptor], [], [], remaining)[0], "Request input timed out")
        chunk = os.read(descriptor, min(65536, MAX_RESPONSE + 1 - size))
        if not chunk:
            return json.loads(b"".join(chunks))
        chunks.append(chunk)
        size += len(chunk)
        require(size <= MAX_RESPONSE, "Request exceeds bound")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(json.dumps({"failure": type(error).__name__,
                          "trace": [{"file": Path(frame.filename).name, "line": frame.lineno,
                                     "function": frame.name}
                                    for frame in traceback.extract_tb(error.__traceback__)],
                          "message": "Rotation action failed; verify cleanup. Private contents suppressed."}), flush=True)
        raise SystemExit(1)
