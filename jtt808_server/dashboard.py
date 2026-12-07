"""Loopback-only, read-only operator dashboard and bounded JSON API."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import math
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any, Callable
from urllib.parse import parse_qs, quote, urlparse, urlsplit

from .can_signals import readings as can_readings
from .apc import APCError, snapshot as apc_snapshot
from .config import DashboardConfig
from .observability import Metrics
from .protocol import ProtocolError, location_event_identity, parse_can_upload, parse_frame, parse_location
from .storage import ZERO_TERMINALS, bus_identity


ASSET_DIRECTORY = Path(__file__).with_name("dashboard_assets")
ASSET_TYPES = {
    "dashboard.css": "text/css; charset=utf-8",
    "dashboard.js": "text/javascript; charset=utf-8",
    "can.css": "text/css; charset=utf-8",
    "can.js": "text/javascript; charset=utf-8",
    "apc.js": "text/javascript; charset=utf-8",
    "apc.css": "text/css; charset=utf-8",
    "leaflet.css": "text/css; charset=utf-8",
    "leaflet.js": "text/javascript; charset=utf-8",
}
ACTIVITY_SECONDS = 600
ACTIVITY_MAX_BINS = 20000


class DashboardQueryError(ValueError):
    """A safe validation error suitable for a 400 response."""


class DashboardQueries:
    """Execute bounded, query-only reads through a separate SQLite connection."""

    def __init__(self, database_path: str, config: DashboardConfig):
        self.database_path = database_path
        self.config = config

    def apc_snapshot(self, query: dict[str, list[str]]) -> dict[str, Any]:
        try:
            with closing(self._connect()) as connection:
                deadline = time.monotonic() + 2
                connection.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)
                return apc_snapshot(connection, query)
        except APCError as exc:
            raise DashboardQueryError(str(exc)) from None

    def snapshot(
        self,
        query: dict[str, list[str]],
        metrics: Metrics,
        readiness: Callable[[], tuple[bool, dict[str, Any]]],
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        scope = _one(query, "scope") or "window"
        if scope not in {"window", "all", "empty"}:
            raise DashboardQueryError("scope must be window, all, or empty")
        terminal_ids = _terminal_ids(query)
        selection = _one(query, "selection")
        if selection not in {"", "none"} or (selection and terminal_ids):
            raise DashboardQueryError("selection must be none without terminal_id")
        activity_requested = _one(query, "activity")
        if activity_requested not in {"", "1"}:
            raise DashboardQueryError("activity must be 1")
        active_min = _one(query, "active_min")
        if active_min and (active_min not in {"1", "2", "3"} or not activity_requested
                           or scope != "window" or _one(query, "from") or _one(query, "to")
                           or _one(query, "before_id")):
            raise DashboardQueryError("active_min requires activity=1, 1/2/3, and no bounds or cursor")
        playback_scope = _one(query, "playback") or None
        if playback_scope not in {None, "all", "window"}:
            raise DashboardQueryError("playback must be all or window")
        fleet_scope = _one(query, "fleet")
        if fleet_scope not in {"", "all"}:
            raise DashboardQueryError("fleet must be all")

        if scope in {"all", "empty"}:
            from_time = to_time = None
        else:
            from_value = _one(query, "from")
            to_value = _one(query, "to")
            from_time = (
                _parse_time(from_value, "from")
                if from_value
                else current - timedelta(hours=self.config.default_history_hours)
            )
            to_time = _parse_time(to_value, "to") if to_value else current
            if from_time >= to_time:
                raise DashboardQueryError("from must be earlier than to")
            if to_time - from_time > timedelta(days=31):
                raise DashboardQueryError("time range cannot exceed 31 days; use all retained data")

        limit_value = _one(query, "limit")
        try:
            limit = int(limit_value) if limit_value else min(200, self.config.max_locations)
        except ValueError as exc:
            raise DashboardQueryError("limit must be an integer") from exc
        if not 1 <= limit <= self.config.max_locations:
            raise DashboardQueryError(
                f"limit must be between 1 and {self.config.max_locations}"
            )
        before_value = _one(query, "before_id")
        try:
            before_id = int(before_value) if before_value else None
        except ValueError as exc:
            raise DashboardQueryError("before_id must be an integer") from exc
        if before_id is not None and before_id <= 0:
            raise DashboardQueryError("before_id must be positive")

        with closing(self._connect()) as connection:
            terminals = self._terminals(connection)
            known_terminal_ids = {item["terminal_id"] for item in terminals}
            if any(terminal_id not in known_terminal_ids for terminal_id in terminal_ids):
                raise DashboardQueryError("terminal_id is not present in dashboard data")
            selected_ids = [] if selection else terminal_ids or sorted(known_terminal_ids)
            activity = None
            if activity_requested:
                received = self._activity_counts(connection, selected_ids, current)
                resolution = self._active_period(received["bins"], int(active_min), current) if active_min else None
                if resolution:
                    scope = "window" if resolution["matched"] else "empty"
                    from_time = _parse_time(resolution["from"], "from") if resolution["matched"] else None
                    to_time = _parse_time(resolution["to"], "to") if resolution["matched"] else None
                gps = self._activity_counts(
                    connection, selected_ids if scope != "empty" or playback_scope == "all" else [], current,
                    gps=True,
                    from_time=from_time if playback_scope != "all" else None,
                    to_time=to_time if playback_scope != "all" else None,
                )
                activity = {
                    "as_of": _format_time(current),
                    "bucket_seconds": ACTIVITY_SECONDS,
                    "basis": "distinct selected terminals with positioned, nonzero coordinates and reported speed > 0",
                    "receive": self._activity_series(received, current, "received_at"),
                    "playback": self._activity_series(gps, current, "corrected_gps_time"),
                    "resolved": resolution,
                }
            # An empty history is explicit; it never falls through to the all-terminal/all-time defaults.
            live_ids = terminal_ids if not selection else [""]
            history_ids = live_ids if scope != "empty" else [""]
            playback = None
            if playback_scope:
                playback = self._playback(
                    connection,
                    selected_ids if scope != "empty" or playback_scope == "all" else [],
                    from_time if playback_scope == "window" else None,
                    to_time if playback_scope == "window" else None,
                    current,
                    playback_scope,
                )
            counts = self._counts(connection, history_ids, from_time, to_time)
            locations, pagination = self._locations(
                connection,
                history_ids,
                from_time,
                to_time,
                limit,
                current,
                before_id,
            )
            trails = build_route_trails(
                locations, gap_seconds=self.config.route_gap_seconds
            )
            latest_observed, latest_valid = self._latest_locations(
                connection, live_ids, current
            )
            device_activity = self._device_activity(connection, live_ids)
            observed_buses = None
            if fleet_scope:
                observed_buses = self._bus_status(connection, terminals, [], current)
                selected = set(terminal_ids)
                bus_status = [
                    item for item in observed_buses
                    if not selection and (not selected or item["terminal_id"] in selected)
                ]
            else:
                bus_status = self._bus_status(connection, terminals, live_ids, current)
            device_details = self._device_details(connection, terminals, live_ids)
            message_breakdown = self._message_breakdown(
                connection, history_ids, from_time, to_time
            )

        ready, ready_detail = readiness()
        metrics_snapshot = metrics.snapshot()
        connections = {
            "active": int(_metric_total(metrics_snapshot, "gauges", "active_connections")),
            "opened_since_start": int(
                _metric_total(metrics_snapshot, "counters", "connections_total")
            ),
            "rejected_since_start": int(
                _metric_total(metrics_snapshot, "counters", "connections_rejected_total")
            ),
            "closed_since_start": int(
                _metric_total(metrics_snapshot, "counters", "connections_closed_total")
            ),
            "scope": "current_process",
        }
        return _identity_metadata({
            "generated_at": _format_time(current),
            "server": {
                "ready": bool(ready),
                "database": ready_detail.get("database", "unknown"),
                "listeners": ready_detail.get("listeners", []),
                "configured_devices": int(
                    _metric_total(metrics_snapshot, "gauges", "configured_devices")
                ),
            },
            "filters": {
                "scope": scope,
                "terminal_id": terminal_ids[0] if len(terminal_ids) == 1 else None,
                "terminal_ids": terminal_ids,
                "from": _format_time(from_time) if from_time else None,
                "to": _format_time(to_time) if to_time else None,
                "limit": limit,
                "before_id": before_id,
            },
            "terminals": terminals,
            "device_activity": device_activity,
            "bus_status": bus_status,
            **({"observed_buses": observed_buses} if fleet_scope else {}),
            "device_details": device_details,
            "message_breakdown": message_breakdown,
            "counts": counts,
            "connections": connections,
            "latest_observed_location": latest_observed,
            "latest_valid_location": latest_valid,
            "locations": locations,
            "trails": trails,
            "pagination": pagination,
            **({"playback": playback} if playback_scope else {}),
            **({"activity": activity} if activity_requested else {}),
            "map": {
                "tile_url": self.config.tile_url,
                "tile_attribution": self.config.tile_attribution,
                "tile_attribution_url": self.config.tile_attribution_url,
                "external_tiles_enabled": bool(self.config.tile_url),
            },
            "thresholds": {
                "stale_after_seconds": self.config.stale_after_seconds,
                "clock_skew_seconds": self.config.clock_skew_seconds,
                "route_gap_seconds": self.config.route_gap_seconds,
            },
        })

    def _activity_counts(
        self, connection: sqlite3.Connection, terminal_ids: list[str], now: datetime,
        *, gps: bool = False, from_time: datetime | None = None, to_time: datetime | None = None,
    ) -> dict[str, Any]:
        """Scan accepted logical locations, never a report page or inferred trail speed."""
        if len(terminal_ids) > 50:
            raise DashboardQueryError("select at most 50 buses for activity")
        bins: dict[int, set[str]] = {}
        first = None
        if not terminal_ids:
            return {"bins": bins, "first": first}
        placeholders = ", ".join("?" for _ in terminal_ids)
        rows = connection.execute(
            f"""SELECT terminal_id, first_received_at, gps_time, speed_kph, status,
                       latitude, longitude, parsed_json
                FROM dashboard_locations WHERE terminal_id IN ({placeholders})""", terminal_ids,
        )
        for row in rows:
            try:
                received = _parse_time(row["first_received_at"], "received_at")
                reported = _parse_time(row["gps_time"], "gps_time") - timedelta(
                    minutes=self.config.gps_utc_offsets.get(_wire_terminal(row["terminal_id"]), 0))
                if received > now or reported > now:
                    continue
                if gps and ((from_time and (received < from_time or reported < from_time))
                            or (to_time and (received > to_time or reported > to_time))):
                    continue
                time = reported if gps else received
                first = time if first is None else min(first, time)
                speed, lat, lon = row["speed_kph"], row["latitude"], row["longitude"]
                parsed = json.loads(row["parsed_json"])
                if (not all(isinstance(value, (float, int)) and math.isfinite(value)
                            for value in (speed, lat, lon))
                        or speed <= 0 or abs(lat) > 90 or abs(lon) > 180 or (lat == 0 and lon == 0)
                        or not (row["status"] & 2) or parsed.get("positioned") is not True):
                    continue
            except (ValueError, TypeError, OverflowError, AttributeError):
                continue
            bucket = math.floor(time.timestamp() / ACTIVITY_SECONDS) * ACTIVITY_SECONDS
            bins.setdefault(bucket, set()).add(row["terminal_id"])
        return {"bins": bins, "first": first}

    @staticmethod
    def _activity_series(counts: dict[str, Any], now: datetime, clock: str) -> dict[str, Any]:
        keys = sorted(counts["bins"])
        truncated = len(keys) > ACTIVITY_MAX_BINS
        keys = keys[-ACTIVITY_MAX_BINS:]
        at = lambda seconds: _format_time(datetime.fromtimestamp(seconds, timezone.utc))
        return {
            "clock": clock, "truncated": truncated,
            "from": _format_time(counts["first"]) if counts["first"] else None,
            "to": _format_time(now),
            # Sparse omitted bins are zero only inside coverage. Earlier truncated bins are unknown.
            "coverage_from": at(keys[0]) if truncated else None,
            "coverage_to": _format_time(now),
            "bins": [[at(key), len(counts["bins"][key])] for key in keys],
        }

    @staticmethod
    def _active_period(bins: dict[int, set[str]], minimum: int, now: datetime) -> dict[str, Any]:
        qualifying = sorted(key for key, buses in bins.items() if len(buses) >= minimum)
        result = {"minimum_buses": minimum, "matched": bool(qualifying), "clamped": False,
                  "from": None, "to": None, "end_exclusive": None, "run_from": None}
        if not qualifying:
            return result
        end = qualifying[-1] + ACTIVITY_SECONDS
        start = qualifying[-1]
        for key in reversed(qualifying[:-1]):
            if key != start - ACTIVITY_SECONDS:
                break
            start = key
        at = lambda seconds: _format_time(datetime.fromtimestamp(seconds, timezone.utc))
        lower = max(start, end - 31 * 86400)
        # Pin an ongoing bucket to this snapshot, with a 1 ms request for a lone boundary instant.
        upper = min(end - .001, max(now.timestamp(), lower + .001))
        result.update({
            "from": at(lower), "to": at(upper),
            "end_exclusive": at(end), "run_from": at(start), "clamped": lower != start,
            "partial_last_bucket": end > now.timestamp(),
        })
        return result

    def _connect(self) -> sqlite3.Connection:
        resolved = Path(self.database_path).resolve().as_posix()
        uri = f"file:{quote(resolved, safe='/:')}?mode=ro"
        connection = sqlite3.connect(uri, uri=True, timeout=2.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout=2000")
        connection.create_function("bus_identity", 2, bus_identity, deterministic=True)
        connection.create_function(
            "location_key", 2,
            lambda terminal, body: location_event_identity(terminal, body, parse_location(body))[0],
            deterministic=True)
        zero_ids = ",".join("'" + terminal + "'" for terminal in ZERO_TERMINALS)
        columns = [row["name"] for row in connection.execute("PRAGMA main.table_info(raw_frames)")]
        projection = [
            "bus_identity(r.terminal_id,r.peer_ip) AS terminal_id" if name == "terminal_id" else
            """CASE WHEN r.message_id=512 AND r.accepted=1
                THEN EXISTS (
                    SELECT 1 FROM main.raw_frames AS earlier
                    WHERE earlier.event_key IN (
                        r.event_key, location_key(r.terminal_id,r.body),
                        location_key(bus_identity(r.terminal_id,r.peer_ip),r.body)
                    ) AND earlier.id<r.id AND earlier.accepted=1 AND earlier.message_id=512
                    AND earlier.body=r.body
                    AND bus_identity(earlier.terminal_id,earlier.peer_ip)=bus_identity(r.terminal_id,r.peer_ip)
                ) ELSE r.duplicate END AS duplicate""" if name == "duplicate" else f'r."{name}"'
            for name in columns
        ]
        # Separate branches retain indexed terminal lookups for the ordinary fleet.
        # These connection-local views never alter persisted evidence or the schema.
        connection.execute(f"""
            CREATE TEMP VIEW dashboard_frames AS
            SELECT * FROM main.raw_frames
            WHERE terminal_id NOT IN ({zero_ids}) OR terminal_id IS NULL
            UNION ALL
            SELECT {','.join(projection)} FROM main.raw_frames AS r WHERE r.terminal_id IN ({zero_ids})
        """)
        connection.executescript(f"""
            CREATE TEMP VIEW dashboard_locations AS
            SELECT terminal_id,gps_time,first_received_at,raw_frame_id,latitude,longitude,
                   speed_kph,direction_degrees,alarm,status,parsed_json
            FROM main.locations WHERE terminal_id NOT IN ({zero_ids})
            UNION ALL
            SELECT terminal_id,json_extract(parsed_json,'$.gps_time'),received_at,id,
                   json_extract(parsed_json,'$.latitude'),json_extract(parsed_json,'$.longitude'),
                   json_extract(parsed_json,'$.speed_kph'),json_extract(parsed_json,'$.direction_degrees'),
                   json_extract(parsed_json,'$.alarm'),json_extract(parsed_json,'$.status'),parsed_json
            FROM (
                SELECT bus_identity(r.terminal_id,r.peer_ip) AS terminal_id,r.received_at,
                       r.id,m.parsed_json,
                       ROW_NUMBER() OVER (
                           PARTITION BY bus_identity(r.terminal_id,r.peer_ip),r.body ORDER BY r.id
                       ) AS source_occurrence
                FROM main.raw_frames AS r JOIN main.messages AS m ON m.raw_frame_id=r.id
                WHERE r.terminal_id IN ({zero_ids}) AND r.message_id=512 AND r.accepted=1
            ) WHERE source_occurrence=1;
        """)
        connection.execute("PRAGMA query_only=ON")
        return connection

    def can_snapshot(
        self, query: dict[str, list[str]], *, now: datetime | None = None,
    ) -> dict[str, Any]:
        allowed = {"scope", "hours", "from", "to", "terminal_id", "outcome", "limit", "before_id", "signals",
                   "history", "history_before_id", "series", "selection", "activity", "active_min", "fleet", "decoder"}
        if set(query) - allowed:
            raise DashboardQueryError("unknown CAN query parameter")
        signals = _one(query, "signals")
        if signals not in {"", "0", "1"}:
            raise DashboardQueryError("signals must be 0 or 1")
        history = _one(query, "history")
        if history not in {"", "0", "1"} or (history == "1" and signals != "1"):
            raise DashboardQueryError("history must be 0 or 1 and requires signals=1")
        decoder = _one(query, "decoder") or "j1939"
        if decoder not in {"j1939", "vidya-v1"}:
            raise DashboardQueryError("decoder must be j1939 or vidya-v1")
        history_limit = 100 if decoder == "vidya-v1" else 500
        series = _one(query, "series")
        if series not in {"", "0", "1"} or (series == "1" and history != "1"):
            raise DashboardQueryError("series must be 0 or 1 and requires history=1")
        current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        scope = _one(query, "scope") or "window"
        if scope not in {"window", "all", "empty"}:
            raise DashboardQueryError("scope must be window, all, or empty")
        terminal_ids = _terminal_ids(query)
        selection = _one(query, "selection")
        if selection not in {"", "none"} or (selection and terminal_ids):
            raise DashboardQueryError("selection must be none without terminal_id")
        fleet = _one(query, "fleet")
        if fleet not in {"", "all"}:
            raise DashboardQueryError("fleet must be all")
        activity_requested = _one(query, "activity")
        if activity_requested not in {"", "1"}:
            raise DashboardQueryError("activity must be 1")
        active_min = _one(query, "active_min")
        if active_min and (active_min not in {"1", "2", "3"} or not activity_requested
                           or scope != "window" or any(_one(query, field) for field in
                               ("from", "to", "hours", "before_id", "history_before_id"))):
            raise DashboardQueryError("active_min requires activity=1, 1/2/3, and no bounds or cursor")
        outcome = _one(query, "outcome") or "all"
        if outcome not in {"all", "accepted", "rejected"}:
            raise DashboardQueryError("outcome must be all, accepted, or rejected")
        hours = _one(query, "hours")
        start_value, end_value = _one(query, "from"), _one(query, "to")
        if hours and (hours not in {"0.25", "1", "6", "24", "168", "720"} or start_value or end_value):
            raise DashboardQueryError("hours must be 0.25, 1, 6, 24, 168, or 720 without explicit bounds")
        if scope in {"all", "empty"} and (hours or start_value or end_value):
            raise DashboardQueryError("all retained and empty scopes do not take time bounds")
        start = end = None
        if scope == "window":
            try:
                end = _parse_time(end_value, "to") if end_value else current
                start = _parse_time(start_value, "from") if start_value else end - timedelta(hours=float(hours or "24"))
            except OverflowError as exc:
                raise DashboardQueryError("CAN time bounds are outside the supported date range") from exc
            if not start < end or end - start > timedelta(days=31):
                raise DashboardQueryError("CAN time range must be ordered and at most 31 days")
        try:
            limit = int(_one(query, "limit") or "20")
            before = int(_one(query, "before_id")) if _one(query, "before_id") else None
            history_before = int(_one(query, "history_before_id")) if _one(query, "history_before_id") else None
        except ValueError as exc:
            raise DashboardQueryError("limit and before_id must be integers") from exc
        if not 1 <= limit <= 50:
            raise DashboardQueryError("CAN limit must be between 1 and 50 uploads")
        if before is not None and not 1 <= before <= 9223372036854775807:
            raise DashboardQueryError("before_id must be a positive signed 64-bit integer")
        if history_before is not None and (history != "1" or not 1 <= history_before <= 9223372036854775807):
            raise DashboardQueryError("history_before_id requires history=1 and a positive signed 64-bit integer")
        clauses, parameters = ["message_id = 1797"], []
        if terminal_ids:
            clauses.append("terminal_id IN (" + ",".join("?" for _ in terminal_ids) + ")")
            parameters.extend(terminal_ids)
        if outcome != "all":
            clauses.append("accepted = ?")
            parameters.append(int(outcome == "accepted"))
        activity = None
        observed_buses = []
        with closing(self._connect()) as connection:
            deadline = time.monotonic() + 2
            connection.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)
            connection.execute("BEGIN")
            inventory = connection.execute(
                """SELECT terminal_id,
                          SUM(CASE WHEN message_id=1797 THEN 1 ELSE 0 END) AS upload_count,
                          MAX(CASE WHEN message_id=1797 THEN received_at END) AS last_can_received_at
                   FROM dashboard_frames WHERE terminal_id IS NOT NULL
                   GROUP BY terminal_id ORDER BY terminal_id LIMIT 101"""
            ).fetchall()
            if fleet:
                observed_buses = self._can_bus_status(connection, [row["terminal_id"] for row in inventory[:100]], current)
            if activity_requested:
                selected_ids = [] if selection else terminal_ids or [row["terminal_id"] for row in inventory]
                received = self._activity_counts(connection, selected_ids, current)
                resolution = self._active_period(received["bins"], int(active_min), current) if active_min else None
                if resolution:
                    scope = "window" if resolution["matched"] else "empty"
                    start = _parse_time(resolution["from"], "from") if resolution["matched"] else None
                    end = _parse_time(resolution["to"], "to") if resolution["matched"] else None
                activity = {
                    "as_of": _format_time(current), "bucket_seconds": ACTIVITY_SECONDS,
                    "basis": "location reports: distinct selected terminals with positioned, nonzero coordinates and reported speed > 0",
                    "receive": self._activity_series(received, current, "received_at"),
                    "resolved": resolution,
                }
            if selection or scope == "empty":
                clauses.append("0")
            if start is not None and end is not None:
                # Historical rows can use either Z or +00:00; compare instants, not suffixes.
                clauses.append("julianday(received_at) BETWEEN julianday(?) AND julianday(?)")
                parameters.extend((_database_time(start), _database_time(end)))
            where = " AND ".join(clauses)
            totals = connection.execute(
                f"""SELECT COUNT(*) AS received, COALESCE(SUM(accepted),0) AS accepted,
                           MAX(received_at) AS last_received_at FROM dashboard_frames WHERE {where}""",
                parameters,
            ).fetchone()
            cursor_clause = " AND id < ?" if before is not None else ""
            rows = connection.execute(
                f"""SELECT id, received_at, terminal_id, serial, protocol_edition,
                           accepted, valid, error_code,
                           CASE WHEN length(raw) <= 2100 THEN raw END AS raw
                    FROM dashboard_frames WHERE {where}{cursor_clause} ORDER BY id DESC LIMIT ?""",
                [*parameters, *([before] if before is not None else []), limit + 1],
            ).fetchall()
            history_rows = []
            if history == "1":
                history_cursor = " AND id < ?" if history_before is not None else ""
                history_rows = connection.execute(
                    f"""SELECT id, received_at, terminal_id, serial, protocol_edition,
                               accepted, valid, error_code,
                               CASE WHEN length(raw) <= 2100 THEN raw END AS raw
                        FROM dashboard_frames WHERE {where}{history_cursor} ORDER BY id DESC LIMIT ?""",
                    [*parameters, *([history_before] if history_before is not None else []), history_limit + 1],
                ).fetchall()
        uploads = []
        history_readings: dict[tuple, dict[str, Any]] = {}
        history_series: dict[tuple, dict[str, Any]] = {}
        historical_errors = 0
        for position, row in enumerate([*rows[:limit], *history_rows[:history_limit]]):
            entry = {
                "raw_frame_id": row["id"], "received_at": row["received_at"],
                "terminal_id": row["terminal_id"], "serial": row["serial"],
                "protocol_edition": row["protocol_edition"],
                "accepted": bool(row["accepted"]), "valid": bool(row["valid"]),
                "error_code": row["error_code"], "decoded": None, "decode_error": None,
            }
            try:
                if not row["valid"] or row["raw"] is None:
                    raise ProtocolError("invalid_envelope", "retained envelope is invalid or oversized")
                message = parse_frame(row["raw"])
                if message.header.message_id != 0x0705 or message.header.terminal_id != _wire_terminal(row["terminal_id"]):
                    raise ProtocolError("envelope_mismatch", "stored envelope does not match CAN inventory")
                if message.header.encryption:
                    raise ProtocolError("application_encryption_unsupported", "encrypted CAN upload")
                if message.header.subpackaged:
                    raise ProtocolError("subpackaging_unsupported", "subpackaged CAN upload")
                entry["decoded"] = parse_can_upload(message.body, message.header)
            except ProtocolError as exc:
                entry["decode_error"] = exc.kind
            if signals == "1":
                entry["readings"] = can_readings(entry, decoder)
            if position < min(limit, len(rows)):
                uploads.append(entry)
            else:
                historical_errors += entry["decode_error"] is not None
                for reading in reversed(entry["readings"]):
                    identity = (entry["terminal_id"], reading["channel"], reading["source_address"],
                                reading["destination_address"], reading["pgn"],
                                reading.get("signal_id", reading["spn"]))
                    if series == "1":
                        group = history_series.setdefault(identity, {
                            "terminal_id": entry["terminal_id"], "reading": reading, "points": [],
                        })
                        group["points"].append([
                            entry["raw_frame_id"], reading["record_index"], entry["received_at"],
                            reading["value"], reading["status"], entry["accepted"],
                        ])
                    if identity not in history_readings:
                        history_readings[identity] = {
                            "reading": reading,
                            "upload": {key: entry[key] for key in
                                       ("raw_frame_id", "terminal_id", "received_at", "accepted")},
                        }
        has_more = len(rows) > limit
        result = {
            "generated_at": _format_time(current),
            "filters": {
                "scope": scope, "terminal_ids": terminal_ids, "outcome": outcome,
                "from": _format_time(start) if start is not None else None,
                "to": _format_time(end) if end is not None else None,
            },
            "terminals": [dict(row) for row in inventory[:100]],
            "terminals_truncated": len(inventory) > 100,
            "counts": {
                "received": totals["received"], "accepted": totals["accepted"],
                "rejected": totals["received"] - totals["accepted"],
                "last_received_at": totals["last_received_at"],
            },
            "uploads": uploads,
            "pagination": {
                "limit": limit, "has_more": has_more,
                "next_before_id": uploads[-1]["raw_frame_id"] if has_more else None,
            },
        }
        if history == "1":
            result["history"] = {
                "readings": list(history_readings.values()),
                "scanned_uploads": min(len(history_rows), history_limit),
                "decode_errors": historical_errors,
                "has_more": len(history_rows) > history_limit,
                "next_before_id": history_rows[history_limit - 1]["id"] if len(history_rows) > history_limit else None,
            }
            if series == "1":
                result["history"]["series"] = list(history_series.values())
        if fleet:
            result["observed_buses"] = observed_buses
        if activity_requested:
            result["activity"] = activity
        if selection:
            result["filters"]["selection"] = "none"
        if decoder == "vidya-v1":
            result["filters"]["decoder"] = decoder
        return _identity_metadata(result)

    def event_log(self, query: dict[str, list[str]]) -> dict[str, Any]:
        """Return a bounded, sanitized raw-format ingestion event stream."""
        terminal_ids = _terminal_ids(query)
        status = _one(query, "status") or "all"
        if status not in {"all", "accepted", "rejected"}:
            raise DashboardQueryError("status must be all, accepted, or rejected")
        limit_value = _one(query, "limit")
        before_value = _one(query, "before_id")
        try:
            limit = int(limit_value) if limit_value else 100
            before_id = int(before_value) if before_value else None
        except ValueError as exc:
            raise DashboardQueryError("limit and before_id must be integers") from exc
        if not 1 <= limit <= 500:
            raise DashboardQueryError("limit must be between 1 and 500")
        if before_id is not None and before_id <= 0:
            raise DashboardQueryError("before_id must be positive")

        clauses = ["1 = 1"]
        parameters: list[Any] = []
        if terminal_ids:
            placeholders = ", ".join("?" for _ in terminal_ids)
            clauses.append(f"rf.terminal_id IN ({placeholders})")
            parameters.extend(terminal_ids)
        if status == "accepted":
            clauses.append("rf.accepted = 1")
        elif status == "rejected":
            clauses.append("rf.accepted = 0")
        if before_id is not None:
            clauses.append("rf.id < ?")
            parameters.append(before_id)
        parameters.append(limit + 1)

        with closing(self._connect()) as connection:
            rows = connection.execute(
                f"""
                SELECT rf.id, rf.received_at, rf.listener, rf.terminal_id,
                       rf.message_id, rf.serial, rf.protocol_edition,
                       rf.checksum_ok, rf.valid, rf.accepted, rf.duplicate,
                       rf.error_code, m.name
                FROM dashboard_frames AS rf
                LEFT JOIN messages AS m ON m.raw_frame_id = rf.id
                WHERE {' AND '.join(clauses)}
                ORDER BY rf.id DESC
                LIMIT ?
                """,
                parameters,
            ).fetchall()

        has_older = len(rows) > limit
        visible_rows = rows[:limit]
        entries = [
            {
                "id": int(row["id"]),
                "received_at": row["received_at"],
                "listener": row["listener"],
                "terminal_id": row["terminal_id"],
                "message_id": (
                    f"0x{int(row['message_id']):04X}"
                    if row["message_id"] is not None
                    else None
                ),
                "message_name": row["name"],
                "serial": row["serial"],
                "protocol_edition": row["protocol_edition"],
                "checksum_ok": (
                    bool(row["checksum_ok"])
                    if row["checksum_ok"] is not None
                    else None
                ),
                "valid": bool(row["valid"]),
                "accepted": bool(row["accepted"]),
                "duplicate": bool(row["duplicate"]),
                "error_code": row["error_code"],
            }
            for row in visible_rows
        ]
        return _identity_metadata({
            "entries": entries,
            "filters": {
                "terminal_id": terminal_ids[0] if len(terminal_ids) == 1 else None,
                "terminal_ids": terminal_ids,
                "status": status,
                "limit": limit,
            },
            "pagination": {
                "has_older": has_older,
                "next_before_id": entries[-1]["id"] if has_older and entries else None,
            },
            "redacted_fields": [
                "raw_frame",
                "message_body",
                "parsed_payload",
                "authentication_material",
                "peer_port_and_nonzero_terminal_peer_address",
                "error_detail",
            ],
        })

    @staticmethod
    def _terminals(connection: sqlite3.Connection) -> list[dict[str, Any]]:
        rows = connection.execute(
            """
            SELECT terminal_id, MAX(received_at) AS last_received_at,
                   SUM(accepted) AS accepted_frames,
                   SUM(CASE WHEN accepted = 0 THEN 1 ELSE 0 END) AS rejected_frames
            FROM dashboard_frames
            WHERE terminal_id IS NOT NULL
            GROUP BY terminal_id
            ORDER BY terminal_id
            """
        ).fetchall()
        return [
            {
                "terminal_id": row["terminal_id"],
                "last_received_at": row["last_received_at"],
                "accepted_frames": int(row["accepted_frames"] or 0),
                "rejected_frames": int(row["rejected_frames"] or 0),
            }
            for row in rows
        ]

    @staticmethod
    def _where(
        terminal_ids: list[str],
        from_time: datetime | None = None,
        to_time: datetime | None = None,
        *,
        time_column: str = "received_at",
    ) -> tuple[str, list[Any]]:
        clauses: list[str] = []
        parameters: list[Any] = []
        if terminal_ids:
            placeholders = ", ".join("?" for _ in terminal_ids)
            clauses.append(f"terminal_id IN ({placeholders})")
            parameters.extend(terminal_ids)
        if from_time:
            clauses.append(f"{time_column} >= ?")
            parameters.append(_database_time(from_time))
        if to_time:
            clauses.append(f"{time_column} <= ?")
            parameters.append(_database_time(to_time))
        return (" AND ".join(clauses) or "1 = 1"), parameters

    def _counts(
        self,
        connection: sqlite3.Connection,
        terminal_ids: list[str],
        from_time: datetime | None,
        to_time: datetime | None,
    ) -> dict[str, Any]:
        where, parameters = self._where(terminal_ids, from_time, to_time)
        row = connection.execute(
            f"""
            SELECT COUNT(*) AS received,
                   SUM(CASE WHEN accepted = 1 THEN 1 ELSE 0 END) AS accepted,
                   SUM(CASE WHEN accepted = 0 THEN 1 ELSE 0 END) AS rejected,
                   SUM(CASE WHEN duplicate = 1 THEN 1 ELSE 0 END) AS duplicates,
                   SUM(CASE WHEN message_id = 0x0102 THEN 1 ELSE 0 END) AS auth_attempts,
                   SUM(CASE WHEN message_id = 0x0102 AND accepted = 1 THEN 1 ELSE 0 END) AS auth_successes,
                   SUM(CASE WHEN message_id = 0x0102 AND accepted = 0 THEN 1 ELSE 0 END) AS auth_failures,
                   SUM(CASE WHEN message_id = 0x0002 AND accepted = 1 THEN 1 ELSE 0 END) AS heartbeats,
                   SUM(CASE WHEN message_id = 0x0100 AND accepted = 1 THEN 1 ELSE 0 END) AS registrations,
                   MAX(received_at) AS last_received_at
            FROM dashboard_frames WHERE {where}
            """,
            parameters,
        ).fetchone()
        location_where, location_parameters = self._where(
            terminal_ids, from_time, to_time, time_column="first_received_at"
        )
        conflict_row = connection.execute(
            f"""
            SELECT COALESCE(SUM(conflict_count), 0) AS conflicts FROM (
                SELECT COUNT(*) - 1 AS conflict_count
                FROM dashboard_locations
                WHERE {location_where}
                GROUP BY terminal_id, gps_time
                HAVING COUNT(*) > 1
            )
            """,
            location_parameters,
        ).fetchone()
        location_count_row = connection.execute(
            f"SELECT COUNT(*) AS count FROM dashboard_locations WHERE {location_where}",
            location_parameters,
        ).fetchone()
        reasons = connection.execute(
            f"""
            SELECT COALESCE(error_code, 'unspecified') AS reason, COUNT(*) AS count
            FROM dashboard_frames
            WHERE {where} AND accepted = 0
            GROUP BY COALESCE(error_code, 'unspecified')
            ORDER BY count DESC, reason
            LIMIT 20
            """,
            parameters,
        ).fetchall()
        integer_fields = (
            "received",
            "accepted",
            "rejected",
            "duplicates",
            "auth_attempts",
            "auth_successes",
            "auth_failures",
            "heartbeats",
            "registrations",
        )
        result = {name: int(row[name] or 0) for name in integer_fields}
        result["timestamp_conflicts"] = int(conflict_row["conflicts"] or 0)
        result["locations"] = int(location_count_row["count"] or 0)
        result["last_received_at"] = row["last_received_at"]
        result["rejection_reasons"] = [
            {"reason": item["reason"], "count": int(item["count"])} for item in reasons
        ]
        return result

    def _locations(
        self,
        connection: sqlite3.Connection,
        terminal_ids: list[str],
        from_time: datetime | None,
        to_time: datetime | None,
        limit: int,
        now: datetime,
        before_id: int | None,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        terminal_clause = "1 = 1"
        parameters: list[Any] = []
        if terminal_ids:
            placeholders = ", ".join("?" for _ in terminal_ids)
            terminal_clause = f"terminal_id IN ({placeholders})"
            parameters.extend(terminal_ids)
        page_clauses: list[str] = []
        if from_time:
            page_clauses.append("first_received_at >= ?")
            parameters.append(_database_time(from_time))
        if to_time:
            page_clauses.append("first_received_at <= ?")
            parameters.append(_database_time(to_time))
        if before_id:
            page_clauses.append("raw_frame_id < ?")
            parameters.append(before_id)
        page_where = " AND ".join(page_clauses) or "1 = 1"
        parameters.append(limit + 1)
        rows = connection.execute(
            f"""
            WITH ordered AS (
                SELECT terminal_id, gps_time, first_received_at, raw_frame_id,
                       latitude, longitude, speed_kph, direction_degrees,
                       alarm, status, parsed_json,
                       LAG(gps_time) OVER (
                           PARTITION BY terminal_id
                           ORDER BY first_received_at, raw_frame_id
                       ) AS previous_gps_time
                FROM dashboard_locations
                WHERE {terminal_clause}
            )
            SELECT * FROM ordered
            WHERE {page_where}
            ORDER BY raw_frame_id DESC
            LIMIT ?
            """,
            parameters,
        ).fetchall()
        has_more = len(rows) > limit
        page_rows = rows[:limit]
        locations = [self._safe_location(row, now) for row in page_rows]
        next_before_id = int(page_rows[-1]["raw_frame_id"]) if has_more else None
        return locations, {
            "has_more": has_more,
            "next_before_id": next_before_id,
            "page_count": len(locations),
        }

    def _playback(
        self,
        connection: sqlite3.Connection,
        terminal_ids: list[str],
        from_time: datetime | None,
        to_time: datetime | None,
        now: datetime,
        scope: str,
    ) -> dict[str, Any]:
        if len(terminal_ids) > 50:
            raise DashboardQueryError("select at most 50 buses for playback")
        per_bus_limit = min(200, self.config.max_locations)
        locations = []
        buses = []
        for terminal_id in terminal_ids:
            rows, page = self._locations(
                connection, [terminal_id], from_time, to_time, per_bus_limit, now, None
            )
            locations.extend(rows)
            buses.append({
                "terminal_id": terminal_id,
                "loaded_reports": len(rows),
                "has_more": page["has_more"],
            })
        return {
            "scope": scope,
            "from": _format_time(from_time) if from_time else None,
            "to": _format_time(to_time) if to_time else None,
            "per_bus_limit": per_bus_limit,
            "buses": buses,
            "locations": locations,
            "trails": build_route_trails(
                locations, gap_seconds=self.config.route_gap_seconds
            ),
        }

    def _latest_locations(
        self,
        connection: sqlite3.Connection,
        terminal_ids: list[str],
        now: datetime,
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        where, parameters = self._where(terminal_ids)
        latest_query = f"""
            WITH ordered AS (
                SELECT terminal_id, gps_time, first_received_at, raw_frame_id,
                       latitude, longitude, speed_kph, direction_degrees,
                       alarm, status, parsed_json,
                       LAG(gps_time) OVER (
                           PARTITION BY terminal_id
                           ORDER BY first_received_at, raw_frame_id
                       ) AS previous_gps_time
                FROM dashboard_locations
                WHERE {where}
            )
            SELECT * FROM ordered
            {{predicate}}
            ORDER BY first_received_at DESC, raw_frame_id DESC
            LIMIT 1
        """
        observed_row = connection.execute(
            latest_query.format(predicate=""), parameters
        ).fetchone()
        valid_row = connection.execute(
            latest_query.format(
                predicate="WHERE (status & 2) = 2 AND NOT (latitude = 0 AND longitude = 0)"
            ),
            parameters,
        ).fetchone()
        latest_observed = self._safe_location(observed_row, now) if observed_row else None
        latest_valid = self._safe_location(valid_row, now) if valid_row else None
        return latest_observed, latest_valid

    @staticmethod
    def _device_activity(
        connection: sqlite3.Connection, terminal_ids: list[str]
    ) -> dict[str, str | None]:
        where, parameters = DashboardQueries._where(terminal_ids)
        row = connection.execute(
            f"""
            SELECT MAX(received_at) AS last_frame_at,
                   MAX(CASE WHEN accepted = 1 THEN received_at END) AS last_accepted_at,
                   MAX(CASE WHEN message_id = 0x0102 AND accepted = 1 THEN received_at END) AS last_authentication_at,
                   MAX(CASE WHEN message_id = 0x0002 AND accepted = 1 THEN received_at END) AS last_heartbeat_at,
                   MAX(CASE WHEN message_id = 0x0200 AND accepted = 1 THEN received_at END) AS last_location_at
            FROM dashboard_frames WHERE {where}
            """,
            parameters,
        ).fetchone()
        return {key: row[key] for key in row.keys()}

    def _bus_status(
        self,
        connection: sqlite3.Connection,
        terminals: list[dict[str, Any]],
        selected_terminal_ids: list[str],
        now: datetime,
    ) -> list[dict[str, Any]]:
        statuses = []
        selected = set(selected_terminal_ids)
        for terminal in terminals:
            terminal_id = terminal["terminal_id"]
            if selected and terminal_id not in selected:
                continue
            ping = connection.execute(
                """
                SELECT received_at, message_id, accepted, error_code
                FROM dashboard_frames
                WHERE terminal_id = ?
                ORDER BY received_at DESC, id DESC
                LIMIT 1
                """,
                (terminal_id,),
            ).fetchone()
            latest_observed, _latest_valid = self._latest_locations(
                connection, [terminal_id], now
            )
            statuses.append({
                "terminal_id": terminal_id,
                "last_ping": {
                    "received_at": ping["received_at"],
                    "message_id": (
                        f"0x{int(ping['message_id']):04X}"
                        if ping["message_id"] is not None else None
                    ),
                    "accepted": bool(ping["accepted"]),
                    "error_code": ping["error_code"],
                } if ping else None,
                "latest_location": latest_observed,
            })
        return statuses

    def _can_bus_status(
        self, connection: sqlite3.Connection, terminal_ids: list[str], now: datetime,
    ) -> list[dict[str, Any]]:
        """Keep CAN's bounded request from repeating full projected histories per bus."""
        if not terminal_ids:
            return []
        placeholders = ",".join("?" for _ in terminal_ids)
        pings = {
            row["terminal_id"]: row for row in connection.execute(
                f"""SELECT * FROM (
                    SELECT terminal_id,received_at,message_id,accepted,error_code,
                           ROW_NUMBER() OVER (
                               PARTITION BY terminal_id ORDER BY received_at DESC,id DESC
                           ) AS ordinal
                    FROM dashboard_frames WHERE terminal_id IN ({placeholders})
                ) WHERE ordinal=1""", terminal_ids)
        }
        latest = {
            row["raw_frame_id"]: row["previous_gps_time"] for row in connection.execute(
                f"""SELECT * FROM (
                    SELECT raw_frame_id,
                           LAG(gps_time) OVER (
                               PARTITION BY terminal_id ORDER BY first_received_at,raw_frame_id
                           ) AS previous_gps_time,
                           ROW_NUMBER() OVER (
                               PARTITION BY terminal_id ORDER BY first_received_at DESC,raw_frame_id DESC
                           ) AS ordinal
                    FROM dashboard_locations WHERE terminal_id IN ({placeholders})
                ) WHERE ordinal=1""", terminal_ids)
        }
        locations = {}
        if latest:
            ids = ",".join("?" for _ in latest)
            for row in connection.execute(
                f"SELECT * FROM dashboard_locations WHERE raw_frame_id IN ({ids})", list(latest)
            ):
                locations[row["terminal_id"]] = self._safe_location(
                    {**dict(row), "previous_gps_time": latest[row["raw_frame_id"]]}, now)
        statuses = []
        for terminal in terminal_ids:
            ping = pings.get(terminal)
            statuses.append({
                "terminal_id": terminal,
                "last_ping": {
                    "received_at": ping["received_at"],
                    "message_id": f"0x{int(ping['message_id']):04X}" if ping["message_id"] is not None else None,
                    "accepted": bool(ping["accepted"]), "error_code": ping["error_code"],
                } if ping else None,
                "latest_location": locations.get(terminal),
            })
        return statuses

    @staticmethod
    def _message_breakdown(
        connection: sqlite3.Connection,
        terminal_ids: list[str],
        from_time: datetime | None,
        to_time: datetime | None,
    ) -> list[dict[str, Any]]:
        where, parameters = DashboardQueries._where(
            terminal_ids, from_time, to_time, time_column="rf.received_at"
        )
        rows = connection.execute(
            f"""
            SELECT rf.message_id, m.name,
                   COUNT(*) AS received,
                   SUM(rf.accepted) AS accepted,
                   SUM(CASE WHEN rf.accepted = 0 THEN 1 ELSE 0 END) AS rejected,
                   MAX(rf.received_at) AS latest_received_at
            FROM dashboard_frames AS rf
            LEFT JOIN messages AS m ON m.raw_frame_id = rf.id
            WHERE {where}
            GROUP BY rf.message_id, m.name
            ORDER BY rf.message_id, m.name
            """,
            parameters,
        ).fetchall()
        return [
            {
                "message_id": f"0x{int(row['message_id']):04X}",
                "name": row["name"] or "unparsed",
                "received": int(row["received"] or 0),
                "accepted": int(row["accepted"] or 0),
                "rejected": int(row["rejected"] or 0),
                "latest_received_at": row["latest_received_at"],
            }
            for row in rows
        ]

    @staticmethod
    def _device_details(
        connection: sqlite3.Connection,
        terminals: list[dict[str, Any]],
        selected_terminal_ids: list[str],
    ) -> list[dict[str, Any]]:
        terminal_ids = (
            selected_terminal_ids
            if selected_terminal_ids
            else [item["terminal_id"] for item in terminals]
        )
        details: list[dict[str, Any]] = []
        for current_terminal in terminal_ids:
            registration_row = connection.execute(
                """
                SELECT m.parsed_json, rf.received_at
                FROM dashboard_frames AS rf
                JOIN messages AS m ON m.raw_frame_id = rf.id
                WHERE rf.terminal_id = ? AND rf.message_id = 0x0100
                  AND rf.accepted = 1
                ORDER BY rf.id DESC LIMIT 1
                """,
                (current_terminal,),
            ).fetchone()
            registration = None
            if registration_row:
                parsed = json.loads(registration_row["parsed_json"])
                registration = {
                    "province": int(parsed.get("province", 0)),
                    "city": int(parsed.get("city", 0)),
                    "manufacturer": _safe_device_text(parsed.get("manufacturer")),
                    "terminal_model": _safe_device_text(parsed.get("terminal_model")),
                    "terminal_hardware_id": _safe_device_text(
                        parsed.get("terminal_hardware_id")
                    ),
                    "plate_colour": int(parsed.get("plate_colour", 0)),
                    "plate": _safe_device_text(parsed.get("plate")),
                    "received_at": registration_row["received_at"],
                }

            status_row = connection.execute(
                """
                SELECT m.parsed_json, rf.received_at
                FROM dashboard_frames AS rf
                JOIN messages AS m ON m.raw_frame_id = rf.id
                WHERE rf.terminal_id = ? AND rf.message_id = 0x0B12
                  AND rf.accepted = 1
                ORDER BY rf.id DESC LIMIT 1
                """,
                (current_terminal,),
            ).fetchone()
            vendor_status = None
            if status_row:
                parsed = json.loads(status_row["parsed_json"])
                try:
                    status_document = json.loads(parsed.get("text", ""))
                except (TypeError, json.JSONDecodeError):
                    status_document = None
                if isinstance(status_document, dict) and isinstance(
                    status_document.get("ES"), int
                ):
                    vendor_status = {
                        "es": status_document["ES"],
                        "meaning_unverified": True,
                        "received_at": status_row["received_at"],
                    }

            window_row = connection.execute(
                """
                SELECT m.parsed_json, rf.received_at
                FROM dashboard_frames AS rf
                JOIN messages AS m ON m.raw_frame_id = rf.id
                WHERE rf.terminal_id = ? AND rf.message_id = 0x0FF0
                  AND rf.accepted = 1
                ORDER BY rf.id DESC LIMIT 1
                """,
                (current_terminal,),
            ).fetchone()
            time_window = None
            if window_row:
                parsed = json.loads(window_row["parsed_json"])
                counters = parsed.get("counters")
                if isinstance(counters, list) and all(
                    isinstance(value, int) for value in counters
                ):
                    time_window = {
                        "window_start": parsed.get("window_start"),
                        "window_end": parsed.get("window_end"),
                        "counters": counters[:3],
                        "meaning_unverified": True,
                        "received_at": window_row["received_at"],
                    }

            latest_location_row = connection.execute(
                """
                SELECT parsed_json
                FROM dashboard_locations
                WHERE terminal_id = ?
                ORDER BY raw_frame_id DESC
                LIMIT 1
                """,
                (current_terminal,),
            ).fetchone()
            unknown_extensions: list[dict[str, Any]] = []
            if latest_location_row:
                parsed_location = json.loads(latest_location_row["parsed_json"])
                seen_extensions: set[tuple[int, int]] = set()
                for extension in parsed_location.get("extensions", []):
                    identifier = extension.get("id")
                    byte_length = extension.get("length")
                    if (
                        extension.get("name") is not None
                        or not isinstance(identifier, int)
                        or not isinstance(byte_length, int)
                        or (identifier, byte_length) in seen_extensions
                    ):
                        continue
                    seen_extensions.add((identifier, byte_length))
                    unknown_extensions.append(
                        {"id": f"0x{identifier:02X}", "bytes": byte_length}
                    )
                unknown_extensions.sort(key=lambda item: item["id"])
            details.append(
                {
                    "terminal_id": current_terminal,
                    "registration": registration,
                    "vendor_status": vendor_status,
                    "time_window": time_window,
                    "unknown_location_extensions": unknown_extensions,
                }
            )
        return details

    def _safe_location(self, row: sqlite3.Row | dict[str, Any], now: datetime) -> dict[str, Any]:
        parsed = json.loads(row["parsed_json"])
        wire_terminal = _wire_terminal(row["terminal_id"])
        offset_minutes = self.config.gps_utc_offsets.get(wire_terminal, 0)
        offset = timedelta(minutes=offset_minutes)
        # Ingestion preserves the BCD wall clock with a legacy Z suffix.
        # Interpret only explicitly configured terminals here, without rewriting evidence.
        gps_time = _parse_time(row["gps_time"], "gps_time") - offset
        received_at = _parse_time(row["first_received_at"], "received_at")
        previous = row["previous_gps_time"]
        previous_time = _parse_time(previous, "previous_gps_time") - offset if previous else None
        latitude = float(row["latitude"])
        longitude = float(row["longitude"])
        receive_delay = (received_at - gps_time).total_seconds()
        gps_age = (now - gps_time).total_seconds()
        zero_coordinate = latitude == 0.0 and longitude == 0.0
        extensions = parsed.get("extensions", [])

        def extension_value(identifier: int, key: str) -> Any:
            for extension in extensions:
                if extension.get("id") == identifier:
                    return extension.get(key)
            return None

        route_number = _route_number(parsed)
        return {
            "terminal_id": row["terminal_id"],
            "gps_time": _format_time(gps_time),
            "gps_utc_offset_minutes": offset_minutes,
            "gps_timezone_configured": wire_terminal in self.config.gps_utc_offsets,
            "received_at": _format_time(received_at),
            "latitude": latitude,
            "longitude": longitude,
            "altitude_m": int(parsed.get("altitude_m", 0)),
            "speed_kph": float(row["speed_kph"]),
            "direction_degrees": int(row["direction_degrees"]),
            "alarm": int(row["alarm"]),
            "alarm_hex": f"0x{int(row['alarm']):08X}",
            "status": int(row["status"]),
            "status_hex": f"0x{int(row['status']):08X}",
            "positioned": bool(parsed.get("positioned", False)),
            "acc_on": bool(parsed.get("acc_on", False)),
            "mileage_km": extension_value(0x01, "mileage_km"),
            "recorder_speed_kph": extension_value(0x03, "speed_kph"),
            "satellite_count": extension_value(0x31, "value"),
            "signal_strength": extension_value(0x30, "value"),
            "supply_voltage_v": extension_value(0x42, "inferred_supply_voltage_v"),
            "supply_voltage_inferred": extension_value(0x42, "inference_unverified"),
            "extended_vehicle_signals": extension_value(0x25, "bits"),
            "route_number": route_number,
            "route_source": "obu" if route_number is not None else None,
            "alarm_active_bits": _active_bits(int(row["alarm"])),
            "status_active_bits": _active_bits(int(row["status"])),
            "location_extensions": [
                {
                    "id": f"0x{int(extension['id']):02X}",
                    "name": extension.get("name") or "undecoded",
                    "bytes": int(extension.get("length", 0)),
                }
                for extension in extensions
                if isinstance(extension, dict) and isinstance(extension.get("id"), int)
            ],
            "receive_delay_seconds": round(receive_delay, 3),
            "gps_age_seconds": round(gps_age, 3),
            "flags": {
                "stale": gps_age > self.config.stale_after_seconds,
                "zero_coordinate": zero_coordinate,
                "out_of_order": bool(previous_time and gps_time < previous_time),
                "clock_skewed": abs(receive_delay) > self.config.clock_skew_seconds,
                "future_timestamp": gps_age < -self.config.clock_skew_seconds,
                "unpositioned": not bool(parsed.get("positioned", False)),
            },
        }


