# Parsed CAN readings

## Vidya dictionary update

The CAN page now defaults to the operator-supplied **Vidya Bus / WangHu V1.0**
dictionary. See [the mapping, validity and coverage contract](vidya-can-dictionary.md).
It decodes SOC and electric-motor measurements using exact identifiers and
corrects `18FEF217` to mileage rather than fuel. Legacy generic J1939 remains
selectable; the descriptions and dated audits below document that earlier
interpretation, not a vehicle-specific validation. DBC metrics use stable
signal identities rather than fabricated SPNs. Historical rows are not rewritten.

## Recorded time-series plots

The CAN page includes **Signals over time**, alongside the existing latest
reading cards and raw inspector. Checked buses, receipt-window and original-outcome
filters apply to the plots; the separate signal selector selects the plotted
SPN. Use **Search all recorded data** for older recordings and **Scan older
records** when the status reports partial history. Changing the cards'
raw-page/selected-upload scope does not silently change the history plots.

Each metric (SPN and unit) has **one shared plot for the checked buses**, with
common time/value axes and stable bus colors. A legend identifies every bus
and CAN channel/source/destination/PGN; these remain independent paths rather
than being averaged or connected across sources. The inspection-source selector
lets an operator inspect overlapping or identical traces separately.
The horizontal axis is **server receipt time in IST**, not an inferred device
clock or individual CAN sample time. Multiple records may share a timestamp.
The sample slider and pointer inspection expose the exact receipt, scalar,
original outcome, arrival ID and record index. Constant values, zero and
repeated arrivals remain present. Null/error/reserved indications break lines,
as do receipt gaps over five minutes and original acceptance-state changes.
Dashed paths mark retained rejections. No interpolation bridges missing
intervals, and numeric ranges are not clipped to make questionable data look
plausible. A plot with only unavailable readings explicitly says so.

These plots do **not** introduce additional decoders or validate existing
vehicle mappings. In particular, the audit below found constant RPM/fuel
economy and implausible fuel-rate interpretations. SOC and other unmapped
fields still cannot be plotted as verified measurements.

`GET /api/can?scope=all&signals=1&history=1&series=1` adds `history.series`
without changing the existing summary contract. Each group contains
`terminal_id`, a `reading` descriptor and `points`. Each point is:

```text
[raw_frame_id, record_index, received_at, value_or_null, status, accepted]
```

The scalar/status in the group descriptor describes its first wire occurrence;
use each point's own scalar/status when plotting. Points retain arrival and
record identity; consumers sort by parsed receipt time, then arrival ID and
record index. There is no CAN sampling-time reconstruction or database rewrite.
The existing exclusive `history_before_id` cursor pages 500 uploads at a time
(at most 84,000 scalar points with the current two-fields-per-record maximum).
Omitting `series`, or using `series=0`, retains the prior API shape. `series=1`
requires `history=1` and `signals=1`.

The browser automatically scans up to ten pages, preserves every loaded
occurrence without downsampling, and caps retained plot points at **50,000**.
The cap is shared across series and reported explicitly; a narrower
terminal/time filter is required if it is reached. It is not a uniform or
representative sample of all history. Repeated cursor requests do not duplicate
points. Failed same-selection refreshes retain the previous plot with a visible
stale warning. Changing the bus/time/outcome selection clears old values
immediately; a failed request cannot show another bus's data as the new selection.
Charts use local SVG and make no external requests.

Implementation: [`dashboard.py`](../jtt808_server/dashboard.py),
[`can.js`](../jtt808_server/dashboard_assets/can.js).
Synthetic API/browser regressions:
[`test_can_plots.py`](../tests/test_can_plots.py) and
[`can_plots_browser.js`](../tests/can_plots_browser.js).

### Location-matched fleet selection and report windows

The CAN workspace uses the location dashboard's observed-bus checkbox list,
selected-first sorting, **Select all** / **Deselect all**, stable bus numbering
and sort options. The list remains the full observed inventory while checked
IDs filter plots, scalar cards, raw uploads and counts. A bus with no CAN
history remains visible for reselection and explicitly reports zero uploads.
Selection is local to the current page, as on the location dashboard; it is
not a shared browser setting across tabs.

The report-window options and default match Locations exactly:
**Last active >1bus**, **>2bus**, **>3bus** (default), 15 minutes, one hour,
six hours, 24 hours, seven days, 30 days, all retained, and custom IST range.
The operator's 16 September request said `>3h` while also asking for the exact
location default; clarification was unavailable, so this change uses the
existing **three-bus** preset, not an invented three-hour preset.

Active periods reuse `DashboardQueries._activity_counts` and `_active_period`
from Locations: the latest consecutive run of ten-minute receive buckets with
at least N selected terminals reporting usable positioned **location** data
and OBU speed greater than zero. The CAN signal interpretations are not used
as evidence of vehicle movement. A no-match period is explicitly empty, even
when other older CAN data exists. Changing selected buses recomputes the
period. Custom dates are interpreted in IST regardless of browser timezone,
are limited to 31 days, and offer start/end handles; editing or dragging does
not fetch until **Apply**. Arrow keys move one minute, Page keys one hour.

