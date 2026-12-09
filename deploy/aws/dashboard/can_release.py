"""Explicit initial CAN release profile; dashboard-only admission stays separate."""
import difflib
import gzip
import hashlib
import io
import json
import math
from pathlib import Path
import re
import tarfile
from urllib.parse import urlencode

PROFILE = "can-ingest-v1"
PREFIX = "jtt808_server/dashboard_assets/"
NEW_FILES = {PREFIX + name for name in ("can.html", "can.js", "can.css")}
NAV_FILES = {PREFIX + name for name in ("index.html", "dashboard.css")}
FILES = sorted(NEW_FILES | NAV_FILES | {
    "jtt808_server/protocol.py", "jtt808_server/service.py", "jtt808_server/dashboard.py",
})
OLD_JS = PREFIX + "dashboard.js"
SIGNALS_PROFILE = "can-signals-v1"
SIGNAL_ADDITIONS = {"jtt808_server/can_signals.py"}
SIGNAL_FILES = sorted(SIGNAL_ADDITIONS | NEW_FILES | {"jtt808_server/dashboard.py"})
PLOTS_PROFILE = "can-plots-v1"
PLOT_FILES = sorted(NEW_FILES | {"jtt808_server/dashboard.py"})
IDENTITY_PROFILE = "source-identity-v1"
IDENTITY_FILES = sorted({"jtt808_server/storage.py", "jtt808_server/dashboard.py", PREFIX + "can.js"})
VIDYA_PROFILE = "vidya-dbc-v1"
VIDYA_FILES = sorted({"jtt808_server/can_signals.py", "jtt808_server/dashboard.py",
                      PREFIX + "can.html", PREFIX + "can.js"})
VIDYA_NOTICE_FILES = [PREFIX + "can.html"]
APC_PROFILE = "apc-snapshots-v1"
APC_ASSETS = {PREFIX + name for name in ("apc.html", "apc.js", "apc.css")}
APC_ADDITIONS = APC_ASSETS | {"jtt808_server/apc.py"}
APC_FILES = sorted(APC_ADDITIONS | {"jtt808_server/dashboard.py", PREFIX + "can.html"})
APC_DECODER_PROFILE = "apc-snapshots-decoder-v1"
APC_DECODER_FILES = sorted({*APC_FILES, "jtt808_server/protocol.py"})
APC_ACCEPT_PROFILE = "apc-acceptance-v1"
APC_ACCEPT_FILES = sorted({*APC_DECODER_FILES, "jtt808_server/service.py"})
SOURCE_IP_FILES = ["jtt808_server/service.py"]
APC_PROFILES = {APC_PROFILE, APC_DECODER_PROFILE, APC_ACCEPT_PROFILE}
MAX_SPEC_CHAIN = 16


def source_ip_profile(spec):
    return (spec["release_profile"] == APC_ACCEPT_PROFILE
            and spec["runtime_changed_files"] == SOURCE_IP_FILES)


def verification_seconds(spec):
    return 960 if source_ip_profile(spec) else 480


def numeric_profile(spec):
    return spec["release_profile"] in {SIGNALS_PROFILE, PLOTS_PROFILE}


def admitted_files(spec):
    assert spec["release_profile"] in {PROFILE, SIGNALS_PROFILE, PLOTS_PROFILE, IDENTITY_PROFILE, VIDYA_PROFILE, *APC_PROFILES}
    if source_ip_profile(spec):
        return SOURCE_IP_FILES
    if spec["release_profile"] == VIDYA_PROFILE and spec["runtime_changed_files"] == VIDYA_NOTICE_FILES:
        return VIDYA_NOTICE_FILES
    return {PROFILE: FILES, SIGNALS_PROFILE: SIGNAL_FILES, PLOTS_PROFILE: PLOT_FILES,
            IDENTITY_PROFILE: IDENTITY_FILES, VIDYA_PROFILE: VIDYA_FILES,
            APC_PROFILE: APC_FILES, APC_DECODER_PROFILE: APC_DECODER_FILES,
            APC_ACCEPT_PROFILE: APC_ACCEPT_FILES}[spec["release_profile"]]


def additions(spec):
    admitted_files(spec)
    if source_ip_profile(spec):
        return set()
    return {PROFILE: NEW_FILES, SIGNALS_PROFILE: SIGNAL_ADDITIONS, PLOTS_PROFILE: set(),
            IDENTITY_PROFILE: set(), VIDYA_PROFILE: set(), APC_PROFILE: APC_ADDITIONS,
            APC_DECODER_PROFILE: APC_ADDITIONS, APC_ACCEPT_PROFILE: APC_ADDITIONS}[spec["release_profile"]]


def release_type(spec):
    admitted_files(spec)
    if source_ip_profile(spec):
        return "source_ip_independent_v1_overlay"
    return {PROFILE: "can_ingest_v1_overlay", SIGNALS_PROFILE: "can_signals_v1_overlay",
            PLOTS_PROFILE: "can_plots_v1_overlay",
            IDENTITY_PROFILE: "source_identity_v1_overlay", VIDYA_PROFILE: "vidya_dbc_v1_overlay",
            APC_PROFILE: "apc_snapshots_v1_overlay",
            APC_DECODER_PROFILE: "apc_snapshots_decoder_v1_overlay",
            APC_ACCEPT_PROFILE: "apc_acceptance_v1_overlay"}[spec["release_profile"]]


def identity_checks(spec):
    return spec["release_profile"] in {IDENTITY_PROFILE, VIDYA_PROFILE, *APC_PROFILES}


def admission_flags(spec):
    flags = {"can_profile": True, "source_identity": spec["release_profile"] == IDENTITY_PROFILE,
             "vidya": spec["release_profile"] == VIDYA_PROFILE}
    if spec["release_profile"] in APC_PROFILES:
        flags["apc"] = True
    if spec["release_profile"] in {APC_DECODER_PROFILE, APC_ACCEPT_PROFILE}:
        flags["binary_decoder"] = True
    if spec["release_profile"] == APC_ACCEPT_PROFILE:
        flags["accept_binary"] = True
    if source_ip_profile(spec):
        flags["source_ip_independent"] = True
    return flags


def identity_module():
    try:
        from . import source_identity
    except ImportError:
        import source_identity
    return source_identity


def sha(data):
    return hashlib.sha256(data).hexdigest()


def nav_lines(path, data):
    lines = data.decode("utf-8").splitlines(keepends=True)
    selected = [line for line in lines if (
        line.startswith(".page-links") if path.endswith(".css")
        else line.startswith('  <nav class="page-links"')
    )]
    assert len(selected) == (2 if path.endswith(".css") else 1), "Unexpected CAN navigation shape"
    if path.endswith(".html"):
        assert 'href="/can"' in selected[0] and 'href="/"' in selected[0]
    return selected


