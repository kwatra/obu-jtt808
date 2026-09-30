"""Read-only VM evidence for a zero-terminal source-identity overlay; no enrollment."""
import ipaddress
import json
from pathlib import Path
from urllib.parse import urlencode

ZERO_IDS = ("0" * 12, "0" * 20)
MAX_SOURCE_GROUPS = 50
MAX_CAN_INVENTORY = 100


def remote_module():
    try:
        from . import remote_release
    except ImportError:
        import remote_release
    return remote_release


def source_key(terminal, peer):
    if terminal not in ZERO_IDS:
        return terminal
    address = ipaddress.ip_address(peer)
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return terminal + "@" + str(address)


def require_revoked(records):
    remote = remote_module()
    assert not any(key.split("@", 1)[0] in ZERO_IDS and remote.registry_enabled(value.get("enabled"))
                   for key, value in records.items()), "Zero-ID test enrollment must remain revoked"


def retained_groups(con):
    con.create_function("deployment_source_key", 2, source_key, deterministic=True)
    rows = con.execute("""
        SELECT deployment_source_key(terminal_id,peer_ip), terminal_id, COUNT(*),
               COALESCE(SUM(accepted=1),0),
               COUNT(DISTINCT CASE WHEN message_id=512 AND accepted=1 AND valid=1 THEN body END),
               COALESCE(SUM(message_id=1797),0),
               COALESCE(SUM(message_id=1797 AND accepted=1),0),
               COALESCE(SUM(message_id=258 AND accepted=1 AND valid=1),0),
               COALESCE(SUM(message_id=512 AND accepted=1 AND valid=1),0)
        FROM raw_frames WHERE terminal_id IN (?,?)
        GROUP BY deployment_source_key(terminal_id,peer_ip),terminal_id
        ORDER BY deployment_source_key(terminal_id,peer_ip)
    """, ZERO_IDS).fetchall()
    total_buses = con.execute("""
        SELECT COUNT(DISTINCT deployment_source_key(terminal_id,peer_ip))
        FROM raw_frames WHERE terminal_id IS NOT NULL
    """).fetchone()[0]
    diagnostic = (f"zero_source_groups={len(rows)}, total_bus_inventory={total_buses}, "
                  f"activity_replay_limit={MAX_SOURCE_GROUPS}, can_inventory_limit={MAX_CAN_INVENTORY}")
    assert 2 <= len(rows), "Need retained multi-source zero-ID evidence: " + diagnostic
    assert total_buses <= MAX_SOURCE_GROUPS and total_buses <= MAX_CAN_INVENTORY, (
        "Retained inventory exceeds full-verification API bounds; no sources truncated: " + diagnostic)
    groups = [dict(zip(("bus_key", "wire_terminal_id", "received", "accepted", "locations",
                        "can_uploads", "accepted_can_uploads", "accepted_authentications",
                        "accepted_location_frames"), row)) for row in rows]
    location_groups = sum(row["locations"] > 0 for row in groups)
    assert any(sum(row["wire_terminal_id"] == terminal and row["locations"] > 0 for row in groups) >= 2
               for terminal in ZERO_IDS), (
        "Need at least two location-bearing source pairs for the same zero ID; "
        f"location_source_groups={location_groups}, " + diagnostic)
    assert sum(row["locations"] for row in groups) > 0, "No retained zero-ID locations"
    return groups


def before_stage(work, before, spec):
    remote = remote_module()
    can = remote.can_profile_module()
    records = json.loads(Path("/etc/obu-jtt808/devices.json").read_bytes())["devices"]
    require_revoked(records)
    previous = Path(before["previous_release"])
    manifest = json.loads((previous / remote.MANIFEST).read_text())
    assert manifest["source_commit"] == spec["baseline_commit"]
    for path, value in manifest["files"].items():
        assert remote.digest(previous / path) == value["sha256"], "Predecessor manifest/runtime drift"
    for path, value in spec["served_files"].items():
        if path not in can.admitted_files(spec):
            assert can.sha((previous / path).read_bytes().replace(b"\r\n", b"\n")) == value["sha256"], (
                "Inherited served source differs: " + path)
    active = json.loads((work / "active-terminals.json").read_text())
    assert all(terminal not in ZERO_IDS for terminal in active)
    with remote.connection() as con:
        groups = retained_groups(con)
        targets = [{
            "terminal_id": terminal,
            "required_message_ids": [row[0] for row in con.execute("""
                SELECT DISTINCT message_id FROM raw_frames WHERE terminal_id=? AND accepted=1
                AND message_id IN (512,1797) AND julianday(received_at)>=julianday('now','-180 seconds')
                ORDER BY message_id
            """, (terminal,))],
        } for terminal in active]
    remote.save(work / "source-identity-baseline.json", {
        "groups": groups, "known_targets": targets, "zero_enrollment_revoked": True,
        "raw_fence": before["database"]["raw_max"],
    })


