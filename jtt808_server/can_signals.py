"""Read-only, explicitly conditional J1939 signal interpretation."""
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Signal:
    spn: int
    name: str
    category: str
    start_byte: int
    length: int
    scale: float
    offset: float
    unit: str
    precision: int
    maximum_raw: int
    reference: str

    def __post_init__(self) -> None:
        if self.length not in (1, 2) or not 0 <= self.start_byte <= 8 - self.length:
            raise ValueError("Signal must fit in an eight-byte payload")
        if not 0 <= self.maximum_raw <= (0xFA if self.length == 1 else 0xFAFF):
            raise ValueError("Signal normal range must exclude exceptional encodings")

    def decode(self, payload: bytes) -> dict[str, Any]:
        if len(payload) != 8:
            raise ValueError("J1939 interpretation requires eight data bytes")
        raw = int.from_bytes(payload[self.start_byte:self.start_byte + self.length], "little")
        most_significant = raw >> (8 * (self.length - 1))
        if most_significant == 0xFF:
            status = "not_available"
        elif most_significant == 0xFE:
            status = "error"
        elif raw > self.maximum_raw:
            status = "reserved"
        else:
            status = "valid"
        return {
            "spn": self.spn, "name": self.name, "category": self.category,
            "value": round(raw * self.scale + self.offset, self.precision) if status == "valid" else None,
            "unit": self.unit, "precision": self.precision, "status": status,
            "reference": self.reference,
        }


DEFINITIONS: dict[int, tuple[Signal, ...]] = {
    0xF004: (
        Signal(190, "Engine speed (RPM)", "rpm", 3, 2, 0.125, 0, "rpm", 3, 0xFAFF,
               "FMS Standard v03 (2012), sections 1.1.3 and overview, pages 9 and 50"),
    ),
    0xFEF2: (
        Signal(183, "Engine fuel rate", "fuel", 0, 2, 0.05, 0, "L/h", 2, 0xFAFF,
               "FMS Standard v03 (2012), section 1.1.12, page 20"),
        Signal(184, "Instantaneous fuel economy", "fuel", 2, 2, 1 / 512, 0, "km/L", 9, 0xFAFF,
               "FMS Standard v03 (2012), section 1.1.12, page 20; conservative raw ceiling"),
    ),
    0xFEF1: (
        Signal(84, "Wheel-based vehicle speed", "speed", 1, 2, 1 / 256, 0, "km/h", 8, 0xFAFF,
               "FMS Standard v03 (2012), section 1.2.1, page 27; conservative raw ceiling"),
    ),
    0xFEEE: (
        Signal(110, "Engine coolant temperature", "temperature", 0, 1, 1, -40, "\u00b0C", 0, 0xFA,
               "FMS Standard v03 (2012), section 1.1.9 and overview, pages 17 and 50"),
    ),
}


def readings(upload: dict[str, Any], decoder: str = "j1939") -> list[dict[str, Any]]:
    """Interpret only bounded records already admitted by the envelope/body parser."""
    if decoder == "vidya-v1":
        return vidya_readings(upload)
    if decoder != "j1939":
        raise ValueError("Unknown CAN decoder")
    decoded = upload["decoded"]
    if decoded is None:
        return []
    result = []
    for item in decoded["items"]:
        candidate = item["j1939"]
        if candidate is None:
            continue
        definitions = DEFINITIONS.get(candidate["pgn"], ())
        if not definitions:
            continue
        payload = bytes.fromhex(item["data_hex"])
        if len(payload) != 8:
            raise ValueError("J1939 interpretation requires eight data bytes")
        for definition in definitions:
            result.append({
                **definition.decode(payload),
                "record_index": item["index"], "can_id_hex": item["can_id_hex"],
                "channel": item["channel"], "pgn": candidate["pgn"],
                "source_address": candidate["source_address"],
                "destination_address": candidate["destination_address"],
                "vehicle_mapping_verified": False,
            })
    return result


DBC_SHA256 = "fe1395f5d9626d6f2d1ffe9e88880508f2475a2a8c71e16eeed49068facb7dcb"