def navigation_overlay(path, baseline, feature_base, source):
    assert path in NAV_FILES
    added = nav_lines(path, source)
    differences = list(difflib.ndiff(feature_base.decode().splitlines(keepends=True),
                                   source.decode().splitlines(keepends=True)))
    assert not any(line.startswith("- ") for line in differences), "Navigation must be purely additive"
    assert [line[2:] for line in differences if line.startswith("+ ")] == added, "Unrelated UI change"
    anchor = (b".masthead button.quiet:hover { color: var(--ink); }\n" if path.endswith(".css")
              else b'  <main id="workspace" tabindex="-1">\n')
    assert baseline.count(anchor) == 1
    insertion = "".join(added).encode()
    result = baseline.replace(anchor, anchor + insertion if path.endswith(".css") else insertion + anchor, 1)
    assert strip_navigation(path, result) == baseline
    return result


def strip_navigation(path, data):
    for line in nav_lines(path, data):
        assert data.count(line.encode()) == 1
        data = data.replace(line.encode(), b"", 1)
    return data


def validate_spec(spec):
    expected = admitted_files(spec)
    if "runtime_source" in spec:
        assert source_ip_profile(spec), "Separate runtime source is restricted to source-IP maintenance"
        assert re.fullmatch(r"[0-9a-f]{40}", spec["runtime_source"])
    assert re.fullmatch(r"[0-9a-f]{40}", spec["feature_base"])
    assert spec["runtime_changed_files"] == expected
    assert set(spec["derivations"]) == NAV_FILES
    for value in spec["derivations"].values():
        assert set(value) == {"operation", "baseline_sha256", "feature_base_sha256", "source_sha256"}
        assert value["operation"] == ("preserve-existing-can-navigation"
                                      if numeric_profile(spec) or identity_checks(spec)
                                      else "add-can-navigation-only")
        assert all(re.fullmatch(r"[0-9a-f]{64}", value[key])
                   for key in ("baseline_sha256", "feature_base_sha256", "source_sha256"))


def runtime():
    try:
        from . import remote_release
    except ImportError:
        import remote_release
    return remote_release


def before_stage(work, before, spec, *, historical_data=False):
    if identity_checks(spec):
        assert not historical_data
        if spec["release_profile"] in {VIDYA_PROFILE, *APC_PROFILES}:
            remote = runtime()
            if spec["runtime_changed_files"] == VIDYA_NOTICE_FILES or spec["release_profile"] in APC_PROFILES:
                manifest = json.loads((Path(before["previous_release"]) / remote.MANIFEST).read_text())
                expected_type = "apc_acceptance_v1_overlay" if source_ip_profile(spec) else "vidya_dbc_v1_overlay"
                assert manifest["release_type"] == expected_type, (
                    "Source-IP maintenance needs deployed APC acceptance" if source_ip_profile(spec)
                    else "HTML-only or APC maintenance needs an already deployed Vidya decoder")
            if spec["release_profile"] in APC_PROFILES:
                with remote.connection() as con:
                    assert con.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name='apc_imports'"
                    ).fetchone() is None, "Initial APC rollout must not adopt existing imported data"
            units = json.loads(remote.run("systemctl", "list-units", "--all", "--type=service,timer",
                                          "--no-pager", "--output=json", "obu-source-rotation-*", "*aftersales*"))
            evidence = [{key: unit[key] for key in ("unit", "load", "active", "sub")} for unit in units]
            assert all(unit["active"] == "inactive" for unit in evidence
                       if unit["unit"].startswith("obu-source-rotation-")), "Source rotation is not fully retired"
            remote.save(work / "vidya-service-baseline.json", evidence)
        return identity_module().before_stage(work, before, spec)
    remote = runtime()
    active = json.loads((work / "active-terminals.json").read_text())
    with remote.connection() as con:
        recent = {row[0] for row in con.execute(
            """SELECT DISTINCT terminal_id FROM raw_frames WHERE message_id=1797 AND valid=1
               AND julianday(received_at)>=julianday('now','-180 seconds')"""
        )}
    targets = sorted(recent.intersection(active))
    if historical_data:
        assert numeric_profile(spec)
        approved = json.loads((work / "approved-terminals.json").read_text())
        with remote.connection() as con:
            retained = {row[0] for row in con.execute(
                "SELECT DISTINCT terminal_id FROM raw_frames WHERE message_id=1797 AND valid=1")}
        assert retained.intersection(approved), "No retained approved CAN history to verify"
    else:
        assert targets, "No currently reporting approved CAN terminal; pause deployment"
    remote.save(work / "can-terminals.json", targets)
    previous = Path(before["previous_release"])
    for path, proof in spec["derivations"].items():
        assert sha((previous / path).read_bytes().replace(b"\r\n", b"\n")) == proof["baseline_sha256"]


def candidate(new, previous, spec):
    remote = runtime()
    for path, proof in spec["derivations"].items():
        prior = (previous / path).read_bytes().replace(b"\r\n", b"\n")
        assert sha(prior) == proof["baseline_sha256"]
        if numeric_profile(spec) or identity_checks(spec):
            assert (new / path).read_bytes() == (previous / path).read_bytes(), "Existing map navigation changed"
        else:
            assert strip_navigation(path, (new / path).read_bytes()) == prior
    assert remote.digest(new / OLD_JS) == remote.digest(previous / OLD_JS), "Location JavaScript changed"
    identities = dict(line.split("=", 1) for line in remote.run(
        "systemctl", "show", "obu-jtt808", "--property=User,Group").decode().splitlines())
    assert identities["User"] and identities["Group"], "Service identity must be explicit"
    remote.run(
        "systemd-run", "--quiet", "--wait", "--collect",
        "--unit=obu-can-check-" + spec["commit"][:12],
        "--uid=" + identities["User"], "--gid=" + identities["Group"],
        "--property=WorkingDirectory=" + str(new),
        "--property=EnvironmentFile=/etc/obu-jtt808/server.env",
        "--property=Environment=PYTHONDONTWRITEBYTECODE=1",
        "/usr/bin/python3", "-m", "jtt808_server", "--check-config",
    )


