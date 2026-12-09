"""Async plain-TCP and TLS JT/T 808 service."""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass
import hmac
import logging
import ssl
import time
from typing import Any

from .authority_api import AuthorityAPIServer
from .config import DeviceRegistry, ServerConfig, TLSConfig
from .dashboard import DashboardServer
from .observability import HealthServer, Metrics
from .protocol import (
    MESSAGE_NAMES,
    REGISTRATION_OK,
    REGISTRATION_TERMINAL_NOT_FOUND,
    RESULT_FAIL,
    RESULT_MESSAGE_ERROR,
    RESULT_OK,
    RESULT_UNSUPPORTED,
    Message,
    ProtocolError,
    build_common_response,
    build_registration_response,
    parse_frame,
    parse_message_body,
)
from .storage import SQLiteStore
from .stream import FrameStreamDecoder, StreamIssue, StreamLimitError


LOG = logging.getLogger("jtt808.server")

UNCHECKED_REGISTRATION_TOKEN = b"DEVICE-CHECKS-DISABLED"

SUPPORTED_UPLINKS = {
    0x0001,
    0x0002,
    0x0100,
    0x0102,
    0x0107,
    0x0200,
    0x0705,
    0x0B12,
    0x0B19,
    0x0FF0,
}


@dataclass
class ConnectionSession:
    terminal_id: str | None = None
    authenticated: bool = False


@dataclass(frozen=True)
class ProcessingDecision:
    response: bytes | None
    close_connection: bool = False


class TLSContextManager:
    def __init__(self, config: TLSConfig):
        self.config = config
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self._configure()

    def _configure(self) -> None:
        if self.config.minimum_version == "TLSv1.3":
            self.context.minimum_version = ssl.TLSVersion.TLSv1_3
        else:
            self.context.minimum_version = ssl.TLSVersion.TLSv1_2
        self.context.options |= ssl.OP_NO_COMPRESSION
        self.context.load_cert_chain(
            certfile=str(self.config.certificate_file),
            keyfile=str(self.config.key_file),
        )
        if self.config.client_auth != "none" and self.config.ca_file:
            self.context.load_verify_locations(cafile=self.config.ca_file)
        self.context.verify_mode = {
            "none": ssl.CERT_NONE,
            "optional": ssl.CERT_OPTIONAL,
            "required": ssl.CERT_REQUIRED,
        }[self.config.client_auth]

    def reload(self) -> None:
        """Reload certificate/key/CA into the live context for new handshakes."""
        self._configure()


