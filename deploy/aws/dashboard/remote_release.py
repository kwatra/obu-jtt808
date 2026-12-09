"""Root-only dashboard API/assets overlay; no private data emitted."""
import argparse
import calendar
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import stat
import subprocess
import tarfile
import time
import traceback
import urllib.request
from urllib.parse import urlencode

APP = Path("/opt/obu-jtt808")
CURRENT = APP / "current"
DB = Path("/var/lib/obu-jtt808/jtt808.sqlite3")
BASE = Path("/var/backups/obu-jtt808")
ASSETS = ("jtt808_server/dashboard.py",) + tuple("jtt808_server/dashboard_assets/" + name
               for name in ("dashboard.js", "dashboard.css", "index.html"))
MANIFEST = ".live-dashboard-manifest.json"


def emit(kind, **values):
    print(json.dumps({"kind": kind, "utc": utc(), **values}, sort_keys=True), flush=True)


def utc():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def run(*args):
    result = subprocess.run(args, capture_output=True, timeout=90)
    if result.returncode:
        raise RuntimeError("Command failed: " + args[0])
    return result.stdout


def digest(path):
    sha = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def save(path, data):
    path = Path(path)
    pending = path.with_name(path.name + ".pending")
    with pending.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, sort_keys=True)
        handle.flush()
        os.fsync(handle.fileno())
    pending.chmod(0o600)
    os.replace(pending, path)


@contextmanager
def lifecycle_lock(work, wait_seconds=5):
    import fcntl
    with (work / "lifecycle.lock").open("a") as handle:
        deadline = time.monotonic() + wait_seconds
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                assert time.monotonic() < deadline, "Lifecycle transition is busy"
                time.sleep(0.05)
        yield


def registry_enabled(value):
    if value is None:
        return True
    if isinstance(value, bool):
        return value
    assert isinstance(value, str), "Invalid registry enablement type"
    normalized = value.strip().lower()
    assert normalized in {"1", "true", "yes", "on", "0", "false", "no", "off"}, "Invalid registry enablement"
    return normalized in {"1", "true", "yes", "on"}


def tree(directory):
    result = {}
    metadata = Path(directory).stat()
    assert metadata.st_uid == 0 and not metadata.st_mode & 0o022, "Release root not immutable"
    for path in sorted(Path(directory).rglob("*")):
        assert not path.is_symlink(), "Release contains a symlink"
        metadata = path.stat()
        assert metadata.st_uid == 0 and not metadata.st_mode & 0o022, "Release not root-immutable"
        if path.is_file():
            result[path.relative_to(directory).as_posix()] = digest(path)
    return result


def protected_files():
    paths = set()
    for root in (Path("/etc/obu-jtt808"), Path("/etc/systemd/system/obu-jtt808.service.d"),
                 Path("/etc/systemd/system/caddy.service.d")):
        if root.exists():
            paths.update(path for path in root.rglob("*") if path.is_file())
    paths.update(Path(value) for value in (
        "/etc/caddy/Caddyfile", "/etc/systemd/system/obu-jtt808.service",
        "/lib/systemd/system/caddy.service") if Path(value).is_file())
    assert Path("/etc/obu-jtt808/devices.json") in paths
    assert Path("/etc/obu-jtt808/server.env") in paths
    assert Path("/etc/caddy/Caddyfile") in paths
    return sorted(paths)


def protected_snapshot():
    return {str(path): {"sha256": digest(path), "mode": stat.S_IMODE(path.stat().st_mode),
                       "uid": path.stat().st_uid, "gid": path.stat().st_gid}
            for path in protected_files()}


def deployed_marker():
    path = Path("/etc/obu-jtt808/deployed-commit")
    value = path.read_text().strip()
    references = re.findall(r"(?<![0-9a-f])[0-9a-f]{7,40}(?![0-9a-f])", value)
    assert 0 < len(value) < 4096 and references, "Deployed marker has no recognizable source reference"
    return {"format": "bare_commit" if re.fullmatch(r"[0-9a-f]{40}", value) else "annotated_overlay_marker",
            "commit_references": references, "sha256": digest(path)}


@contextmanager
def connection(path=DB):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
    con.execute("PRAGMA query_only=ON")
    con.execute("PRAGMA temp_store=MEMORY")
    try:
        yield con
    finally:
        con.close()


def db_summary(con):
    con.execute("BEGIN")
    try:
        schema = list(con.execute(
            "SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name"))
        counts = {name: con.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
                  for name in ("raw_frames", "messages", "locations", "schema_migrations")}
        accepted, latest = con.execute(
            "SELECT COUNT(*), MAX(received_at) FROM raw_frames WHERE accepted=1").fetchone()
        pilot_raw, pilot_accepted, pilot_latest = con.execute(
            "SELECT COUNT(*), COALESCE(SUM(accepted),0), MAX(CASE WHEN accepted=1 THEN received_at END) "
            "FROM raw_frames WHERE terminal_id=?", ("009217030975",)).fetchone()
        raw_max = con.execute("SELECT COALESCE(MAX(id),0) FROM raw_frames").fetchone()[0]
        return {"counts": counts, "accepted": accepted, "last_accepted_utc": latest,
                "pilot_raw": pilot_raw, "pilot_accepted": pilot_accepted,
                "pilot_last_accepted_utc": pilot_latest,
                "raw_max": raw_max,
                "schema_sha256": hashlib.sha256(json.dumps(schema).encode()).hexdigest(),
                "journal_mode": con.execute("PRAGMA journal_mode").fetchone()[0]}
    finally:
        con.rollback()


def active_counts(con, identities):
    if not identities:
        return {"raw_frames": 0, "accepted": 0, "terminal_count": 0}
    placeholders = ",".join("?" for _ in identities)
    raw, accepted = con.execute(
        f"SELECT COUNT(*),COALESCE(SUM(accepted),0) FROM raw_frames WHERE terminal_id IN ({placeholders})",
        identities).fetchone()
    return {"raw_frames": raw, "accepted": accepted, "terminal_count": len(identities)}


def service(name):
    wanted = ["ActiveState", "SubState", "MainPID", "NRestarts", "ExecMainStartTimestamp"]
    output = run("systemctl", "show", name, "--property=" + ",".join(wanted)).decode()
    result = dict(line.split("=", 1) for line in output.splitlines() if "=" in line)
    assert result["ActiveState"] == "active" and result["SubState"] == "running"
    return result


def listeners():
    output = run("ss", "-ltnH").decode()
    result = []
    for line in output.splitlines():
        local = line.split()[3]
        if local.rsplit(":", 1)[-1] in {"22", "80", "443", "6807", "9108", "9110"}:
            result.append(local)
    assert "127.0.0.1:9108" in result and "127.0.0.1:9110" in result
    assert all(addr == "127.0.0.1:" + addr.rsplit(":", 1)[-1]
               for addr in result if addr.rsplit(":", 1)[-1] in {"9108", "9110"})
    assert not any(addr.endswith(":80") for addr in result)
    return sorted(result)


def http_bytes(path, port=9110, *, timeout=15):
    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=timeout) as response:
        assert response.status == 200
        return response.read()


