"""JT/T 808 framing, headers, pilot message bodies, and responses.

The repository captures use the legacy JT/T 808 header (six BCD terminal
identity bytes).  The parser also understands the version-flagged JT/T
808-2019 header (version byte and ten BCD terminal identity bytes).  The
Chemito-specific message bodies and location TLVs observed in the captures are
kept losslessly: known values are decoded and every unknown extension remains
available as hex.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import hashlib
from typing import Any

DELIMITER = 0x7E
ESCAPE = 0x7D
MAX_BODY_LENGTH = 0x03FF

RESULT_OK = 0x00
RESULT_FAIL = 0x01
RESULT_MESSAGE_ERROR = 0x02
RESULT_UNSUPPORTED = 0x03

REGISTRATION_OK = 0x00
REGISTRATION_VEHICLE_ALREADY_REGISTERED = 0x01
REGISTRATION_VEHICLE_NOT_FOUND = 0x02
REGISTRATION_TERMINAL_ALREADY_REGISTERED = 0x03
REGISTRATION_TERMINAL_NOT_FOUND = 0x04

MESSAGE_NAMES = {
    0x0001: "terminal_common_response",
    0x0002: "heartbeat",
    0x0100: "registration",
    0x0102: "authentication",
    0x0107: "chemito_terminal_properties",
    0x0200: "location_report",
    0x0705: "can_bus_upload",
    0x0B12: "chemito_json_status",
    0x0B19: "chemito_apc_upload",
    0x0FF0: "chemito_time_window",
    0x8001: "platform_common_response",
    0x8100: "registration_response",
}

CHEMITO_LOCATION_EXTENSION_LENGTHS = {
    0x01: 4,
    0x03: 2,
    0x14: 4,
    0x15: 4,
    0x16: 4,
    0x17: 2,
    0x18: 2,
    0x1A: 1,
    0x24: 4,
    0x25: 4,
    0x28: 1,
    0x30: 1,
    0x31: 1,
    0x41: 2,
    0x42: 2,
    0x43: 2,
    0x50: 2,
}


class ProtocolError(ValueError):
    """A frame cannot be accepted.

    ``header`` is populated only when framing, escaping, checksum, and the
    complete header were trustworthy.  Callers may then send a negative common
    response without acknowledging corrupt bytes as successful.
    """

    def __init__(self, kind: str, detail: str, header: Header | None = None):
        super().__init__(detail)
        self.kind = kind
        self.detail = detail
        self.header = header


@dataclass(frozen=True)
class Header:
    message_id: int
    attributes: int
    body_length: int
    encryption: int
    subpackaged: bool
    versioned: bool
    protocol_version: int | None
    terminal_id: str
    serial: int
    package_total: int | None = None
    package_number: int | None = None

    @property
    def edition(self) -> str:
        return "2019" if self.versioned else "legacy-2011/2013"


@dataclass(frozen=True)
class Message:
    header: Header
    body: bytes
    raw: bytes
    unescaped: bytes


def xor_checksum(data: bytes) -> int:
    value = 0
    for byte in data:
        value ^= byte
    return value


def escape(data: bytes) -> bytes:
    out = bytearray()
    for byte in data:
        if byte == DELIMITER:
            out.extend((ESCAPE, 0x02))
        elif byte == ESCAPE:
            out.extend((ESCAPE, 0x01))
        else:
            out.append(byte)
    return bytes(out)


def unescape(data: bytes) -> bytes:
    out = bytearray()
    index = 0
    while index < len(data):
        byte = data[index]
        if byte != ESCAPE:
            if byte == DELIMITER:
                raise ProtocolError("escaping", "unescaped 0x7E inside frame")
            out.append(byte)
            index += 1
            continue
        if index + 1 >= len(data):
            raise ProtocolError("escaping", "dangling 0x7D at end of frame")
        following = data[index + 1]
        if following == 0x01:
            out.append(ESCAPE)
        elif following == 0x02:
            out.append(DELIMITER)
        else:
            raise ProtocolError(
                "escaping", f"invalid escape sequence 0x7D 0x{following:02X}"
            )
        index += 2
    return bytes(out)


def decode_bcd(data: bytes) -> str:
    digits: list[str] = []
    for byte in data:
        high, low = byte >> 4, byte & 0x0F
        if high > 9 or low > 9:
            raise ProtocolError("terminal_identity", "terminal identity is not valid BCD")
        digits.extend((str(high), str(low)))
    return "".join(digits)


def encode_bcd(digits: str, byte_length: int) -> bytes:
    if not digits.isdigit():
        raise ValueError("terminal identity must contain decimal digits only")
    width = byte_length * 2
    if len(digits) > width:
        raise ValueError(f"terminal identity is longer than {width} digits")
    padded = digits.rjust(width, "0")
    return bytes(
        (int(padded[index]) << 4) | int(padded[index + 1])
        for index in range(0, width, 2)
    )


def _u16(data: bytes, offset: int) -> int:
    return int.from_bytes(data[offset : offset + 2], "big")


def _u32(data: bytes, offset: int) -> int:
    return int.from_bytes(data[offset : offset + 4], "big")


def parse_frame(raw: bytes) -> Message:
    if len(raw) < 2 or raw[0] != DELIMITER or raw[-1] != DELIMITER:
        raise ProtocolError("framing", "frame must begin and end with 0x7E")

    payload = unescape(raw[1:-1])
    if len(payload) < 13:
        raise ProtocolError("truncated", "frame is shorter than a legacy header plus checksum")
    if xor_checksum(payload[:-1]) != payload[-1]:
        raise ProtocolError(
            "checksum",
            f"checksum 0x{payload[-1]:02X}, computed 0x{xor_checksum(payload[:-1]):02X}",
        )

    message_id = _u16(payload, 0)
    attributes = _u16(payload, 2)
    body_length = attributes & MAX_BODY_LENGTH
    encryption = (attributes >> 10) & 0x07
    subpackaged = bool(attributes & 0x2000)
    versioned = bool(attributes & 0x4000)

    if versioned:
        base_header_length = 17
        if len(payload) < base_header_length + 1:
            raise ProtocolError("truncated", "frame is shorter than a 2019 header plus checksum")
        protocol_version = payload[4]
        terminal_id = decode_bcd(payload[5:15])
        serial = _u16(payload, 15)
    else:
        base_header_length = 12
        protocol_version = None
        terminal_id = decode_bcd(payload[4:10])
        serial = _u16(payload, 10)

    header_length = base_header_length + (4 if subpackaged else 0)
    if len(payload) < header_length + 1:
        raise ProtocolError("truncated", "subpackaged header is incomplete")

    package_total = package_number = None
    if subpackaged:
        package_total = _u16(payload, base_header_length)
        package_number = _u16(payload, base_header_length + 2)

    header = Header(
        message_id=message_id,
        attributes=attributes,
        body_length=body_length,
        encryption=encryption,
        subpackaged=subpackaged,
        versioned=versioned,
        protocol_version=protocol_version,
        terminal_id=terminal_id,
        serial=serial,
        package_total=package_total,
        package_number=package_number,
    )
    body = payload[header_length:-1]
    if len(body) != body_length:
        raise ProtocolError(
            "body_length",
            f"header declares {body_length} body bytes; frame carries {len(body)}",
            header,
        )
    return Message(header=header, body=body, raw=raw, unescaped=payload)


def build_frame(
    message_id: int,
    terminal_id: str,
    serial: int,
    body: bytes = b"",
    *,
    encryption: int = 0,
    protocol_version: int | None = None,
    package_total: int | None = None,
    package_number: int | None = None,
) -> bytes:
    if len(body) > MAX_BODY_LENGTH:
        raise ValueError("message body requires JT/T 808 subpackaging")
    if not 0 <= encryption <= 7:
        raise ValueError("encryption selector must fit three bits")
    if not 0 <= serial <= 0xFFFF:
        raise ValueError("serial must fit 16 bits")

    versioned = protocol_version is not None
    subpackaged = package_total is not None or package_number is not None
    if subpackaged and (package_total is None or package_number is None):
        raise ValueError("both package_total and package_number are required")

    attributes = len(body) | (encryption << 10)
    if subpackaged:
        attributes |= 0x2000
    if versioned:
        attributes |= 0x4000

    header = message_id.to_bytes(2, "big") + attributes.to_bytes(2, "big")
    if versioned:
        if not 0 <= int(protocol_version) <= 0xFF:
            raise ValueError("protocol version must fit one byte")
        header += bytes((int(protocol_version),)) + encode_bcd(terminal_id, 10)
    else:
        header += encode_bcd(terminal_id, 6)
    header += serial.to_bytes(2, "big")
    if subpackaged:
        if not (1 <= int(package_number) <= int(package_total) <= 0xFFFF):
            raise ValueError("invalid JT/T 808 subpackage numbering")
        header += int(package_total).to_bytes(2, "big")
        header += int(package_number).to_bytes(2, "big")

    payload = header + body
    checked = payload + bytes((xor_checksum(payload),))
    return bytes((DELIMITER,)) + escape(checked) + bytes((DELIMITER,))


def build_common_response(
    request: Header, platform_serial: int, result: int = RESULT_OK
) -> bytes:
    body = (
        request.serial.to_bytes(2, "big")
        + request.message_id.to_bytes(2, "big")
        + bytes((result,))
    )
    return build_frame(
        0x8001,
        request.terminal_id,
        platform_serial,
        body,
        protocol_version=request.protocol_version,
    )


def build_registration_response(
    request: Header,
    platform_serial: int,
    result: int,
    authentication_code: bytes = b"",
) -> bytes:
    body = request.serial.to_bytes(2, "big") + bytes((result,))
    if result == REGISTRATION_OK:
        body += authentication_code
    return build_frame(
        0x8100,
        request.terminal_id,
        platform_serial,
        body,
        protocol_version=request.protocol_version,
    )


def parse_message_body(message: Message) -> dict[str, Any]:
    message_id = message.header.message_id
    if message_id == 0x0100:
        return parse_registration(message.body, message.header.versioned)
    if message_id == 0x0102:
        return {
            "authentication_code": message.body.decode("latin-1"),
            "authentication_code_bytes": message.body,
        }
    if message_id == 0x0001:
        if len(message.body) != 5:
            raise ProtocolError("message_body", "terminal common response must be five bytes", message.header)
        return {
            "response_serial": _u16(message.body, 0),
            "response_message_id": _u16(message.body, 2),
            "result": message.body[4],
        }
    if message_id == 0x0002:
        if message.body:
            raise ProtocolError("message_body", "heartbeat body must be empty", message.header)
        return {}
    if message_id == 0x0200:
        return parse_location(message.body, message.header)
    if message_id == 0x0705:
        return parse_can_upload(message.body, message.header)
    if message_id == 0x0107:
        return parse_chemito_properties(message.body, message.header)
    if message_id == 0x0B12:
        return {"text": message.body.decode("latin-1"), "raw_hex": message.body.hex().upper()}
    if message_id == 0x0B19:
        return parse_chemito_apc(message.body, message.header)
    if message_id == 0x0FF0:
        return parse_chemito_time_window(message.body, message.header)
    return {"raw_hex": message.body.hex().upper()}


def parse_can_upload(body: bytes, header: Header | None = None) -> dict[str, Any]:
    if not 7 <= len(body) <= MAX_BODY_LENGTH:
        raise ProtocolError("message_body", "CAN upload must contain a seven-byte prefix within the body limit", header)
    count = int.from_bytes(body[:2], "big")
    if not 1 <= count <= (MAX_BODY_LENGTH - 7) // 12 or len(body) != 7 + count * 12:
        raise ProtocolError("message_body", "CAN upload requires 1-84 matching twelve-byte records", header)
    items = []
    for index in range(count):
        offset = 7 + index * 12
        word = int.from_bytes(body[offset:offset + 4], "big")
        identifier = word & 0x1FFFFFFF
        extended = bool(word & 0x40000000)
        calculated = bool(word & 0x20000000)
        # Observed pilot uploads omit the extended flag even for 29-bit IDs.
        # Keep the declaration and discrepancy; do not silently repair the wire.
        mismatch = not extended and identifier > 0x7FF
        items.append({
            "index": index,
            "can_id_word_hex": f"{word:08X}",
            "can_id": identifier,
            "can_id_hex": f"{identifier:08X}",
            "channel": (word >> 31) & 1,
            "frame_format": "extended" if extended else "standard",
            "collection_method": "calculated" if calculated else "raw",
            "warnings": ["standard_flag_with_extended_identifier"] if mismatch else [],
            "data_hex": body[offset + 4:offset + 12].hex().upper(),
            "j1939": _j1939_candidate(identifier) if not calculated and (extended or mismatch) else None,
        })
    return {
        "item_count": count,
        "receive_time_raw_hex": body[2:7].hex().upper(),
        "receive_time_status": "uninterpreted_device_clock",
        "items": items,
    }


def _j1939_candidate(identifier: int) -> dict[str, Any]:
    pdu_format = (identifier >> 16) & 0xFF
    pdu_specific = (identifier >> 8) & 0xFF
    pgn = (identifier >> 8) & 0x3FFFF
    if pdu_format < 240:
        pgn &= 0x3FF00
    return {
        "evidence": "identifier_based_inference_not_vendor_verified",
        "priority": (identifier >> 26) & 7,
        "pgn": pgn,
        "pgn_hex": f"{pgn:05X}",
        "name": "EEC1 - Electronic Engine Controller 1" if pgn == 0xF004 else None,
        "source_address": identifier & 0xFF,
        "destination_address": pdu_specific if pdu_format < 240 else None,
        "signals": [],
    }


def parse_registration(body: bytes, versioned: bool) -> dict[str, Any]:
    minimum = 76 if versioned else 37
    if len(body) < minimum:
        raise ProtocolError("message_body", f"registration body has {len(body)} bytes; need at least {minimum}")
    if versioned:
        manufacturer = body[4:15]
        terminal_model = body[15:45]
        terminal_hardware_id = body[45:75]
        plate_colour_offset = 75
    else:
        manufacturer = body[4:9]
        terminal_model = body[9:29]
        terminal_hardware_id = body[29:36]
        plate_colour_offset = 36
    return {
        "province": _u16(body, 0),
        "city": _u16(body, 2),
        "manufacturer": manufacturer.rstrip(b"\x00").decode("latin-1"),
        "terminal_model": terminal_model.rstrip(b"\x00").decode("latin-1"),
        "terminal_hardware_id": terminal_hardware_id.rstrip(b"\x00").decode("latin-1"),
        "plate_colour": body[plate_colour_offset],
        "plate": body[plate_colour_offset + 1 :].rstrip(b"\x00").decode("latin-1"),
    }


def _decode_bcd_time(
    data: bytes, header: Header | None = None, *, assume_utc: bool = True
) -> tuple[str, str]:
    try:
        digits = decode_bcd(data)
        value = datetime.strptime("20" + digits, "%Y%m%d%H%M%S")
    except (ProtocolError, ValueError) as exc:
        raise ProtocolError("bcd_time", f"invalid BCD timestamp {data.hex().upper()}", header) from exc
    return digits, value.isoformat(timespec="seconds") + ("Z" if assume_utc else "")


def parse_chemito_apc(body: bytes, header: Header | None = None) -> dict[str, Any]:
    """Decode the vendor summary's section 26; clock/count semantics are unknown."""
    if header is not None and header.encryption:
        raise ProtocolError(
            "application_encryption_unsupported",
            "Chemito APC application-layer encryption is unsupported",
            header,
        )
    if header is not None and header.subpackaged:
        raise ProtocolError(
            "subpackaging_unsupported", "Chemito APC subpackaging is unsupported", header
        )
    if not 47 <= len(body) <= MAX_BODY_LENGTH:
        raise ProtocolError(
            "message_body", "Chemito APC upload requires 47-1023 body bytes", header
        )

    upload_types = {
        0: "APC count",
        1: "closing timeout",
        2: "power down reboot",
        3: "abnormal dropout",
    }
    if body[4] not in upload_types:
        raise ProtocolError("message_body", "Chemito APC upload type must be 0-3", header)
    latitude = _u32(body, 12)
    longitude = _u32(body, 16)
    if latitude > 90_000_000 or longitude > 180_000_000:
        raise ProtocolError("message_body", "Chemito APC coordinate magnitude is out of range", header)
    if _u16(body, 24) > 359:
        raise ProtocolError("message_body", "Chemito APC direction must be 0-359", header)
    if not 1 <= body[40] <= 8:
        raise ProtocolError("message_body", "Chemito APC door location must be 1-8", header)

    _, start = _decode_bcd_time(body[28:34], header, assume_utc=False)
    _, end = _decode_bcd_time(body[34:40], header, assume_utc=False)
    extensions: list[dict[str, Any]] = []
    offset = 47
    while offset < len(body):
        if offset + 2 > len(body):
            raise ProtocolError("message_body", "Chemito APC extension header is truncated", header)
        extension_id, length = body[offset], body[offset + 1]
        end_offset = offset + 2 + length
        if end_offset > len(body):
            raise ProtocolError(
                "message_body", f"Chemito APC extension 0x{extension_id:02X} is truncated", header
            )
        extensions.append({
            "id": extension_id,
            "length": length,
            "raw_hex": body[offset + 2:end_offset].hex().upper(),
        })
        offset = end_offset

    business_types = {
        0x01: "UP",
        0x02: "DOWN",
        0x03: "Circular",
        0x05: "Stop at sub station",
        0x80: "Leave the station",
        0x81: "Enter the station",
        0x82: "Add gasoline",
        0x83: "Add gas",
        0x84: "Charging",
        0x85: "Light maintenance",
        0x86: "Heavy maintenance",
        0x87: "Insure level 1",
        0x88: "Insure level 2",
        0x89: "Insure level 3",
        0x8A: "Place",
        0x8B: "Stop",
        0x8C: "Cancel schedule",
    }
    business_label = business_types.get(body[5])
    flags = body[11]
    parsed: dict[str, Any] = {
        "line_number": _u32(body, 0),
        "apc_upload_type": body[4],
        "apc_upload_type_label": upload_types[body[4]],
        "business_type": body[5],
        "business_type_label": (
            f"{business_label}, using the document's business-type reference in section 27"
            if business_label is not None else None
        ),
        "station_number": _u32(body, 6),
        "station_serial_number": body[10],
        "flags_hex": f"{flags:02X}",
        "flags": {
            "manual_trigger": bool(flags & 0x01),
            "reissued": bool(flags & 0x02),
            "located": bool(flags & 0x04),
            "station_type": ("ordinary", "start", "end", "reserved")[(flags >> 3) & 3],
            "reserved_bits": flags >> 5,
        },
        "latitude_raw": latitude,
        "longitude_raw": longitude,
        "latitude_magnitude_degrees": latitude / 1_000_000,
        "longitude_magnitude_degrees": longitude / 1_000_000,
        "altitude_metres": int.from_bytes(body[20:22], "big", signed=True),
        "speed_raw": _u16(body, 22),
        "speed_kmh": _u16(body, 22) / 10,
        "direction_degrees": _u16(body, 24),
        "mileage_raw": _u16(body, 26),
        "mileage_km": _u16(body, 26) / 10,
        "start_time_bcd_hex": body[28:34].hex().upper(),
        "end_time_bcd_hex": body[34:40].hex().upper(),
        "start_time_text": start,
        "end_time_text": end,
        "timezone": None,
        "door_location": body[40],
        "current_passengers": _u16(body, 41),
        "passengers_get_on": _u16(body, 43),
        "passengers_get_off": _u16(body, 45),
        "count_semantics": "unspecified_by_vendor_document",
    }
    if extensions:
        parsed["extensions"] = extensions
    return parsed


