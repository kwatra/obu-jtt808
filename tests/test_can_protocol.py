import unittest

from jtt808_server.protocol import (
    MAX_BODY_LENGTH, MESSAGE_NAMES, ProtocolError, build_frame, parse_can_upload,
    parse_frame, parse_message_body,
)


def can_body(items=None, *, clock=bytes.fromhex("1234560789")):
    if items is None:
        items = [(0x58F00400, bytes.fromhex("FFFFFF803EFFFFFF"))]
    return len(items).to_bytes(2, "big") + clock + b"".join(
        word.to_bytes(4, "big") + data for word, data in items
    )


class CANProtocolTests(unittest.TestCase):
    def test_legacy_and_versioned_frames_dispatch_and_preserve_records(self):
        for terminal, version in (("000000000001", None), ("00000000000000000001", 1)):
            with self.subTest(version=version):
                body = can_body([(0x58F00400, b"\x7e\x7d" + b"\xff" * 6)])
                message = parse_frame(build_frame(0x0705, terminal, 11, body, protocol_version=version))
                parsed = parse_message_body(message)
                self.assertEqual(MESSAGE_NAMES[message.header.message_id], "can_bus_upload")
                self.assertEqual(parsed["item_count"], 1)
                self.assertEqual(parsed["receive_time_raw_hex"], "1234560789")
                self.assertEqual(parsed["receive_time_status"], "uninterpreted_device_clock")
                self.assertEqual(parsed["items"][0]["data_hex"], "7E7DFFFFFFFFFFFF")
                self.assertEqual(parsed["items"][0]["can_id"], 0x18F00400)
                self.assertEqual(parsed["items"][0]["frame_format"], "extended")
                self.assertEqual(parsed["items"][0]["warnings"], [])

    def test_positive_and_maximum_record_counts_are_bounded(self):
        self.assertEqual(parse_can_upload(can_body())["item_count"], 1)
        maximum = (MAX_BODY_LENGTH - 7) // 12
        body = can_body([(0x7FF, b"\x00" * 8)] * maximum)
        self.assertEqual(maximum, 84)
        self.assertEqual(parse_can_upload(body)["item_count"], 84)
        for bad in (can_body([]), can_body([(0, b"\x00" * 8)] * 85), b"\xff\xff" + b"\x00" * 5):
            with self.subTest(length=len(bad)), self.assertRaises(ProtocolError):
                parse_can_upload(bad)

    def test_short_count_mismatch_truncation_and_extra_bytes_are_rejected(self):
        good = can_body()
        cases = [b"", good[:6], good[:-1], good + b"\x00", b"\x00\x02" + good[2:],
                 b"\x01\x00" + good[2:], b"\x00\x00" + good[2:]]
        header = parse_frame(build_frame(0x0705, "000000000001", 7, good)).header
        for body in cases:
            with self.subTest(body_length=len(body)), self.assertRaises(ProtocolError) as caught:
                parse_can_upload(body, header)
            self.assertEqual(caught.exception.kind, "message_body")
            self.assertIs(caught.exception.header, header)

    def test_id_flags_and_unflagged_29_bit_vendor_identifiers_are_not_repaired(self):
        items = [
            (0x000007FF, b"\x00" * 8),
            (0x80000001, b"\x01" * 8),
            (0xFFFFFFFF, b"\x02" * 8),
            (0x18F00400, b"\x03" * 8),
        ]
        parsed = parse_can_upload(can_body(items))["items"]
        self.assertEqual([item["channel"] for item in parsed], [0, 1, 1, 0])
        self.assertEqual([item["collection_method"] for item in parsed], ["raw", "raw", "calculated", "raw"])
        self.assertEqual(parsed[2]["can_id"], 0x1FFFFFFF)
        self.assertEqual(parsed[2]["frame_format"], "extended")
        self.assertEqual(parsed[3]["can_id_word_hex"], "18F00400")
        self.assertEqual(parsed[3]["frame_format"], "standard")
        self.assertEqual(parsed[3]["warnings"], ["standard_flag_with_extended_identifier"])
        self.assertEqual([item["index"] for item in parsed], list(range(4)))

    def test_clock_bytes_and_repeated_identifiers_remain_lossless_not_timestamps(self):
        body = can_body([(0x123, b"\x11" * 8), (0x123, b"\x22" * 8)], clock=b"\xff" * 5)
        parsed = parse_can_upload(body)
        self.assertEqual(parsed["receive_time_raw_hex"], "FFFFFFFFFF")
        self.assertNotIn("gps_time", parsed)
        self.assertNotIn("timestamp", parsed)
        self.assertEqual([item["data_hex"] for item in parsed["items"]],
                         ["11" * 8, "22" * 8])

    def test_j1939_metadata_is_only_a_candidate_and_distinguishes_destination_from_group_extension(self):
        items = parse_can_upload(can_body([
            (0x58EF1201, bytes(8)), (0x58FF1201, bytes(8)),
            (0x59F00402, bytes(8)), (0x7BF00402, bytes(8)),
            (0x123, bytes(8)), (0x18F00400, bytes(8)),
        ]))["items"]
        self.assertEqual(items[0]["j1939"]["pgn"], 0xEF00)
        self.assertEqual(items[0]["j1939"]["destination_address"], 0x12)
        self.assertEqual(items[1]["j1939"]["pgn"], 0xFF12)
        self.assertIsNone(items[1]["j1939"]["destination_address"])
        self.assertEqual(items[2]["j1939"]["pgn"], 0x1F004)
        self.assertIsNone(items[3]["j1939"], "calculated data is not decoded as a raw CAN payload")
        self.assertIsNone(items[4]["j1939"], "11-bit standard IDs do not imply J1939")
        self.assertEqual(items[5]["j1939"]["evidence"], "identifier_based_inference_not_vendor_verified")
        self.assertEqual(items[5]["j1939"]["source_address"], 0)
        self.assertEqual(items[5]["j1939"]["priority"], 6)
        self.assertEqual(items[5]["j1939"]["name"], "EEC1 - Electronic Engine Controller 1")
        self.assertEqual(items[5]["j1939"]["signals"], [], "incomplete exceptional-value evidence must not become RPM")
        self.assertIsNone(items[2]["j1939"]["name"], "data-page variants are not EEC1")


if __name__ == "__main__":
    unittest.main()
