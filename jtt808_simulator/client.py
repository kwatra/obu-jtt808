"""Async JT/T 808 client implementing a realistic pilot OBU session."""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path
import re
import ssl
import time
from typing import Iterator

from jtt808_server.protocol import (
    Message, ProtocolError, build_frame, encode_bcd, parse_chemito_apc, parse_frame,
)
from jtt808_server.stream import FrameStreamDecoder, StreamLimitError

from .config import SimulatorConfig, _parse_iso_time


LOGGER = logging.getLogger("jtt808_simulator")


class SimulatorError(RuntimeError):
    """The simulated OBU could not complete the expected protocol flow."""


@dataclass
class SimulatorResult:
    sessions_completed: int = 0
    registrations: int = 0
    authentications: int = 0
    heartbeats: int = 0
    locations: int = 0
    replayed_locations: int = 0
    acknowledgements: int = 0
    apc_reports: int = 0

    def as_dict(self) -> dict[str, int]:
        return asdict(self)


class _Serials:
    def __init__(self, initial: int = 1):
        self._next = initial

    def take(self) -> int:
        value = self._next
        self._next = (self._next + 1) & 0xFFFF
        return value


class OBUClient:
    def __init__(self, config: SimulatorConfig):
        config.validate()
        self.config = config
        self.result = SimulatorResult()
        self.serials = _Serials()
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._decoder = FrameStreamDecoder(max_frame_bytes=4096, max_junk_bytes=1024)
        self._pending: deque[bytes] = deque()
        self._capture_bodies: list[bytes] | None = None

    async def run(self) -> SimulatorResult:
        for session_number in range(1, self.config.traffic.sessions + 1):
            if session_number > 1 and self.config.traffic.reconnect_delay_seconds:
                await asyncio.sleep(self.config.traffic.reconnect_delay_seconds)
            await self._run_session(session_number)
            self.result.sessions_completed += 1
        return self.result

    async def _run_session(self, session_number: int) -> None:
        LOGGER.info(
            "connecting",
            extra={"fields": {
                "host": self.config.endpoint.host,
                "port": self.config.endpoint.port,
                "transport": self.config.endpoint.transport,
                "session": session_number,
                "terminal_id": self.config.terminal.terminal_id,
            }},
        )
        await self._connect()
        try:
            authentication_code = await self._register()
            await self._authenticate(authentication_code)
            await self._heartbeat()
            now = time.monotonic()
            next_location = now
            next_heartbeat = now + self.config.traffic.heartbeat_interval_seconds
            index = 0
            bodies = self._location_bodies()
            while self.config.traffic.continuous or index < self.config.traffic.location_count:
                if (
                    self.config.traffic.heartbeat_interval_seconds > 0
                    and next_heartbeat <= next_location
                ):
                    delay = next_heartbeat - time.monotonic()
                    if delay > 0:
                        await asyncio.sleep(delay)
                    await self._heartbeat()
                    next_heartbeat += self.config.traffic.heartbeat_interval_seconds
                    continue
                delay = next_location - time.monotonic()
                if delay > 0:
                    await asyncio.sleep(delay)
                try:
                    body = next(bodies)
                except StopIteration as exc:
                    raise SimulatorError("the configured location source produced no frames") from exc
                apc_body = build_apc_body(self.config, body) if self.config.apc.enabled else None
                await self._send_location(body, replay=False)
                for _ in range(self.config.traffic.replay_each_location):
                    await self._send_location(body, replay=True)
                if apc_body is not None:
                    await self._send_apc(apc_body)
                index += 1
                next_location += self.config.traffic.location_interval_seconds
        finally:
            await self._disconnect()

    async def _connect(self) -> None:
        try:
            ssl_context = self._ssl_context() if self.config.endpoint.transport == "tls" else None
        except (OSError, ssl.SSLError) as exc:
            raise SimulatorError(f"cannot create TLS client context: {exc}") from exc
        server_hostname = None
        if ssl_context is not None:
            server_hostname = self.config.tls.server_hostname or self.config.endpoint.host
        try:
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(
                    self.config.endpoint.host,
                    self.config.endpoint.port,
                    ssl=ssl_context,
                    server_hostname=server_hostname,
                ),
                timeout=self.config.endpoint.connect_timeout_seconds,
            )
        except (OSError, asyncio.TimeoutError, ssl.SSLError) as exc:
            raise SimulatorError(
                f"cannot connect to {self.config.endpoint.transport} listener "
                f"{self.config.endpoint.host}:{self.config.endpoint.port}: {exc}"
            ) from exc
        self._decoder = FrameStreamDecoder(max_frame_bytes=4096, max_junk_bytes=1024)
        self._pending.clear()

    async def _disconnect(self) -> None:
        if self._writer is not None:
            self._writer.close()
            try:
                await self._writer.wait_closed()
            except (OSError, ssl.SSLError):
                pass
        self._reader = None
        self._writer = None

    def _ssl_context(self) -> ssl.SSLContext:
        tls = self.config.tls
        if tls.insecure_skip_verify:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
            LOGGER.warning(
                "TLS certificate verification is disabled; use only for disposable local testing"
            )
        else:
            context = ssl.create_default_context(ssl.Purpose.SERVER_AUTH, cafile=tls.ca_file)
        context.minimum_version = (
            ssl.TLSVersion.TLSv1_3
            if tls.minimum_version == "TLSv1.3"
            else ssl.TLSVersion.TLSv1_2
        )
        if tls.client_certificate_file and tls.client_key_file:
            context.load_cert_chain(tls.client_certificate_file, tls.client_key_file)
        return context

    async def _register(self) -> bytes:
        serial = self.serials.take()
        response = await self._exchange(
            build_frame(
                0x0100,
                self.config.terminal.terminal_id,
                serial,
                build_registration_body(self.config),
                protocol_version=self.config.terminal.wire_protocol_version,
            ),
            expected_message_id=0x8100,
        )
        if len(response.body) < 3:
            raise SimulatorError("registration response body is shorter than three bytes")
        response_serial = int.from_bytes(response.body[:2], "big")
        result = response.body[2]
        if response_serial != serial:
            raise SimulatorError(
                f"registration response answers serial {response_serial}, expected {serial}"
            )
        if result != 0:
            raise SimulatorError(f"registration was rejected with JT/T 808 result {result}")
        authentication_code = response.body[3:]
        if not authentication_code:
            raise SimulatorError("successful registration response did not contain an authentication code")
        self.result.registrations += 1
        LOGGER.info("registration accepted", extra={"fields": {"terminal_id": self.config.terminal.terminal_id}})
        return authentication_code

    async def _authenticate(self, authentication_code: bytes) -> None:
        serial = self.serials.take()
        response = await self._exchange(
            build_frame(
                0x0102,
                self.config.terminal.terminal_id,
                serial,
                authentication_code,
                protocol_version=self.config.terminal.wire_protocol_version,
            ),
            expected_message_id=0x8001,
        )
        self._validate_common_response(response, serial, 0x0102)
        self.result.authentications += 1
        LOGGER.info("authentication accepted", extra={"fields": {"terminal_id": self.config.terminal.terminal_id}})

    async def _heartbeat(self) -> None:
        serial = self.serials.take()
        response = await self._exchange(
            build_frame(
                0x0002,
                self.config.terminal.terminal_id,
                serial,
                protocol_version=self.config.terminal.wire_protocol_version,
            ),
            expected_message_id=0x8001,
        )
        self._validate_common_response(response, serial, 0x0002)
        self.result.heartbeats += 1

    async def _send_location(self, body: bytes, *, replay: bool) -> None:
        serial = self.serials.take()
        response = await self._exchange(
            build_frame(
                0x0200,
                self.config.terminal.terminal_id,
                serial,
                body,
                protocol_version=self.config.terminal.wire_protocol_version,
            ),
            expected_message_id=0x8001,
        )
        self._validate_common_response(response, serial, 0x0200)
        self.result.locations += 1
        if replay:
            self.result.replayed_locations += 1

    async def _exchange(self, raw: bytes, *, expected_message_id: int) -> Message:
        if self._writer is None:
            raise SimulatorError("client is not connected")
        self._writer.write(raw)
        try:
            await self._writer.drain()
        except (ConnectionError, OSError) as exc:
            raise SimulatorError(f"connection failed while sending: {exc}") from exc
        response = await self._read_message()
        if response.header.message_id != expected_message_id:
            raise SimulatorError(
                f"received message 0x{response.header.message_id:04X}; "
                f"expected 0x{expected_message_id:04X}"
            )
        if response.header.terminal_id != self.config.terminal.terminal_id:
            raise SimulatorError(
                f"response terminal {response.header.terminal_id} does not match configured terminal"
            )
        self.result.acknowledgements += 1
        return response

    async def _send_apc(self, body: bytes) -> None:
        serial = self.serials.take()
        response = await self._exchange(
            build_frame(
                0x0B19,
                self.config.terminal.terminal_id,
                serial,
                body,
                protocol_version=self.config.terminal.wire_protocol_version,
            ),
            expected_message_id=0x8001,
        )
        self._validate_common_response(response, serial, 0x0B19)
        self.result.apc_reports += 1

    async def _read_message(self) -> Message:
        if self._reader is None:
            raise SimulatorError("client is not connected")
        while not self._pending:
            try:
                chunk = await asyncio.wait_for(
                    self._reader.read(4096),
                    timeout=self.config.endpoint.response_timeout_seconds,
                )
            except asyncio.TimeoutError as exc:
                raise SimulatorError("timed out waiting for a platform response") from exc
            if not chunk:
                raise SimulatorError("server closed the connection before responding")
            try:
                frames, issues = self._decoder.feed(chunk)
            except StreamLimitError as exc:
                raise SimulatorError(f"platform response stream exceeded limits: {exc}") from exc
            if issues:
                raise SimulatorError(f"platform sent malformed framing: {issues[0].detail}")
            self._pending.extend(frames)
        try:
            return parse_frame(self._pending.popleft())
        except ProtocolError as exc:
            raise SimulatorError(f"platform response is invalid ({exc.kind}): {exc.detail}") from exc

    @staticmethod
    def _validate_common_response(response: Message, serial: int, message_id: int) -> None:
        if len(response.body) != 5:
            raise SimulatorError("platform common response body is not five bytes")
        response_serial = int.from_bytes(response.body[:2], "big")
        response_message_id = int.from_bytes(response.body[2:4], "big")
        result = response.body[4]
        if (response_serial, response_message_id) != (serial, message_id):
            raise SimulatorError(
                "platform common response references "
                f"serial={response_serial}, message=0x{response_message_id:04X}; "
                f"expected serial={serial}, message=0x{message_id:04X}"
            )
        if result != 0:
            raise SimulatorError(
                f"platform rejected message 0x{message_id:04X} with result {result}"
            )

    def _location_bodies(self) -> Iterator[bytes]:
        if self.config.traffic.location_source == "capture":
            if self._capture_bodies is None:
                try:
                    self._capture_bodies = load_capture_location_bodies(
                        self.config.traffic.capture_path or "",
                        limit=self.config.traffic.capture_limit,
                    )
                except OSError as exc:
                    raise SimulatorError(f"cannot read capture source: {exc}") from exc
            if not self._capture_bodies:
                raise SimulatorError("capture contains no valid JT/T 808 0x0200 location frames")
            while True:
                yield from self._capture_bodies
        else:
            start = (
                _parse_iso_time(self.config.traffic.start_time)
                if self.config.traffic.start_time
                else datetime.now(timezone.utc)
            )
            index = 0
            while True:
                yield build_location_body(self.config, start, index)
                index += 1