def identity_rows(rows, key):
    wire = key.split("@", 1)[0]
    for row in rows:
        assert row["terminal_id"] == key, "Selected source mixed with another identity"
        if "@" in key:
            assert row["bus_key"] == key and row["wire_terminal_id"] == wire
            assert row["identity_basis"] == "source_ip_and_terminal"


def require_raw_sources(con, ids, key):
    ids = sorted(set(ids))
    if not ids:
        return
    assert len(ids) <= 2000
    rows = con.execute("SELECT id,terminal_id,peer_ip FROM raw_frames WHERE id IN ("
                       + ",".join("?" for _ in ids) + ")", ids).fetchall()
    assert len(rows) == len(ids), "API references missing retained arrivals"
    assert all(source_key(terminal, peer) == key for _, terminal, peer in rows), (
        "API selected history disagrees with independently recorded source")


def retained_api_summary(groups):
    remote = remote_module()

    def request(route, params):
        result = json.loads(remote.http_bytes(route + "?" + urlencode(params)))
        assert result.get("preview") is not True
        return result

    inventories = []
    for route in ("/api/dashboard", "/api/can"):
        value = request(route, {"scope": "all", "fleet": "all", "limit": "1"})
        keys = {row["terminal_id"] for row in value["observed_buses"]}
        assert len(keys) <= MAX_SOURCE_GROUPS and len(keys) <= MAX_CAN_INVENTORY, (
            f"Observed inventory exceeds API bounds; total_bus_inventory={len(keys)}, "
            f"activity_replay_limit={MAX_SOURCE_GROUPS}, can_inventory_limit={MAX_CAN_INVENTORY}")
        assert not keys.intersection(ZERO_IDS), "Unscoped zero ID still appears in inventory"
        assert {row["bus_key"] for row in groups}.issubset(keys)
        for group in groups:
            identity_rows([row for row in value["observed_buses"] if row["terminal_id"] == group["bus_key"]],
                          group["bus_key"])
        inventories.append(keys)
    assert inventories[0] == inventories[1], "Location and CAN inventories disagree"
    reports = []
    with remote.connection() as con:
        for index, group in enumerate(groups, 1):
            key = group["bus_key"]
            location = request("/api/dashboard", {"scope": "all", "terminal_id": key,
                                                  "playback": "all", "activity": "1", "limit": "20"})
            assert location["filters"]["terminal_ids"] == [key]
            assert location["counts"]["locations"] == group["locations"], "Historical location split count differs"
            assert len(location["bus_status"]) == 1
            identity_rows(location["bus_status"] + location["locations"] + location["playback"]["locations"], key)
            identity_rows(location["playback"]["buses"], key)
            for series in ("receive", "playback"):
                assert all(count == 1 for _, count in location["activity"][series]["bins"]), (
                    "One selected source must not count multiple moving buses")
            logs = request("/api/logs", {"terminal_id": key, "limit": "20"})
            assert logs["entries"]
            identity_rows(logs["entries"], key)
            require_raw_sources(con, [row["id"] for row in logs["entries"]], key)
            can = request("/api/can", {"scope": "all", "terminal_id": key, "signals": "1",
                                       "history": "1", "series": "1", "activity": "1", "limit": "20"})
            assert can["filters"]["terminal_ids"] == [key]
            assert can["counts"]["received"] >= group["can_uploads"]
            assert can["counts"]["accepted"] == group["accepted_can_uploads"]
            identity_rows(can["uploads"], key)
            identity_rows(can["history"]["series"], key)
            uploads = can["uploads"] + [row["upload"] for row in can["history"]["readings"]]
            assert all(row["terminal_id"] == key for row in uploads)
            require_raw_sources(con, [row["raw_frame_id"] for row in uploads], key)
            points = [point[0] for series in can["history"]["series"] for point in series["points"]]
            require_raw_sources(con, points, key)
            if group["can_uploads"]:
                assert can["uploads"] and can["history"]["scanned_uploads"] > 0
            else:
                assert all(can["counts"][name] == 0 for name in ("received", "accepted", "rejected")), (
                    "Source without retained CAN must have zero CAN counts")
                assert not can["uploads"] and not can["history"]["readings"] and not can["history"]["series"], (
                    "Source without retained CAN must not borrow another bus's history")
                assert can["history"]["scanned_uploads"] == 0 and can["history"]["decode_errors"] == 0
                assert can["history"]["has_more"] is False and can["pagination"]["has_more"] is False
                assert can["history"]["next_before_id"] is None and can["pagination"]["next_before_id"] is None
            assert all(count == 1 for _, count in can["activity"]["receive"]["bins"])
            assert can["activity"]["receive"]["bins"] == location["activity"]["receive"]["bins"], (
                "CAN/location movement counts disagree for a retained zero source")
            reports.append({
                "source_group": index, "location_reports": group["locations"],
                "accepted_location_frames": group["accepted_location_frames"],
                "historical_authentication_observed": group["accepted_authentications"] > 0,
                "rejection_only": group["accepted"] == 0,
                "retained_can_uploads": group["can_uploads"],
                "can_absence_verified": group["can_uploads"] == 0,
                "history_scanned_uploads": can["history"]["scanned_uploads"],
                "history_has_more": can["history"]["has_more"],
                "recorded_source_filters_verified": True,
            })
    return {"source_groups": len(groups), "groups": reports,
            "total_bus_inventory": len(inventories[0]),
            "activity_replay_limit": MAX_SOURCE_GROUPS, "can_inventory_limit": MAX_CAN_INVENTORY,
            "historically_authenticated_source_groups": sum(row["accepted_authentications"] > 0 for row in groups),
            "location_bearing_source_groups": sum(row["locations"] > 0 for row in groups),
            "rejection_only_source_groups": sum(row["accepted"] == 0 for row in groups),
            "accepted_location_frames": sum(row["accepted_location_frames"] for row in groups),
            "inventory_split_verified": True, "location_log_can_history_activity_checked": True}