def parse_location(body: bytes, header: Header | None = None) -> dict[str, Any]:
    if len(body) < 28:
        raise ProtocolError("message_body", f"location body has {len(body)} bytes; need at least 28", header)
    status = _u32(body, 4)
    latitude = _u32(body, 8) / 1_000_000
    longitude = _u32(body, 12) / 1_000_000
    if status & 0x04:
        latitude = -latitude
    if status & 0x08:
        longitude = -longitude
    raw_time, timestamp = _decode_bcd_time(body[22:28], header)

    extensions: list[dict[str, Any]] = []
    offset = 28
    while offset < len(body):
        if offset + 2 > len(body):
            raise ProtocolError("location_extension", "extension header is truncated", header)
        extension_id = body[offset]
        extension_length = body[offset + 1]
        end = offset + 2 + extension_length
        if end > len(body):
            raise ProtocolError(
                "location_extension",
                f"extension 0x{extension_id:02X} declares {extension_length} bytes; only {len(body) - offset - 2} remain",
                header,
            )
        value = body[offset + 2 : end]
        item: dict[str, Any] = {
            "id": extension_id,
            "length": extension_length,
            "raw_hex": value.hex().upper(),
            "known_length": CHEMITO_LOCATION_EXTENSION_LENGTHS.get(extension_id),
        }
        if extension_id == 0x01 and extension_length == 4:
            item.update(name="mileage", mileage_km=_u32(value, 0) / 10)
        elif extension_id == 0x03 and extension_length == 2:
            item.update(name="recorder_speed", speed_kph=_u16(value, 0) / 10)
        elif extension_id == 0x25 and extension_length == 4:
            item.update(name="extended_vehicle_signals", bits=_u32(value, 0))
        elif extension_id == 0x30 and extension_length == 1:
            item.update(name="wireless_signal_strength", value=value[0])
        elif extension_id == 0x31 and extension_length == 1:
            item.update(name="satellite_count", value=value[0])
        elif extension_id == 0x42 and extension_length == 2:
            item.update(
                name="chemito_extension_42",
                value=_u16(value, 0),
                inferred_supply_voltage_v=_u16(value, 0) / 10,
                inference_unverified=True,
            )
        extensions.append(item)
        offset = end

    return {
        "alarm": _u32(body, 0),
        "status": status,
        "acc_on": bool(status & 0x01),
        "positioned": bool(status & 0x02),
        "latitude": latitude,
        "longitude": longitude,
        "altitude_m": _u16(body, 16),
        "speed_kph": _u16(body, 18) / 10,
        "direction_degrees": _u16(body, 20),
        "gps_time_bcd": raw_time,
        "gps_time": timestamp,
        "extensions": extensions,
    }