def api_summary(require_playback=False, *, request_timeout=None):
    def fetch(path):
        return http_bytes(path) if request_timeout is None else http_bytes(path, timeout=request_timeout)

    data = json.loads(fetch("/api/dashboard?limit=1" + ("&playback=all&fleet=all" if require_playback else "")))
    statuses = data.get("bus_status")
    assert isinstance(statuses, list), "Deployed backend lacks bus_status API"
    forbidden = {"raw", "raw_hex", "body", "body_hex", "body_sha256", "parsed_json",
                 "peer_ip", "peer_port", "auth_code", "auth_code_file", "auth_code_env",
                 "authentication_code", "error_detail", "event_key"}
    def inspect(value):
        if isinstance(value, dict):
            assert not forbidden.intersection(value), "Unsafe API field"
            for child in value.values(): inspect(child)
        elif isinstance(value, list):
            for child in value: inspect(child)
    inspect(data)
    result = {"http": 200, "bus_status_available": True,
            "bus_status_count": len(statuses), "safe_key_check": True,
            "preview": bool(data.get("preview")),
            "external_tiles_enabled": data["map"]["external_tiles_enabled"]}
    if require_playback:
        assert {bus["terminal_id"] for bus in data["observed_buses"]} == {bus["terminal_id"] for bus in statuses}
        if statuses:
            selected = json.loads(fetch("/api/dashboard?limit=1&fleet=all&" + urlencode(
                {"terminal_id": statuses[0]["terminal_id"]})))
            inspect(selected)
            assert len(selected["bus_status"]) == 1
            assert len(selected["observed_buses"]) == len(statuses)
            result["filtered_bus_count"] = 1
        result["full_fleet_inventory"] = len(data["observed_buses"])
        playback = data["playback"]
        assert playback["scope"] == "all" and 0 < playback["per_bus_limit"] <= 200
        assert {bus["terminal_id"] for bus in playback["buses"]} == {bus["terminal_id"] for bus in statuses}
        coverage = []
        for index, bus in enumerate(playback["buses"], 1):
            rows = [row for row in playback["locations"] if row["terminal_id"] == bus["terminal_id"]]
            assert len(rows) == bus["loaded_reports"] <= playback["per_bus_limit"]
            usable = [row for row in rows if row.get("positioned") and row.get("gps_time")
                      and not row.get("flags", {}).get("zero_coordinate")]
            coverage.append({"bus": index, "loaded_reports": len(rows), "has_more": bus["has_more"],
                             "usable_gps_times": len({row["gps_time"] for row in usable}),
                             "distinct_positions": len({(row["latitude"], row["longitude"]) for row in usable})})
        result["per_bus_replay"] = coverage
        result["report_page_size"] = len(data["locations"])
        windowed = json.loads(fetch("/api/dashboard?limit=1&playback=window&fleet=all"))
        inspect(windowed)
        replay_window = windowed["playback"]
        assert replay_window["scope"] == "window"
        assert all(replay_window[key] == windowed["filters"][key] for key in ("from", "to"))
        lower, upper = (datetime.fromisoformat(replay_window[key]) for key in ("from", "to"))
        assert all(lower <= datetime.fromisoformat(row["received_at"]) <= upper
                   for row in replay_window["locations"])
        result["windowed_replay"] = {
            "from": replay_window["from"], "to": replay_window["to"],
            "reports": len(replay_window["locations"]),
            "gps_observations_in_period": sum(
                row.get("positioned") and not row.get("flags", {}).get("zero_coordinate")
                and lower <= datetime.fromisoformat(row["gps_time"]) <= upper
                for row in replay_window["locations"] if row.get("gps_time")),
        }
        active = json.loads(fetch("/api/dashboard?fleet=all&playback=window&activity=1&active_min=3&limit=1"))
        inspect(active)
        activity = active["activity"]
        assert activity["bucket_seconds"] == 600
        assert activity["receive"]["clock"] == "received_at"
        assert activity["playback"]["clock"] == "corrected_gps_time"
        for series in (activity["receive"], activity["playback"]):
            assert len(series["bins"]) <= 20000
            times = [datetime.fromisoformat(item[0]) for item in series["bins"]]
            assert times == sorted(set(times))
            assert all(time.timestamp() % 600 == 0 for time in times)
            assert all(isinstance(count, int) and 0 < count <= len(statuses) for _, count in series["bins"])
        resolved = activity["resolved"]
        assert resolved["minimum_buses"] == 3 and isinstance(resolved["matched"], bool)
        if resolved["matched"]:
            lower, upper = (datetime.fromisoformat(resolved[key]) for key in ("from", "to"))
            assert lower < upper and upper - lower <= timedelta(days=31)
            assert active["filters"]["scope"] == "window"
            assert all(active["filters"][key] == active["playback"][key] == resolved[key] for key in ("from", "to"))
            assert all(lower <= datetime.fromisoformat(row["received_at"]) <= upper
                       for row in active["locations"] + active["playback"]["locations"])
        else:
            assert active["filters"]["scope"] == "empty"
            assert active["filters"]["from"] is None and active["filters"]["to"] is None
            assert not active["locations"] and not active["playback"]["locations"]
            assert active["counts"]["locations"] == active["counts"]["received"] == 0
        none = json.loads(http_bytes("/api/dashboard?fleet=all&playback=window&activity=1&active_min=3&selection=none"))
        inspect(none)
        assert not none["bus_status"] and not none["locations"] and not none["playback"]["locations"]
        assert not none["activity"]["receive"]["bins"] and not none["activity"]["resolved"]["matched"]
        assert len(none["observed_buses"]) == len(statuses)
        result["last_active_three"] = {
            "resolved": resolved, "receive_nonzero_bins": len(activity["receive"]["bins"]),
            "playback_nonzero_bins": len(activity["playback"]["bins"]),
            "report_count": active["counts"]["locations"], "empty_selection_verified": True,
        }
    return result


def can_profile_module():
    try:
        from . import can_release
    except ImportError:
        import can_release
    return can_release


