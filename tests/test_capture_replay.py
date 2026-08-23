from __future__ import annotations

import asyncio
import os
from pathlib import Path
import re
import tempfile
import unittest

from jtt808_server.config import DeviceRecord, DeviceRegistry, ListenerConfig, ServerConfig
from jtt808_server.service import JT808Service
from tests.fixtures import AUTH_CODE, TERMINAL_ID
from tests.test_server import read_frame


class FullCaptureReplayTests(unittest.IsolatedAsyncioTestCase):
    async def test_all_807_real_frames_are_acknowledged_and_reduce_to_130_locations(self):
        capture_directory = os.environ.get("JTT808_REFERENCE_CAPTURE_DIR")
        if not capture_directory:
            self.skipTest(
                "set JTT808_REFERENCE_CAPTURE_DIR to the original sanitized 807-frame dataset"
            )
        frames: list[bytes] = []
        for path in sorted(Path(capture_directory).glob("*.Log")):
            for line in path.read_text(encoding="latin-1").splitlines():
                text = line.strip()
                if re.fullmatch(r"[0-9A-Fa-f]+", text) and len(text) % 2 == 0:
                    raw = bytes.fromhex(text)
                    if raw[:1] == b"\x7e" and raw[-1:] == b"\x7e":
                        frames.append(raw)
        self.assertEqual(len(frames), 807)

        with tempfile.TemporaryDirectory() as directory:
            config = ServerConfig(
                plain=ListenerConfig(True, "127.0.0.1", 0),
                metrics=ListenerConfig(False, "127.0.0.1", 0),
                database_path=str(Path(directory) / "capture.sqlite3"),
                device_registry_path=str(Path(directory) / "unused.json"),
                max_frames_per_connection_minute=2000,
                read_timeout_seconds=3,
                shutdown_grace_seconds=1,
            )
            registry = DeviceRegistry(
                {TERMINAL_ID: DeviceRecord(TERMINAL_ID, AUTH_CODE)}
            )
            service = JT808Service(config, registry=registry)
            await service.start()
            try:
                reader, writer = await asyncio.open_connection(
                    "127.0.0.1", service.bound_ports["plain"]
                )
                try:
                    # Deliberately coalesce the capture into one TCP write. The
                    # service must recover the original frame boundaries.
                    writer.write(b"".join(frames))
                    await writer.drain()
                    responses = [
                        await asyncio.wait_for(read_frame(reader), timeout=5)
                        for _ in frames
                    ]
                    self.assertEqual(len(responses), len(frames))
                finally:
                    writer.close()
                    await writer.wait_closed()
                await asyncio.sleep(0)
                counts = service.store.counts()
                self.assertEqual(counts["raw_frames"], 807)
                self.assertEqual(counts["messages"], 807)
                self.assertEqual(counts["locations"], 130)
                self.assertEqual(counts["duplicates"], 297)
            finally:
                await service.stop()


if __name__ == "__main__":
    unittest.main()
