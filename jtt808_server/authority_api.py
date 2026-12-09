"""Authenticated, read-only pull API for the transport Authority.

The Authority polls this API; it never receives pushes. Every dataset is
read through the dashboard's read-only SQLite views, so stored evidence,
deduplication keys and acknowledgements are never changed by API reads.
"""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import logging
import math
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import threading
import time
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .can_signals import readings as can_readings
from .config import AuthorityAPIConfig, DashboardConfig
from .dashboard import (
    DashboardQueries,
    DashboardQueryError,
    _format_time,
    _parse_time,
    _terminal_ids,
    _wire_terminal,
)
from .observability import Metrics
from .protocol import ProtocolError, parse_can_upload, parse_chemito_apc, parse_frame


LOG = logging.getLogger("jtt808.authority_api")
API_PREFIX = "/authority/v1"
API_VERSION = "1"
DATASETS = ("vehicles", "device_status", "locations", "can", "apc", "route_events")
TOKEN_PREFIX = "jtt808a_"
CAN_DECODERS = {"j1939", "vidya-v1"}
CAN_MAX_PAGE = 200
MAX_SCOPED_TERMINALS = 1000
CLIENT_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
FAILED_AUTH_PER_MINUTE = 20
REPEAT_LOOKBACK = timedelta(hours=24)


class AuthorityAPIError(Exception):
    def __init__(self, status: int, code: str, detail: str, retry_after: float = 60):
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail
        self.retry_after = retry_after


@dataclass(frozen=True)
class AuthorityClient:
    client_id: str
    token_sha256: bytes
    datasets: frozenset[str]
    terminals: frozenset[str] | None
    source_networks: tuple[ipaddress._BaseNetwork, ...]

    def permits_source(self, address: str) -> bool:
        try:
            parsed = ipaddress.ip_address(address)
        except ValueError:
            return False
        if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped:
            parsed = parsed.ipv4_mapped
        return any(parsed in network for network in self.source_networks)


