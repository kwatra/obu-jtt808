import asyncio
from contextlib import closing
import ipaddress
import json
import sqlite3
import unittest
from unittest.mock import patch

from jtt808_server.config import DeviceRecord, DeviceRegistry
from jtt808_server.protocol import build_frame, escape, parse_frame, unescape
from jtt808_server.service import ConnectionSession
from tests.fixtures import AUTH_CODE, CAPTURED_LOCATION, TERMINAL_ID
from tests import test_server
from tests.test_can_protocol import can_body
from tests.test_server import read_frame


class CANServerTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = test_server.ServerTests.asyncSetUp
    asyncTearDown = test_server.ServerTests.asyncTearDown
    _tls_context = test_server.ServerTests._tls_context

    async def connect(self, *, tls=False):
        options = {"ssl": self._tls_context(), "server_hostname": "localhost"} if tls else {}
        reader, writer = await asyncio.open_connection(
            "127.0.0.1", self.service.bound_ports["tls" if tls else "plain"], **options,
        )
        self.addAsyncCleanup(self.close_writer, writer)
        return reader, writer

    @staticmethod
    async def close_writer(writer):
        writer.close()
        await writer.wait_closed()

    async def send(self, reader, writer, raw):
        writer.write(raw)
        await writer.drain()
        return parse_frame(await asyncio.wait_for(read_frame(reader), 2))

    async def authenticate(self, reader, writer, terminal=TERMINAL_ID, version=None):
        response = await self.send(reader, writer, build_frame(
            0x0102, terminal, 1, AUTH_CODE, protocol_version=version,
        ))
        self.assertEqual(response.body[4], 0)

    async def test_plain_tls_legacy_and_2019_commit_can_before_ack_and_keep_location_flow(self):
        versioned = "00000000000000000001"
        self.service.registry = DeviceRegistry({
            terminal: DeviceRecord(terminal, AUTH_CODE, enabled=True, source_networks=())
            for terminal in (TERMINAL_ID, versioned)
        })
        body = can_body([(0x18F00400, b"\x7e\x7d"+b"\xff"*6), (0x58FF1200, b"\x00"*8)])
        accepted_can = 0
        for tls, version in ((False, None), (True, None), (False, 1), (True, 1)):
            with self.subTest(tls=tls, version=version):
                terminal = versioned if version else TERMINAL_ID
                reader, writer = await self.connect(tls=tls)
                await self.authenticate(reader, writer, terminal, version)
                raw = build_frame(0x0705, terminal, 0x2222, body, protocol_version=version)
                for _ in range(2):
                    response = await self.send(reader, writer, raw)
                    self.assertEqual(response.header.message_id, 0x8001)
                    self.assertEqual(response.header.protocol_version, version)
                    self.assertEqual(response.body, b"\x22\x22\x07\x05\x00")
                    accepted_can += 1
                    with closing(sqlite3.connect(self.service.config.database_path)) as external:
                        rows = external.execute(
                            """SELECT r.accepted,r.duplicate,m.name,m.parsed_json FROM raw_frames r
                               JOIN messages m ON m.raw_frame_id=r.id WHERE r.message_id=1797 ORDER BY r.id"""
                        ).fetchall()
                    self.assertEqual(len(rows), accepted_can, "a separate reader sees committed data at ACK")
                    self.assertTrue(all(row[:3] == (1, 0, "can_bus_upload") for row in rows))
                    self.assertEqual(json.loads(rows[-1][3])["item_count"], 2)
                    self.assertEqual(json.loads(rows[-1][3])["items"][0]["warnings"],
                                     ["standard_flag_with_extended_identifier"])
                location = build_frame(0x0200, terminal, 0x3333, parse_frame(CAPTURED_LOCATION).body,
                                       protocol_version=version)
                self.assertEqual((await self.send(reader, writer, location)).body[2:5], b"\x02\x00\x00")
                await self.close_writer(writer)
        self.assertEqual(self.service.store.connection.execute(
            "SELECT COUNT(*) FROM raw_frames WHERE message_id=1797 AND accepted=1").fetchone()[0], 8)

    async def test_can_allows_roaming_source_but_requires_authentication_and_enabled_identity(self):
        reader, writer = await self.connect()
        raw = build_frame(0x0705, TERMINAL_ID, 10, can_body())
        self.assertEqual((await self.send(reader, writer, raw)).body[4], 1)
        self.assertEqual(self.service.store.connection.execute(
            "SELECT error_code FROM raw_frames ORDER BY id DESC LIMIT 1").fetchone()[0], "session_not_authenticated")
        await self.authenticate(reader, writer)
        self.service.registry = DeviceRegistry({
            TERMINAL_ID: DeviceRecord(TERMINAL_ID, AUTH_CODE, enabled=True,
                                      source_networks=(ipaddress.ip_network("192.0.2.0/24"),)),
        })
        self.assertEqual((await self.send(reader, writer, raw)).body[4], 0)
        self.service.registry = DeviceRegistry({
            TERMINAL_ID: DeviceRecord(TERMINAL_ID, AUTH_CODE, enabled=False),
        })
        self.assertEqual((await self.send(reader, writer, raw)).body[4], 1)
        self.assertEqual(self.service.store.connection.execute(
            "SELECT error_code FROM raw_frames ORDER BY id DESC LIMIT 1").fetchone()[0], "device_not_allowed")
        self.assertEqual(self.service.store.connection.execute(
            "SELECT COUNT(*) FROM raw_frames WHERE message_id=1797 AND accepted=1").fetchone()[0], 1)

    async def test_malformed_encrypted_and_subpackaged_can_is_retained_with_negative_ack(self):
        reader, writer = await self.connect()
        await self.authenticate(reader, writer)
        for body, options, result, error in [
            (b"short", {}, 2, "message_body"),
            (can_body([]), {}, 2, "message_body"),
            (can_body()[:-1], {}, 2, "message_body"),
            (can_body(), {"encryption": 1}, 3, "application_encryption_unsupported"),
            (can_body(), {"package_total": 1, "package_number": 1}, 3, "subpackaging_unsupported"),
        ]:
            with self.subTest(error=error):
                raw = build_frame(0x0705, TERMINAL_ID, 10, body, **options)
                response = await self.send(reader, writer, raw)
                self.assertEqual(response.body[4], result)
                row = self.service.store.connection.execute(
                    "SELECT raw,accepted,error_code FROM raw_frames ORDER BY id DESC LIMIT 1").fetchone()
                self.assertEqual(tuple(row), (raw, 0, error))
        self.assertEqual((await self.send(reader, writer, build_frame(0x0705, TERMINAL_ID, 11, can_body()))).body[4], 0)

    async def test_corrupt_can_checksum_is_not_acknowledged_and_next_frame_recovers(self):
        reader, writer = await self.connect()
        await self.authenticate(reader, writer)
        raw = build_frame(0x0705, TERMINAL_ID, 10, can_body())
        checked = bytearray(unescape(raw[1:-1]))
        checked[-1] ^= 1
        bad = b"\x7e" + escape(bytes(checked)) + b"\x7e"
        writer.write(bad)
        await writer.drain()
        with self.assertRaises(TimeoutError):
            await asyncio.wait_for(read_frame(reader), 0.15)
        self.assertEqual((await self.send(reader, writer, raw)).body[4], 0)
        row = self.service.store.connection.execute(
            "SELECT accepted,error_code FROM raw_frames WHERE raw=?", (bad,)).fetchone()
        self.assertEqual(tuple(row), (0, "checksum"))

    async def test_persistence_failure_cannot_construct_a_success_response(self):
        session = ConnectionSession(terminal_id=TERMINAL_ID, authenticated=True)
        with patch.object(self.service.store, "record_message", side_effect=sqlite3.OperationalError("synthetic disk full")), \
                patch("jtt808_server.service.build_common_response") as response:
            with self.assertRaises(sqlite3.OperationalError):
                await self.service._process_frame(
                    build_frame(0x0705, TERMINAL_ID, 10, can_body()),
                    session, "plain", "127.0.0.1", 41000,
                )
            response.assert_not_called()


if __name__ == "__main__":
    unittest.main()