async def run_simulator(config: SimulatorConfig) -> SimulatorResult:
    return await OBUClient(config).run()


def _fixed_latin1(value: str, width: int) -> bytes:
    encoded = value.encode("latin-1")
    if len(encoded) > width:
        raise ValueError(f"value {value!r} does not fit {width} bytes")
    return encoded.ljust(width, b"\x00")


def build_registration_body(config: SimulatorConfig) -> bytes:
    terminal = config.terminal
    body = terminal.province.to_bytes(2, "big") + terminal.city.to_bytes(2, "big")
    if terminal.edition == "2019":
        body += _fixed_latin1(terminal.manufacturer, 11)
        body += _fixed_latin1(terminal.model, 30)
        body += _fixed_latin1(terminal.hardware_id, 30)
    else:
        body += _fixed_latin1(terminal.manufacturer, 5)
        body += _fixed_latin1(terminal.model, 20)
        body += _fixed_latin1(terminal.hardware_id, 7)
    return body + bytes((terminal.plate_colour,)) + terminal.plate.encode("latin-1")


def _bcd_time(value: datetime) -> bytes:
    utc = value.astimezone(timezone.utc)
    return encode_bcd(utc.strftime("%y%m%d%H%M%S"), 6)


def _tlv(extension_id: int, value: bytes) -> bytes:
    if len(value) > 255:
        raise ValueError("location TLV value is too large")
    return bytes((extension_id, len(value))) + value