def summary(work, state):
    if identity_checks(state["can_spec"]):
        result = identity_module().summary(work, state)
        if state["can_spec"]["release_profile"] in {VIDYA_PROFILE, *APC_PROFILES}:
            result["vidya"] = vidya_summary()
        if state["can_spec"]["release_profile"] in APC_PROFILES:
            result["apc"] = apc_summary()
        if state["can_spec"]["release_profile"] == APC_ACCEPT_PROFILE:
            result["apc_acceptance"] = apc_acceptance_summary()
        if source_ip_profile(state["can_spec"]):
            result["source_ip_policy"] = source_ip_summary()
        return result
    remote = runtime()
    targets = json.loads((work / "can-terminals.json").read_text())
    fence = state.get("post_restart_baseline", {}).get("database", state["backup"]["database"])["raw_max"]
    reports = []
    with remote.connection() as con:
        for terminal in targets:
            can_count, locations = con.execute(
                """SELECT COALESCE(SUM(message_id=1797),0),COALESCE(SUM(message_id=512),0)
                   FROM raw_frames WHERE terminal_id=? AND id>? AND accepted=1""",
                (terminal, fence),
            ).fetchone()
            parsed = con.execute(
                """SELECT m.parsed_json FROM messages m JOIN raw_frames r ON r.id=m.raw_frame_id
                   WHERE r.terminal_id=? AND r.id>? AND r.message_id=1797 AND r.accepted=1
                   AND m.name='can_bus_upload' ORDER BY r.id DESC LIMIT 1""", (terminal, fence),
            ).fetchone()
            records = None
            if parsed:
                data = json.loads(parsed[0])
                records = data["item_count"]
                assert 1 <= records == len(data["items"]) <= 84
                assert all(len(item["data_hex"]) == 16 for item in data["items"])
            reports.append({"terminal_id": terminal, "new_accepted_uploads": can_count,
                            "new_accepted_locations": locations, "latest_persisted_record_count": records})
    numeric = numeric_profile(state["can_spec"])
    if numeric:
        for report in reports:
            query = urlencode({"terminal_id": report["terminal_id"], "hours": "0.25",
                               "outcome": "accepted", "limit": "20", "signals": "1"})
            response = json.loads(remote.http_bytes("/api/can?" + query))
            assert response.get("preview") is not True and len(response["uploads"]) <= 20
            assert all(row["terminal_id"] == report["terminal_id"] and row["accepted"]
                       for row in response["uploads"])
            report["signals"] = numeric_summary(response["uploads"], fence)
    api = json.loads(remote.http_bytes("/api/can?scope=all&limit=1"))
    assert api.get("preview") is not True and len(api["uploads"]) <= 1
    assert "CAN bus data" in remote.http_bytes("/can").decode()
    result = {"fence_raw_id": fence, "targets": reports, "api_http": 200, "page_http": 200,
            "retained_uploads": api["counts"]["received"],
            "retained_accepted_uploads": api["counts"]["accepted"],
            "retained_rejected_uploads": api["counts"]["rejected"],
            "can_payload_exported": False}
    if numeric:
        assert "Vehicle signals" in remote.http_bytes("/can").decode()
        result["numeric_interpretation_checked"] = True
    if state.get("historical_data"):
        assert numeric
        approved = json.loads((work / "approved-terminals.json").read_text())
        historical = []
        for terminal in approved:
            query = urlencode({"terminal_id": terminal, "scope": "all", "limit": "1", "signals": "1", "history": "1"})
            plots = state["can_spec"]["release_profile"] == PLOTS_PROFILE
            if plots:
                query += "&series=1"
            data = json.loads(remote.http_bytes("/api/can?" + query))
            assert data.get("preview") is not True
            history = data["history"]
            values = history["readings"]
            for value in values:
                assert value["upload"]["terminal_id"] == terminal
                assert value["reading"]["vehicle_mapping_verified"] is False
            historical.append({
                "terminal_id": terminal, "scanned_uploads": history["scanned_uploads"],
                "has_more": history["has_more"], "decode_errors": history["decode_errors"],
                "numeric_readings": sum(value["reading"]["status"] == "valid" for value in values),
                "latest_readings": [{**{key: value["reading"][key] for key in
                                        ("name", "spn", "value", "unit", "status", "source_address")},
                                     **value["upload"]} for value in values[:20]],
            })
            if plots:
                series = history["series"]
                historical[-1]["plot_series"] = len(series)
                historical[-1]["plot_samples"] = sum(len(group["points"]) for group in series)
                historical[-1]["plot_numeric_samples"] = sum(
                    point[4] == "valid" for group in series for point in group["points"])
                historical[-1]["plot_receipt_instants"] = len({
                    point[2] for group in series for point in group["points"]})
                assert all(group["terminal_id"] == terminal for group in series)
        result["historical_verification"] = historical
        result["physical_ingest_continuity_verified"] = False
        if state["can_spec"]["release_profile"] == PLOTS_PROFILE:
            result["plots_checked"] = True
            assert "Signals over time" in remote.http_bytes("/can").decode()
    if state["can_spec"]["release_profile"] == PLOTS_PROFILE:
        result["fleet_window_verification"] = fleet_window_summary()
    return result


def fleet_window_summary():
    """Check real query semantics on the VM; export no location or CAN payloads."""
    remote = runtime()
    common = [("fleet", "all"), ("activity", "1"), ("signals", "1"),
              ("history", "1"), ("series", "1"), ("limit", "1")]

    def request(route, query):
        response = json.loads(remote.http_bytes(route + "?" + urlencode(query)))
        assert response.get("preview") is not True
        assert response["activity"]["bucket_seconds"] == 600
        return response

    presets = []
    for minimum in (1, 2, 3):
        data = request("/api/can", common + [("active_min", str(minimum))])
        resolved = data["activity"]["resolved"]
        assert resolved["minimum_buses"] == minimum and type(resolved["matched"]) is bool
        assert data["filters"]["scope"] == ("window" if resolved["matched"] else "empty")
        assert data["filters"]["from"] == resolved["from"] and data["filters"]["to"] == resolved["to"]
        if not resolved["matched"]:
            assert data["counts"]["received"] == 0 and not data["uploads"]
            assert not data["history"]["readings"] and not data["history"]["series"]
        presets.append({key: resolved[key] for key in ("minimum_buses", "matched", "from", "to")})
    location = request("/api/dashboard", [("fleet", "all"), ("activity", "1"),
                                          ("active_min", "3"), ("limit", "1")])
    location_period = location["activity"]["resolved"]
    for key in ("minimum_buses", "matched", "from", "end_exclusive", "run_from",
                "clamped", "partial_last_bucket"):
        assert resolved.get(key) == location_period.get(key), "CAN/location active3 resolution differs"
    if not resolved.get("partial_last_bucket"):
        assert resolved["to"] == location_period["to"], "CAN/location active3 end differs"
    inventory = {row["terminal_id"] for row in data["observed_buses"]}
    for mode in ([("selection", "none"), ("active_min", "3")], [("scope", "empty")]):
        empty = request("/api/can", common + mode)
        assert empty["counts"]["received"] == empty["counts"]["accepted"] == empty["counts"]["rejected"] == 0
        assert not empty["uploads"] and not empty["history"]["readings"] and not empty["history"]["series"]
        assert not empty["history"]["has_more"] and not empty["pagination"]["has_more"]
        assert empty["filters"]["scope"] == "empty"
        assert {row["terminal_id"] for row in empty["observed_buses"]} == inventory
        if mode[0][0] == "selection":
            assert empty["filters"]["selection"] == "none"
            assert empty["activity"]["resolved"]["matched"] is False
            assert not empty["activity"]["receive"]["bins"]
    selected = sorted(inventory)[:2]
    assert selected, "No observed CAN fleet inventory"
    subset = request("/api/can", common + [("scope", "all")]
                     + [("terminal_id", terminal) for terminal in selected])
    assert subset["filters"]["terminal_ids"] == selected
    assert all(row["terminal_id"] in selected for row in subset["uploads"])
    assert all(row["upload"]["terminal_id"] in selected for row in subset["history"]["readings"])
    assert all(row["terminal_id"] in selected for row in subset["history"]["series"])
    assert {row["terminal_id"] for row in subset["observed_buses"]} == inventory
    return {"presets": presets, "active3_matches_location": True, "explicit_none_checked": True,
            "empty_scope_checked": True, "selected_terminals_checked": len(selected),
            "observed_terminals": len(inventory), "live_payload_exported": False}


