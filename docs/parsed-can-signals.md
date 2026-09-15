# Parsed CAN readings

## Historical dashboard update

The 15 September debug update makes **Latest recorded readings** the default
panel. It searches retained uploads independently of the 20-row raw inspector,
including original rejections. It never rewrites those records. The selected
terminal, outcome and receipt-window filters still apply. **Search all recorded
data** removes the time restriction explicitly.

`history=1` requires `signals=1` and adds a compact `history` response to
`/api/can`: latest reading/provenance per terminal/channel/source/destination/
PGN/SPN, scanned-upload and decode-error counts, `has_more` and exclusive
`next_before_id`. Each request scans at most 500 uploads. `history_before_id`
continues that scan; the raw-page `before_id` does not change its scope.
The page automatically scans up to ten historical pages (5,000 uploads),
freezing the time bounds while scanning; **Scan older records** continues when
there is more. The UI states the scanned count and whether history remains.
There is no silent claim to have searched all history when the bound is hit.
Newer null/error values remain authoritative; an older numeric value cannot
replace them. Original dates, stale warnings and rejection labels remain visible.

This update supersedes the earlier page-only default described below. The
earlier stopped-rollout notice records the first numeric-source attempt, not
the outcome of the later debug rollout; use the handoff for its current state.

**Deployed:** source `b9cb777bd516acca28b8f41e36c6de5668f9fd58` finalized on
15 September at 18:13:15 IST. Retained numeric output was verified for all four
CAN-reporting terminals, including historically rejected uploads. The earlier
`fd0e559` attempt stopped before activation; it was superseded by this
operator-authorized debug rollout. See the
[current handoff](handoff.md#active-can-release) for exact evidence.

The `/can` page requests `GET /api/can?signals=1` and shows numerical readings
before its collapsible raw inspector. This is **read-only interpretation**:
the wire parser, stored batches, acceptance decisions, raw bytes and ACK path
are unchanged. The [active handoff](handoff.md#active-can-release), not this
capability document, establishes which source is deployed.

A J1939 **PGN** identifies a message group; an **SPN** identifies a parameter
inside that group. Matching a PGN permits an explicitly conditional standard
interpretation, not proof of the installed vehicle's signal dictionary.
Every reading reports `vehicle_mapping_verified: false`. In particular,
engine-speed encoding does not identify which physical engine or electric
motor supplied it.

## Enabled definitions

All offsets below are **zero-based within the eight CAN data bytes**. Fields
are unsigned and multi-byte fields are little-endian. Multiply the raw integer
by the scale, then add the offset.

| PGN / SPN | Reading | Byte offset / length | Scale / offset | Unit | Maximum raw |
|---|---|---|---|---|---|
| `F004` / 190 | Engine speed | 3 / 2 | 0.125 / 0 | rpm | `FAFF` |
| `FEF2` / 183 | Engine fuel rate | 0 / 2 | 0.05 / 0 | L/h | `FAFF` |
| `FEF2` / 184 | Instantaneous fuel economy | 2 / 2 | 1/512 / 0 | km/L | `FAFF` |
| `FEF1` / 84 | Wheel-based vehicle speed | 1 / 2 | 1/256 / 0 | km/h | `FAFF` |
| `FEEE` / 110 | Engine coolant temperature | 0 / 1 | 1 / -40 | degrees C | `FA` |

The implementation is [can_signals.py](../jtt808_server/can_signals.py).
Only the raw records already recognized as J1939 candidates by the existing
parser enter this registry. Calculated/interval-average records, standard
11-bit identifiers, other data-page values and unknown PGNs are not decoded.
Original frame-format conflicts and the opaque five-byte clock remain in the
raw inspector.

Zero is a valid measurement. Exceptional values are **null, never zero or an
extreme sensor value**. The numeric field's most-significant byte `FE` is
classified `error`, `FF` is `not_available`; other values above the table's
normal ceiling are `reserved` (displayed as outside the supported range).
These distinctions have implementation corroboration, not an independently
recovered exhaustive normative SAE exceptional-range table. Suppression of
the entire exceptional region is the conservative policy.

For example, little-endian `FF 00` is raw 255 and may be numeric; `00 FF`
is suppressed. Do not test the first payload byte as if it were the numeric
field's most-significant byte.

The ceilings imply 8031.875 rpm, 3212.75 L/h, 125.498046875 km/L,
250.99609375 km/h and 210 degrees C, respectively. These are **encoding
bounds, not operational safety thresholds**. The precise economy ceiling
and wheel-speed ceiling are conservative decoder choices as qualified below.

## Evidence and unresolved vendor mappings

The primary publication is **FMS-Standard description, version 03,
14 September 2012**, ACEA HDEI/BCEI working group, obtained through a
[commit-pinned mirror](https://github.com/erwinchang/erwinchang.github.io/blob/e38d8291f2efa4f72510f7d7955c4b88e1831069/2017/12/05/j1939-pctool/fms_document_ver03_vers_14_09_2012.pdf).
It was not authenticated against a publisher download. The
[official download page](https://www.fms-standard.com/Truck/down_load/download_ok.htm)
reported the interface documents under review/unavailable during the research.
The PDF's SHA-256 was
`103b0d17dc67e5ae4e889644980dcf227e11224e1412d5b1434c0d6650127e96`.

| Publication location | Observation |
|---|---|
| PDF/printed p. 9, section 1.1.3; p. 50 overview | EEC1/SPN190 position, scale and 0-8031.875 rpm range |
| p. 20, section 1.1.12 | SPNs183/184 positions/scales; fuel-rate range and a rounded 125.5 km/L economy ceiling |
| p. 27, section 1.2.1 | CCVS/SPN84 position and scale; the chosen numeric ceiling is not a vehicle maximum quoted from this page |
| p. 17, section 1.1.9; p. 50 overview | ET1/SPN110 position/scale and -40 to 210 degrees C range; **engine coolant**, not battery or ambient temperature |
| p. 12, section 1.1.6 | `FDD1` is FMS interface identification/capabilities, **not SOC** |

Reproduction: download that pinned PDF into memory and read the cited pages
with `pypdf.PdfReader(BytesIO(content))`; the 51-page document's printed and
PDF page numbers agree. No publication, vendor DBC or live capture is
redistributed by this change.

Little-endian interpretation is corroborated by the
[CSS Electronics J1939 tutorial](https://www.csselectronics.com/pages/j1939-explained-simple-intro-tutorial)
and [the pinned FMS reader, lines 42-66](https://github.com/JonnoFTW/rpi-can-logger/blob/4c16a880717740848cd89fcd0af9d3832dc32276/rpi_can_logger/logger/fms_pids.py#L42-L66).
The primary document's "Most Significant BIT First" phrase is not a contrary
multi-byte endianness rule. Numeric maxima and error/unavailable marker bases
are corroborated by
[libj1939, lines 24-40](https://github.com/paoloteti/libj1939/blob/04b5ef61cbc9cb601b2e0a549a4c8f51fe725e47/include/j1939.h#L24-L40).

**Not enabled:** battery SOC, battery temperature, cell voltages and
proprietary `FF41`/other unmapped fields. The public dictionary names
[SPN5464, Hybrid Battery Pack Remaining Charge](https://www.isobus.net/isobus/pGNAndSPN/13371?type=SPN)
under [PGN64695 / FCB7, HSS2](https://www.isobus.net/isobus/pGNAndSPN/13371?type=PGN),
but does not supply an executable position/scaling/validity definition.
Chemito procurement and a source address do not identify the installed vehicle
DBC or establish Chinese OEM provenance. A matching vehicle/firmware
specification is required; plausible arithmetic on proprietary bytes is not
signal evidence.

## API and operator behavior

`signals` accepts `0` or `1`; omission preserves the original API exactly.
With `signals=1`, each upload additionally contains `readings`, including
SPN, PGN, name, numeric/null value, unit, status, precision, source reference,
record index, CAN identifier/channel/source/destination and the unverified
vehicle-mapping flag. All existing terminal, time, outcome and page bounds
apply. Invalid/encrypted/subpackaged envelopes produce no readings and keep
their existing explicit decode error. Historical rejection outcomes never
change merely because their data can now be interpreted.

The default values view keeps the last wire occurrence in the newest loaded
upload for each **terminal + channel + source + destination + PGN + SPN**.
This is a bounded page view, not a query for every signal ever received.
Changing pages drops values outside that page. A new unavailable/error value
replaces an older numeric value; it is never hidden by a last-good-value cache.
Selecting an upload switches to that upload's readings and pauses polling.

Each card shows its server receipt time and arrival/record provenance.
Individual CAN sample times remain unknown. Readings older than five minutes,
or retained after a failed refresh, are visibly stale. Receipt times more than
one minute in the future trigger a clock warning. Paused views continue to
age; they do not remain falsely fresh. Rejected arrivals are labelled on
their cards. The CAN-ID filter applies to the raw inspector only.

Tests use fabricated bytes, not the operator's sample or a vehicle capture:
[decoder cases](../tests/test_can_signals.py),
[API/browser fixture](../tests/test_can_signal_dashboard.py) and
[real browser assertions](../tests/can_signals_browser.js). They cover exact
values, endian/sentinel boundaries, zero, source separation, read-only history,
invalid responses, staleness, selection/paging and mobile layout.
