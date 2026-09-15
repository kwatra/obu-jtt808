# CAN uploads and the read-only CAN page

**Parsed-values deployment:** source `b9cb777bd516acca28b8f41e36c6de5668f9fd58`
was finalized on 15 September 2026 at 18:13:15 IST. The dashboard requests the opt-in, read-only
[numeric interpretation](parsed-can-signals.md) for five sourced standard
signals. The original parser/default-API boundary documented below remains
unchanged. SOC and proprietary fields are not guessed. Consult the active
handoff for exact runtime pins and historical verification. The earlier
07:13 IST attempt stopped; the later explicitly authorized debug rollout
succeeded without a live-bus prerequisite.

**Initial ingestion release:** source `77ff6454175e1daee90ef596663ce9583f23ce6d` was
published and deployment finalized on 14 September 2026 at 21:41:57 IST.
The [active CAN handoff](handoff.md#active-can-release) records the exact
release, backup, manifest, live acceptance and remaining traffic uncertainty.
Deployment used the explicit
[initial CAN release profile](dashboard-deployment.md#initial-can-release-profile),
not the default dashboard-only overlay.

## Wire handling and acceptance

`0x0705` carries a batch of CAN records inside JT/T 808. The implemented body
contract is deliberately bounded:

| Body offset | Size | Handling |
|---|---:|---|
| 0 | 2 bytes | Big-endian record count |
| 2 | 5 bytes | Device clock, retained verbatim as hexadecimal |
| 7 onward | 12 bytes per record | Big-endian CAN-ID/metadata DWORD followed by exactly eight data bytes |

The body must be exactly `7 + 12 * count` bytes, within JT/T 808's 1,023-byte
unsubpackaged body limit. Consequently **1-84 records** fit. The documented
count is greater than zero: a zero-count arrival is retained but rejected,
not acknowledged as an empty successful batch. Truncation, extra bytes,
count mismatches and oversized bodies also fail with message-error result `0x02`.
This is not CAN FD support or proof of the physical frame's DLC.

The DWORD is retained whole. Its low 29 bits are the identifier; bit 31 is the
reported channel, bit 30 the reported standard/extended format, and bit 29 the
reported raw/calculated collection method. These are reported metadata, not
independently verified physical wiring. A clear extended-format bit with an
identifier above `0x7FF` is **preserved and explicitly flagged**, not silently
repaired and not used to reject the entire otherwise bounded batch.
The API retains channel bit 0/1; the page labels the documented CAN1/CAN2
interpretation alongside that bit. The upload table calls method bit 1
interval-average data, while its configuration table uses calculated data.
Neither establishes an averaging algorithm for packed vehicle signals.

The five clock bytes have `receive_time_status=uninterpreted_device_clock`.
They are not validated as, or converted into, a UTC date, local date or
millisecond time. This intentional boundary prevents guessing around the
observed firmware's uncertain encoding.

Implementation: [`protocol.py:368`](../jtt808_server/protocol.py#L368)
(`parse_can_upload`) and [`service.py:38`](../jtt808_server/service.py#L38)
(`SUPPORTED_UPLINKS`). The existing authenticated ingest path and
[`storage.py:176`](../jtt808_server/storage.py#L176) persist both raw arrival and
parsed batch before constructing/sending `0x8001` success. Acceptance means
structural parsing and persistence, not validation of the physical signal
meaning. Legacy and versioned headers use the same CAN body handler.

Source-CIDR/device authorization and per-connection authentication still
apply. Bad checksums are never acknowledged successfully. Nonzero application
encryption and subpackaging remain unsupported; neither is decoded as CAN.
There is no schema migration, CAN deduplication, timestamp synthesis or
location-table insertion. Repeated CAN IDs within a batch and repeated
uploads, including identical serials/bodies, remain separate retained records.

## What the pilot actually established

**Observed, 14 September 2026:** a guarded on-VM inspection at 19:21:17 IST
found **294 valid `0x0705` upload arrivals across four terminals**, all retained
but rejected as `message_unsupported`. These are upload counts, not CAN-record
counts. Framing/checksums were revalidated on the VM; application encryption
was zero and no subpackaging was present. The deployed handler's missing
message admission is visible in
[`service.py:38-47` at the deployed source](https://github.com/kwatra/obu-jtt808/blob/ddbae457434274a276908cc3db85f7e69fc5ea74/jtt808_server/service.py#L38-L47).

A second read-only inspection at **19:36:42 IST** examined the latest 20 CAN
uploads from each of those four terminals: 80 batches and 3,099 records. Every
body satisfied the count/length contract above. Every inspected CAN DWORD
had all three high metadata bits clear despite a low-29-bit identifier above
the 11-bit standard-frame range. The five-byte clock's last two bytes were
constant across those samples. Their meaning is **unverified**; interpreting
them as milliseconds or month/day would be an inference, not an observation.
Most recent retained registration manufacturer/model strings were empty.

Reproduction boundary: on the VM, open SQLite with `mode=ro` and
`PRAGMA query_only=ON`; select the latest 20 valid `raw_frames` rows with
`message_id=1797` per approved terminal. Read the count from `body[0:2]` in
big-endian order, compare body length with `7 + 12 * count`, and inspect each
four-byte word at offsets `7 + 12 * index`. Export only aggregate
counts, metadata words and clock-format observations. Revalidate full framing
with `parse_frame` for claims about checksums/encryption/subpackaging.
Do not export the database, raw JT/T frames, authentication bodies, actual CAN
data bytes or the live registry. Local test data is entirely synthetic.

Neither inspection established CAN signal correctness, physical channel
wiring, installed firmware identity or an OEM/DBC mapping.

## J1939 candidates, not a vendor DBC

This section records the original **wire-parser and default-API** behavior.
The separate `signals=1` interpretation layer is documented in
[Parsed CAN readings](parsed-can-signals.md), including later recovered
FMS definitions and the conservative exceptional-value policy.

J1939 is a heavy-vehicle convention layered over CAN. A **PGN** (Parameter
Group Number) identifies a message group; an **SPN** (Suspect Parameter
Number) identifies a signal such as an engine-speed value within that group.
A familiar 29-bit identifier alone does not establish that an installed
vehicle uses the corresponding signal definition.

For raw records with extended or unflagged-large identifiers, the parser
offers an explicitly labelled **identifier-based J1939 inference**. It
extracts priority, source address and PGN. For PDU1 formats below 240, the
PDU-specific byte is a destination address and is excluded from the PGN; for
PDU2 it is the group extension and remains in the PGN. Both data-page bits
are retained. An 11-bit standard record or a calculated-data record does not
receive this interpretation.

See [`protocol.py:404`](../jtt808_server/protocol.py#L404). No vendor signal
layout, battery state of charge, cell voltage, fault meaning or physical ECU
identity is guessed from these identifiers. Procurement from **Chemito** was
operator-supplied context, not evidence of a particular Chinese OEM. An exact
device model/firmware and an applicable CAN/DBC specification are still
needed for vendor-verified signal decoding.

The EEC1 name is shown for PGN `0xF004` only. A specialist source documents
SPN 190's engine-speed field, but complete exceptional-value handling and the
applicability to these vehicles were not verified. **No numeric SPN values,
including RPM, are emitted.** That boundary avoids displaying unavailable
or proprietary values as real measurements; it is not a claim that those
signals are absent from the buses.

## Public-source evidence and disagreements

Research completed on 14 September 2026. These sources establish different
things; a protocol table or public product sheet does not verify the
installed device's implementation.

| Source | Evidence and boundary |
|---|---|
| [Ministry JT/T808-2019 record](https://jtst.mot.gov.cn/hb/search/stdHBDetailed?id=2eabe27a635213c9af12f3aeadd2c906) | Official identity/publication record; identifies replacement of JT/T808-2011, not an authenticated copy of the mirrored PDF below |
| [2013 specification mirror, section 8.50, PDF p. 45](https://github.com/yezhihao/jt808-server/blob/a07f68c466b560b97ef41edb8a4966469abdf83e/%E5%8D%8F%E8%AE%AE%E6%96%87%E6%A1%A3/JTT%20808-2013.pdf#page=45) | Tables 78-79: positive count, BCD[5] first-record receipt time, CAN flags and eight data bytes; a BeiDou-compatible extension, not blanket original-2011 CAN support |
| [2019 specification mirror, section 8.49, PDF pp. 41-42](https://github.com/shisx/protocol-jt808/blob/04e2c27a2d047a9fe7c325ef989c0090f27f1cc4/docs/JTT808-2019.pdf#page=41) | Tables 69-70: seven-byte prefix and DWORD/eight-byte records |
| [SmallChi runtime reader, lines 82-99](https://github.com/SmallChi/JT808/blob/374379446cfa1b1f79740624f96028df618c6aa9/src/JT808.Protocol/MessageBody/JT808_0x0705.cs#L82-L99) | Independently pinned executable-code corroboration of the seven-byte prefix and 12-byte records; not code used by this Python server |
| [Linux J1939 documentation, lines 72-126](https://github.com/torvalds/linux/blob/adc218676eef25575469234709c2d87185ca223a/Documentation/networking/j1939.rst#L72-L126) | PGN/source-address interpretation and PDU1/PDU2 distinction, not automatic protocol detection |
| [CSS Electronics J1939 tutorial](https://www.csselectronics.com/pages/j1939-explained-simple-intro-tutorial) and [EEC1 field diagram](https://canlogger1000.csselectronics.com/img/j1939-pgn-example-eec1-61444-electronic-engine-controller-1.svg) | Specialist documentation of EEC1/SPN 190: start bit 24, 16 bits, little-endian, 0.125 rpm/bit, zero offset; not inspection of the licensed SAE Digital Annex or a complete exceptional-value definition |
| [Chemito OBU 7.1 datasheet, p. 2](https://www.chemito.net/uploads/pdf/on-board-unit-with-e-sim-and-irnss-obu-7-1.pdf#page=2) | Vendor advertises one CAN port for this product; does not establish the installed model, firmware, enabled CAN/J1939 support or a Chinese OEM |

**Conflicting offset:** the 2013 table prints record offset 8 despite the
preceding fields occupying seven bytes. The 2019 table, pinned runtime reader
and inspected live lengths agree on offset 7. This implementation follows
those agreeing sources; it does not insert an unexplained padding byte.

**Documented clock versus observed clock:** the standards interpretation is
BCD across all five bytes, including the two millisecond bytes, not a
big-endian binary millisecond WORD. The
[pinned BCD clock reader](https://github.com/SmallChi/JT808/blob/374379446cfa1b1f79740624f96028df618c6aa9/src/JT808.Protocol/MessagePack/JT808MessagePackReader.cs#L509-L528)
corroborates that convention. It does not settle what this firmware intended
by its constant suffix. This server therefore keeps the clock opaque rather
than fabricating a date or claiming verified milliseconds.

**Flag conventions:** JT/T808's three metadata bits are not SocketCAN's
extended/RTR/error flags. Do not pass a received DWORD directly to a
SocketCAN API. The [Linux CAN header, lines 55-77](https://github.com/torvalds/linux/blob/adc218676eef25575469234709c2d87185ca223a/include/uapi/linux/can.h#L55-L77)
also documents the 11/29-bit identifier masks.

**ACK evidence:** the 2013 general terminal-message acknowledgement rule
(PDF p. 11) and common-response table (PDF p. 15), in the same pinned mirror,
support `0x8001` as the response to `0x0705`. There is no dedicated response
in the CAN section. Exact physical-firmware expectations and all 2019 ACK
prose were not independently established; local socket tests verify this
server's emitted response, not that physical interoperability claim.

**Reproduction and source limitations:** PDF claims were read by text
extraction and, where 2019 font mappings were defective, by rendering and
in-memory OCR of the cited pages. Re-open those pinned pages to check the
tables visually. The Ministry download required a CAPTCHA, which was not
bypassed. The Chemito PDF's observed SHA-256 was
`33d9e42855c998988449e421edeef2c2834c238903f641c1d1e9189e96e52e23`;
the unpinned vendor URL can change. No Chemito CAN signal dictionary,
documentary Chinese OEM link, or complete EBC1/F001, FEF2 or F021 signal
definitions were established in the bounded search. Unknown values remain
unknown rather than inferred from a similar product or identifier.

## Operator page

The values-first panel is described in the
[parsed-readings operator contract](parsed-can-signals.md#api-and-operator-behavior).
The raw inspector and upload history below it are collapsible.

Open **CAN data** from the dashboard navigation, or use `/can`. The page
and `/can.html` are read-only and share the existing authenticated reverse
proxy; no new listener or public firewall port is required.

The page filters upload arrivals by observed terminal, **server receipt**
window and original acceptance outcome. Counts describe all matching retained
arrivals, not just the visible page and not unique physical CAN samples.
Choose an arrival to inspect all its records, full metadata DWORD, individual
CAN identifier, eight data bytes, flag discrepancies and J1939 candidates.
The CAN-ID text filter affects **only the selected upload**.

Selecting an arrival or opening an older page pauses automatic updates.
Re-enabling updates returns to the newest page and follows its latest
arrival. Automatic refresh is single-flight every ten seconds with a
15-second request timeout. A failed request leaves the preceding snapshot
visibly stale, rather than presenting an empty or successful refresh.
Times shown are IST, regardless of browser timezone.

Previously rejected uploads can be structurally decoded on demand from
their retained envelope. Their `accepted` flag and original error remain
unchanged. Encryption, subpackaging, bad envelopes and malformed bodies have
an explicit decode error, not fabricated records. Unknown data remains hex.
The CAN page makes no external requests and has no basemap.

## Bounded API

`GET /api/can` and `HEAD /api/can` use separate read-only SQLite connections.
Implementation: [`dashboard.py:337`](../jtt808_server/dashboard.py#L337).

| Parameter | Contract |
|---|---|
| `terminal_id` | Optional repeated/comma-separated 12/20-digit IDs, at most 100; omission selects all |
| `scope` | `window` (default) or `all`; `all` cannot be combined with time bounds |
| `hours` | `0.25`, `1`, `24` (default) or `168`; cannot accompany explicit `from`/`to` |
| `from`, `to` | Timezone-qualified ISO-8601 bounds; inclusive server receipt instants, ordered and at most 31 days apart |
| `outcome` | `all` (default), `accepted` or `rejected` |
| `limit` | 1-50 uploads; default 20, at most 84 records each |
| `before_id` | Positive signed 64-bit raw arrival ID; exclusive descending keyset cursor |

Unknown/repeated scalar parameters and invalid bounds return HTTP 400.
SQLite errors, including a two-second progress-handler query budget, return
HTTP 503. The progress handler checks every 1,000 SQLite instructions; this
is not a hard end-to-end HTTP deadline. SQLite lock waiting is also bounded.
The terminal selector returns at most 100 observed IDs, explicitly indicating
truncation. A valid but unobserved terminal filter has an empty result.

The response contains `generated_at`, resolved `filters`, `terminals`,
`terminals_truncated`, window-wide `counts`, bounded `uploads`, and
`pagination`. Each upload exposes its arrival ID, server receipt timestamp,
terminal, serial, edition, original outcome, and either bounded decoded CAN
fields or a decode-error code. Whole JT/T frames, authentication messages,
source IPs, error-detail strings and arbitrary stored `parsed_json` are not
returned. The API reparses a bounded raw envelope rather than trusting
arbitrary historical JSON. All requests remain subject to loopback Host
validation and existing no-store/CSP headers.

## Verification and release boundary

```powershell
python -m unittest tests.test_can_protocol tests.test_can_server tests.test_can_dashboard -v
python -m unittest discover -s tests -v
node --check jtt808_server\dashboard_assets\can.js
node tools\check_doc_links.js
git diff --check
```

The CAN browser regression drives actual Chromium against the actual
DashboardServer and synthetic SQLite. It covers per-terminal/outcome/time
filters, empty/zero-record/unsupported states, history pagination,
identifier filtering, stale failure display, timeouts, queued filter changes,
single-flight requests, desktop/mobile layout and IST display.

**Local result, 14 September 2026:** `python -m unittest discover -s tests -v`
ran 186 tests in 91.080 seconds: 185 passed and the optional 807-frame capture
test skipped because its operator-supplied dataset was absent. The real CAN
browser regression ran, as did the existing browser suites. JavaScript syntax,
documentation links and `git diff --check` passed. These are local synthetic
results, not vendor signal validation. The separate live deployment evidence
is recorded in the [active CAN handoff](handoff.md#active-can-release).

Deployment requires explicit publication/activation authorization, a fresh
identity/release/firewall readback, an encrypted verified online backup,
protected configuration checks, and an exact rollback. Do not use generic
provisioning, bypass the dashboard-only allow-list, replace live
configuration, or accidentally bundle an unrelated undeployed UI change.
The CAN API depends on the new backend parser: do not deploy just
`dashboard.py` and its assets over an old protocol module. Live validation
must demonstrate new persisted accepted `0x0705` arrivals, served page/API
availability, continued location ingest and restored temporary SSH.