def numeric_summary(uploads, fence):
    latest, statuses = {}, {"valid": 0, "not_available": 0, "error": 0, "reserved": 0}
    for upload in uploads:
        if upload["raw_frame_id"] <= fence:
            continue
        for reading in reversed(upload["readings"]):
            assert reading["vehicle_mapping_verified"] is False
            status = reading["status"]
            assert status in statuses
            value = reading["value"]
            assert (type(value) in (int, float) and math.isfinite(value)) if status == "valid" else value is None
            statuses[status] += 1
            key = (reading["channel"], reading["source_address"], reading["destination_address"],
                   reading["pgn"], reading["spn"])
            if key not in latest:
                latest[key] = {field: reading[field] for field in
                               ("name", "spn", "pgn", "channel", "source_address", "value", "unit", "status")}
                latest[key].update(raw_frame_id=upload["raw_frame_id"], received_at=upload["received_at"])
    return {"status_counts": statuses, "numeric_reading_count": statuses["valid"],
            "latest_readings": list(latest.values())[:20], "readings_truncated": len(latest) > 20}


def require_ingest(result):
    if "source_identity" in result["can"]:
        value = result["can"]["source_identity"]
        verifier = identity_module().require_observation if value.get("observation_only") else identity_module().require_evidence
        verifier(value)
        if "vidya" in result["can"]:
            assert result["can"]["vidya"]["numeric_readings"] > 0, "No retained DBC numeric measurement verified"
            assert result["can"]["vidya"]["independent_comparison"] is True
        if "apc" in result["can"]:
            assert result["can"]["apc"]["read_only_snapshot_verified"] is True
            assert result["can"]["apc"]["live_payload_exported"] is False
        return
    if "historical_verification" in result["can"]:
        assert result["can"]["numeric_interpretation_checked"] is True
        assert result["can"]["physical_ingest_continuity_verified"] is False
        history = result["can"]["historical_verification"]
        assert history and any(row["numeric_readings"] > 0 for row in history), (
            "Historical deployment requires actual numeric readings from retained data")
        if result["can"].get("plots_checked"):
            assert any(row["plot_numeric_samples"] > 1 and row["plot_receipt_instants"] > 1 for row in history), (
                "Plot deployment requires numeric samples at multiple recorded instants")
        return
    reports = result["can"]["targets"]
    assert reports and all(row["new_accepted_uploads"] > 0 and row["new_accepted_locations"] > 0
                           and type(row["latest_persisted_record_count"]) is int
                           and 1 <= row["latest_persisted_record_count"] <= 84 for row in reports), (
        "Every preflight-reporting CAN terminal must resume persisted CAN and locations")
    if "numeric_interpretation_checked" in result["can"]:
        assert result["can"]["numeric_interpretation_checked"] is True
        assert any(row["signals"]["numeric_reading_count"] > 0 for row in reports), (
            "No post-restart numeric CAN reading observed; do not claim parsed-value deployment")


def apc_summary():
    remote = runtime()
    with remote.connection() as con:
        available = con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='apc_imports'"
        ).fetchone() is not None
    data = json.loads(remote.http_bytes("/api/apc?limit=1"))
    assert data["available"] is available is False, "Initial APC rollout must not create storage"
    assert data["source"] == "local_import_only"
    assert data["count_semantics"] == "cumulative_operator_declared"
    assert data["reset_rule_verified"] is False and data["device_mapping_verified"] is False
    assert isinstance(data["rows"], list) and len(data["rows"]) <= 1
    assert data["rows"] == [] and data["has_more"] is False
    assert data["next_before_id"] is None
    with remote.connection() as con:
        assert con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='apc_imports'"
        ).fetchone() is None, "Read-only APC request created storage"
    return {"read_only_snapshot_verified": True, "storage_available": available,
            "live_payload_exported": False, "live_import_performed": False}


APC_ACCEPTANCE_CHECK = r"""
import asyncio, json, secrets, sqlite3, sys, tempfile
from contextlib import closing
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from jtt808_server.config import DeviceRecord, DeviceRegistry, ListenerConfig, ServerConfig
from jtt808_server.protocol import build_frame, parse_frame
from jtt808_server.service import JT808Service

async def read_frame(reader):
    assert await reader.readexactly(1) == b"\x7e"
    return b"\x7e" + await reader.readuntil(b"\x7e")

async def main():
    body = parse_frame(bytes.fromhex(
        "7E0B19002F000000000001000100000375000100000003030401B49D0C049A1DA8"
        "00D80000005A04D226120810000026120810003001001900080003367E")).body
    terminals = (("000000000001", None), ("00000000000000000001", 1))
    secret = secrets.token_bytes(32)
    with tempfile.TemporaryDirectory(prefix="obu-apc-check-") as directory:
        database = str(Path(directory) / "synthetic.sqlite3")
        service = JT808Service(ServerConfig(
            plain=ListenerConfig(True, "127.0.0.1", 0),
            metrics=ListenerConfig(False, "127.0.0.1", 0),
            database_path=database, require_authentication=True,
            read_timeout_seconds=2, shutdown_grace_seconds=1),
            registry=DeviceRegistry({terminal: DeviceRecord(terminal, secret)
                                     for terminal, _ in terminals}))
        await service.start()
        try:
            for terminal, version in terminals:
                reader, writer = await asyncio.open_connection("127.0.0.1", service.bound_ports["plain"])
                async def exchange(message_id, serial, payload=b"", **options):
                    raw = build_frame(message_id, terminal, serial, payload,
                                      protocol_version=version, **options)
                    writer.write(raw)
                    await writer.drain()
                    response = parse_frame(await asyncio.wait_for(read_frame(reader), 2))
                    assert response.header.protocol_version == version
                    assert response.body[:4] == serial.to_bytes(2, "big") + message_id.to_bytes(2, "big")
                    return raw, response.body[4]
                try:
                    assert (await exchange(0x0B19, 1, body))[1] == 1
                    assert (await exchange(0x0102, 2, secret))[1] == 0
                    for _ in range(2):
                        raw, result = await exchange(0x0B19, 3, body)
                        assert result == 0
                        with closing(sqlite3.connect(database)) as con:
                            row = con.execute(
                                "SELECT r.raw,r.accepted,m.parsed_json FROM raw_frames r "
                                "JOIN messages m ON m.raw_frame_id=r.id ORDER BY r.id DESC LIMIT 1").fetchone()
                        assert row[:2] == (raw, 1)
                        parsed = json.loads(row[2])
                        assert (parsed["current_passengers"], parsed["passengers_get_on"],
                                parsed["passengers_get_off"]) == (25, 8, 3)
                    assert (await exchange(0x0B19, 4, b"short"))[1] == 2
                    assert (await exchange(0x0B19, 5, body, encryption=1))[1] == 3
                    assert (await exchange(0x0B19, 6, body, package_total=1, package_number=1))[1] == 3
                    bad = bytearray(build_frame(0x0B19, terminal, 7, body, protocol_version=version))
                    bad[-2] ^= 1
                    writer.write(bad)
                    await writer.drain()
                    try:
                        await asyncio.wait_for(read_frame(reader), .2)
                    except TimeoutError:
                        pass
                    else:
                        raise AssertionError("Corrupt APC received an acknowledgement")
                finally:
                    writer.close()
                    await writer.wait_closed()
            with closing(sqlite3.connect(database)) as con:
                assert con.execute("SELECT COUNT(*) FROM raw_frames").fetchone()[0] == 16
                assert con.execute("SELECT COUNT(*) FROM raw_frames WHERE message_id=2841 AND accepted=1").fetchone()[0] == 4
                assert con.execute("SELECT COUNT(*) FROM locations").fetchone()[0] == 0
                assert con.execute("SELECT name FROM sqlite_master WHERE name='apc_imports'").fetchone() is None
        finally:
            await service.stop()
    print(json.dumps({"isolated_socket_acceptance_verified": True, "accepted_reports": 4,
                      "retained_arrivals": 16, "authentication_required": True,
                      "commit_before_ack_verified": True, "negative_cases_verified": True,
                      "synthetic_only": True, "production_database_written": False}))
asyncio.run(main())
"""


