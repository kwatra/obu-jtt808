# Server functionality inventory

This server receives JT/T 808 vehicle telemetry, authenticates devices, retains
arrival evidence in SQLite, and provides read-only location, CAN and locally
imported passenger-count dashboards. It is an operational/vendor-channel
service, not a replacement for an AIS 140/state/regulatory destination.

**Scope:** implementation inspected at source commit
[`9628f3b3128dc2f24db7453c28bd9b2b74d654ac`](https://github.com/kwatra/obu-jtt808/tree/9628f3b3128dc2f24db7453c28bd9b2b74d654ac),
8 December 2026. Features below are observed in that source, not a claim that
every feature is enabled or deployed. Source links are pinned to this revision.
No live server, physical OBU or cloud resource was inspected for this inventory.
For the last recorded deployment, use [the current handoff](handoff.md#current-state);
in particular, its active-only playback and DBC filename-notice deployment
qualifications must not be mistaken for missing source functionality.

**Later addition:** [section 12](#12-authority-pull-api-added-after-the-inventory-revision)
covers the Authority pull API, inspected separately at commit
[`90d69f0`](https://github.com/kwatra/obu-jtt808/tree/90d69f0c86645de1e6b11ba053be0f04c5f8fe71).
Sections 1-11 still describe the earlier revision.

## 1. Connections, transport and device access

| Function | Supported behavior |
|---|---|
| Plain TCP ingestion | Independently enabled listener; default `0.0.0.0:6807`. |
| TLS ingestion | Separate optional TLS-wrapped TCP listener; default port 6808, disabled by default. Both listeners use the same application parser, authorization and storage path. |
| TLS versions and certificates | Configurable minimum TLS 1.2 or TLS 1.3, server certificate/key loading, handshake timeout and disabled TLS compression. |
| Mutual TLS (mTLS) | Client certificates can be not requested, optional or required; optional/required modes use a configured CA. Device-registry/application authentication remains separate. |
| Device allow-list | Enabled 12-digit legacy or 20-digit versioned terminal IDs, individual authentication codes and optional per-device source CIDRs. An empty CIDR list imposes no device-specific source restriction. |
| Secret sources | Exactly one environment variable or secret file per device; inline codes require an explicit test-only configuration opt-in. |
| Connection authentication | Registration returns the configured code; authentication compares the supplied bytes in constant time. Normal traffic requires authentication on that connection by default. Registration is not automatic fleet enrollment. |
| Identity consistency | A connection that changes its terminal ID is rejected and closed. Reconnecting requires a new authenticated session when authentication is required. |
| Resource limits | Configurable concurrent-connection ceiling, idle-read timeout, frame-buffer limit, junk-byte limit and per-connection frame-rate limit. |

Evidence: [config.py:28-235](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/config.py#L28-L235),
[service.py:63-179](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/service.py#L63-L179),
[service.py:247-351](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/service.py#L247-L351)
and [service.py:405-619](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/service.py#L405-L619).

TLS is a wrapper around the JT/T 808 byte stream, not JT/T 808 application
encryption. A server TLS listener does not establish that a physical OBU
(onboard telematics unit) supports it; firmware-specific evidence is required.
See [transport and network boundaries](server.md#supported-protocol-scope).

## 2. Wire protocol and message handling

### Framing and headers

The stream decoder handles fragmented/coalesced TCP data, `0x7E` delimiters,
`0x7D 01`/`0x7D 02` escaping, repeated delimiters, and resynchronization after
an oversized candidate. Parsing validates XOR checksum, BCD identity and
declared body length. Both the observed 12-byte legacy JT/T 808-2011/2013-compatible
header and the 17-byte JT/T 808-2019 versioned header are parsed; replies preserve
the request's versioned/legacy header form. This is the implemented message set,
not blanket conformance to either edition.

Evidence: [stream.py:21-104](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/stream.py#L21-L104)
and [protocol.py:110-331](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/protocol.py#L110-L331).

### Complete supported uplink list

| Message | What the server does | Normal successful response |
|---|---|---|
| `0x0100` Registration | Parses province/city, manufacturer, model, hardware ID, plate colour and plate; applies device/source policy and retains the registration. | `0x8100`, including the configured authentication code. |
| `0x0102` Authentication | Checks device/source policy and code; retains code length/match result in parsed JSON rather than the parsed secret, and updates connection-local authentication. Raw bytes remain protected evidence. | `0x8001`, result `0x00`. |
| `0x0002` Heartbeat | Requires an empty body; retains accepted heartbeat evidence. | `0x8001`, result `0x00`. |
| `0x0001` Terminal common response | Parses response serial, response message ID and result; retains the terminal's response. | None, avoiding a response loop for this supported normal path. |
| `0x0200` Location report | Parses fixed position/motion/status fields and extension TLVs; retains arrivals and deduplicates logical locations. | `0x8001`, result `0x00`, including accepted duplicates. |
| `0x0107` Observed Chemito properties | Parses a counted TLV list; identifies SIM ICCID and registration-plate tags; preserves other property bytes. This is the observed vendor layout, not a claim of generic standard terminal-attribute decoding. | `0x8001`, result `0x00`. |
| `0x0B12` Chemito status | Retains Latin-1 text and hex. The dashboard separately allow-lists an `ES` integer from JSON, with meaning unverified. It is not APC ingestion. | `0x8001`, result `0x00`. |
| `0x0FF0` Chemito time window | Parses the observed 24-byte layout: two BCD times and three 32-bit counters; meanings remain unverified. | `0x8001`, result `0x00`. |
| `0x0705` CAN upload | Parses bounded batches of classic eight-data-byte CAN records and preserves their metadata. | `0x8001`, result `0x00`. |
| `0x0B19` Chemito binary APC | Decodes the bounded vendor body and retains every authorized arrival in raw/parsed storage, without local-JSON import or aggregation. | `0x8001`, result `0x00` after commit; normal device/source/session authentication remains required. |

Evidence: [service.py:38-48](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/service.py#L38-L48),
[service.py:474-619](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/service.py#L474-L619),
[protocol.py:334-445](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/protocol.py#L334-L445)
and [dashboard.py:1124-1254](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/dashboard.py#L1124-L1254).

The server generates registration replies and platform common acknowledgements;
it has no general operator command/downlink workflow. A corrupt checksum gets
no acknowledgement. A trustworthy header with an invalid body length or a
malformed supported body gets message-error result `0x02`. Unsupported message
IDs, non-zero application-encryption selectors and subpackaged bodies are
retained and rejected with result `0x03`; subpackage fields are parsed, but no
reassembly is implemented. Device/session-policy failures are explicitly rejected.
Success responses follow storage commit, not merely successful parsing.

Evidence: [service.py:366-619](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/service.py#L366-L619)
and [storage.py:190-301](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/storage.py#L190-L301).

## 3. Location and vendor telemetry

| Data group | Available fields and interpretation |
|---|---|
| Fixed location body | Alarm/status words, signed latitude/longitude, altitude, speed, direction and six-byte BCD calendar time. Status supplies ACC/ignition, positioned and hemisphere bits. |
| Decoded extensions | Mileage `0x01`, recorder speed `0x03`, extended vehicle-signal bits `0x25`, wireless signal `0x30`, satellites `0x31`. |
| Unverified voltage | `0x42` is retained as an integer and exposed as an explicitly unverified supply-voltage inference of value divided by ten. |
| Full extension retention | IDs, lengths and exact hex values are retained for all TLVs, including unknown values. The observed 17 IDs are `01`, `03`, `14`, `15`, `16`, `17`, `18`, `1A`, `24`, `25`, `28`, `30`, `31`, `41`, `42`, `43`, `50`. Structurally truncated TLVs are rejected. |
| Dashboard quality | GPS age, receive-minus-GPS delay, stale/zero-coordinate/out-of-order/skew/future/unpositioned flags, active alarm/status bit positions and an extension ID/name/length inventory. |
| Clock interpretation | The parser labels the BCD calendar value with `Z`; the wire bytes contain no timezone. Optional per-wire-terminal fixed UTC offsets affect dashboard interpretation only, leaving stored evidence, deduplication and acknowledgements unchanged. |
| Route context | Trails can consume an explicitly decoded route field. The current location parser does not supply one; no route number or place name is guessed from coordinates or unknown bytes. |

Evidence: [protocol.py:49-66](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/protocol.py#L49-L66),
[protocol.py:447-562](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/protocol.py#L447-L562),
[dashboard.py:1256-1328](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/dashboard.py#L1256-L1328)
and [dashboard.py:1617-1632](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/dashboard.py#L1617-L1632).
See [the body-clock explanation](server.md#timestamp-interpretation-and-the-55-hour-warning)
before configuring an offset.

## 4. Durable evidence, duplicates and bus identity

SQLite uses WAL, full synchronous commits, foreign keys, busy timeouts and an
idempotent startup schema migration. The primary tables retain raw arrival
bytes/metadata/outcomes (`raw_frames`), parsed records (`messages`), and accepted
logical location events (`locations`). Shutdown checkpoints the WAL.

Location identity is terminal identity plus body timestamp plus a digest of
the complete body, never socket, arrival time or serial. Identical retransmissions
retain another raw arrival and successful acknowledgement without another logical
location. Different bodies at the same terminal/timestamp remain separate and
are marked as timestamp conflicts. CAN upload occurrences are not deduplicated
using this location policy.

Only all-zero 12/20-digit IDs use the provisional key
`wire-terminal-id@canonical-source-IP`; ordinary IDs remain stable across IP
changes. IPv4-mapped IPv6 normalizes to IPv4 for that key. Zero-ID deduplication
is source-scoped, and read-only dashboard views reconstruct per-source history
from accepted raw arrivals, including old cross-source duplicates, without
rewriting retained rows. APIs identify this basis as unverified physical
identity and reject an unqualified all-zero selection.

Evidence: [storage.py:19-141](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/storage.py#L19-L141),
[storage.py:190-319](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/storage.py#L190-L319),
[protocol.py:565-574](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/protocol.py#L565-L574),
[dashboard.py:342-399](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/dashboard.py#L342-L399)
and [dashboard.py:1536-1579](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/dashboard.py#L1536-L1579).

**Retention boundaries:** complete bounded frames, including invalid, rejected
and duplicate frames, are evidence; oversized/truncated candidates retain bounded
prefixes. This is not a packet capture: upstream-firewall drops, unframed junk,
and frames refused at connection-capacity/rate limits are not guaranteed raw
rows. A carrier IP can change or be shared, so the zero-ID key is not a verified
vehicle registry.
Evidence: [stream.py:46-104](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/stream.py#L46-L104)
and [service.py:247-364](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/service.py#L247-L364).

## 5. Locations dashboard

The optional dashboard is disabled by default and binds only to an explicit
loopback IP, normally port 9110. It uses separate read-only/query-only SQLite
connections. Its main page is `/` (also `/index.html`).

| Function | Supported behavior |
|---|---|
| Fleet/contact overview | All observed identities, including rejected-only identities; latest retained contact and latest accepted location per bus, independently of the history page/window. |
| Selection and sorting | Per-card checkboxes, select/deselect all, selected-first grouping, five bidirectional sorts, retained focus/scroll and reduced-motion-aware card animation. Bus numbers are deterministic inventory labels, not registered vehicle identities. |
| Live map | Latest accepted usable fix per selected bus, never an older-fix substitute for a newer invalid report. Contact can be recent even if rejected; green contact means receive age 0-60 seconds, not authenticated/GPS health. |
| Report history | Receive-time presets, all-retained cursor pages, custom millisecond IST inputs and dual handles, frozen last-contact landmarks and per-report inspection. Presets cover 15 minutes, 1/6/24 hours and 7/30 days. |
| Activity presets | Last active `>1bus`, `>2bus`, `>3bus` mean at least that many selected buses in each consecutive ten-minute movement bucket. Default is three buses. No match remains empty, with no silent older/default fallback. |
| Activity timelines | Distinct selected buses with accepted positioned nonzero fixes and reported speed above zero; receive-time and corrected-GPS-time strips, exact accessible counts, partial/truncated coverage disclosure. Gray/blue/green/purple/orange mean 0/1/2/3/4+. |
| Historical playback | Separate bounded history per bus, shared GPS clock, play/pause, seeking, trim/reset, 10x/60x/300x speeds and optional gap skipping. Windowed replay also clips GPS time to the report bounds; all-retained replay is an explicit override. |
| Honest replay geometry | Observed/interpolated/held/reference-only/unplaced states; interpolation stays within segments. Trails split at route changes or configured GPS gaps, use speed colours and infer speed only when absent, explicitly labelled. |
| Map fitting | Whole-range fitting uses selected period/trim observations, not outside-range/latest-only references. No anchors preserves the viewport. Playback's default active-only camera follows buses with loaded moving reports in the trailing ten GPS minutes, capped at five camera updates/second. |
| Updates and errors | Automatic contact polling every 30 seconds; manual refresh and separate history update. Polls do not replace frozen history/replay. Single-flight requests, 15-second fetch deadline and explicit stale-data errors. |
| Inspection and diagnostics | Frozen report/device/diagnostic dialogs; registration fields, vendor `ES`/window with unverified meanings, process connections, persisted activity, window totals, rejection reasons and message-type breakdown. |
| Map/privacy/accessibility | Vendored Leaflet, optional attributed basemap, external tiles off by default, keyboard/touch controls, disclosures and optional history-warning markers. No geocoding or browser-location tracking. |

Evidence: [dashboard.py:61-340](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/dashboard.py#L61-L340),
[dashboard.py:770-1032](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/dashboard.py#L770-L1032),
[dashboard.py:1639-1755](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/dashboard.py#L1639-L1755),
[dashboard.js:1-205](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/dashboard_assets/dashboard.js#L1-L205),
[dashboard.js:683-951](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/dashboard_assets/dashboard.js#L683-L951),
[dashboard.js:1079-1380](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/dashboard_assets/dashboard.js#L1079-L1380)
and [index.html:35-111](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/dashboard_assets/index.html#L35-L111).
Detailed interactions: [operator guide](../README.md#dashboard-operator-guide).

Activity is evidence of moving reports, not continuous/simultaneous motion or
proof of parking when absent. Bounded replay is not a complete trip. The
active-only camera uses loaded history; activity aggregation scans retained
logical reports independently of that replay sample.

## 6. CAN upload inspection and signal decoding

CAN (Controller Area Network) is the vehicle's internal data bus. Here the server
receives OBU-uploaded records; it does not connect to or transmit on physical CAN.
`0x0705` accepts 1-84 records, each a four-byte identifier/flags word plus eight
data bytes, following a seven-byte batch prefix. Count/length mismatches are
rejected. Channel, standard/extended declaration, raw/calculated declaration and
identifier are preserved, including an explicit warning when an extended-size
identifier was declared standard. The five device-clock bytes remain opaque.
Evidence: [protocol.py:368-419](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/protocol.py#L368-L419).

The `/can` page provides fleet checkboxes/sorts, location-matched report/activity
windows, accepted/rejected/all outcome filters, upload counts, raw-page cursor
navigation, individual-upload selection and a per-upload hex CAN-ID filter.
Structurally trustworthy historical rejected uploads can be decoded read-only;
their original acceptance decision is never rewritten. Authentication frames,
encrypted/subpackaged uploads and invalid envelopes do not become CAN readings.

Parsed cards support latest recorded history, latest per bus in the raw page,
or one selected upload. Historical scanning is independent of the raw page.
Plots combine buses on one chart per metric with stable bus colours and separate
channel/source/destination/signal paths. Pointer/slider/source inspection exposes
receipt time, value/status, arrival/record and original outcome. Zero/constants
remain visible; unavailable/error samples and receipt gaps over five minutes
break paths. The page polls every ten seconds when eligible and explicitly
labels stale/failed or partial results.

Evidence: [dashboard.py:401-623](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/dashboard.py#L401-L623),
[can.js:34-129](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/dashboard_assets/can.js#L34-L129)
and [can.js:383-839](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/dashboard_assets/can.js#L383-L839).

### Complete implemented numerical dictionary

The browser defaults to **Vidya Bus / WangHu V1.0**, using reviewed static
definitions derived from `Vidya_Bus_DBC.dbc`. A DBC is a CAN signal dictionary:
it assigns byte/bit positions, scaling, units and ranges. The runtime does not
dynamically load the archived DBC or implement all its fields.

| Exact Vidya CAN ID | Supported measurements/limits |
|---|---|
| `18FF41F0` | Motor speed, motor torque, motor-controller bus current. |
| `18FF51F0` | Motor temperature, controller temperature/voltage, drive and regenerative torque limits. |
| `1884EFF3` | Battery state of charge (SOC), state of health (SOH), pack current (charging negative), pack inside voltage. |
| `1886EFF3` | Battery maximum/minimum/average temperature. |
| `1887EFF3` | Cell maximum/minimum/average voltage. |
| `18EF4AEF` | Brake pedal, accelerator pedal, vehicle speed. |
| `18FEF217` | Odometer and trip distance, not generic fuel data in this dictionary. |
| `1889EFF3` | Four charge-connector DC+/DC- temperatures. |
| `18C1EFF3` | Three indexed cell-voltage slots per record. |
| `18C2EFF3` | Six indexed battery-temperature-sensor slots per record. |

That is 27 scalar measurements/limits and nine indexed slots across ten exact
identifiers. Indexed series retain component identity across records. Invalid
indices, out-of-range values and defined unavailable values are explicit null
statuses rather than substituted numbers. No generic fallback is applied to an
unmatched Vidya identifier.

The separately selectable **legacy J1939** dictionary supports:

| Message group (PGN) | Signal (SPN) |
|---|---|
| `F004` | 190: engine speed/RPM. |
| `FEF2` | 183: fuel rate; 184: instantaneous fuel economy. |
| `FEF1` | 84: wheel-based vehicle speed. |
| `FEEE` | 110: engine coolant temperature. |

J1939 is a heavy-vehicle CAN convention; PGN identifies a message group and
SPN a signal definition. Identifier-derived J1939 metadata includes priority,
source, destination where applicable and PGN. Exceptional/reserved encodings
remain null. API requests omitting `decoder` retain J1939 behavior, unlike the
Vidya browser default; numerical readings require `signals=1`.

All numerical readings retain provenance and `vehicle_mapping_verified=false`.
Dictionary matching is not proof of installed-bus applicability, sensor accuracy,
calibration or actual physical reporting.
Evidence: [can_signals.py:26-232](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/can_signals.py#L26-L232),
[dashboard.py:407-423](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/dashboard.py#L407-L423)
and [can.html:72-92](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/dashboard_assets/can.html#L72-L92).
See [CAN evidence](can-data.md), [parsed readings](parsed-can-signals.md)
and [Vidya mapping details](vidya-can-dictionary.md).

## 7. APC passenger-count snapshots and binary uploads

APC means automatic passenger counting, normally door-sensor boarding/alighting
counts. The JSON snapshot support is an explicit local importer plus `/apc`,
not a live MQTT listener. Separately, authenticated Chemito binary `0x0B19`
uploads are accepted into existing raw/parsed-message storage, without becoming
JSON-import snapshots or passenger totals. See the
[binary acceptance contract](apc-data.md#authenticated-binary-apc-acceptance).

The importer accepts a UTF-8 payload object, tender-style envelope object or
one-envelope array for topic `its/vehicle/psgcount`. It validates required vendor,
15-digit IMEI, vehicle, UTC date/time, GPS fix/directions/coordinates, four
front/back IN/OUT counters, route, stop, source and destination fields.
Whitespace and bounded integer strings are handled; duplicate normalized keys,
malformed dates/directions, nonfinite values and invalid counts are rejected.

Explicit import creates `apc_imports` in an existing local/test server database.
Every import attempt, including repeated/rejected inputs, is archived within the
input bound. Ordinary server startup does not create that table. The dashboard
shows cumulative operator-declared snapshots with independent IMEI/outcome/time
filters and import-ID pagination; no JT/T 808 device mapping is assumed.
Displayed times use IST. CSV exports only the displayed snapshot page, including
cumulative provenance and spreadsheet-formula escaping.

Counters are never summed into passenger totals or occupancy. Reset epochs,
trip baselines, sensor accuracy and device mappings remain unverified. No MQTT
broker/subscription, HTTP import endpoint, automatic replication or aggregated
authority report exists.

Evidence: [apc.py:16-289](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/apc.py#L16-L289)
and [apc.js:1-100](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/dashboard_assets/apc.js#L1-L100).
Format, local command and regulatory-evidence limits: [APC guide](apc-data.md).

## 8. HTTP interfaces and privacy boundaries

| Listener / route | Purpose and main controls |
|---|---|
| Management `/healthz` | Process liveness response. |
| Management `/readyz` | Service-ready state, listener names and database open/closed state; not a fresh database-integrity or vehicle-delivery check. |
| Management `/metrics` | Prometheus text counters/gauges. Default management bind is `127.0.0.1:9108`. |
| Dashboard `/`, `/can`, `/apc` | Read-only location, CAN and local APC pages; `.html` aliases and allow-listed static assets are also served. |
| `/api/dashboard` | Terminal selection; `scope=window\|all\|empty`; timezone-qualified receive `from`/`to`; `limit`/`before_id`; optional `fleet=all`, `playback=window\|all`, `activity=1`, `active_min=1\|2\|3`, `selection=none`. |
| `/api/logs` | Sanitized retained ingestion envelopes; terminal filters, `status=all\|accepted\|rejected`, page limit/cursor. The browser intentionally does not apply its report-time window here and avoids an all-terminal request for an empty selection. |
| `/api/can` | Terminal/selection/outcome/window/hour filters, raw and separate historical cursors, optional `signals=1`, `history=1`, `series=1`, `fleet=all`, activity resolution, `decoder=j1939\|vidya-v1`. |
| `/api/apc` | Independent IMEI, `outcome=all\|valid\|rejected`, limit/cursor and inclusive reported-time bounds. Explicit `available=false` when no import table exists. |
| Authority API `/authority/v1/...` | Separate loopback listener, disabled by default; added after this section's revision. See [section 12](#12-authority-pull-api-added-after-the-inventory-revision). |

Dashboard HTTP supports GET/HEAD, rejects POST, returns explicit query errors
and database-unavailable responses, validates loopback Host headers, suppresses
HTTP access logs, and sends `no-store`, restrictive CSP, anti-framing, MIME and
permissions headers. No mutating management routes or CORS opt-in are present.
Dashboard reads do not share the ingest database handle.

Location/log APIs omit raw frames/bodies, arbitrary parsed payloads, secrets,
digests and detailed errors. **CAN is an intentional exception for its bounded
record hex/device-clock fields; APC exposes only allow-listed snapshot data.**
Zero-ID source IP is explicitly visible inside its provisional bus key; ordinary
terminal peer addresses and peer ports stay withheld. Raw authentication bytes
remain in protected SQLite, so read-only UI access is not permission to export
the database.

Evidence: [observability.py:111-152](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/observability.py#L111-L152),
[service.py:236-241](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/service.py#L236-L241),
[dashboard.py:626-723](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/dashboard.py#L626-L723),
[dashboard.py:1347-1513](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/dashboard.py#L1347-L1513)
and [dashboard.py:1758-1792](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/dashboard.py#L1758-L1792).

## 9. Operations, observability and deployment support

| Function | Implemented support |
|---|---|
| Configuration/CLI | Environment-based configuration and validation; `python -m jtt808_server` with `--check-config`, `--migrate-only` or `--print-effective-config`. The Python entry point does not load `.env`; Compose supplies it. |
| Lifecycle | Listener startup, optional health/dashboard startup, readiness state, SIGINT/SIGTERM handling, configurable shutdown grace, pending-connection cancellation and database close/checkpoint. |
| Reload | SIGHUP where supported reloads registry and TLS material for subsequent policy checks/new handshakes. No live reload of arbitrary environment settings. Existing session authentication is not reset; removing trusted CAs requires restart rather than relying on context augmentation. |
| Structured logs | JSON stdout records for lifecycle, connections, accepted/rejected messages and startup failures; envelope metadata/reason codes rather than raw authentication bodies. These service logs can contain peer and terminal identities and need operational access controls. |
| Metrics | Connections opened/rejected/closed by listener/reason, active connections, valid-envelope frame counts by message/edition, rejected frames, authentication outcomes, persisted raw frames, responses, location duplicates/conflicts, reloads, readiness, configured devices and graceful connection completions. Process metrics are not durable lifetime totals. |
| Host/container execution | Python 3.11+ standard-library runtime; unprivileged Docker image. Compose adds read-only root filesystem, SQLite volume, mounted registry/certificates, dropped capabilities, no-new-privileges, restart policy and readiness health check. |
| Deployment tooling, separate from runtime | Simulator-first Lightsail provisioning plus guarded existing-pilot overlay/inspection/backup/rollback tools. Caddy supplies optional HTTPS/Basic Auth; it is not built into the Python dashboard. Source-IP discovery/temporary enrollment is an explicitly invoked operational workflow, not automatic server admission. |

Evidence: [cli.py:21-99](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/cli.py#L21-L99),
[service.py:181-234](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/service.py#L181-L234),
[service.py:621-667](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/service.py#L621-L667),
[observability.py:14-83](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/observability.py#L14-L83),
[Dockerfile:1-17](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/Dockerfile#L1-L17)
and [compose.yaml:1-68](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/compose.yaml#L1-L68).
Operational procedures: [server configuration](server.md#configuration),
[Lightsail setup](aws-lightsail-deployment.md),
[existing-pilot maintenance](dashboard-deployment.md) and
[source-IP workflow](source-ip-automation.md).
None of these capabilities authorizes cloud/device changes.

## 10. Bounds and defaults that affect functionality

These are configured/default bounds, not measured capacity or a fleet-size SLA.

| Area | Source behavior |
|---|---|
| Device connections | Default 5,000 concurrent connections, 180-second idle read, 600 frames/minute/connection, 15-second shutdown grace and 10-second TLS handshake timeout. |
| Wire buffering | Default candidate buffer 4,096 bytes and junk ceiling 8,192 bytes; application body-length field allows at most 1,023 bytes without subpackaging. |
| Location API | Default API receive window 24 hours; explicit bounded windows at most 31 days. Default page `min(200, max_locations)`; configured ceiling defaults to 500 and validates within 1-5,000. Browser's three-bus preset is independent of the omitted-bound API default. |
| Identity selections | Up to 100 explicit terminal keys; playback/activity at most 50 selected buses. CAN inventory exposes at most the first 100 observed identities with a truncation flag. |
| Replay/activity | Newest `min(200, max_locations)` reports per bus; at most 20,000 nonzero activity bins per series, with coverage disclosure. Latest-run resolution uses the complete scan before the output cap and clamps runs to their last 31 days. |
| CAN queries/UI | Raw API pages 1-50 uploads, default 20. History pages are 100 uploads for Vidya or 500 for J1939. Browser auto-scans up to ten history pages, then offers explicit continuation; plots cap retained samples at 50,000. CAN SQLite execution deadline is two seconds. |
| Logs | API pages 1-500 events, default 100. |
| APC | Input 65,536 bytes; counter maximum `2^53 - 1`; API pages 1-500, default 100; two-second SQLite execution deadline. |
| Quality thresholds | Defaults: stale/skew/route-gap 300 seconds each. Configurable GPS offsets are integer minutes from -840 through 840 per wire terminal. |
| Authority API | Added later; see [section 12](#12-authority-pull-api-added-after-the-inventory-revision) for its limits. |

Evidence: [config.py:152-333](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/config.py#L152-L333),
[dashboard.py:37-111](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/dashboard.py#L37-L111),
[dashboard.py:260-340](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/dashboard.py#L260-L340),
[dashboard.py:401-506](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/dashboard.py#L401-L506),
[can.js:406-449](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/dashboard_assets/can.js#L406-L449)
and [apc.py:16-23](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/jtt808_server/apc.py#L16-L23).

## 11. Explicit exclusions and evidence limits

- No full JT/T 808 message catalogue, application-layer decryption, subpackage
  reassembly, CAN FD/variable-length records, arbitrary dynamic DBC loading or
  physical CAN control is implemented in the paths above.
- No remote OBU configuration, firmware update, regulatory-destination control,
  route inference, geocoding or authority-ready APC aggregation is provided.
- No automatic data-retention purge, S3 archive, off-host disaster recovery,
  built-in dashboard user/role/MFA system or contractual availability guarantee
  is established by this source. Backup/deployment tools and an external proxy
  are separate operational facilities; see the linked runbooks.
- Readiness, accepted telemetry and rendered charts do not prove lossless
  physical ingestion, calibrated signals or regulatory continuity. Raw storage
  can contain sensitive identity, location and authentication evidence.

The repository includes focused parser, storage, socket/TLS/mTLS, dashboard,
CAN/Vidya, source-identity and APC tests. Representative checks are
[test_server.py:140-330](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/tests/test_server.py#L140-L330),
[test_vidya_signals.py:35-185](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/tests/test_vidya_signals.py#L35-L185)
and [test_apc.py:40-222](https://github.com/kwatra/obu-jtt808/blob/9628f3b3128dc2f24db7453c28bd9b2b74d654ac/tests/test_apc.py#L40-L222).
These are coverage references, not claims that tests were rerun for this
documentation inventory. The [APC validation record](apc-data.md#local-validation-outcome)
also records a reproduced baseline two-second CAN-query timeout in a scaled
fixture; an enforced limit is not evidence that every dataset meets it.

The companion [simulator](simulator.md) supplies synthetic/capture-body replay,
reconnect/duplicate exercises and plain/TLS/mTLS clients; the
[local preview](../README.md#local-dashboard-design-preview) supplies synthetic
UI data. Neither is a production ingestion source or fresh physical-bus evidence.

## 12. Authority pull API (added after the inventory revision)

**Scope:** source at commit
[`90d69f0`](https://github.com/kwatra/obu-jtt808/tree/90d69f0c86645de1e6b11ba053be0f04c5f8fe71),
9 December 2026. The Authority reported that it will pull data over HTTPS
instead of receiving MQTT; see the
[tender reference](pm-ebus-obu-apc-reference.md#54-later-authority-decision-https-pull-instead-of-mqtt).
The API is **disabled by default and not deployed**. No production listener,
proxy route or Authority client was inspected.

| Function | Supported behavior |
|---|---|
| Listener | Separate HTTP listener, default `127.0.0.1:9112`. Configuration rejects a non-loopback host or a port that clashes with the dashboard. HTTPS is expected from the existing reverse proxy; the proxy route is documented, not deployed. |
| Methods and paths | GET/HEAD only, under `/authority/v1`. Other methods return 405. The root returns the caller's permitted datasets and limits. |
| Datasets | `vehicles`, `device-status`, `locations`, `can`, `apc`. `route-events` is reserved and returns 501 because no data source exists. |
| Authentication | Bearer token per client. Only the token's SHA-256 digest is stored in the clients file; clients may not share a token. Failed attempts are limited to 20 per minute per source IP. |
| Source restriction | Every client must list at least one source CIDR. Behind the proxy, the last `X-Forwarded-For` entry is used only when the direct peer is loopback. |
| Access control | Per-client dataset list and terminal list (or `*` for all). |
| Rate limit | Default 60 requests per minute per client, configurable 1-6,000; 429 responses include `Retry-After`. |
| Serving window | Default 90 days, configurable 1-3,650. Older rows are not served but are **never deleted** by this API. |
| Paging | Cursor paging with `after`/`limit`; responses carry `next_after` and `has_more`. Default page 500, maximum 1,000 (CAN 200). |
| Vehicle identity | Terminal ID, plus optional registration number and CAN decoder from a vehicles mapping file. |
| CAN | Raw frames always. Decoded readings only where the vehicles file names a decoder, labelled as not instrument-validated. |
| APC | Chemito `0x0B19` uploads published as received. `count_semantics` is `as_received_unverified`; device timezone and coordinate hemisphere are `null`. |
| Repeats | CAN and APC uploads with an identical body from the same terminal within 24 hours carry `repeat_of_record_id`. They are flagged, never dropped. |
| Device status | Last-heard time per terminal and an online flag (default threshold 300 seconds). Not the tender's equipment-health fields. |
| Responses and logs | `Cache-Control: no-store`; 503 with `Retry-After` when SQLite is unavailable. Each request is logged with client, route, status, record count and source IP, and counted in `authority_api_requests_total`. |
| Lifecycle | Started after the dashboard, stopped before it; SIGHUP reloads the clients and vehicles files. |

Evidence: [authority_api.py:45-54](https://github.com/kwatra/obu-jtt808/blob/90d69f0c86645de1e6b11ba053be0f04c5f8fe71/jtt808_server/authority_api.py#L45-L54),
[authority_api.py:111-166](https://github.com/kwatra/obu-jtt808/blob/90d69f0c86645de1e6b11ba053be0f04c5f8fe71/jtt808_server/authority_api.py#L111-L166),
[authority_api.py:208-245](https://github.com/kwatra/obu-jtt808/blob/90d69f0c86645de1e6b11ba053be0f04c5f8fe71/jtt808_server/authority_api.py#L208-L245),
[authority_api.py:419-539](https://github.com/kwatra/obu-jtt808/blob/90d69f0c86645de1e6b11ba053be0f04c5f8fe71/jtt808_server/authority_api.py#L419-L539),
[authority_api.py:576-670](https://github.com/kwatra/obu-jtt808/blob/90d69f0c86645de1e6b11ba053be0f04c5f8fe71/jtt808_server/authority_api.py#L576-L670),
[config.py:232-242](https://github.com/kwatra/obu-jtt808/blob/90d69f0c86645de1e6b11ba053be0f04c5f8fe71/jtt808_server/config.py#L232-L242),
[config.py:282-303](https://github.com/kwatra/obu-jtt808/blob/90d69f0c86645de1e6b11ba053be0f04c5f8fe71/jtt808_server/config.py#L282-L303)
and [service.py:170-239](https://github.com/kwatra/obu-jtt808/blob/90d69f0c86645de1e6b11ba053be0f04c5f8fe71/jtt808_server/service.py#L170-L239).
Tests: [test_authority_api.py:79-188](https://github.com/kwatra/obu-jtt808/blob/90d69f0c86645de1e6b11ba053be0f04c5f8fe71/tests/test_authority_api.py#L79-L188)
(10 tests, run locally when the API was added; not rerun for this inventory).
Full specification and open questions: [Authority pull API](authority-api.md).

**Limits:** the API does not aggregate passenger counts, infer route
start/end, supply equipment-health fields, or confirm that the Authority
stored what it pulled. It does not replace or feed any AIS 140/state
regulatory destination.
