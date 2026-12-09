import asyncio
from contextlib import closing, redirect_stdout
from dataclasses import replace
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from jtt808_server.cli import _load_and_check, main
from jtt808_server.config import DeviceRecord, DeviceRegistry, ListenerConfig, ServerConfig
from jtt808_server.protocol import build_frame, parse_frame
from jtt808_server.service import ConnectionSession, JT808Service, UNCHECKED_REGISTRATION_TOKEN
from jtt808_simulator.client import build_registration_body
from jtt808_simulator.config import SimulatorConfig, TerminalConfig
from tests.fixtures import AUTH_CODE, CAPTURED_LOCATION, CAPTURED_REGISTRATION, TERMINAL_ID
from tests.test_server import read_frame


class DeviceChecksConfigurationTests(unittest.TestCase):
    def test_flag_is_explicit_default_off_and_cli_does_not_need_registry_when_enabled(self):
        self.assertFalse(ServerConfig.from_environment({}).disable_device_checks)
        with self.assertRaises(ValueError):
            ServerConfig.from_environment({"JTT808_DISABLE_DEVICE_CHECKS": "typo"})
        with tempfile.TemporaryDirectory() as directory:
            environment = {
                "JTT808_DEVICE_REGISTRY": str(Path(directory) / "missing.json"),
                "JTT808_DISABLE_DEVICE_CHECKS": "true",
            }
            config = ServerConfig.from_environment(environment)
            self.assertTrue(config.disable_device_checks)
            self.assertEqual(len(_load_and_check(config)), 0)
            with self.assertRaises(FileNotFoundError):
                _load_and_check(replace(config, disable_device_checks=False))
            output = io.StringIO()
            with patch.dict("os.environ", environment), redirect_stdout(output):
                self.assertEqual(main(["--check-config"]), 0)
            self.assertIn("WARNING: device admission and authentication checks are disabled", output.getvalue())


class DeviceChecksTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.service = JT808Service(ServerConfig(
            plain=ListenerConfig(True, "127.0.0.1", 0),
            metrics=ListenerConfig(False, "127.0.0.1", 0),
            database_path=str(Path(self.temporary.name) / "test.sqlite3"),
            device_registry_path=str(Path(self.temporary.name) / "missing.json"),
            disable_device_checks=True,
            shutdown_grace_seconds=0,
        ))
        with self.assertLogs("jtt808.server", "WARNING") as logs:
            await self.service.start()
        self.assertIn("device_checks_disabled", logs.output[0])

    async def asyncTearDown(self):
        await self.service.stop()
        self.temporary.cleanup()

    def apc_body(self):
        return parse_frame(bytes.fromhex((Path(__file__).parent / "data" /
            "chemito-apc-0b19-synthetic.hex").read_text(encoding="ascii"))).body

    async def process(self, message_id, body=b"", *, terminal=TERMINAL_ID, session=None, **options):
        return await self.service._process_frame(
            build_frame(message_id, terminal, 1, body, **options),
            session or ConnectionSession(), "plain", "127.0.0.1", 41000)

    async def test_unregistered_and_disabled_devices_accept_registration_auth_and_direct_apc_on_socket(self):
        disabled = "000000000099"
        versioned = "00000000000000000001"
        self.service.registry = DeviceRegistry({
            disabled: DeviceRecord(disabled, AUTH_CODE, enabled=False),
            TERMINAL_ID: DeviceRecord(TERMINAL_ID, AUTH_CODE),
        })
        registration = parse_frame(CAPTURED_REGISTRATION).body
        for terminal, version in ((TERMINAL_ID, None), (disabled, None),
                                  ("000000000098", None), (versioned, 1)):
            with self.subTest(terminal=terminal):
                registration_body = build_registration_body(SimulatorConfig(
                    terminal=TerminalConfig(terminal_id=terminal, edition="2019")
                )) if version else registration
                reader, writer = await asyncio.open_connection("127.0.0.1", self.service.bound_ports["plain"])
                try:
                    for message_id, body in (
                        (0x0B19, self.apc_body()), (0x0100, registration_body),
                        (0x0102, b"not-a-secret"), (0x0B19, self.apc_body()),
                    ):
                        writer.write(build_frame(message_id, terminal, 1, body, protocol_version=version))
                        await writer.drain()
                        response = parse_frame(await asyncio.wait_for(read_frame(reader), 2))
                        if message_id == 0x0100:
                            self.assertEqual(response.body[2:], b"\x00" + UNCHECKED_REGISTRATION_TOKEN)
                            self.assertNotIn(AUTH_CODE, response.body)
                        else:
                            self.assertEqual(response.body[-1], 0)
                        with closing(sqlite3.connect(self.service.config.database_path)) as con:
                            row = con.execute(
                                "SELECT accepted FROM raw_frames ORDER BY id DESC LIMIT 1").fetchone()
                            self.assertEqual(row[0], 1, "ACK preceded persistence")
                finally:
                    writer.close()
                    await writer.wait_closed()
        self.assertEqual(self.service.store.counts()["raw_frames"], 16)
        self.assertEqual(self.service.store.counts()["locations"], 0)
        rows = self.service.store.connection.execute(
            "SELECT parsed_json FROM messages WHERE name='authentication'").fetchall()
        self.assertEqual(len(rows), 4)
        for row in rows:
            self.assertEqual(json.loads(row[0]), {
                "authentication_code_length": 12, "matched": None, "device_checks_disabled": True})

    async def test_protocol_rejections_and_connection_identity_remain_enforced(self):
        for message_id, body, options, expected in (
            (0x0B19, b"short", {}, 2),
            (0x0B04, b"unknown", {}, 3),
            (0x0B19, self.apc_body(), {"encryption": 1}, 3),
            (0x0B19, self.apc_body(), {"package_total": 2, "package_number": 1}, 3),
        ):
            with self.subTest(message_id=message_id, options=options):
                decision = await self.process(message_id, body, **options)
                self.assertEqual(parse_frame(decision.response).body[-1], expected)
        raw = bytearray(build_frame(0x0B19, TERMINAL_ID, 2, self.apc_body()))
        raw[-2] ^= 1
        decision = await self.service._process_frame(
            bytes(raw), ConnectionSession(), "plain", "127.0.0.1", 41000)
        self.assertIsNone(decision.response)
        decision = await self.process(0x0002, session=ConnectionSession("000000000098", True))
        self.assertTrue(decision.close_connection)
        self.assertEqual(parse_frame(decision.response).body[-1], 1)

    async def test_default_checks_return_after_disabling_bypass_and_reload_does_not_enroll(self):
        self.service.reload()
        self.assertEqual(len(self.service.registry), 0)
        self.service.config = replace(self.service.config, disable_device_checks=False)
        decision = await self.process(0x0B19, self.apc_body())
        self.assertEqual(parse_frame(decision.response).body[-1], 1)
        self.service.registry = DeviceRegistry({TERMINAL_ID: DeviceRecord(TERMINAL_ID, AUTH_CODE)})
        decision = await self.process(0x0B19, self.apc_body())
        self.assertEqual(parse_frame(decision.response).body[-1], 1)
        decision = await self.process(0x0102, b"wrong")
        self.assertEqual(parse_frame(decision.response).body[-1], 1)

    async def test_persistence_failure_never_sends_success_and_location_dedup_remains(self):
        with patch.object(self.service.store, "record_message", side_effect=sqlite3.OperationalError("disk full")):
            with self.assertRaises(sqlite3.OperationalError):
                await self.process(0x0B19, self.apc_body())
        body = parse_frame(CAPTURED_LOCATION).body
        for _ in range(2):
            decision = await self.process(0x0200, body)
            self.assertEqual(parse_frame(decision.response).body[-1], 0)
        self.assertEqual(self.service.store.counts()["raw_frames"], 2)
        self.assertEqual(self.service.store.counts()["locations"], 1)