class DashboardServer:
    def __init__(
        self,
        config: DashboardConfig,
        database_path: str,
        metrics: Metrics,
        readiness: Callable[[], tuple[bool, dict[str, Any]]],
    ):
        self.config = config
        self.queries = DashboardQueries(database_path, config)
        self.metrics = metrics
        self.readiness = readiness
        self.server: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None
        self.port = config.port

    def start(self) -> None:
        queries = self.queries
        metrics = self.metrics
        readiness = self.readiness
        config = self.config
        csp = _content_security_policy(config)

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 - stdlib callback name
                self._dispatch(send_body=True)

            def do_HEAD(self) -> None:  # noqa: N802 - stdlib callback name
                self._dispatch(send_body=False)

            def do_POST(self) -> None:  # noqa: N802 - stdlib callback name
                self._send(405, b"method not allowed\n", "text/plain; charset=utf-8")

            def _dispatch(self, *, send_body: bool) -> None:
                if not _allowed_host(self.headers.get("Host")):
                    self._send(
                        421,
                        b"misdirected request\n",
                        "text/plain; charset=utf-8",
                        send_body=send_body,
                    )
                    return
                parsed_url = urlsplit(self.path)
                if parsed_url.path == "/api/dashboard":
                    try:
                        payload = queries.snapshot(
                            parse_qs(parsed_url.query, keep_blank_values=True),
                            metrics,
                            readiness,
                        )
                        body = json.dumps(
                            payload, separators=(",", ":"), sort_keys=True
                        ).encode("utf-8") + b"\n"
                        self._send(
                            200,
                            body,
                            "application/json; charset=utf-8",
                            send_body=send_body,
                        )
                    except DashboardQueryError as exc:
                        body = json.dumps(
                            {"error": str(exc)}, separators=(",", ":")
                        ).encode("utf-8") + b"\n"
                        self._send(
                            400,
                            body,
                            "application/json; charset=utf-8",
                            send_body=send_body,
                        )
                    except sqlite3.Error:
                        self._send(
                            503,
                            b'{"error":"dashboard data unavailable"}\n',
                            "application/json; charset=utf-8",
                            send_body=send_body,
                        )
                    return
                if parsed_url.path in {"/api/logs", "/api/can", "/api/apc"}:
                    try:
                        query = {
                            "/api/can": queries.can_snapshot,
                            "/api/logs": queries.event_log,
                            "/api/apc": queries.apc_snapshot,
                        }[parsed_url.path]
                        payload = query(
                            parse_qs(parsed_url.query, keep_blank_values=True)
                        )
                        body = json.dumps(
                            payload, separators=(",", ":"), sort_keys=True
                        ).encode("utf-8") + b"\n"
                        self._send(
                            200,
                            body,
                            "application/json; charset=utf-8",
                            send_body=send_body,
                        )
                    except DashboardQueryError as exc:
                        body = json.dumps(
                            {"error": str(exc)}, separators=(",", ":")
                        ).encode("utf-8") + b"\n"
                        self._send(
                            400,
                            body,
                            "application/json; charset=utf-8",
                            send_body=send_body,
                        )
                    except sqlite3.Error:
                        self._send(
                            503,
                            b'{"error":"CAN data unavailable"}\n' if parsed_url.path == "/api/can"
                            else b'{"error":"APC data unavailable"}\n' if parsed_url.path == "/api/apc"
                            else b'{"error":"log data unavailable"}\n',
                            "application/json; charset=utf-8",
                            send_body=send_body,
                        )
                    return
                if parsed_url.path in {"/can", "/can.html"}:
                    self._asset("can.html", "text/html; charset=utf-8", send_body)
                    return
                if parsed_url.path in {"/apc", "/apc.html"}:
                    self._asset("apc.html", "text/html; charset=utf-8", send_body)
                    return
                if parsed_url.path in {"/", "/index.html"}:
                    self._asset("index.html", "text/html; charset=utf-8", send_body)
                    return
                if parsed_url.path.startswith("/assets/"):
                    name = parsed_url.path.removeprefix("/assets/")
                    content_type = ASSET_TYPES.get(name)
                    if content_type:
                        self._asset(name, content_type, send_body)
                        return
                self._send(
                    404,
                    b"not found\n",
                    "text/plain; charset=utf-8",
                    send_body=send_body,
                )

            def _asset(self, name: str, content_type: str, send_body: bool) -> None:
                try:
                    body = (ASSET_DIRECTORY / name).read_bytes()
                except OSError:
                    self._send(
                        503,
                        b"asset unavailable\n",
                        "text/plain; charset=utf-8",
                        send_body=send_body,
                    )
                    return
                self._send(200, body, content_type, send_body=send_body)

            def _send(
                self,
                status: int,
                payload: bytes,
                content_type: str,
                *,
                send_body: bool = True,
            ) -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Security-Policy", csp)
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
                self.send_header(
                    "Permissions-Policy", "camera=(), geolocation=(), microphone=()"
                )
                self.end_headers()
                if send_body:
                    self.wfile.write(payload)

            def log_message(self, _format: str, *_args: Any) -> None:
                return

        self.server = ThreadingHTTPServer((config.host, config.port), Handler)
        self.port = int(self.server.server_address[1])
        self.thread = threading.Thread(
            target=self.server.serve_forever, name="jtt808-dashboard", daemon=True
        )
        self.thread.start()

    def stop(self) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
        if self.thread is not None:
            self.thread.join(timeout=5)
            self.thread = None