def hash_token(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8")).digest()


def generate_token() -> tuple[str, str]:
    """Return a new bearer token and the SHA-256 hex digest to store."""
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    return token, hash_token(token).hex()


class AuthorityClients:
    def __init__(self, clients: list[AuthorityClient]):
        self._clients = clients

    def __len__(self) -> int:
        return len(self._clients)

    def authenticate(self, token: str) -> AuthorityClient | None:
        digest = hash_token(token)
        found = None
        # Compare every client so timing does not reveal list position.
        for client in self._clients:
            if hmac.compare_digest(digest, client.token_sha256):
                found = client
        return found

    @classmethod
    def load(cls, path: str | Path) -> AuthorityClients:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        raw_clients = data.get("clients") if isinstance(data, dict) else None
        if not isinstance(raw_clients, dict):
            raise ValueError("Authority client file must contain a 'clients' object")
        clients: list[AuthorityClient] = []
        digests: set[bytes] = set()
        for client_id, raw in raw_clients.items():
            if not isinstance(client_id, str) or not CLIENT_ID_PATTERN.match(client_id):
                raise ValueError(f"Authority client ID {client_id!r} is invalid")
            if not isinstance(raw, dict):
                raise ValueError(f"Authority client {client_id!r} must be an object")
            unknown = set(raw) - {"token_sha256", "datasets", "terminals", "source_cidrs",
                                  "enabled", "description"}
            if unknown:
                raise ValueError(f"Authority client {client_id!r} has unknown keys {sorted(unknown)}")
            enabled = raw.get("enabled", True)
            if not isinstance(enabled, bool):
                raise ValueError(f"Authority client {client_id!r} enabled must be a boolean")
            digest_hex = raw.get("token_sha256")
            if not isinstance(digest_hex, str) or not re.fullmatch(r"[0-9a-f]{64}", digest_hex):
                raise ValueError(
                    f"Authority client {client_id!r} needs a lowercase 64-hex token_sha256"
                )
            datasets = raw.get("datasets")
            if (not isinstance(datasets, list) or not datasets
                    or any(item not in DATASETS for item in datasets)):
                raise ValueError(
                    f"Authority client {client_id!r} datasets must be a non-empty subset of {list(DATASETS)}"
                )
            terminals_raw = raw.get("terminals")
            if terminals_raw == "*":
                terminals = None
            elif isinstance(terminals_raw, list) and terminals_raw:
                try:
                    terminals = frozenset(_terminal_ids({"terminal_id": [",".join(terminals_raw)]}))
                except (DashboardQueryError, TypeError) as exc:
                    raise ValueError(f"Authority client {client_id!r} terminals are invalid: {exc}") from None
                if len(terminals) != len(terminals_raw):
                    raise ValueError(f"Authority client {client_id!r} terminals contain duplicates")
            else:
                raise ValueError(
                    f"Authority client {client_id!r} terminals must be \"*\" or a non-empty list"
                )
            cidrs = raw.get("source_cidrs")
            if not isinstance(cidrs, list) or not cidrs:
                raise ValueError(
                    f"Authority client {client_id!r} requires a non-empty source_cidrs allowlist"
                )
            networks = tuple(ipaddress.ip_network(value, strict=False) for value in cidrs)
            digest = bytes.fromhex(digest_hex)
            if digest in digests:
                raise ValueError("Authority clients must not share a token")
            digests.add(digest)
            if enabled:
                clients.append(AuthorityClient(client_id, digest, frozenset(datasets),
                                               terminals, networks))
        return cls(clients)


@dataclass(frozen=True)
class VehicleRecord:
    registration_number: str | None
    can_decoder: str | None


def load_vehicles(path: str | None) -> dict[str, VehicleRecord]:
    """Load the operator-maintained terminal-to-vehicle mapping, if configured."""
    if not path:
        return {}
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    raw_vehicles = data.get("vehicles") if isinstance(data, dict) else None
    if not isinstance(raw_vehicles, dict):
        raise ValueError("vehicle mapping must contain a 'vehicles' object")
    vehicles: dict[str, VehicleRecord] = {}
    for terminal_id, raw in raw_vehicles.items():
        try:
            canonical = _terminal_ids({"terminal_id": [terminal_id]})
        except DashboardQueryError as exc:
            raise ValueError(f"vehicle mapping terminal {terminal_id!r} is invalid: {exc}") from None
        if canonical != [terminal_id] or not isinstance(raw, dict):
            raise ValueError(f"vehicle mapping entry {terminal_id!r} is invalid")
        registration = raw.get("registration_number")
        if registration is not None and (
            not isinstance(registration, str) or not registration.strip()
            or len(registration) > 32 or not registration.isprintable()
        ):
            raise ValueError(f"registration number for {terminal_id!r} is invalid")
        decoder = raw.get("can_decoder")
        if decoder is not None and decoder not in CAN_DECODERS:
            raise ValueError(f"CAN decoder for {terminal_id!r} must be one of {sorted(CAN_DECODERS)}")
        vehicles[terminal_id] = VehicleRecord(
            registration.strip() if registration else None, decoder
        )
    return vehicles


class RateLimiter:
    """Thread-safe token bucket; capacity equals the per-minute allowance."""

    def __init__(self, per_minute: int, clock=time.monotonic):
        self.capacity = float(per_minute)
        self.refill_per_second = per_minute / 60.0
        self.clock = clock
        self._lock = threading.Lock()
        self._buckets: dict[str, tuple[float, float]] = {}

    def acquire(self, key: str) -> float:
        """Consume one token; return 0 on success, else seconds until retry."""
        with self._lock:
            now = self.clock()
            if len(self._buckets) >= 10000 and key not in self._buckets:
                self._prune(now)
            tokens, updated = self._buckets.get(key, (self.capacity, now))
            tokens = min(self.capacity, tokens + (now - updated) * self.refill_per_second)
            if tokens >= 1:
                self._buckets[key] = (tokens - 1, now)
                return 0.0
            self._buckets[key] = (tokens, now)
            return (1 - tokens) / self.refill_per_second

    def _prune(self, now: float) -> None:
        # A bucket that has refilled to capacity is indistinguishable from a new key.
        full = [key for key, (tokens, updated) in self._buckets.items()
                if tokens + (now - updated) * self.refill_per_second >= self.capacity]
        for key in full:
            del self._buckets[key]

    def exhausted(self, key: str) -> bool:
        with self._lock:
            if key not in self._buckets:
                return False
            tokens, updated = self._buckets[key]
            return tokens + (self.clock() - updated) * self.refill_per_second < 1


class AuthorityQueries:
    def __init__(self, database_path: str, config: AuthorityAPIConfig,
                 dashboard_config: DashboardConfig, vehicles: dict[str, VehicleRecord]):
        self.config = config
        self.dashboard_config = dashboard_config
        self.vehicles = vehicles
        self._views = DashboardQueries(database_path, dashboard_config)

    def _connect(self) -> sqlite3.Connection:
        connection = self._views._connect()
        deadline = time.monotonic() + 5
        connection.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)
        return connection

    def window_start(self, now: datetime) -> datetime:
        return now - timedelta(days=self.config.retention_days)

    def _identity(self, terminal_id: str) -> dict[str, Any]:
        vehicle = self.vehicles.get(terminal_id)
        return {
            "terminal_id": terminal_id,
            "wire_terminal_id": _wire_terminal(terminal_id),
            "identity_basis": "source_ip_and_terminal" if "@" in terminal_id else "terminal",
            "registration_number": vehicle.registration_number if vehicle else None,
        }

    @staticmethod
    def _params(query: dict[str, list[str]], allowed: set[str]) -> None:
        unknown = set(query) - allowed
        if unknown:
            raise AuthorityAPIError(400, "invalid_query", f"unknown parameter {sorted(unknown)[0]}")
        for name, values in query.items():
            if name != "terminal_id" and len(values) != 1:
                raise AuthorityAPIError(400, "invalid_query", f"{name} may be supplied only once")

    def _scope(self, client: AuthorityClient, query: dict[str, list[str]]) -> list[str] | None:
        """Return the terminal filter, or None for an unrestricted client."""
        try:
            requested = _terminal_ids(query)
        except DashboardQueryError as exc:
            raise AuthorityAPIError(400, "invalid_query", str(exc)) from None
        if client.terminals is not None and any(item not in client.terminals for item in requested):
            raise AuthorityAPIError(403, "terminal_not_permitted",
                                    "a requested terminal is outside this client's scope")
        if requested:
            return requested
        return None if client.terminals is None else sorted(client.terminals)

    def _page(self, query: dict[str, list[str]], maximum: int) -> tuple[int, int]:
        try:
            after = int(query.get("after", ["0"])[0])
            limit = int(query.get("limit", [str(min(500, maximum))])[0])
        except ValueError:
            raise AuthorityAPIError(400, "invalid_query", "after and limit must be integers") from None
        if not 0 <= after <= 9223372036854775807:
            raise AuthorityAPIError(400, "invalid_query", "after must be a non-negative 64-bit integer")
        if not 1 <= limit <= maximum:
            raise AuthorityAPIError(400, "invalid_query", f"limit must be between 1 and {maximum}")
        return after, limit

    @staticmethod
    def _terminal_clause(column: str, terminals: list[str] | None) -> tuple[str, list[Any]]:
        if terminals is None:
            return "", []
        return (f" AND {column} IN (" + ",".join("?" for _ in terminals) + ")", list(terminals))

    def _envelope(self, dataset: str, now: datetime, rows: list[dict[str, Any]],
                  after: int, has_more: bool) -> dict[str, Any]:
        return {
            "api_version": API_VERSION,
            "dataset": dataset,
            "generated_at": _format_time(now),
            "retention_days": self.config.retention_days,
            "window_start": _format_time(self.window_start(now)),
            "data": rows,
            "next_after": rows[-1]["record_id"] if rows else after,
            "has_more": has_more,
        }

    def vehicles_list(self, client: AuthorityClient, query: dict[str, list[str]],
                      now: datetime) -> dict[str, Any]:
        self._params(query, {"terminal_id"})
        terminals = self._scope(client, query)
        clause, parameters = self._terminal_clause("terminal_id", terminals)
        with closing(self._connect()) as connection:
            rows = connection.execute(
                f"""SELECT terminal_id, MIN(received_at) AS first_received_at,
                           MAX(received_at) AS last_received_at
                    FROM dashboard_frames WHERE accepted=1 AND terminal_id IS NOT NULL{clause}
                    GROUP BY terminal_id ORDER BY terminal_id LIMIT ?""",
                [*parameters, MAX_SCOPED_TERMINALS + 1],
            ).fetchall()
        seen = {row["terminal_id"]: row for row in rows[:MAX_SCOPED_TERMINALS]}
        candidates = set(seen) | {
            item for item in self.vehicles
            if terminals is None or item in terminals
        }
        data = []
        for terminal_id in sorted(candidates):
            row = seen.get(terminal_id)
            data.append({
                **self._identity(terminal_id),
                "first_received_at": _time_text(row["first_received_at"]) if row else None,
                "last_received_at": _time_text(row["last_received_at"]) if row else None,
            })
        return {
            "api_version": API_VERSION, "dataset": "vehicles", "generated_at": _format_time(now),
            "data": data, "truncated": len(rows) > MAX_SCOPED_TERMINALS,
        }

    def device_status(self, client: AuthorityClient, query: dict[str, list[str]],
                      now: datetime) -> dict[str, Any]:
        self._params(query, {"terminal_id"})
        terminals = self._scope(client, query)
        clause, parameters = self._terminal_clause("terminal_id", terminals)
        data = []
        with closing(self._connect()) as connection:
            rows = connection.execute(
                f"""SELECT terminal_id, MAX(received_at) AS last_received_at
                    FROM dashboard_frames WHERE accepted=1 AND terminal_id IS NOT NULL{clause}
                    GROUP BY terminal_id ORDER BY terminal_id LIMIT ?""",
                [*parameters, MAX_SCOPED_TERMINALS + 1],
            ).fetchall()
            for row in rows[:MAX_SCOPED_TERMINALS]:
                last = _parse_time(row["last_received_at"], "received_at")
                location = connection.execute(
                    """SELECT raw_frame_id, terminal_id, gps_time, first_received_at, latitude,
                              longitude, speed_kph, direction_degrees, alarm, status, parsed_json
                       FROM dashboard_locations WHERE terminal_id=?
                       ORDER BY raw_frame_id DESC LIMIT 1""",
                    (row["terminal_id"],),
                ).fetchone()
                data.append({
                    **self._identity(row["terminal_id"]),
                    "last_received_at": _format_time(last),
                    "seconds_since_last_received": round((now - last).total_seconds(), 3),
                    "online": (now - last).total_seconds() <= self.config.online_after_seconds,
                    "latest_location": self._location(location) if location else None,
                })
        return {
            "api_version": API_VERSION, "dataset": "device_status",
            "generated_at": _format_time(now),
            "online_after_seconds": self.config.online_after_seconds,
            "online_basis": "any accepted frame received by this server, not vehicle ignition",
            "data": data, "truncated": len(rows) > MAX_SCOPED_TERMINALS,
        }

    def _location(self, row: sqlite3.Row) -> dict[str, Any]:
        parsed = json.loads(row["parsed_json"])
        offset_minutes = self.dashboard_config.gps_utc_offsets.get(_wire_terminal(row["terminal_id"]), 0)
        gps_time = _parse_time(row["gps_time"], "gps_time") - timedelta(minutes=offset_minutes)
        return {
            "record_id": int(row["raw_frame_id"]),
            **self._identity(row["terminal_id"]),
            "gps_time": _format_time(gps_time),
            "gps_time_basis": (
                f"device clock with configured UTC offset {offset_minutes} minutes"
                if _wire_terminal(row["terminal_id"]) in self.dashboard_config.gps_utc_offsets
                else "device clock assumed UTC (unverified)"
            ),
            "received_at": _time_text(row["first_received_at"]),
            "latitude": float(row["latitude"]),
            "longitude": float(row["longitude"]),
            "altitude_m": parsed.get("altitude_m"),
            "speed_kph": float(row["speed_kph"]),
            "direction_degrees": int(row["direction_degrees"]),
            "positioned": bool(parsed.get("positioned", False)),
            "acc_on": bool(parsed.get("acc_on", False)),
            "alarm_flags": int(row["alarm"]),
            "status_flags": int(row["status"]),
        }

    def locations(self, client: AuthorityClient, query: dict[str, list[str]],
                  now: datetime) -> dict[str, Any]:
        self._params(query, {"terminal_id", "after", "limit"})
        terminals = self._scope(client, query)
        after, limit = self._page(query, self.config.max_page_size)
        clause, parameters = self._terminal_clause("terminal_id", terminals)
        with closing(self._connect()) as connection:
            rows = connection.execute(
                f"""SELECT raw_frame_id, terminal_id, gps_time, first_received_at, latitude,
                           longitude, speed_kph, direction_degrees, alarm, status, parsed_json
                    FROM dashboard_locations
                    WHERE raw_frame_id > ? AND julianday(first_received_at) >= julianday(?){clause}
                    ORDER BY raw_frame_id LIMIT ?""",
                [after, _db_time(self.window_start(now)), *parameters, limit + 1],
            ).fetchall()
        data = [self._location(row) for row in rows[:limit]]
        return self._envelope("locations", now, data, after, len(rows) > limit)

    def _frame_page(self, dataset: str, message_id: int, client: AuthorityClient,
                    query: dict[str, list[str]], now: datetime, maximum: int,
                    decode) -> dict[str, Any]:
        self._params(query, {"terminal_id", "after", "limit"})
        terminals = self._scope(client, query)
        after, limit = self._page(query, maximum)
        clause, parameters = self._terminal_clause("terminal_id", terminals)
        data = []
        with closing(self._connect()) as connection:
            rows = connection.execute(
                f"""SELECT id, terminal_id, received_at, serial, protocol_edition, raw, body
                    FROM dashboard_frames
                    WHERE message_id=? AND accepted=1 AND id > ?
                      AND julianday(received_at) >= julianday(?){clause}
                    ORDER BY id LIMIT ?""",
                [message_id, after, _db_time(self.window_start(now)), *parameters, limit + 1],
            ).fetchall()
            for row in rows[:limit]:
                # Identical bodies from the same terminal are retransmissions, not new events.
                # The bounded lookback keeps this an index range scan on raw_frames_terminal_idx.
                received = _parse_time(row["received_at"], "received_at")
                first = connection.execute(
                    """SELECT MIN(id) FROM dashboard_frames
                       WHERE terminal_id=? AND message_id=? AND accepted=1
                         AND received_at >= ? AND id <= ? AND body=?""",
                    (row["terminal_id"], message_id,
                     _db_time(received - REPEAT_LOOKBACK)[:23], row["id"], row["body"]),
                ).fetchone()[0]
                entry: dict[str, Any] = {
                    "record_id": int(row["id"]),
                    **self._identity(row["terminal_id"]),
                    "received_at": _time_text(row["received_at"]),
                    "message_serial": row["serial"],
                    "protocol_edition": row["protocol_edition"],
                    "content_sha256": hashlib.sha256(row["body"] or b"").hexdigest(),
                    "repeat_of_record_id": first if first is not None and first != row["id"] else None,
                    "decode_error": None,
                }
                try:
                    message = parse_frame(row["raw"])
                    if message.header.message_id != message_id:
                        raise ProtocolError("envelope_mismatch", "stored envelope does not match")
                    entry.update(decode(message, row["terminal_id"]))
                except ProtocolError as exc:
                    entry["decode_error"] = exc.kind
                data.append(entry)
        return self._envelope(dataset, now, data, after, len(rows) > limit)

    def can(self, client: AuthorityClient, query: dict[str, list[str]],
            now: datetime) -> dict[str, Any]:
        def decode(message, terminal_id):
            upload = parse_can_upload(message.body, message.header)
            vehicle = self.vehicles.get(terminal_id)
            decoder = vehicle.can_decoder if vehicle else None
            readings = can_readings({"decoded": upload}, decoder) if decoder else None
            return {
                "device_clock_raw_hex": upload["receive_time_raw_hex"],
                "device_clock_status": upload["receive_time_status"],
                "items": [
                    {key: item[key] for key in ("index", "can_id_hex", "channel", "frame_format",
                                                "collection_method", "data_hex", "warnings")}
                    for item in upload["items"]
                ],
                "decoder": decoder,
                "readings": readings,
                "readings_basis": (
                    "reviewed static dictionary mapping; not instrument-validated"
                    if decoder else "no decoder configured for this vehicle; raw frames only"
                ),
            }
        return self._frame_page("can", 0x0705, client, query, now,
                                min(CAN_MAX_PAGE, self.config.max_page_size), decode)

    def apc(self, client: AuthorityClient, query: dict[str, list[str]],
            now: datetime) -> dict[str, Any]:
        def decode(message, _terminal_id):
            parsed = parse_chemito_apc(message.body, message.header)
            return {
                "door": parsed["door_location"],
                "passengers_on": parsed["passengers_get_on"],
                "passengers_off": parsed["passengers_get_off"],
                "current_passengers": parsed["current_passengers"],
                "count_semantics": "as_received_unverified",
                "count_semantics_note": (
                    "Vendor document does not state whether counts are cumulative, per "
                    "interval or reset per trip; do not sum without agreement."
                ),
                "upload_type": parsed["apc_upload_type_label"],
                "start_time_device": parsed["start_time_text"],
                "end_time_device": parsed["end_time_text"],
                "device_timezone": None,
                "line_number": parsed["line_number"],
                "station_number": parsed["station_number"],
                "station_type": parsed["flags"]["station_type"],
                "reissued": parsed["flags"]["reissued"],
                "latitude_magnitude_degrees": parsed["latitude_magnitude_degrees"],
                "longitude_magnitude_degrees": parsed["longitude_magnitude_degrees"],
                "coordinate_hemisphere": None,
                "speed_kph": parsed["speed_kmh"],
            }
        return self._frame_page("apc", 0x0B19, client, query, now,
                                self.config.max_page_size, decode)