def admitted_spec(spec, *, can_profile=False, source_identity=False, vidya=False, apc=False,
                  binary_decoder=False, accept_binary=False, source_ip_independent=False):
    assert not source_identity or can_profile, "Identity admission needs the explicit profile pipeline"
    assert not vidya or (can_profile and not source_identity), "Vidya needs its separate explicit admission"
    assert not apc or (can_profile and not source_identity and not vidya), "APC needs its separate explicit admission"
    assert not binary_decoder or apc, "Binary APC decoder requires explicit APC admission"
    assert not accept_binary or (apc and binary_decoder), "APC acceptance requires its explicit decoder admission"
    assert not source_ip_independent or accept_binary, "Source-IP policy requires explicit acceptance admission"
    fields = {"commit", "archive_sha256", "archive_bytes", "files", "baseline_commit",
              "runtime_changed_files", "baseline_backend_sha256_lf", "served_files",
              "expected_previous_release", "expected_previous_source", "expected_previous_manifest"}
    if can_profile:
        fields |= {"release_profile", "feature_base", "derivations"}
        if "runtime_source" in spec:
            fields.add("runtime_source")
    assert set(spec) == fields, "Remote admission contains unexpected fields"
    for key in ("commit", "baseline_commit", "expected_previous_source"):
        assert isinstance(spec[key], str) and re.fullmatch(r"[0-9a-f]{40}", spec[key])
    for key in ("archive_sha256", "expected_previous_manifest"):
        assert isinstance(spec[key], str) and re.fullmatch(r"[0-9a-f]{64}", spec[key])
    assert spec["baseline_commit"] == spec["expected_previous_source"]
    assert re.fullmatch(r"/opt/obu-jtt808/releases/live-" + spec["expected_previous_source"]
                        + r"-\d{8}T\d{6}Z", spec["expected_previous_release"])
    changed = spec["runtime_changed_files"]
    assert isinstance(changed, list) and changed == sorted(set(changed))
    allowed = can_profile_module().admitted_files(spec) if can_profile else ASSETS
    assert changed and set(changed) <= set(allowed), "No docs-only release or non-dashboard overlay"
    if can_profile:
        assert (spec["release_profile"] == can_profile_module().IDENTITY_PROFILE) == source_identity, (
            "Source identity requires its separate explicit admission")
        assert (spec["release_profile"] == can_profile_module().VIDYA_PROFILE) == vidya, (
            "Vidya requires its separate explicit admission")
        assert (spec["release_profile"] in can_profile_module().APC_PROFILES) == apc, (
            "APC requires its separate explicit admission")
        assert (spec["release_profile"] in {can_profile_module().APC_DECODER_PROFILE,
                                          can_profile_module().APC_ACCEPT_PROFILE}) == binary_decoder, (
            "Binary APC decoder requires its separate explicit admission")
        assert (spec["release_profile"] == can_profile_module().APC_ACCEPT_PROFILE) == accept_binary, (
            "Binary APC acceptance requires its separate explicit admission")
        assert can_profile_module().source_ip_profile(spec) == source_ip_independent, (
            "Source-IP policy requires its separate explicit admission")
        can_profile_module().validate_spec(spec)
    assert set(spec["files"]) == set(changed)
    assert type(spec["archive_bytes"]) is int and 0 < spec["archive_bytes"] <= 10 * 1024 * 1024
    for value in spec["files"].values():
        assert set(value) == {"sha256", "bytes", "git_blob"}
        assert re.fullmatch(r"[0-9a-f]{64}", value["sha256"])
        assert re.fullmatch(r"[0-9a-f]{40}", value["git_blob"])
        assert type(value["bytes"]) is int and 0 < value["bytes"] <= 5 * 1024 * 1024
    assert isinstance(spec["baseline_backend_sha256_lf"], dict)
    for name, sha in spec["baseline_backend_sha256_lf"].items():
        assert re.fullmatch(r"jtt808_server/(?:[A-Za-z0-9_]+/)*[A-Za-z0-9_]+\.py", name)
        assert re.fullmatch(r"[0-9a-f]{64}", sha)
    served = {"jtt808_server/dashboard_assets/" + name for name in (
        "dashboard.js", "dashboard.css", "index.html", "leaflet.js", "leaflet.css")}
    if can_profile:
        served |= can_profile_module().NEW_FILES
        if apc:
            served |= can_profile_module().APC_ASSETS
    assert set(spec["served_files"]) == served
    for value in spec["served_files"].values():
        assert set(value) == {"sha256", "bytes"} and re.fullmatch(r"[0-9a-f]{64}", value["sha256"])
        assert type(value["bytes"]) is int and 0 < value["bytes"] <= 5 * 1024 * 1024
    return spec


def previous_matches(previous, manifest_sha, manifest_source, spec):
    assert previous == Path(spec["expected_previous_release"]), "Deployed release drift from reviewed baseline"
    assert manifest_sha == spec["expected_previous_manifest"], "Previous manifest drift"
    assert manifest_source == spec["expected_previous_source"], "Previous source drift"


def preflight(work, allow_quiet_fleet=False, inspection_only=False, spec=None, *, can_profile=False,
              historical_data=False, source_identity=False, vidya=False, apc=False, binary_decoder=False,
              accept_binary=False, source_ip_independent=False, api_request_timeout=None):
    assert os.geteuid() == 0
    assert CURRENT.is_symlink(), "Current release is not a symlink"
    previous = CURRENT.resolve()
    emit("observed_release_path", previous_release=str(previous), inspection_only=inspection_only)
    assert previous.parent == APP / "releases", "Current release is outside the immutable release directory"
    manifest_path = previous / MANIFEST
    manifest = json.loads(manifest_path.read_text()) if manifest_path.is_file() else {}
    manifest_sha = digest(manifest_path) if manifest_path.is_file() else None
    manifest_source = manifest.get("source_commit")
    assert manifest_source is None or (isinstance(manifest_source, str) and re.fullmatch(r"[0-9a-f]{40}", manifest_source))
    emit("observed_manifest", sha256=manifest_sha, source_commit=manifest_source)
    if not inspection_only:
        previous_matches(previous, manifest_sha, manifest_source, admitted_spec(
            spec, can_profile=can_profile, source_identity=source_identity, vidya=vidya, apc=apc,
            binary_decoder=binary_decoder, accept_binary=accept_binary,
            source_ip_independent=source_ip_independent))
    revision = deployed_marker()
    emit("release_identity", previous_release=str(previous), deployed_marker=revision)
    registry = json.loads(Path("/etc/obu-jtt808/devices.json").read_bytes())
    records = registry["devices"]
    assert isinstance(records, dict) and records
    readiness = json.loads(http_bytes("/readyz", 9108))
    assert readiness == {"database": "open", "listeners": ["plain"], "status": "ready"}
    with connection() as con:
        summary = db_summary(con)
        sqlite_bytes = con.execute("PRAGMA page_count").fetchone()[0] * con.execute("PRAGMA page_size").fetchone()[0]
        cutoff = (datetime.now(timezone.utc) - timedelta(seconds=180)).isoformat()
        active_ids = sorted(row[0] for row in con.execute(
            "SELECT DISTINCT terminal_id FROM raw_frames WHERE accepted=1 AND received_at>=?",
            (cutoff,)) if row[0] in records and registry_enabled(records[row[0]].get("enabled")))
        recent_raw = con.execute(
            "SELECT COUNT(*) FROM raw_frames WHERE julianday(received_at)>=julianday('now','-180 seconds')"
        ).fetchone()[0]
        assert inspection_only or active_ids or historical_data or source_identity or vidya or apc or (allow_quiet_fleet and recent_raw == 0), (
            "No currently active approved registry identity")
        assert not accept_binary or active_ids or allow_quiet_fleet, (
            "APC acceptance with no active approved devices needs explicit quiet-fleet approval")
        current_activity = active_counts(con, active_ids)
        approved_ids = sorted(key for key, value in records.items() if registry_enabled(value.get("enabled")))
        assert approved_ids
        approved_activity = active_counts(con, approved_ids)
        bus_history = []
        if inspection_only:
            for index, row in enumerate(con.execute("""
                SELECT r.terminal_id, COUNT(l.raw_frame_id), MIN(l.first_received_at),
                       MAX(l.first_received_at),
                       SUM(CASE WHEN julianday(l.first_received_at) >= julianday('now', '-1 day') THEN 1 ELSE 0 END)
                FROM (SELECT DISTINCT terminal_id FROM raw_frames WHERE terminal_id IS NOT NULL) r
                LEFT JOIN locations l ON l.terminal_id = r.terminal_id
                GROUP BY r.terminal_id ORDER BY r.terminal_id
            """), 1):
                bus_history.append({"bus": index, "location_reports": row[1],
                                    "first_received": row[2], "last_received": row[3],
                                    "reports_last_24_hours": row[4]})
    save(work / "active-terminals.json", active_ids)
    save(work / "approved-terminals.json", approved_ids)
    result = {
        "previous_release": str(previous), "deployed_commit": revision,
        "manifest_sha256": manifest_sha, "manifest_source_commit": manifest_source,
        "live_asset_sha256": {name: digest(previous / name) for name in ASSETS},
        "backend_sha256_lf": {
            path.relative_to(previous).as_posix(): hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            for path in (previous / "jtt808_server").rglob("*.py")
        },
        "inherited_vendor_sha256": {
            "jtt808_server/dashboard_assets/" + name:
                digest(previous / "jtt808_server" / "dashboard_assets" / name)
            for name in ("leaflet.js", "leaflet.css")
        },
        "services": {name: service(name) for name in ("obu-jtt808", "caddy")},
        "listeners": listeners(), "readyz": readiness, "database": summary,
        "currently_active_approved_ingest": current_activity,
        "approved_fleet_ingest": approved_activity,
        "preflight_ingest_state": ("active" if active_ids else "no_active_known_terminals"
                                   if source_identity or vidya or apc else "quiet_no_recent_traffic"),
        "offline_window_explicitly_authorized": allow_quiet_fleet and not inspection_only,
        "inspection_only": inspection_only,
        "bus_history_summary": bus_history,
        "registry_records": len(records),
        "registry_enabled_records": sum(registry_enabled(rec.get("enabled")) for rec in records.values()),
        "api": api_summary() if api_request_timeout is None else api_summary(request_timeout=api_request_timeout),
        "free_bytes": shutil.disk_usage(BASE).free,
    }
    previous_tree = tree(previous)
    assert all(asset in previous_tree for asset in ASSETS)
    required_bytes = (4 * sqlite_bytes
                      + 3 * sum(path.stat().st_size for path in protected_files())
                      + sum((previous / name).stat().st_size for name in previous_tree)
                      + 256 * 1024 * 1024)
    assert result["free_bytes"] > required_bytes, "Insufficient headroom for backup, restore verification and staging"
    result["minimum_free_bytes"] = required_bytes
    result["previous_file_count"] = len(previous_tree)
    save(work / "preflight.json", result)
    save(work / "protected-before.json", protected_snapshot())
    save(work / "previous-tree.json", previous_tree)
    emit("preflight", **result)
    return result


