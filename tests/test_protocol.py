from __future__ import annotations

import unittest

from jtt808_server.protocol import (
    ProtocolError,
    RESULT_OK,
    build_common_response,
    build_frame,
    build_registration_response,
    escape,
    parse_frame,
    parse_message_body,
    unescape,
    xor_checksum,
)
from tests.fixtures import (
    AUTH_CODE,
    CAPTURED_AUTHENTICATION,
    CAPTURED_LOCATION,
    CAPTURED_REGISTRATION,
    TERMINAL_ID,
)


class ProtocolTests(unittest.TestCase):
    def test_escape_round_trip(self):
        payload = b"\x01\x7d\x02\x7e\xff"
        self.assertEqual(unescape(escape(payload)), payload)
        with self.assertRaisesRegex(ProtocolError, "invalid escape"):
            unescape(b"\x7d\x03")
        with self.assertRaisesRegex(ProtocolError, "dangling"):
            unescape(b"\x01\x7d")

    def test_real_registration_and_authentication_samples(self):
        registration = parse_frame(CAPTURED_REGISTRATION)
        self.assertEqual(registration.header.terminal_id, TERMINAL_ID)
        self.assertEqual(registration.header.edition, "legacy-2011/2013")
        self.assertEqual(registration.header.body_length, 38)
        self.assertEqual(parse_message_body(registration)["province"], 0)

        authentication = parse_frame(CAPTURED_AUTHENTICATION)
        self.assertEqual(parse_message_body(authentication)["authentication_code_bytes"], AUTH_CODE)

    def test_real_chemito_location_extensions_are_lossless(self):
        message = parse_frame(CAPTURED_LOCATION)
        parsed = parse_message_body(message)
        self.assertEqual(parsed["gps_time"], "2026-07-31T12:34:38Z")
        self.assertEqual(len(parsed["extensions"]), 17)
        extensions = {item["id"]: item for item in parsed["extensions"]}
        self.assertEqual(extensions[0x41]["raw_hex"], "007E")
        self.assertEqual(extensions[0x42]["inferred_supply_voltage_v"], 26.4)
        self.assertTrue(extensions[0x42]["inference_unverified"])
        self.assertEqual(extensions[0x14]["raw_hex"], "00000000")

    def test_checksum_and_declared_length_are_strict(self):
        bad_checksum = bytearray(CAPTURED_AUTHENTICATION)
        bad_checksum[-2] ^= 0x01
        with self.assertRaisesRegex(ProtocolError, "computed"):
            parse_frame(bytes(bad_checksum))

        decoded = bytearray(unescape(CAPTURED_AUTHENTICATION[1:-1]))
        decoded[3] = 0x07  # claim one extra body byte
        decoded[-1] = xor_checksum(decoded[:-1])
        malformed = b"\x7e" + escape(bytes(decoded)) + b"\x7e"
        with self.assertRaises(ProtocolError) as context:
            parse_frame(malformed)
        self.assertEqual(context.exception.kind, "body_length")
        self.assertIsNotNone(context.exception.header)

    def test_2019_versioned_and_subpackage_header_fields(self):
        frame = build_frame(
            0x0900,
            "12345678901234567890",
            0x2345,
            b"fragment",
            protocol_version=1,
            package_total=3,
            package_number=2,
        )
        message = parse_frame(frame)
        self.assertTrue(message.header.versioned)
        self.assertEqual(message.header.protocol_version, 1)
        self.assertEqual(message.header.terminal_id, "12345678901234567890")
        self.assertEqual(message.header.package_total, 3)
        self.assertEqual(message.header.package_number, 2)

        response = parse_frame(build_common_response(message.header, 7, RESULT_OK))
        self.assertTrue(response.header.versioned)
        self.assertEqual(response.header.protocol_version, 1)
        self.assertEqual(response.header.terminal_id, "12345678901234567890")

    def test_application_encryption_bits_are_exposed(self):
        frame = build_frame(0x0002, TERMINAL_ID, 1, encryption=3)
        self.assertEqual(parse_frame(frame).header.encryption, 3)

    def test_terminal_common_response_body(self):
        frame = build_frame(
            0x0001,
            TERMINAL_ID,
            2,
            b"\x00\x10\x81\x03\x00",
        )
        parsed = parse_message_body(parse_frame(frame))
        self.assertEqual(
            parsed,
            {"response_serial": 0x0010, "response_message_id": 0x8103, "result": 0},
        )

    def test_acknowledgements_copy_request_identity_and_answer_fields(self):
        request = parse_frame(CAPTURED_AUTHENTICATION)
        common = parse_frame(build_common_response(request.header, 9, RESULT_OK))
        self.assertEqual(common.header.message_id, 0x8001)
        self.assertEqual(common.header.terminal_id, TERMINAL_ID)
        self.assertEqual(int.from_bytes(common.body[:2], "big"), request.header.serial)
        self.assertEqual(int.from_bytes(common.body[2:4], "big"), 0x0102)
        self.assertEqual(common.body[4], RESULT_OK)

        registration = parse_frame(CAPTURED_REGISTRATION)
        response = parse_frame(
            build_registration_response(registration.header, 10, 0, AUTH_CODE)
        )
        self.assertEqual(response.header.message_id, 0x8100)
        self.assertEqual(response.body[:3], registration.header.serial.to_bytes(2, "big") + b"\x00")
        self.assertEqual(response.body[3:], AUTH_CODE)


if __name__ == "__main__":
    unittest.main()