def apc_acceptance_summary():
    remote = runtime()
    user = remote.run("systemctl", "show", "obu-jtt808", "--property=User", "--value").decode().strip()
    assert re.fullmatch(r"[a-z_][a-z0-9_-]*", user) and user != "root", "Explicit unprivileged service user required"
    result = json.loads(remote.run("runuser", "-u", user, "--", "/usr/bin/python3", "-B", "-c",
                                   APC_ACCEPTANCE_CHECK, str(remote.CURRENT.resolve())))
    assert result == {
        "isolated_socket_acceptance_verified": True, "accepted_reports": 4,
        "retained_arrivals": 16, "authentication_required": True,
        "commit_before_ack_verified": True, "negative_cases_verified": True,
        "synthetic_only": True, "production_database_written": False,
    }, "Deployed APC acceptance evidence differs"
    return result


SOURCE_IP_CHECK = r"""
import asyncio, ipaddress, json, secrets, sqlite3, sys, tempfile
from contextlib import closing
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from jtt808_server.config import DeviceRecord, DeviceRegistry, ListenerConfig, ServerConfig
from jtt808_server.protocol import build_frame, parse_frame
from jtt808_server.service import JT808Service

async def main():
    secret = secrets.token_bytes(32)
    network = (ipaddress.ip_network("192.0.2.0/24"),)
    with tempfile.TemporaryDirectory(prefix="obu-source-check-") as directory:
        database = str(Path(directory) / "synthetic.sqlite3")
        for terminal, version in (("000000000001", None), ("00000000000000000001", 1)):
            service = JT808Service(ServerConfig(
                plain=ListenerConfig(True, "127.0.0.1", 0),
                metrics=ListenerConfig(False, "127.0.0.1", 0),
                database_path=database, require_authentication=True,
                read_timeout_seconds=2, shutdown_grace_seconds=1),
                registry=DeviceRegistry({terminal: DeviceRecord(terminal, secret, source_networks=network)}))
            await service.start()
            reader, writer = await asyncio.open_connection("127.0.0.1", service.bound_ports["plain"])
            serial = 0
            async def exchange(message_id, body=b""):
                nonlocal serial
                serial += 1
                raw = build_frame(message_id, terminal, serial, body, protocol_version=version)
                writer.write(raw)
                await writer.drain()
                assert await reader.readexactly(1) == b"\x7e"
                response = parse_frame(b"\x7e" + await asyncio.wait_for(reader.readuntil(b"\x7e"), 2))
                assert response.header.protocol_version == version
                with closing(sqlite3.connect(database)) as con:
                    row = con.execute(
                        "SELECT raw,accepted,error_code FROM raw_frames ORDER BY id DESC LIMIT 1").fetchone()
                assert row[0] == raw
                return response, row[1:]
            try:
                body = bytes(76 if version else 37)
                response, outcome = await exchange(0x0100, body)
                assert response.header.message_id == 0x8100 and response.body[2:] == b"\0" + secret
                assert outcome == (1, None)
                assert (await exchange(0x0002))[1] == (0, "session_not_authenticated")
                assert (await exchange(0x0102, b"wrong-secret"))[1] == (0, "authentication_failed")
                assert (await exchange(0x0002))[1] == (0, "session_not_authenticated")
                response, outcome = await exchange(0x0102, secret)
                assert response.body[4] == 0 and outcome == (1, None)
                response, outcome = await exchange(0x0002)
                assert response.body[4] == 0 and outcome == (1, None)
                for records in ({terminal: DeviceRecord(terminal, secret, enabled=False)}, {}):
                    service.registry = DeviceRegistry(records)
                    assert (await exchange(0x0002))[1] == (0, "device_not_allowed")
                    response, outcome = await exchange(0x0100, body)
                    assert response.body[2] == 4 and outcome == (0, "device_not_allowed")
                    assert (await exchange(0x0102, secret))[1] == (0, "authentication_failed")
            finally:
                writer.close()
                await writer.wait_closed()
                await service.stop()
        with closing(sqlite3.connect(database)) as con:
            assert con.execute("SELECT COUNT(*) FROM raw_frames").fetchone()[0] == 24
            assert con.execute("SELECT COUNT(*) FROM raw_frames WHERE accepted=1").fetchone()[0] == 6
    print(json.dumps({"roaming_source_verified": True, "both_header_editions_verified": True,
                      "enabled_identity_and_authentication_required": True,
                      "commit_before_ack_verified": True, "retained_arrivals": 24,
                      "synthetic_only": True, "production_database_written": False}))
asyncio.run(main())
"""


def source_ip_summary():
    remote = runtime()
    user = remote.run("systemctl", "show", "obu-jtt808", "--property=User", "--value").decode().strip()
    assert re.fullmatch(r"[a-z_][a-z0-9_-]*", user) and user != "root"
    result = json.loads(remote.run("runuser", "-u", user, "--", "/usr/bin/python3", "-B", "-c",
                                   SOURCE_IP_CHECK, str(remote.CURRENT.resolve())))
    assert result == {
        "roaming_source_verified": True, "both_header_editions_verified": True,
        "enabled_identity_and_authentication_required": True, "commit_before_ack_verified": True,
        "retained_arrivals": 24, "synthetic_only": True, "production_database_written": False,
    }, "Installed source-IP policy evidence differs"
    return result


