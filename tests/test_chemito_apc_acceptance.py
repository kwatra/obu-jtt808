import asyncio
from contextlib import closing
import ipaddress
import json
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

from jtt808_server.config import DeviceRecord, DeviceRegistry
from jtt808_server.protocol import build_frame, parse_frame
from jtt808_server.service import ConnectionSession
from tests.fixtures import AUTH_CODE, TERMINAL_ID
from tests import test_server
from tests.test_server import read_frame


class ChemitoAPCAcceptanceTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = test_server.ServerTests.asyncSetUp
    asyncTearDown = test_server.ServerTests.asyncTearDown
    _tls_context = test_server.ServerTests._tls_context

    def body(self):
        return parse_frame(bytes.fromhex((Path(__file__).parent / "data" /
            "chemito-apc-0b19-synthetic.hex").read_text(encoding="ascii"))).body

    async def test_socket_authentication_and_repeated_apc_commit_for_both_header_editions_and_transports(self):
        versioned = "00000000000000000001"
        self.service.registry = DeviceRegistry({
            terminal: DeviceRecord(terminal, AUTH_CODE, enabled=True, source_networks=())
            for terminal in (TERMINAL_ID, versioned)
        })
        expected = json.loads((Path(__file__).parent / "data" /
            "chemito-apc-0b19-synthetic.expected.json").read_text(encoding="utf-8"))
        for tls in (False, True):
            for terminal, version in ((TERMINAL_ID, None), (versioned, 1)):
                with self.subTest(tls=tls, version=version):
                    options = {"ssl": self._tls_context(), "server_hostname": "localhost"} if tls else {}
                    reader, writer = await asyncio.open_connection(
                        "127.0.0.1", self.service.bound_ports["tls" if tls else "plain"], **options)
                    try:
                        writer.write(build_frame(0x0102, terminal, 1, AUTH_CODE, protocol_version=version))
                        await writer.drain()
                        self.assertEqual(parse_frame(await asyncio.wait_for(read_frame(reader), 2)).body[4], 0)
                        for serial in (2, 2, 3):
                            raw = build_frame(0x0B19, terminal, serial, self.body(), protocol_version=version)
                            writer.write(raw)
                            await writer.drain()
                            response = parse_frame(await asyncio.wait_for(read_frame(reader), 2))
                            self.assertEqual(response.header.protocol_version, version)
                            self.assertEqual(response.body, serial.to_bytes(2, "big") + b"\x0b\x19\x00")
                            with closing(sqlite3.connect(self.service.config.database_path)) as con:
                                row = con.execute(
                                    """SELECT r.raw,r.body,r.accepted,r.error_code,m.parsed_json
                                       FROM raw_frames r JOIN messages m ON m.raw_frame_id=r.id
                                       ORDER BY r.id DESC LIMIT 1""").fetchone()
                            self.assertEqual(row[:4], (raw, self.body(), 1, None))
                            self.assertEqual(json.loads(row[4]), expected)
                    finally:
                        writer.close()
                        await writer.wait_closed()
        self.assertEqual(self.service.store.counts()["raw_frames"], 16)
        self.assertEqual(self.service.store.counts()["locations"], 0)
        self.assertIsNone(self.service.store.connection.execute(
            "SELECT name FROM sqlite_master WHERE name='apc_imports'").fetchone())

    async def test_apc_requires_enabled_identity_and_connection_authentication(self):
        for enabled, networks, authenticated, terminal, error in (
            (True, (), False, TERMINAL_ID, "session_not_authenticated"),
            (False, (), True, TERMINAL_ID, "device_not_allowed"),
            (True, (), True, "000000000099", "device_not_allowed"),
        ):
            with self.subTest(error=error, enabled=enabled, terminal=terminal):
                self.service.registry = DeviceRegistry({
                    TERMINAL_ID: DeviceRecord(TERMINAL_ID, AUTH_CODE, enabled=enabled, source_networks=networks)
                })
                raw = build_frame(0x0B19, terminal, 5, self.body())
                decision = await self.service._process_frame(
                    raw, ConnectionSession(terminal, authenticated), "plain", "127.0.0.1", 41000)
                self.assertEqual(parse_frame(decision.response).body, b"\x00\x05\x0b\x19\x01")
                row = self.service.store.connection.execute(
                    "SELECT raw,accepted,error_code FROM raw_frames ORDER BY id DESC LIMIT 1").fetchone()
                self.assertEqual(tuple(row), (raw, 0, error))

    async def test_apc_accepts_authenticated_roaming_source(self):
        self.service.registry = DeviceRegistry({
            TERMINAL_ID: DeviceRecord(
                TERMINAL_ID, AUTH_CODE,
                source_networks=(ipaddress.ip_network("192.0.2.0/24"),))
        })
        raw = build_frame(0x0B19, TERMINAL_ID, 5, self.body())
        decision = await self.service._process_frame(
            raw, ConnectionSession(TERMINAL_ID, True), "plain", "127.0.0.1", 41000)
        self.assertEqual(parse_frame(decision.response).body, b"\x00\x05\x0b\x19\x00")
        row = self.service.store.connection.execute(
            "SELECT raw,accepted,error_code FROM raw_frames ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual(tuple(row), (raw, 1, None))

    async def test_failed_apc_transaction_cannot_produce_a_success_ack(self):
        raw = build_frame(0x0B19, TERMINAL_ID, 6, self.body())
        with patch.object(self.service.store, "record_message", side_effect=sqlite3.OperationalError("disk full")):
            with self.assertRaisesRegex(sqlite3.OperationalError, "disk full"):
                await self.service._process_frame(
                    raw, ConnectionSession(TERMINAL_ID, True), "plain", "127.0.0.1", 41000)
        self.assertEqual(self.service.store.counts()["raw_frames"], 0)

    async def test_apc_bad_checksum_is_retained_without_ack(self):
        raw = bytearray(build_frame(0x0B19, TERMINAL_ID, 7, self.body()))
        raw[-2] ^= 1
        decision = await self.service._process_frame(
            bytes(raw), ConnectionSession(TERMINAL_ID, True), "plain", "127.0.0.1", 41000)
        self.assertIsNone(decision.response)
        row = self.service.store.connection.execute(
            "SELECT raw,accepted,error_code FROM raw_frames ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual(tuple(row), (bytes(raw), 0, "checksum"))
