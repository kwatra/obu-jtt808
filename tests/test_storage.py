from __future__ import annotations

import tempfile
from pathlib import Path
import unittest

from jtt808_server.protocol import build_frame, parse_frame, parse_message_body
from jtt808_server.storage import SQLiteStore
from tests.fixtures import CAPTURED_LOCATION, TERMINAL_ID


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.store = SQLiteStore(str(Path(self.temporary.name) / "pilot.sqlite3"))
        self.store.open()

    def tearDown(self):
        self.store.close()
        self.temporary.cleanup()

    def _record(self, frame: bytes):
        message = parse_frame(frame)
        parsed = parse_message_body(message)
        return self.store.record_message(
            message,
            parsed,
            listener="plain",
            peer_ip="127.0.0.1",
            peer_port=12345,
            accepted=True,
            message_name="location_report",
        )

    def test_location_dedup_ignores_socket_arrival_and_message_serial(self):
        original = parse_frame(CAPTURED_LOCATION)
        first = self._record(CAPTURED_LOCATION)
        replay_with_new_serial = build_frame(
            0x0200, TERMINAL_ID, 0x9999, original.body
        )
        second = self._record(replay_with_new_serial)

        self.assertFalse(first.duplicate)
        self.assertTrue(second.duplicate)
        self.assertEqual(
            self.store.counts(),
            {"raw_frames": 2, "messages": 2, "locations": 1, "duplicates": 1},
        )

    def test_same_serial_is_not_a_deduplication_key(self):
        original = parse_frame(CAPTURED_LOCATION)
        self._record(CAPTURED_LOCATION)
        changed_body = bytearray(original.body)
        changed_body[19] = 10  # same terminal/time/serial, different speed/content
        changed = build_frame(0x0200, TERMINAL_ID, original.header.serial, bytes(changed_body))
        result = self._record(changed)

        self.assertFalse(result.duplicate)
        self.assertTrue(result.timestamp_conflict)
        self.assertEqual(self.store.counts()["locations"], 2)


if __name__ == "__main__":
    unittest.main()
