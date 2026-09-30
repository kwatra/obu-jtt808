import http.client
import json
from pathlib import Path
import random
import shutil
import subprocess
from datetime import timedelta
import unittest

from jtt808_server.can_signals import DBC_SHA256, VIDYA_MESSAGES, readings
from jtt808_server.dashboard import DashboardQueryError, DashboardServer
from jtt808_server.protocol import parse_can_upload
from tests.test_can_dashboard import CANFixture, CANPreviewQueries, FIRST, SECOND
from tests.test_can_protocol import can_body
from tests.test_can_signals import signal_body
from tests.test_dashboard import NOW
from tests.test_dashboard_viewport_browser import BROWSER


def vidya_body(rpm=6500, soc=200, *, channel=0):
    return can_body([
        (0x18FF41F0 | (channel << 31), rpm.to_bytes(2, "little") + (3300).to_bytes(2, "little")
         + (1010).to_bytes(2, "little") + bytes(2)),
        (0x1884EFF3, bytes([soc, 225]) + (9500).to_bytes(2, "little") + (6200).to_bytes(2, "little") + bytes(2)),
        (0x18FEF217, (123456).to_bytes(4, "little") + (234).to_bytes(2, "little") + bytes(2)),
    ])


def decode(identifier, payload):
    return readings({"decoded": parse_can_upload(can_body([(identifier, payload)]))}, "vidya-v1")


class VidyaDecoderTests(unittest.TestCase):
    def test_core_scaling_units_provenance_and_no_generic_fuel(self):
        values = readings({"decoded": parse_can_upload(vidya_body())}, "vidya-v1")
        by_symbol = {item["dbc_signal"]: item for item in values}
        expected = {"MotorSpeed": 500, "MotorTorque": 100, "MCUCurrent": 10, "B2V_ST2_SOC": 80,
                    "B2V_ST2_SOH": 90, "B2V_ST2_PackCurrent": -50, "B2V_ST2_PackInsideVolt": 620,
                    "ODO": 12345.6, "Trip": 23.4}
        self.assertEqual({key: value["value"] for key, value in by_symbol.items()}, expected)
        for value in values:
            self.assertIsNone(value["spn"])
            self.assertEqual(value["dbc_sha256"], DBC_SHA256)
            self.assertIn(f":{value['dbc_line']}", value["reference"])
            self.assertFalse(value["vehicle_mapping_verified"])
            self.assertTrue(value["signal_id"].startswith("vidya-v1:"))
        self.assertFalse(any(item["category"] == "fuel" for item in values))

    def test_exact_id_calculated_flag_and_channel(self):
        for identifier in (0x18FF41F1, 0x18EF4BEF, 0x0CFF41F0, 0x19FF41F0, 0x38FF41F0, 0x18F00445):
            self.assertEqual(decode(identifier, bytes(8)), [])
        result = decode(0xD8FF41F0, bytes(8))
        self.assertEqual(len(result), 3)
        self.assertTrue(all(item["channel"] == 1 for item in result))
        self.assertEqual(len(decode(0x18FF41F0, bytes(8))), 3, "Retain observed extended-ID flag conflict handling")
        self.assertEqual(readings({"decoded": None}, "vidya-v1"), [])
        with self.assertRaises(ValueError):
            readings({"decoded": None}, "unknown")

    def test_every_field_independent_bit_extraction_and_range(self):
        rng = random.Random(9271)
        for identifier, (_, definitions) in VIDYA_MESSAGES.items():
            for definition in definitions:
                for raw in [0, 1, (1 << definition.length) - 1, *[rng.randrange(1 << definition.length) for _ in range(20)]]:
                    word = rng.getrandbits(64)
                    mask = ((1 << definition.length) - 1) << definition.start
                    payload = ((word & ~mask) | (raw << definition.start)).to_bytes(8, "little")
                    value = definition.decode(payload)
                    expected = round(raw * definition.scale + definition.offset, definition.precision)
                    status = ("not_available" if raw == definition.unavailable else
                              "valid" if definition.minimum <= expected <= definition.maximum else "reserved")
                    with self.subTest(identifier=hex(identifier), symbol=definition.symbol, raw=raw):
                        self.assertEqual(value["status"], status)
                        self.assertEqual(value["value"], expected if status == "valid" else None)
                with self.assertRaises(ValueError):
                    definition.decode(bytes(7))

    def test_nibble_fields_and_no_blanket_j1939_sentinel(self):
        payload = ((1234 << 32) | (2345 << 44)).to_bytes(8, "little")
        values = {item["dbc_signal"]: item["value"] for item in decode(0x18FF51F0, payload)}
        self.assertEqual(values["TorqueLimit_DriveMode"], 1234)
        self.assertEqual(values["TorqueLimit_GenerateMode"], 2345)
        self.assertEqual(decode(0x1886EFF3, b"\xff"*8)[0]["value"], 215)
        self.assertEqual(decode(0x1887EFF3, b"\xff"*8)[0]["value"], 65.535)
        self.assertTrue(all(item["status"] == "not_available" for item in decode(0x1889EFF3, b"\xff"*8)))
        self.assertIsNone(decode(0x1884EFF3, b"\xff"*8)[0]["value"])
        self.assertEqual(decode(0x1884EFF3, bytes([250]) + bytes(7))[0]["value"], 100)
        self.assertEqual(decode(0x1884EFF3, bytes([251]) + bytes(7))[0]["status"], "reserved")

    def test_indexed_cells_preserve_identity_padding_and_invalid_indices(self):
        first = decode(0x18C1EFF3, b"\x01\x00" + (3300).to_bytes(2, "little") * 2 + b"\xff\xff")
        next_frame = decode(0x18C1EFF3, b"\x02\x00" + (3400).to_bytes(2, "little") * 3)
        self.assertEqual([item["component_index"] for item in first], [1, 2, 3])
        self.assertEqual(first[1]["signal_id"], next_frame[0]["signal_id"])
        self.assertEqual(first[2]["status"], "not_available")
        self.assertEqual(first[0]["value"], 3.3)
        invalid = decode(0x18C2EFF3, bytes(8))
        self.assertTrue(all(item["component_index"] is None and item["value"] is None for item in invalid))
        temperatures = decode(0x18C2EFF3, b"\x07\x00" + bytes([80, 81, 82, 83, 84, 255]))
        self.assertEqual([item["component_index"] for item in temperatures], list(range(7, 13)))
        self.assertEqual(temperatures[0]["value"], 40)
        self.assertIsNone(temperatures[-1]["value"])