def crypt(source, target, key, decrypt=False):
    args = ["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "200000",
            "-md", "sha256", "-pass", f"file:{key}", "-in", str(source), "-out", str(target)]
    if decrypt: args.insert(2, "-d")
    run(*args)
    target.chmod(0o600)


def verify_prefix(live, old):
    live.execute("ATTACH DATABASE ? AS old", (f"file:{old}?mode=ro",))
    try:
        for table in ("raw_frames", "messages", "locations", "schema_migrations"):
            missing = live.execute(
                f'SELECT COUNT(*) FROM (SELECT * FROM old."{table}" EXCEPT SELECT * FROM main."{table}")'
            ).fetchone()[0]
            assert missing == 0, f"Previously retained rows changed in {table}"
        return True
    finally:
        live.execute("DETACH DATABASE old")


def snapshot_backup(source, target):
    source.execute("BEGIN")
    try:
        # Pin the WAL snapshot so incoming arrivals cannot restart every copy step.
        source.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
        source.backup(target, pages=256, sleep=0.02)
    finally:
        source.rollback()


def backup(work, before):
    key = work / "backup.key"
    key.write_text(secrets.token_hex(48), encoding="ascii")
    key.chmod(0o600)
    assert work.stat().st_uid == 0 and stat.S_IMODE(work.stat().st_mode) == 0o700
    assert key.stat().st_uid == 0 and stat.S_IMODE(key.stat().st_mode) == 0o600
    plain = work / "application.sqlite3"
    decrypted = work / "verified.sqlite3"
    encrypted = work / "application.sqlite3.enc"
    config_plain = work / "protected.tar"
    config_verified = work / "verified.tar"
    config_encrypted = work / "protected.tar.enc"
    try:
        with connection() as source, closing(sqlite3.connect(plain)) as target:
            snapshot_backup(source, target)
        plain.chmod(0o600)
        with connection(plain) as con:
            assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            snapshot = db_summary(con)
            active_snapshot = active_counts(con, json.loads((work / "active-terminals.json").read_text()))
            approved_snapshot = active_counts(con, json.loads((work / "approved-terminals.json").read_text()))
        crypt(plain, encrypted, key)
        crypt(encrypted, decrypted, key, decrypt=True)
        assert digest(plain) == digest(decrypted)
        with connection(decrypted) as con:
            assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert db_summary(con) == snapshot
        with connection() as live:
            verify_prefix(live, decrypted)
        protected = json.loads((work / "protected-before.json").read_text())
        assert protected_snapshot() == protected
        with tarfile.open(config_plain, "w") as archive:
            for path in protected_files():
                archive.add(path, arcname=str(path).lstrip("/"), recursive=False)
        config_plain.chmod(0o600)
        crypt(config_plain, config_encrypted, key)
        crypt(config_encrypted, config_verified, key, decrypt=True)
        assert digest(config_plain) == digest(config_verified)
        with tarfile.open(config_verified, "r") as archive:
            assert {"/" + member.name for member in archive.getmembers()} == set(protected)
            for member in archive.getmembers():
                assert member.isfile()
                assert hashlib.sha256(archive.extractfile(member).read()).hexdigest() == protected["/" + member.name]["sha256"]
                expected = protected["/" + member.name]
                assert (member.mode, member.uid, member.gid) == (expected["mode"], expected["uid"], expected["gid"])
            reg = archive.extractfile("etc/obu-jtt808/devices.json").read()
            assert len(json.loads(reg)["devices"]) == before["registry_records"]
        assert protected_snapshot() == protected
        result = {"created_utc": utc(), "database": snapshot, "sqlite_integrity": "ok",
                  "currently_active_approved_ingest": active_snapshot,
                  "approved_fleet_ingest": approved_snapshot,
                  "decrypt_byte_match": True, "config_decrypt_byte_match": True,
                  "registry_archive_inspected": True, "protected_file_count": len(protected),
                  "root_only_key_and_directory_verified": True,
                  "ciphertext_sha256": {"database": digest(encrypted), "protected": digest(config_encrypted)}}
        save(work / "backup-verification.json", result)
        emit("backup_verified", directory=str(work), **result)
        return result
    finally:
        for path in (plain, decrypted, config_plain, config_verified):
            path.unlink(missing_ok=True)