The additive API options mirror the relevant Locations contract:
`fleet=all` returns `observed_buses`, `activity=1` returns receive-activity
metadata, and `active_min=1|2|3` selects that period without explicit hours,
bounds or cursors. Subsequent raw/history pages use the returned frozen bounds.
Repeated `terminal_id` selects multiple buses; `selection=none` selects none
(never all). `scope=empty` preserves a no-match page. Fixed `hours` additionally
supports `6` and `720`. Omitting these new options keeps prior API defaults.
Fleet inventory remains capped at 100 with a warning; activity and explicit
bus selection retain the location dashboard's 50-bus limit.

Parity, geometry, selection-race and custom-time regressions:
[`test_can_fleet_ui.py`](../tests/test_can_fleet_ui.py) and
[`can_fleet_browser.js`](../tests/can_fleet_browser.js). Earlier browser
regressions explicitly select their original 24-hour fixtures; they no longer
assume that the page default selects historical CAN without movement evidence.

## Complete retained-data coverage audit, 15 September 2026

**The three displayed signal types are decoder coverage, not the complete set
of information received.** At 18:23:25 IST the complete retained `0x0705`
inventory contained **2,033 uploads and 79,625 CAN records**, across four
terminals, 59 distinct identifiers and 54 outer identifier-derived PGNs.
There were 168 accepted uploads and 1,865 historical rejections. Every
retained envelope/body passed the bounded parser; no upload was dropped from
this audit. All 79,625 records retained the standard/extended metadata conflict.

Only **3,951 records (4.962%)** matched the currently enabled numeric groups.
The other **75,674 records (95.038%)** were retained but not mapped to
measurements. No direct `FEEE` coolant, `FEF1` wheel-speed or `FCB7` hybrid
battery-status group occurred anywhere in this complete retained inventory.
This is absence of those specific encodings, **not proof that temperature,
speed or SOC is absent from all proprietary/transported payloads**.

| Outer PGN group | Records | Coverage / evidence boundary |
|---|---:|---|
| `F004` | 1,920 | Current SPN190 interpretation; all payloads identical, always 0.125 rpm |
| `FEF2` | 2,031 | Current SPNs183/184 interpretations; 794 distinct payloads |
| `F001` | 1,927 | Public J1939 name: EBC1; additional braking fields not decoded |
| `F021` | 2,025 | Public J1939 name: Engine Speed Sensor Information 1; no verified field mapping here |
| `F105` | 2,027 | Public J1939 name: Hydraulic Pressure Displacement; applicability unverified |
| `F20E` | 2,033 | Public J1939 name: Motor/Generator 6 Inverter Control; a control label, not measured SOC |
| `F601`, `F603`, `F609` | 1,730 / 1,956 / 1,729 | No verified meanings recovered |
| `FDD1` | 673 | FMS identification/capabilities candidate, not the standard SOC group |
| `EB00`, `EC00` | 75 / 150 | Transport data/control candidates; see embedded-message audit below |
| `EF00` and eight observed `FFxx` groups | 24,208 | J1939 proprietary A/B ranges; requires matching dictionary |
| Other 33 outer groups | 37,141 | Unmapped; identifier matches cannot distinguish competing protocols |

