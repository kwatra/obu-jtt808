"""Tender-format APC JSON and explicit local evidence import; not MQTT ingress."""

from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import sqlite3
from typing import Any

TOPIC = "its/vehicle/psgcount"
MAX_INPUT_BYTES = 65536
MAX_COUNTER = 2**53 - 1
COUNTERS = {
    "Front Door People IN": "front_in",
    "Front Door People OUT": "front_out",
    "Back Door People IN": "back_in",
    "Back Door People OUT": "back_out",
}


class APCError(ValueError):
    """A safe validation code, never containing input values."""


def _object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        key = key.strip()
        if key in result:
            raise APCError("duplicate_json_key")
        result[key] = value
    return result


def _nonfinite(value: str) -> None:
    raise APCError("nonfinite_json_number")


def _text(document: dict[str, Any], key: str) -> str:
    value = document.get(key)
    if isinstance(value, int) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str):
        raise APCError("invalid_text_field")
    value = value.strip()
    if not value or len(value) > 128 or any(ord(char) < 32 for char in value):
        raise APCError("invalid_text_field")
    return value


def _integer(value: Any, maximum: int) -> int:
    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value.strip()):
        if len(value.strip()) > 20:
            raise APCError("invalid_integer_field")
        value = int(value.strip())
    if type(value) is not int or not 0 <= value <= maximum:
        raise APCError("invalid_integer_field")
    return value


def _coordinate(document: dict[str, Any], key: str, direction_key: str,
                positive: str, negative: str, maximum: int) -> float:
    direction = _text(document, direction_key)
    if direction not in {positive, negative}:
        raise APCError("invalid_coordinate_direction")
    value = document.get(key)
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise APCError("invalid_coordinate")
    try:
        number = float(value)
    except (ValueError, OverflowError):
        raise APCError("invalid_coordinate") from None
    if not math.isfinite(number) or not 0 <= number <= maximum:
        raise APCError("invalid_coordinate")
    return -number if direction == negative else number


def parse_apc(raw: bytes) -> dict[str, Any]:
    """Parse one payload object or the tender's one-envelope array.

    Header objects are illustrative metadata, not MQTT binary framing. Unknown
    fields stay only in the archived input and never enter the dashboard API.
    """
    if len(raw) > MAX_INPUT_BYTES:
        raise APCError("input_too_large")
    try:
        document = json.loads(raw.decode("utf-8"), object_pairs_hook=_object,
                              parse_constant=_nonfinite)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError, ValueError) as exc:
        if isinstance(exc, APCError):
            raise
        raise APCError("invalid_json") from None
    if isinstance(document, list):
        if len(document) != 1:
            raise APCError("expected_one_packet")
        document = document[0]
    if not isinstance(document, dict):
        raise APCError("expected_object")
    source_format = "payload"
    if "Payload" in document:
        source_format = "tender_envelope"
        variable = document.get("Variable Header")
        if not isinstance(variable, dict) or _text(variable, "Topic Name") != TOPIC:
            raise APCError("wrong_topic")
        document = document["Payload"]
        if not isinstance(document, dict):
            raise APCError("expected_payload_object")

    imei = _text(document, "15 Digit IMEI number")
    if not re.fullmatch(r"[0-9]{15}", imei):
        raise APCError("invalid_imei")
    date = _text(document, "Date value")
    clock = _text(document, "Time in UTC format")
    if not re.fullmatch(r"[0-9]{6}", date) or not re.fullmatch(r"[0-9]{6}", clock):
        raise APCError("invalid_timestamp")
    try:
        instant = datetime(2000 + int(date[4:6]), int(date[2:4]), int(date[:2]),
                           int(clock[:2]), int(clock[2:4]), int(clock[4:6]),
                           tzinfo=timezone.utc)
    except ValueError:
        raise APCError("invalid_timestamp") from None
    result = {
        "vendor_id": _text(document, "Vendor ID"),
        "imei": imei,
        "vehicle_number": _text(document, "Vehicle number"),
        "reported_at": instant.isoformat().replace("+00:00", "Z"),
        "gps_fix": bool(_integer(document.get("GPS Fix"), 1)),
        "latitude": _coordinate(document, "Latitude value", "Latitude Direction", "N", "S", 90),
        "longitude": _coordinate(document, "Longitude value", "Longitude Direction", "E", "W", 180),
        "route_number": _text(document, "Route No"),
        "stop_name": _text(document, "Stop Name"),
        "source_name": _text(document, "Source Name"),
        "destination_name": _text(document, "Destination Name"),
        "source_format": source_format,
    }
    result.update({name: _integer(document.get(key), MAX_COUNTER)
                   for key, name in COUNTERS.items()})
    return result