@dataclass(frozen=True)
class VidyaSignal:
    symbol: str
    name: str
    category: str
    start: int
    length: int
    scale: float
    offset: float
    minimum: float
    maximum: float
    unit: str
    precision: int
    line: int
    unavailable: int | None = None

    def __post_init__(self) -> None:
        if not (0 <= self.start < 64 and 1 <= self.length <= 32
                and self.start + self.length <= 64 and self.minimum <= self.maximum):
            raise ValueError("Invalid Vidya signal definition")

    def decode(self, payload: bytes) -> dict[str, Any]:
        if len(payload) != 8:
            raise ValueError("Vidya interpretation requires eight data bytes")
        raw = (int.from_bytes(payload, "little") >> self.start) & ((1 << self.length) - 1)
        value = round(raw * self.scale + self.offset, self.precision)
        status = ("not_available" if raw == self.unavailable else
                  "valid" if self.minimum <= value <= self.maximum else "reserved")
        return {"name": self.name, "category": self.category, "value": value if status == "valid" else None,
                "unit": self.unit, "precision": self.precision, "status": status,
                "spn": None, "dbc_signal": self.symbol, "dbc_line": self.line,
                "reference": f"Vidya_Bus_DBC.dbc:{self.line} / WangHu V1.0 / SHA256 {DBC_SHA256}"}


# Exact identifiers include priority, destination and source; no PGN wildcarding.
VIDYA_MESSAGES: dict[int, tuple[str, tuple[VidyaSignal, ...]]] = {
    0x18FF41F0: ("MCU_STS1", (
        VidyaSignal("MotorSpeed", "Motor speed", "rpm", 0, 16, 1, -6000, -6000, 12000, "rpm", 0, 57),
        VidyaSignal("MotorTorque", "Motor torque", "torque", 16, 16, 1, -3200, -3200, 3200, "Nm", 0, 58),
        VidyaSignal("MCUCurrent", "Motor controller bus current", "current", 32, 16, 1, -1000, -1000, 1000, "A", 0, 59),
    )),
    0x18FF51F0: ("MCU_STS2", (
        VidyaSignal("MotorTemp", "Motor temperature", "temperature", 0, 8, 1, -40, -40, 150, "\u00b0C", 0, 64),
        VidyaSignal("MCUTemp", "Motor controller temperature", "temperature", 8, 8, 1, -40, -40, 150, "\u00b0C", 0, 65),
        VidyaSignal("MCUVol", "Motor controller voltage", "voltage", 16, 16, .1, 0, 0, 800, "V", 1, 66),
        VidyaSignal("TorqueLimit_DriveMode", "Drive torque limit", "limit", 32, 12, 1, 0, 0, 3200, "Nm", 0, 67),
        VidyaSignal("TorqueLimit_GenerateMode", "Regenerative torque limit", "limit", 44, 12, 1, 0, 0, 3200, "Nm", 0, 68),
    )),
    0x1884EFF3: ("B2V_ST2", (
        VidyaSignal("B2V_ST2_SOC", "Battery state of charge (SOC)", "soc", 0, 8, .4, 0, 0, 100, "%", 1, 470),
        VidyaSignal("B2V_ST2_SOH", "Battery state of health (SOH)", "soh", 8, 8, .4, 0, 0, 100, "%", 1, 471),
        VidyaSignal("B2V_ST2_PackCurrent", "Pack current (charge negative)", "current", 16, 16, .1, -1000, -1000, 1000, "A", 1, 472),
        VidyaSignal("B2V_ST2_PackInsideVolt", "Pack inside voltage", "voltage", 32, 16, .1, 0, 0, 1000, "V", 1, 473),
    )),
    0x1886EFF3: ("B2V_ST4", tuple(
        VidyaSignal(f"B2V_ST4_{kind}_Temp", f"Battery {label} temperature", "temperature",
                    index * 8, 8, 1, -40, -40, 215, "\u00b0C", 0, 486 + index)
        for index, (kind, label) in enumerate((("Max", "maximum"), ("Min", "minimum"), ("Avg", "average")))
    )),
    0x1887EFF3: ("B2V_ST5", tuple(
        VidyaSignal(f"B2V_ST5_{kind}_Ucell", f"Cell {label} voltage", "voltage",
                    index * 16, 16, .001, 0, 0, 65.535, "V", 3, 495 + index)
        for index, (kind, label) in enumerate((("Max", "maximum"), ("Min", "minimum"), ("Avg", "average")))
    )),
    0x18EF4AEF: ("VCU_TBox0", (
        VidyaSignal("BrakePedalPosition_Tbox", "Brake pedal position", "pedal", 24, 8, 1, 0, 0, 100, "%", 0, 186),
        VidyaSignal("AcceleratorPedalPosition_Tbox", "Accelerator pedal position", "pedal", 32, 8, 1, 0, 0, 100, "%", 0, 187),
        VidyaSignal("VehicleSpeed_Tbox", "Vehicle speed", "speed", 40, 16, .1, 0, 0, 220, "km/h", 1, 188),
    )),
    0x18FEF217: ("IP_MileageInfo", (
        VidyaSignal("ODO", "Odometer", "distance", 0, 32, .1, 0, 0, 999999.9, "km", 1, 244),
        VidyaSignal("Trip", "Trip distance", "distance", 32, 16, .1, 0, 0, 6553.5, "km", 1, 245),
    )),
    0x1889EFF3: ("B2V_ST7", tuple(
        VidyaSignal(symbol, name, "temperature", index * 8, 8, 1, -40, -40, 215, "\u00b0C", 0, 506 + index, 255)
        for index, (symbol, name) in enumerate((
            ("B2V_ST7_Gun1DCPosTemp", "Charge connector A DC+ temperature"),
            ("B2V_ST7_Gun1DCNegTemp", "Charge connector A DC- temperature"),
            ("B2V_ST7_Gun2DCPosTemp", "Charge connector B DC+ temperature"),
            ("B2V_ST7_Gun2DCNegTemp", "Charge connector B DC- temperature"),
        ))
    )),
    0x18C1EFF3: ("B2V_Ucell", tuple(
        VidyaSignal(f"B2V_Ucell_{16 + index * 16}", "Cell voltage", "cell",
                    16 + index * 16, 16, .001, 0, 0, 65.54, "V", 3, 358 + index, 65535)
        for index in range(3)
    )),
    0x18C2EFF3: ("B2V_Temp", tuple(
        VidyaSignal(f"B2V_Temp_{16 + index * 8}", "Battery sensor temperature", "temperature",
                    16 + index * 8, 8, 1, -40, -40, 215, "\u00b0C", 0, 364 + index, 255)
        for index in range(6)
    )),
}