class JT808Service:
    def __init__(
        self,
        config: ServerConfig,
        *,
        registry: DeviceRegistry | None = None,
        store: SQLiteStore | None = None,
        metrics: Metrics | None = None,
    ):
        config.validate()
        self.config = config
        self.registry = registry
        self.store = store or SQLiteStore(config.database_path)
        self.metrics = metrics or Metrics()
        self.health_server: HealthServer | None = None
        self.dashboard_server: DashboardServer | None = None
        self.authority_api_server: AuthorityAPIServer | None = None
        self.tls_manager: TLSContextManager | None = None
        self.servers: dict[str, asyncio.AbstractServer] = {}
        self.bound_ports: dict[str, int] = {}
        self._connections: set[asyncio.Task[Any]] = set()
        self._ready = False
        self._stopping = False
        self._platform_serial = 0

    async def start(self) -> None:
        if self.registry is None:
            self.registry = DeviceRegistry() if self.config.disable_device_checks else DeviceRegistry.load(
                self.config.device_registry_path,
                allow_inline_secrets=self.config.allow_inline_secrets,
            )
        self.store.open()

        if self.config.plain.enabled:
            server = await asyncio.start_server(
                lambda reader, writer: self._handle_connection(reader, writer, "plain"),
                self.config.plain.host,
                self.config.plain.port,
                start_serving=True,
            )
            self.servers["plain"] = server
            self.bound_ports["plain"] = int(server.sockets[0].getsockname()[1])

        if self.config.tls.enabled:
            self.tls_manager = TLSContextManager(self.config.tls)
            server = await asyncio.start_server(
                lambda reader, writer: self._handle_connection(reader, writer, "tls"),
                self.config.tls.host,
                self.config.tls.port,
                ssl=self.tls_manager.context,
                ssl_handshake_timeout=self.config.tls.handshake_timeout_seconds,
                start_serving=True,
            )
            self.servers["tls"] = server
            self.bound_ports["tls"] = int(server.sockets[0].getsockname()[1])

        if self.config.metrics.enabled:
            self.health_server = HealthServer(
                self.config.metrics.host,
                self.config.metrics.port,
                self.metrics,
                self._readiness,
            )
            self.health_server.start()
            self.bound_ports["metrics"] = self.health_server.port

        if self.config.dashboard.enabled:
            self.dashboard_server = DashboardServer(
                self.config.dashboard,
                self.config.database_path,
                self.metrics,
                self._readiness,
            )
            self.dashboard_server.start()
            self.bound_ports["dashboard"] = self.dashboard_server.port

        if self.config.authority_api.enabled:
            self.authority_api_server = AuthorityAPIServer(
                self.config.authority_api,
                self.config.dashboard,
                self.config.database_path,
                self.metrics,
            )
            self.authority_api_server.start()
            self.bound_ports["authority_api"] = self.authority_api_server.port

        self._ready = True
        self.metrics.set_gauge("ready", 1)
        self.metrics.set_gauge("configured_devices", len(self.registry))
        self.metrics.set_gauge("device_checks_disabled", int(self.config.disable_device_checks))
        if self.config.disable_device_checks:
            LOG.warning(
                "device_checks_disabled",
                extra={"fields": {
                    "event": "device_checks_disabled",
                    "warning": "Registry admission and device authentication are bypassed; telemetry is unverified",
                }},
            )
        LOG.info(
            "service_started",
            extra={
                "fields": {
                    "event": "service_started",
                    "listeners": self.bound_ports,
                    "configured_devices": len(self.registry),
                }
            },
        )

    async def stop(self) -> None:
        if self._stopping:
            return
        self._stopping = True
        self._ready = False
        self.metrics.set_gauge("ready", 0)
        for server in self.servers.values():
            server.close()
        await asyncio.gather(
            *(server.wait_closed() for server in self.servers.values()),
            return_exceptions=True,
        )
        self.servers.clear()

        tasks = [task for task in self._connections if not task.done()]
        if tasks:
            done, pending = await asyncio.wait(
                tasks, timeout=self.config.shutdown_grace_seconds
            )
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            self.metrics.increment("graceful_connections_completed_total", len(done))

        if self.authority_api_server is not None:
            self.authority_api_server.stop()
            self.authority_api_server = None
        if self.dashboard_server is not None:
            self.dashboard_server.stop()
            self.dashboard_server = None
        if self.health_server is not None:
            self.health_server.stop()
            self.health_server = None
        self.store.close()
        LOG.info("service_stopped", extra={"fields": {"event": "service_stopped"}})

    def reload(self) -> None:
        registry = DeviceRegistry() if self.config.disable_device_checks else DeviceRegistry.load(
            self.config.device_registry_path,
            allow_inline_secrets=self.config.allow_inline_secrets,
        )
        if self.tls_manager is not None:
            self.tls_manager.reload()
        if self.authority_api_server is not None:
            self.authority_api_server.reload()
        self.registry = registry
        self.metrics.set_gauge("configured_devices", len(registry))
        self.metrics.increment("reloads_total")
        LOG.info(
            "configuration_reloaded",
            extra={
                "fields": {
                    "event": "configuration_reloaded",
                    "configured_devices": len(registry),
                    "tls_certificate_reloaded": self.tls_manager is not None,
                }
            },
        )

    def _readiness(self) -> tuple[bool, dict[str, Any]]:
        ready = self._ready and bool(self.servers)
        return ready, {
            "listeners": sorted(self.servers),
            "database": "open" if self.store.connection is not None else "closed",
        }

    def _next_serial(self) -> int:
        self._platform_serial = (self._platform_serial + 1) & 0xFFFF
        return self._platform_serial

    async def _handle_connection(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, listener: str
    ) -> None:
        task = asyncio.current_task()
        assert task is not None
        if len(self._connections) >= self.config.max_connections:
            self.metrics.increment("connections_rejected_total", reason="capacity", listener=listener)
            writer.close()
            await writer.wait_closed()
            return
        self._connections.add(task)
        self.metrics.set_gauge("active_connections", len(self._connections))
        self.metrics.increment("connections_total", listener=listener)

        peer = writer.get_extra_info("peername") or ("unknown", 0)
        peer_ip, peer_port = str(peer[0]), int(peer[1])
        session = ConnectionSession()
        decoder = FrameStreamDecoder(
            max_frame_bytes=self.config.max_frame_bytes,
            max_junk_bytes=self.config.max_junk_bytes,
        )
        recent_frames: deque[float] = deque()
        LOG.info(
            "connection_opened",
            extra={
                "fields": {
                    "event": "connection_opened",
                    "listener": listener,
                    "peer_ip": peer_ip,
                    "peer_port": peer_port,
                }
            },
        )
        try:
            while not self._stopping:
                try:
                    chunk = await asyncio.wait_for(
                        reader.read(4096), timeout=self.config.read_timeout_seconds
                    )
                except TimeoutError:
                    self.metrics.increment("connections_closed_total", reason="read_timeout", listener=listener)
                    break
                if not chunk:
                    break
                try:
                    frames, issues = decoder.feed(chunk)
                except StreamLimitError as exc:
                    self.metrics.increment("connections_closed_total", reason="junk_limit", listener=listener)
                    LOG.warning(
                        "non_protocol_limit",
                        extra={
                            "fields": {
                                "event": "non_protocol_limit",
                                "listener": listener,
                                "peer_ip": peer_ip,
                                "detail": str(exc),
                            }
                        },
                    )
                    break
                for issue in issues:
                    self._store_stream_issue(issue, listener, peer_ip, peer_port)
                for raw in frames:
                    now = time.monotonic()
                    while recent_frames and recent_frames[0] < now - 60:
                        recent_frames.popleft()
                    if len(recent_frames) >= self.config.max_frames_per_connection_minute:
                        self.metrics.increment("connections_closed_total", reason="rate_limit", listener=listener)
                        return
                    recent_frames.append(now)
                    decision = await self._process_frame(
                        raw, session, listener, peer_ip, peer_port
                    )
                    if decision.response is not None:
                        writer.write(decision.response)
                        await writer.drain()
                        self.metrics.increment("responses_sent_total", listener=listener)
                    if decision.close_connection:
                        return
        except (ConnectionError, asyncio.CancelledError):
            if not self._stopping:
                self.metrics.increment("connections_closed_total", reason="connection_error", listener=listener)
        finally:
            issue = decoder.finish()
            if issue is not None:
                self._store_stream_issue(issue, listener, peer_ip, peer_port)
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass
            self._connections.discard(task)
            self.metrics.set_gauge("active_connections", len(self._connections))
            LOG.info(
                "connection_closed",
                extra={
                    "fields": {
                        "event": "connection_closed",
                        "listener": listener,
                        "peer_ip": peer_ip,
                        "peer_port": peer_port,
                        "terminal_id": session.terminal_id,
                    }
                },
            )

    def _store_stream_issue(
        self, issue: StreamIssue, listener: str, peer_ip: str, peer_port: int
    ) -> None:
        self.store.record_invalid(
            issue.raw_prefix,
            listener=listener,
            peer_ip=peer_ip,
            peer_port=peer_port,
            error_code=issue.kind,
            error_detail=issue.detail,
        )
        self.metrics.increment("frames_rejected_total", reason=issue.kind, listener=listener)

    async def _process_frame(
        self,
        raw: bytes,
        session: ConnectionSession,
        listener: str,
        peer_ip: str,
        peer_port: int,
    ) -> ProcessingDecision:
        try:
            message = parse_frame(raw)
        except ProtocolError as exc:
            self.store.record_invalid(
                raw,
                listener=listener,
                peer_ip=peer_ip,
                peer_port=peer_port,
                error_code=exc.kind,
                error_detail=exc.detail,
                header=exc.header,
                checksum_ok=False if exc.kind == "checksum" else (True if exc.header else None),
            )
            self.metrics.increment("frames_rejected_total", reason=exc.kind, listener=listener)
            response = None
            if exc.header is not None:
                response = build_common_response(
                    exc.header, self._next_serial(), RESULT_MESSAGE_ERROR
                )
            return ProcessingDecision(response)

        header = message.header
        self.metrics.increment(
            "frames_total",
            listener=listener,
            message_id=f"0x{header.message_id:04X}",
            edition=header.edition,
        )

        if session.terminal_id is None:
            session.terminal_id = header.terminal_id
        elif session.terminal_id != header.terminal_id:
            self._record_rejected_message(
                message,
                {"raw_hex": message.body.hex().upper()},
                listener,
                peer_ip,
                peer_port,
                "connection_identity_changed",
                "one connection presented more than one terminal identity",
            )
            return ProcessingDecision(
                build_common_response(header, self._next_serial(), RESULT_FAIL), True
            )

        assert self.registry is not None
        device = self.registry.get(header.terminal_id)
        checks_disabled = self.config.disable_device_checks
        identity_allowed = checks_disabled or device is not None

        if header.encryption:
            self._record_rejected_message(
                message,
                {"raw_hex": message.body.hex().upper(), "encryption_selector": header.encryption},
                listener,
                peer_ip,
                peer_port,
                "application_encryption_unsupported",
                f"JT/T 808 encryption selector {header.encryption} is unsupported",
            )
            return ProcessingDecision(
                build_common_response(header, self._next_serial(), RESULT_UNSUPPORTED)
            )

        if header.subpackaged:
            self._record_rejected_message(
                message,
                {
                    "raw_hex": message.body.hex().upper(),
                    "package_total": header.package_total,
                    "package_number": header.package_number,
                },
                listener,
                peer_ip,
                peer_port,
                "subpackaging_unsupported",
                "subpackage header parsed but pilot service does not reassemble bodies",
            )
            return ProcessingDecision(
                build_common_response(header, self._next_serial(), RESULT_UNSUPPORTED)
            )

        try:
            parsed = parse_message_body(message)
        except ProtocolError as exc:
            self._record_rejected_message(
                message,
                {"raw_hex": message.body.hex().upper()},
                listener,
                peer_ip,
                peer_port,
                exc.kind,
                exc.detail,
            )
            return ProcessingDecision(
                build_common_response(header, self._next_serial(), RESULT_MESSAGE_ERROR)
            )

        if header.message_id not in SUPPORTED_UPLINKS:
            self._record_rejected_message(
                message,
                parsed,
                listener,
                peer_ip,
                peer_port,
                "message_unsupported",
                f"message 0x{header.message_id:04X} is not implemented",
            )
            return ProcessingDecision(
                build_common_response(header, self._next_serial(), RESULT_UNSUPPORTED)
            )

        if header.message_id == 0x0100:
            if not identity_allowed:
                self._record_rejected_message(
                    message,
                    parsed,
                    listener,
                    peer_ip,
                    peer_port,
                    "device_not_allowed",
                    "terminal is unknown or disabled",
                )
                return ProcessingDecision(
                    build_registration_response(
                        header,
                        self._next_serial(),
                        REGISTRATION_TERMINAL_NOT_FOUND,
                    )
                )
            result = self.store.record_message(
                message,
                parsed,
                listener=listener,
                peer_ip=peer_ip,
                peer_port=peer_port,
                accepted=True,
                message_name=MESSAGE_NAMES[header.message_id],
            )
            self._record_store_metrics(result)
            return ProcessingDecision(
                build_registration_response(
                    header,
                    self._next_serial(),
                    REGISTRATION_OK,
                    UNCHECKED_REGISTRATION_TOKEN if checks_disabled else device.authentication_code,
                )
            )

        if header.message_id == 0x0102:
            supplied = message.body
            authenticated = checks_disabled or bool(
                identity_allowed
                and device is not None
                and hmac.compare_digest(device.authentication_code, supplied)
            )
            safe_parsed = {
                "authentication_code_length": len(supplied),
                "matched": None if checks_disabled else authenticated,
            }
            if checks_disabled:
                safe_parsed["device_checks_disabled"] = True
            result = self.store.record_message(
                message,
                safe_parsed,
                listener=listener,
                peer_ip=peer_ip,
                peer_port=peer_port,
                accepted=authenticated,
                message_name=MESSAGE_NAMES[header.message_id],
                error_code=None if authenticated else "authentication_failed",
                error_detail=None if authenticated else "authentication code did not match or terminal is unknown or disabled",
            )
            self._record_store_metrics(result)
            session.authenticated = authenticated
            self.metrics.increment(
                "authentication_total",
                result="bypassed" if checks_disabled else "success" if authenticated else "failure",
            )
            return ProcessingDecision(
                build_common_response(
                    header,
                    self._next_serial(),
                    RESULT_OK if authenticated else RESULT_FAIL,
                )
            )

        if not identity_allowed:
            self._record_rejected_message(
                message,
                parsed,
                listener,
                peer_ip,
                peer_port,
                "device_not_allowed",
                "terminal is unknown or disabled",
            )
            if header.message_id == 0x0001:
                return ProcessingDecision(None)
            return ProcessingDecision(
                build_common_response(header, self._next_serial(), RESULT_FAIL)
            )

        if not checks_disabled and self.config.require_authentication and not session.authenticated:
            self._record_rejected_message(
                message,
                parsed,
                listener,
                peer_ip,
                peer_port,
                "session_not_authenticated",
                "message arrived before successful terminal authentication",
            )
            if header.message_id == 0x0001:
                return ProcessingDecision(None)
            return ProcessingDecision(
                build_common_response(header, self._next_serial(), RESULT_FAIL)
            )

        result = self.store.record_message(
            message,
            parsed,
            listener=listener,
            peer_ip=peer_ip,
            peer_port=peer_port,
            accepted=True,
            message_name=MESSAGE_NAMES[header.message_id],
        )
        self._record_store_metrics(result)
        LOG.info(
            "message_accepted",
            extra={
                "fields": {
                    "event": "message_accepted",
                    "listener": listener,
                    "peer_ip": peer_ip,
                    "terminal_id": header.terminal_id,
                    "message_id": f"0x{header.message_id:04X}",
                    "serial": header.serial,
                    "duplicate": result.duplicate,
                }
            },
        )
        # 0x0001 is itself the terminal's response to a platform command.  A
        # response to it would create an acknowledgement loop.
        if header.message_id == 0x0001:
            return ProcessingDecision(None)
        return ProcessingDecision(
            build_common_response(header, self._next_serial(), RESULT_OK)
        )

    def _record_rejected_message(
        self,
        message: Message,
        parsed: dict[str, Any],
        listener: str,
        peer_ip: str,
        peer_port: int,
        error_code: str,
        error_detail: str,
    ) -> None:
        result = self.store.record_message(
            message,
            parsed,
            listener=listener,
            peer_ip=peer_ip,
            peer_port=peer_port,
            accepted=False,
            message_name=MESSAGE_NAMES.get(
                message.header.message_id,
                f"unknown_0x{message.header.message_id:04X}",
            ),
            error_code=error_code,
            error_detail=error_detail,
        )
        self._record_store_metrics(result)
        self.metrics.increment("frames_rejected_total", reason=error_code, listener=listener)
        LOG.warning(
            "message_rejected",
            extra={
                "fields": {
                    "event": "message_rejected",
                    "listener": listener,
                    "peer_ip": peer_ip,
                    "terminal_id": message.header.terminal_id,
                    "message_id": f"0x{message.header.message_id:04X}",
                    "serial": message.header.serial,
                    "reason": error_code,
                }
            },
        )

    def _record_store_metrics(self, result: Any) -> None:
        self.metrics.increment("raw_frames_persisted_total")
        if result.duplicate:
            self.metrics.increment("location_duplicates_total")
        if result.timestamp_conflict:
            self.metrics.increment("location_timestamp_conflicts_total")
