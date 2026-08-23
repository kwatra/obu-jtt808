"""Environment and device-registry configuration."""

from __future__ import annotations

from dataclasses import dataclass, field
import ipaddress
import json
import os
from pathlib import Path
from typing import Any


def _bool(value: str | bool | None, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"invalid boolean value {value!r}")


@dataclass(frozen=True)
class ListenerConfig:
    enabled: bool
    host: str
    port: int


@dataclass(frozen=True)
class TLSConfig:
    enabled: bool = False
    host: str = "0.0.0.0"
    port: int = 6808
    certificate_file: str | None = None
    key_file: str | None = None
    ca_file: str | None = None
    client_auth: str = "none"  # none, optional, required
    minimum_version: str = "TLSv1.2"
    handshake_timeout_seconds: float = 10.0


@dataclass(frozen=True)
class DeviceRecord:
    terminal_id: str
    authentication_code: bytes
    enabled: bool = True
    source_networks: tuple[ipaddress._BaseNetwork, ...] = ()
    description: str = ""

    def permits_source(self, source_ip: str) -> bool:
        if not self.source_networks:
            return True
        address = ipaddress.ip_address(source_ip)
        return any(address in network for network in self.source_networks)


class DeviceRegistry:
    def __init__(self, records: dict[str, DeviceRecord] | None = None):
        self._records = records or {}

    def get(self, terminal_id: str) -> DeviceRecord | None:
        record = self._records.get(terminal_id)
        return record if record and record.enabled else None

    def __len__(self) -> int:
        return sum(1 for value in self._records.values() if value.enabled)

    @classmethod
    def load(
        cls,
        path: str | os.PathLike[str],
        *,
        allow_inline_secrets: bool = False,
        environment: dict[str, str] | None = None,
    ) -> DeviceRegistry:
        env = os.environ if environment is None else environment
        registry_path = Path(path)
        data = json.loads(registry_path.read_text(encoding="utf-8"))
        device_data = data.get("devices")
        if not isinstance(device_data, dict):
            raise ValueError("device registry must contain a 'devices' object")
        records: dict[str, DeviceRecord] = {}
        for terminal_id, raw in device_data.items():
            if not terminal_id.isdigit() or len(terminal_id) not in {12, 20}:
                raise ValueError(
                    f"device identity {terminal_id!r} must be 12 legacy or 20 JT/T 808-2019 decimal digits"
                )
            if not isinstance(raw, dict):
                raise ValueError(f"device {terminal_id!r} must be an object")
            secret_sources = [
                name
                for name in ("auth_code_env", "auth_code_file", "auth_code")
                if raw.get(name) is not None
            ]
            if len(secret_sources) != 1:
                raise ValueError(
                    f"device {terminal_id!r} must configure exactly one authentication secret source"
                )
            source = secret_sources[0]
            if source == "auth_code_env":
                variable = str(raw[source])
                if variable not in env:
                    raise ValueError(f"environment variable {variable!r} is not set for {terminal_id}")
                authentication_code = env[variable].encode("latin-1")
            elif source == "auth_code_file":
                secret_path = Path(str(raw[source]))
                authentication_code = secret_path.read_bytes().rstrip(b"\r\n")
            else:
                if not allow_inline_secrets:
                    raise ValueError(
                        f"inline auth_code for {terminal_id} is disabled; use auth_code_env or auth_code_file"
                    )
                authentication_code = str(raw[source]).encode("latin-1")
            if not authentication_code:
                raise ValueError(f"authentication code for {terminal_id} is empty")
            networks = tuple(
                ipaddress.ip_network(value, strict=False)
                for value in raw.get("source_cidrs", [])
            )
            records[terminal_id] = DeviceRecord(
                terminal_id=terminal_id,
                authentication_code=authentication_code,
                enabled=_bool(raw.get("enabled"), True),
                source_networks=networks,
                description=str(raw.get("description", "")),
            )
        return cls(records)


