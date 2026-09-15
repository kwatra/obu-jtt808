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


def readings(upload: dict[str, Any]) -> list[dict[str, Any]]:
    """Interpret only bounded records already admitted by the envelope/body parser."""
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