def _is_loopback(address: str) -> bool:
    try:
        return ipaddress.ip_address(address).is_loopback
    except ValueError:
        return False


def _db_time(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="milliseconds")


def _time_text(value: str | None) -> str | None:
    return _format_time(_parse_time(value, "time")) if value else None


class AuthorityAPIServer:
    def __init__(self, config: AuthorityAPIConfig, dashboard_config: DashboardConfig,
                 database_path: str, metrics: Metrics):
        self.config = config
        self.metrics = metrics
        self.clients = AuthorityClients.load(config.clients_path)
        self.queries = AuthorityQueries(database_path, config, dashboard_config,
                                        load_vehicles(config.vehicles_path))
        self.limiter = RateLimiter(config.rate_limit_per_minute)
        self.failures = RateLimiter(FAILED_AUTH_PER_MINUTE)
        self.server: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None
        self.port = config.port

    def reload(self) -> None:
        clients = AuthorityClients.load(self.config.clients_path)
        vehicles = load_vehicles(self.config.vehicles_path)
        self.clients = clients
        self.queries.vehicles = vehicles

    def handle(self, method: str, path: str, headers: Any, peer_ip: str,
               now: datetime | None = None) -> tuple[int, dict[str, Any], dict[str, str]]:
        """Return status, JSON document and extra headers; raises nothing."""
        current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        source_ip = peer_ip
        if self.config.trust_proxy and _is_loopback(peer_ip):
            # The reverse proxy appends the real peer; earlier entries are client-supplied.
            forwarded = (headers.get("X-Forwarded-For") or "").split(",")[-1].strip()
            if forwarded:
                source_ip = forwarded
        client_id = None
        try:
            if method not in {"GET", "HEAD"}:
                raise AuthorityAPIError(405, "method_not_allowed", "only GET and HEAD are supported")
            parsed_url = urlsplit(path)
            route = parsed_url.path.rstrip("/")
            if route != API_PREFIX and not route.startswith(API_PREFIX + "/"):
                raise AuthorityAPIError(404, "not_found", "unknown path")
            if self.failures.exhausted("ip:" + source_ip):
                raise AuthorityAPIError(429, "too_many_failed_authentications",
                                        "too many failed authentication attempts")
            authorization = headers.get("Authorization") or ""
            scheme, _, token = authorization.partition(" ")
            client = (self.clients.authenticate(token.strip())
                      if scheme.lower() == "bearer" and token.strip() else None)
            if client is None:
                self.failures.acquire("ip:" + source_ip)
                raise AuthorityAPIError(401, "unauthorized", "a valid bearer token is required")
            client_id = client.client_id
            if not client.permits_source(source_ip):
                raise AuthorityAPIError(403, "source_not_permitted",
                                        "request source address is not allowlisted for this client")
            retry = self.limiter.acquire("client:" + client.client_id)
            if retry:
                raise AuthorityAPIError(429, "rate_limited",
                                        f"limit is {self.config.rate_limit_per_minute} requests per minute",
                                        retry_after=retry)
            dataset = route[len(API_PREFIX):].strip("/")
            query = parse_qs(parsed_url.query, keep_blank_values=True)
            if not dataset:
                document = {
                    "api_version": API_VERSION, "client_id": client.client_id,
                    "datasets": sorted(client.datasets),
                    "retention_days": self.config.retention_days,
                    "rate_limit_per_minute": self.config.rate_limit_per_minute,
                    "max_page_size": self.config.max_page_size,
                    "generated_at": _format_time(current),
                }
                return self._finish(200, document, {}, client_id, route, source_ip)
            name = dataset.replace("-", "_")
            if name not in DATASETS or "/" in dataset:
                raise AuthorityAPIError(404, "not_found", "unknown dataset")
            if name not in client.datasets:
                raise AuthorityAPIError(403, "dataset_not_permitted",
                                        "this client may not read that dataset")
            if name == "route_events":
                raise AuthorityAPIError(
                    501, "dataset_not_available",
                    "route start/end events have no data source yet; see the API specification",
                )
            handler = {
                "vehicles": self.queries.vehicles_list,
                "device_status": self.queries.device_status,
                "locations": self.queries.locations,
                "can": self.queries.can,
                "apc": self.queries.apc,
            }[name]
            document = handler(client, query, current)
            return self._finish(200, document, {}, client_id, route, source_ip)
        except AuthorityAPIError as exc:
            extra: dict[str, str] = {}
            if exc.status == 401:
                extra["WWW-Authenticate"] = 'Bearer realm="authority"'
            if exc.status == 405:
                extra["Allow"] = "GET, HEAD"
            if exc.status == 429:
                extra["Retry-After"] = str(max(1, math.ceil(exc.retry_after)))
            return self._finish(exc.status, {"error": exc.code, "detail": exc.detail}, extra,
                                client_id, urlsplit(path).path, source_ip)
        except sqlite3.Error:
            return self._finish(503, {"error": "data_unavailable",
                                      "detail": "data store is temporarily unavailable"},
                                {"Retry-After": "5"}, client_id, urlsplit(path).path, source_ip)

    def _finish(self, status: int, document: dict[str, Any], headers: dict[str, str],
                client_id: str | None, route: str, source_ip: str):
        records = len(document.get("data", [])) if isinstance(document.get("data"), list) else 0
        self.metrics.increment("authority_api_requests_total", client=client_id or "anonymous",
                               status=status)
        LOG.info("authority_api_request", extra={"fields": {
            "event": "authority_api_request", "client_id": client_id, "route": route[:128],
            "status": status, "records": records, "source_ip": source_ip,
        }})
        return status, document, headers

    def start(self) -> None:
        api = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 - stdlib callback name
                self._respond("GET")

            def do_HEAD(self) -> None:  # noqa: N802 - stdlib callback name
                self._respond("HEAD")

            def do_POST(self) -> None:  # noqa: N802 - stdlib callback name
                self._respond("POST")

            do_PUT = do_DELETE = do_PATCH = do_POST

            def _respond(self, method: str) -> None:
                status, document, headers = api.handle(
                    method, self.path, self.headers, self.client_address[0])
                body = json.dumps(document, separators=(",", ":"), sort_keys=True,
                                  allow_nan=False).encode("utf-8") + b"\n"
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                for key, value in headers.items():
                    self.send_header(key, value)
                self.end_headers()
                if method != "HEAD":
                    self.wfile.write(body)

            def log_message(self, _format: str, *_args: Any) -> None:
                return

        self.server = ThreadingHTTPServer((self.config.host, self.config.port), Handler)
        self.port = int(self.server.server_address[1])
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       name="jtt808-authority-api", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
        if self.thread is not None:
            self.thread.join(timeout=5)
            self.thread = None


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if arguments != ["new-token"]:
        print("usage: python -m jtt808_server.authority_api new-token", file=sys.stderr)
        return 2
    token, digest = generate_token()
    print(f"token (give to the Authority once; never store): {token}")
    print(f"token_sha256 (store in the client file):        {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