class VidyaFixture(CANFixture):
    def _seed(self):
        super()._seed()
        self.add_can(signal_body(), when=NOW - timedelta(minutes=2))
        self.add_can(vidya_body(rpm=6200, soc=150), when=NOW - timedelta(seconds=60))
        self.add_can(vidya_body(), when=NOW - timedelta(seconds=30))
        self.add_can(vidya_body(rpm=6000, soc=250), terminal=SECOND, when=NOW - timedelta(seconds=20))
        self.add_can(vidya_body(soc=255), accepted=False, when=NOW - timedelta(seconds=10))


class VidyaDashboardTests(VidyaFixture):
    def test_can_page_names_the_vidya_source_and_distinguishes_legacy(self):
        server = DashboardServer(self.config, self.database_path, self.metrics, self.readiness)
        server.start()
        self.addCleanup(server.stop)
        connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
        self.addCleanup(connection.close)
        connection.request("GET", "/can")
        response = connection.getresponse()
        self.assertEqual(response.status, 200)
        page = response.read().decode("utf-8")
        notice = (
            '<p id="can-dbc-source" class="can-signal-caveat"><strong>Signal mapping source (Vidya): '
            '<code>Vidya_Bus_DBC.dbc</code> (WangHu V1.0).</strong> '
            'Uses reviewed static mappings derived from this file, not runtime DBC loading. '
            'Legacy J1939 uses separate definitions.</p>'
        )
        self.assertIn(notice, page)
        self.assertLess(page.index(notice), page.index('id="can-signals-scope"'))
        self.assertLess(page.index(notice), page.index('id="can-raw-details"'))

    def test_history_series_distinct_signals_no_write_or_generic_fallback(self):
        before = "\n".join(self.store.connection.iterdump())
        result = self.snapshot(scope="all", decoder="vidya-v1", signals=1, history=1, series=1)
        self.assertEqual(result["filters"]["decoder"], "vidya-v1")
        groups = result["history"]["series"]
        self.assertEqual(len(groups), 18)
        self.assertEqual(len({(group["terminal_id"], group["reading"]["signal_id"]) for group in groups}), 18)
        self.assertTrue(all(group["reading"]["spn"] is None for group in groups))
        soc = next(group for group in groups if group["terminal_id"] == FIRST and group["reading"]["dbc_signal"] == "B2V_ST2_SOC")
        self.assertEqual([(point[3], point[4], point[5]) for point in soc["points"]],
                         [(None, "reserved", False), (80, "valid", True), (60, "valid", True)])
        self.assertEqual(before, "\n".join(self.store.connection.iterdump()))
        with self.assertRaises(DashboardQueryError):
            self.snapshot(decoder="unknown")
        with self.assertRaises(DashboardQueryError):
            self.snapshot(decoder=["vidya-v1", "j1939"])

    def test_bounded_paging_and_encrypted_uploads(self):
        for i in range(102):
            self.add_can(vidya_body(), when=NOW - timedelta(seconds=i))
        first = self.snapshot(scope="all", signals=1, history=1, series=1, decoder="vidya-v1")
        self.assertEqual(first["history"]["scanned_uploads"], 100)
        self.assertTrue(first["history"]["has_more"])
        second = self.snapshot(scope="all", signals=1, history=1, series=1, decoder="vidya-v1",
                               history_before_id=first["history"]["next_before_id"])
        a = {point[0] for group in first["history"]["series"] for point in group["points"]}
        b = {point[0] for group in second["history"]["series"] for point in group["points"]}
        self.assertFalse(a & b)
        for option in ({"encrypted": 1}, {"package": True}):
            self.add_can(vidya_body(), accepted=False, **option)
            self.assertEqual(self.snapshot(scope="all", limit=1, signals=1, decoder="vidya-v1")["uploads"][0]["readings"], [])


class VidyaBrowserTests(VidyaFixture):
    @unittest.skipUnless(BROWSER and shutil.which("node"), "Real Chromium and Node.js required")
    def test_vidya_default_cards_history_shared_charts_and_legacy_switch(self):
        server = DashboardServer(self.config, self.database_path, self.metrics, self.readiness)
        server.queries = CANPreviewQueries(self.database_path, self.config)
        server.start()
        self.addCleanup(server.stop)
        root = Path(__file__).parents[1]
        result = subprocess.run(["node", str(root / "tests" / "vidya_browser.js"), BROWSER,
                                 f"http://127.0.0.1:{server.port}"], cwd=root, capture_output=True,
                                text=True, encoding="utf-8", timeout=90)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)["browser_errors"], 0)


if __name__ == "__main__":
    unittest.main()
