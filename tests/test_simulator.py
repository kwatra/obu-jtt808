from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from jtt808_server.config import (
    DeviceRecord,
    DeviceRegistry,
    ListenerConfig,
    ServerConfig,
    TLSConfig,
)
from jtt808_server.protocol import build_frame, parse_frame, parse_message_body
from jtt808_server.service import JT808Service
from jtt808_simulator.client import (
    OBUClient,
    SimulatorError,
    build_apc_body,
    build_location_body,
    build_registration_body,
    load_capture_location_bodies,
    run_simulator,
)
from jtt808_simulator.config import (
    APCConfig,
    ClientTLSConfig,
    EndpointConfig,
    SimulatorConfig,
    TerminalConfig,
    TrafficConfig,
    load_simulator_config,
    with_linear_route,
)
from jtt808_simulator.cli import main as simulator_main
from tests.fixtures import AUTH_CODE, CAPTURED_LOCATION, TERMINAL_ID, generate_test_pki


class SimulatorBodyTests(unittest.TestCase):
    def test_paired_apc_matches_independent_wire_layout(self):
        config = SimulatorConfig(
            apc=APCConfig(station_serial_number=3, mileage_km=123.4),
            traffic=TrafficConfig(
                latitude=28.6139, longitude=77.209, altitude_m=216,
                speed_kph=0, direction_degrees=90,
            ),
        )
        location = build_location_body(
            config, datetime.fromisoformat("2026-12-08T15:30:00+05:30"), 0
        )
        body = build_apc_body(config, location)
        self.assertEqual(body.hex().upper(),
            "00000375000100000003030401B49D0C049A1DA800D80000005A04D2"
            "26120810000026120810000001001900080003")
        for terminal, version in ((TERMINAL_ID, None), ("00000000000000000001", 1)):
            with self.subTest(version=version):
                parsed = parse_message_body(parse_frame(build_frame(
                    0x0B19, terminal, 4, body, protocol_version=version
                )))
                self.assertEqual(parsed["current_passengers"], 25)
                self.assertEqual(parsed["passengers_get_on"], 8)
                self.assertEqual(parsed["passengers_get_off"], 3)
                self.assertIsNone(parsed["timezone"])
                self.assertEqual(parsed["start_time_text"], parsed["end_time_text"])

    def test_paired_apc_wire_boundaries_flags_and_escaping(self):
        config = SimulatorConfig(
            apc=APCConfig(
                line_number=0xFFFFFFFF, apc_upload_type=3, business_type=0xFF,
                station_number=0xFFFFFFFF, station_serial_number=255,
                manual_trigger=True, reissued=True, station_type="end",
                mileage_km=6553.5, door_location=8, current_passengers=65535,
                passengers_get_on=0x7E7D, passengers_get_off=65535,
            ),
            traffic=TrafficConfig(
                latitude=90, longitude=180, altitude_m=32767, speed_kph=6553.5,
                direction_degrees=359, include_chemito_extensions=False,
            ),
        )
        location = bytearray(build_location_body(
            config, datetime(2026, 12, 8, tzinfo=timezone.utc), 0
        ))
        location[4:8] = (0).to_bytes(4, "big")
        raw = build_frame(0x0B19, TERMINAL_ID, 4, build_apc_body(config, bytes(location)))
        self.assertIn(b"\x7d\x02\x7d\x01", raw)
        parsed = parse_message_body(parse_frame(raw))
        self.assertEqual(parsed["line_number"], 0xFFFFFFFF)
        self.assertEqual(parsed["station_number"], 0xFFFFFFFF)
        self.assertEqual(parsed["station_serial_number"], 255)
        self.assertEqual(parsed["apc_upload_type"], 3)
        self.assertEqual(parsed["business_type"], 255)
        self.assertEqual(parsed["flags"], {
            "manual_trigger": True, "reissued": True, "located": False,
            "station_type": "end", "reserved_bits": 0,
        })
        self.assertEqual(parsed["latitude_magnitude_degrees"], 90)
        self.assertEqual(parsed["longitude_magnitude_degrees"], 180)
        self.assertEqual(parsed["altitude_metres"], 32767)
        self.assertEqual(parsed["speed_kmh"], 6553.5)
        self.assertEqual(parsed["direction_degrees"], 359)
        self.assertEqual(parsed["mileage_km"], 6553.5)
        self.assertEqual(parsed["door_location"], 8)
        self.assertEqual(parsed["current_passengers"], 65535)
        self.assertEqual(parsed["passengers_get_on"], 0x7E7D)
        self.assertEqual(parsed["passengers_get_off"], 65535)

    def test_paired_apc_rejects_unrepresentable_locations(self):
        config = SimulatorConfig()
        location = build_location_body(config, datetime(2026, 12, 8, tzinfo=timezone.utc), 0)
        invalid = [location[:27]]
        for offset, value in (
            (4, (0x04).to_bytes(4, "big")),
            (4, (0x08).to_bytes(4, "big")),
            (16, (32768).to_bytes(2, "big")),
            (8, (90_000_001).to_bytes(4, "big")),
            (20, (360).to_bytes(2, "big")),
            (22, bytes.fromhex("261308100000")),
        ):
            changed = bytearray(location)
            changed[offset:offset + len(value)] = value
            invalid.append(bytes(changed))
        for body in invalid:
            with self.subTest(body=body.hex()), self.assertRaises(SimulatorError):
                build_apc_body(config, body)

    def test_synthetic_registration_and_chemito_location_parse(self):
        config = SimulatorConfig(
            terminal=TerminalConfig(terminal_id=TERMINAL_ID),
            traffic=TrafficConfig(location_count=1),
        )
        registration = parse_message_body(
            parse_frame(build_frame(0x0100, TERMINAL_ID, 1, build_registration_body(config)))
        )
        self.assertEqual(registration["manufacturer"], "SIM01")
        self.assertEqual(registration["plate"], "TEST-BUS-1")

        body = build_location_body(
            config, datetime(2026, 7, 31, 12, 34, 38, tzinfo=timezone.utc), 0
        )
        raw = build_frame(0x0200, TERMINAL_ID, 2, body)
        self.assertIn(b"\x7d\x02", raw)
        location = parse_message_body(parse_frame(raw))
        self.assertAlmostEqual(location["latitude"], 12.9716)
        self.assertAlmostEqual(location["longitude"], 77.5946)
        extension_ids = {item["id"] for item in location["extensions"]}
        self.assertTrue({0x01, 0x03, 0x25, 0x30, 0x31, 0x41, 0x42}.issubset(extension_ids))

    def test_2019_registration_and_location_headers(self):
        config = SimulatorConfig(
            terminal=TerminalConfig(
                terminal_id="00000000000000000001",
                edition="2019",
                manufacturer="SIMULATOR01",
                hardware_id="SIM-HARDWARE-2019",
            )
        )
        raw = build_frame(
            0x0100,
            config.terminal.terminal_id,
            7,
            build_registration_body(config),
            protocol_version=config.terminal.wire_protocol_version,
        )
        message = parse_frame(raw)
        self.assertTrue(message.header.versioned)
        self.assertEqual(message.header.protocol_version, 1)
        self.assertEqual(parse_message_body(message)["manufacturer"], "SIMULATOR01")

    def test_real_capture_location_loader_filters_and_limits(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sanitized.Log"
            path.write_text(
                "\n".join(CAPTURED_LOCATION.hex().upper() for _ in range(3)),
                encoding="ascii",
            )
            bodies = load_capture_location_bodies(path, limit=3)
            self.assertEqual(len(bodies), 3)
            for body in bodies:
                parsed = parse_message_body(
                    parse_frame(build_frame(0x0200, TERMINAL_ID, 1, body))
                )
                self.assertIn("gps_time", parsed)


class SimulatorConfigTests(unittest.TestCase):
    def test_apc_json_loading_and_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "simulator.json"
            path.write_text(json.dumps({"apc": {
                "enabled": True, "door_location": 2, "passengers_get_on": 10,
            }}), encoding="utf-8")
            config = load_simulator_config(path)
            self.assertTrue(config.apc.enabled)
            self.assertEqual(config.apc.door_location, 2)
            self.assertEqual(config.apc.passengers_get_on, 10)
            self.assertEqual(simulator_main(["--config", str(path), "--check-config"]), 0)
            for value in ({"enabeld": True}, []):
                path.write_text(json.dumps({"apc": value}), encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_simulator_config(path)
        invalid = {
            "enabled": (1, "true"),
            "manual_trigger": (1,),
            "reissued": (None,),
            "line_number": (-1, 0x100000000),
            "apc_upload_type": (-1, 4),
            "business_type": (-1, 256),
            "station_number": (-1, 0x100000000),
            "station_serial_number": (-1, 256),
            "station_type": ("reserved", []),
            "door_location": (0, 9),
            "current_passengers": (-1, 65536, 1.5, True),
            "passengers_get_on": (-1, 65536, "8"),
            "passengers_get_off": (-1, 65536),
            "mileage_km": (-1, 6553.6, 10**400, float("nan"), float("inf"), "100", True),
        }
        for field, values in invalid.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    with self.assertRaisesRegex(ValueError, f"apc.{field}"):
                        SimulatorConfig(apc=replace(APCConfig(), **{field: value})).validate()
        for changes in ({"latitude": -1}, {"longitude": -1}, {"altitude_m": 32768}):
            with self.subTest(changes=changes):
                with self.assertRaisesRegex(ValueError, "APC"):
                    SimulatorConfig(
                        apc=APCConfig(enabled=True),
                        traffic=replace(TrafficConfig(), **changes),
                    ).validate()

    def test_json_config_load_and_unknown_key_rejection(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "simulator.json"
            path.write_text(
                json.dumps(
                    {
                        "server": {"host": "127.0.0.1", "port": 6807, "transport": "plain"},
                        "terminal": {"terminal_id": TERMINAL_ID},
                        "traffic": {"location_count": 2, "location_interval_seconds": 0},
                    }
                ),
                encoding="utf-8",
            )
            config = load_simulator_config(path)
            self.assertEqual(config.traffic.location_count, 2)
            path.write_text('{"server":{"typo":true}}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unknown server"):
                load_simulator_config(path)

    def test_verified_tls_requires_ca_and_mtls_pair(self):
        with self.assertRaisesRegex(ValueError, "ca_file"):
            SimulatorConfig(endpoint=EndpointConfig(transport="tls")).validate()
        with self.assertRaisesRegex(ValueError, "configured together"):
            SimulatorConfig(
                endpoint=EndpointConfig(transport="tls"),
                tls=ClientTLSConfig(
                    ca_file="ca.crt", client_certificate_file="client.crt"
                ),
            ).validate()

    def test_linear_route_has_ten_inclusive_points(self):
        config = SimulatorConfig(
            traffic=TrafficConfig(
                location_source="capture",
                capture_path="unused.Log",
                continuous=True,
                sessions=3,
                replay_each_location=2,
            )
        )
        updated = with_linear_route(
            config,
            start=(12.963634, 77.738725),
            end=(12.960048827348318, 77.7408327457949),
        )

        self.assertEqual(updated.traffic.location_source, "synthetic")
        self.assertEqual(updated.traffic.location_count, 10)
        self.assertFalse(updated.traffic.continuous)
        self.assertEqual(updated.traffic.sessions, 1)
        self.assertEqual(updated.traffic.replay_each_location, 0)

        start = datetime(2026, 9, 3, tzinfo=timezone.utc)
        expected_start = (12.963634, 77.738725)
        expected_end = (12.960048827348318, 77.7408327457949)
        for index in range(10):
            location = parse_message_body(
                parse_frame(
                    build_frame(
                        0x0200,
                        TERMINAL_ID,
                        index + 1,
                        build_location_body(updated, start, index),
                    )
                )
            )
            fraction = index / 9
            expected = (
                round(expected_start[0] + (expected_end[0] - expected_start[0]) * fraction, 6),
                round(expected_start[1] + (expected_end[1] - expected_start[1]) * fraction, 6),
            )
            self.assertEqual((location["latitude"], location["longitude"]), expected)

    def test_linear_route_requires_two_valid_locations(self):
        config = SimulatorConfig()
        with self.assertRaisesRegex(ValueError, "must be supplied together"):
            with_linear_route(config, start=(12.0, 77.0), end=None)
        with self.assertRaisesRegex(ValueError, "outside valid"):
            with_linear_route(config, start=(91.0, 77.0), end=(12.0, 77.0))

    def test_cli_accepts_linear_route_with_config_check(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "simulator.json"
            path.write_text(
                json.dumps({"terminal": {"terminal_id": TERMINAL_ID}}),
                encoding="utf-8",
            )
            result = simulator_main(
                [
                    "--config",
                    str(path),
                    "--start-location",
                    "12.963634,77.738725",
                    "--end-location",
                    "12.960048827348318,77.7408327457949",
                    "--check-config",
                ]
            )
        self.assertEqual(result, 0)


class SimulatorEndToEndTests(unittest.IsolatedAsyncioTestCase):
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
            ),
            metrics=ListenerConfig(False, "127.0.0.1", 0),
            database_path=str(directory / "simulator.sqlite3"),
            device_registry_path=str(directory / "unused.json"),
            read_timeout_seconds=2,
            shutdown_grace_seconds=1,
        )
        registry = DeviceRegistry({TERMINAL_ID: DeviceRecord(TERMINAL_ID, AUTH_CODE)})
        self.service = JT808Service(config, registry=registry)
        await self.service.start()

    async def asyncTearDown(self):
        await self.service.stop()
        self.temporary.cleanup()

    def _config(self, transport: str) -> SimulatorConfig:
        return SimulatorConfig(
            endpoint=EndpointConfig(
                host="127.0.0.1",
                port=self.service.bound_ports[transport],
                transport=transport,
                response_timeout_seconds=2,
            ),
            tls=ClientTLSConfig(
                ca_file=self.pki["ca"], server_hostname="localhost"
            ),
            terminal=TerminalConfig(terminal_id=TERMINAL_ID),
            traffic=TrafficConfig(
                location_count=3,
                location_interval_seconds=0,
                heartbeat_interval_seconds=0,
                replay_each_location=1,
                start_time="2026-07-31T12:34:38Z",
            ),
        )

    async def test_paired_apc_persists_over_plain_tls_both_editions_and_reconnects(self):
        versioned = "00000000000000000001"
        self.service.registry = DeviceRegistry({
            terminal: DeviceRecord(terminal, AUTH_CODE)
            for terminal in (TERMINAL_ID, versioned)
        })
        for transport in ("plain", "tls"):
            for terminal, edition in ((TERMINAL_ID, "legacy"), (versioned, "2019")):
                with self.subTest(transport=transport, edition=edition):
                    base = self._config(transport)
                    config = replace(
                        base,
                        terminal=replace(base.terminal, terminal_id=terminal, edition=edition),
                        traffic=replace(
                            base.traffic, location_count=2, sessions=2,
                            reconnect_delay_seconds=0,
                        ),
                        apc=APCConfig(enabled=True, door_location=2, passengers_get_on=126),
                    )
                    result = await run_simulator(config)
                    self.assertEqual(result.sessions_completed, 2)
                    self.assertEqual(result.apc_reports, 4)
                    self.assertEqual(result.locations, 8)
                    self.assertEqual(result.replayed_locations, 4)
                    self.assertEqual(result.acknowledgements, 18)
        rows = self.service.store.connection.execute(
            """SELECT r.raw,r.accepted,m.parsed_json FROM raw_frames r
               JOIN messages m ON m.raw_frame_id=r.id
               WHERE r.message_id=0x0B19 ORDER BY r.id"""
        ).fetchall()
        self.assertEqual(len(rows), 16)
        for raw, accepted, parsed_json in rows:
            message = parse_frame(raw)
            parsed = json.loads(parsed_json)
            self.assertEqual(accepted, 1)
            self.assertEqual(len(message.body), 47)
            self.assertEqual(parsed["door_location"], 2)
            self.assertEqual(parsed["passengers_get_on"], 126)
            expected_latitudes = {"260731123438": 12.9716, "260731123508": 12.9717}
            self.assertIn(parsed["start_time_bcd_hex"], expected_latitudes)
            self.assertEqual(
                parsed["latitude_magnitude_degrees"],
                expected_latitudes[parsed["start_time_bcd_hex"]],
            )
            self.assertEqual(parsed["start_time_bcd_hex"], parsed["end_time_bcd_hex"])
        self.assertEqual(self.service.store.counts()["locations"], 4)
        self.assertIsNone(self.service.store.connection.execute(
            "SELECT name FROM sqlite_master WHERE name='apc_imports'"
        ).fetchone())

    async def test_apc_capture_pairing_and_invalid_pair_disconnect(self):
        path = Path(self.temporary.name) / "synthetic.Log"
        base = self._config("plain")
        location = build_location_body(
            base, datetime(2026, 12, 8, tzinfo=timezone.utc), 0
        )
        path.write_text(build_frame(0x0200, TERMINAL_ID, 99, location).hex(), encoding="ascii")
        config = replace(
            base, apc=APCConfig(enabled=True),
            traffic=replace(
                base.traffic, location_source="capture", capture_path=str(path), location_count=1,
            ),
        )
        result = await run_simulator(config)
        self.assertEqual(result.apc_reports, 1)
        self.assertEqual(result.locations, 2)
        client = OBUClient(replace(
            base, apc=APCConfig(enabled=True),
            traffic=replace(base.traffic, latitude=0, latitude_step=-1, location_count=2),
        ))
        with self.assertRaisesRegex(SimulatorError, "hemisphere"):
            await client.run()
        self.assertEqual(client.result.apc_reports, 1)
        self.assertEqual(client.result.locations, 2)
        self.assertIsNone(client._writer)

    async def test_apc_rejected_or_mismatched_response_is_not_counted_as_success(self):
        client = OBUClient(self._config("plain"))
        for response_body in (
            b"\x00\x01\x0b\x19\x03",
            b"\x00\x01\x02\x00\x00",
            b"\x00\x02\x0b\x19\x00",
            b"\x00",
        ):
            with self.subTest(response=response_body.hex()):
                client.serials = type(client.serials)()
                response = parse_frame(build_frame(0x8001, TERMINAL_ID, 1, response_body))
                with patch.object(client, "_exchange", new=AsyncMock(return_value=response)):
                    with self.assertRaises(SimulatorError):
                        await client._send_apc(b"unused")
                self.assertEqual(client.result.apc_reports, 0)

    async def test_plain_and_tls_simulators_complete_full_flow_and_deduplicate(self):
        plain, tls = await asyncio.gather(
            run_simulator(self._config("plain")),
            run_simulator(self._config("tls")),
        )
        for result in (plain, tls):
            self.assertEqual(result.sessions_completed, 1)
            self.assertEqual(result.registrations, 1)
            self.assertEqual(result.authentications, 1)
            self.assertEqual(result.heartbeats, 1)
            self.assertEqual(result.locations, 6)
            self.assertEqual(result.replayed_locations, 3)
            self.assertEqual(result.acknowledgements, 9)
        await asyncio.sleep(0)
        self.assertEqual(
            self.service.store.counts(),
            {"raw_frames": 18, "messages": 18, "locations": 3, "duplicates": 9},
        )

    async def test_configured_sessions_reconnect_and_replay_same_events(self):
        config = replace(
            self._config("plain"),
            traffic=replace(
                self._config("plain").traffic,
                location_count=2,
                replay_each_location=0,
                sessions=2,
                reconnect_delay_seconds=0,
            ),
        )
        result = await run_simulator(config)
        self.assertEqual(result.sessions_completed, 2)
        self.assertEqual(result.locations, 4)
        self.assertEqual(self.service.store.counts()["locations"], 2)
        self.assertEqual(self.service.store.counts()["duplicates"], 2)


class SimulatorMutualTLSTests(unittest.IsolatedAsyncioTestCase):
    async def test_simulator_supplies_client_certificate_for_required_mtls(self):
        with tempfile.TemporaryDirectory() as directory_name:
            directory = Path(directory_name)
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
                shutdown_grace_seconds=1,
            )
            service = JT808Service(
                config,
                registry=DeviceRegistry({TERMINAL_ID: DeviceRecord(TERMINAL_ID, AUTH_CODE)}),
            )
            await service.start()
            try:
                simulator = SimulatorConfig(
                    endpoint=EndpointConfig(
                        host="127.0.0.1",
                        port=service.bound_ports["tls"],
                        transport="tls",
                    ),
                    tls=ClientTLSConfig(
                        ca_file=pki["ca"],
                        server_hostname="localhost",
                        client_certificate_file=pki["client_cert"],
                        client_key_file=pki["client_key"],
                    ),
                    terminal=TerminalConfig(terminal_id=TERMINAL_ID),
                    traffic=TrafficConfig(
                        location_count=1,
                        location_interval_seconds=0,
                        heartbeat_interval_seconds=0,
                    ),
                )
                result = await run_simulator(simulator)
                self.assertEqual(result.acknowledgements, 4)
                self.assertEqual(service.store.counts()["locations"], 1)
            finally:
                await service.stop()


if __name__ == "__main__":
    unittest.main()
