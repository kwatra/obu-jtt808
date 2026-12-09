from __future__ import annotations

import asyncio
import ipaddress
import json
from pathlib import Path
import ssl
import tempfile
import unittest
import urllib.request

from jtt808_server.config import (
    DashboardConfig,
    DeviceRecord,
    DeviceRegistry,
    ListenerConfig,
    ServerConfig,
    TLSConfig,
)
from jtt808_server.protocol import build_frame, escape, parse_frame, unescape, xor_checksum
from jtt808_server.service import JT808Service
from tests.fixtures import (
    AUTH_CODE,
    CAPTURED_AUTHENTICATION,
    CAPTURED_LOCATION,
    CAPTURED_REGISTRATION,
    TERMINAL_ID,
    generate_test_pki,
)


async def read_frame(reader: asyncio.StreamReader) -> bytes:
    while await reader.readexactly(1) != b"\x7e":
        pass
    frame = bytearray(b"\x7e")
    while True:
        byte = await reader.readexactly(1)
        frame.extend(byte)
        if byte == b"\x7e":
            return bytes(frame)


class ServerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        directory = Path(self.temporary.name)
        self.pki = generate_test_pki(directory)
        config = ServerConfig(
            plain=ListenerConfig(True, "127.0.0.1", 0),
            tls=TLSConfig(
                enabled=True,
                host="127.0.0.1",
                port=0,
                certificate_file=self.pki["server_cert"],
                key_file=self.pki["server_key"],
                client_auth="none",
                minimum_version="TLSv1.2",
            ),
            metrics=ListenerConfig(True, "127.0.0.1", 0),
            dashboard=DashboardConfig(
                enabled=True,
                host="127.0.0.1",
                port=0,
                default_history_hours=24,
            ),
            database_path=str(directory / "server.sqlite3"),
            device_registry_path=str(directory / "unused.json"),
            require_authentication=True,
            read_timeout_seconds=2,
            shutdown_grace_seconds=1,
        )
        registry = DeviceRegistry(
            {
                TERMINAL_ID: DeviceRecord(
                    TERMINAL_ID, AUTH_CODE, enabled=True, source_networks=()
                )
            }
        )
        self.service = JT808Service(config, registry=registry)
        await self.service.start()

    async def asyncTearDown(self):
        await self.service.stop()
        self.temporary.cleanup()

    def _tls_context(self) -> ssl.SSLContext:
        context = ssl.create_default_context(
            ssl.Purpose.SERVER_AUTH, cafile=self.pki["ca"]
        )
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        return context

    async def _exercise_pilot_flow(self, *, tls: bool) -> str | None:
        if tls:
            reader, writer = await asyncio.open_connection(
                "127.0.0.1",
                self.service.bound_ports["tls"],
                ssl=self._tls_context(),
                server_hostname="localhost",
            )
            negotiated = writer.get_extra_info("ssl_object").version()
        else:
            reader, writer = await asyncio.open_connection(
                "127.0.0.1", self.service.bound_ports["plain"]
            )
            negotiated = None
        try:
            writer.write(CAPTURED_REGISTRATION)
            await writer.drain()
            registration_response = parse_frame(await read_frame(reader))
            self.assertEqual(registration_response.header.message_id, 0x8100)
            self.assertEqual(registration_response.body[2], 0)
            self.assertEqual(registration_response.body[3:], AUTH_CODE)

            writer.write(CAPTURED_AUTHENTICATION)
            await writer.drain()
            authentication_response = parse_frame(await read_frame(reader))
            self.assertEqual(authentication_response.header.message_id, 0x8001)
            self.assertEqual(authentication_response.body[4], 0)

            heartbeat = build_frame(0x0002, TERMINAL_ID, 0x1234)
            writer.write(heartbeat)
            await writer.drain()
            heartbeat_response = parse_frame(await read_frame(reader))
            self.assertEqual(heartbeat_response.body[:4], b"\x12\x34\x00\x02")
            self.assertEqual(heartbeat_response.body[4], 0)

            writer.write(CAPTURED_LOCATION)
            await writer.drain()
            location_response = parse_frame(await read_frame(reader))
            self.assertEqual(location_response.body[2:5], b"\x02\x00\x00")
        finally:
            writer.close()
            await writer.wait_closed()
        return negotiated

    async def test_plain_and_tls_listeners_complete_real_pilot_flow(self):
        plain_result, negotiated = await asyncio.gather(
            self._exercise_pilot_flow(tls=False),
            self._exercise_pilot_flow(tls=True),
        )
        self.assertIsNone(plain_result)
        self.assertIn(negotiated, {"TLSv1.2", "TLSv1.3"})

        counts = self.service.store.counts()
        self.assertEqual(counts["raw_frames"], 8)
        self.assertEqual(counts["locations"], 1)
        self.assertEqual(counts["duplicates"], 1)

        ready_url = f"http://127.0.0.1:{self.service.bound_ports['metrics']}/readyz"
        status = await asyncio.to_thread(
            lambda: urllib.request.urlopen(ready_url, timeout=2).status
        )
        self.assertEqual(status, 200)
        metrics_url = f"http://127.0.0.1:{self.service.bound_ports['metrics']}/metrics"
        metrics = await asyncio.to_thread(
            lambda: urllib.request.urlopen(metrics_url, timeout=2).read().decode()
        )
        self.assertIn("jtt808_location_duplicates_total 1", metrics)

        dashboard_url = (
            f"http://127.0.0.1:{self.service.bound_ports['dashboard']}"
            "/api/dashboard?scope=all"
        )
        dashboard = await asyncio.to_thread(
            lambda: urllib.request.urlopen(dashboard_url, timeout=2).read().decode()
        )
        dashboard_payload = json.loads(dashboard)
        self.assertEqual(dashboard_payload["counts"]["received"], 8)
        self.assertEqual(dashboard_payload["counts"]["duplicates"], 1)
        self.assertEqual(len(dashboard_payload["locations"]), 1)

    async def test_bad_checksum_is_stored_and_never_acknowledged_successfully(self):
        reader, writer = await asyncio.open_connection(
            "127.0.0.1", self.service.bound_ports["plain"]
        )
        try:
            bad = bytearray(CAPTURED_AUTHENTICATION)
            bad[-2] ^= 1
            writer.write(bad)
            await writer.drain()
            with self.assertRaises(TimeoutError):
                await asyncio.wait_for(read_frame(reader), timeout=0.2)

            # The connection remains synchronized and a later valid registration
            # still receives the correct response.
            writer.write(CAPTURED_REGISTRATION)
            await writer.drain()
            self.assertEqual(parse_frame(await read_frame(reader)).header.message_id, 0x8100)
        finally:
            writer.close()
            await writer.wait_closed()
        row = self.service.store.connection.execute(
            "SELECT valid, error_code FROM raw_frames ORDER BY id LIMIT 1"
        ).fetchone()
        self.assertEqual((row["valid"], row["error_code"]), (0, "checksum"))

    async def test_unknown_device_registration_is_rejected(self):
        reader, writer = await asyncio.open_connection(
            "127.0.0.1", self.service.bound_ports["plain"]
        )
        try:
            body = parse_frame(CAPTURED_REGISTRATION).body
            unknown = build_frame(0x0100, "000000000099", 7, body)
            writer.write(unknown)
            await writer.drain()
            response = parse_frame(await read_frame(reader))
            self.assertEqual(response.header.message_id, 0x8100)
            self.assertEqual(response.body[2], 4)
            self.assertEqual(len(response.body), 3)
        finally:
            writer.close()
            await writer.wait_closed()
        row = self.service.store.connection.execute(
            """
            SELECT terminal_id, message_id, valid, accepted, error_code
            FROM raw_frames
            ORDER BY id DESC
            LIMIT 1
            """
        ).fetchone()
        self.assertEqual(
            tuple(row),
            ("000000000099", 0x0100, 1, 0, "device_not_allowed"),
        )

    async def test_roaming_source_is_accepted_and_visible_in_dashboard_log(self):
        self.service.registry = DeviceRegistry(
            {
                TERMINAL_ID: DeviceRecord(
                    TERMINAL_ID,
                    AUTH_CODE,
                    enabled=True,
                    source_networks=(ipaddress.ip_network("192.0.2.0/24"),),
                )
            }
        )
        reader, writer = await asyncio.open_connection(
            "127.0.0.1", self.service.bound_ports["plain"]
        )
        try:
            writer.write(CAPTURED_REGISTRATION)
            await writer.drain()
            response = parse_frame(await read_frame(reader))
            self.assertEqual(response.header.message_id, 0x8100)
            self.assertEqual(response.body[2], 0)
            self.assertEqual(response.body[3:], AUTH_CODE)
        finally:
            writer.close()
            await writer.wait_closed()

        row = self.service.store.connection.execute(
            """
            SELECT peer_ip, terminal_id, message_id, valid, accepted, error_code
            FROM raw_frames
            ORDER BY id DESC
            LIMIT 1
            """
        ).fetchone()
        self.assertEqual(
            tuple(row),
            ("127.0.0.1", TERMINAL_ID, 0x0100, 1, 1, None),
        )

        log_url = (
            f"http://127.0.0.1:{self.service.bound_ports['dashboard']}"
            "/api/logs?status=accepted&limit=10"
        )
        payload = await asyncio.to_thread(
            lambda: json.loads(urllib.request.urlopen(log_url, timeout=2).read())
        )
        self.assertEqual(len(payload["entries"]), 1)
        self.assertEqual(payload["entries"][0]["terminal_id"], TERMINAL_ID)
        self.assertEqual(payload["entries"][0]["message_id"], "0x0100")
        self.assertIsNone(payload["entries"][0]["error_code"])

    async def test_application_encryption_and_subpackages_are_explicitly_unsupported(self):
        reader, writer = await asyncio.open_connection(
            "127.0.0.1", self.service.bound_ports["plain"]
        )
        try:
            encrypted = build_frame(0x0002, TERMINAL_ID, 1, encryption=1)
            subpackaged = build_frame(
                0x0200,
                TERMINAL_ID,
                2,
                b"fragment",
                package_total=2,
                package_number=1,
            )
            for request in (encrypted, subpackaged):
                writer.write(request)
                await writer.drain()
                response = parse_frame(await read_frame(reader))
                self.assertEqual(response.header.message_id, 0x8001)
                self.assertEqual(response.body[4], 3)
        finally:
            writer.close()
            await writer.wait_closed()

    async def test_trustworthy_header_with_bad_body_length_gets_message_error(self):
        decoded = bytearray(unescape(CAPTURED_AUTHENTICATION[1:-1]))
        decoded[3] = 7
        decoded[-1] = xor_checksum(decoded[:-1])
        malformed = b"\x7e" + escape(bytes(decoded)) + b"\x7e"
        reader, writer = await asyncio.open_connection(
            "127.0.0.1", self.service.bound_ports["plain"]
        )
        try:
            writer.write(malformed)
            await writer.drain()
            response = parse_frame(await read_frame(reader))
            self.assertEqual(response.header.message_id, 0x8001)
            self.assertEqual(response.body[4], 2)
        finally:
            writer.close()
            await writer.wait_closed()