def vidya_readings(upload: dict[str, Any]) -> list[dict[str, Any]]:
    """Apply the operator-selected dictionary, not an inferred vehicle identity."""
    if upload["decoded"] is None:
        return []
    result = []
    for item in upload["decoded"]["items"]:
        can_id = int(item["can_id_hex"], 16)
        if can_id not in VIDYA_MESSAGES or item["j1939"] is None:
            continue
        message, definitions = VIDYA_MESSAGES[can_id]
        payload = bytes.fromhex(item["data_hex"])
        indexed = can_id in {0x18C1EFF3, 0x18C2EFF3}
        first = int.from_bytes(payload[:2], "little") if indexed else None
        for slot, definition in enumerate(definitions):
            reading = definition.decode(payload)
            identity = f"vidya-v1:{message}.{definition.symbol}"
            if indexed:
                index = first + slot
                valid_index = first >= 1 and index <= 65535
                # Slot offsets are not sensor identities: adjacent packets can start anywhere.
                identity = f"vidya-v1:{message}:{index}" if valid_index else identity + ":invalid-index"
                reading["component_index"] = index if valid_index else None
                reading["name"] += f" #{index}" if valid_index else " / invalid starting index"
                if not valid_index:
                    reading.update(status="reserved", value=None)
            candidate = item["j1939"]
            reading.update(
                signal_id=identity, decoder="vidya-v1", dbc_message=message, dbc_sha256=DBC_SHA256,
                record_index=item["index"], can_id_hex=item["can_id_hex"], channel=item["channel"],
                pgn=candidate["pgn"], source_address=candidate["source_address"],
                destination_address=candidate["destination_address"], vehicle_mapping_verified=False,
            )
            result.append(reading)
    return result
