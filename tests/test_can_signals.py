import unittest

from jtt808_server.can_signals import DEFINITIONS, Signal, readings
from jtt808_server.protocol import parse_can_upload
from tests.test_can_protocol import can_body


def signal_body(*, rpm=16000, coolant=100, fuel=100, economy=2560, speed=12800, source=0x45):
    return can_body([
        (0x18F00400 | source, b"\xff\xff\xff" + rpm.to_bytes(2, "little") + b"\xff"*3),
        (0x58FEEE00 | source, bytes([coolant]) + b"\xff"*7),
        (0x58FEF200 | source, fuel.to_bytes(2, "little") + economy.to_bytes(2, "little") + b"\xff"*4),
        (0x58FEF100 | source, b"\xff" + speed.to_bytes(2, "little") + b"\xff"*5),
        (0x18FF4100 | source, bytes.fromhex("1020304050607080")),
    ])


class CANSignalTests(unittest.TestCase):
    def test_known_synthetic_values_and_source_metadata(self):
        upload = {"decoded": parse_can_upload(signal_body())}
        results = readings(upload)
        values = {item["spn"]: (item["value"], item["unit"]) for item in results}
        self.assertEqual(values, {190: (2000, "rpm"), 110: (60, "\u00b0C"),
                                  183: (5, "L/h"), 184: (5, "km/L"), 84: (50, "km/h")})
        self.assertTrue(all(item["status"] == "valid" and not item["vehicle_mapping_verified"]
                            and item["source_address"] == 0x45 and item["destination_address"] is None
                            and item["channel"] == 0 and item["reference"] for item in results))
        self.assertEqual(upload["decoded"]["items"][0]["warnings"], ["standard_flag_with_extended_identifier"])
        self.assertEqual(upload["decoded"]["items"][0]["j1939"]["signals"], [],
                         "Wire-parser metadata remains unchanged; numerical interpretation is separate")
        self.assertEqual(upload["decoded"]["items"][-1]["data_hex"], "1020304050607080")

    def test_every_definition_zero_ceiling_exceptions_and_little_endian_low_bytes(self):
        for definitions in DEFINITIONS.values():
            for definition in definitions:
                maximum = definition.maximum_raw
                for raw, status in [
                    (0, "valid"), (maximum, "valid"), (maximum + 1, "reserved"),
                    (0xFE << (8*(definition.length-1)), "error"),
                    (0xFF << (8*(definition.length-1)), "not_available"),
                    ((1 << (8*definition.length))-1, "not_available"),
                ]:
                    payload = bytearray(b"\xa5"*8)
                    payload[definition.start_byte:definition.start_byte+definition.length] = raw.to_bytes(definition.length, "little")
                    result = definition.decode(bytes(payload))
                    with self.subTest(spn=definition.spn, raw=raw):
                        self.assertEqual(result["status"], status)
                        self.assertEqual(result["value"], round(raw*definition.scale+definition.offset, definition.precision)
                                         if status == "valid" else None)
                if definition.length == 2:
                    for low in (0xFE, 0xFF):
                        payload = bytearray(8)
                        payload[definition.start_byte] = low
                        result = definition.decode(bytes(payload))
                        self.assertEqual(result["status"], "valid", "Exceptional low byte alone is not a sentinel")
                        self.assertEqual(result["value"], round(low*definition.scale+definition.offset, definition.precision))

    def test_fractional_resolution_and_zero_are_preserved(self):
        result = {item["spn"]: item for item in readings({"decoded": parse_can_upload(
            signal_body(rpm=4968, fuel=0, economy=1, speed=1, coolant=0))})}
        self.assertEqual(result[190]["value"], 621)
        self.assertEqual(result[183]["value"], 0)
        self.assertEqual(result[184]["value"], 0.001953125)
        self.assertEqual(result[84]["value"], 0.00390625)
        self.assertEqual(result[110]["value"], -40)

    def test_unknown_soc_candidate_page_bits_standard_and_calculated_are_not_guessed(self):
        for word in (0x18FF41F0, 0x1CFDD1F0, 0x18FCB7F0, 0x19F00445, 0x1AF00445,
                     0x38F00445, 0x78F00445, 0x000007FF):
            with self.subTest(word=word):
                self.assertEqual(readings({"decoded": parse_can_upload(can_body([(word, bytes(8))]))}), [])
        self.assertEqual(readings({"decoded": None}), [])
        self.assertEqual(len(readings({"decoded": parse_can_upload(can_body([(0xD8F00445, bytes(8))]))})), 1)
        self.assertEqual(readings({"decoded": parse_can_upload(can_body([(0xD8F00445, bytes(8))]))})[0]["channel"], 1)

    def test_duplicate_records_and_sources_remain_distinct(self):
        upload = {"decoded": parse_can_upload(can_body([
            (0x58F00445, bytes(8)), (0x58F00445, bytes(8)),
            (0x58F00446, bytes(8)), (0xD8F00445, bytes(8)),
        ]))}
        result = readings(upload)
        self.assertEqual([item["record_index"] for item in result], [0, 1, 2, 3])
        self.assertEqual([item["source_address"] for item in result], [0x45, 0x45, 0x46, 0x45])
        self.assertEqual([item["channel"] for item in result], [0, 0, 0, 1])

    def test_bad_definition_and_payload_lengths_fail_explicitly(self):
        source = DEFINITIONS[0xF004][0]
        for payload in (b"", bytes(7), bytes(9)):
            with self.assertRaises(ValueError):
                source.decode(payload)
        for start, length, maximum in ((-1, 1, 250), (7, 2, 64255), (0, 3, 100), (0, 1, 255)):
            with self.assertRaises(ValueError):
                Signal(1, "synthetic", "test", start, length, 1, 0, "test", 0, maximum, "synthetic")


if __name__ == "__main__":
    unittest.main()