def vidya_summary():
    """Compare key historical scalars directly with retained body bytes, without export."""
    remote = runtime()
    # Independently expressed little-endian byte fields from DBC lines 57, 470, 244.
    fields = {"MotorSpeed": (0x18FF41F0, 0, 2, 1, -6000, -6000, 12000, 0),
              "B2V_ST2_SOC": (0x1884EFF3, 0, 1, .4, 0, 0, 100, 1),
              "ODO": (0x18FEF217, 0, 4, .1, 0, 0, 999999.9, 1)}
    reports, compared, numeric = [], 0, 0
    with remote.connection() as con:
        terminals = sorted({identity_module().source_key(row[0], row[1]) for row in con.execute(
            "SELECT DISTINCT terminal_id,peer_ip FROM raw_frames WHERE message_id=1797 AND terminal_id IS NOT NULL")})
        assert len(terminals) <= 50
        for terminal in terminals:
            query = urlencode({"scope": "all", "terminal_id": terminal, "limit": "1",
                               "signals": "1", "history": "1", "series": "1", "decoder": "vidya-v1"})
            data = json.loads(remote.http_bytes("/api/can?" + query))
            assert data["filters"]["decoder"] == "vidya-v1"
            assert data.get("preview") is not True
            history = data["history"]
            assert 0 <= history["scanned_uploads"] <= 100
            values, checked, body_cache = [], 0, {}
            for group in history["series"]:
                reading = group["reading"]
                assert group["terminal_id"] == terminal and reading["decoder"] == "vidya-v1"
                assert reading["spn"] is None and reading["vehicle_mapping_verified"] is False
                assert reading["category"] != "fuel"
                numeric += sum(point[4] == "valid" for point in group["points"])
                values.append({"signal": reading["dbc_signal"], "value": group["points"][0][3],
                               "status": group["points"][0][4], "unit": reading["unit"]})
                if reading["dbc_signal"] not in fields:
                    continue
                identifier, start, length, scale, offset, low, high, precision = fields[reading["dbc_signal"]]
                for arrival, index, received, value, status, accepted in group["points"]:
                    if arrival not in body_cache:
                        body_cache[arrival] = con.execute(
                            "SELECT terminal_id,peer_ip,body,received_at,accepted,valid FROM raw_frames WHERE id=?",
                            (arrival,)).fetchone()
                    row = body_cache[arrival]
                    assert row and row[5] and identity_module().source_key(row[0], row[1]) == terminal
                    assert row[3] == received and bool(row[4]) == accepted
                    body = row[2]
                    assert 0 <= index < int.from_bytes(body[:2], "big") <= 84
                    position = 7 + index * 12
                    word = int.from_bytes(body[position:position + 4], "big")
                    assert word & 0x1fffffff == identifier and not word & 0x20000000
                    raw = int.from_bytes(body[position + 4 + start:position + 4 + start + length], "little")
                    expected = round(raw * scale + offset, precision)
                    normal = low <= expected <= high
                    assert (value, status) == (expected if normal else None, "valid" if normal else "reserved")
                    checked += 1
            compared += checked
            reports.append({"terminal_id": terminal, "scanned_uploads": history["scanned_uploads"],
                            "has_more": history["has_more"], "signals": values, "compared_points": checked})
    assert compared > 0, "No retained core Vidya fields independently compared"
    return {"numeric_readings": numeric, "independent_comparison": True, "compared_points": compared,
            "terminals": reports, "live_payload_exported": False, "vehicle_mapping_verified": False}


def spec_chain(previous_spec, ancestor_spec=None, ancestry_specs=()):
    """Explicit newest-to-oldest chain; no discovery from local deployment state."""
    chain = [previous_spec, *ancestry_specs]
    if ancestor_spec is not None:
        chain.append(ancestor_spec)
    assert len(chain) <= MAX_SPEC_CHAIN, "CAN ancestry exceeds the bounded spec chain"
    for spec in chain:
        runtime().admitted_spec(spec, **admission_flags(spec))
    assert len({spec["commit"] for spec in chain}) == len(chain), "Repeated CAN ancestry commit"
    assert chain[-1]["release_profile"] == PROFILE, "CAN ancestry must end at the initial CAN spec"
    for child, parent in zip(chain, chain[1:]):
        assert child["baseline_commit"] == parent["commit"], "CAN ancestry link differs"
        expected = ({SIGNALS_PROFILE} if parent["release_profile"] == PROFILE else
                    {PLOTS_PROFILE, IDENTITY_PROFILE} if parent["release_profile"] == PLOTS_PROFILE else
                    {VIDYA_PROFILE} if parent["release_profile"] == IDENTITY_PROFILE else
                    {VIDYA_PROFILE, *APC_PROFILES} if parent["release_profile"] == VIDYA_PROFILE else
                    {APC_ACCEPT_PROFILE} if parent["release_profile"] == APC_ACCEPT_PROFILE
                    else set() if parent["release_profile"] in APC_PROFILES
                    else {PLOTS_PROFILE})
        assert child["release_profile"] in expected, "Unsupported CAN ancestry transition"
        if parent["release_profile"] == APC_ACCEPT_PROFILE:
            assert not source_ip_profile(parent) and source_ip_profile(child), (
                "Only the explicit service-only source-IP successor is admitted")
        if child["release_profile"] == VIDYA_PROFILE:
            assert child["runtime_changed_files"] == (
                VIDYA_NOTICE_FILES if parent["release_profile"] == VIDYA_PROFILE else VIDYA_FILES
            ), "Vidya predecessor and exact overlay scope disagree"
    return chain


def inherited_asset(previous_spec, path, ancestor_spec=None, ancestry_specs=()):
    """Reconstruct the initial CAN release's map, not main's undeployed map UI."""
    try:
        from . import package_release as package
    except ImportError:
        import package_release as package
    runtime().admitted_spec(previous_spec, **admission_flags(previous_spec))
    if numeric_profile(previous_spec) or identity_checks(previous_spec):
        chain = spec_chain(previous_spec, ancestor_spec, ancestry_specs)
        data = inherited_asset(chain[-1], path)
        for spec in chain[:-1]:
            assert sha(data) == spec["served_files"][path]["sha256"], "Numeric predecessor map differs"
        return data
    assert previous_spec["release_profile"] == PROFILE, "Only the initial CAN predecessor is admitted"
    assert path in NAV_FILES | {OLD_JS, PREFIX + "leaflet.js", PREFIX + "leaflet.css"}
    git = package.git
    data = git("show", previous_spec["baseline_commit"] + ":" + path)
    if path in NAV_FILES:
        data = navigation_overlay(path, data,
                                  git("show", previous_spec["feature_base"] + ":" + path),
                                  git("show", previous_spec["commit"] + ":" + path))
    assert sha(data) == previous_spec["served_files"][path]["sha256"], "Predecessor asset provenance differs"
    return data