def build_location_body(config: SimulatorConfig, start: datetime, index: int) -> bytes:
    traffic = config.traffic
    latitude = traffic.latitude + traffic.latitude_step * index
    longitude = traffic.longitude + traffic.longitude_step * index
    if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        raise SimulatorError("synthetic coordinate steps moved the location outside valid ranges")
    status = 0x00000003
    if latitude < 0:
        status |= 0x00000004
    if longitude < 0:
        status |= 0x00000008
    timestamp = start + timedelta(seconds=traffic.timestamp_step_seconds * index)
    body = (
        (0).to_bytes(4, "big")
        + status.to_bytes(4, "big")
        + round(abs(latitude) * 1_000_000).to_bytes(4, "big")
        + round(abs(longitude) * 1_000_000).to_bytes(4, "big")
        + traffic.altitude_m.to_bytes(2, "big")
        + round(traffic.speed_kph * 10).to_bytes(2, "big")
        + traffic.direction_degrees.to_bytes(2, "big")
        + _bcd_time(timestamp)
    )
    if traffic.include_chemito_extensions:
        mileage = round((traffic.mileage_km + index * traffic.speed_kph / 120) * 10)
        voltage = round(traffic.supply_voltage_v * 10)
        body += b"".join(
            (
                _tlv(0x01, mileage.to_bytes(4, "big")),
                _tlv(0x03, round(traffic.speed_kph * 10).to_bytes(2, "big")),
                _tlv(0x25, (0).to_bytes(4, "big")),
                _tlv(0x30, bytes((traffic.signal_strength,))),
                _tlv(0x31, bytes((traffic.satellite_count,))),
                _tlv(0x14, (0).to_bytes(4, "big")),
                _tlv(0x15, (0).to_bytes(4, "big")),
                _tlv(0x17, (0).to_bytes(2, "big")),
                _tlv(0x18, (0).to_bytes(2, "big")),
                _tlv(0x16, (0).to_bytes(4, "big")),
                _tlv(0x1A, b"\x01"),
                _tlv(0x24, (0).to_bytes(4, "big")),
                _tlv(0x28, b"\x00"),
                _tlv(0x41, b"\x00\x7e"),
                _tlv(0x42, voltage.to_bytes(2, "big")),
                _tlv(0x43, (0).to_bytes(2, "big")),
                _tlv(0x50, (0).to_bytes(2, "big")),
            )
        )
    return body