@dataclass(frozen=True)
class ServerConfig:
    plain: ListenerConfig = field(
        default_factory=lambda: ListenerConfig(True, "0.0.0.0", 6807)
    )
    tls: TLSConfig = field(default_factory=TLSConfig)
    metrics: ListenerConfig = field(
        default_factory=lambda: ListenerConfig(True, "127.0.0.1", 9108)
    )
    database_path: str = "data/jtt808.sqlite3"
    device_registry_path: str = "config/devices.json"
    allow_inline_secrets: bool = False
    require_authentication: bool = True
    max_connections: int = 5000
    read_timeout_seconds: float = 180.0
    shutdown_grace_seconds: float = 15.0
    max_frame_bytes: int = 4096
    max_junk_bytes: int = 8192
    max_frames_per_connection_minute: int = 600
    log_level: str = "INFO"

    @classmethod
    def from_environment(cls, environment: dict[str, str] | None = None) -> ServerConfig:
        env = os.environ if environment is None else environment

        def value(name: str, default: Any) -> Any:
            return env.get(name, default)

        plain = ListenerConfig(
            _bool(value("JTT808_PLAIN_ENABLED", "true")),
            str(value("JTT808_PLAIN_HOST", "0.0.0.0")),
            int(value("JTT808_PLAIN_PORT", 6807)),
        )
        tls = TLSConfig(
            enabled=_bool(value("JTT808_TLS_ENABLED", "false")),
            host=str(value("JTT808_TLS_HOST", "0.0.0.0")),
            port=int(value("JTT808_TLS_PORT", 6808)),
            certificate_file=env.get("JTT808_TLS_CERT_FILE"),
            key_file=env.get("JTT808_TLS_KEY_FILE"),
            ca_file=env.get("JTT808_TLS_CA_FILE"),
            client_auth=str(value("JTT808_TLS_CLIENT_AUTH", "none")).lower(),
            minimum_version=str(value("JTT808_TLS_MIN_VERSION", "TLSv1.2")),
            handshake_timeout_seconds=float(value("JTT808_TLS_HANDSHAKE_TIMEOUT", 10)),
        )
        metrics = ListenerConfig(
            _bool(value("JTT808_METRICS_ENABLED", "true")),
            str(value("JTT808_METRICS_HOST", "127.0.0.1")),
            int(value("JTT808_METRICS_PORT", 9108)),
        )
        config = cls(
            plain=plain,
            tls=tls,
            metrics=metrics,
            database_path=str(value("JTT808_DATABASE_PATH", "data/jtt808.sqlite3")),
            device_registry_path=str(value("JTT808_DEVICE_REGISTRY", "config/devices.json")),
            allow_inline_secrets=_bool(value("JTT808_ALLOW_INLINE_SECRETS", "false")),
            require_authentication=_bool(value("JTT808_REQUIRE_AUTH", "true")),
            max_connections=int(value("JTT808_MAX_CONNECTIONS", 5000)),
            read_timeout_seconds=float(value("JTT808_READ_TIMEOUT", 180)),
            shutdown_grace_seconds=float(value("JTT808_SHUTDOWN_GRACE", 15)),
            max_frame_bytes=int(value("JTT808_MAX_FRAME_BYTES", 4096)),
            max_junk_bytes=int(value("JTT808_MAX_JUNK_BYTES", 8192)),
            max_frames_per_connection_minute=int(value("JTT808_MAX_FRAMES_PER_MINUTE", 600)),
            log_level=str(value("JTT808_LOG_LEVEL", "INFO")).upper(),
        )
        config.validate()
        return config

    def validate(self) -> None:
        if not self.plain.enabled and not self.tls.enabled:
            raise ValueError("at least one JT/T 808 listener must be enabled")
        for listener_name, listener in (("plain", self.plain), ("metrics", self.metrics)):
            if listener.enabled and not 0 <= listener.port <= 65535:
                raise ValueError(f"{listener_name} port is invalid")
        if self.tls.enabled:
            if not 0 <= self.tls.port <= 65535:
                raise ValueError("TLS port is invalid")
            if not self.tls.certificate_file or not self.tls.key_file:
                raise ValueError("TLS listener requires certificate and key files")
            if self.tls.client_auth not in {"none", "optional", "required"}:
                raise ValueError("TLS client authentication must be none, optional, or required")
            if self.tls.client_auth != "none" and not self.tls.ca_file:
                raise ValueError("optional/required mTLS requires JTT808_TLS_CA_FILE")
            if self.tls.minimum_version not in {"TLSv1.2", "TLSv1.3"}:
                raise ValueError("TLS minimum version must be TLSv1.2 or TLSv1.3")
        if self.max_connections <= 0:
            raise ValueError("max_connections must be positive")
        if self.read_timeout_seconds <= 0:
            raise ValueError("read timeout must be positive")
        if self.max_frame_bytes < 15:
            raise ValueError("max frame bytes is too small")
        if self.max_junk_bytes < 0:
            raise ValueError("max junk bytes cannot be negative")