def validate_ancestry(previous_spec, ancestor_spec=None, ancestry_specs=()):
    """Rebuild every admitted link, including payload/archive and backend hashes."""
    try:
        from . import package_release as package
    except ImportError:
        import package_release as package
    chain = spec_chain(previous_spec, ancestor_spec, ancestry_specs)
    inherited = None
    parent = None
    for spec in reversed(chain):
        config = {"expectedPrevious": {
            "release": spec["expected_previous_release"],
            "sourceCommit": spec["expected_previous_source"],
            "manifestSha256": spec["expected_previous_manifest"],
        }}
        args = (spec["commit"], spec["baseline_commit"], spec["feature_base"], config)
        if parent is None:
            rebuilt, _, payloads = build(*args, require_readback=False)
            inherited = {
                path: payloads[path] if path in payloads else inherited_asset(spec, path)
                for path in spec["served_files"] if path not in NEW_FILES
            }
        else:
            complete = inherited.copy()
            for path in NEW_FILES | (APC_ASSETS if parent["release_profile"] in APC_PROFILES else set()):
                blob = package.git("show", parent["commit"] + ":" + path)
                assert parent["served_files"][path] == {"sha256": sha(blob), "bytes": len(blob)}
                complete[path] = blob
            rebuilt, _, _ = _build_signals(*args, parent, complete, require_readback=False,
                                          source_identity=spec["release_profile"] == IDENTITY_PROFILE,
                                          vidya=spec["release_profile"] == VIDYA_PROFILE,
                                          apc=spec["release_profile"] in APC_PROFILES,
                                          binary_decoder=spec["release_profile"] in {APC_DECODER_PROFILE, APC_ACCEPT_PROFILE},
                                          accept_binary=spec["release_profile"] == APC_ACCEPT_PROFILE,
                                          source_ip_independent=source_ip_profile(spec),
                                          runtime_source=spec.get("runtime_source"))
        assert rebuilt == spec, "CAN ancestry spec differs from committed derivation: " + spec["commit"]
        parent = spec
    return inherited


def build_signals(commit, base, feature_base, config, previous_spec, *, require_readback=True,
                  ancestor_spec=None, ancestry_specs=()):
    assert previous_spec["release_profile"] in {PROFILE, SIGNALS_PROFILE, PLOTS_PROFILE}
    inherited = validate_ancestry(previous_spec, ancestor_spec, ancestry_specs)
    return _build_signals(commit, base, feature_base, config, previous_spec, inherited,
                          require_readback=require_readback)


def build_source_identity(commit, base, feature_base, config, previous_spec, *, require_readback=True,
                          ancestor_spec=None, ancestry_specs=()):
    assert previous_spec["release_profile"] == PLOTS_PROFILE, "Identity overlay needs its chart predecessor"
    inherited = validate_ancestry(previous_spec, ancestor_spec, ancestry_specs)
    try:
        from . import package_release as package
    except ImportError:
        import package_release as package
    for path in NEW_FILES:
        blob = package.git("show", previous_spec["commit"] + ":" + path)
        assert previous_spec["served_files"][path] == {"sha256": sha(blob), "bytes": len(blob)}
        inherited[path] = blob
    return _build_signals(commit, base, feature_base, config, previous_spec, inherited,
                          require_readback=require_readback, source_identity=True)


def build_vidya(commit, base, feature_base, config, previous_spec, *, require_readback=True,
                ancestor_spec=None, ancestry_specs=()):
    assert previous_spec["release_profile"] in {IDENTITY_PROFILE, VIDYA_PROFILE}, (
        "DBC overlay needs reviewed identity or Vidya predecessor")
    inherited = validate_ancestry(previous_spec, ancestor_spec, ancestry_specs)
    try:
        from . import package_release as package
    except ImportError:
        import package_release as package
    for path in NEW_FILES:
        blob = package.git("show", base + ":" + path)
        assert previous_spec["served_files"][path] == {"sha256": sha(blob), "bytes": len(blob)}
        inherited[path] = blob
    return _build_signals(commit, base, feature_base, config, previous_spec, inherited,
                          require_readback=require_readback, vidya=True)


def build_apc(commit, base, feature_base, config, previous_spec, *, require_readback=True,
              ancestor_spec=None, ancestry_specs=(), binary_decoder=False, accept_binary=False,
              source_ip_independent=False, runtime_source=None):
    assert previous_spec["release_profile"] == (APC_ACCEPT_PROFILE if source_ip_independent else VIDYA_PROFILE), (
        "APC needs its reviewed predecessor")
    assert not source_ip_independent or not source_ip_profile(previous_spec), "Source-IP policy is an initial successor only"
    inherited = validate_ancestry(previous_spec, ancestor_spec, ancestry_specs)
    try:
        from . import package_release as package
    except ImportError:
        import package_release as package
    for path in NEW_FILES | (APC_ASSETS if source_ip_independent else set()):
        blob = package.git("show", base + ":" + path)
        assert previous_spec["served_files"][path] == {"sha256": sha(blob), "bytes": len(blob)}
        inherited[path] = blob
    return _build_signals(commit, base, feature_base, config, previous_spec, inherited,
                          require_readback=require_readback, apc=True, binary_decoder=binary_decoder,
                          accept_binary=accept_binary, source_ip_independent=source_ip_independent,
                          runtime_source=runtime_source)


