"""Environment and device-registry configuration."""

from __future__ import annotations

from dataclasses import dataclass, field
import ipaddress
import json
import os
from pathlib import Path
from urllib.parse import urlparse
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
class DashboardConfig:
    enabled: bool = False
    host: str = "127.0.0.1"
    port: int = 9110
    stale_after_seconds: int = 300
    clock_skew_seconds: int = 300
    route_gap_seconds: int = 300
    default_history_hours: int = 24
    max_locations: int = 500
    tile_url: str = ""
    tile_attribution: str = ""
    tile_attribution_url: str = ""
    gps_utc_offsets: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class AuthorityAPIConfig:
    enabled: bool = False
    host: str = "127.0.0.1"
    port: int = 9112
    clients_path: str = "config/authority-clients.json"
    vehicles_path: str | None = None
    retention_days: int = 90
    rate_limit_per_minute: int = 60
    max_page_size: int = 1000
    online_after_seconds: int = 300
    trust_proxy: bool = True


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
    dashboard: DashboardConfig = field(default_factory=DashboardConfig)
    authority_api: AuthorityAPIConfig = field(default_factory=AuthorityAPIConfig)
    database_path: str = "data/jtt808.sqlite3"
    device_registry_path: str = "config/devices.json"
    allow_inline_secrets: bool = False
    require_authentication: bool = True
    disable_device_checks: bool = False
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
        dashboard = DashboardConfig(
            enabled=_bool(value("JTT808_DASHBOARD_ENABLED", "false")),
            host=str(value("JTT808_DASHBOARD_HOST", "127.0.0.1")),
            port=int(value("JTT808_DASHBOARD_PORT", 9110)),
            stale_after_seconds=int(value("JTT808_DASHBOARD_STALE_AFTER", 300)),
            clock_skew_seconds=int(value("JTT808_DASHBOARD_CLOCK_SKEW", 300)),
            route_gap_seconds=int(value("JTT808_DASHBOARD_ROUTE_GAP", 300)),
            default_history_hours=int(value("JTT808_DASHBOARD_DEFAULT_HOURS", 24)),
            gps_utc_offsets=json.loads(value("JTT808_DASHBOARD_GPS_UTC_OFFSETS", "{}")),
            max_locations=int(value("JTT808_DASHBOARD_MAX_LOCATIONS", 500)),
            tile_url=str(value("JTT808_DASHBOARD_TILE_URL", "")),
            tile_attribution=str(value("JTT808_DASHBOARD_TILE_ATTRIBUTION", "")),
            tile_attribution_url=str(
                value("JTT808_DASHBOARD_TILE_ATTRIBUTION_URL", "")
            ),
        )
        authority_api = AuthorityAPIConfig(
            enabled=_bool(value("JTT808_AUTHORITY_API_ENABLED", "false")),
            host=str(value("JTT808_AUTHORITY_API_HOST", "127.0.0.1")),
            port=int(value("JTT808_AUTHORITY_API_PORT", 9112)),
            clients_path=str(value("JTT808_AUTHORITY_API_CLIENTS", "config/authority-clients.json")),
            vehicles_path=env.get("JTT808_AUTHORITY_API_VEHICLES") or None,
            retention_days=int(value("JTT808_AUTHORITY_API_RETENTION_DAYS", 90)),
            rate_limit_per_minute=int(value("JTT808_AUTHORITY_API_RATE_PER_MINUTE", 60)),
            max_page_size=int(value("JTT808_AUTHORITY_API_MAX_PAGE", 1000)),
            online_after_seconds=int(value("JTT808_AUTHORITY_API_ONLINE_AFTER", 300)),
            trust_proxy=_bool(value("JTT808_AUTHORITY_API_TRUST_PROXY", "true")),
        )
        config = cls(
            plain=plain,
            tls=tls,
            metrics=metrics,
            dashboard=dashboard,
            authority_api=authority_api,
            database_path=str(value("JTT808_DATABASE_PATH", "data/jtt808.sqlite3")),
            device_registry_path=str(value("JTT808_DEVICE_REGISTRY", "config/devices.json")),
            allow_inline_secrets=_bool(value("JTT808_ALLOW_INLINE_SECRETS", "false")),
            require_authentication=_bool(value("JTT808_REQUIRE_AUTH", "true")),
            disable_device_checks=_bool(value("JTT808_DISABLE_DEVICE_CHECKS", "false")),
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
        offsets = self.dashboard.gps_utc_offsets
        if not isinstance(offsets, dict) or any(
            not isinstance(terminal_id, str)
            or not terminal_id.isascii()
            or not terminal_id.isdigit()
            or len(terminal_id) not in {12, 20}
            or type(offset) is not int
            or not -840 <= offset <= 840
            for terminal_id, offset in offsets.items()
        ):
            raise ValueError(
                "dashboard GPS UTC offsets must map 12/20-digit terminal IDs "
                "to integer minutes between -840 and 840"
            )
        if not self.plain.enabled and not self.tls.enabled:
            raise ValueError("at least one JT/T 808 listener must be enabled")
        authority = self.authority_api
        if authority.enabled:
            try:
                authority_address = ipaddress.ip_address(authority.host)
            except ValueError as exc:
                raise ValueError("Authority API host must be an explicit loopback IP address") from exc
            if not authority_address.is_loopback:
                raise ValueError("Authority API host must remain loopback-only behind the HTTPS proxy")
            if not 0 <= authority.port <= 65535:
                raise ValueError("Authority API port is invalid")
            if self.dashboard.enabled and authority.port == self.dashboard.port != 0:
                raise ValueError("Authority API and dashboard ports must differ")
            if not authority.clients_path:
                raise ValueError("Authority API requires JTT808_AUTHORITY_API_CLIENTS")
            if not 1 <= authority.retention_days <= 3650:
                raise ValueError("Authority API retention days must be between 1 and 3650")
            if not 1 <= authority.rate_limit_per_minute <= 6000:
                raise ValueError("Authority API rate limit must be between 1 and 6000 per minute")
            if not 1 <= authority.max_page_size <= 1000:
                raise ValueError("Authority API max page size must be between 1 and 1000")
            if authority.online_after_seconds <= 0:
                raise ValueError("Authority API online threshold must be positive")
        for listener_name, listener in (("plain", self.plain), ("metrics", self.metrics)):
            if listener.enabled and not 0 <= listener.port <= 65535:
                raise ValueError(f"{listener_name} port is invalid")
        if self.dashboard.enabled:
            try:
                dashboard_address = ipaddress.ip_address(self.dashboard.host)
            except ValueError as exc:
                raise ValueError(
                    "dashboard host must be an explicit loopback IP address"
                ) from exc
            if not dashboard_address.is_loopback:
                raise ValueError("dashboard host must remain loopback-only")
            if not 0 <= self.dashboard.port <= 65535:
                raise ValueError("dashboard port is invalid")
            if self.dashboard.stale_after_seconds <= 0:
                raise ValueError("dashboard stale threshold must be positive")
            if self.dashboard.clock_skew_seconds <= 0:
                raise ValueError("dashboard clock-skew threshold must be positive")
            if self.dashboard.route_gap_seconds <= 0:
                raise ValueError("dashboard route-gap threshold must be positive")
            if self.dashboard.default_history_hours <= 0:
                raise ValueError("dashboard default history hours must be positive")
            if not 1 <= self.dashboard.max_locations <= 5000:
                raise ValueError("dashboard max locations must be between 1 and 5000")
            if self.dashboard.tile_url:
                tile_url = self.dashboard.tile_url
                if not all(token in tile_url for token in ("{z}", "{x}", "{y}")):
                    raise ValueError("dashboard tile URL must contain {z}, {x}, and {y}")
                parsed = urlparse(tile_url)
                if parsed.username or parsed.password or parsed.query or parsed.fragment:
                    raise ValueError(
                        "dashboard tile URL cannot contain credentials, query parameters, or fragments"
                    )
                tile_loopback = False
                if parsed.hostname:
                    try:
                        tile_loopback = ipaddress.ip_address(parsed.hostname).is_loopback
                    except ValueError:
                        tile_loopback = parsed.hostname.lower() == "localhost"
                if parsed.scheme != "https" and not (
                    parsed.scheme == "http" and tile_loopback
                ):
                    raise ValueError(
                        "dashboard tile URL must use HTTPS or a loopback HTTP host"
                    )
                if not self.dashboard.tile_attribution.strip():
                    raise ValueError("dashboard tile attribution is required when tiles are enabled")
                if any(
                    character in self.dashboard.tile_attribution for character in "<>"
                ):
                    raise ValueError("dashboard tile attribution must be plain text")
                attribution_url = urlparse(self.dashboard.tile_attribution_url)
                if (
                    attribution_url.scheme != "https"
                    or not attribution_url.netloc
                    or attribution_url.username
                    or attribution_url.password
                ):
                    raise ValueError(
                        "dashboard tile attribution URL must be an absolute HTTPS URL"
                    )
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
