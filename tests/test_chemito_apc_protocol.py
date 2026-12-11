import json
import os
from pathlib import Path
import unittest

from jtt808_server.protocol import parse_frame, parse_message_body


DATA = Path(__file__).resolve().parent / "data"


class ChemitoAPCProtocolTests(unittest.TestCase):
    """Synthetic fixture derived from Chemito summary section 26, pages 26-27."""

    def setUp(self):
        self.frame = bytes.fromhex(
            (DATA / "chemito-apc-0b19-synthetic.hex").read_text(encoding="ascii")
        )

    def test_sample_frame_header_and_body_are_valid(self):
        message = parse_frame(self.frame)
        self.assertEqual(message.header.message_id, 0x0B19)
        self.assertEqual(message.header.terminal_id, "000000000001")
        self.assertEqual(message.header.serial, 1)
        self.assertEqual(message.header.attributes, 0x002F)
        self.assertEqual(message.header.body_length, 47)
        self.assertEqual(
            message.body.hex().upper(),
            "00000375000100000003030401B49D0C049A1DA800D80000005A04D2"
            "26120810000026120810003001001900080003",
        )

    def test_sample_decodes_to_expected_apc_fields(self):
        expected = json.loads(
            (DATA / "chemito-apc-0b19-synthetic.expected.json").read_text(
                encoding="utf-8"
            )
        )
        actual = parse_message_body(parse_frame(self.frame))
        self.assertDictEqual(
            actual,
            expected,
            "Chemito 0x0B19 must decode APC fields, not just preserve raw_hex",
        )


class ApcLog2CaptureTests(unittest.TestCase):
    """Private spreadsheet fixtures stay in ignored captures, never in Git."""

    def test_all_eight_spreadsheet_packets_decode_to_expected_fields(self):
        configured = os.environ.get("JTT808_APC_LOG2_CAPTURE_DIR")
        directory = Path(configured) if configured else DATA.parent.parent / "captures"
        frames_path = directory / "apc-log2.hex"
        expected_path = directory / "apc-log2.expected.json"
        if not configured and not frames_path.exists() and not expected_path.exists():
            self.skipTest(
                "provide private ApcLog2 fixtures in captures or set JTT808_APC_LOG2_CAPTURE_DIR"
            )
        frames = frames_path.read_text(encoding="ascii").splitlines()
        expected = json.loads(expected_path.read_text(encoding="utf-8"))
        self.assertEqual(len(frames), 8)
        self.assertEqual(len(expected["packets"]), 8)
        for sheet_row, (frame, packet) in enumerate(
            zip(frames, expected["packets"], strict=True), start=2
        ):
            with self.subTest(sheet="Sheet1", row=sheet_row):
                raw = bytes.fromhex(frame)
                message = parse_frame(raw)
                self.assertEqual(message.raw, raw)
                self.assertEqual({
                    "message_id": message.header.message_id,
                    "terminal_id": message.header.terminal_id,
                    "attributes": message.header.attributes,
                    "body_length": message.header.body_length,
                    "edition": message.header.edition,
                }, expected["common_header"])
                self.assertEqual(message.header.serial, packet["serial"])
                self.assertDictEqual(
                    parse_message_body(message),
                    expected["common_body"] | packet["body"],
                )


if __name__ == "__main__":
    unittest.main()
