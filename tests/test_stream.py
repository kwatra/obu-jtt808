from __future__ import annotations

import unittest

from jtt808_server.protocol import build_frame
from jtt808_server.stream import FrameStreamDecoder, StreamLimitError
from tests.fixtures import TERMINAL_ID


class StreamTests(unittest.TestCase):
    def test_fragmentation_one_byte_at_a_time(self):
        frame = build_frame(0x0002, TERMINAL_ID, 1)
        decoder = FrameStreamDecoder()
        found = []
        for byte in frame:
            frames, issues = decoder.feed(bytes((byte,)))
            self.assertEqual(issues, [])
            found.extend(frames)
        self.assertEqual(found, [frame])

    def test_coalescing_adjacent_delimiters_and_leading_junk(self):
        first = build_frame(0x0002, TERMINAL_ID, 1)
        second = build_frame(0x0002, TERMINAL_ID, 2)
        decoder = FrameStreamDecoder(max_junk_bytes=4)
        frames, issues = decoder.feed(b"xx" + first + second)
        self.assertEqual(issues, [])
        self.assertEqual(frames, [first, second])
        self.assertEqual(decoder.junk_bytes, 2)

    def test_oversize_is_bounded_and_resynchronizes(self):
        valid = build_frame(0x0002, TERMINAL_ID, 1)
        decoder = FrameStreamDecoder(max_frame_bytes=20)
        frames, issues = decoder.feed(b"\x7e" + b"A" * 30 + b"\x7e" + valid)
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].kind, "oversized_frame")
        self.assertEqual(frames, [valid])
        self.assertLessEqual(decoder.buffered_bytes, 20)

    def test_junk_limit_closes_connection(self):
        decoder = FrameStreamDecoder(max_junk_bytes=3)
        with self.assertRaises(StreamLimitError):
            decoder.feed(b"abcd")

    def test_finish_reports_truncated_candidate(self):
        decoder = FrameStreamDecoder()
        decoder.feed(b"\x7e\x01\x02")
        issue = decoder.finish()
        self.assertIsNotNone(issue)
        self.assertEqual(issue.kind, "truncated_frame")


if __name__ == "__main__":
    unittest.main()
