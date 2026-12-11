"""JSON configuration and validation for the OBU simulator."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime
import json
import math
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class EndpointConfig:
    host: str = "127.0.0.1"
    port: int = 6807
    transport: str = "plain"
    connect_timeout_seconds: float = 10.0
    response_timeout_seconds: float = 10.0


@dataclass(frozen=True)
class ClientTLSConfig:
    ca_file: str | None = None
    server_hostname: str | None = None
    client_certificate_file: str | None = None
    client_key_file: str | None = None
    minimum_version: str = "TLSv1.2"
    insecure_skip_verify: bool = False


@dataclass(frozen=True)
class TerminalConfig:
    terminal_id: str = "000000000001"
    edition: str = "legacy"
    protocol_version: int = 1
    province: int = 0
    city: int = 0
    manufacturer: str = "SIM01"
    model: str = "CODEX-JTT808-SIM"
    hardware_id: str = "SIM0001"
    plate_colour: int = 0
    plate: str = "TEST-BUS-1"

    @property
    def wire_protocol_version(self) -> int | None:
        return self.protocol_version if self.edition == "2019" else None


@dataclass(frozen=True)
class TrafficConfig:
    location_source: str = "synthetic"
    location_count: int = 5
    continuous: bool = False
    location_interval_seconds: float = 1.0
    heartbeat_interval_seconds: float = 30.0
    sessions: int = 1
    reconnect_delay_seconds: float = 1.0
    replay_each_location: int = 0
    start_time: str | None = None
    timestamp_step_seconds: int = 30
    latitude: float = 12.9716
    longitude: float = 77.5946
    latitude_step: float = 0.0001
    longitude_step: float = 0.0001
    altitude_m: int = 920
    speed_kph: float = 36.0
    direction_degrees: int = 90
    mileage_km: float = 100.0
    satellite_count: int = 8
    signal_strength: int = 31
    supply_voltage_v: float = 24.8
    include_chemito_extensions: bool = True
    capture_path: str | None = None
    capture_limit: int = 0


@dataclass(frozen=True)
class APCConfig:
    enabled: bool = False
    line_number: int = 885
    apc_upload_type: int = 0
    business_type: int = 1
    station_number: int = 3
    station_serial_number: int = 1
    manual_trigger: bool = False
    reissued: bool = False
    station_type: str = "ordinary"
    mileage_km: float = 0.0
    door_location: int = 1
    current_passengers: int = 25
    passengers_get_on: int = 8
    passengers_get_off: int = 3

    def validate(self) -> None:
        for name in ("enabled", "manual_trigger", "reissued"):
            if not isinstance(getattr(self, name), bool):
                raise ValueError(f"apc.{name} must be a boolean")
        for name, minimum, maximum in (
            ("line_number", 0, 0xFFFFFFFF),
            ("apc_upload_type", 0, 3),
            ("business_type", 0, 255),
            ("station_number", 0, 0xFFFFFFFF),
            ("station_serial_number", 0, 255),
            ("door_location", 1, 8),
            ("current_passengers", 0, 65535),
            ("passengers_get_on", 0, 65535),
            ("passengers_get_off", 0, 65535),
        ):
            value = getattr(self, name)
            if type(value) is not int or not minimum <= value <= maximum:
                raise ValueError(f"apc.{name} must be an integer between {minimum} and {maximum}")
        if self.station_type not in ("ordinary", "start", "end"):
            raise ValueError("apc.station_type must be 'ordinary', 'start', or 'end'")
        if (
            type(self.mileage_km) not in (int, float)
            or not 0 <= self.mileage_km <= 6553.5
            or not math.isfinite(self.mileage_km)
        ):
            raise ValueError("apc.mileage_km must be a finite number between 0 and 6553.5")


@dataclass(frozen=True)
class SimulatorConfig:
    endpoint: EndpointConfig = field(default_factory=EndpointConfig)
    tls: ClientTLSConfig = field(default_factory=ClientTLSConfig)
    terminal: TerminalConfig = field(default_factory=TerminalConfig)
    traffic: TrafficConfig = field(default_factory=TrafficConfig)
    log_level: str = "INFO"
    apc: APCConfig = field(default_factory=APCConfig)

    def validate(self) -> None:
        self.apc.validate()
        if not self.endpoint.host:
            raise ValueError("server host cannot be empty")
        if not 1 <= self.endpoint.port <= 65535:
            raise ValueError("server port must be between 1 and 65535")
        if self.endpoint.transport not in {"plain", "tls"}:
            raise ValueError("server transport must be 'plain' or 'tls'")
        if self.endpoint.connect_timeout_seconds <= 0 or self.endpoint.response_timeout_seconds <= 0:
            raise ValueError("connection and response timeouts must be positive")
        if self.terminal.edition not in {"legacy", "2019"}:
            raise ValueError("terminal edition must be 'legacy' or '2019'")
        identity_length = 20 if self.terminal.edition == "2019" else 12
        if not self.terminal.terminal_id.isdigit() or len(self.terminal.terminal_id) != identity_length:
            raise ValueError(
                f"terminal_id must contain exactly {identity_length} decimal digits for {self.terminal.edition}"
            )
        if not 0 <= self.terminal.protocol_version <= 255:
            raise ValueError("protocol_version must fit one byte")
        for name, value in (("province", self.terminal.province), ("city", self.terminal.city)):
            if not 0 <= value <= 65535:
                raise ValueError(f"{name} must fit two bytes")
        if not 0 <= self.terminal.plate_colour <= 255:
            raise ValueError("plate_colour must fit one byte")
        manufacturer_width, model_width, hardware_width = (
            (11, 30, 30) if self.terminal.edition == "2019" else (5, 20, 7)
        )
        _check_latin1_field("manufacturer", self.terminal.manufacturer, manufacturer_width)
        _check_latin1_field("model", self.terminal.model, model_width)
        _check_latin1_field("hardware_id", self.terminal.hardware_id, hardware_width)
        self.terminal.plate.encode("latin-1")
        if self.endpoint.transport == "tls":
            if self.tls.minimum_version not in {"TLSv1.2", "TLSv1.3"}:
                raise ValueError("TLS minimum version must be TLSv1.2 or TLSv1.3")
            if not self.tls.insecure_skip_verify and not self.tls.ca_file:
                raise ValueError("verified TLS requires tls.ca_file")
            if bool(self.tls.client_certificate_file) != bool(self.tls.client_key_file):
                raise ValueError("mTLS client certificate and key must be configured together")
        if self.traffic.location_source not in {"synthetic", "capture"}:
            raise ValueError("location_source must be 'synthetic' or 'capture'")
        if self.traffic.location_source == "capture" and not self.traffic.capture_path:
            raise ValueError("capture location source requires capture_path")
        if self.traffic.location_count < 0 or self.traffic.capture_limit < 0:
            raise ValueError("location_count and capture_limit cannot be negative")
        if not self.traffic.continuous and self.traffic.location_count == 0:
            raise ValueError("finite traffic requires location_count greater than zero")
        if self.traffic.location_interval_seconds < 0 or self.traffic.heartbeat_interval_seconds < 0:
            raise ValueError("traffic intervals cannot be negative")
        if self.traffic.sessions <= 0 or self.traffic.replay_each_location < 0:
            raise ValueError("sessions must be positive and replay count cannot be negative")
        if self.traffic.reconnect_delay_seconds < 0 or self.traffic.timestamp_step_seconds < 0:
            raise ValueError("reconnect delay and timestamp step cannot be negative")
        if self.traffic.start_time is not None:
            _parse_iso_time(self.traffic.start_time)
        if not -90 <= self.traffic.latitude <= 90 or not -180 <= self.traffic.longitude <= 180:
            raise ValueError("latitude/longitude are outside valid ranges")
        if not 0 <= self.traffic.altitude_m <= 65535:
            raise ValueError("altitude_m must fit two bytes")
        if not 0 <= self.traffic.speed_kph <= 6553.5:
            raise ValueError("speed_kph is outside the JT/T 808 two-byte field")
        if not 0 <= self.traffic.mileage_km <= 429_496_729.5:
            raise ValueError("mileage_km is outside the four-byte extension field")
        if not 0 <= self.traffic.supply_voltage_v <= 6553.5:
            raise ValueError("supply_voltage_v is outside the two-byte extension field")
        if not 0 <= self.traffic.direction_degrees <= 359:
            raise ValueError("direction_degrees must be between 0 and 359")
        if not 0 <= self.traffic.satellite_count <= 255 or not 0 <= self.traffic.signal_strength <= 255:
            raise ValueError("satellite_count and signal_strength must fit one byte")
        if self.apc.enabled and self.traffic.location_source == "synthetic":
            if self.traffic.latitude < 0 or self.traffic.longitude < 0:
                raise ValueError("APC southern/western hemisphere encoding is unverified")
            if self.traffic.altitude_m > 32767:
                raise ValueError("APC altitude must fit a signed two-byte field (maximum 32767)")


def _check_latin1_field(name: str, value: str, width: int) -> None:
    encoded = value.encode("latin-1")
    if len(encoded) > width:
        raise ValueError(f"{name} exceeds the {width}-byte {name} field")


def _parse_iso_time(value: str) -> datetime:
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        raise ValueError("traffic.start_time must include a timezone, normally Z")
    return parsed


def _object(data: dict[str, Any], name: str) -> dict[str, Any]:
    value = data.get(name, {})
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a JSON object")
    return value


def _construct(dataclass_type: type, raw: dict[str, Any], section: str):
    allowed = set(dataclass_type.__dataclass_fields__)
    unknown = set(raw) - allowed
    if unknown:
        raise ValueError(f"unknown {section} configuration keys: {', '.join(sorted(unknown))}")
    return dataclass_type(**raw)


def load_simulator_config(path: str | Path) -> SimulatorConfig:
    config_path = Path(path)
    data = json.loads(config_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("simulator configuration must be a JSON object")
    unknown = set(data) - {"server", "tls", "terminal", "traffic", "log_level", "apc"}
    if unknown:
        raise ValueError(f"unknown top-level configuration keys: {', '.join(sorted(unknown))}")
    config = SimulatorConfig(
        endpoint=_construct(EndpointConfig, _object(data, "server"), "server"),
        tls=_construct(ClientTLSConfig, _object(data, "tls"), "tls"),
        terminal=_construct(TerminalConfig, _object(data, "terminal"), "terminal"),
        traffic=_construct(TrafficConfig, _object(data, "traffic"), "traffic"),
        log_level=str(data.get("log_level", "INFO")).upper(),
        apc=_construct(APCConfig, _object(data, "apc"), "apc"),
    )
    config.validate()
    return config


def with_endpoint_overrides(
    config: SimulatorConfig,
    *,
    host: str | None = None,
    port: int | None = None,
    transport: str | None = None,
) -> SimulatorConfig:
    if host is None and port is None and transport is None:
        return config
    updated = replace(
        config,
        endpoint=replace(
            config.endpoint,
            host=config.endpoint.host if host is None else host,
            port=config.endpoint.port if port is None else port,
            transport=config.endpoint.transport if transport is None else transport,
        ),
    )
    updated.validate()
    return updated


def with_linear_route(
    config: SimulatorConfig,
    *,
    start: tuple[float, float] | None,
    end: tuple[float, float] | None,
) -> SimulatorConfig:
    if start is None and end is None:
        return config
    if start is None or end is None:
        raise ValueError("--start-location and --end-location must be supplied together")

    start_latitude, start_longitude = start
    end_latitude, end_longitude = end
    for name, latitude, longitude in (
        ("start", start_latitude, start_longitude),
        ("end", end_latitude, end_longitude),
    ):
        if (
            not math.isfinite(latitude)
            or not math.isfinite(longitude)
            or not -90 <= latitude <= 90
            or not -180 <= longitude <= 180
        ):
            raise ValueError(f"{name} location is outside valid latitude/longitude ranges")

    point_count = 10
    intervals = point_count - 1
    updated = replace(
        config,
        traffic=replace(
            config.traffic,
            location_source="synthetic",
            location_count=point_count,
            continuous=False,
            sessions=1,
            replay_each_location=0,
            latitude=start_latitude,
            longitude=start_longitude,
            latitude_step=(end_latitude - start_latitude) / intervals,
            longitude_step=(end_longitude - start_longitude) / intervals,
        ),
    )
    updated.validate()
    return updated