Name-only references, accessed 15 September 2026:
[F001](https://www.isobus.net/isobus/pGNAndSPN/2307?type=PGN),
[F021](https://www.isobus.net/isobus/pGNAndSPN/2552?type=PGN),
[F105](https://www.isobus.net/isobus/pGNAndSPN/3453?type=PGN),
[F20E](https://www.isobus.net/isobus/pGNAndSPN/5060?type=PGN).
These mutable dictionary entries are not executable SPN specifications or
proof that this device uses the named protocol.

The complete outer-PGN set, hexadecimal, was:

```text
00100 00200 00500 00900 00A00 01000 01200 01300 01A00 02600 02700
03F00 08100 08200 08300 08400 08500 08600 08700 08800 08900 09100
09200 09300 09400 09500 0BF00 0C300 0C400 0E100 0E200 0E300 0E400
0EB00 0EC00 0EF00 0F001 0F004 0F021 0F105 0F20E 0F601 0F603 0F609
0FDD1 0FEF2 0FF12 0FF31 0FF41 0FF51 0FF52 0FF81 0FFE0 0FFE1
```

### Existing displayed values are not validated measurements

All 1,920 EEC1-candidate records across the four buses had the same eight-byte
payload and the same 0.125 rpm interpretation. Fuel-economy interpretations
were constant per terminal at 0.01171875 or 0.013671875 km/L. Fuel-rate
interpretations ranged from 530.85-539.95, 720.8-733.75 or 2658.75-2670.45 L/h
on three terminals; all 153 fuel-rate fields on the fourth were outside the
supported raw range and therefore null.

**Inference:** these atypical values and constant RPM strongly justify
questioning the automatic J1939 interpretation. They do not establish an
alternative byte order, physical signal or vendor mapping. Neither reasonable
looking scaling nor a matching identifier would validate those meanings.
The audit deliberately does not relabel any bytes as SOC, voltage or temperature.

### Embedded charging-status candidate

A second complete read-only inspection at **18:35:53 IST**, at the same
raw-arrival fence, examined all 225 transport records:

- 75 TP.CM-like `10` controls advertise **application PGN `001100`, nine
  bytes in two data packets**.
- Reverse-direction controls comprise 19 `11` and 56 `13` controls for the
  same application PGN.
- The 75 TP.DT-like records contain eight sequence-1 and 67 sequence-2
  fragments. They occur in 75 uploads: **every upload has only one data
  fragment and two control records**, not both advertised data fragments.
- These records occur on two terminals (12 and 63 uploads), with endpoint
  pairs `F4 > 56` and `56 > F4`. No endpoint role was vendor-verified.

The TP.CM application-PGN extraction is bytes 6-8, one-based, little-endian.
The RTS/BAM interpretation reads length from bytes 2-3 and packet count from
byte 4; TP.DT byte 1 is its sequence number and bytes 2-8 are transported
content. Executable corroboration:
[TP.CM, lines 10-45](https://github.com/DanielMartensson/Open-SAE-J1939/blob/4360e08b247c72d455b12955aea47b7b314356cc/Src/SAE_J1939/SAE_J1939-21_Transport_Layer/Transport_Protocol_Connection_Management.c#L10-L45)
and [TP.DT, lines 15-49](https://github.com/DanielMartensson/Open-SAE-J1939/blob/4360e08b247c72d455b12955aea47b7b314356cc/Src/SAE_J1939/SAE_J1939-21_Transport_Layer/Transport_Protocol_Data_Transfer.c#L15-L49).
These references are not the server's current reassembly implementation:
the server does not reassemble these CAN transport exchanges.

**An overlooked protocol alternative:** public GB/T 27930-2015 charging
implementations map `1100` to BCS battery charging status, with related
`1000` charging demand, `1200` charger status and `1300` battery status.
Those related outer identifiers are present too. Source:
[decoder identity/description](https://github.com/LeChaEgg/CAN_27930_Decode/blob/3d3f1d3a317f69dd567848339e9cd01c9cb46102/README.md#L1-L3),
[BCS identifier match](https://github.com/LeChaEgg/CAN_27930_Decode/blob/3d3f1d3a317f69dd567848339e9cd01c9cb46102/GB27930_Decode_V230215.py#L134-L137),
and [charging field declarations](https://github.com/paradiso989/C-Code-for-GB-T27930-2015-Protocol/blob/dd38be166195cf8aaca10ba8bd99c1f7a716bb54/GB_Charge_Protocol/GB_ApplicationLayer/ApplicationLayer.h#L209-L265).
These are third-party implementations, not a verified normative publication
or the installed device's specification.

This establishes **advertised embedded PGN 1100**, beyond the 54 outer groups.
It does not establish a complete reconstructed BCS measurement or verified
SOC. Combining sequence fragments from different uploaded snapshots would
require proof that they belong to the same transfer; neither individual
CAN sample timestamps nor that transfer identity is established here.
Complete charging-message decoding and invalid/sentinel policy remain open.

### Reproduction and scope

Both audits ran the deployed parser/decoder at source
`b9cb777bd516acca28b8f41e36c6de5668f9fd58`, after checking the active release
and manifest hash. Open SQLite `mode=ro`, set `PRAGMA query_only=ON`, start
a read transaction, record `MAX(raw_frames.id)` (**28832**), and iterate
**all** rows with `message_id=1797 AND id<=28832` in ascending ID order.
Revalidate each raw envelope using `parse_frame`, reject encrypted/subpackaged
envelopes explicitly, and call `parse_can_upload`/`can_signals.readings`.
Compare iterated count to SQL `COUNT(*)`; do not substitute an API page or
recent-time sample. Count CAN IDs/PGNs, current decoder matches, numeric
statuses/ranges and payload distinctness on the VM. For transport, inspect
only the control/length/packet/application-PGN/sequence fields above.

Only metadata, aggregate counts and scalar ranges were exported; no CAN data
bytes, auth bodies or raw captures were published. Nothing in the application,
database, registry or device was changed. Both temporary SSH deltas were
restored, with full baseline readback and retired restoration watchdogs.

The same raw-frame inventory also contains **206 rejected `0x0B04` messages**,
whose meaning is unverified and which are not implemented in this server.
They were counted, not assumed to be CAN or silently included in the 79,625.
This audit is exhaustive for retained `0x0705` records at the fence; it is
not a claim to understand every vendor message, reconstruct missing CAN
fragments, or validate a vehicle-specific signal dictionary.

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
