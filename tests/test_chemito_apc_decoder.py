from pathlib import Path
import unittest

from jtt808_server.protocol import (
    MAX_BODY_LENGTH, ProtocolError, build_frame, parse_chemito_apc,
    parse_frame, parse_message_body,
)


SAMPLE = Path(__file__).resolve().parent / "data" / "chemito-apc-0b19-synthetic.hex"


class ChemitoAPCDecoderTests(unittest.TestCase):
    def setUp(self):
        self.message = parse_frame(bytes.fromhex(SAMPLE.read_text(encoding="ascii")))
        self.body = self.message.body

    def changed(self, offset, value):
        body = bytearray(self.body)
        body[offset:offset + len(value)] = value
        return bytes(body)

    def test_legacy_and_2019_dispatch_preserve_nonzero_scaled_and_signed_values(self):
        body = bytearray(self.body)
        body[20:28] = bytes.fromhex("FF85FFFF0167FFFF")
        for terminal, version in (("000000000001", None), ("00000000000000000001", 1)):
            with self.subTest(version=version):
                message = parse_frame(build_frame(
                    0x0B19, terminal, 2, bytes(body), protocol_version=version
                ))
                parsed = parse_message_body(message)
                self.assertEqual(parsed["altitude_metres"], -123)
                self.assertEqual(parsed["speed_raw"], 65535)
                self.assertEqual(parsed["speed_kmh"], 6553.5)
                self.assertEqual(parsed["direction_degrees"], 359)
                self.assertEqual(parsed["mileage_raw"], 65535)
                self.assertEqual(parsed["mileage_km"], 6553.5)

    def test_flags_are_independent_and_reserved_bits_do_not_change_magnitudes(self):
        for flags, station in ((0x00, "ordinary"), (0x0F, "start"),
                               (0x17, "end"), (0xFB, "reserved")):
            with self.subTest(flags=flags):
                parsed = parse_chemito_apc(self.changed(11, bytes((flags,))))
                self.assertEqual(parsed["flags"], {
                    "manual_trigger": bool(flags & 1),
                    "reissued": bool(flags & 2),
                    "located": bool(flags & 4),
                    "station_type": station,
                    "reserved_bits": flags >> 5,
                })
                self.assertEqual(parsed["flags_hex"], f"{flags:02X}")
                self.assertEqual(parsed["latitude_magnitude_degrees"], 28.6139)
                self.assertEqual(parsed["longitude_magnitude_degrees"], 77.209)

    def test_documented_upload_types_and_unknown_business_type_are_explicit(self):
        for value, label in ((0, "APC count"), (1, "closing timeout"),
                             (2, "power down reboot"), (3, "abnormal dropout")):
            with self.subTest(upload_type=value):
                parsed = parse_chemito_apc(self.changed(4, bytes((value, 0xFF))))
                self.assertEqual(parsed["apc_upload_type"], value)
                self.assertEqual(parsed["apc_upload_type_label"], label)
                self.assertEqual(parsed["business_type"], 0xFF)
                self.assertIsNone(parsed["business_type_label"])

    def test_wire_limits_and_independent_passenger_counts_do_not_imply_occupancy(self):
        body = bytearray(self.body)
        body[0:4] = b"\xff" * 4
        body[6:11] = b"\xff" * 5
        body[12:20] = bytes.fromhex("055D4A800ABA9500")
        body[20:24] = bytes.fromhex("80000000")
        body[40:47] = bytes.fromhex("08FFFF0000FFFF")
        parsed = parse_chemito_apc(bytes(body))
        self.assertEqual(parsed["line_number"], 4294967295)
        self.assertEqual(parsed["station_number"], 4294967295)
        self.assertEqual(parsed["station_serial_number"], 255)
        self.assertEqual(parsed["latitude_magnitude_degrees"], 90)
        self.assertEqual(parsed["longitude_magnitude_degrees"], 180)
        self.assertEqual(parsed["altitude_metres"], -32768)
        self.assertEqual(parsed["door_location"], 8)
        self.assertEqual(parsed["current_passengers"], 65535)
        self.assertEqual(parsed["passengers_get_on"], 0)
        self.assertEqual(parsed["passengers_get_off"], 65535)
        self.assertEqual(parsed["count_semantics"], "unspecified_by_vendor_document")

    def test_timestamps_validate_calendar_without_assuming_timezone_or_order(self):
        body = bytearray(self.body)
        body[28:40] = bytes.fromhex("240229235959000101000000")
        parsed = parse_chemito_apc(bytes(body))
        self.assertEqual(parsed["start_time_text"], "2024-02-29T23:59:59")
        self.assertEqual(parsed["end_time_text"], "2000-01-01T00:00:00")
        self.assertEqual(parsed["start_time_bcd_hex"], "240229235959")
        self.assertIsNone(parsed["timezone"])
        for offset in (28, 34):
            for value in ("261308100000", "260229100000", "261208240000", "2A1208100000"):
                with self.subTest(offset=offset, value=value):
                    with self.assertRaises(ProtocolError) as caught:
                        parse_chemito_apc(self.changed(offset, bytes.fromhex(value)), self.message.header)
                    self.assertEqual(caught.exception.kind, "bcd_time")
                    self.assertIs(caught.exception.header, self.message.header)

    def test_unknown_extensions_preserve_order_duplicates_empty_and_escaped_values(self):
        body = self.body + bytes.fromhex("FA027E7DFA0101FF00")
        message = parse_frame(build_frame(0x0B19, "000000000001", 2, body))
        parsed = parse_message_body(message)
        self.assertEqual(parsed["extensions"], [
            {"id": 0xFA, "length": 2, "raw_hex": "7E7D"},
            {"id": 0xFA, "length": 1, "raw_hex": "01"},
            {"id": 0xFF, "length": 0, "raw_hex": ""},
        ])
        self.assertEqual(message.body, body)
        maximum = self.body + (b"\x00\x00" * ((MAX_BODY_LENGTH - 47) // 2))
        self.assertEqual(len(maximum), MAX_BODY_LENGTH)
        self.assertEqual(len(parse_chemito_apc(maximum)["extensions"]), 488)

    def test_malformed_lengths_ranges_and_extensions_raise_protocol_errors(self):
        malformed = [self.body[:length] for length in range(47)]
        malformed += [
            self.body + bytes(MAX_BODY_LENGTH - 46),
            self.changed(4, b"\x04"),
            self.changed(12, (90_000_001).to_bytes(4, "big")),
            self.changed(16, (180_000_001).to_bytes(4, "big")),
            self.changed(24, b"\x01\x68"),
            self.changed(40, b"\x00"),
            self.changed(40, b"\x09"),
            self.body + b"\x01",
            self.body + b"\x01\x01",
            self.body + b"\x01\x02\x00",
        ]
        for body in malformed:
            with self.subTest(body=body.hex()), self.assertRaises(ProtocolError) as caught:
                parse_chemito_apc(body, self.message.header)
            self.assertEqual(caught.exception.kind, "message_body")
            self.assertIs(caught.exception.header, self.message.header)

    def test_encrypted_and_subpackaged_frames_are_not_decoded_as_plain_apc(self):
        for options, kind in (
            ({"encryption": 1}, "application_encryption_unsupported"),
            ({"package_total": 1, "package_number": 1}, "subpackaging_unsupported"),
        ):
            with self.subTest(kind=kind):
                message = parse_frame(build_frame(
                    0x0B19, "000000000001", 2, self.body, **options
                ))
                with self.assertRaises(ProtocolError) as caught:
                    parse_message_body(message)
                self.assertEqual(caught.exception.kind, kind)
                self.assertIs(caught.exception.header, message.header)


if __name__ == "__main__":
    unittest.main()
