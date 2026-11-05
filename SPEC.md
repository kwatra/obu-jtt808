# JT/T 808 pilot: reconstruction specification

## 1. Purpose, authority, and reading conventions

This document specifies the externally observable functionality, retained-data
contracts, operator workflows, safety constraints, and acceptance criteria needed
to reconstruct this repository without depending on its current implementation
structure. The product is a secondary bus-telematics pilot, not a vehicle
controller or a replacement for a regulatory tracking service.

**Specification baseline:** repository `kwatra/obu-jtt808`, source commit
[`cfc3a0ca60a0c6fd66da2b034a2409fa5284b283`](https://github.com/kwatra/obu-jtt808/tree/cfc3a0ca60a0c6fd66da2b034a2409fa5284b283).
This is a source baseline, **not a claim that all these bytes are deployed**.
References below identify the source of requirements, rather than requiring a
reimplementation to retain the same classes, algorithms, or file organization.

### 1.1 Meaning of requirements

- **MUST / MUST NOT:** required behavior or safety boundary of this reconstruction.
- **SHOULD:** a preferred operational practice where an explicitly reviewed
  alternative may provide the same result.
- **MAY:** an existing optional capability, not permission to operate it.
- **Observed implementation:** behavior established by the pinned source.
- **Interpretation / unverified:** a reading of vehicle data whose physical
  meaning or applicability is not independently established.
- **Historical evidence:** a dated recorded result, not a test rerun or live
  inspection performed while writing this specification.

Requirement identifiers such as `WIRE-01` and `ROT-04` identify related contracts;
the tables and paragraphs under each identifier are part of that requirement.
All byte offsets and bit positions are zero-based. Multibyte JT/T fields are
unsigned big-endian unless explicitly stated otherwise. CAN signal extraction
is little-endian as specified in section 12. Hexadecimal identifiers are written
with `0x` in prose. Times in machine interfaces are timezone-qualified;
operator-facing dashboard times are IST, UTC+05:30.

This is not a claim of complete conformance to any edition of the entire
JT/T 808 standard. Unsupported messages and ambiguous vendor data are explicitly
bounded below. Recreating the functionality does not require recreating an
accidental bug; a change to a documented compatibility behavior must nevertheless
be reviewed and tested rather than silently introduced.

### 1.2 Coverage map

| Contract | Subject |
| --- | --- |
| [Scope and safety](#2-product-scope-and-safety) | Actors, intended use, exclusions, regulatory continuity |
| [Wire protocol](#3-wire-protocol) | Frames, headers, responses, every supported uplink body |
| [Service](#4-ingestion-authentication-and-service-lifecycle) | Authentication, source admission, response precedence, limits, TLS |
| [Persistence](#5-durable-evidence-and-identity) | Schema, raw evidence, deduplication, source-scoped identities |
| [Configuration](#6-server-configuration-and-command-line) | Complete server environment and registry contracts |
| [Observability](#7-health-metrics-and-logs) | Management endpoints, metrics, structured logs |
| [HTTP](#8-dashboard-http-and-common-api-contracts) | Routing, validation, privacy, shared identity semantics |
| [Location API](#9-location-dashboard-api) | Counts, history, playback, quality, time interpretation |
| [Activity](#10-movement-activity-and-period-selection) | Distinct moving buses, ten-minute bins, active presets |
| [CAN API](#11-can-api-and-history) | Raw uploads, retained rejections, history, series |
| [CAN dictionaries](#12-complete-supported-can-dictionaries) | All generic and Vidya signal mappings |
| [User interfaces](#13-operator-interface) | Locations, map, replay, selection, CAN cards and plots |
| [Simulator](#14-simulator) | Complete configuration, sessions, synthetic/capture traffic |
| [IP rotation](#15-dynamic-source-ip-whitelisting) | Discovery, admission, pruning, guardian, recovery, test enrollment |
| [Deployment](#16-packaging-provisioning-and-existing-pilot-maintenance) | Containers, initial AWS setup, immutable overlays, backup, publication |
| [Pilot procedure](#17-physical-pilot-and-regulatory-continuity) | Approval, evidence, observation, rollback |
| [Developer support](#18-developer-tools-and-test-infrastructure) | Synthetic preview, link checker, browser and offline test tools |
| [Acceptance](#19-reconstruction-acceptance-contract) | Positive, negative, boundary, durability, UI, and recovery scenarios |
| [Limits](#20-known-limits-and-evidence-not-to-overstate) | Unverified meanings, historical state, external prerequisites |

## 2. Product scope and safety

### SCOPE-01: deliverables and actors

The product MUST provide:

1. A persistent TCP ingest service for the supported legacy Chemito and versioned
   JT/T 808 envelopes, including registration, authentication, locations, and CAN.
2. Independently configurable plaintext and TLS ingest listeners.
3. A device registry with per-device secrets, enablement, and source-network rules.
4. Durable original-arrival evidence and deduplicated logical location history.
5. Read-only location, fleet-contact, replay, event, and CAN dashboards.
6. A configurable OBU simulator with real socket and optional TLS/mTLS operation.
7. Local/container execution, initial Lightsail provisioning, and bounded
   existing-pilot maintenance tools.
8. A separately approved dynamic-source-IP discovery/whitelisting workflow.
9. Synthetic previews, repeatable automated tests, documentation checks, and
   release/evidence verification tools.

Actors are the OBU or simulator, the dashboard operator, the approved deployment
operator, the vendor/vehicle operator, and the maintainer. A dashboard operator
has no vehicle-control privilege merely by viewing the dashboard.

An **OBU** is the on-board communications unit. **CAN** is the vehicle's local
message bus; an OBU forwards batches of CAN records over JT/T 808. A **DBC** is a
dictionary assigning bit fields, scaling, and names to CAN payloads. In J1939,
**PGN** identifies a parameter group and **SPN** identifies a parameter within
it. **SOC** is reported battery state of charge; **SOH** is reported state of
health. Neither becomes a validated battery diagnosis merely because a number
can be decoded.

### SAFE-01: independent operational destination

The system MUST NOT modify, redirect, proxy, intercept, or replace an
AIS 140/state/regulatory destination. AIS 140 continuity is the continuing
delivery required by the applicable vehicle-tracking/regulatory arrangement;
successful receipt by this pilot does not establish that continuity.

A real-bus trial MAY add only an approved separate operational/vendor
destination slot, after recording the complete original configuration,
read-back mechanism, rollback, responsible owner, and test window.

### SAFE-02: authorization and secrets

Tool availability MUST NOT be treated as authorization to create paid resources,
change IAM, delete infrastructure, open discovery exposure, deploy a release,
publish changes, or touch an OBU. Destructive cloud actions require fresh
read-back of account, Region, and exact resources, followed by human approval.

AWS credentials, SSH keys, authentication secrets, production certificates,
live registries, raw captures, SQLite databases, `.env` files, and generated
deployment state MUST remain outside version control and ordinary public
diagnostic output. Private evidence is retained under operator access controls.

### SCOPE-02: explicit non-goals

The product MUST NOT imply any of the following capabilities:

- Full JT/T 808 coverage, subpackage reassembly, application-layer decryption,
  CAN FD, or CAN transport-protocol reassembly.
- BMS/VCU control, firmware updates, actuator commands, alarm clearing, remote
  immobilization, or dashboard write APIs.
- Automatic permanent enrollment of arbitrary devices, cryptographic proof of a
  physical vehicle from a terminal ID, or stable physical identity from an IP.
- A runtime DBC editor/loader or automatic vehicle/dictionary identification.
- A production fleet-management, billing, dispatch, geofencing, trip-completion,
  route-inference, or battery-health-scoring system.
- Guaranteed delivery across network/firewall loss, automatic retention deletion,
  high availability, or off-host disaster recovery.

**Basis:** [README](README.md), [repository safety rules](AGENTS.md),
[one-bus runbook](docs/pilot-runbook.md), and
[protocol scope at the baseline](https://github.com/kwatra/obu-jtt808/blob/cfc3a0ca60a0c6fd66da2b034a2409fa5284b283/jtt808_server/protocol.py#L1-L67).

## 3. Wire protocol

### WIRE-01: framing and escaping

A wire frame MUST have this form:

```text
7E | escaped(header || body || checksum) | 7E
```

The checksum is the XOR of all unescaped header and body bytes. Append it before
escaping. Escape `7D` as `7D 01` and `7E` as `7D 02`. Reject a dangling `7D`, an
unknown escape pair, or an unescaped interior `7E`. A frame must begin and end
with `7E`; a legacy unescaped payload including checksum needs at least 13 bytes.

Checksum validation precedes trusting terminal/header fields. A corrupt
checksum MUST NOT generate a success acknowledgement, nor a response addressed
using an untrusted header. The declared body length MUST exactly equal the
remaining unescaped body bytes.

### WIRE-02: headers and body attributes

| Field | Legacy offset/size | Versioned offset/size | Meaning |
| --- | --- | --- | --- |
| Message ID | 0 / 2 | 0 / 2 | Uplink or downlink identifier |
| Body attributes | 2 / 2 | 2 / 2 | Flags and body length below |
| Protocol version | Absent | 4 / 1 | Preserved version byte |
| Terminal | 4 / 6 | 5 / 10 | BCD, 12 or 20 decimal digits |
| Message serial | 10 / 2 | 15 / 2 | Unsigned 16-bit serial |
| Package total | After base / 2 | After base / 2 | Present only when bit 13 set |
| Package number | After total / 2 | After total / 2 | Present only when bit 13 set |

Base header sizes are 12 and 17 bytes respectively. Body-attribute bits:

| Bits | Contract |
| --- | --- |
| 0-9 | Body byte count, 0-1023 |
| 10-12 | Application encryption selector, 0 means unencrypted |
| 13 | Subpackaging flag; adds four header bytes |
| 14 | Versioned-header flag |
| 15 | No additional supported behavior |

Every terminal BCD nibble must be 0-9. Expose editions as
`legacy-2011/2013` and `2019`. The versioned envelope is recognized by its flag;
this is not a claim to implement every message-body change in JT/T 808-2019.
Preserve package fields but do not reassemble packages.

Builders MUST support both headers, left-zero-padding a decimal terminal to its
wire width, serials 0-65535, version bytes 0-255, encryption selectors 0-7, bodies
up to 1023 bytes, and package metadata satisfying
`1 <= package_number <= package_total <= 65535`.

### WIRE-03: platform responses

Responses MUST retain the request's terminal and legacy/versioned header mode,
including its protocol-version byte. The platform response serial is
process-global, incrementing from zero before use, so the first is 1; it wraps
at 16 bits. It is not the request serial.

| Message | Body |
| --- | --- |
| `0x8001` platform common response | Request serial BE16, request message ID BE16, result U8 |
| `0x8100` registration response | Request serial BE16, result U8, authentication-code bytes only on success |

Common response result codes are `0 success`, `1 failure`, `2 message error`,
and `3 unsupported`. Registration defines `0 success`, `1 vehicle already
registered`, `2 vehicle not found`, `3 terminal already registered`, and
`4 terminal not found`; the current service uses 0 and 4.

### WIRE-04: supported uplinks

| ID | Stored message name | Body/acceptance contract |
| --- | --- | --- |
| `0x0001` | `terminal_common_response` | Exactly five bytes: response serial BE16, referenced message BE16, result U8 |
| `0x0002` | `heartbeat` | Empty body |
| `0x0100` | `registration` | Layout below; registration does not authenticate the socket |
| `0x0102` | `authentication` | Exact configured authentication-code bytes; no additional 2019 authentication-body dialect |
| `0x0107` | `chemito_terminal_properties` | Counted TLVs below, not a generic standard terminal-properties layout |
| `0x0200` | `location_report` | Fixed location prefix and optional TLVs |
| `0x0705` | `can_bus_upload` | Bounded CAN batch below |
| `0x0B12` | `chemito_json_status` | Preserve Latin-1 text and raw hex; JSON validity is not required for acceptance |
| `0x0FF0` | `chemito_time_window` | Exact observed 24-byte layout below |

Other message IDs MUST retain raw evidence and be rejected as unsupported.
Parsing recognition, authorization, authentication, persistence, and physical
meaning are separate decisions.

#### Registration body

| Field | Legacy offset/width | Versioned offset/width |
| --- | --- | --- |
| Province | 0 / 2 | 0 / 2 |
| City | 2 / 2 | 2 / 2 |
| Manufacturer | 4 / 5 | 4 / 11 |
| Terminal model | 9 / 20 | 15 / 30 |
| Hardware identity | 29 / 7 | 45 / 30 |
| Plate colour | 36 / 1 | 75 / 1 |
| Plate | 37 / remainder | 76 / remainder |

Minimum body lengths are 37 and 76. Fixed-width text and plate text decode as
Latin-1 after trailing NUL removal; do not invent a Chinese-text encoding.
Province and city are preserved numeric codes, not translated geographic facts.

#### Chemito properties

The first byte is the property count. Each remaining property is
`tag U8 | length U8 | value[length]`. All lengths and the final count MUST
match. Retain tag, length, and uppercase raw hex for every property. Tag `0x03`
is exposed internally as SIM ICCID and `0x0A` as registration plate, with
trailing NULs removed and Latin-1 decoding. Unknown tags remain uninterpreted.
The dashboard MUST NOT expose the ICCID or entire property payload.

#### Location fixed prefix

| Offset | Bytes | Field and transformation |
| --- | --- | --- |
| 0 | 4 | Alarm word, retained numeric and bitwise |
| 4 | 4 | Status word |
| 8 | 4 | Absolute latitude / 1,000,000 degrees |
| 12 | 4 | Absolute longitude / 1,000,000 degrees |
| 16 | 2 | Altitude metres |
| 18 | 2 | Speed / 10 km/h |
| 20 | 2 | Direction degrees |
| 22 | 6 | BCD `YYMMDDhhmmss` |

Status bit 0 is reported ACC/ignition, bit 1 positioned, bit 2 south, and bit 3
west. Apply signs from bits 2 and 3. A body needs at least 28 bytes. Timestamp
parsing requires valid BCD and a valid calendar date and interprets year as
`20YY`. Preserve the original 12 BCD digits.

**Compatibility:** the stored decoded timestamp appends `Z`, although the
device clock's actual timezone is unverified. Presentation correction is
specified separately; it MUST NOT rewrite stored time or identity.
The parser does not reject an otherwise well-formed report merely for an
unpositioned flag, zero coordinates, or a physically implausible direction.
Position usability is a separate dashboard decision.

Location extensions are `id U8 | length U8 | bytes[length]` to body end.
Truncated headers or values reject the body. Preserve original order, repeated
IDs, lengths, and raw hex. A known ID with an unexpected length remains raw;
do not reinterpret it using its usual layout.

| ID | Expected bytes | Decoded value when length matches |
| --- | --- | --- |
| `01` | 4 | `mileage_km = U32 / 10` |
| `03` | 2 | Recorder speed `U16 / 10` km/h |
| `14`, `15`, `16` | 4 each | Uninterpreted |
| `17`, `18` | 2 each | Uninterpreted |
| `1A` | 1 | Uninterpreted |
| `24` | 4 | Uninterpreted |
| `25` | 4 | Extended vehicle signal bits U32 |
| `28` | 1 | Uninterpreted |
| `30` | 1 | Wireless signal raw value; not a percentage |
| `31` | 1 | Satellite count |
| `41` | 2 | Uninterpreted |
| `42` | 2 | Raw U16 plus inferred supply voltage `U16 / 10` V, explicitly unverified |
| `43`, `50` | 2 each | Uninterpreted |
| Other | As declared | Uninterpreted |

#### CAN upload

The body is `record_count BE16 | device_clock[5] | records[record_count]`.
Each record is `CAN_identifier_word BE32 | data[8]`. Require **1-84 records**
and exactly `7 + 12 * record_count` body bytes, within 1023.

| Identifier-word bits | Interpretation |
| --- | --- |
| 31 | Channel 0 or 1 |
| 30 | Reported frame format: standard or extended |
| 29 | Collection method: raw or calculated |
| 0-28 | CAN identifier |

Retain zero-based record index, the complete word as eight uppercase hex digits,
the masked ID as eight uppercase hex digits, all eight data bytes as 16 uppercase
hex digits, channel, frame-format/collection labels, and warnings. A standard
flag with an ID above `0x7FF` MUST retain both facts and emit
`standard_flag_with_extended_identifier`, not truncate the ID.

The five clock bytes MUST remain ten uppercase hex digits with status
`uninterpreted_device_clock`. They are not a proven timestamp, date, timezone,
or millisecond sample clock.

For raw records with an extended flag or the observed standard/extended
mismatch, provide a J1939 *candidate*: priority `(id >> 26) & 7`,
source address `id & 255`, and initial PGN `(id >> 8) & 0x3FFFF`.
If PDU format `(id >> 16) & 255` is below 240, clear the PGN's low eight bits
and expose PDU specific `(id >> 8) & 255` as destination. Otherwise destination
is null. PGN `0xF004` has candidate name
`EEC1 - Electronic Engine Controller 1`; other names are null.
Raw candidate `signals` is an empty array; numeric readings are separate.
Mark evidence `identifier_based_inference_not_vendor_verified`.
Calculated records and true standard IDs do not gain a J1939 candidate.

The exact decoded CAN JSON shape is:

```text
{item_count,receive_time_raw_hex,receive_time_status,
 items[{index,can_id_word_hex,can_id,can_id_hex,channel,frame_format,
        collection_method,warnings,data_hex,
        j1939:{evidence,priority,pgn,pgn_hex,name,source_address,
               destination_address,signals} | null}]}
```

`can_id` and `pgn` are integers; `pgn_hex` is five uppercase hex digits.
Frame-format values are `standard`/`extended`, collection values `raw`/
`calculated`, and `receive_time_status` is `uninterpreted_device_clock`.

#### Chemito time window

Require exactly 24 bytes: BCD6 start, BCD6 end, and three BE32 counters at
offsets 12, 16, and 20. Expose `window_start`, `window_end`, `counters`, and
`meaning_unverified: true`. Do not infer distance, energy, trips, or operating
hours from those counters.

### WIRE-05: stable rejection categories

Preserve machine-readable error categories:
`framing`, `escaping`, `truncated`, `checksum`, `terminal_identity`,
`body_length`, `message_body`, `bcd_time`, `location_extension`,
`oversized_frame`, `truncated_frame`, `connection_identity_changed`,
`application_encryption_unsupported`, `subpackaging_unsupported`,
`message_unsupported`, `device_not_allowed`, `authentication_failed`, and
`session_not_authenticated`.

Private error detail MAY include the relevant malformed size/value. Public APIs
expose only safe error codes and validation messages, not raw diagnostic detail.
Literal diagnostic prose is not a wire compatibility requirement.

**Basis:** [frame/header/response source](https://github.com/kwatra/obu-jtt808/blob/cfc3a0ca60a0c6fd66da2b034a2409fa5284b283/jtt808_server/protocol.py#L120-L365),
[CAN/body/identity source](https://github.com/kwatra/obu-jtt808/blob/cfc3a0ca60a0c6fd66da2b034a2409fa5284b283/jtt808_server/protocol.py#L368-L580),
[protocol tests](tests/test_protocol.py).

## 4. Ingestion, authentication, and service lifecycle

### ING-01: stream handling

Handle arbitrary TCP splitting and coalescing, adjacent complete frames,
shared closing/opening delimiters, and repeated empty delimiters. TCP reads
are not message boundaries.

Junk before a candidate delimiter accumulates against the per-connection junk
limit, default 8192 bytes; exceeding it closes the connection. Candidate buffering
defaults to 4096 bytes. On overflow, retain the bounded prefix as an
`oversized_frame` rejection, drop the rest of that candidate, and resynchronize
at a delimiter. On EOF, a candidate longer than a lone delimiter becomes
`truncated_frame`; a lone delimiter is not an event.

**Buffer compatibility detail:** the current length check occurs after a
non-delimiter append. A final closing delimiter can make an emitted candidate
one byte larger than the configured candidate-buffer limit. The limit is not a
claim that every emitted wire frame is at most 4096 bytes.

### ING-02: limits and connection identity

Default limits are 5000 concurrent connections, 180 seconds idle read timeout,
600 candidate frames in a rolling 60-second interval per connection, and
4096-byte socket reads. Close before processing the frame that exceeds the
rate cap. The deployed initial-service profile uses a lower connection cap of
100. Capacity rejection, timeout, junk, rate, and connection errors must be
observable without pretending their discarded bytes were persisted.

Bind a connection to the terminal in its first valid parsed envelope. Any later
different terminal on that connection MUST be persisted as
`connection_identity_changed`, receive common failure if addressable, and close.
Do not transfer authentication between sockets or identities.

### ING-03: ordered decision and acknowledgement contract

For each candidate, apply the following precedence. This matters when a frame
violates more than one rule.

| Order | Condition | Retained decision | Response |
| --- | --- | --- | --- |
| 1 | Invalid envelope/checksum/escaping/header | Invalid, rejected; preserve available raw bytes | None without trusted header; trusted-header body-length mismatch gets common result 2 |
| 2 | Connection terminal changes | Rejected, identity error | Common result 1, then close |
| 3 | Nonzero application encryption | Valid envelope, rejected unsupported | Common result 3 |
| 4 | Subpackaged envelope | Valid envelope, rejected unsupported | Common result 3 |
| 5 | Supported message has malformed body | Valid envelope, rejected body error | Common result 2 |
| 6 | Unknown uplink | Rejected `message_unsupported` | Common result 3 |
| 7 | Registration | Check current enabled device and peer source | `0x8100` result 0 with secret, or result 4 without secret |
| 8 | Authentication | Check current enabled device/source and constant-time exact code match | Common result 0 or 1 |
| 9 | Other supported uplink from disallowed device/source | Rejected `device_not_allowed` | Common result 1, except ordinary `0x0001` receives no reply |
| 10 | Authentication required but socket unauthenticated | Rejected `session_not_authenticated` | Common result 1, except ordinary `0x0001` receives no reply |
| 11 | Authorized supported uplink | Persist accepted evidence/data | Common result 0, except `0x0001` receives no reply |

Registration success issues the existing configured secret; it does not create a
registry record, choose a new secret, or authenticate the socket.
Authentication success/failure sets the socket's authenticated state accordingly.
Privately retain authentication body/raw evidence, but store its parsed summary
as code length and `matched`, not a duplicate plaintext secret.

Evaluate current registry enablement and peer-source permission on every frame.
`JTT808_REQUIRE_AUTH=false` disables the session-authentication prerequisite,
not the registry or source restrictions. Reloaded restrictions must therefore
affect later traffic on already-established sockets.

Every successful response MUST follow a committed persistence transaction.
Persistence failure MUST NOT construct or send a success ACK. Identical
location-body retransmissions still persist an arrival and receive success after
commit. A terminal common response is normally not acknowledged, avoiding an
ACK loop; malformed/encrypted/subpackaged `0x0001` can receive an earlier
negative response under the precedence above.

### ING-04: lifecycle

Startup validates configuration, loads the registry, opens/migrates storage,
starts selected ingest listeners and management services, then marks ready.
Startup failure must be explicit. Graceful shutdown first clears readiness and
stops accepting connections, allows existing work up to 15 seconds by default,
cancels remaining connections, stops management services, checkpoints WAL, and
closes storage.

Linux SIGHUP reloads the registry and TLS certificate/key/CA for future
handshakes, updates enabled-device metrics, and records a reload. It is not a
reload of every environment variable or existing TLS session. SIGINT/SIGTERM
request graceful shutdown; provide supported signal fallback on Windows.

### ING-05: TLS transport

Plain and TLS listeners MUST be independently enabled and addressed; at least
one ingest listener is required. TLS defaults off. Enabled TLS requires a
certificate and key; minimum version is TLSv1.2 or TLSv1.3, compression disabled,
and handshake timeout defaults to 10 seconds.

Client-certificate policy is `none`, `optional`, or `required`; the latter two
require a CA file. TLS/mTLS transport does not remove JT/T registration/auth
policy. Physical OBU TLS support is unverified until evidenced for its exact
firmware, trust-anchor handling, hostname/SNI behavior, and client certificates.
If unsupported, use plaintext within approved private APN/VPN or equivalent
layered network protection, not a plaintext OBU pointed at a TLS port.

**Basis:** [stream implementation](https://github.com/kwatra/obu-jtt808/blob/cfc3a0ca60a0c6fd66da2b034a2409fa5284b283/jtt808_server/stream.py#L1-L130),
[service lifecycle and processing](https://github.com/kwatra/obu-jtt808/blob/cfc3a0ca60a0c6fd66da2b034a2409fa5284b283/jtt808_server/service.py#L100-L650),
[server tests](tests/test_server.py), [stream tests](tests/test_stream.py),
[CAN service tests](tests/test_can_server.py).

## 5. Durable evidence and identity

### DATA-01: storage model

Persistent storage MUST preserve the following SQLite-compatible schema/data
contract so existing databases and read-only consumers remain usable. The
schema version is 1; reject a database reporting a newer supported-version
boundary rather than silently downgrading it.

| Table | Columns and relationships |
| --- | --- |
| `schema_migrations` | `version` primary key; `applied_at` required |
| `raw_frames` | Autoincrement `id`; required `received_at`, `listener`, `peer_ip`, `peer_port`, `valid`, `accepted`, `raw`; nullable `terminal_id`, `message_id`, `serial`, `protocol_edition`, `protocol_version`, `checksum_ok`, `error_code`, `error_detail`, `event_key`, `body`; `duplicate` default 0 |
| `messages` | `raw_frame_id` primary key/foreign key to raw arrival; required `name`, `parsed_json` |
| `locations` | `event_key` primary key; required `fix_key`, `body_sha256`, `terminal_id`, `gps_time`, `first_received_at`, `raw_frame_id` foreign key, `latitude`, `longitude`, `speed_kph`, `direction_degrees`, `alarm`, `status`, `parsed_json` |

Raw/body fields are BLOBs, textual metadata/JSON are text, flags/identifiers/
counts are integers, and decoded coordinates/speed are real numbers. Indexes are
`raw_frames_received_idx(received_at)`,
`raw_frames_terminal_idx(terminal_id,message_id,received_at)`,
`raw_frames_event_idx(event_key)`,
`locations_terminal_time_idx(terminal_id,gps_time)`, and
`locations_fix_idx(fix_key)` on their corresponding tables.

Use durable transactions with SQLite WAL, synchronous FULL, foreign keys enabled,
10-second connect/busy tolerance, parent-directory creation, and initialization
of missing version-1 schema. Close with a WAL TRUNCATE checkpoint.
No automatic deletion/retention scheduler is included.

### DATA-02: arrival and logical-event distinction

Each processed arrival, including rejected and duplicate arrivals, MUST have its
own raw row. Parsed-message rows are retained when a parsed representation is
available. Receive timestamps use UTC ISO text with milliseconds and `+00:00`.
Parsed JSON is compact and key-sorted; internal bytes serialize as
`{"bytes_hex":"UPPERCASE_HEX"}`.

For accepted locations:

```text
body_digest = lowercase SHA256 hex of complete body bytes
fix_key     = lowercase SHA256 hex of ASCII(identity + "|" + gps_time_bcd)
event_key   = lowercase SHA256 hex of ASCII(
                identity + "|0200|" + gps_time_bcd + "|" + body_digest)
```

One location row represents each distinct event key. Keep the first arrival's
receive time/raw reference. Duplicate arrivals MUST NOT overwrite that first
observation. A changed complete body at the same identity/body timestamp creates
a different logical event and a timestamp-conflict observation. Never use
socket, arrival time, message serial, latitude alone, or timestamp alone as
location deduplication identity.

### DATA-03: zero-terminal source scoping

Ordinary nonzero 12/20-digit terminal identities remain stable across peer-IP
changes. Only the all-zero 12-digit or all-zero 20-digit identities are scoped:

```text
identity = wire_terminal + "@" + canonical_peer_IP
```

Canonicalize IPv4-mapped IPv6 to IPv4. The wire terminal itself is never rewritten
inside the retained frame or registry. Source-scoped keys are a way to keep
otherwise indistinguishable evidence apart, not proof of physical vehicle
identity: NAT can merge devices and a dynamic IP can split one device.

Existing databases may contain zero-ID location deduplication performed before
source scoping. A read-only projection MUST recover distinct per-source accepted
locations and source-specific duplicate counts from retained raw/message rows,
without changing the stored evidence/schema. New ingestion must also recognize
retained historical duplicates for the same source. Foreign keys, raw IDs,
original acceptance, and original private evidence remain intact.

### DATA-04: retention boundary

Raw preservation applies to processed candidates and bounded malformed
fragments, not arbitrary pre-delimiter junk, packets denied by upstream
firewalls, data never received, or frames discarded before processing because
of capacity/rate shutdown. Dashboard row caps are not database retention caps.
Access to raw evidence requires private/operator tooling, not a public API.

**Basis:** [storage and identity source](https://github.com/kwatra/obu-jtt808/blob/cfc3a0ca60a0c6fd66da2b034a2409fa5284b283/jtt808_server/storage.py#L1-L320),
[historical read-only projection](https://github.com/kwatra/obu-jtt808/blob/cfc3a0ca60a0c6fd66da2b034a2409fa5284b283/jtt808_server/dashboard.py#L330-L387),
[storage tests](tests/test_storage.py), [source-identity tests](tests/test_source_bus_identity.py).

## 6. Server configuration and command line

### CFG-01: complete environment interface

Defaults below are library/service defaults, not necessarily an existing pilot's
private configuration. Seconds are numeric; ports are integers.

| Environment variable | Default | Meaning |
| --- | --- | --- |
| `JTT808_PLAIN_ENABLED` | `true` | Enable plaintext ingest |
| `JTT808_PLAIN_HOST` | `0.0.0.0` | Plain bind address |
| `JTT808_PLAIN_PORT` | `6807` | Plain bind port |
| `JTT808_TLS_ENABLED` | `false` | Enable TLS ingest |
| `JTT808_TLS_HOST` | `0.0.0.0` | TLS bind address |
| `JTT808_TLS_PORT` | `6808` | TLS bind port |
| `JTT808_TLS_CERT_FILE` | Unset | Server certificate path |
| `JTT808_TLS_KEY_FILE` | Unset | Server private-key path |
| `JTT808_TLS_CA_FILE` | Unset | Client-certificate trust path |
| `JTT808_TLS_CLIENT_AUTH` | `none` | `none`, `optional`, `required` |
| `JTT808_TLS_MIN_VERSION` | `TLSv1.2` | Minimum `TLSv1.2` or `TLSv1.3` |
| `JTT808_TLS_HANDSHAKE_TIMEOUT` | `10` | TLS handshake seconds |
| `JTT808_METRICS_ENABLED` | `true` | Health/metrics server |
| `JTT808_METRICS_HOST` | `127.0.0.1` | Management bind address |
| `JTT808_METRICS_PORT` | `9108` | Management port |
| `JTT808_DASHBOARD_ENABLED` | `false` | Read-only dashboard |
| `JTT808_DASHBOARD_HOST` | `127.0.0.1` | Explicit loopback bind IP |
| `JTT808_DASHBOARD_PORT` | `9110` | Dashboard port |
| `JTT808_DASHBOARD_STALE_AFTER` | `300` | GPS stale threshold |
| `JTT808_DASHBOARD_CLOCK_SKEW` | `300` | Receive/GPS clock-skew tolerance |
| `JTT808_DASHBOARD_ROUTE_GAP` | `300` | Maximum connected route gap |
| `JTT808_DASHBOARD_DEFAULT_HOURS` | `24` | Omitted API history bounds |
| `JTT808_DASHBOARD_MAX_LOCATIONS` | `500` | Maximum location report-page size |
| `JTT808_DASHBOARD_GPS_UTC_OFFSETS` | `{}` | JSON wire-terminal to integer UTC-offset minutes |
| `JTT808_DASHBOARD_TILE_URL` | Empty | Optional `{z}/{x}/{y}` tile template |
| `JTT808_DASHBOARD_TILE_ATTRIBUTION` | Empty | Plain-text attribution |
| `JTT808_DASHBOARD_TILE_ATTRIBUTION_URL` | Empty | Attribution HTTPS link |
| `JTT808_DATABASE_PATH` | `data/jtt808.sqlite3` | Durable database path |
| `JTT808_DEVICE_REGISTRY` | `config/devices.json` | Registry path |
| `JTT808_ALLOW_INLINE_SECRETS` | `false` | Permit inline registry codes |
| `JTT808_REQUIRE_AUTH` | `true` | Per-socket authentication prerequisite |
| `JTT808_MAX_CONNECTIONS` | `5000` | Concurrent ingest cap |
| `JTT808_READ_TIMEOUT` | `180` | Idle read timeout |
| `JTT808_SHUTDOWN_GRACE` | `15` | Graceful-drain interval |
| `JTT808_MAX_FRAME_BYTES` | `4096` | Candidate buffer bound |
| `JTT808_MAX_JUNK_BYTES` | `8192` | Per-connection junk allowance |
| `JTT808_MAX_FRAMES_PER_MINUTE` | `600` | Rolling frame-rate cap |
| `JTT808_LOG_LEVEL` | `INFO` | Uppercased logging level |

Boolean parsing accepts trimmed, case-insensitive `1,true,yes,on` and
`0,false,no,off`; other non-boolean values must fail validation. Enabled listener
ports permit 0-65535, including zero for ephemeral local tests. Require positive
connection/read limits, candidate buffer at least 15, and nonnegative junk limit.
Do not claim every numeric setting has a separately enforced range beyond the
listed validation; operators must still choose meaningful positive timing/rate
values.

When enabled, dashboard host MUST be an explicit loopback IP, not an arbitrary
hostname; thresholds/default hours must be positive and max locations 1-5000.
GPS offsets are validated even if the dashboard is disabled: ASCII 12/20-digit
wire IDs mapped to integer minutes -840 through +840, rejecting JSON booleans
as integers.

Configured tile templates require `{z}`, `{x}`, `{y}`, no URL credentials,
query, or fragment, and HTTPS except loopback HTTP for local tests. Require
nonempty plain-text attribution without angle brackets and an absolute HTTPS
attribution URL without credentials. Tiles default off for privacy.

### CFG-02: registry

Registry JSON has a `devices` object keyed by 12/20-digit decimal wire identity.
Each device is an object with:

| Field | Contract |
| --- | --- |
| `enabled` | Defaults true; interpreted with the boolean rules |
| `description` | Optional descriptive text |
| `source_cidrs` | Optional list of IP networks; normalize host bits non-strictly |
| `auth_code_env` | Name of environment variable containing Latin-1 code |
| `auth_code_file` | Path to secret bytes; remove trailing CR/LF only |
| `auth_code` | Inline Latin-1 value, accepted only with explicit inline-secret opt-in |

Exactly one secret-source field is required. Missing, unreadable, unencodable,
or empty secrets must fail loading, including for disabled records. Secret file
paths resolve relative to the service working directory unless absolute.
Peer-source permission uses membership in any configured network.
**An omitted or empty `source_cidrs` list permits every source; it is not a
deny-all list.** This is why pruning tools must not remove a final restriction
and accidentally turn a device unrestricted.

Examples must distinguish local-only permissive simulator setup from restricted
production-style environment/file secrets. Never promote the example code
`123456` into a real-device secret.

### CFG-03: server CLI

Provide equivalent `python -m jtt808_server` and installed `jtt808-server`
entry points. With no mode flag, start the service. The following modes are
mutually exclusive:

| Flag | Required behavior |
| --- | --- |
| `--check-config` | Validate environment, registry, and enabled TLS setup; no listeners |
| `--migrate-only` | Validate configuration and initialize/migrate DB; no registry load or listener |
| `--print-effective-config` | Redacted effective settings/paths and enabled-device count, never secret values |

Configuration/startup errors exit nonzero, with the CLI's configuration-error
code 2. Do not bind an endpoint merely to check configuration.

**Basis:** [configuration source](https://github.com/kwatra/obu-jtt808/blob/cfc3a0ca60a0c6fd66da2b034a2409fa5284b283/jtt808_server/config.py#L1-L355),
[CLI](jtt808_server/cli.py), [examples](config/devices.example.json),
[local example](config/devices.local.example.json), [environment example](.env.example).

## 7. Health, metrics, and logs

### OBS-01: management endpoints

| GET path | Status and representation |
| --- | --- |
| `/healthz` | 200, `{"status":"alive"}` |
| `/readyz` | 200 ready or 503 not ready; status, database state, sorted listener names |
| `/metrics` | Prometheus text |
| Unknown | 404 |

Responses are no-store; suppress ordinary access logging. Health/metrics must
bind to loopback or a protected management network; never publicly expose 9108.
Readiness represents application/listener state, not a proof of recent vehicle
traffic, regulatory continuity, or exhaustive database integrity.

### OBS-02: metric contract

Metrics are thread-safe, process-local, and reset on restart. Prefix every name
with `jtt808_`; sort/escape labels in Prometheus output.

| Kind | Name without prefix | Labels / interpretation |
| --- | --- | --- |
| Gauge | `ready` | Service readiness |
| Gauge | `configured_devices` | Enabled configured devices |
| Gauge | `active_connections` | Currently handled ingest sockets |
| Counter | `connections_total` | `listener` |
| Counter | `connections_rejected_total` | `reason=capacity`, `listener` |
| Counter | `connections_closed_total` | `reason`, `listener`; timeout/junk/rate/connection-error paths |
| Counter | `graceful_connections_completed_total` | Connections completed during graceful drain |
| Counter | `reloads_total` | Successful reload events |
| Counter | `frames_total` | `listener`, `message_id`, `edition` |
| Counter | `frames_rejected_total` | `reason`, `listener` |
| Counter | `responses_sent_total` | `listener` |
| Counter | `authentication_total` | `result` |
| Counter | `raw_frames_persisted_total` | Store-path arrivals |
| Counter | `location_duplicates_total` | Duplicate location observations |
| Counter | `location_timestamp_conflicts_total` | New changed-body same-clock locations |

Do not equate all counters with SQL totals: the invalid-record path does not
increment every store-path metric, and authentication failures have a dedicated
counter. Process connection statistics are not historical fleet totals or a
per-terminal socket inventory.

### OBS-03: logs

Emit structured JSON with UTC millisecond timestamp, level, logger, message,
event-specific fields, and exception detail when applicable. Authentication
payloads must not intentionally be logged. Diagnostics must distinguish
startup/configuration, connection admission/closure, malformed/unsupported
messages, authentication, persistence, and shutdown/reload.

**Basis:** [observability](https://github.com/kwatra/obu-jtt808/blob/cfc3a0ca60a0c6fd66da2b034a2409fa5284b283/jtt808_server/observability.py#L1-L220)
and [service metric call sites](jtt808_server/service.py).

## 8. Dashboard HTTP and common API contracts

### HTTP-01: read-only boundary and routes

The dashboard opens a separate SQLite connection in read-only mode, creates only
connection-local projection views where needed, and enables query-only access.
It MUST NOT migrate, correct, delete, or write durable data.

Serve GET/HEAD `/` and `/index.html` for Locations, `/can` and `/can.html` for
CAN, `/api/dashboard`, `/api/logs`, and `/api/can`. Serve only whitelisted static
assets: `dashboard.js`, `dashboard.css`, `can.js`, `can.css`, `leaflet.js`,
`leaflet.css` through the asset route. Missing asset is 503; unknown route 404;
POST 405. Reject a non-localhost/non-loopback Host header with 421. Public access
belongs behind the approved authenticated HTTPS proxy, not this listener.

All responses carry no-store caching, `X-Content-Type-Options: nosniff`,
`X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`,
and denial of camera/geolocation/microphone permissions. No CORS is enabled.
CSP permits same-origin scripts/styles/connections, image data and self, and
only the explicitly configured tile origin when enabled; prohibit objects,
base changes, framing, and form destinations.

Validation errors are 400 JSON `{"error":"safe explanation"}`. SQLite failures
are 503 with endpoint-specific generic unavailable text, not SQL or filesystem
details. HEAD retains response status/headers without a response body.

### HTTP-02: privacy and identity

Do not expose raw JT/T frames, complete message bodies, authentication material,
full parsed payloads, peer ports, ordinary terminal peer addresses, or private
error detail. The CAN raw-record inspector intentionally exposes bounded
eight-byte CAN payloads. A source-scoped zero-terminal key intentionally exposes
its canonical source IP; it is an explicit diagnostic identity exception.

For any nested response object containing a scoped `terminal_id`, also provide:

```json
{
  "bus_key": "<same scoped key>",
  "wire_terminal_id": "<12 or 20 zero digits>",
  "identity_basis": "source_ip_and_terminal",
  "physical_identity_verified": false
}
```

Ordinary terminals are not required to have those extra fields. Never silently
convert a source-scoped group or a sequential UI label into a verified bus.

### HTTP-03: shared query rules

Terminal filters accept repeated `terminal_id` parameters and comma-separated
values, trimming/deduplicating up to 100 identities. Accept ASCII 12/20-digit
ordinary identities or zero-terminal `@canonical_IP` keys. Bare zero identities
are rejected because they are ambiguous. Reject duplicated single-value
parameters. Explicit ISO times require a timezone and normalize to UTC.

Do not assume every endpoint has the same query schema: CAN strictly rejects
unknown parameter names, whereas dashboard/log compatibility does not enforce
that general whitelist. Dashboard rejects a filtered terminal absent from its
observed inventory; syntax-valid empty results on other endpoints need not imply
the registry contains that device.

**Basis:** [HTTP and API source](https://github.com/kwatra/obu-jtt808/blob/cfc3a0ca60a0c6fd66da2b034a2409fa5284b283/jtt808_server/dashboard.py#L1-L250),
[HTTP handler/helpers](jtt808_server/dashboard.py),
[HTTP privacy tests](tests/test_dashboard_rewrite_http.py).

## 9. Location dashboard API

### API-LOC-01: request

`GET /api/dashboard` supports:

| Parameter | Default / domain / interaction |
| --- | --- |
| `scope` | `window`; also `all`, `empty` |
| `terminal_id` | All observed when omitted; shared multi-value rules |
| `selection` | Optional `none`, incompatible with terminal filters |
| `from`, `to` | Window defaults independently to snapshot minus configured hours and snapshot; ordered, at most 31 days |
| `limit` | `min(200,max_locations)`; 1 through configured maximum |
| `before_id` | Positive exclusive raw-arrival cursor |
| `fleet` | Optional `all`, adds complete current observed-bus status |
| `playback` | Optional `window` or `all`, adds separate per-bus replay |
| `activity` | Optional `1`, adds movement activity |
| `active_min` | Optional `1`, `2`, `3`; requires activity, window scope, no explicit bounds/cursor |

Window selection uses server receive time of the first logical location,
inclusively. `all` is all retained time, still paginated; `empty` is deliberate
empty history. In this endpoint, all/empty do not use supplied time bounds.
Selection-none empties selected data but keeps the observed inventory.

### API-LOC-02: complete response envelope

| Field | Shape / scope |
| --- | --- |
| `generated_at` | Snapshot UTC time |
| `server` | `ready`, `database`, `listeners`, `configured_devices` |
| `filters` | `scope`, singular `terminal_id` or null, `terminal_ids`, `from`, `to`, `limit`, `before_id` |
| `terminals` | All observed IDs with `last_received_at`, `accepted_frames`, `rejected_frames` |
| `device_activity` | One object of current activity timestamps aggregated across the selection, not a per-bus array |
| `bus_status` | Selected current per-bus status |
| `observed_buses` | Present with fleet=all; current status for full observed inventory |
| `device_details` | Selected sanitized latest metadata |
| `message_breakdown` | Per-message window totals |
| `counts` | Full selected window counts, independent of report cursor |
| `connections` | Current-process `active`, `opened_since_start`, `rejected_since_start`, `closed_since_start`, `scope` |
| `latest_observed_location` | Latest selected accepted logical report or null |
| `latest_valid_location` | Latest selected positioned/nonzero report or null |
| `locations` | Bounded report page, newest raw-frame ID first |
| `trails` | Segments derived from returned report page |
| `pagination` | `page_count`, `has_more`, exclusive `next_before_id` or null |
| `playback` | Optional separate per-bus replay object |
| `activity` | Optional section-10 activity object |
| `map` | `tile_url`, `tile_attribution`, `tile_attribution_url`, `external_tiles_enabled` |
| `thresholds` | `stale_after_seconds`, `clock_skew_seconds`, `route_gap_seconds` |

Current inventory/contact/latest locations MUST remain independent of history
window and cursor. Observed inventory is evidence-derived, not the device registry.
A previously unseen ID can change inventory size and UI ordinal labels.

Each `bus_status`/`observed_buses` item contains `terminal_id`,
`last_ping: {received_at,message_id,accepted,error_code}` or null, and
`latest_location` or null. A ping can be rejected. `device_activity` contains
`last_frame_at`, `last_accepted_at`, `last_authentication_at`,
`last_heartbeat_at`, and `last_location_at`.

Counts are `received`, `accepted`, `rejected`, `duplicates`, `auth_attempts`,
`auth_successes`, `auth_failures`, `heartbeats`, `registrations`, `locations`,
`timestamp_conflicts`, `last_received_at`, and up to 20
`rejection_reasons: [{reason,count}]`, descending count then reason.
Heartbeats/registrations count accepted arrivals; locations count logical rows.
Conflict count sums `logical_count - 1` for same-terminal/same-GPS-time groups
within the selected location window. Message-breakdown items are
`{message_id,name,received,accepted,rejected,latest_received_at}`, ordered by
message ID/name; `name` is `unparsed` when no parsed message name exists.

Metadata includes latest accepted registration fields as printable bounded
text, with text capped at 128 characters; only an integer JSON `ES` from vendor
status, marked unverified; vendor time-window/counters marked unverified; and
unique sorted unknown location-extension ID/length inventory. Never expose
ICCID or unknown extension values as a convenience. Each detail item has:

```text
terminal_id
registration:{province,city,manufacturer,terminal_model,terminal_hardware_id,
              plate_colour,plate,received_at} | null
vendor_status:{es,meaning_unverified,received_at} | null
time_window:{window_start,window_end,counters,meaning_unverified,received_at} | null
unknown_location_extensions:[{id,bytes}]
```

These are latest accepted metadata, not necessarily metadata received inside
the selected history window. Existing `ES` validation uses Python's integer
test, which also admits a JSON boolean; neither type establishes physical meaning.

### API-LOC-03: location representation and quality

Each represented location has the following fields; unavailable decoded
extensions are null rather than invented values:

```text
terminal_id, gps_time, gps_utc_offset_minutes, gps_timezone_configured,
received_at, latitude, longitude, altitude_m, speed_kph, direction_degrees,
alarm, alarm_hex, status, status_hex, positioned, acc_on,
mileage_km, recorder_speed_kph, satellite_count, signal_strength,
supply_voltage_v, supply_voltage_inferred, extended_vehicle_signals,
route_number, route_source, alarm_active_bits, status_active_bits,
location_extensions[{id,name,bytes}],
receive_delay_seconds, gps_age_seconds,
flags{stale,zero_coordinate,out_of_order,clock_skewed,future_timestamp,unpositioned}
```

Apply a configured wire-terminal offset by **subtracting** its minutes from the
stored GPS timestamp. A +330 interpretation means the device body represented
UTC+05:30, not an instruction to add another 5.5 hours to UTC. A zero-terminal
offset applies across all of its source groups. This is presentation only:
stored timestamps, bodies, keys, and first-arrival times remain unchanged.

Compute GPS age as snapshot minus corrected GPS and receive delay as receive
minus corrected GPS, exposing both seconds rounded to three decimals. Flags use
the unrounded quantities and strict comparisons:

| Flag | Condition |
| --- | --- |
| `stale` | GPS age greater than stale threshold |
| `zero_coordinate` | Both latitude and longitude equal zero |
| `out_of_order` | GPS time earlier than the previous logical report in receive order |
| `clock_skewed` | Absolute receive delay greater than skew threshold |
| `future_timestamp` | GPS age less than negative skew threshold |
| `unpositioned` | Reported positioned flag false |

Keep bit positions, numeric words, extension inventories, and inference flags
available for inspection; do not rename unidentified alarm bits as diagnoses.
Accept a route label only from an explicit decoded route field or explicitly
named route extension: printable string/integer, at most 64 characters, not a
boolean. Do not derive a route from coordinates, raw vendor bytes, or a bus label.
An accepted route has `route_source:"obu"`; otherwise both route fields are null.
Extension summaries use `0x` plus two-digit uppercase IDs and `undecoded` for an
unnamed extension. Repeated extension value lookup uses the first matching ID,
even if that occurrence lacks the requested decoded value.

Per-bus current display MUST use the latest accepted report. If it has an invalid
fix, report that fact and no usable position; do not substitute an older
`latest_valid_location` and present it as the latest report.

### API-LOC-04: report pagination and replay

Report pages descend by logical row's raw-frame ID and use an exclusive
`before_id`; use one-row lookahead to decide whether more exist.

Optional playback is a separate query: newest
`min(200,JTT808_DASHBOARD_MAX_LOCATIONS)` reports **per selected bus**, at most
50 buses. Its object contains `scope`, `from`, `to`, `per_bus_limit`,
`buses[{terminal_id,loaded_reports,has_more}]`, `locations`, and `trails`.
Report-table cursor/page size MUST NOT starve another bus's replay.
`playback=all` explicitly overrides report-window history; it is bounded loading,
not a promise of all database rows.

Group usable positioned/nonzero points per bus, sort by GPS then receive time,
choose a stable first-received representative for coincident GPS timestamps,
and split segments on a route change or a gap **greater than** the configured
route-gap seconds. Segments require at least two points; singleton observations
remain available without an invented line.

Keep finite nonnegative reported speed. If a historical path point has no valid
reported speed, infer display speed from adjacent great-circle distance/time,
using Earth radius 6371.0088 km and three decimal places, and mark it inferred.
This visual inference MUST NOT become movement-activity evidence.

Each trail is `{terminal_id,route_number,points}`. Trail points contain
`gps_time`, `received_at`, `latitude`, `longitude`, `route_number`,
`direction_degrees`, `speed_kph`, and
`speed_source:"obu"|"unavailable"|"inferred"`. For missing speed, use the previous
point, or the next point for the first point, requiring positive time difference.
The backend trail filter requires positioned/nonzero; the browser additionally
excludes nonfinite/out-of-geographic-range coordinates. These filters must not
be confused with rejecting the original wire evidence.

**Basis:** [snapshot and activity](https://github.com/kwatra/obu-jtt808/blob/cfc3a0ca60a0c6fd66da2b034a2409fa5284b283/jtt808_server/dashboard.py#L41-L329),
[location query/projection logic](https://github.com/kwatra/obu-jtt808/blob/cfc3a0ca60a0c6fd66da2b034a2409fa5284b283/jtt808_server/dashboard.py#L720-L1318),
[per-bus replay tests](tests/test_dashboard_per_bus_replay.py),
[inventory tests](tests/test_dashboard_fleet_inventory.py).

## 10. Movement activity and period selection

### ACT-01: qualified movement evidence

Activity MUST use full retained **logical location** history, not a report page,
sampled replay, raw retransmission counts, pings, or decoded CAN speed.
For each selected identity, require a positioned report, finite coordinates
within latitude/longitude bounds, not both zero, and finite **reported speed
strictly greater than zero**. Reject malformed clocks and reports whose receive
or corrected GPS time is later than the snapshot.

Count distinct selected identities per UTC-aligned 600-second bucket.
One bus with many reports still counts once. Selection is capped at 50 for
activity. Neither the term bus nor a color certifies physical identity or
continuous motion.

Provide receive-clock and, for Locations, corrected-GPS playback-clock series.
Windowed GPS playback activity additionally requires both receive and corrected
GPS times inside the selected window; all-time replay removes that window
restriction. Receive activity searches retained movement independently of a
bounded report page.

### ACT-02: representation and active presets

Activity has `as_of`, `bucket_seconds:600`, an explanatory `basis`,
`receive`, optional location `playback`, and `resolved`.
Each series contains `clock`, `from`, `to`, `coverage_from`, `coverage_to`,
`truncated`, and sparse `bins: [[bucket_start_UTC,distinct_count], ...]`.
Return at most the newest 20,000 nonempty bins. Missing bins mean zero only in
covered time; before truncated coverage, absence means unknown.

`active_min=N` finds the newest bucket with **at least N** selected moving-report
buses, then extends backward through consecutive qualifying buckets. The UI
labels `Last active >1bus`, `>2bus`, `>3bus` retain this established
greater-than-or-equal meaning, not mathematical strict greater-than.

Clamp a run longer than 31 days to its latest 31 days. End is one millisecond
before the next bucket, or the snapshot for an ongoing bucket; the exact
boundary-only case may use a one-millisecond interval to keep ordered bounds.
Return resolution fields `minimum_buses`, `matched`, `clamped`, `from`, `to`,
`end_exclusive`, `run_from`, and, when matched, `partial_last_bucket`.
Search the full evidence even if returned chart bins are truncated.

No qualifying run MUST yield explicit empty history, not a substituted recent
window or unrelated old period. Current contact remains available.

**Basis:** [activity computation](https://github.com/kwatra/obu-jtt808/blob/cfc3a0ca60a0c6fd66da2b034a2409fa5284b283/jtt808_server/dashboard.py#L238-L329),
[activity tests](tests/test_dashboard_activity.py),
[operator semantics](docs/server.md#operator-dashboard).

## 11. CAN API and history

### API-CAN-01: request and limits

`GET /api/can` accepts exactly these parameter names:

| Parameter | Contract |
| --- | --- |
| `scope` | `window` default, `all`, `empty` |
| `hours` | `0.25`, `1`, `6`, `24`, `168`, `720`; cannot combine with explicit bounds |
| `from`, `to` | Timezone-qualified, ordered, <=31 days; absent window defaults to 24 hours ending at snapshot |
| `terminal_id` | Shared repeated/comma-separated filters |
| `selection` | Optional `none`, no terminal filters |
| `outcome` | `all` default, `accepted`, `rejected` |
| `limit` | 20 default, 1-50 uploads |
| `before_id` | Exclusive positive signed-64-bit raw cursor, max 9223372036854775807 |
| `signals` | `0`/`1`, omitted off |
| `history` | `0`/`1`; enabled requires signals=1 |
| `history_before_id` | Independent positive signed-64-bit cursor, requires history=1 |
| `series` | `0`/`1`; enabled requires history=1 |
| `decoder` | `j1939` default; `vidya-v1` optional |
| `fleet` | Optional `all` |
| `activity` | Optional `1` |
| `active_min` | 1/2/3; requires activity, window, no hours/bounds/either cursor |

All/empty reject hours or explicit bounds. Unknown names or inconsistent options
fail with 400. Use actual SQLite time instants so retained `Z` and `+00:00`
timestamps compare consistently. Counts cover the whole filter, not a page.

Inventory includes identities with no CAN uploads, ordered by ID, first 100,
with `terminals_truncated` after a 101st lookahead. Its items contain
`terminal_id`, `upload_count`, `last_can_received_at`.
Fleet=all supplies current per-bus contact/latest-location status without
per-bus repeated full-history scans. Activity remains location-derived.

CAN SQL work has a two-second progress deadline and a two-second read connection
busy timeout. Retrieve raw data for decoding only when the retained frame is
at most 2100 bytes; longer evidence remains in storage but is not exported.

### API-CAN-02: re-decoding and response

Reparse each selected retained frame: require original `valid`, bounded raw
bytes, matching message ID `0x0705`, matching **wire** terminal, checksum/header
validity, no encryption/subpackaging, and the exact CAN body shape. Do not trust
an arbitrary historical parsed JSON object as the raw envelope.

Valid historical uploads rejected before CAN was supported MAY be decoded now,
while preserving original `accepted`, `valid`, `error_code`, and raw evidence.
Read-only decoding MUST NOT retroactively turn a rejection into acceptance.
Failures yield `decoded:null`, empty readings when requested, and `decode_error`,
including `invalid_envelope`, `envelope_mismatch`, or the relevant protocol code.

The response contains:

```text
generated_at
filters{scope,terminal_ids,outcome,from,to[,selection][,decoder]}
terminals[], terminals_truncated
counts{received,accepted,rejected,last_received_at}
uploads[]
pagination{limit,has_more,next_before_id}
[observed_buses[]]
[activity{as_of,bucket_seconds,basis,receive,resolved}]
[history{readings,scanned_uploads,decode_errors,has_more,next_before_id[,series]}]
```

For legacy response compatibility, `filters.decoder` is emitted for Vidya, not
necessarily for omitted/default J1939. Each upload contains `raw_frame_id`,
`received_at`, `terminal_id`, `serial`, `protocol_edition`, `accepted`, `valid`,
`error_code`, `decoded`, `decode_error`, and optional `readings`.
Decoded bodies contain count, uninterpreted clock evidence, and the complete
bounded record objects specified in WIRE-04.

### API-CAN-03: history and time-series identity

History scans at most **100 Vidya uploads or 500 J1939 uploads per request**,
with its own cursor, independent of the raw-upload page. Count scanned uploads
including decode failures. Use lookahead and a next cursor only when more exist.

For each independent signal stream, latest means newest raw upload, then last
wire record within that upload. A nonnumeric latest observation must not silently
fall back to an older numeric value.

Stream identity is:

```text
bus key + channel + source address + destination address + PGN
        + (Vidya signal_id or J1939 SPN)
```

Each latest item is `{reading,upload}` with upload provenance
`raw_frame_id`, `terminal_id`, `received_at`, `accepted`.
Each series group contains `terminal_id`, representative `reading`, and points:

```text
[raw_frame_id, zero_based_record_index, received_at,
 value_or_null, status, originally_accepted_boolean]
```

Do not merge channels, ECUs, destinations, indexed components, or dictionary
signals merely because their display names match. Receipt time is the series
clock; it is not a per-record CAN acquisition timestamp.

### API-LOG-01: sanitized arrival log

`GET /api/logs` supports terminal filters, `status=all|accepted|rejected`,
`limit` default 100/range 1-500, and positive exclusive `before_id`.
Order by raw ID descending with lookahead. This is all retained time; the UI
report period is not a log filter.

Response:

```text
entries[{id,received_at,listener,terminal_id,message_id,message_name,serial,
         protocol_edition,checksum_ok,valid,accepted,duplicate,error_code}]
filters{terminal_id,terminal_ids,status,limit}
pagination{has_older,next_before_id}
redacted_fields[]
```

`message_id` is `0x` plus four uppercase hex digits or null; checksum is
boolean/null. Declare redactions for raw frame, body, parsed payload,
authentication material, peer port/nonzero-terminal address, and error detail.

**Basis:** [CAN queries and event log](https://github.com/kwatra/obu-jtt808/blob/cfc3a0ca60a0c6fd66da2b034a2409fa5284b283/jtt808_server/dashboard.py#L389-L713),
[CAN data guide](docs/can-data.md), [scale tests](tests/test_can_inventory_scale.py).

## 12. Complete supported CAN dictionaries

### CAN-01: common interpretation contract

Numeric decoding is optional, operator-selected, and read-only. All readings
carry `vehicle_mapping_verified:false`. A plausible numeric value or recognized
identifier does not establish that a particular physical bus implements that
dictionary. Unknown fields stay raw; never invent SOC, RPM, temperature, or a
generic fallback simply to fill a card.

Every reading carries `name`, `category`, `value`, `unit`, `precision`, `status`,
`reference`, `spn`, `record_index`, `can_id_hex`, `channel`, `pgn`,
`source_address`, `destination_address`, and verification flag. Status is
`valid`, `not_available`, `error`, or `reserved`; nonvalid value is null.
Decode only eight-byte records with an eligible J1939 candidate.

### CAN-02: generic J1939/FMS definitions

These are the **entire** generic numeric set, not a general J1939 dictionary.
Byte offsets are zero-based and little-endian.

| PGN | SPN | Name / category | Start byte / bytes | Scale | Offset | Unit | Precision |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `F004` | 190 | Engine speed (RPM) / rpm | 3 / 2 | 0.125 | 0 | rpm | 3 |
| `FEF2` | 183 | Engine fuel rate / fuel | 0 / 2 | 0.05 | 0 | L/h | 2 |
| `FEF2` | 184 | Instantaneous fuel economy / fuel | 2 / 2 | 1/512 | 0 | km/L | 9 |
| `FEF1` | 84 | Wheel-based vehicle speed / speed | 1 / 2 | 1/256 | 0 | km/h | 8 |
| `FEEE` | 110 | Engine coolant temperature / temperature | 0 / 1 | 1 | -40 | degrees C | 0 |

Inspect the most significant byte of the extracted raw field: `FF` means
not_available, `FE` error, raw above `FAFF` for 16-bit or `FA` for 8-bit is
reserved, otherwise valid. Scale and round only valid values.
References are FMS Standard v03 (2012): RPM pages 9/50, fuel page 20, vehicle
speed page 27, coolant pages 17/50. Conservative numeric ceilings are intentional.

The generic PGN interpretation can conflict with the specific Vidya mapping:
for example `0x18FEF217` is mileage under Vidya, not engine fuel. The selected
decoder is authoritative for that view; do not blend both meanings.

### CAN-03: Vidya dictionary provenance and extraction

Dictionary selector is `vidya-v1`, the default **UI** choice but not the API's
omitted-decoder default. Exact reference artifact:

```text
dbc\vidya\wanghu-v1.0\Vidya_Bus_DBC.dbc
SHA256 fe1395f5d9626d6f2d1ffe9e88880508f2475a2a8c71e16eeed49068facb7dcb
```

The archive is preserved byte-for-byte with Git text conversion disabled.
GB18030 is the documented inspection encoding. Its larger declared signal set
is not the runtime scope: this product implements **27 scalar fields plus
nine indexed payload slots across ten exact CAN IDs**, listed below.
The archive is an external source artifact to retain/supply, not something a
reimplementation can regenerate from a hash.

Extract each unsigned raw field from the 64-bit little-endian payload using
start bit and length. Compute `round(raw * scale + offset, precision)`, then
classify sentinel first, otherwise inclusive physical range, otherwise reserved.
No blanket J1939 `FF`/`FE` policy applies. The API unit for temperature is the
degree symbol followed by `C` (U+00B0, U+0043); tables spell it out for clarity.

Match the **complete exact 29-bit identifier**, including priority/source/
destination, not a PGN wildcard. Calculated records remain ineligible.

### CAN-04: complete scalar mapping

In the following table `bit/len` is extraction, `min..max` is inclusive decoded
range, `p` decimal precision, and `NA` is the sole unavailable raw sentinel
(`-` means none). DBC line is provenance in the pinned artifact.

| Exact ID / message | Symbol; display name; category | bit/len | Scale; offset | min..max | Unit; p | NA | DBC line |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `18FF41F0` / MCU_STS1 | MotorSpeed; Motor speed; rpm | 0/16 | 1; -6000 | -6000..12000 | rpm; 0 | - | 57 |
| `18FF41F0` / MCU_STS1 | MotorTorque; Motor torque; torque | 16/16 | 1; -3200 | -3200..3200 | Nm; 0 | - | 58 |
| `18FF41F0` / MCU_STS1 | MCUCurrent; Motor controller bus current; current | 32/16 | 1; -1000 | -1000..1000 | A; 0 | - | 59 |
| `18FF51F0` / MCU_STS2 | MotorTemp; Motor temperature; temperature | 0/8 | 1; -40 | -40..150 | degrees C; 0 | - | 64 |
| `18FF51F0` / MCU_STS2 | MCUTemp; Motor controller temperature; temperature | 8/8 | 1; -40 | -40..150 | degrees C; 0 | - | 65 |
| `18FF51F0` / MCU_STS2 | MCUVol; Motor controller voltage; voltage | 16/16 | 0.1; 0 | 0..800 | V; 1 | - | 66 |
| `18FF51F0` / MCU_STS2 | TorqueLimit_DriveMode; Drive torque limit; limit | 32/12 | 1; 0 | 0..3200 | Nm; 0 | - | 67 |
| `18FF51F0` / MCU_STS2 | TorqueLimit_GenerateMode; Regenerative torque limit; limit | 44/12 | 1; 0 | 0..3200 | Nm; 0 | - | 68 |
| `1884EFF3` / B2V_ST2 | B2V_ST2_SOC; Battery state of charge (SOC); soc | 0/8 | 0.4; 0 | 0..100 | %; 1 | - | 470 |
| `1884EFF3` / B2V_ST2 | B2V_ST2_SOH; Battery state of health (SOH); soh | 8/8 | 0.4; 0 | 0..100 | %; 1 | - | 471 |
| `1884EFF3` / B2V_ST2 | B2V_ST2_PackCurrent; Pack current (charge negative); current | 16/16 | 0.1; -1000 | -1000..1000 | A; 1 | - | 472 |
| `1884EFF3` / B2V_ST2 | B2V_ST2_PackInsideVolt; Pack inside voltage; voltage | 32/16 | 0.1; 0 | 0..1000 | V; 1 | - | 473 |
| `1886EFF3` / B2V_ST4 | B2V_ST4_Max_Temp; Battery maximum temperature; temperature | 0/8 | 1; -40 | -40..215 | degrees C; 0 | - | 486 |
| `1886EFF3` / B2V_ST4 | B2V_ST4_Min_Temp; Battery minimum temperature; temperature | 8/8 | 1; -40 | -40..215 | degrees C; 0 | - | 487 |
| `1886EFF3` / B2V_ST4 | B2V_ST4_Avg_Temp; Battery average temperature; temperature | 16/8 | 1; -40 | -40..215 | degrees C; 0 | - | 488 |
| `1887EFF3` / B2V_ST5 | B2V_ST5_Max_Ucell; Cell maximum voltage; voltage | 0/16 | 0.001; 0 | 0..65.535 | V; 3 | - | 495 |
| `1887EFF3` / B2V_ST5 | B2V_ST5_Min_Ucell; Cell minimum voltage; voltage | 16/16 | 0.001; 0 | 0..65.535 | V; 3 | - | 496 |
| `1887EFF3` / B2V_ST5 | B2V_ST5_Avg_Ucell; Cell average voltage; voltage | 32/16 | 0.001; 0 | 0..65.535 | V; 3 | - | 497 |
| `18EF4AEF` / VCU_TBox0 | BrakePedalPosition_Tbox; Brake pedal position; pedal | 24/8 | 1; 0 | 0..100 | %; 0 | - | 186 |
| `18EF4AEF` / VCU_TBox0 | AcceleratorPedalPosition_Tbox; Accelerator pedal position; pedal | 32/8 | 1; 0 | 0..100 | %; 0 | - | 187 |
| `18EF4AEF` / VCU_TBox0 | VehicleSpeed_Tbox; Vehicle speed; speed | 40/16 | 0.1; 0 | 0..220 | km/h; 1 | - | 188 |
| `18FEF217` / IP_MileageInfo | ODO; Odometer; distance | 0/32 | 0.1; 0 | 0..999999.9 | km; 1 | - | 244 |
| `18FEF217` / IP_MileageInfo | Trip; Trip distance; distance | 32/16 | 0.1; 0 | 0..6553.5 | km; 1 | - | 245 |
| `1889EFF3` / B2V_ST7 | B2V_ST7_Gun1DCPosTemp; Charge connector A DC+ temperature; temperature | 0/8 | 1; -40 | -40..215 | degrees C; 0 | 255 | 506 |
| `1889EFF3` / B2V_ST7 | B2V_ST7_Gun1DCNegTemp; Charge connector A DC- temperature; temperature | 8/8 | 1; -40 | -40..215 | degrees C; 0 | 255 | 507 |
| `1889EFF3` / B2V_ST7 | B2V_ST7_Gun2DCPosTemp; Charge connector B DC+ temperature; temperature | 16/8 | 1; -40 | -40..215 | degrees C; 0 | 255 | 508 |
| `1889EFF3` / B2V_ST7 | B2V_ST7_Gun2DCNegTemp; Charge connector B DC- temperature; temperature | 24/8 | 1; -40 | -40..215 | degrees C; 0 | 255 | 509 |

### CAN-05: complete indexed mapping

For both indexed messages, bytes 0-1 are the little-endian starting component
index. Slot index is starting index plus zero-based slot number. Require start
at least 1 and resulting index at most 65535. Invalid index yields null
component index, reserved status, null value, and explicit invalid-index name.

| Exact ID / message | Symbol | bit/len | Scale; offset | min..max | Unit; p | NA | DBC line |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `18C1EFF3` / B2V_Ucell | B2V_Ucell_16 | 16/16 | 0.001; 0 | 0..65.54 | V; 3 | 65535 | 358 |
| `18C1EFF3` / B2V_Ucell | B2V_Ucell_32 | 32/16 | 0.001; 0 | 0..65.54 | V; 3 | 65535 | 359 |
| `18C1EFF3` / B2V_Ucell | B2V_Ucell_48 | 48/16 | 0.001; 0 | 0..65.54 | V; 3 | 65535 | 360 |
| `18C2EFF3` / B2V_Temp | B2V_Temp_16 | 16/8 | 1; -40 | -40..215 | degrees C; 0 | 255 | 364 |
| `18C2EFF3` / B2V_Temp | B2V_Temp_24 | 24/8 | 1; -40 | -40..215 | degrees C; 0 | 255 | 365 |
| `18C2EFF3` / B2V_Temp | B2V_Temp_32 | 32/8 | 1; -40 | -40..215 | degrees C; 0 | 255 | 366 |
| `18C2EFF3` / B2V_Temp | B2V_Temp_40 | 40/8 | 1; -40 | -40..215 | degrees C; 0 | 255 | 367 |
| `18C2EFF3` / B2V_Temp | B2V_Temp_48 | 48/8 | 1; -40 | -40..215 | degrees C; 0 | 255 | 368 |
| `18C2EFF3` / B2V_Temp | B2V_Temp_56 | 56/8 | 1; -40 | -40..215 | degrees C; 0 | 255 | 369 |

Cell display name is `Cell voltage #N`, category `cell`; sensor name is
`Battery sensor temperature #N`, category `temperature`. Index denotes a
dictionary component, not verified sensor placement.

Vidya scalar IDs are `vidya-v1:MESSAGE.SYMBOL`; valid indexed IDs are
`vidya-v1:MESSAGE:INDEX`. Invalid indexed IDs retain the scalar-form slot symbol
plus `:invalid-index`. Each reading adds `decoder`, `signal_id`, `dbc_message`,
`dbc_signal`, `dbc_line`, `dbc_sha256`, and indexed `component_index` where
applicable, with `spn:null`.

Important compatibility examples: summary battery temperature raw `FF` is
215 degrees C under its specified range, while connector/indexed temperature
`FF` is unavailable. Summary cell `FFFF` is 65.535 V under that field's mapping;
indexed cell `FFFF` is unavailable. These are dictionary semantics, not proof
that such values are physically plausible. Duplicate DBC names and contradictory
unimplemented field ranges must not be silently repaired or guessed.

**Basis:** [complete runtime dictionaries](https://github.com/kwatra/obu-jtt808/blob/cfc3a0ca60a0c6fd66da2b034a2409fa5284b283/jtt808_server/can_signals.py#L1-L238),
[Vidya evidence guide](docs/vidya-can-dictionary.md),
[archived dictionary](dbc/vidya/wanghu-v1.0/Vidya_Bus_DBC.dbc),
[Vidya tests](tests/test_vidya_signals.py), [generic signal guide](docs/parsed-can-signals.md).

## 13. Operator interface

### UI-01: shared presentation and honest state

Provide Locations and CAN navigation, a persistent read-only identity, an
accessible skip link/main region, keyboard-operable controls, labelled inputs,
visible focus, responsive desktop/mobile layouts, and an explanation when
JavaScript is unavailable. The established interface is branded Fieldnotes.
Exact source formatting or pixel-for-pixel CSS is not required, but controls,
information, accessibility, viewport behavior, and evidence distinctions are.

Display dates consistently in `Asia/Kolkata`/IST regardless of browser timezone.
Custom datetime-local input is interpreted as IST, round-trip validated for
calendar correctness including milliseconds, and submitted as UTC instants.
Do not let a browser timezone silently change the selected evidence window.

Use text-safe rendering for device labels, errors, registration data, and other
untrusted strings. Synthetic previews MUST have a visible synthetic-data banner.
Optional external tiles MUST retain attribution and disclose that requests go
to the tile provider.

### UI-02: fleet inventory, selection, and contact

Assign `Bus 1`, `Bus 2`, etc. from the full lexically sorted observed inventory.
Labels remain stable when selecting or sorting the same inventory; a newly
observed earlier ID can renumber labels. Preserve the wire/scoped ID for
inspection; ordinals are not fleet registration numbers.

Every observed card has an inline selection checkbox. Select all and Deselect
all are available above the rail. Checked cards sort before unchecked cards;
unchecked cards remain visible and reselectable. Offer bus-label, terminal-ID,
GPS-time, last-contact, and recency sorts in both directions, with deterministic
identity ties and missing values last. Respect reduced motion for reordering.

Selection controls maps, replay, report rows/counts, events, and CAN readings.
No selection clears those outputs without removing inventory. Selecting a bus
must not accidentally mean all buses because an empty ID list conventionally
means all to an API. Retain distinct all/subset/none client state.

Contact is green only for a valid last-arrival age from 0 through 60 seconds
inclusive. A rejected arrival can be green. Future/invalid/missing contact is
not green. Contact proves neither authentication, an active TCP socket,
positioning, motion, nor GPS freshness. Age labels advance locally using the
server snapshot with elapsed monotonic time and distinguish future timestamps.

### UI-03: Locations startup, polling, and errors

Initial state is Live mode, all observed buses selected, last-contact descending
sort, `Last active >3bus` report period, replay restricted to the report period,
and automatic contact refresh enabled every 30 seconds. The API's omitted
window default remains 24 hours; the UI explicitly requests its active preset.
For a one-bus pilot, an empty three-bus active period is expected unless the
operator selects a one-bus or explicit-time period.

Keep live/current contact separate from a frozen report/replay snapshot.
Ordinary contact polls MUST NOT replace an inspected history page, trim,
animation, replay clock, custom-period draft, or manually inspected viewport.
Provide explicit Sync and Update history actions. Local age updates continue
when automatic fetching is paused.

Use a single in-flight request, a 15-second request deadline, and latest-intent
revision handling. Rapid filter changes must eventually render the newest
selection, not an older delayed response. Validate required fleet/activity/
playback response features; missing activity is an error, never a browser-made
fallback period.

On fetch, JSON, or required-contract failure, retain existing evidence but
prominently mark it stale/unconfirmed and permit recovery. Do not show loading
forever, clear an error merely because old data exists, or label old data fresh.

### UI-04: report windows and events

Provide immediate presets active1/2/3, 15 minutes, 1/6/24 hours, 7/30 days,
all retained paginated, and custom IST start/end. Custom windows must be ordered
and at most 31 days; invalid drafts do not issue a request.

The custom period editor has two time handles, editable date/time fields,
last-contact landmarks, a ten-minute activity strip, and an accessible exact
legend. Nearby landmarks cluster visually without losing inspectable identities.
Include unchecked buses' contact landmarks; do not plot malformed or future
contacts as reliable landmarks. Handle dragging changes the draft only;
Apply or Fit commits the period. Keyboard arrows step a minute, page keys an
hour, and Home/End select domain ends. Preserve handle crossing behavior by
moving the opposing endpoint rather than creating an inverted interval.

Activity colors distinguish zero gray (`#a4adb5`), one blue (`#467aab`),
two green (`#26834a`), three purple (`#8a60af`), and four-or-more orange
(`#bc632c`); uncovered time is transparent. The strip's green/two-bus meaning is independent of a card's green/recent
contact meaning. Selected-range fill must not hide the activity evidence.
Hover/pointer, touch-emulated, and keyboard inspection expose bucket counts and
times; missing truncated coverage is not painted as known zero.

History has independent newer/older cursor navigation, pinned time bounds
across paging, full-window counts, page/partial-history labels, and per-report
inspection. Update history resets to the latest page. Applying a report period
resets an all-time replay override to windowed replay.

The Events modal loads on demand, uses selected identities and all retained
time, supports all/accepted/rejected, page sizes 50/100/250/500 (100 default),
refresh/newest/newer/older, and displays only the sanitized log API. None selected
must not request/display the full event log.

### UI-05: live map and replay truthfulness

Live shows each selected bus's latest accepted usable report, possibly stale,
with no historical route lines. Latest invalid/unpositioned fixes remain
inspectable but do not get an older substitute marker.

Playback uses one shared corrected-GPS clock across selected buses, independent
per-bus segments, play/pause, seek, two-endpoint trim, reset, and speeds
10x/60x/300x with 60x default. No fixes disables playback; one instant is an
observation, not an animation. Windowed playback clips corrected GPS inclusively
to the report period in addition to backend receive-time selection.

At an exact observation show its position. Between observations in one segment,
linear coordinate interpolation MAY position the marker; do not interpolate
reported sensor/quality values and present them as observations. Across a gap or
after a segment ends, hold the last observation and label it held. Before the
first observation, outside the selected replay range, or when only a frozen
latest reference exists, show an explicitly distinct **reference only** marker,
not a position asserted at the replay clock. Latest references come from the
frozen history snapshot, not later contact polls.

Singletons are points, not fabricated routes. Clicking a replay marker opens its
source observation rather than a made-up interpolated report. Selected buses
without usable coordinates are explicitly unplaced.

Optional global-gap skipping is on by default: when no selected bus has an
observation across a gap beyond the configured route threshold, move to the next
actual observation and explain the skipped duration. Do not draw through that
gap. Route colors are gray for missing or below 1 km/h, blue 1 to below 20,
teal 20 to below 40, and orange 40 or above; explain reported/inferred speed,
not current-motion certainty. Warning dots are optional.

### UI-06: map fitting and camera state

Whole-range Fit uses usable selected observations received inside the selected
report period and inside replay trim, not latest-only/outside-range references.
Fit uses maximum zoom 16, 5% padding, and nonanimated map changes. If no eligible
anchors exist, leave center/zoom/bounds unchanged with a prominent no-fit notice.
An initial neutral map is not a successful fit.

Preserve shared full-range reference geometry across Live/Playback when
active-only following is disabled. Correct fitting after resize must use actual
map pixel dimensions. Do not let a delayed fetch erase newer manual inspection.
Disable map zoom/fade/marker animation that would undermine deterministic views.

Playback defaults to **Fit only active buses**, visible only in Playback.
For camera eligibility, require an actual loaded usable moving report in the
trailing ten corrected-GPS minutes, inclusive of the replay instant, for a
selected bus. Exclude inferred speed, nonmoving points, future reports, and
reference-only positions. Follow the eligible buses' actual displayed replay
positions; other selected buses remain inspectable even if off-screen.
Respect period/trim boundaries and explicitly label loaded-history limitations.

Seek/trim/selection changes update the active fit immediately. During animation,
throttle camera fitting to at most five updates per second, with the final
instant still fitted. Expired activity stops contributing. Empty activity leaves
the camera unchanged. Unchecking restores whole-selected-range fitting; Live
retains its independent current-report semantics.

### UI-07: inspection and diagnostics

Keep bus rail and map directly visible, with secondary protocol/event/diagnostic
details initially closed. Current report inspection is a snapshot at opening;
close/reopen for newer data. Inspect location coordinates, reported motion,
ACC/positioned flags, route/source, receive/GPS clocks, offset interpretation,
satellite/signal/supply-voltage evidence, alarm/status words and active bit
positions, extension inventory, and all quality flags.

Diagnostics distinguish application readiness, current-process connections,
retained accepted/rejected arrivals, logical reports, duplicate/conflict counts,
and window totals. Do not infer parking from zero speed, health from voltage,
firmware timezone from IST display, or live ingestion from HTTPS readiness.

### UI-CAN-01: controls and request lifecycle

CAN starts with `vidya-v1`, all arrivals, all buses, active3 period,
automatic update every 10 seconds, latest-recorded-history reading mode, and raw
details collapsed. `?decoder=j1939` explicitly chooses the generic dictionary.
Use the same fleet selection/contact/sorting and custom IST-period semantics.
Active periods are still location movement, never CAN speed.

Dictionary/outcome/window/selection changes reset incompatible data and cursors.
Use single-flight requests, a 15-second deadline, generation-based stale-response
discarding, response-shape/numeric bounds validation, and explicit retained-data
errors. Hidden pages do not auto-poll. Choosing an upload or older page pauses
automatic updates; Latest returns to current data.

Reading modes are latest recorded in scanned history, latest per independent
signal in the loaded raw page, and selected upload. Never carry an older-page
reading into a new page without its history scope/provenance. Last occurrence in
the newest selected upload wins even when unavailable.

History scanning is independent of raw paging. Automatically scan at most ten
pages while in history mode; allow explicit older scanning. Reset on a fresh
history cursor. Deduplicate plot points by raw ID/record index within the signal
stream, and do not add a page's scanned count twice. Retain at most 50,000 plot
samples and show partial/limit/end-of-selection status. Do not silently scan the
entire database or imply complete history after a cap.

### UI-CAN-02: readings, plots, and raw inspector

Group reading cards by bus and category. Show unit, status, exact dictionary
provenance, CAN source/channel/ID, raw arrival/record, and receipt time. A reading
older than 300 seconds, more than 60 seconds into the future, or from a failed
refresh is visibly stale/clock-suspect. Retained rejection status remains visible.
Absent SOC/RPM/temperature categories are explicitly Not decoded; no substitute
dictionary, invented zero, or older value fills them.

Plots group the same metric/unit across bus-colored but independent source
streams. Use server receipt time in IST. Break lines on a nonnumeric reading,
a gap greater than five minutes, or a change in original accepted/rejected
state. Rejected lines are dashed; single points remain visible. Do not connect
different channels/ECUs/components. Label sample count, numeric/nonnumeric
count, rejected count, sources, partial coverage, and dictionary uncertainty.

Offer metric filtering, bus/source legends, pointer inspection, a keyboard
sample slider, and an independent source picker. Inspector returns actual sample
value/status, receipt time, bus/source, accepted/rejected state, arrival ID, and
record index. No numeric samples yields an honest empty-numeric plot, not a
zero-valued trace. Narrow screens may scroll the plot, not overflow the page.

The raw inspector shows original acceptance and re-decode outcome, the five
uninterpreted clock bytes, record count, full word/ID, channel/flags/mismatch,
eight payload bytes, and selected-dictionary interpretation. An invalid or
undecodable upload is explicit. A local case-insensitive substring ID filter
accepts up to eight hex digits with optional `0x`; it filters the selected
upload without a server refetch. Invalid filters show an error/no matching rows.

**Basis:** [Locations source](https://github.com/kwatra/obu-jtt808/blob/cfc3a0ca60a0c6fd66da2b034a2409fa5284b283/jtt808_server/dashboard_assets/dashboard.js#L1-L1475),
[CAN source](https://github.com/kwatra/obu-jtt808/blob/cfc3a0ca60a0c6fd66da2b034a2409fa5284b283/jtt808_server/dashboard_assets/can.js#L1-L842),
[UI regression contract](docs/dashboard-ui-test-migration.md),
[active-fit tests](tests/test_dashboard_active_fit.py).

## 14. Simulator

### SIM-01: configuration and entry points

Provide `python -m jtt808_simulator` and installed `jtt808-simulator`.
JSON defaults to `config/simulator.json`; top-level objects are `server`,
`tls`, `terminal`, `traffic`, plus `log_level`. Reject unknown keys at every
configuration level and nonobject sections.

| JSON field | Default |
| --- | --- |
| `server.host` | `127.0.0.1` |
| `server.port` | `6807` |
| `server.transport` | `plain` |
| `server.connect_timeout_seconds` | `10.0` |
| `server.response_timeout_seconds` | `10.0` |
| `tls.ca_file` | null |
| `tls.server_hostname` | null |
| `tls.client_certificate_file` | null |
| `tls.client_key_file` | null |
| `tls.minimum_version` | `TLSv1.2` |
| `tls.insecure_skip_verify` | false |
| `terminal.terminal_id` | `000000000001` |
| `terminal.edition` | `legacy` |
| `terminal.protocol_version` | 1 |
| `terminal.province`, `terminal.city` | 0, 0 |
| `terminal.manufacturer` | `SIM01` |
| `terminal.model` | `CODEX-JTT808-SIM` |
| `terminal.hardware_id` | `SIM0001` |
| `terminal.plate_colour` | 0 |
| `terminal.plate` | `TEST-BUS-1` |
| `traffic.location_source` | `synthetic` |
| `traffic.location_count` | 5 |
| `traffic.continuous` | false |
| `traffic.location_interval_seconds` | 1.0 |
| `traffic.heartbeat_interval_seconds` | 30.0 |
| `traffic.sessions` | 1 |
| `traffic.reconnect_delay_seconds` | 1.0 |
| `traffic.replay_each_location` | 0 |
| `traffic.start_time` | null, session start |
| `traffic.timestamp_step_seconds` | 30 |
| `traffic.latitude`, `traffic.longitude` | 12.9716, 77.5946 |
| `traffic.latitude_step`, `traffic.longitude_step` | 0.0001, 0.0001 |
| `traffic.altitude_m` | 920 |
| `traffic.speed_kph` | 36.0 |
| `traffic.direction_degrees` | 90 |
| `traffic.mileage_km` | 100.0 |
| `traffic.satellite_count` | 8 |
| `traffic.signal_strength` | 31 |
| `traffic.supply_voltage_v` | 24.8 |
| `traffic.include_chemito_extensions` | true |
| `traffic.capture_path` | null |
| `traffic.capture_limit` | 0, unlimited eligible bodies |
| `log_level` | `INFO` |

CLI options are `--config`, endpoint overrides `--host`, `--port`,
`--transport`, `--check-config` to validate and exit without connecting, and
paired `--start-location LAT,LON` / `--end-location LAT,LON`.
The paired-route override forces exactly ten synthetic points including both
ends, one finite session, and no duplicate replay, while retaining other
configured traffic settings. Reject one endpoint without the other.

Validation requires nonempty host, port 1-65535, plain/tls transport, positive
connection/response timeouts, legacy/2019 edition and corresponding exact
12/20-digit terminal, byte/word-sized protocol fields, and Latin-1 text within
registration widths. For TLS, require configured CA unless explicit insecure
test mode, supported minimum version, and paired client certificate/key.
Insecure mode must warn and is only for disposable test use.

Require synthetic/capture source and capture path for capture mode. Counts,
capture limit, intervals, duplicate count, reconnect delay, and timestamp step
are nonnegative; sessions positive; finite traffic count positive. Start time
must include timezone. Coordinates are bounded to valid latitude/longitude;
route endpoints must also be finite. Altitude 0-65535, speed/voltage 0-6553.5,
mileage 0-429496729.5, direction 0-359, and satellite/signal bytes 0-255.
Fail explicitly if advancing synthetic coordinates leaves valid bounds.

### SIM-02: session and response behavior

Each session connects, registers, checks a successful registration response with
nonempty issued code, authenticates with that code, sends an initial heartbeat,
then scheduled heartbeats/locations, and disconnects. Run the configured number
of reconnect sessions with the configured delay; this is not automatic retry of
a failed session. Continuous traffic runs until interrupted.

Terminal serial starts at 1, wraps at 16 bits, and continues across sessions.
Wait for and validate expected platform ID, terminal, framing/checksum/envelope,
response body size, referenced request serial/message ID, and success result.
Use a response deframer bounded at 4096 bytes and junk at 1024. Explicitly fail
on socket close, timeout, invalid framing, malformed response, wrong identity/
reference, or platform rejection. A response wait timeout bounds individual
reads, not a promised independent overall deadline against endless partial data.

Verified TLS validates the certificate against the configured CA and hostname,
with optional server-name override and client certificate/key. Never emit
the returned registration secret in summaries.

Output completion status and counters `sessions_completed`, `registrations`,
`authentications`, `heartbeats`, `locations`, `replayed_locations`,
`acknowledgements`. Configuration errors exit 2, simulation failure 1,
interruption 130; completed finite runs report complete.

### SIM-03: synthetic and capture traffic

Generate alarm zero, ACC+positioned status plus hemisphere bits, rounded absolute
millionth-degree coordinates, rounded tenths speed, fixed configured altitude/
direction, and UTC-converted BCD timestamps separated by timestamp step.
Actual send interval and encoded timestamp step are independent.

With Chemito extensions enabled, emit in order:

```text
01 mileage U32, 03 speed U16, 25 zero U32, 30 signal U8, 31 satellites U8,
14 zero U32, 15 zero U32, 17 zero U16, 18 zero U16, 16 zero U32,
1A byte 01, 24 zero U32, 28 byte 00, 41 bytes 00 7E,
42 voltage U16, 43 zero U16, 50 zero U16
```

Mileage raw value is `round((configured_mileage + index*speed/120)*10)`;
voltage is rounded configured volts times ten. The mileage formula is a
generator compatibility behavior, not an independently integrated distance
model for every timestamp step. Extension `41` deliberately exercises escaping.

Duplicate replay resends the identical location body with a new serial.
A fixed start time enables repeatable cross-session deduplication; without it,
each synthetic session starts with a fresh clock.

Capture mode reads an operator-supplied file or sorted directory `*.Log` files
as Latin-1. Accept only whole even-length hex lines framed by `7E`, passing
envelope validation, with ID `0x0200` and encryption zero; extract body bytes,
optionally cap their count, and cycle them for the requested sends.
Do not replay captured terminal identities, authentication, or whole sessions.
The loader does not itself fully validate location bodies or independently
exclude subpackaged headers; the newly built upload remains subject to server
validation. No eligible bodies is an explicit failure.

No standalone CAN-traffic generator is part of this simulator; CAN fixtures
belong to protocol/API tests.

**Basis:** [simulator configuration](https://github.com/kwatra/obu-jtt808/blob/cfc3a0ca60a0c6fd66da2b034a2409fa5284b283/jtt808_simulator/config.py#L1-L275),
[client/session/generators](https://github.com/kwatra/obu-jtt808/blob/cfc3a0ca60a0c6fd66da2b034a2409fa5284b283/jtt808_simulator/client.py#L1-L462),
[simulator CLI](jtt808_simulator/cli.py), [simulator tests](tests/test_simulator.py),
[operator guide](docs/simulator.md).

## 15. Dynamic source-IP whitelisting

### ROT-01: operating model and entry point

**Operator clarification for this project:** buses currently use dynamic IPs;
whitelisting is performed when running the dashboard pilot. Traffic silence
between those windows is acceptable and is not by itself an ingest fault.

Whitelisting MUST reconcile **both** the Lightsail firewall and the application's
per-device source restrictions. Opening only one layer does not admit traffic.
This workflow is separate from provisioning and dashboard overlays.

Provide `deploy\aws\rotate-source-ips.ps1` with:

| Option | Contract |
| --- | --- |
| `-WindowMinutes` | Default 5, range 1-15 |
| `-StaleDays` | Default 5, range 1-3650 |
| `-Settings` | Private settings, default `.state\source-rotation\settings.json` beside the entry point |
| `-TerminalId` | Optional array limiting known-terminal admission scope |
| `-AllowUnknownTerminals` | Explicit temporary test-enrollment mode |
| `-Execute` | Explicit mutation rather than planning |
| `-Yes` | Noninteractive acknowledgement of the authorized execution |
| `-Recover RUN_ID` | Recover a prior recognized journalled run; string, not a boolean switch |

The Python controller provides equivalent orchestration through `--settings`,
`--window-minutes`, `--stale-days`, repeatable `--terminal-id`,
`--allow-unknown-terminals`, `--execute`, `--yes`, and `--recover RUN_ID`.
Internal bootstrap-guard/window/run-ID modes support watchdog ownership; they
are not alternative operator admission paths. Default planning is
read-only with respect to cloud/application state, but it still queries AWS
identity/firewall and the controller's public IP. It must not SSH, export signing
credentials, or mutate the firewall merely to display a plan. Local settings
inspection is different from invoking a networked plan.

**Five minutes is the public discovery duration, not the lifetime of admitted
known-device addresses.** Known source addresses accumulate in the restricted
final allow-list until a later approved run conservatively prunes them. There is
no automatic recurring background discovery service.

### ROT-02: target and baseline admission

Require reviewed settings pinning AWS profile/account/Region, exact instance ARN,
running state, static-IP resource/attachment and public IPv4, SSH user/key/trust,
running release/source/manifest, and full reviewed firewall. Read these live
again each run; do not reuse a historical restore payload as current truth.

The supported rotation target is the reviewed Lightsail pilot in `ap-south-1`.
Do not generalize a different account/resource merely because the IP matches.
SSH uses a pinned known-hosts SHA-256, strict Ed25519 host checking, batch mode,
explicit identity, bounded connect/keepalive, and no implicit global trust.
Private key and trust files stay outside the repository.

Admit only the expected complete firewall shape: TCP22 approved IPv4 /32 admin
sources plus `lightsail-connect`, TCP443 public IPv4, and optional TCP6807
restricted public IPv4 /32 sources. No unrelated ports, ranges, IPv6 exposure,
or source aliases. The source-rotation profile may begin with no 6807 rule.
Bound final admitted ingest sources to 50.

Verify the running service's actual release parser/configuration, identity,
process ID, boot identity, plain6807/TLS-disabled profile, management binding,
authentication requirement, and expected database/registry/environment paths.
The VM guardian must use parser/config code from the **verified deployed
release**, not an unreleased local version.

### ROT-03: independent protection and bounded discovery

Before temporary controller SSH exposure, capture a fresh baseline (at most
900 seconds old) and arm an independent Windows watchdog, default 720 seconds,
bound to process creation identity and owned /32 change. Establish guarded
control-channel handoff, restore bootstrap SSH, and retire that watchdog before
the VM guardian becomes responsible for reopening/closing discovery.

On the VM create a root-only isolated work area and fresh verified encrypted
SQLite/protected-configuration backup before admissions. Record raw-ID high
water, schema digest, registry digest/metadata, protected-file baseline, and
target/runtime pins.

Arm independent cloud-side guardian restoration before opening public TCP6807.
Discovery deadline is fixed at the approved 1-15 minutes and cannot be extended
by renewals. A 120-second lease renews approximately every 20 seconds; candidate
polling is approximately every two seconds. Use boot identity and monotonic
time to prevent stale/restarted ownership.

Bound request input before acquiring guardian locks. Candidate scans use at most
500 rows, raw candidates at most 4096 bytes, and an eight-second managed scan
budget. Admission has an 18-second budget including six seconds reserved for
rollback. Every path must remain bounded enough that cleanup can run.

### ROT-04: known-device evidence and admission

For an enabled in-scope known terminal with a nondefault configured secret and
existing source restrictions, require **two distinct new retained authentication
arrivals** from the same candidate public unicast IPv4 /32. Independently verify
frame/checksum/header/body identity, exact configured secret, no encryption/
subpackages, and no connection-identity-change evidence.

An arrival can have been rejected because the candidate source is not yet
allowed; that alone does not invalidate exact-secret evidence. Never qualify
from a body parsed without its raw envelope, an old pre-window row, or a wrong
secret. Skip unrestricted records and the example secret `123456`.

Two retransmissions count as two arrivals; this is not independent
cryptographic proof of a physical device. Replayable secrets, shared IP/NAT,
shared credentials, and a hostile peer with the code remain limitations.
Bound candidates to five per terminal, 50 total, at most eight admissions per
tick. The VM rechecks evidence itself before mutation.

Persist a signed final/conservative restoration target **before** enabling a
new registry source. Append only necessary CIDRs; preserve other records,
secrets, metadata, and permissions. Validate as the running service identity,
atomically replace with durable intent, send SIGHUP, and verify an increased
reload metric on the same PID. Failures require explicit rollback/recovery,
not a success-shaped fallback.

If a candidate is already registry-allowed, it may still qualify for firewall
readmission without a registry rewrite/reload. Recovery uses recorded old/new
digests and compare-and-swap checks; refuse to overwrite unrelated drift.

### ROT-05: conservative pruning

Prune stale **firewall** sources using the latest accepted valid raw-arrival
receive times across all enabled terminals, not GPS time, the dashboard's
selected terminal, or only the current discovery scope.

Remove only sources confidently strictly older than the configured age.
Retain exact-boundary, recent shared-source, current-run, malformed/naive/future,
or otherwise uncertain observations. Keep old registry restriction anchors;
an empty registry source list would permit all peers.

Pruning is provisional. Recheck immediately before and after cloud closure.
Newly active, connected, or uncertain peers trigger the signed conservative
whitelist with `pruning_deferred`. Do not trade a speculative cleanup for a
known-device outage.

### ROT-06: signing, closure, and recovery

The AWS secret signing key stays on the controller. Give the VM only narrow
SigV4-signed fixed requests for the exact target's read/put operations and approved
opening/final/conservative rule bodies; include session token in signed headers.
Do not upload general AWS credentials or an arbitrary AWS-operation capability.

Require fresh bundles (under 30 seconds old, bounded future skew up to five
seconds), adequate underlying credential lifetime, and individual request
validity bounded to 240 seconds. Treat stored signed requests as sensitive,
root-only capabilities.

On deadline, lease loss, failure, or normal completion: restore the complete
restricted firewall and read it back; drop denied established6807 peers; revoke
temporary test identities; record evidence; remove owned temporary SSH access;
retire the guardian; purge signed capabilities. Closing a firewall rule alone
does not necessarily terminate an established TCP connection.

Distinguish `firewall_closed` from fully `closed`. Failure to save final evidence
must not prevent attempted safety cleanup, but must produce an explicit
incomplete-evidence result. Successful cloud restoration does not prove registry
revocation, socket cleanup, or host-side retirement.

A prior unclosed guardian blocks a new run. Controller recovery accepts only
recognized journalled firewall states and refuses unrelated drift. Preserve
private run/settings/plan/status/final-receipt/next-settings artifacts for
reconciliation; do not guess that an interrupted action never ran.

There is no absolute cleanup guarantee through VM failure, AWS outage,
unreachable network, or expired signing authority. Surface the exact unverified
state and manual recovery requirement.

### ROT-07: temporary unknown-terminal mode

Unknown enrollment requires the explicit option and cannot be combined with a
known-terminal scope. Require two matching valid registration arrivals for the
same unknown terminal/source, not authentication alone. Never replace an
existing or disabled registry entry.

Create a random 32-hex-character test secret in a root-owned/service-group
readable 0640 file. Only add temporary restricted test records. The terminal
must retry registration to obtain the code and then pass ordinary authentication.
Keep sources out of the final known-device firewall whitelist.

At release/expiry revoke the exact owned records/secret files and affected
connections without damaging unrelated edits. Retained test arrivals/locations
remain evidence and unverified identities; revocation is not permission to
delete them. Known-device controls and regulatory boundaries remain unchanged.

**Basis:** [entry point](deploy/aws/rotate-source-ips.ps1),
[controller](https://github.com/kwatra/obu-jtt808/blob/cfc3a0ca60a0c6fd66da2b034a2409fa5284b283/deploy/aws/source_rotation/controller.py#L1-L170),
[contract](deploy/aws/source_rotation/contract.py),
[registry admission](deploy/aws/source_rotation/registry.py),
[guardian](deploy/aws/source_rotation/remote.py),
[signing](deploy/aws/source_rotation/signing.py),
[automation guide](docs/source-ip-automation.md),
[operator workflow](docs/bus-source-ip-rotation.md).

## 16. Packaging, provisioning, and existing-pilot maintenance

### OPS-01: runtime and container packaging

The server and simulator require Python 3.11 or newer and no third-party runtime
Python libraries. Package both command-line entry points and all dashboard assets.
The baseline package is `obu-jtt808` version `0.1.0`. Preserve the appropriate
proprietary project license and the vendored Leaflet license/attribution.

The container profile uses Python 3.13 slim, unbuffered output, no bytecode
writes, a nonroot `jtt808` account, `/app` working directory, durable `/app/data`,
and server default entry point. Expose ingest6807/TLS6808/management9108 as
container ports; exposure metadata does not itself authorize public access.

Compose runs the server restart-unless-stopped with `.env`, read-only registry/
cert mounts, a persistent named data volume, read-only root filesystem,
32-MiB temporary `/tmp`, all capabilities dropped, and no-new-privileges.
Publish management only on host loopback. Health polls readiness every15s,
timeout3s, three retries, ten-second start period.

The optional `simulator` Compose profile waits for healthy server, targets service
name `jtt808` on plain6807 by default, reads simulator/cert mounts, uses
16-MiB temporary `/tmp`, equivalent privilege restrictions, and no restart.
The baseline Compose file does not publish a dashboard port.

### OPS-02: initial Lightsail provisioning

Initial provisioning is **simulator-first setup**, not a live-pilot update.
Require PowerShell7+, AWS CLIv2, OpenSSH/scp/key tooling, Git, and Python when
running smoke tests. `provision.ps1` options/defaults are:

| Option | Default / behavior |
| --- | --- |
| `AwsProfile` | `obu-pilot` |
| `Region` | `ap-south-1` |
| `InstanceName` | `obu-jtt808-pilot` |
| `TerminalId` | `000000000001`, legacy 12 digits for this bootstrap |
| `SourceCidr` | Approved simulator/client source; derive/confirm when omitted |
| `BlueprintId`, `BundleId` | Explicit or discovered supported Linux blueprint/bundle |
| `SnapshotTimeUtc` | `20:00` |
| `SshKeyPath` | Operator key or managed bootstrap key path |
| `AllowBrowserSsh` | true |
| `EnableTestTls` | Off unless selected |
| `EnableDashboard` | Off unless selected |
| `DashboardDomain` | Configured name or static IP |
| `DashboardUsername` | `operator` |
| `DashboardPasswordHashPath` | Private precomputed password hash |
| `SkipAutomaticSnapshots` | Opt out of configured snapshots |
| `SkipSmokeTest` | Opt out explicitly, not a passing smoke result |

The tool can create paid VM/static-IP/key/snapshot resources, configure the
complete firewall, transfer a committed source archive, install/start service,
and run dedicated simulator smoke traffic. Require authorization for those
mutations. It deploys **committed HEAD only**, excluding dirty application
changes and warning about them; never imply uncommitted files were installed.
Generated deployment state remains ignored.

Firewall construction admits only approved SSH/ingest sources and explicitly
selected TLS6808/dashboard443. No public80,9108,9110. It replaces the complete
rule set, so rerunning against an existing bus instance can remove accumulated
source entries. Never use it as a dashboard/IP-rotation shortcut.

The cloud-init artifact is a bash bootstrap despite its `.yaml` filename.
It installs prerequisites, not embedded credentials.

### OPS-03: initial remote service and public dashboard

Remote installation creates a nonroot `obu-jtt808` service identity,
root-controlled versioned release directories, a current-release symlink,
protected `/etc/obu-jtt808` configuration, and durable service data. Create
initial registry/auth secret only if absent. Validate configuration/migration
before claiming ready.

**Destructive compatibility:** the generic installer rewrites `server.env` and
systemd configuration. It is not an in-place preservation overlay. Optional
self-signed test TLS is short-lived (30 days) and tied to the test target, not
production OBU TLS evidence.

When enabled, dashboard remains loopback9110 behind Caddy authenticated HTTPS443.
Require Caddy at least2.11.4 for the supported IP-certificate setup. Use HTTPS
certificate management, including ACME short-lived profile for an IP endpoint,
HTTP Basic authentication with a private password hash, no HTTP redirect
listener on80, Caddy admin loopback2019, and configured SNI.

Proxy Host becomes loopback9110 and Authorization is stripped upstream.
Set HSTS one year, noindex/nofollow, and hide server-identification header.
Verify unauthenticated HTTPS challenges with401 and authenticated content
separately. A successful401 only proves TLS/auth gating, not full UI/ingest.

### OPS-04: private maintenance settings and command surfaces

Existing-pilot tools use exact schema-version1 JSON fields:

```text
schemaVersion, reviewed, profile, region, account, instance,
staticIpResource, instanceArn, ip, sshUser, keyPath,
knownHostsPath, knownHostsSha256, browserPath,
expectedPrevious{release,sourceCommit,manifestSha256}, reviewedFirewall
```

Require `reviewed:true`, no unknown fields, account12digits, a Lightsail ARN
matching account/Region/instance identity, IPv4 target, full40-hex source pins,
64-hex hashes, and previous release matching
`/opt/obu-jtt808/releases/live-<source>-<UTCtimestamp>`.
Resolve relative local paths beside settings, expand supported environment/home
notation, and keep SSH key/trust outside the repo. An unreviewed example must
fail rather than accidentally target production.

Dashboard maintenance requires exactly TCP22/443/6807 in the reviewed baseline,
with approved /32 SSH/ingest sources and the expected public HTTPS/SSH alias
shape. Source rotation's no-ingest-rule exception is not a generic overlay
exception. Safety assertions require ordinary Python; reject `-O`/
`PYTHONOPTIMIZE` operation.

| Tool | Observable responsibility / principal controls |
| --- | --- |
| `settings.py` | Load strict private settings, permission and browser discovery support |
| `cloud_guard.py` | `capture`, `check`, `open`, `restore`, `public`, `watchdog`, `status`, `retire`; bounded seconds/run ownership |
| `inspect_window.py` | Fresh release/runtime/firewall inspection through an owned SSH window; optional recovery-status readback |
| `package_release.py` | Frozen commit plus required reviewed `--base`, local bounded archive/spec |
| `deploy_window.py` | Commit, `--prepare`, watchdog run, optional explicitly approved quiet-fleet/recovery work |
| `can_deploy.py` | Commit/base/feature-base, prepare or local-only prepare, explicit ancestor specs, historical-data mode where admitted |
| `source_identity_deploy.py` | Frozen three-file identity overlay and ancestry validation |
| `vidya_deploy.py` | Frozen four-file Vidya overlay using the shared bounded CAN deployment machinery |
| `remote_release.py` | `inspect`, `stage`, `activate`, `verify`, `finalize`, `recovery-status`, exact work/spec/archive/profile |
| `verify_main.py` | Base/commit, explicit network readback of every added/modified file from main |

Shared flags distinguish `--allow-network` from `--authorize-change`;
`--settings` supplies private input and a `--window`/run identifier owns an
immutable32-hex baseline. Prepare/local-only/inspect are not interchangeable:
application read-only inspection can still need an authorized temporary cloud
SSH firewall mutation. Help/plan availability is not blanket permission.

### OPS-05: immutable bounded release profiles

Package immutable source bytes with reproducible LF-normalized release inputs,
archive/spec hashes, and full source pins. Require reviewed base ancestry and
readback from main; verify every runtime-changed file, not only a representative
file. A no-runtime-change package must not invent a deployment.

The ordinary dashboard profile is limited to:
`jtt808_server/dashboard.py` and assets `dashboard.js`, `dashboard.css`,
`index.html`. CAN profiles have explicit admission sets:

| Profile | Admitted runtime files |
| --- | --- |
| `can-ingest-v1` | protocol.py, service.py, dashboard.py; can.html/js/css; additive navigation in index.html/dashboard.css |
| `can-signals-v1` | New can_signals.py, dashboard.py, can.html/js/css |
| `can-plots-v1` | dashboard.py, can.html/js/css |
| `source-identity-v1` | storage.py, dashboard.py, can.js |
| `vidya-dbc-v1` | can_signals.py, dashboard.py, can.html, can.js |

Python filenames in the table are under `jtt808_server`; assets under its
`dashboard_assets`. Preserve prior deployed map JavaScript/navigation where
the profile does not admit their change. Initial navigation must be purely
additive and reconstructable. Later overlays reconstruct composite deployed
assets from explicit ancestor specs, maximum chain16, not from an assumption
that the live tree equals latest Git.

Pin orchestration helpers, tests, package contents, source/base/feature-base,
previous release and manifest, and served bytes. Refuse uncommitted execution,
unexpected files, changed main, mismatched ancestry, or preserved-tree drift.
Source identity and Vidya profiles additionally require the corresponding
identity/revocation safety checks; historical-data mode is not a bypass.

### OPS-06: preflight, backups, activation, and rollback

Read current target, full firewall, release symlink, manifest, service identity/
environment, protected-file hashes, old-release tree, readiness, database schema/
high-water/data evidence, and disk headroom before mutation.
Take fresh SQLite online backup and protected-config archive.

Backup files are encrypted with OpenSSL AES-256-CBC, PBKDF2 200000 iterations,
SHA-256 derivation, root-only key0600/work0700. Verify by decrypting and byte/
integrity comparison, SQLite integrity check, and protected tar metadata/
ownership; remove named plaintext temporary artifacts. Do not call encryption
alone a tested restore or off-host disaster recovery.

Clone the previous release and replace only admitted files. Compile/validate
candidate Python, preserve protected configuration/database/old release, and
record archive/source/derivation hashes in a manifest. Atomically switch current
symlink and restart under an independent480-second systemd rollback timer.
The separate controller SSH guard defaults720 seconds.

Before finalization verify readiness, intended served-asset hashes, browser
behavior using fetched **static assets with synthetic data**, schema stability,
old-row preservation (including full row comparison), protected-file and old-tree
immutability, and required traffic/profile evidence.
Do not export live API payloads merely to run browser fixtures.

Use a durable fsynced finalized marker before disarming rollback. A disconnected
controller can read back activation/finalization/rollback state; it must not infer
success from a lost connection. Rollback switches the application release,
preserves database/raw evidence, restores owned firewall state, and leaves
clear recovery evidence.

### OPS-07: traffic evidence and quiet-fleet exception

Profiles requiring active CAN/approved-device traffic must verify the relevant
known terminal/message classes before and after activation. Historical numeric
verification is allowed only in the explicitly admitted signal/plot mode and
must be called historical, not live continuity.

A separately approved quiet-fleet observation can pass preservation/UI checks
only when the pre/post observation shows **no arrivals**. If traffic arrives but
fails acceptance, that is not quiet. Record `ingest continuity unverified` with
the interval; readiness/HTTPS/browser success cannot substitute for traffic.

Before Vidya deployment, verify source-rotation services are retired rather
than racing a live discovery/revocation transaction.

### OPS-08: publication and durable evidence

Keep one coherent, reasoned commit per completed unit, with the required
Copilot co-author trailer when applicable. Publication needs the authorized
workflow; do not rewrite published history or include private/generated state.

Main-readback verification compares **every** added/modified file's bytes using
GitHub `ref=main`, confirms main before and after remains the expected commit,
and emits a receipt. Reject unhandled rename/deletion cases rather than
silently omitting them. A successful push alone, or one verified Markdown file
without its companion test, is insufficient delivery evidence.

**Basis:** [Dockerfile](Dockerfile), [Compose](compose.yaml),
[provisioner](deploy/aws/provision.ps1), [installer](deploy/aws/remote-install.sh),
[settings](deploy/aws/dashboard/settings.py),
[profile admission source](https://github.com/kwatra/obu-jtt808/blob/cfc3a0ca60a0c6fd66da2b034a2409fa5284b283/deploy/aws/dashboard/can_release.py#L1-L194),
[remote release](deploy/aws/dashboard/remote_release.py),
[main readback](deploy/aws/dashboard/verify_main.py),
[deployment guide](docs/dashboard-deployment.md),
[AWS guide](docs/aws-lightsail-deployment.md).

## 17. Physical pilot and regulatory continuity

### PILOT-01: go/no-go

Before touching an OBU, record bus registration, wire terminal, SIM/operator,
exact firmware, full destinations/APN, named vendor/operator contacts,
rollback owner, and window. Obtain written confirmation of a free separate
operational slot, compatible Chemito JT/T channel, TLS details if proposed,
SIM IP/URL restrictions, and complete-destination read-back command.

No complete baseline means no change. Confirm the bus is current on regulatory/
state and vendor portals and retain timestamped references. Record exact
rollback and prior slot value, deployment/source version, and verified database
backup. Stop for regulatory silence, repeated registration failure, unexpected
volume/identity, or inability to read back destinations.

### PILOT-02: approved execution

Validate server/configuration/migration, protected management exposure, and
dedicated plain/TLS simulator flow before bus exposure. Remove temporary
simulator identity when preparing the approved physical-device policy.
Add only the confirmed empty operational destination. Read back the full list
and compare every pre-existing destination byte for byte.

Observe registration response, authentication, heartbeats/locations, and
independently confirm continuing regulatory delivery. If regulatory visibility
stops, rollback immediately rather than continue pilot debugging.

Observe at least a complete operating day, preferably including normal service,
depot/off period, a safe coverage gap, and reconnect. Monitor authentication/
rejection/duplicate/conflict metrics, connections/timeouts, disk/WAL growth,
backup/restart behavior, body-clock freshness with its known uncertainty, and
regulatory visibility. Duplicates after correct ACKs are firmware evidence,
not a reason to weaken deduplication identity.

### PILOT-03: evidence and rollback

Retain approvals, before/after configurations, rollback commands, source/image/
release hashes, redacted settings, certificate fingerprints/validity (not keys),
startup/session/reconnect/shutdown logs, raw DB backup/checksum, metric snapshots,
regulatory portal references, and unresolved vendor-field interpretations.
Keep live payloads and credentials private.

Rollback only the added slot or its recorded previous value; verify the entire
configuration and regulatory feed, close pilot exposure, and stop service only
after the OBU no longer points to it. Preserve evidence under retention policy.
Do not expand the pilot until results, regulatory continuity, rollback evidence,
and outstanding issues have been reviewed.

**Basis:** [one-bus safety and evidence procedure](docs/pilot-runbook.md).

## 18. Developer tools and test infrastructure

### DEV-01: local synthetic preview

`python -m tools.preview_dashboard --port 9111` runs the real read-only dashboard
over disposable synthetic SQLite, loopback only, with no OBU ingest listener,
AWS operation, or physical bus. Seed four synthetic identities: three with
location history and one rejection-only heartbeat; refresh two moving examples
approximately every ten seconds. Clean up owned temporary state on exit.

For visual UI review, use `--map-tiles` unless an offline/no-external view is
explicitly requested. Keep synthetic banner and OpenStreetMap attribution
visible, and verify actual browser tile loads, not just an enabled API flag.
If tiles fail, report missing basemap rather than call a grid-only map complete.
This preference authorizes only synthetic preview disclosure of browser IP/map
area, not external live-vehicle locations or changing production defaults.

### DEV-02: offline Markdown link checker

`node tools\check_doc_links.js` checks tracked and new nonignored Markdown
under the repository. Resolve inline local file, image, and heading links,
including GitHub-style duplicate heading anchors and explicit HTML IDs.
Skip fenced/inline-code links and external URLs. Reject local paths escaping
the repository. Do not fetch external resources.

Report Markdown-file count, checked local-link count, and errors. Exit0 for
success,1 for invalid links,2 for invocation/internal failure. Reference-style
links and arbitrary HTML links are outside this checker's promised scope.

### DEV-03: test environments

Runtime remains standard-library only. TLS tests may use
`cryptography>=44,<51` to generate disposable test PKI, never production keys.
The normal Python suite is `python -m unittest discover -s tests -v`.
Optional historical capture tests require operator-supplied sanitized input via
`JTT808_REFERENCE_CAPTURE_DIR`; absent input is an expected explicit skip.

Browser tests require Node22+ and an installed Chromium-family browser
(Edge/Chrome/Chromium), optionally selected with `JTT808_TEST_BROWSER`.
Do not download a browser/npm dependency merely to run the existing harness.
CDP connections are loopback, commands have15-second bounds, profiles are
temporary, and failures retain bounded lifecycle/network/browser diagnostics.

Maintain distinct layers: pure protocol/storage/config tests; real socket
plain/TLS/mTLS simulator tests; real read-only SQLite/HTTP/privacy tests;
controlled DOM/timer/network/controller tests; independent real
Chromium/Leaflet geometry tests; and offline cloud/controller/guardian mocks.
Mocks and synthetic browser tests are not AWS, physical-phone, Safari/Firefox,
or real-bus proof.

Timezone suites exercise UTC, India, and other positive/negative browser
timezones. Geometry checks compare zoom, center, and all four bounds against
an independent map at identical pixel dimensions, with `1e-8`-degree tolerance.
Retain delayed-response/race scenarios rather than relaxing them to pass.

### DEV-04: repository hygiene

Ignore local environments/caches, `.env`, live device/simulator configuration,
certificates/private keys, capture/log files, SQLite/WAL files, deployment state,
private operator settings/trust, release/evidence archives, and browser profiles.
Keep sanitized examples, test fixtures, static assets, and the byte-preserved
DBC archive tracked.

For documentation changes run the offline link checker. For protocol/server
changes run relevant tests and the repository's full unittest handoff command.
For AWS automation changes also parse PowerShell, syntax-check the shell
installer with bash, and run `git diff --check`.
Report actual commands/results; unavailable prerequisites and skipped suites
must not be represented as passing.

**Basis:** [preview](tools/preview_dashboard.py),
[link checker](tools/check_doc_links.js),
[test support](tests/dashboard_cdp_support.js),
[browser/coverage guide](docs/dashboard-ui-test-migration.md),
[package](pyproject.toml), [development requirements](requirements-dev.txt).

## 19. Reconstruction acceptance contract

The following scenarios define observable completion, not a request to run
cloud/device operations during a documentation task. All local fixtures must
be synthetic/sanitized. A reconstruction must supply equivalent repeatable
tests; matching a test count alone is insufficient.

### ACC-01: protocol and session matrix

| Scenario | Required observation |
| --- | --- |
| Legacy and versioned session | Correct registration/auth/heartbeat/location flow; matching header edition and response references |
| Escape coverage | Both `7D` and `7E` in headers/body/checksum round-trip |
| Arbitrary stream boundaries | Every split point and multiple/shared-delimiter frames decode equivalently |
| Malformed framing/escape/checksum/header | Rejected evidence; no false success or untrusted-address response |
| Declared body mismatch | Trusted-header message-error response, retained invalid evidence |
| Maximum body and CAN count | 1023-byte body boundary, 1/84 CAN records accepted structurally; 0/85/mismatched size rejected |
| Nonzero encryption/subpackages | Explicit unsupported rejection, never accidental body interpretation |
| Wrong/unknown/disabled/source-denied terminal | No normal traffic acceptance or secret disclosure |
| Wrong auth then correct auth | Failure clears auth; later correct attempt can authenticate |
| Registry reload | Later frames on existing connection see new source/enablement policy |
| Terminal changes on socket | Retained identity rejection, common failure, close |
| Terminal common response | No normal ACK loop; earlier malformed/unsupported rejection precedence retained |
| Real TLS/mTLS | Trusted success, wrong CA/hostname and missing required client cert fail |
| Limit exhaustion | Capacity, junk, idle, rate, and oversized-fragment handling are bounded and observable |
| Graceful stop/reload | Ready clears, bounded drain, evidence preserved, future TLS handshakes use new material |
| Persistence failure | No success response before/without commit |

### ACC-02: storage and identity matrix

| Scenario | Required observation |
| --- | --- |
| Identical body/time, changed serial/socket | Multiple raw arrivals, one logical location, success after each commit |
| Same time, changed extension/body | Additional logical event and conflict, no overwrite |
| Nonzero ID changes IP | Same logical identity |
| Zero ID from different sources | Independent source groups and logical locations |
| IPv4 versus IPv4-mapped IPv6 | Same canonical source identity |
| Historical zero-ID database | Correct read-only recovered locations/duplicates, unchanged stored schema/rows |
| Restart/reopen | Persisted evidence and identity preserved |
| Newer schema version | Explicit refusal, no silent downgrade |
| Dashboard queries | No durable writes/migrations; raw/auth data absent from public representations |
| Headerless rejected arrival | Raw evidence/log entry retain null message ID; see LIMIT-05 for a reproduced baseline dashboard defect, not desired behavior |

### ACC-03: API, time, and location matrix

| Scenario | Required observation |
| --- | --- |
| Bad/duplicate/oversized query inputs | Safe400; explicit all/subset/none and endpoint-specific allowed-name behavior |
| All versus window versus empty | Exact scopes, inclusive boundaries, no fallback from no active match |
| More reports than page cap | Cursor lookahead correct; counts independent of page |
| Multiple buses with unequal volumes | Independent per-bus replay cap; no domination by one bus |
| Current invalid latest location | No older valid marker substituted |
| Offset +330 and negative offsets | Correct subtractive presentation; raw/dedup bytes unchanged |
| Delayed/buffered/future GPS | Receive table evidence separate from windowed replay/activity |
| Exact stale/skew/gap/contact bounds | Strict versus inclusive comparisons as specified |
| 0/1/2/3/4 active identities | Distinct logical buses, no duplicate/ping/CAN-speed inflation |
| Old history beyond loaded replay | Activity still finds qualifying retained periods |
| Gapped and >31-day runs | Latest consecutive run only, correct end millisecond and clamp |
| >20,000 nonempty bins | Explicit truncation/coverage, no fabricated older zero activity |
| Unknown route/extension/vendor fields | Raw privately retained; no invented public meaning or sensitive values |
| Host/path/method/header privacy |421/404/405 as applicable, no-store/CSP/no-CORS/redaction retained |

### ACC-04: CAN decoding/history matrix

| Scenario | Required observation |
| --- | --- |
| Standard flag with extended ID | Preserve full word/ID, warning, conditional candidate |
| True standard/calculated record | Raw retained, no inappropriate J1939 numeric reading |
| Historical rejected valid CAN | Read-only decode without rewriting acceptance |
| Invalid/oversized/mismatched retained envelope | Null decode, explicit error, bounded response |
| All five generic signals | Exact byte order/scaling/precision and FA/FE/FF boundary classification |
| All 27 Vidya scalar and nine indexed slots | Exact ID, bits, scale, offset, range, sentinel, name/category/provenance |
| Motor negative/zero/positive; SOC/SOH limits | No unsigned/offset/unit guessing |
| 12-bit torque fields | Correct cross-byte extraction without overlap |
| `18FEF217` dictionary switch | Vidya mileage versus explicit generic interpretation, no blended fallback |
| Summary versus indexed FF/FFFF | Field-specific sentinel/range policy preserved |
| Indexed overlapping packets | Component identity follows base index, not slot offset |
| Zero/overflow indexed base | Reserved/null, no merged invented component |
| Independent channel/SA/DA/PGN/signal | Separate latest/history/plot streams |
| Several occurrences in one upload | Last record wins latest; every series point preserves record provenance |
| Unavailable latest value | Not replaced by older numeric sample |
| Page versus history cursor | Independent coverage/counts, 100/500 scan bounds |
| 28-bus scale fixture | Existing synthetic scale class: 54,000 arrivals plus27,000 locations; tested CAN requests including active3/Vidya complete under two seconds on the test host |

The scale threshold is an existing acceptance workload, not a guarantee for
arbitrary hardware, unbounded database size, or all other endpoint queries.

### ACC-05: UI and browser matrix

| Scenario | Required observation |
| --- | --- |
| Genuine startup defaults | Live/all/active3, windowed replay, contact30s, Vidya CAN10s |
| Selection/sorting/new inventory | Checked-first rail, none clears selected outputs, identities stay inspectable, documented ordinal renumbering |
| Different browser timezones | Identical IST labels and UTC request bounds |
| Custom pointer/touch/keyboard handles | Valid bounds/crossing/milliseconds, no fetch while drafting |
| Report paging versus contact polling | Frozen history/replay/draft/manual view preserved |
| Rapid selection and delayed response | Single-flight latest intent wins; old response not applied |
| Network/timeout/malformed payload | Visible failure, old snapshot marked stale, recovery works |
| Empty/singleton/gap/route-change replay | No invented lines/positions, honest held/reference labels |
| Whole-range and active-only fit | Independent expected zoom/center/all bounds; empty view unchanged |
| Activity expiry/seek/final animation frame | Exact ten-minute eligibility, immediate/final fit, five-Hz cap |
| Desktop/mobile resize and reduced motion | No page overflow, keyboard reachability, valid map geometry |
| CAN history caps and scan errors | Explicit partial/stale states, no count/sample duplication |
| CAN nonnumeric/rejected/source paths | Honest card statuses, broken/dashed independent lines, source/sample inspection |
| Synthetic tile preview | Banner, visible tiles and attribution; no live payload disclosure |

### ACC-06: simulator and developer matrix

Validate every configuration key/default and rejection of unknown keys; finite/
continuous sessions; heartbeats between location sends; repeated identical
bodies/new serials; fixed versus fresh session clocks; ten-point endpoint route;
capture filtering/cycling/empty capture; response mismatches/timeouts and exit
statuses; TLS and mTLS failure/success. The optional external capture case must
skip explicitly when its fixture is unavailable.

Validate link-checker heading duplication, file/image links, code exclusions,
outside-repo rejection, and failure exit codes. Validate browser harness
deadlines/cleanup and distinguish fake DOM assertions from real Leaflet/HTTP.

### ACC-07: offline operational safety matrix

| Scenario | Required observation |
| --- | --- |
| Wrong account/Region/ARN/static attachment | Refusal before mutation |
| Stale baseline/trust/release/manifest | Refusal, no guessed reconciliation |
| Unrelated firewall or registry drift | Do not overwrite; explicit recovery conflict |
| Planning only | No SSH, credential export, resource/firewall mutation |
| Watchdog/controller crash/lease loss | Bounded independently owned restoration attempt |
| Slow/oversized guardian input and busy lock | Budget respected; cleanup not starved |
| One/wrong/old auth arrival | No source admission |
| Two qualifying new arrivals | VM independently verifies and admits only allowed candidate |
| Registry already permits source | Firewall readmission without unnecessary rewrite/reload |
| Registry write/reload failure | No false success; recover exact old/new owned state |
| Candidate/pruning boundary/shared-IP race | Keep conservative final whitelist and flag deferred pruning |
| Unknown enrollment absent option | No enrollment |
| Temporary test expiry/revocation | Remove exact owned records/files/peers; preserve evidence/unrelated edits |
| Firewall closed but host cleanup incomplete | Distinct incomplete status, no blanket success |
| Signed request stale/expired/wrong target | Reject capability; no arbitrary AWS operation |
| Prior unfinished guardian | Block new run until reconciled |
| Overlay wrong files/ancestor/main movement | Reject package/deployment |
| Backup/decryption/integrity failure | Do not activate |
| Activation interrupted before finalize | Timer can restore previous app; evidence remains |
| Quiet fleet versus rejected arrivals | Quiet exception only for zero arrivals, not failed ingest |
| Partial publication readback | Failure until every added/modified file is confirmed |

These tests use mocks/synthetic state. A real rollout additionally requires fresh
approved target readbacks and the physical/operational evidence in sections16-17.

## 20. Known limits and evidence not to overstate

### LIMIT-01: unresolved physical interpretation

The following remain unverified without independent exact-device/vendor evidence:
wire-clock timezone; Chemito extension42 voltage interpretation; vendor `ES` and
time-window counter meaning; individual CAN sample-clock format; J1939/DBC
applicability to each bus; ECU/source/sensor placement; calibration, sign, and
range plausibility on real hardware; physical identity of source-scoped zero
terminals; and OBU TLS/mTLS support.

Do not promote a dictionary label into a control/safety signal or compliance
assertion. Do not infer route, parking, bus power state, battery health,
network outage, or regulatory continuity from missing or stale pilot data.

### LIMIT-02: source is not the current deployed composite

The dated handoff at this baseline records a four-file Vidya overlay sourced
from `df3b8d281f161f56da217cb37fc68705fea45685`, finalized on
30 September2026 at18:13:57 IST. The deployed tree is a composite of preserved
earlier releases and admitted overlays, not the complete baseline source tree.
Active-only playback fitting exists in source but is not part of those recorded
live location assets.

Recorded target names, account/IP, last traffic time, bus-card count, audit sample
counts, and historical test totals are **deployment evidence**, not universal
product constants, default data, or reconstruction acceptance thresholds.
Consult the current [handoff](docs/handoff.md) and fresh readbacks before any
operation. This specification is not an authorization or a new competing
latest-deployment ledger.

The operator's dynamic-IP explanation makes inter-pilot traffic silence expected;
it does not remove the requirement to verify actual acceptance when a newly
approved whitelisting/deployment window has arrivals.

### LIMIT-03: prerequisites that code cannot recreate

A rebuild still requires separately supplied approved secrets/registries,
certificates and trust, AWS account/permissions/resources, operator SSH trust,
the preserved reference DBC artifact, optional sanitized capture dataset,
installed test browser, exact-device vendor information, physical destination
read-back/rollback, and regulatory portal access. None belongs embedded in
generated source code or public example configuration.

### LIMIT-04: evidence classification at reconstruction sign-off

Record independently whether each result is source inspection, unit test,
synthetic real-socket/HTTP/browser test, offline cloud mock, actual cloud
deployment, actual bus ingest, or regulatory continuity evidence. Passing one
category does not imply another. Failing tests and missing evidence are results
to report and investigate, not assertions to relax.

**Completion means** the specified interfaces and workflows exist, their
positive/negative/boundary contracts are demonstrated at the appropriate layer,
evidence and compatibility are preserved, and unverified physical facts remain
explicitly unverified.

### LIMIT-05: reproduced nullable-message dashboard defect

During specification verification, a disposable synthetic version-1 database
containing a rejected raw arrival with no trustworthy header reproduced a
baseline edge case: `/api/dashboard` snapshot construction attempts
`int(None)` while formatting `message_breakdown.message_id`, raising `TypeError`.
The sanitized event-log query correctly returns that same arrival with
`message_id:null`. Raw retention is not lost.

Reproduction: initialize an empty store; insert a raw row with required
receive/listener/peer/raw fields, `valid=0`, `accepted=0`,
`error_code="truncated"`, and omitted/null terminal/message/serial fields;
request an all-retained dashboard snapshot. No network, AWS, or live database
is needed. This was checked locally against the specification baseline.

The failure is in
[`dashboard.py:1088-1114`](https://github.com/kwatra/obu-jtt808/blob/cfc3a0ca60a0c6fd66da2b034a2409fa5284b283/jtt808_server/dashboard.py#L1088-L1114).
It is a **known implementation defect, not functionality to recreate**.
A corrected reconstruction should preserve nullable/unparsed identity in the
breakdown rather than invent a message ID or drop rejected evidence.
No server code was changed as part of this specification. Until corrected,
do not claim the baseline's aggregate dashboard handles every retained malformed
arrival merely because protocol retention and the event log do.