def parse_chemito_properties(body: bytes, header: Header | None = None) -> dict[str, Any]:
    if not body:
        raise ProtocolError("message_body", "Chemito 0x0107 body is empty", header)
    count = body[0]
    offset = 1
    properties: list[dict[str, Any]] = []
    while offset < len(body):
        if offset + 2 > len(body):
            raise ProtocolError("message_body", "Chemito property header is truncated", header)
        tag, length = body[offset], body[offset + 1]
        end = offset + 2 + length
        if end > len(body):
            raise ProtocolError("message_body", f"Chemito property 0x{tag:02X} is truncated", header)
        value = body[offset + 2 : end]
        item: dict[str, Any] = {"tag": tag, "length": length, "raw_hex": value.hex().upper()}
        text = value.rstrip(b"\x00").decode("latin-1")
        if tag == 0x03:
            item.update(name="sim_iccid", value=text)
        elif tag == 0x0A:
            item.update(name="registration_plate", value=text)
        properties.append(item)
        offset = end
    if len(properties) != count:
        raise ProtocolError("message_body", f"Chemito 0x0107 declares {count} properties; decoded {len(properties)}", header)
    return {"property_count": count, "properties": properties}


def parse_chemito_time_window(body: bytes, header: Header | None = None) -> dict[str, Any]:
    if len(body) != 24:
        raise ProtocolError("message_body", f"Chemito 0x0FF0 body has {len(body)} bytes; observed layout is 24", header)
    _, start = _decode_bcd_time(body[:6], header)
    _, end = _decode_bcd_time(body[6:12], header)
    return {
        "window_start": start,
        "window_end": end,
        "counters": [_u32(body, offset) for offset in (12, 16, 20)],
        "meaning_unverified": True,
    }


def location_event_identity(terminal_id: str, body: bytes, parsed: dict[str, Any]) -> tuple[str, str, str]:
    """Return (event key, fix key, content digest) without socket/arrival/serial."""
    body_digest = hashlib.sha256(body).hexdigest()
    fix_key = hashlib.sha256(
        f"{terminal_id}|{parsed['gps_time_bcd']}".encode("ascii")
    ).hexdigest()
    event_key = hashlib.sha256(
        f"{terminal_id}|0200|{parsed['gps_time_bcd']}|{body_digest}".encode("ascii")
    ).hexdigest()
    return event_key, fix_key, body_digest
