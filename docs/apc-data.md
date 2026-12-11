# PM-eBus APC requirements and local snapshot support

APC means automatic passenger counting: door sensors count people boarding and
alighting. It is distinct from an OBU's location report and from ticket sales.
This implementation parses the tender's proposed JSON and shows **cumulative
counter snapshots**. It is not a live MQTT integration or a complete authority
reporting system.

## Government source and evidence

The primary source is CESL's **Amendment 5, 17 January 2024**, tender
CESL/06/2023-24/PM-eBusSewa/23241106, e-tender 1919, hosted on the
[official MoHUA PM-eBus portal](https://pm-ebus-sewa.mohua.gov.in/wp-content/uploads/2025/10/AmendNo_5_tenderNo1919.pdf).
The cover confirms the amendment/date. Source checking downloaded this public
PDF and used `pypdf.PdfReader(...).pages[index].extract_text()`, with zero-based
indices 308-310, 313 and 328-330. This identifies the specific tender, not a
universal mandatory APC wire protocol for every Indian vehicle.

| Requirement / observed document evidence | Printed page / PDF page |
|---|---|
| Camera APC at each door; 2/2/1 for 12 m/9 m/7 m buses; integration with ITS/ITMS | 253 / 257 |
| Bidirectional counting, door-contact control, no double counting, minimum 95% accuracy | 305 / 309, note XIV |
| Single-vehicle day/week/month/year reports, date range, default daily; table/chart/both and tabular CSV export | 305 / 309, note XV |
| At least 30-day count retention, no count loss on power interruption, synchronized RTC timestamps, daily/weekly/monthly vehicle/route/fleet CSV reports and control-video access | 306 / 310, Annexure 1 A |
| Counting-system health monitoring and real-time replication of the onboard count database | 307 / 311, Annexure 1 B |
| Proposed MQTT transport and JSON message format | 310 / 314, Annexure 2 introduction |
| Passenger topic `its/vehicle/psgcount`, PUBLISH QoS 1, publish acknowledgement | 325-327 / 329-331, section 3.3.3 |
| Broader raw operational-data backup of at least 90 days | 134 / 138, clause 20.8.2 |

The phrase "maximum 90day resolution allowed" in note XV is ambiguous; it is
not interpreted as a verified report-window or retention limit here.
Schedule S specifies vehicle-health/operational infractions, not an additional
APC wire schema. Its fleet data-availability requirement is not implemented as
an APC-specific SLA or automated contractual deduction.

## Proposed incoming fields

The passenger payload has these exact keys:

| Keys | Interpretation |
|---|---|
| `Vendor ID`, `15 Digit IMEI number`, `Vehicle number` | Vendor/device/vehicle identity; IMEI is not a JT/T 808 terminal ID |
| `GPS Fix` | 1 valid fix; 0 invalid fix |
| `Date value`, `Time in UTC format` | `DDMMYY`, `HHmmss`; UTC according to the tender |
| `Latitude value`, `Latitude Direction` | Decimal-degree magnitude with N/S |
| `Longitude value`, `Longitude Direction` | Decimal-degree magnitude with E/W |
| `Front Door People IN`, `Front Door People OUT` | Front-door boarding/alighting counters |
| `Back Door People IN`, `Back Door People OUT` | Back-door boarding/alighting counters |
| `Route No`, `Stop Name`, `Source Name`, `Destination Name` | Reported service context; no inferred route |

The tender illustrates a one-element array containing `Fixed Header`,
`Variable Header` and `Payload`. Actual MQTT control headers are binary framing
outside the application JSON. **Unverified:** whether deployed equipment sends
this envelope, payload-only JSON, JT/T 808 extensions, or another vendor format.
The existing server preserves Chemito `0x0B12` text
([protocol.py](../jtt808_server/protocol.py#L361-L362)); this change does not
reinterpret it as APC or authorize a device/broker configuration change.

Known source defects: the passenger example uses longitude direction **N**
although the field defines **E/W**; it has surrounding topic/vehicle whitespace,
mixed numeric/string representations and inconsistent illustrative header
lengths. The illustrated six-digit message sequence is not the MQTT packet
identifier range. The parser trims key/text whitespace, rejects duplicate keys
after trimming, accepts bounded integer strings, and rejects the longitude
typo rather than silently treating it as east. It does not validate illustrative
length/sequence metadata as MQTT framing.

**Operator-supplied semantics:** counters are cumulative. The source section
does not define reset epochs, interval semantics, occupancy, trip identity or
APC publishing cadence. Repeated cumulative snapshots are never summed.
Counter decreases could be resets, reordered reports or faults; no cause is
invented. Occupancy needs an independently verified baseline and reset policy.
No passenger-total aggregation is implemented until those rules are established.

## Explicit local import and dashboard

Use an existing **local/test** server database, initialized through the normal
server setup in [the simulator guide](simulator.md#fastest-local-bring-up-powershell).
Do not run this against the live pilot database without separate approval.
The importer creates only `apc_imports` and its index; ordinary server startup
does not create or migrate APC storage.

```powershell
python -m jtt808_server.apc --database data\simulator-smoke.sqlite3 --input C:\approved-local\apc-packet.json
```

One UTF-8 file is one payload object, envelope object, or one-envelope array.
Multi-packet batches, missing required fields, invalid dates/directions/counts,
non-finite numbers and duplicate JSON keys are rejected explicitly. Years are
interpreted as 2000-2099. Counts are nonnegative integers no larger than
2^53-1 to preserve browser integer precision. Coordinates must be unsigned
magnitudes with the specified hemisphere; no precision is silently rounded.
Invalid GPS fix can accompany valid counts but never establishes positioning.

Every invocation archives the exact input bytes, including rejected and repeated
packets. Input is bounded to 64 KiB; oversized files retain only that prefix
with `raw_truncated=true` and `input_too_large`. There is no deduplication or
conversion into location rows. Successful imports exit 0; persisted validation
failures exit 1; file/database failures exit 2. Import summaries omit raw data.
The database contains sensitive identity/location evidence and needs the same
access, backup and retention controls as existing server data. Automated
retention, sensor accuracy and power-loss durability are not certified here.

Enable the existing local dashboard and browse `/apc`. The page shows each
reported counter, identity, time, route context, GPS evidence and import outcome.
IMEI filtering is independent of the Locations/CAN terminal selection.
Times display IST; IST inputs are converted to UTC. Pagination follows import
ID, not counter value or device time. CSV exports **only the displayed page of
snapshots**, with explicit cumulative provenance and spreadsheet-formula
escaping, not authority-ready aggregated passenger reports.

`GET /api/apc` accepts `imei`, `outcome=all|valid|rejected`, `limit` (1-500),
`before_id`, and timezone-qualified reported-time `from`/`to`. Time bounds are
inclusive; rejected packets without a valid timestamp/IMEI are excluded by those
filters. It returns `available=false` explicitly if APC has never been imported.
Read-only queries have a two-second execution deadline. Raw JSON, unknown
fields and credentials never enter this API. The dashboard still rejects POST
and non-loopback Host headers; no import HTTP endpoint is added.

Implementation: [parser/importer](../jtt808_server/apc.py),
[read-only dashboard](../jtt808_server/dashboard.py),
[APC page](../jtt808_server/dashboard_assets/apc.html).
Focused verification:

```powershell
python -m unittest tests.test_apc -v
node tools\check_doc_links.js
```

Tests use fabricated data, including the longitude defect, exact rejected/raw
retention, cumulative duplicates without summation, bounded queries, HTTP
guards and a real Chromium page over a temporary database when installed.
No live capture, physical firmware, MQTT broker, AWS deployment or regulatory
destination is verified or changed.

### Local validation outcome

`python -m unittest tests.test_can_deployment tests.test_apc -v` passed
17 tests, including the real Chromium APC page and unchanged CAN deployment
guards. `node tools\check_doc_links.js` checked 271 local links across 18
Markdown files with no errors; JavaScript syntax and `git diff --check` passed.

The final `python -m unittest discover -s tests -v` ran 435 tests in
182.780 seconds: 433 passed, one expected optional-capture skip, and one error.
`test_28_buses_and_54000_arrivals_fit_unchanged_two_second_can_deadline`
expected the scaled CAN query to finish within its existing two-second
deadline; SQLite returned `OperationalError: interrupted` during activity
aggregation. The focused scale suite reproduced this, and running those same
tests with the unmodified `HEAD` dashboard from source commit
`00fed4f54cdd432018d653c549050ebf28626af8` also reproduced it.
This establishes a baseline failure in this environment, not its underlying
performance cause. No deadline or assertion was relaxed; the full suite is
not claimed green.

Initial new-test failures identified an importer connection-handle leak
(SQLite transaction context alone does not close the connection) and a
12-hour/24-hour display mismatch; both were corrected. The first integrated
run also rejected an added Locations navigation line under the historical CAN
overlay guard. That addition was removed; Locations remains unchanged.
APC is linked from CAN and available directly at `/apc`. Deployment tooling
and historical test assertions remain unchanged.

## Chemito binary APC sample and decoder contract test

The operator-supplied `sample summary of Chemito Backend protocol (1).docx`,
section 26, pages 26-27, specifies APC upload message **`0x0B19`**. Its basic
body occupies 47 bytes, followed by an optional additional-information list.
This is a vendor binary format, distinct from the tender JSON above. The
document supplies a layout but no complete APC hex frame; the
[sample frame](../tests/data/chemito-apc-0b19-synthetic.hex) is synthetic, not
a physical-device capture. It is the same frame created for the operator's
sample request, with no trailing extensions.

The [expected decoded output](../tests/data/chemito-apc-0b19-synthetic.expected.json)
records route 885, station 3, door 1, 25 reported onboard, 8 boarding and
3 alighting. Door 1 is not assumed to be the front door. Current passengers
is a vehicle-wide reported value, not boarding minus alighting. This vendor
excerpt does not establish cumulative/interval count semantics, resets,
timezones or southern/western hemisphere encoding. The fixture therefore
retains positive coordinate magnitudes, timezone-less calendar text and
explicitly unspecified count semantics. Year 26 is interpreted as 2026 for
this synthetic sample; business type 1 uses section 27's UP reference.

Run the [fixture-based contract tests](../tests/test_chemito_apc_protocol.py):

```powershell
python -m unittest tests.test_chemito_apc_protocol -v
```

Both tests read the hex file and call the checked-in `parse_frame`. The body
test then calls the checked-in `parse_message_body` and compares its complete
output with the independent expected JSON. It contains no test-only APC
decoder, runtime-generated packet, skip or expected-failure marker.
The body contract initially failed because `parse_message_body` had no
`0x0B19` dispatch and returned only `raw_hex`. It now dispatches to
`parse_chemito_apc`, matching the original expected output without changing
the sample assertions. Generic frame/checksum parsing alone still does not
establish application-body support.

The decoder requires a 47-1023-byte body, validates documented upload types,
coordinate magnitudes, direction, door range and both BCD calendar values,
and handles signed altitude and the documented scaling. Calendar years use
2000-2099, with no timezone conversion or inferred timestamp ordering.
Reserved flag bits and station-type value 3 remain explicit. Unspecified
business types retain the numeric value with a null label; known labels cite
the section 27 reference. Additional-information TLVs, when present, appear
under `extensions` as ordered `id`, `length`, `raw_hex` objects, preserving
unknown IDs, duplicates and zero-length values. That optional key is omitted
when no extensions are present, preserving the original sample contract.
Truncated fields/TLVs, oversized bodies, encryption and subpackaging raise
`ProtocolError`; no unsupported data is silently treated as a decoded report.
The containing `Message` retains the raw frame and complete body.

The original publication was **decoder-only** for legacy and versioned headers:
valid APC was retained as decoded rejected evidence and received unsupported,
not success. The acceptance extension below supersedes that source behavior;
the original decoder validation records remain historical evidence, not an
AWS deployment claim. Tender JSON import/dashboard behavior is unchanged.

Additional [decoder edge-case tests](../tests/test_chemito_apc_decoder.py):

```powershell
python -m unittest tests.test_protocol tests.test_chemito_apc_protocol tests.test_chemito_apc_decoder -v
```

Decoder validation: `python -m unittest tests.test_protocol tests.test_can_protocol
tests.test_chemito_apc_protocol tests.test_chemito_apc_decoder -v` passed all
24 tests, including the unchanged sample contract. `node tools\check_doc_links.js`
and `git diff --check` passed. `python -m unittest discover -s tests -v` ran
445 tests in 138.501 seconds: 443 passed, one optional-capture skip and the
same previously documented scaled-CAN two-second deadline error,
`sqlite3.OperationalError: interrupted` in `_activity_counts`. The full suite
is not green; no existing test or deadline was changed. This is local
validation, not firmware or AWS verification.

The initial publication attempt was rejected because `main` had advanced
with non-overlapping documentation/deployment changes. After rebasing the
unpublished decoder commit onto `dddb145`, a fresh
`python -m unittest discover -s tests -v` ran 454 tests in 123.328 seconds:
453 passed and the optional-capture test skipped. The CAN-scale test passed
on this integrated rerun; this does not establish that its earlier deadline
issue is fixed. The integrated documentation link check also passed
(291 local links across 19 Markdown files). The decoder's original sample
test and fixtures remain unchanged.

## Authenticated binary APC acceptance

The service now admits valid Chemito `0x0B19` through its existing normal-message
path. An enabled registered terminal and successful
connection-local authentication are still required by the production configuration.
No new enrollment, secret, public HTTP import endpoint or MQTT broker is introduced.
See [service.py](../jtt808_server/service.py#L38-L49) and the existing
[authorization/persistence path](../jtt808_server/service.py#L567-L637).

Successful uploads receive `0x8001` result `0x00` only after raw and parsed-message
storage commits. Every retransmission remains a separate arrival, even with an
identical body and serial. Binary APC creates neither a `locations` row nor an
`apc_imports` row, and is not shown as a tender-JSON snapshot on `/apc`.
Its accepted/rejected envelope remains visible in sanitized ingestion events.
No occupancy reconstruction, counter summation, reset policy, timezone assumption
or physical-device mapping is added.

Malformed bodies receive result `0x02`; encrypted and subpackaged bodies remain
unsupported (`0x03`). Corrupt checksums receive no acknowledgement. A failed
storage transaction cannot produce a success response. Existing rejected history
is not rewritten as accepted.

Focused source verification:

```powershell
python -m unittest tests.test_chemito_apc_protocol tests.test_chemito_apc_decoder tests.test_chemito_apc_acceptance tests.test_apc_deployment -v
```

The acceptance regressions use real plain/TLS loopback sockets, both header
editions, the unchanged independent expected JSON, duplicate arrivals, registry/
session denial, authenticated roaming-source acceptance, checksum failures and failed persistence. Deployment
additionally runs an isolated plain-socket check from the actual installed
release as the unprivileged service user, with a disposable database and synthetic
registry. That verifies deployed capability without injecting fabricated records
into production. It is not proof of a physical APC successfully uploading.
Use [the current handoff](handoff.md#current-state) for actual deployment status.

## Private ApcLog2 spreadsheet regression

The optional `ApcLog2CaptureTests` in
[`test_chemito_apc_protocol.py`](../tests/test_chemito_apc_protocol.py) covers
all eight raw packets supplied in `ApcLog2.xlsx`, `Sheet1`, rows 2-9.
The original packets and their independent expected values remain local in
ignored `captures/apc-log2.hex` and `captures/apc-log2.expected.json`; neither
the workbook nor its terminal identity/location data belongs in Git.

The hex file has exactly eight lines, one unchanged frame per spreadsheet
packet in worksheet order. The JSON has `common_header`, `common_body` and
eight `packets` entries, each with a `serial` and a `body` object containing
per-packet expected fields. Each expected body is the union of `common_body`
and that entry's `body`; expected values are not generated by the decoder.

```powershell
python -m unittest tests.test_chemito_apc_protocol.ApcLog2CaptureTests -v
```

For private fixtures held elsewhere, set `JTT808_APC_LOG2_CAPTURE_DIR` to their
directory. With no configured directory and neither local fixture, the test
explicitly skips; a configured missing dataset, incomplete pair, wrong packet
count or decoding mismatch fails rather than silently dropping packets.
Fresh clones therefore need the private fixture pair separately.

Each packet passes through the production frame/checksum/unescaping and APC
body parsers. Full dictionary comparisons include the BCD terminal ID (the
spreadsheet's phone-number field), coordinate magnitudes, timezone-less
door-open/close calendar values, door location, boarding/alighting counts,
flags and ordered raw extensions. The extension meanings, physical sensor
accuracy, hemisphere and timezone remain unverified. No parser, live service,
deployment or physical OBU change is required for this regression.