def summary(work, state, *, observation_only=False):
    remote = remote_module()
    baseline = json.loads((work / "source-identity-baseline.json").read_text())
    require_revoked(json.loads(Path("/etc/obu-jtt808/devices.json").read_bytes())["devices"])
    fence = state.get("post_restart_baseline", {}).get("database", state["backup"]["database"])["raw_max"]
    with remote.connection() as con:
        unexpected = con.execute("""
            SELECT COUNT(*) FROM raw_frames WHERE terminal_id IN (?,?) AND accepted=1 AND id>?
        """, (*ZERO_IDS, baseline["raw_fence"])).fetchone()[0]
        assert unexpected == 0, "Revoked zero-ID traffic became accepted; do not finalize"
        groups = retained_groups(con)
        known = []
        for target in baseline["known_targets"]:
            terminal = target["terminal_id"]
            counts = dict(con.execute("""
                SELECT message_id,COUNT(*) FROM raw_frames WHERE terminal_id=? AND id>? AND accepted=1
                GROUP BY message_id
            """, (terminal, fence)))
            known.append({"terminal_id": terminal, "new_accepted": sum(counts.values()),
                          "required_message_ids": target["required_message_ids"],
                          "new_accepted_by_message": {str(message): count for message, count in counts.items()}})
    for old in baseline["groups"]:
        current = next(row for row in groups if row["bus_key"] == old["bus_key"])
        assert current["accepted"] == old["accepted"] and current["locations"] == old["locations"]
    value = {
        "profile": "source-identity-v1",
        "zero_enrollment_revoked": True, "new_accepted_zero_frames": unexpected,
        "known_targets": known, "known_targets_required": len(baseline["known_targets"]),
        "fence_raw_id": fence, "physical_ingest_continuity_verified": False,
        "zero_live_traffic_required": False, "live_payload_exported": False,
    }
    if observation_only:
        value["observation_only"] = True
    else:
        value["retained"] = retained_api_summary(groups)
        for target in known:
            query = urlencode({"scope": "all", "terminal_id": target["terminal_id"], "limit": "1"})
            data = json.loads(remote.http_bytes("/api/dashboard?" + query))
            assert len(data["bus_status"]) == 1
            identity_rows(data["bus_status"] + data["locations"], target["terminal_id"])
    return {"source_identity": value}


def require_traffic(value):
    assert value["profile"] == "source-identity-v1"
    assert value["zero_enrollment_revoked"] is True and value["new_accepted_zero_frames"] == 0
    assert value["zero_live_traffic_required"] is False
    assert value["physical_ingest_continuity_verified"] is False and value["live_payload_exported"] is False
    targets = value["known_targets"]
    assert len(targets) == value["known_targets_required"]
    assert len({row["terminal_id"] for row in targets}) == len(targets)
    for row in targets:
        assert row["terminal_id"] not in ZERO_IDS and "@" not in row["terminal_id"]
        assert row["new_accepted"] > 0, "A preflight-active known terminal did not resume"
        assert all(row["new_accepted_by_message"].get(str(message), 0) > 0
                   for message in row["required_message_ids"]), "A known terminal's prior message class did not resume"


def require_observation(value):
    assert value.get("observation_only") is True and "retained" not in value
    require_traffic(value)


def require_evidence(value):
    assert not value.get("observation_only"), "Full retained-source verification is required"
    require_traffic(value)
    retained = value["retained"]
    assert retained["inventory_split_verified"] is True and retained["location_log_can_history_activity_checked"] is True
    assert 2 <= retained["source_groups"] == len(retained["groups"]) <= MAX_SOURCE_GROUPS
    assert retained["source_groups"] <= retained["total_bus_inventory"] <= MAX_SOURCE_GROUPS
    assert retained["total_bus_inventory"] <= MAX_CAN_INVENTORY
    assert retained["location_bearing_source_groups"] >= 2
    assert all(row["recorded_source_filters_verified"] is True for row in retained["groups"])
