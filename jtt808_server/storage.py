"""SQLite persistence for raw provenance and de-duplicated locations."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import ipaddress
import json
from pathlib import Path
import sqlite3
from typing import Any

from .protocol import Header, Message, location_event_identity


SCHEMA_VERSION = 1


ZERO_TERMINALS = ("0" * 12, "0" * 20)


def bus_identity(terminal_id: str, peer_ip: str) -> str:
    """Scope ambiguous all-zero wire identities to a canonical source address."""
    if terminal_id not in ZERO_TERMINALS:
        return terminal_id
    address = ipaddress.ip_address(peer_ip)
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return f"{terminal_id}@{address}"


@dataclass(frozen=True)
class StoreResult:
    raw_frame_id: int
    duplicate: bool = False
    timestamp_conflict: bool = False


def _json_default(value: Any) -> Any:
    if isinstance(value, bytes):
        return {"bytes_hex": value.hex().upper()}
    raise TypeError(f"cannot serialize {type(value)!r}")


class SQLiteStore:
    def __init__(self, path: str):
        self.path = path
        self.connection: sqlite3.Connection | None = None

    def open(self) -> None:
        db_path = Path(self.path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(db_path, timeout=10.0)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA synchronous=FULL")
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.connection.execute("PRAGMA busy_timeout=10000")
        self._migrate()

    def _migrate(self) -> None:
        assert self.connection is not None
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS raw_frames (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                received_at TEXT NOT NULL,
                listener TEXT NOT NULL,
                peer_ip TEXT NOT NULL,
                peer_port INTEGER NOT NULL,
                terminal_id TEXT,
                message_id INTEGER,
                serial INTEGER,
                protocol_edition TEXT,
                protocol_version INTEGER,
                checksum_ok INTEGER,
                valid INTEGER NOT NULL,
                accepted INTEGER NOT NULL,
                duplicate INTEGER NOT NULL DEFAULT 0,
                error_code TEXT,
                error_detail TEXT,
                event_key TEXT,
                raw BLOB NOT NULL,
                body BLOB
            );

            CREATE INDEX IF NOT EXISTS raw_frames_received_idx
                ON raw_frames(received_at);
            CREATE INDEX IF NOT EXISTS raw_frames_terminal_idx
                ON raw_frames(terminal_id, message_id, received_at);
            CREATE INDEX IF NOT EXISTS raw_frames_event_idx
                ON raw_frames(event_key);

            CREATE TABLE IF NOT EXISTS messages (
                raw_frame_id INTEGER PRIMARY KEY REFERENCES raw_frames(id),
                name TEXT NOT NULL,
                parsed_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS locations (
                event_key TEXT PRIMARY KEY,
                fix_key TEXT NOT NULL,
                body_sha256 TEXT NOT NULL,
                terminal_id TEXT NOT NULL,
                gps_time TEXT NOT NULL,
                first_received_at TEXT NOT NULL,
                raw_frame_id INTEGER NOT NULL REFERENCES raw_frames(id),
                latitude REAL NOT NULL,
                longitude REAL NOT NULL,
                speed_kph REAL NOT NULL,
                direction_degrees INTEGER NOT NULL,
                alarm INTEGER NOT NULL,
                status INTEGER NOT NULL,
                parsed_json TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS locations_terminal_time_idx
                ON locations(terminal_id, gps_time);
            CREATE INDEX IF NOT EXISTS locations_fix_idx
                ON locations(fix_key);
            """
        )
        row = self.connection.execute(
            "SELECT COALESCE(MAX(version), 0) AS version FROM schema_migrations"
        ).fetchone()
        current = int(row["version"])
        if current > SCHEMA_VERSION:
            raise RuntimeError(
                f"database schema {current} is newer than server schema {SCHEMA_VERSION}"
            )
        if current < 1:
            self.connection.execute(
                "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                (1, _now()),
            )
        self.connection.commit()

    def ping(self) -> bool:
        try:
            assert self.connection is not None
            return self.connection.execute("SELECT 1").fetchone()[0] == 1
        except (AssertionError, sqlite3.Error):
            return False

    def record_invalid(
        self,
        raw: bytes,
        *,
        listener: str,
        peer_ip: str,
        peer_port: int,
        error_code: str,
        error_detail: str,
        header: Header | None = None,
        checksum_ok: bool | None = None,
    ) -> StoreResult:
        assert self.connection is not None
        cursor = self.connection.execute(
            """
            INSERT INTO raw_frames(
                received_at, listener, peer_ip, peer_port, terminal_id,
                message_id, serial, protocol_edition, protocol_version,
                checksum_ok, valid, accepted, error_code, error_detail, raw
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?)
            """,
            (
                _now(),
                listener,
                peer_ip,
                peer_port,
                header.terminal_id if header else None,
                header.message_id if header else None,
                header.serial if header else None,
                header.edition if header else None,
                header.protocol_version if header else None,
                None if checksum_ok is None else int(checksum_ok),
                error_code,
                error_detail,
                raw,
            ),
        )
        self.connection.commit()
        return StoreResult(int(cursor.lastrowid))

    def record_message(
        self,
        message: Message,
        parsed: dict[str, Any],
        *,
        listener: str,
        peer_ip: str,
        peer_port: int,
        accepted: bool,
        message_name: str,
        error_code: str | None = None,
        error_detail: str | None = None,
    ) -> StoreResult:
        assert self.connection is not None
        received_at = _now()
        event_key = fix_key = body_digest = None
        duplicate = timestamp_conflict = False
        if accepted and message.header.message_id == 0x0200:
            terminal = message.header.terminal_id
            identity = bus_identity(terminal, peer_ip)
            event_key, fix_key, body_digest = location_event_identity(
                identity, message.body, parsed
            )
            if terminal in ZERO_TERMINALS:
                # Retained raw arrivals also cover pre-upgrade cross-source deduplication.
                legacy_event, legacy_fix, _ = location_event_identity(terminal, message.body, parsed)
                self.connection.create_function("bus_identity", 2, bus_identity, deterministic=True)
                duplicate = self.connection.execute(
                    """SELECT 1 FROM raw_frames WHERE event_key IN (?,?) AND message_id=512
                       AND accepted=1 AND body=? AND bus_identity(terminal_id,peer_ip)=? LIMIT 1""",
                    (event_key, legacy_event, message.body, identity),
                ).fetchone() is not None
                timestamp_conflict = self.connection.execute(
                    """SELECT 1 FROM locations AS l JOIN raw_frames AS r ON r.event_key=l.event_key
                       WHERE l.fix_key IN (?,?) AND l.body_sha256<>?
                       AND r.message_id=512 AND r.accepted=1
                       AND bus_identity(r.terminal_id,r.peer_ip)=? LIMIT 1""",
                    (fix_key, legacy_fix, body_digest, identity),
                ).fetchone() is not None
            else:
                duplicate = self.connection.execute(
                    "SELECT 1 FROM locations WHERE event_key = ?", (event_key,)
                ).fetchone() is not None
                timestamp_conflict = self.connection.execute(
                    "SELECT 1 FROM locations WHERE fix_key = ? AND body_sha256 <> ? LIMIT 1",
                    (fix_key, body_digest),
                ).fetchone() is not None

        parsed_json = json.dumps(
            parsed, separators=(",", ":"), sort_keys=True, default=_json_default
        )
        with self.connection:
            cursor = self.connection.execute(
                """
                INSERT INTO raw_frames(
                    received_at, listener, peer_ip, peer_port, terminal_id,
                    message_id, serial, protocol_edition, protocol_version,
                    checksum_ok, valid, accepted, duplicate, error_code,
                    error_detail, event_key, raw, body
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 1, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    received_at,
                    listener,
                    peer_ip,
                    peer_port,
                    message.header.terminal_id,
                    message.header.message_id,
                    message.header.serial,
                    message.header.edition,
                    message.header.protocol_version,
                    int(accepted),
                    int(duplicate),
                    error_code,
                    error_detail,
                    event_key,
                    message.raw,
                    message.body,
                ),
            )
            raw_frame_id = int(cursor.lastrowid)
            self.connection.execute(
                "INSERT INTO messages(raw_frame_id, name, parsed_json) VALUES (?, ?, ?)",
                (raw_frame_id, message_name, parsed_json),
            )
            if event_key and not duplicate:
                self.connection.execute(
                    """
                    INSERT INTO locations(
                        event_key, fix_key, body_sha256, terminal_id, gps_time,
                        first_received_at, raw_frame_id, latitude, longitude,
                        speed_kph, direction_degrees, alarm, status, parsed_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event_key,
                        fix_key,
                        body_digest,
                        message.header.terminal_id,
                        parsed["gps_time"],
                        received_at,
                        raw_frame_id,
                        parsed["latitude"],
                        parsed["longitude"],
                        parsed["speed_kph"],
                        parsed["direction_degrees"],
                        parsed["alarm"],
                        parsed["status"],
                        parsed_json,
                    ),
                )
        return StoreResult(raw_frame_id, duplicate, timestamp_conflict)

    def counts(self) -> dict[str, int]:
        assert self.connection is not None
        return {
            "raw_frames": self.connection.execute("SELECT COUNT(*) FROM raw_frames").fetchone()[0],
            "messages": self.connection.execute("SELECT COUNT(*) FROM messages").fetchone()[0],
            "locations": self.connection.execute("SELECT COUNT(*) FROM locations").fetchone()[0],
            "duplicates": self.connection.execute(
                "SELECT COUNT(*) FROM raw_frames WHERE duplicate = 1"
            ).fetchone()[0],
        }

    def close(self) -> None:
        if self.connection is None:
            return
        self.connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.connection.close()
        self.connection = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")
