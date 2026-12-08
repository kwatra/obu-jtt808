import json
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


if __name__ == "__main__":
    unittest.main()