class MutualTLSTests(unittest.IsolatedAsyncioTestCase):
    async def test_required_mtls_rejects_no_certificate_and_accepts_test_certificate(self):
        temporary = tempfile.TemporaryDirectory()
        directory = Path(temporary.name)
        pki = generate_test_pki(directory)
        config = ServerConfig(
            plain=ListenerConfig(False, "127.0.0.1", 0),
            tls=TLSConfig(
                enabled=True,
                host="127.0.0.1",
                port=0,
                certificate_file=pki["server_cert"],
                key_file=pki["server_key"],
                ca_file=pki["ca"],
                client_auth="required",
            ),
            metrics=ListenerConfig(False, "127.0.0.1", 0),
            database_path=str(directory / "mtls.sqlite3"),
            device_registry_path=str(directory / "unused.json"),
            read_timeout_seconds=1,
            shutdown_grace_seconds=1,
        )
        registry = DeviceRegistry(
            {TERMINAL_ID: DeviceRecord(TERMINAL_ID, AUTH_CODE)}
        )
        service = JT808Service(config, registry=registry)
        await service.start()
        try:
            no_client = ssl.create_default_context(ssl.Purpose.SERVER_AUTH, cafile=pki["ca"])
            with self.assertRaises((ConnectionError, ssl.SSLError, asyncio.IncompleteReadError)):
                reader, writer = await asyncio.open_connection(
                    "127.0.0.1",
                    service.bound_ports["tls"],
                    ssl=no_client,
                    server_hostname="localhost",
                )
                writer.write(CAPTURED_REGISTRATION)
                await writer.drain()
                await read_frame(reader)

            client = ssl.create_default_context(ssl.Purpose.SERVER_AUTH, cafile=pki["ca"])
            client.load_cert_chain(pki["client_cert"], pki["client_key"])
            reader, writer = await asyncio.open_connection(
                "127.0.0.1",
                service.bound_ports["tls"],
                ssl=client,
                server_hostname="localhost",
            )
            try:
                writer.write(CAPTURED_REGISTRATION)
                await writer.drain()
                self.assertEqual(parse_frame(await read_frame(reader)).header.message_id, 0x8100)
            finally:
                writer.close()
                await writer.wait_closed()
        finally:
            await service.stop()
            temporary.cleanup()


if __name__ == "__main__":
    unittest.main()
