"""Isolated installed-runtime admission probe; never uses the production database."""
import asyncio
from contextlib import closing
from dataclasses import replace
import json
from pathlib import Path
import sqlite3
import sys
import tempfile


async def probe(release):
    sys.path.insert(0, str(release))
    from jtt808_server.cli import _load_and_check
    from jtt808_server.config import DeviceRegistry, ServerConfig
    from jtt808_server.protocol import build_frame, parse_frame
    from jtt808_server.service import ConnectionSession, JT808Service

    async def read(reader):
        assert await reader.readexactly(1) == b"\x7e"
        data = bytearray(b"\x7e")
        while True:
            data.extend(await reader.readexactly(1))
            if data[-1] == 0x7e:
                return parse_frame(bytes(data))

    # Fabricated Chemito section-26 body, not a physical-device capture.
    body = (b"\x00" * 28 + bytes.fromhex("261209100000261209100001")
            + b"\x01\x00\x19\x00\x08\x00\x03")
    arrivals = 0
    with tempfile.TemporaryDirectory() as directory:
        database = str(Path(directory) / "probe.sqlite3")
        config = ServerConfig.from_environment({
            "JTT808_PLAIN_HOST": "127.0.0.1", "JTT808_PLAIN_PORT": "0",
            "JTT808_METRICS_ENABLED": "false", "JTT808_DATABASE_PATH": database,
            "JTT808_DEVICE_REGISTRY": str(Path(directory) / "absent.json"),
            "JTT808_DISABLE_DEVICE_CHECKS": "true", "JTT808_SHUTDOWN_GRACE": "0",
        })
        assert config.disable_device_checks and len(_load_and_check(config)) == 0
        assert not ServerConfig.from_environment({}).disable_device_checks
        service = JT808Service(config)
        await service.start()
        try:
            for terminal, version in (("000000000098", None), ("00000000000000000098", 1)):
                reader, writer = await asyncio.open_connection("127.0.0.1", service.bound_ports["plain"])
                try:
                    for message_id, payload in (
                        (0x0100, b"\x00" * (76 if version else 37)),
                        (0x0102, b"arbitrary-public-probe"),
                        (0x0B19, body), (0x0B19, body),
                    ):
                        writer.write(build_frame(message_id, terminal, 1, payload, protocol_version=version))
                        await writer.drain()
                        response = await asyncio.wait_for(read(reader), 2)
                        assert response.header.protocol_version == version
                        assert response.body[2 if message_id == 0x0100 else 4] == 0
                        if message_id == 0x0100:
                            assert response.body[3:] == b"DEVICE-CHECKS-DISABLED"
                        arrivals += 1
                        with closing(sqlite3.connect(database)) as con:
                            assert con.execute("SELECT COUNT(*) FROM raw_frames WHERE accepted=1").fetchone()[0] == arrivals
                finally:
                    writer.close()
                    await writer.wait_closed()
            terminal = "000000000097"
            direct = await service._process_frame(
                build_frame(0x0B19, terminal, 1, body), ConnectionSession(), "plain", "127.0.0.1", 1)
            assert parse_frame(direct.response).body[-1] == 0
            for message_id, payload, options, expected in (
                (0x0B19, b"short", {}, 2), (0x0B04, b"unknown", {}, 3),
                (0x0B19, body, {"encryption": 1}, 3),
                (0x0B19, body, {"package_total": 2, "package_number": 1}, 3),
            ):
                result = await service._process_frame(
                    build_frame(message_id, terminal, 2, payload, **options),
                    ConnectionSession(), "plain", "127.0.0.1", 1)
                assert parse_frame(result.response).body[-1] == expected
            service.config = replace(config, disable_device_checks=False)
            service.registry = DeviceRegistry()
            result = await service._process_frame(
                build_frame(0x0B19, terminal, 3, body), ConnectionSession(), "plain", "127.0.0.1", 1)
            assert parse_frame(result.response).body[-1] == 1
            assert service.store.counts()["locations"] == 0
        finally:
            await service.stop()
    return {"isolated_bypass_verified": True, "default_enforcement_verified": True,
            "both_header_editions_verified": True, "commit_before_ack_verified": True,
            "protocol_rejections_preserved": True, "production_database_written": False}


if __name__ == "__main__":
    print(json.dumps(asyncio.run(probe(Path(sys.argv[1]).resolve()))))