def build_apc_body(config: SimulatorConfig, location_body: bytes) -> bytes:
    """Pair a synthetic APC snapshot with a location, without inferring counts."""
    apc = config.apc
    apc.validate()
    if len(location_body) < 28:
        raise SimulatorError("APC requires a location body of at least 28 bytes")
    status = int.from_bytes(location_body[4:8], "big")
    if status & 0x0C:
        raise SimulatorError("APC southern/western hemisphere encoding is unverified")
    if int.from_bytes(location_body[16:18], "big") > 32767:
        raise SimulatorError("APC altitude exceeds the signed two-byte maximum 32767")
    flags = (
        int(apc.manual_trigger)
        | (int(apc.reissued) << 1)
        | (int(bool(status & 0x02)) << 2)
        | (("ordinary", "start", "end").index(apc.station_type) << 3)
    )
    timestamp = location_body[22:28]
    body = (
        apc.line_number.to_bytes(4, "big")
        + bytes((apc.apc_upload_type, apc.business_type))
        + apc.station_number.to_bytes(4, "big")
        + bytes((apc.station_serial_number, flags))
        + location_body[8:22]
        + round(apc.mileage_km * 10).to_bytes(2, "big")
        + timestamp
        + timestamp
        + bytes((apc.door_location,))
        + apc.current_passengers.to_bytes(2, "big")
        + apc.passengers_get_on.to_bytes(2, "big")
        + apc.passengers_get_off.to_bytes(2, "big")
    )
    try:
        parse_chemito_apc(body)
    except ProtocolError as exc:
        raise SimulatorError(f"cannot pair location with APC ({exc.kind}): {exc.detail}") from exc
    return body


def load_capture_location_bodies(path: str, *, limit: int = 0) -> list[bytes]:
    capture_path = Path(path)
    paths = sorted(capture_path.glob("*.Log")) if capture_path.is_dir() else [capture_path]
    bodies: list[bytes] = []
    for current in paths:
        for line in current.read_text(encoding="latin-1").splitlines():
            text = line.strip()
            if not re.fullmatch(r"[0-9A-Fa-f]+", text) or len(text) % 2:
                continue
            raw = bytes.fromhex(text)
            if raw[:1] != b"\x7e" or raw[-1:] != b"\x7e":
                continue
            try:
                message = parse_frame(raw)
            except ProtocolError:
                continue
            if message.header.message_id == 0x0200 and message.header.encryption == 0:
                bodies.append(message.body)
                if limit and len(bodies) >= limit:
                    return bodies
    return bodies