def stage(commit, archive_path, spec_path, allow_quiet_fleet=False, *, can_profile=False, historical_data=False,
          source_identity=False, vidya=False, apc=False, binary_decoder=False, accept_binary=False,
          source_ip_independent=False):
    assert re.fullmatch(r"[0-9a-f]{40}", commit)
    spec = admitted_spec(json.loads(Path(spec_path).read_text()), can_profile=can_profile,
                         source_identity=source_identity, vidya=vidya, apc=apc, binary_decoder=binary_decoder,
                         accept_binary=accept_binary, source_ip_independent=source_ip_independent)
    assert not (source_identity or vidya or apc) or not historical_data, "Identity retention is not the numeric quiet-fleet exception"
    if historical_data:
        assert can_profile and can_profile_module().numeric_profile(spec), (
            "Historical verification is restricted to the read-only numerical profile")
    assert not (can_profile and allow_quiet_fleet) or accept_binary, "CAN deployment needs active physical traffic"
    assert spec["commit"] == commit
    assert Path(archive_path).stat().st_size == spec["archive_bytes"]
    assert digest(archive_path) == spec["archive_sha256"]
    work = BASE / ("live-dashboard-" + commit[:12] + "-" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()))
    work.mkdir(mode=0o700)
    os.chdir(work)
    before = preflight(work, allow_quiet_fleet, spec=spec, can_profile=can_profile,
                       historical_data=historical_data, source_identity=source_identity, vidya=vidya, apc=apc,
                       binary_decoder=binary_decoder, accept_binary=accept_binary,
                       source_ip_independent=source_ip_independent)
    if can_profile:
        can_profile_module().before_stage(work, before, spec, historical_data=historical_data)
    previous = Path(before["previous_release"])
    assert spec["baseline_commit"] == before["manifest_source_commit"]
    backend = spec["baseline_backend_sha256_lf"]
    assert backend and "jtt808_server/dashboard.py" in backend
    deployed_backend = {path.relative_to(previous).as_posix()
                        for path in (previous / "jtt808_server").rglob("*.py")}
    assert deployed_backend == set(backend), "Deployed backend Python path set differs from the pinned baseline"
    for relative, expected in backend.items():
        assert relative.startswith("jtt808_server/") and ".." not in Path(relative).parts
        actual = hashlib.sha256((previous / relative).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        assert actual == expected, "Deployed backend differs from the pinned baseline: " + relative
    emit("backend_compatibility_verified", files=len(backend), comparison="LF-normalized SHA-256")
    new = APP / "releases" / ("live-" + commit + "-" + work.name.rsplit("-", 1)[1])
    assert not new.exists(), "Release already exists; do not overwrite"
    backup_result = backup(work, before)
    with connection() as con:
        now = db_summary(con)
    assert now["accepted"] >= before["database"]["accepted"]
    assert before["database"]["last_accepted_utc"] is not None
    last = calendar.timegm(time.strptime(before["database"]["last_accepted_utc"][:19], "%Y-%m-%dT%H:%M:%S"))
    assert historical_data or source_identity or vidya or apc or abs(time.time() - last) < 180 or (
        allow_quiet_fleet and before["preflight_ingest_state"] == "quiet_no_recent_traffic"
    ), "No recent accepted ingestion; pause activation"
    assert protected_snapshot() == json.loads((work / "protected-before.json").read_text())
    shutil.copytree(previous, new, copy_function=shutil.copy2)
    try:
        with tarfile.open(archive_path, "r:gz") as archive:
            files = [member for member in archive.getmembers() if member.isfile()]
            assert sorted(member.name for member in files) == spec["runtime_changed_files"]
            assert all(member.isfile() or member.isdir() for member in archive.getmembers())
            for member in files:
                assert member.size == spec["files"][member.name]["bytes"]
                data = archive.extractfile(member).read()
                assert hashlib.sha256(data).hexdigest() == spec["files"][member.name]["sha256"]
                assert b"\r" not in data, "Overlay bytes must be committed LF"
                target = new / member.name
                target.write_bytes(data)
                target.chmod(0o644)
        for name in spec["runtime_changed_files"]:
            if name.endswith(".py"):
                compile((new / name).read_bytes(), name, "exec")
        if can_profile:
            can_profile_module().candidate(new, previous, spec)
        new_tree = tree(new)
        old_tree = json.loads((work / "previous-tree.json").read_text())
        changed = sorted(name for name in new_tree if new_tree[name] != old_tree.get(name))
        assert changed == spec["runtime_changed_files"], "Only the approved subset may change"
        additions = can_profile_module().additions(spec) if can_profile else set()
        assert set(new_tree) == set(old_tree) | additions, "Unexpected release file additions"
        assert all(new_tree[name] == value for name, value in old_tree.items() if name not in changed)
        prior_manifest = old_tree.get(MANIFEST)
        manifest = {"release_type": "dashboard_bounded_overlay", "source_commit": commit,
                    "runtime_changed_files": changed,
                    "base_release": str(previous), "preserved_deployed_commit": before["deployed_commit"],
                    "created_utc": utc(), "archive_sha256": spec["archive_sha256"],
                    "files": spec["files"],
                    "unchanged_base_file_count": sum(name not in changed and name != MANIFEST for name in old_tree),
                    "prior_manifest_sha256": prior_manifest}
        if can_profile:
            manifest.update(release_type=can_profile_module().release_type(spec), derivations=spec["derivations"],
                            preserved_location_javascript_sha256=old_tree[can_profile_module().OLD_JS])
        save(new / MANIFEST, manifest)
        (new / MANIFEST).chmod(0o644)
        save(work / "staged-tree.json", tree(new))
        rollback = work / "rollback.sh"
        rollback_unit = "obu-dashboard-rollback-" + commit[:12] + "-" + work.name.rsplit("-", 1)[1]
        rollback.write_text(
            "#!/usr/bin/env bash\nset -euo pipefail\n"
            "test \"$(id -u)\" = 0\n"
            f"exec 9>'{work}/lifecycle.lock'\n"
            "flock -x 9\n"
            f"if test -f '{work}/finalized' && "
            f"[ \"$(<'{work}/finalized')\" = '{commit}' ]; then exit 0; fi\n"
            f"test -d '{previous}'\n"
            f"current=\"$(readlink -f '{CURRENT}')\"\n"
            f"if [ \"$current\" != '{previous}' ]; then\n"
            f"test \"$current\" = '{new}'\n"
            f"if test -L '{APP}/rollback-link-{commit[:12]}'; then\n"
            f"test \"$(readlink -f '{APP}/rollback-link-{commit[:12]}')\" = '{previous}'\n"
            "else\n"
            f"ln -s '{previous}' '{APP}/rollback-link-{commit[:12]}'\n"
            "fi\n"
            f"mv -Tf '{APP}/rollback-link-{commit[:12]}' '{CURRENT}'\n"
            "fi\n"
            f"systemctl stop '{rollback_unit}.timer'\n"
            "systemctl restart obu-jtt808\n"
            "for n in $(seq 1 30); do\n"
            " if systemctl is-active --quiet obu-jtt808 && "
            "curl --fail --silent --connect-timeout 1 --max-time 2 http://127.0.0.1:9108/readyz >/dev/null; then exit 0; fi\n"
            " sleep 1\ndone\nexit 1\n", encoding="utf-8")
        rollback.chmod(0o700)
        assert rollback.stat().st_uid == 0 and stat.S_IMODE(rollback.stat().st_mode) == 0o700
        run("bash", "-n", str(rollback))
        state = {"commit": commit, "new_release": str(new), "previous_release": str(previous),
                 "work": str(work), "before": before, "backup": backup_result,
                 "manifest": manifest, "rollback_unit": rollback_unit, "state": "staged"}
        if can_profile:
            state["can_spec"] = spec
            state["historical_data"] = historical_data
        save(work / "state.json", state)
        assert CURRENT.resolve() == previous
        emit("staged_not_activated", work=str(work), new_release=str(new), files=changed,
             rollback_syntax_verified=True, rollback_mode="0700", manifest_sha256=digest(new / MANIFEST))
        return state
    except Exception:
        emit("stage_failed_current_unchanged", work=str(work), current=str(CURRENT.resolve()))
        raise


def staged_state(work):
    state = json.loads((work / "state.json").read_text())
    assert state["state"] == "staged"
    previous, new = Path(state["previous_release"]), Path(state["new_release"])
    assert CURRENT.resolve() == previous
    assert tree(previous) == json.loads((work / "previous-tree.json").read_text())
    assert protected_snapshot() == json.loads((work / "protected-before.json").read_text())
    assert tree(new) == json.loads((work / "staged-tree.json").read_text())
    backup_time = time.strptime(state["backup"]["created_utc"], "%Y-%m-%dT%H:%M:%SZ")
    assert time.time() - calendar.timegm(backup_time) < 900, "Backup no longer fresh"
    expected = state["manifest"]["files"]
    assert all(digest(new / name) == value["sha256"] for name, value in expected.items())
    assert json.loads((new / MANIFEST).read_text()) == state["manifest"]
    return state


def staged_status(work):
    state = staged_state(work)
    assert "can_spec" in state and can_profile_module().identity_checks(state["can_spec"])
    spec = admitted_spec(state["can_spec"], **can_profile_module().admission_flags(state["can_spec"]))
    assert state["commit"] == spec["commit"]
    assert state["previous_release"] == spec["expected_previous_release"]
    assert state["manifest"]["files"] == spec["files"]
    assert state["manifest"]["release_type"] == can_profile_module().release_type(spec)
    assert service("obu-jtt808")["MainPID"] == state["before"]["services"]["obu-jtt808"]["MainPID"], (
        "Application restarted since staging")
    units = json.loads(run("systemctl", "list-units", "--all", "--type=service,timer",
                           "--no-pager", "--output=json", "obu-source-rotation-*"))
    assert all(unit["active"] == "inactive" for unit in units), "Source rotation is not fully retired"
    emit("staged_ready", work=str(work), commit=state["commit"], can_spec=spec,
         before=state["before"], new_release=state["new_release"],
         manifest_sha256=digest(Path(state["new_release"]) / MANIFEST))


def activate(work):
    os.chdir(work)
    state = staged_state(work)
    previous, new = Path(state["previous_release"]), Path(state["new_release"])
    link = APP / ("activate-link-" + state["commit"][:12])
    assert not link.exists() and not link.is_symlink()
    switched = False
    try:
        seconds = can_profile_module().verification_seconds(state["can_spec"]) if "can_spec" in state else 480
        state["rollback_deadline_epoch"] = time.time() + seconds
        run("systemd-run", "--unit=" + state["rollback_unit"], f"--on-active={seconds}s",
            "--timer-property=AccuracySec=1s", "/bin/bash", str(work / "rollback.sh"))
        assert run("systemctl", "is-active", state["rollback_unit"] + ".timer").strip() == b"active"
        with lifecycle_lock(work):
            assert CURRENT.resolve() == previous
            os.symlink(new, link)
            os.replace(link, CURRENT)
            switched = True
        run("systemctl", "restart", "obu-jtt808")
        for attempt in range(30):
            try:
                json.loads(http_bytes("/readyz", 9108))
                break
            except Exception:
                if attempt == 29: raise
                time.sleep(1)
        if "can_spec" in state and can_profile_module().identity_checks(state["can_spec"]):
            verification = verify(work, activation_only=True)
        else:
            verification = verify(work)
        state["state"] = "activated"
        state["activated_utc"] = utc()
        state["verification"] = verification
        state["post_restart_baseline"] = {
            name: verification[name] for name in (
                "database", "currently_active_approved_ingest", "approved_fleet_ingest")
        }
        save(work / "state.json", state)
        emit("activated", work=str(work), rollback_deadline_epoch=state["rollback_deadline_epoch"], **verification)
    except Exception:
        if switched:
            run("bash", str(work / "rollback.sh"))
            emit("rolled_back", previous_release=str(previous))
        else:
            run("systemctl", "stop", state["rollback_unit"] + ".timer")
        raise


def finalize(work):
    result = verify(work)
    assert not (result.get("observation_only") or result.get("activation_only")), (
        "Full preservation/API verification is required to finalize")
    state = json.loads((work / "state.json").read_text())
    if "can_spec" in state:
        if can_profile_module().identity_checks(state["can_spec"]):
            can_profile_module().identity_module().require_evidence(result["can"]["source_identity"])
        if state["can_spec"]["release_profile"] in {can_profile_module().VIDYA_PROFILE, *can_profile_module().APC_PROFILES}:
            assert "vidya" in result["can"], "Finalization requires the full DBC audit"
        if state["can_spec"]["release_profile"] in can_profile_module().APC_PROFILES:
            assert "apc" in result["can"], "Finalization requires the read-only APC audit"
        if state["can_spec"]["release_profile"] == can_profile_module().APC_ACCEPT_PROFILE:
            assert result["can"].get("apc_acceptance", {}).get("isolated_socket_acceptance_verified") is True, (
                "Finalization requires deployed APC socket acceptance evidence")
        if can_profile_module().source_ip_profile(state["can_spec"]):
            assert result["can"].get("source_ip_policy", {}).get("roaming_source_verified") is True, (
                "Finalization requires installed source-IP policy evidence")
        can_profile_module().require_ingest(result)
    assert state["state"] == "activated"
    marker = work / "finalized"
    pending = work / "finalized.pending"
    with pending.open("xb") as handle:
        handle.write((state["commit"] + "\n").encode("ascii"))
        handle.flush()
        os.fsync(handle.fileno())
    with lifecycle_lock(work):
        assert time.time() < state["rollback_deadline_epoch"] - 30, "Too near rollback deadline"
        assert CURRENT.resolve() == Path(state["new_release"])
        assert not marker.exists()
        os.replace(pending, marker)
        directory = os.open(work, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    run("systemctl", "stop", state["rollback_unit"] + ".timer")
    output = subprocess.run(
        ["systemctl", "is-active", state["rollback_unit"] + ".timer"],
        capture_output=True, timeout=15,
    )
    assert output.stdout.strip() == b"inactive"
    state["state"] = "finalized"
    state["finalized_utc"] = utc()
    save(work / "state.json", state)
    emit("finalized", rollback_timer_disarmed=True, **result)


def recovery_status(work):
    state = json.loads((work / "state.json").read_text())
    current = CURRENT.resolve()
    marker = work / "finalized"
    finalized = marker.is_file() and marker.read_text() == state["commit"] + "\n"
    if current == Path(state["new_release"]) and finalized:
        verify(work)
        outcome = "finalized"
    else:
        assert current == Path(state["previous_release"]), "Recovery is not confirmed"
        assert tree(current) == json.loads((work / "previous-tree.json").read_text())
        assert protected_snapshot() == json.loads((work / "protected-before.json").read_text())
        outcome = "rolled_back"
    assert json.loads(http_bytes("/readyz", 9108)) == {"database": "open", "listeners": ["plain"], "status": "ready"}
    emit("recovery_status", outcome=outcome, release=str(current), service=service("obu-jtt808"))


def observe_continuity(work, state, readiness, services, *, activation_only=False):
    with connection() as con:
        summary = db_summary(con)
        active = active_counts(con, json.loads((work / "active-terminals.json").read_text()))
        approved = active_counts(con, json.loads((work / "approved-terminals.json").read_text()))
    assert summary["schema_sha256"] == state["backup"]["database"]["schema_sha256"]
    assert all(summary["counts"][name] >= count
               for name, count in state["backup"]["database"]["counts"].items())
    if not activation_only:
        assert services["obu-jtt808"]["MainPID"] == state["verification"]["services"]["obu-jtt808"]["MainPID"], (
            "Application restarted during the observation window")
    result = {"release": state["new_release"], "asset_commit": state["commit"],
              "runtime_and_protected_files_checked": True, "full_preservation_check": False,
              "schema_unchanged": True, "readyz": readiness, "services": services,
              "listeners": listeners(), "database": summary,
              "currently_active_approved_ingest": active, "approved_fleet_ingest": approved,
              "can": can_profile_module().identity_module().summary(work, state, observation_only=True)}
    result["activation_only" if activation_only else "observation_only"] = True
    prefix = "activation-baseline-" if activation_only else "observation-"
    save(work / (prefix + time.strftime("%H%M%S", time.gmtime()) + ".json"), result)
    return result


def verify(work, *, observation_only=False, activation_only=False):
    started = time.monotonic()
    state = json.loads((work / "state.json").read_text())
    can_profile = "can_spec" in state
    if can_profile:
        admitted_spec(state["can_spec"], **can_profile_module().admission_flags(state["can_spec"]))
        assert state["can_spec"]["commit"] == state["commit"]
        assert state["manifest"]["files"] == state["can_spec"]["files"]
        assert state["manifest"]["release_type"] == can_profile_module().release_type(state["can_spec"])
    else:
        assert state["manifest"].get("release_type") not in {
            "can_ingest_v1_overlay", "can_signals_v1_overlay", "can_plots_v1_overlay", "source_identity_v1_overlay",
            "vidya_dbc_v1_overlay", "apc_snapshots_v1_overlay", "apc_snapshots_decoder_v1_overlay",
            "apc_acceptance_v1_overlay", "source_ip_independent_v1_overlay"}
    identity = can_profile and can_profile_module().identity_checks(state["can_spec"])
    assert not (activation_only and observation_only), "Verification phases are mutually exclusive"
    if activation_only:
        assert identity and state["state"] == "staged", "Activation baseline requires a staged source-identity release"
    if observation_only:
        assert identity and state["state"] == "activated", "Observations require an activated source-identity release"

    def phase(name):
        if identity:
            emit("verification_phase", phase=name, observation_only=observation_only,
                 activation_only=activation_only,
                 elapsed_seconds=round(time.monotonic() - started, 3))

    phase("runtime_integrity")
    previous, new = Path(state["previous_release"]), Path(state["new_release"])
    assert CURRENT.resolve() == new
    assert (work / "backup.key").stat().st_uid == 0
    assert stat.S_IMODE((work / "backup.key").stat().st_mode) == 0o600
    assert (work / "rollback.sh").stat().st_uid == 0
    assert stat.S_IMODE((work / "rollback.sh").stat().st_mode) == 0o700
    protected_same = protected_snapshot() == json.loads((work / "protected-before.json").read_text())
    assert protected_same
    assert tree(previous) == json.loads((work / "previous-tree.json").read_text())
    new_tree = tree(new)
    assert new_tree == json.loads((work / "staged-tree.json").read_text())
    old_tree = json.loads((work / "previous-tree.json").read_text())
    assert all(new_tree[name] == value for name, value in old_tree.items()
               if name not in state["manifest"]["files"] and name != MANIFEST)
    additions = can_profile_module().additions(state["can_spec"]) if can_profile else set()
    assert set(new_tree) == set(old_tree) | {MANIFEST} | additions
    hashes = {}
    deployed_hashes = {}
    for name, info in state["manifest"]["files"].items():
        deployed_hashes[name] = digest(new / name)
        assert deployed_hashes[name] == info["sha256"]
        if name.startswith("jtt808_server/dashboard_assets/"):
            path = ("/" if name.endswith("index.html") else "/can" if name.endswith("/can.html")
                    else "/apc" if name.endswith("/apc.html")
                    else "/assets/" + Path(name).name)
            sha = hashlib.sha256(http_bytes(path)).hexdigest()
            assert sha == info["sha256"]
            hashes[name] = sha
    assert json.loads((new / MANIFEST).read_text()) == state["manifest"]
    readiness = json.loads(http_bytes("/readyz", 9108))
    assert readiness == {"database": "open", "listeners": ["plain"], "status": "ready"}
    if observation_only or activation_only:
        phase("continuity_observation")
        services = {name: service(name) for name in ("obu-jtt808", "caddy")}
        assert services["caddy"]["MainPID"] == state["before"]["services"]["caddy"]["MainPID"]
        result = observe_continuity(work, state, readiness, services, activation_only=activation_only)
        phase("complete")
        return result
    phase("dashboard_api")
    api = api_summary(require_playback=True)
    services = {name: service(name) for name in ("obu-jtt808", "caddy")}
    assert services["caddy"]["MainPID"] == state["before"]["services"]["caddy"]["MainPID"]
    if identity and state["state"] == "activated":
        assert services["obu-jtt808"]["MainPID"] == state["verification"]["services"]["obu-jtt808"]["MainPID"], (
            "Application restarted during the observation window")
    phase("database_preservation")
    restored = work / "verify-history.sqlite3"
    try:
        crypt(work / "application.sqlite3.enc", restored, work / "backup.key", decrypt=True)
        with connection() as live:
            old_rows_unchanged = verify_prefix(live, restored)
            summary = db_summary(live)
            active_snapshot = active_counts(live, json.loads((work / "active-terminals.json").read_text()))
            approved_snapshot = active_counts(live, json.loads((work / "approved-terminals.json").read_text()))
        assert summary["schema_sha256"] == state["backup"]["database"]["schema_sha256"]
        assert all(summary["counts"][name] >= count
                   for name, count in state["backup"]["database"]["counts"].items())
    finally:
        restored.unlink(missing_ok=True)
    result = {"release": str(new), "asset_commit": state["commit"],
              "deployed_commit_preserved": deployed_marker(),
              "served_asset_sha256": hashes, "manifest_sha256": digest(new / MANIFEST),
              "deployed_file_sha256": deployed_hashes,
              "non_overlay_runtime_unchanged": True, "previous_release_unchanged": True,
              "protected_files_unchanged": protected_same, "old_database_rows_unchanged": old_rows_unchanged,
              "schema_unchanged": True, "readyz": readiness, "api": api,
              "services": services, "listeners": listeners(), "database": summary,
              "currently_active_approved_ingest": active_snapshot,
              "approved_fleet_ingest": approved_snapshot,
              "preflight_ingest_state": state["before"]["preflight_ingest_state"]}
    if can_profile:
        phase("profile_api")
        result["can"] = can_profile_module().summary(work, state)
        assert digest(new / can_profile_module().OLD_JS) == state["manifest"]["preserved_location_javascript_sha256"]
    initial = state["backup"]["database"]
    result["growth_since_backup"] = {
        "raw_frames": summary["counts"]["raw_frames"] - initial["counts"]["raw_frames"],
        "accepted": summary["accepted"] - initial["accepted"],
        "pilot_raw": summary["pilot_raw"] - initial["pilot_raw"],
        "pilot_accepted": summary["pilot_accepted"] - initial["pilot_accepted"],
        "currently_active_raw": active_snapshot["raw_frames"] - state["backup"]["currently_active_approved_ingest"]["raw_frames"],
        "currently_active_accepted": active_snapshot["accepted"] - state["backup"]["currently_active_approved_ingest"]["accepted"],
        "approved_fleet_raw": approved_snapshot["raw_frames"] - state["backup"]["approved_fleet_ingest"]["raw_frames"],
        "approved_fleet_accepted": approved_snapshot["accepted"] - state["backup"]["approved_fleet_ingest"]["accepted"],
    }
    if "post_restart_baseline" in state:
        post = state["post_restart_baseline"]
        result["growth_since_restart"] = {
            "raw_frames": summary["counts"]["raw_frames"] - post["database"]["counts"]["raw_frames"],
            "accepted": summary["accepted"] - post["database"]["accepted"],
            "approved_fleet_raw": approved_snapshot["raw_frames"] - post["approved_fleet_ingest"]["raw_frames"],
            "approved_fleet_accepted": approved_snapshot["accepted"] - post["approved_fleet_ingest"]["accepted"],
            "currently_active_raw": active_snapshot["raw_frames"] - post["currently_active_approved_ingest"]["raw_frames"],
            "currently_active_accepted": active_snapshot["accepted"] - post["currently_active_approved_ingest"]["accepted"],
        }
    if identity:
        result["verification_seconds"] = round(time.monotonic() - started, 3)
    phase("complete")
    save(work / ("verification-" + time.strftime("%H%M%S", time.gmtime()) + ".json"), result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["inspect", "stage", "staged-status", "activate", "verify", "finalize", "recovery-status"])
    parser.add_argument("--commit")
    parser.add_argument("--archive")
    parser.add_argument("--spec")
    parser.add_argument("--work")
    parser.add_argument("--allow-quiet-fleet", action="store_true")
    parser.add_argument("--can-profile", action="store_true", help="Explicit bounded initial CAN overlay")
    parser.add_argument("--source-identity-profile", action="store_true",
                        help="Exact storage/dashboard/CAN-JS overlay; revoked zero IDs use retained evidence")
    parser.add_argument("--vidya-profile", action="store_true", help="Exact read-only Vidya decoder/API/CAN-HTML/JS overlay")
    parser.add_argument("--apc-profile", action="store_true", help="Exact read-only APC module/API/assets overlay over Vidya")
    parser.add_argument("--binary-decoder", action="store_true",
                        help="Explicit seven-file APC variant including protocol.py; never accepts binary APC")
    parser.add_argument("--accept-binary", action="store_true",
                        help="Explicit eight-file APC acceptance variant including service.py")
    parser.add_argument("--source-ip-independent", action="store_true",
                        help="Explicit service-only roaming-source successor over APC acceptance")
    parser.add_argument("--historical-data", action="store_true",
                        help="Authorized debug numeric dashboard: verify retained data without live-traffic dependency")
    parser.add_argument("--authorize-change", action="store_true")
    parser.add_argument("--observation-only", action="store_true",
                        help="Source identity only: continuity observation, never finalization evidence")
    args = parser.parse_args()
    try:
        if not __debug__:
            raise RuntimeError("Optimized Python is forbidden")
        assert sum((args.can_profile, args.source_identity_profile, args.vidya_profile, args.apc_profile)) <= 1, "Select one explicit profile"
        assert not args.binary_decoder or args.apc_profile, "Binary decoder requires --apc-profile"
        assert not args.accept_binary or (args.apc_profile and args.binary_decoder), (
            "Acceptance requires --apc-profile --binary-decoder")
        assert not args.source_ip_independent or args.accept_binary, "Source-IP policy requires --accept-binary"
        assert not args.observation_only or args.action == "verify", "Observation mode is only valid for verify"
        assert os.name == "posix" and os.geteuid() == 0, "Remote helper is Linux root-only"
        if args.action in {"stage", "activate", "finalize"}:
            assert args.authorize_change, "Explicit remote change authorization required"
        os.umask(0o077)
        if args.work:
            assert re.fullmatch(r"/var/backups/obu-jtt808/live-dashboard-[0-9a-f]{12}-\d{8}T\d{6}Z", args.work)
            assert Path(args.work).resolve() == Path(args.work), "Work must not traverse symlinks"
        if args.action == "inspect":
            directory = BASE / ("inspection-" + secrets.token_hex(16))
            directory.mkdir(mode=0o700)
            preflight(directory, allow_quiet_fleet=True, inspection_only=True)
        elif args.action == "stage": stage(args.commit, args.archive, args.spec, args.allow_quiet_fleet,
                                          can_profile=args.can_profile or args.source_identity_profile or args.vidya_profile or args.apc_profile,
                                          historical_data=args.historical_data,
                                          source_identity=args.source_identity_profile, vidya=args.vidya_profile,
                                          apc=args.apc_profile, binary_decoder=args.binary_decoder,
                                          accept_binary=args.accept_binary,
                                          source_ip_independent=args.source_ip_independent)
        elif args.action == "activate": activate(Path(args.work))
        elif args.action == "staged-status": staged_status(Path(args.work))
        elif args.action == "finalize": finalize(Path(args.work))
        elif args.action == "recovery-status": recovery_status(Path(args.work))
        else: emit("verification", **verify(Path(args.work), observation_only=args.observation_only))
    except Exception as error:
        emit("failure", category=type(error).__name__,
             callsites=[{"function": frame.name, "line": frame.lineno}
                        for frame in traceback.extract_tb(error.__traceback__)],
             message=str(error) if isinstance(error, AssertionError) else "Operational action failed; no private data emitted")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