def _one(query: dict[str, list[str]], name: str) -> str:
    values = query.get(name, [])
    if len(values) > 1:
        raise DashboardQueryError(f"{name} may be supplied only once")
    return values[0].strip() if values else ""


def _wire_terminal(identity: str) -> str:
    return identity.split("@", 1)[0]


def _identity_metadata(value: Any) -> Any:
    if isinstance(value, dict):
        identity = value.get("terminal_id")
        if isinstance(identity, str) and "@" in identity:
            value.update(bus_key=identity, wire_terminal_id=_wire_terminal(identity),
                         identity_basis="source_ip_and_terminal" if "@" in identity else "terminal",
                         physical_identity_verified=False)
        for item in value.values():
            if isinstance(item, (dict, list)):
                _identity_metadata(item)
    elif isinstance(value, list):
        for item in value:
            _identity_metadata(item)
    return value


def _terminal_ids(query: dict[str, list[str]]) -> list[str]:
    terminal_ids: list[str] = []
    for value in query.get("terminal_id", []):
        for terminal_id in value.split(","):
            terminal_id = terminal_id.strip()
            if not terminal_id:
                continue
            wire_terminal = _wire_terminal(terminal_id)
            if not wire_terminal.isascii() or not wire_terminal.isdigit() or len(wire_terminal) not in {12, 20}:
                raise DashboardQueryError(
                    "terminal_id must be 12 or 20 decimal digits, optionally source-scoped for all-zero IDs"
                )
            if "@" in terminal_id:
                try:
                    if wire_terminal not in ZERO_TERMINALS:
                        raise ValueError("only all-zero IDs may be source-scoped")
                    canonical = bus_identity(wire_terminal, terminal_id.split("@", 1)[1])
                    if canonical != terminal_id:
                        raise ValueError("source address must be canonical")
                except ValueError as exc:
                    raise DashboardQueryError("invalid source-scoped terminal_id") from exc
            elif terminal_id in ZERO_TERMINALS:
                raise DashboardQueryError("all-zero terminal_id requires the source-scoped key from the bus inventory")
            if terminal_id not in terminal_ids:
                terminal_ids.append(terminal_id)
    if len(terminal_ids) > 100:
        raise DashboardQueryError("at most 100 terminal_id values may be supplied")
    return terminal_ids