def import_apc(database_path: str, raw: bytes) -> dict[str, Any]:
    """Archive each import attempt, including duplicate and rejected input.

    The operator's cumulative declaration is provenance, not a government
    reset rule. No sample is converted into a trip total or occupancy.
    """
    if not Path(database_path).is_file():
        raise ValueError("Initialize the local server database before importing APC")
    error = None
    parsed = None
    try:
        parsed = parse_apc(raw)
    except APCError as exc:
        error = str(exc)
    with closing(sqlite3.connect(database_path, timeout=2.0)) as connection, connection:
        connection.execute("PRAGMA synchronous=FULL")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS apc_imports (
                id INTEGER PRIMARY KEY,
                imported_at TEXT NOT NULL,
                imei TEXT,
                reported_at TEXT,
                valid INTEGER NOT NULL,
                error_code TEXT,
                count_semantics TEXT NOT NULL,
                raw BLOB NOT NULL,
                raw_truncated INTEGER NOT NULL,
                parsed_json TEXT
            )
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS apc_imports_imei_id ON apc_imports(imei, id)
        """)
        cursor = connection.execute("""
            INSERT INTO apc_imports(imported_at, imei, reported_at, valid,
                error_code, count_semantics, raw, raw_truncated, parsed_json)
            VALUES (?, ?, ?, ?, ?, 'cumulative_operator_declared', ?, ?, ?)
        """, (
            datetime.now(timezone.utc).isoformat(),
            parsed["imei"] if parsed else None,
            parsed["reported_at"] if parsed else None,
            int(parsed is not None), error, raw[:MAX_INPUT_BYTES],
            int(len(raw) > MAX_INPUT_BYTES),
            json.dumps(parsed, separators=(",", ":"), allow_nan=False) if parsed else None,
        ))
        identifier = cursor.lastrowid
    return {"id": identifier, "valid": parsed is not None, "error_code": error,
            "raw_truncated": len(raw) > MAX_INPUT_BYTES}


def snapshot(connection: sqlite3.Connection, query: dict[str, list[str]]) -> dict[str, Any]:
    allowed = {"imei", "limit", "before_id", "outcome", "from", "to"}
    if set(query) - allowed or any(len(values) != 1 for values in query.values()):
        raise APCError("invalid_query")
    limit = _integer(query.get("limit", ["100"])[0], 500)
    if limit == 0:
        raise APCError("invalid_limit")
    clauses: list[str] = []
    parameters: list[Any] = []
    if "imei" in query:
        imei = query["imei"][0]
        if not re.fullmatch(r"[0-9]{15}", imei):
            raise APCError("invalid_imei")
        clauses.append("imei = ?")
        parameters.append(imei)
    if "before_id" in query:
        before = _integer(query["before_id"][0], 2**63 - 1)
        if before == 0:
            raise APCError("invalid_cursor")
        clauses.append("id < ?")
        parameters.append(before)
    outcome = query.get("outcome", ["all"])[0]
    if outcome not in {"all", "valid", "rejected"}:
        raise APCError("invalid_outcome")
    if outcome != "all":
        clauses.append("valid = ?")
        parameters.append(int(outcome == "valid"))
    bounds: dict[str, datetime] = {}
    for key, operator in (("from", ">="), ("to", "<=")):
        if key in query:
            try:
                bound = datetime.fromisoformat(query[key][0].replace("Z", "+00:00"))
                if bound.tzinfo is None or bound.utcoffset() is None:
                    raise ValueError
                bound = bound.astimezone(timezone.utc)
            except ValueError:
                raise APCError("invalid_time_bound") from None
            bounds[key] = bound
            clauses.append(f"julianday(reported_at) {operator} julianday(?)")
            parameters.append(bound.isoformat())
    if len(bounds) == 2 and bounds["from"] > bounds["to"]:
        raise APCError("reversed_time_bounds")
    available = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='apc_imports'"
    ).fetchone() is not None
    result: dict[str, Any] = {
        "available": available, "source": "local_import_only",
        "count_semantics": "cumulative_operator_declared",
        "reset_rule_verified": False, "device_mapping_verified": False,
        "rows": [], "has_more": False, "next_before_id": None,
    }
    if not available:
        return result
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    rows = connection.execute(
        "SELECT id, imported_at, valid, error_code, raw_truncated, parsed_json "
        f"FROM apc_imports{where} ORDER BY id DESC LIMIT ?", (*parameters, limit + 1)
    ).fetchall()
    result["has_more"] = len(rows) > limit
    fields = {
        "vendor_id", "imei", "vehicle_number", "reported_at", "gps_fix",
        "latitude", "longitude", "route_number", "stop_name", "source_name",
        "destination_name", "source_format", *COUNTERS.values(),
    }
    for row in rows[:limit]:
        parsed = json.loads(row["parsed_json"]) if row["parsed_json"] else {}
        result["rows"].append({
            "id": row["id"], "imported_at": row["imported_at"],
            "valid": bool(row["valid"]), "error_code": row["error_code"],
            "raw_truncated": bool(row["raw_truncated"]),
            "data": {key: parsed[key] for key in fields if key in parsed},
        })
    if result["has_more"]:
        result["next_before_id"] = result["rows"][-1]["id"]
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, help="Existing local server SQLite database")
    parser.add_argument("--input", required=True, help="One UTF-8 APC JSON packet")
    args = parser.parse_args()
    try:
        with Path(args.input).open("rb") as stream:
            raw = stream.read(MAX_INPUT_BYTES + 1)
        result = import_apc(args.database, raw)
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(2, f"APC import failed: {type(exc).__name__}\n")
    print(json.dumps(result))
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