def _build_signals(commit, base, feature_base, config, previous_spec, inherited, *, require_readback,
                   source_identity=False, vidya=False, apc=False, binary_decoder=False, accept_binary=False,
                   source_ip_independent=False, runtime_source=None):
    try:
        from . import package_release as package, settings
    except ImportError:
        import package_release as package
        import settings
    git = package.git
    runtime().admitted_spec(previous_spec, **admission_flags(previous_spec))
    assert previous_spec["commit"] == base
    plots = numeric_profile(previous_spec)
    assert sum((source_identity, vidya, apc)) <= 1, "Select one explicit overlay"
    assert not source_identity or previous_spec["release_profile"] == PLOTS_PROFILE
    assert not vidya or (not source_identity and previous_spec["release_profile"] in {IDENTITY_PROFILE, VIDYA_PROFILE})
    assert not apc or previous_spec["release_profile"] == (APC_ACCEPT_PROFILE if source_ip_independent else VIDYA_PROFILE)
    assert not binary_decoder or apc, "Binary APC decoder needs its explicit APC pipeline"
    assert not accept_binary or (apc and binary_decoder), "APC acceptance needs its decoder and explicit pipeline"
    assert not source_ip_independent or (accept_binary and not source_ip_profile(previous_spec)), (
        "Source-IP maintenance requires initial acceptance predecessor and explicit acceptance flags")
    assert runtime_source is None or source_ip_independent, (
        "Separate runtime source is restricted to source-IP maintenance")
    runtime_commit = runtime_source or commit
    if apc:
        changed_files = SOURCE_IP_FILES if source_ip_independent else APC_ACCEPT_FILES if accept_binary else APC_DECODER_FILES if binary_decoder else APC_FILES
    elif vidya:
        changed_files = VIDYA_NOTICE_FILES if previous_spec["release_profile"] == VIDYA_PROFILE else VIDYA_FILES
    else:
        changed_files = IDENTITY_FILES if source_identity else PLOT_FILES if plots else SIGNAL_FILES
    new_files = set() if source_ip_independent else APC_ADDITIONS if apc else set() if plots or source_identity or vidya else SIGNAL_ADDITIONS
    assert base == config["expectedPrevious"]["sourceCommit"]
    for pin in (commit, base, feature_base, runtime_commit):
        assert re.fullmatch(r"[0-9a-f]{40}", pin)
    git("merge-base", "--is-ancestor", base, feature_base)
    git("merge-base", "--is-ancestor", feature_base, commit)
    git("merge-base", "--is-ancestor", feature_base, runtime_commit)
    git("merge-base", "--is-ancestor", runtime_commit, commit)
    assert not git("diff", "--name-only", base, feature_base, "--", *package.RUNTIME_PATHS), (
        "Unreviewed runtime changes between the CAN predecessor and feature base")
    changed = git("diff", "--no-renames", "--name-status", "-z", base, runtime_commit,
                  "--", *package.RUNTIME_PATHS).decode().split("\0")
    assert dict(zip(changed[1:-1:2], changed[0:-1:2])) == {
        path: "A" if path in new_files else "M" for path in changed_files
    }, "CAN release must change only its exact profile runtime scope"
    proof = package.readback(commit) if require_readback else None
    if proof:
        assert proof["base"] == base
        assert git("rev-parse", "origin/main").decode().strip() == commit
    runtime_proof = package.readback(runtime_commit) if proof and runtime_source else proof
    if runtime_proof:
        assert runtime_proof["base"] == base
    payloads, files = {}, {}
    for path in changed_files:
        blob = git("show", runtime_commit + ":" + path)
        assert b"\r" not in blob
        if runtime_proof:
            assert runtime_proof["files"][path]["sha256"] == sha(blob)
        payloads[path] = blob
        files[path] = {"sha256": sha(blob), "bytes": len(blob),
                       "git_blob": git("rev-parse", runtime_commit + ":" + path).decode().strip()}
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for path, payload in sorted(payloads.items()):
            member = tarfile.TarInfo(path)
            member.size, member.mode, member.mtime = len(payload), 0o644, 0
            archive.addfile(member, io.BytesIO(payload))
    data = gzip.compress(buffer.getvalue(), mtime=0)
    backend = {}
    for path in git("ls-tree", "-r", "--name-only", base, "--", "jtt808_server").decode().splitlines():
        if path.endswith(".py"):
            blob = git("show", base + ":" + path)
            if path not in changed_files:
                assert blob == git("show", runtime_commit + ":" + path)
            backend[path] = sha(blob.replace(b"\r\n", b"\n"))
    served, derivations = {}, {}
    for path in sorted(set(settings.SERVED) | NEW_FILES | (APC_ASSETS if apc else set())):
        blob = payloads[path] if path in payloads else inherited[path]
        served[path] = {"sha256": sha(blob), "bytes": len(blob)}
        if path in NAV_FILES:
            source = git("show", runtime_commit + ":" + path)
            parent = git("show", feature_base + ":" + path)
            assert source == parent
            derivations[path] = {"operation": "preserve-existing-can-navigation",
                                 "baseline_sha256": sha(blob), "feature_base_sha256": sha(parent),
                                 "source_sha256": sha(source)}
    spec = {"commit": commit, "baseline_commit": base, "feature_base": feature_base,
            "release_profile": APC_ACCEPT_PROFILE if accept_binary else APC_DECODER_PROFILE if binary_decoder else APC_PROFILE if apc else VIDYA_PROFILE if vidya else IDENTITY_PROFILE if source_identity else PLOTS_PROFILE if plots else SIGNALS_PROFILE,
            "derivations": derivations,
            "files": files, "runtime_changed_files": changed_files,
            "baseline_backend_sha256_lf": backend, "served_files": served,
            "archive_bytes": len(data), "archive_sha256": sha(data), **settings.admission(config)}
    if runtime_source:
        spec["runtime_source"] = runtime_source
    runtime().admitted_spec(spec, **admission_flags(spec))
    return spec, data, payloads


def build(commit, base, feature_base, config, *, require_readback=True):
    try:
        from . import package_release as package, settings
    except ImportError:
        import package_release as package
        import settings
    git = package.git
    for pin in (commit, base, feature_base):
        assert re.fullmatch(r"[0-9a-f]{40}", pin)
    git("merge-base", "--is-ancestor", base, feature_base)
    git("merge-base", "--is-ancestor", feature_base, commit)
    assert base == config["expectedPrevious"]["sourceCommit"]
    changed = git("diff", "--no-renames", "--name-status", "-z", feature_base, commit,
                  "--", *package.RUNTIME_PATHS).decode().split("\0")
    changes = dict(zip(changed[1:-1:2], changed[0:-1:2]))
    assert changes == {path: "A" if path in NEW_FILES else "M" for path in FILES}, "CAN runtime scope differs"
    inherited = git("diff", "--no-renames", "--name-only", base, feature_base,
                    "--", *package.RUNTIME_PATHS).decode().splitlines()
    assert set(inherited) <= NAV_FILES | {OLD_JS}, "Unreviewed inherited backend/config changes"
    proof = package.readback(commit) if require_readback else None
    if proof:
        assert proof["base"] == base
        assert git("rev-parse", "origin/main").decode().strip() == commit
    files, payloads, derivations = {}, {}, {}
    for path in FILES:
        source = git("show", commit + ":" + path)
        assert b"\r" not in source
        if proof:
            assert proof["files"][path]["sha256"] == sha(source)
        payload = source
        if path in NAV_FILES:
            baseline = git("show", base + ":" + path)
            parent = git("show", feature_base + ":" + path)
            payload = navigation_overlay(path, baseline, parent, source)
            derivations[path] = {"operation": "add-can-navigation-only", "baseline_sha256": sha(baseline),
                                 "feature_base_sha256": sha(parent), "source_sha256": sha(source)}
        payloads[path] = payload
        files[path] = {"sha256": sha(payload), "bytes": len(payload),
                       "git_blob": git("rev-parse", commit + ":" + path).decode().strip()}
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for path, payload in sorted(payloads.items()):
            member = tarfile.TarInfo(path)
            member.size, member.mode, member.mtime = len(payload), 0o644, 0
            archive.addfile(member, io.BytesIO(payload))
    data = gzip.compress(buffer.getvalue(), mtime=0)
    backend = {}
    for path in git("ls-tree", "-r", "--name-only", base, "--", "jtt808_server").decode().splitlines():
        if path.endswith(".py"):
            blob = git("show", base + ":" + path)
            if path not in FILES:
                assert blob == git("show", commit + ":" + path)
            backend[path] = sha(blob.replace(b"\r\n", b"\n"))
    served = {}
    for path in sorted(set(settings.SERVED) | NEW_FILES):
        blob = payloads.get(path)
        if blob is None:
            blob = git("show", base + ":" + path)
        served[path] = {"sha256": sha(blob), "bytes": len(blob)}
    spec = {"commit": commit, "baseline_commit": base, "feature_base": feature_base,
            "release_profile": PROFILE, "derivations": derivations,
            "files": files, "runtime_changed_files": FILES,
            "baseline_backend_sha256_lf": backend, "served_files": served,
            "archive_bytes": len(data), "archive_sha256": sha(data), **settings.admission(config)}
    runtime().admitted_spec(spec, can_profile=True)
    return spec, data, payloads