def _parse_time(value: str, name: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise DashboardQueryError(f"{name} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        raise DashboardQueryError(f"{name} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _format_time(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z"
    )


def _database_time(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="milliseconds")


def _metric_total(
    snapshot: dict[str, list[dict[str, Any]]], kind: str, name: str
) -> float:
    return sum(
        float(item["value"]) for item in snapshot[kind] if item["name"] == name
    )


def _safe_device_text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = "".join(character for character in value if character.isprintable()).strip()
    return cleaned[:128] or None


def _route_number(parsed: dict[str, Any]) -> str | None:
    """Return only an explicitly decoded OBU route identifier, never raw bytes."""
    candidates: list[Any] = [parsed.get("route_number")]
    for extension in parsed.get("extensions", []):
        if isinstance(extension, dict) and extension.get("name") in {
            "route_number",
            "bus_route_number",
        }:
            candidates.append(extension.get("value"))
    for candidate in candidates:
        if isinstance(candidate, bool) or not isinstance(candidate, (str, int)):
            continue
        value = str(candidate).strip()
        if value and len(value) <= 64 and all(character.isprintable() for character in value):
            return value
    return None


def _active_bits(value: int) -> list[int]:
    return [bit for bit in range(32) if value & (1 << bit)]


def build_route_trails(
    locations: list[dict[str, Any]], *, gap_seconds: int
) -> list[dict[str, Any]]:
    """Build per-terminal, per-route GPS-time segments from positioned fixes."""
    by_terminal: dict[str, list[dict[str, Any]]] = {}
    for location in locations:
        if not location["positioned"] or location["flags"]["zero_coordinate"]:
            continue
        by_terminal.setdefault(location["terminal_id"], []).append(location)

    trails: list[dict[str, Any]] = []
    for terminal_id, terminal_locations in sorted(by_terminal.items()):
        ordered = sorted(
            terminal_locations,
            key=lambda item: (
                _parse_time(item["gps_time"], "gps_time"),
                _parse_time(item["received_at"], "received_at"),
            ),
        )
        unique_fixes: list[dict[str, Any]] = []
        seen_gps_times: set[str] = set()
        for location in ordered:
            if location["gps_time"] in seen_gps_times:
                continue
            seen_gps_times.add(location["gps_time"])
            unique_fixes.append(location)

        segment: list[dict[str, Any]] = []
        previous_time: datetime | None = None
        segment_route: str | None = None
        for location in unique_fixes:
            gps_time = _parse_time(location["gps_time"], "gps_time")
            route_number = location.get("route_number")
            route_changed = bool(segment) and route_number != segment_route
            gap_exceeded = previous_time is not None and (
                gps_time - previous_time
            ).total_seconds() > gap_seconds
            if route_changed or gap_exceeded:
                if len(segment) >= 2:
                    trails.append(
                        {
                            "terminal_id": terminal_id,
                            "route_number": segment_route,
                            "points": segment,
                        }
                    )
                segment = []
            if not segment:
                segment_route = route_number
            reported_speed = _valid_speed(location.get("speed_kph"))
            segment.append(
                {
                    "gps_time": location["gps_time"],
                    "received_at": location.get("received_at"),
                    "latitude": location["latitude"],
                    "longitude": location["longitude"],
                    "route_number": route_number,
                    "direction_degrees": location.get("direction_degrees"),
                    "speed_kph": reported_speed,
                    "speed_source": "obu" if reported_speed is not None else "unavailable",
                }
            )
            previous_time = gps_time
        if len(segment) >= 2:
            trails.append(
                {
                    "terminal_id": terminal_id,
                    "route_number": segment_route,
                    "points": segment,
                }
            )
    for trail in trails:
        _infer_missing_speeds(trail["points"])
    return trails


def _valid_speed(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    speed = float(value)
    return speed if math.isfinite(speed) and speed >= 0 else None


def _infer_missing_speeds(points: list[dict[str, Any]]) -> None:
    """Fill absent speeds from adjacent GPS fixes without replacing OBU values."""
    for index, point in enumerate(points):
        if point["speed_kph"] is not None or len(points) < 2:
            continue
        neighbor_index = index - 1 if index else 1
        neighbor = points[neighbor_index]
        first, second = (neighbor, point) if neighbor_index < index else (point, neighbor)
        elapsed_seconds = (
            _parse_time(second["gps_time"], "gps_time")
            - _parse_time(first["gps_time"], "gps_time")
        ).total_seconds()
        if elapsed_seconds <= 0:
            continue
        point["speed_kph"] = round(
            _great_circle_km(first, second) * 3600 / elapsed_seconds, 3
        )
        point["speed_source"] = "inferred"


def _great_circle_km(first: dict[str, Any], second: dict[str, Any]) -> float:
    latitude_1 = math.radians(float(first["latitude"]))
    latitude_2 = math.radians(float(second["latitude"]))
    latitude_delta = latitude_2 - latitude_1
    longitude_delta = math.radians(
        float(second["longitude"]) - float(first["longitude"])
    )
    haversine = (
        math.sin(latitude_delta / 2) ** 2
        + math.cos(latitude_1)
        * math.cos(latitude_2)
        * math.sin(longitude_delta / 2) ** 2
    )
    return 6371.0088 * 2 * math.asin(min(1.0, math.sqrt(haversine)))


def _allowed_host(host_header: str | None) -> bool:
    if not host_header:
        return False
    try:
        hostname = urlsplit(f"//{host_header}").hostname
    except ValueError:
        return False
    if not hostname:
        return False
    if hostname.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False


def _content_security_policy(config: DashboardConfig) -> str:
    image_sources = ["'self'", "data:"]
    if config.tile_url:
        tile = urlparse(config.tile_url)
        image_sources.append(f"{tile.scheme}://{tile.netloc}")
    return "; ".join(
        (
            "default-src 'self'",
            "script-src 'self'",
            "style-src 'self'",
            f"img-src {' '.join(image_sources)}",
            "connect-src 'self'",
            "object-src 'none'",
            "base-uri 'none'",
            "frame-ancestors 'none'",
            "form-action 'none'",
        )
    )
