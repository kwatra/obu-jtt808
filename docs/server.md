# JT/T 808 pilot server

> **Current dashboard contract:** start at [Operator dashboard](#operator-dashboard).
> [Current handoff state](handoff.md#current-state) is the deployment record for
> the last verified runtime, rollback, firewall and continuity limitations.
> Historical correction notes below describe earlier implementations, not
> current operating instructions. A Git update alone does not prove deployment.

`jtt808_server` is the deployable ingest service for the Chemito-style vendor
channel already captured in this repository. It runs an ordinary TCP listener
and, independently, an optional TLS-wrapped TCP listener. Both listeners feed
the same strict parser, authentication policy, SQLite store, metrics, and
acknowledgement path.

## Supported protocol scope

The scope is intentionally explicit:

- **Observed Chemito legacy header:** supported. The captures use the
  pre-2019 12-byte header with a six-byte BCD terminal identity. This is the
  JT/T 808-2011/2013-compatible header family documented by Chemito Revision
  1.7. The vendor document is not a complete edition declaration, so the
  service does not claim blanket conformance to every message in either
  national-standard edition.
- **JT/T 808-2019 header:** parsed and emitted for acknowledgements. The
  version flag, protocol-version byte, ten-byte BCD terminal identity, serial,
  encryption selector, and optional subpackage fields are handled. The pilot
  message-body scope below remains the same.
- **Pilot flow:** terminal registration `0x0100`, platform registration response
  `0x8100`, terminal authentication `0x0102`, terminal common response `0x0001`,
  heartbeat `0x0002`, location report `0x0200`, and platform common response
  `0x8001`.
- **Observed Chemito extensions:** terminal-property TLVs `0x0107`, JSON status
  `0x0B12`, time-window report `0x0FF0`, and all 17 location extensions present
  in the captures. Known values are decoded; unknown/reserved values remain in
  `raw_hex` and never prevent a location from being accepted.
- **CAN uploads:** `0x0705` uses bounded batch parsing, existing authenticated
  persistence/acknowledgement, and the separate `/can` page with `/api/can`.
  Device-clock bytes remain opaque; inconsistent frame flags are explicitly
  preserved. See [CAN wire/API and evidence boundaries](can-data.md).
- **Chemito binary APC:** `0x0B19` uses the existing bounded decoder and the same
  registry/session authorization and committed-message success response.
  Every arrival, including repeated bodies/serials, remains in raw/decoded storage;
  no location or local JSON-import row is created. Malformed bodies receive `0x02`;
  encryption/subpackaging remain unsupported. Counts and clock semantics remain
  qualified in [the APC guide](apc-data.md#authenticated-binary-apc-acceptance).
- **Application encryption:** not supported. A non-zero encryption selector in
  message attributes is persisted and rejected with common-response result
  `0x03` (unsupported). The server never labels encrypted bytes as decoded
  telemetry.
- **Subpackaging:** header fields are parsed and persisted, but body reassembly
  is not implemented because no captured pilot-critical message uses it. Such
  messages receive result `0x03`. Add bounded reassembly before enabling a
  message type that requires it.

TLS is **not part of JT/T 808**. It is a transport wrapper around the unchanged
JT/T 808 byte stream. It works only if the OBU firmware/client can initiate TLS.
The plain listener remains available for the installed Chemito devices. If they
cannot use TLS, run the plain port through a private APN, IPsec VPN, or equivalent
layered private network protection.

## Processing and acknowledgement rules

The stream decoder accepts arbitrary TCP fragmentation and coalescing, handles
`0x7E` boundaries and `0x7D 01`/`0x7D 02` escaping, and caps both candidate-frame
and non-protocol buffers. Checksum and declared body length are validated after
de-escaping. Corrupt checksums are never acknowledged. A frame with a trustworthy
header but a bad declared/body length receives `0x8001` result `0x02` (message
error), not success.

An enabled device must exist in the registry. Application admission does not
filter by source IP, even when the registry retains `source_cidrs`; network
firewall rules still apply independently. Registration returns the configured
per-device authentication code. Authentication uses a constant-time comparison.
Normal messages require a successful authentication on that connection by
default. Duplicate locations are still durably archived and acknowledged so the
OBU can clear its retry queue.

`0x0001` is itself a terminal response to a platform command and is therefore
not acknowledged; replying would create an acknowledgement loop. Unknown
message IDs and unsupported encrypted/subpackaged bodies get result `0x03`.

## Persistence and replay handling

SQLite runs in WAL mode with full synchronous commits. The acknowledgement is
sent only after the raw frame and decoded record commit. Tables are created by
the idempotent startup migration:

- `raw_frames`: every complete delimited arrival within the configured bound,
  valid or invalid, with the exact raw bytes, listener, peer, validation outcome,
  and acceptance decision. Oversized/truncated candidates retain only a bounded
  prefix marked with the corresponding error code;
- `messages`: decoded JSON for every checksum/length-valid message;
- `locations`: accepted logical location events only.

The observed firmware replays one fix on multiple sockets and under different
message serials. Accordingly, a location event key is derived from terminal
identity, the BCD body timestamp, and a SHA-256 digest of the complete body. It
does not contain socket, arrival time, or message serial. An identical body is a
duplicate; the raw arrival is retained but no second logical location is added.
The same terminal and timestamp with different body content is retained as a
separate event and increments `location_timestamp_conflicts_total`.

The database contains location history and raw authentication frames. Treat it
as sensitive operational/personal data: restrict filesystem access, encrypt the
volume, back it up, set retention deliberately, and never attach it to support
tickets without sanitization.

The durable ingestion log is `raw_frames`, exposed in sanitized form by the
dashboard's **Open sanitized ingestion events** viewer. Device authorization is
evaluated after framing, so a complete bounded frame from an unknown or disabled
terminal is retained with `accepted=0` and a short error code such as
`device_not_allowed`. Accepted frames, checksum/body failures, truncated
candidates and oversized candidates are retained under the same configured
bounds. This is not an unbounded packet capture: TCP bytes that never form a
delimited candidate are counted only within the junk limit, connection and
rate-limit events remain in structured service logs, and raw bodies or
authentication material are never written to those service logs.
Traffic denied by an upstream AWS/network firewall never reaches this process
and therefore cannot appear in its ingestion log.

### Source-IP-independent admission

The operator-requested source-IP removal permits enabled registered identities
to register and authenticate from any source that can reach the listener.
`source_cidrs` remains loadable for compatibility and separate rotation tooling,
but is not an ingest authorization control. Unknown/disabled identities still
produce `device_not_allowed` (or `authentication_failed` on `0x0102`), and normal
messages still require connection-local authentication by default. Peer IPs
remain retained; provisional all-zero source-scoped bus identities are unchanged.
No registry enrollment, firewall opening or physical-device change is implied.
On a publicly reachable plain listener this removes one defense layer; registry
and authentication checks do not replace TLS or a private APN/VPN.

## Configuration

### Explicit device-check bypass

`JTT808_DISABLE_DEVICE_CHECKS=true` bypasses registry membership/enablement,
authentication-code comparison and the connection authentication prerequisite.
It defaults to `false`; `JTT808_REQUIRE_AUTH=false` alone still enforces the
registry. Bypass mode does not load or alter the registry and requires no
device secret. Registration returns the public, non-secret compatibility token
`DEVICE-CHECKS-DISABLED`, never a configured device credential. Authentication
records explicitly mark the bypass (`matched: null`), and the authentication
metric uses `result="bypassed"` rather than claiming verified authentication.
Startup emits a warning and the `device_checks_disabled` gauge is one.

This is an intentional exception to the normal admission rules above, not
automatic enrollment or verified physical-device identity. On a public plain
listener anyone can impersonate a terminal ID, inject supported telemetry,
collide with real location identities and increase database usage. Use only
with explicit operator approval. Existing accepted rows do not become trusted
merely because checks are later restored.

Checksums, header/body validation, supported-message limits, encryption and
subpackage rejection, rate/size limits, one-terminal-per-connection consistency,
TLS/mTLS, raw retention, location deduplication and commit-before-success remain
enforced. Unsupported vendor `0x0B04` is not enabled by this flag. Binary APC
still does not populate the separate JSON-import `/apc` page.

Changing the flag requires a process restart. Set it to `false` (or remove the
override) and restart to restore registry and authentication enforcement; keep
the original registry/secrets intact for that reversal. The existing public
firewall and all regulatory destinations must remain unchanged.

### Provisional source-scoped all-zero identities

The `source-identity-v1` application overlay separates a legacy
`000000000000` or 2019 `00000000000000000000` identity by its observed source IP.
For these ambiguous IDs only, the bus key is `<wire-terminal-id>@<canonical-IP>`.
Nonzero terminals retain their existing identity across IP changes. This is a
temporary test identity policy, not a claim of verified physical vehicle identity:
changing IP splits a device, while carrier NAT can still merge devices that share
both IP and terminal ID. IPv4-mapped IPv6 addresses normalize to the IPv4 address.

This is an explicit exception to the terminal-only grouping and peer-redaction
descriptions elsewhere in this reference. The authenticated management APIs
expose the zero-ID source IP **inside its bus key**; nonzero-terminal peer
addresses, peer ports, credentials and raw payloads remain withheld. Existing
`terminal_id` response fields and query parameters carry this scoped key for
zero IDs so the location and CAN clients use the same selection identity.
Those objects also expose `bus_key`, the original `wire_terminal_id`,
`identity_basis: "source_ip_and_terminal"` and `physical_identity_verified: false`.
An unqualified all-zero filter is rejected rather than silently combining buses.
The protocol header, raw-frame `terminal_id` column and registration/authentication
flow remain unchanged. Authentication is connection-local and is never disabled.

New zero-ID locations deduplicate on source-scoped identity plus body timestamp
and complete body; socket, arrival time and serial still do not define identity.
Timestamp conflicts are source-local too. Read-only, connection-local dashboard
views reconstruct zero-ID logical locations from accepted raw arrivals and parsed
messages. This also recovers a source's location that the old terminal-only key
classified as another source's duplicate, without modifying any stored row or
schema. Location counts, duplicate interpretation, latest fix, trails, per-bus
replay, movement buckets, logs, device details and CAN series all use the scoped
identity. Persisted duplicate flags remain historical ingest evidence; zero-ID
dashboard duplicate flags reflect the source-scoped interpretation instead.
Timezone overrides remain keyed by the original wire ID and apply to every
source sharing it.

A rejected registration can produce an observed card with no location; it is
not an authenticated bus. This overlay grants no registry or firewall access.
The explicit [unknown-terminal cycling option](source-ip-automation.md#explicit-unknown-terminal-test-window)
still controls temporary admission and revocation. After its window expires,
retained per-source history remains visible, but new unknown traffic is denied.
Storage and query regressions are in
[`test_source_bus_identity.py`](../tests/test_source_bus_identity.py);
the real-browser synthetic regression is
[`test_source_bus_browser.py`](../tests/test_source_bus_browser.py).

Copy `.env.example` to `.env` and `config/devices.example.json` to
`config/devices.json`. The latter is git-ignored.

Each device uses exactly one secret source:

```json
{
  "devices": {
    "009217060512": {
      "enabled": true,
      "description": "pilot bus",
      "auth_code_env": "PILOT_OBU_AUTH_CODE",
      "source_cidrs": ["10.40.0.0/16"]
    }
  }
}
```

Use `auth_code_env` with the deployment secret manager, or `auth_code_file`
with a mounted secret file. Inline `auth_code` is refused unless
`JTT808_ALLOW_INLINE_SECRETS=true`; that escape hatch is for isolated tests, not
production. Do not use the captured/default `123456` as a fleet credential.

Important environment settings:

| Setting | Default | Purpose |
|---|---:|---|
| `JTT808_PLAIN_ENABLED`, `JTT808_PLAIN_HOST`, `JTT808_PLAIN_PORT` | `true`, `0.0.0.0`, `6807` | Existing-device listener |
| `JTT808_TLS_ENABLED`, `JTT808_TLS_HOST`, `JTT808_TLS_PORT` | `false`, `0.0.0.0`, `6808` | Independent TLS transport listener |
| `JTT808_TLS_CERT_FILE`, `JTT808_TLS_KEY_FILE` | unset | Server certificate chain and private key |
| `JTT808_TLS_MIN_VERSION` | `TLSv1.2` | `TLSv1.2` or `TLSv1.3` |
| `JTT808_TLS_CLIENT_AUTH` | `none` | `none`, `optional`, or `required` |
| `JTT808_TLS_CA_FILE` | unset | Device CA, required for optional/required mTLS |
| `JTT808_DEVICE_REGISTRY` | `config/devices.json` | Allow-list/auth registry |
| `JTT808_DATABASE_PATH` | `data/jtt808.sqlite3` | Persistent SQLite file |
| `JTT808_REQUIRE_AUTH` | `true` | Require `0x0102` before normal traffic |
| `JTT808_READ_TIMEOUT` | `180` | Idle read timeout, seconds |
| `JTT808_MAX_CONNECTIONS` | `5000` | Process-wide concurrent connection ceiling |
| `JTT808_MAX_FRAME_BYTES` | `4096` | Bounded on-wire candidate frame |
| `JTT808_MAX_JUNK_BYTES` | `8192` | Per-connection non-protocol ceiling |
| `JTT808_MAX_FRAMES_PER_MINUTE` | `600` | Per-connection abuse/malfunction ceiling |
| `JTT808_METRICS_HOST`, `JTT808_METRICS_PORT` | `127.0.0.1`, `9108` | Health and metrics HTTP listener |
| `JTT808_DASHBOARD_ENABLED`, `JTT808_DASHBOARD_HOST`, `JTT808_DASHBOARD_PORT` | `false`, `127.0.0.1`, `9110` | Optional read-only operator dashboard; host is enforced as loopback |
| `JTT808_DASHBOARD_STALE_AFTER`, `JTT808_DASHBOARD_CLOCK_SKEW` | `300`, `300` | GPS-age and receive/GPS skew warning thresholds, seconds |
| `JTT808_DASHBOARD_ROUTE_GAP` | `300` | Break a GPS-time trail across longer gaps, seconds |
| `JTT808_DASHBOARD_DEFAULT_HOURS`, `JTT808_DASHBOARD_MAX_LOCATIONS` | `24`, `500` | Initial receive-time window and hard API row ceiling |
| `JTT808_DASHBOARD_GPS_UTC_OFFSETS` | `{}` | Opt-in JSON map of terminal IDs to body-clock UTC offset minutes, used by the dashboard and the [Authority pull API](authority-api.md#locations); see timestamp interpretation below |
| `JTT808_DASHBOARD_TILE_URL` | empty | Optional HTTPS `{z}/{x}/{y}` tile template; empty keeps external requests disabled |
| `JTT808_DASHBOARD_TILE_ATTRIBUTION`, `JTT808_DASHBOARD_TILE_ATTRIBUTION_URL` | empty | Required plain-text credit and HTTPS link when tiles are enabled |
| `JTT808_AUTHORITY_API_ENABLED` and other `JTT808_AUTHORITY_API_*` | `false` | Optional loopback-only Authority pull API (port `9112`). It also applies `JTT808_DASHBOARD_GPS_UTC_OFFSETS` to its `gps_time`. See [Authority pull API](authority-api.md#configuration). |

## Operator dashboard

The browser starts with **Last active >3bus**, meaning **at least three**
selected buses with qualifying movement reports. The API's omitted-bound
default remains independently configured. See
[Ten-minute movement activity](#ten-minute-movement-activity-and-last-active-presets).

The dashboard is a management-plane view inside the existing Python process,
but it is not part of either JT/T 808 listener. It uses a separate SQLite
`mode=ro`/`query_only` connection per request, so it cannot write through its
database handle and never shares the ingest connection across threads. WAL
readers do not block the normal persistence/acknowledgement transaction. The
dashboard lifecycle follows the service lifecycle; a dashboard-start failure
therefore fails startup rather than silently losing operator visibility.

Enable it locally:

```powershell
$env:JTT808_DASHBOARD_ENABLED = 'true'
$env:JTT808_DASHBOARD_HOST = '127.0.0.1'
$env:JTT808_DASHBOARD_PORT = '9110'
python -m jtt808_server
```

Open <http://127.0.0.1:9110/>. The same-origin JSON endpoint is
`GET /api/dashboard`; it accepts repeated optional 12/20-digit `terminal_id`
parameters (one remains valid for backward compatibility), a
`scope` of `window`, `all` or `empty`, timezone-qualified `from`/`to` receive timestamps,
a bounded `limit`, and a positive `before_id` pagination cursor. Interactive
windows cannot exceed 31 days; `scope=all` browses the complete retained history
in bounded pages. Optional [`playback=window|all`](#per-bus-replay-history-6-september-2026)
adds independently bounded per-bus history; optional
[`fleet=all`](#opt-in-observed-bus-inventory-6-september-2026) adds the complete
sanitized observed-bus inventory. Optional `activity=1` supplies independent
ten-minute movement aggregates, and `active_min=1|2|3` resolves the latest
qualifying receive-time run. `scope=empty` pins a no-match result without an
all-time fallback. Omitting terminal IDs means all terminals unless
`selection=none` explicitly requests none; it cannot be combined with IDs.
It returns only safe aggregates and selected location fields.
It never returns raw/body bytes, peer addresses/ports,
authentication material, arbitrary parsed payloads, event digests, or detailed
error text.

**Open sanitized ingestion events** opens a bounded historical ingestion-event
viewer backed by `GET /api/logs`. It renders sanitized JSON lines and supports
accepted/rejected filtering, the current terminal filter, selectable page size,
and cursor-based loading of older retained events. It deliberately ignores the
report time window; no selected buses produces an empty viewer without an
all-terminal log request. The JSON view includes
safe envelope metadata such as receive time, message ID/name, serial, protocol
edition, checksum/valid/accepted/duplicate state, and the short error code. It
does not return raw frames, message bodies, parsed payloads, authentication
material, peer addresses, or detailed error text.

The dashboard reports:

- server/database readiness, configured-device and current-process connection
  activity;
- last frame, accepted frame, successful authentication, heartbeat, and
  location times;
- received/accepted/rejected, authentication, heartbeat, duplicate, and
  timestamp-conflict counts for the selected receive-time range;
- separate latest-valid and latest-observed API evidence; Live uses the latest
  accepted report only, so a newer zero/unpositioned report cannot masquerade
  as a valid location or trigger an older-fix fallback;
- GPS-versus-receive delay, altitude, speed, recorder speed, direction,
  mileage, ignition/fix state, satellite count, wireless signal strength,
  unverified inferred supply voltage, alarm/status words and active bit positions,
  extended vehicle-signal bits, markers, chronological trail, and recent
  table;
- safe registration identity, decoded message-type inventory, the vendor `ES`
  integer, vendor time-window/counters marked as unverified, and the IDs and
  lengths (but never values) of undecoded location extensions; and
- explicit stale, zero-coordinate, out-of-order, receive/GPS clock-skew,
  future-timestamp, and unpositioned flags.

### Observed buses, selection and inspection

The Fieldnotes layout keeps the map and **Observed buses** rail visible, outside
disclosures. Report rows and playback trim start collapsed; report, diagnostics
and event dialogs open only on request. Each bus card has an inline checkbox
separate from its report button. Unchecked cards remain below checked cards for
reselection. **Select all** and **Deselect all**, above the cards, apply immediately.
None means no buses on either map, in playback, report rows/counts or events;
the complete observed-card inventory remains visible.

Five sort keys work in both directions within the selected and unselected
groups: last contact, Bus number, terminal ID, GPS report time and recent contact.
Missing times sort last in either direction, with terminal ID as the tie-breaker.
The default is last contact descending. Bus labels are assigned from the full
sorted terminal inventory, not the selected subset. A newly observed
earlier-sorting identity can renumber them; these are UI labels, not a vehicle
registry. Select all includes subsequently observed identities. Cards animate
reordering over 320 ms, retain checkbox focus/scroll position and support
interruption/reversal; reduced-motion preference disables the animation.

`bus_status` describes each selected known terminal's latest retained ping and
latest accepted location, independently of the receive window or report page.
The optional `observed_buses` inventory supplies the same sanitized shape for
unchecked cards. Contact is not connection, authentication or GPS health.
Green means a retained ping received from zero through 60.000 seconds ago,
inclusive; older, missing, invalid or future times are gray. A rejected frame
can be green. Ages tick from server snapshot time plus monotonic browser elapsed
time, rather than the browser wall clock.

Live places only usable coordinates from each selected bus's latest accepted
location report. A newer zero/unpositioned/invalid report removes its marker,
never substitutes an older valid fix. Receive and corrected GPS/body times and
their quality flags remain separate. The report button opens a frozen snapshot
of contact, location and sanitized device details; close/reopen for newer data.
Unchecked cards can still be inspected, but selection is needed to load their
device/registration details. No place names or routes are reverse-geocoded.

Source evidence:
[`dashboard.js:22-53`](https://github.com/kwatra/obu-jtt808/blob/5e7fb9f17f959bd3bbe22cff272794b61b51e853/jtt808_server/dashboard_assets/dashboard.js#L22-L53),
[`dashboard.js:680-777`](https://github.com/kwatra/obu-jtt808/blob/5e7fb9f17f959bd3bbe22cff272794b61b51e853/jtt808_server/dashboard_assets/dashboard.js#L680-L777),
and [`dashboard.js:920-966`](https://github.com/kwatra/obu-jtt808/blob/5e7fb9f17f959bd3bbe22cff272794b61b51e853/jtt808_server/dashboard_assets/dashboard.js#L920-L966).

### Report periods, replay and refreshes

The browser starts in **Live**, **Last active >3bus**, with replay set to **Use
report window**. This selects the latest consecutive ten-minute buckets with
movement reports from at least three selected buses; no match is explicit empty
history. Preset changes apply immediately. Edited custom IST dates require
**Apply** or **Fit selected range**; invalid bounds show an error before requesting
data. Applying a report period resets any all-time replay override. The API
default for an ordinary request with omitted bounds is 24 hours unless
`JTT808_DASHBOARD_DEFAULT_HOURS` overrides it. That setting does not override
an explicit browser period or a latest-active request.

The report window filters **receive timestamps**, not GPS time. Counts cover
that complete selected window; rows use bounded cursor pages with pinned
receive-time bounds. Replay loads a separate newest
`min(200, JTT808_DASHBOARD_MAX_LOCATIONS)` reports per selected bus, at most
50 buses, independently of report-page size/cursor. **Partial history** is a
bounded sample, not a complete trip. In window mode, `HistoryTrack` additionally
clips corrected GPS/body timestamps to the report bounds inclusively. A buffered
old GPS fix can remain received-report evidence without extending playback
outside the period. Empty periods show **No fixes** and disable Play, not older
history. For an older trip, widen the Report window or explicitly select
**All retained / overrides period** in Replay history.

All selected buses share one GPS clock and follow their own timestamped
observations; different reporting dates do not imply simultaneous motion.
Interpolation stays inside reported segments. Optional gap skipping jumps to
the next actual selected-bus observation across intervals without reports; it
does not invent a route. Before-first, outside-range and latest-only replay
markers are labelled **reference only**, not positions at the playback clock.
Latest-only references come from the frozen history snapshot, not a later
contact poll. Missing coordinates remain **unplaced**. Inspecting an interpolated
marker opens its source observation, not the calculated coordinate.

Automatic 30-second contact updates and **Refresh contact** leave the inspected
history page, replay range, animation and viewport unchanged. Ages still tick
when Auto-update is paused. **Update history**, period/selection changes and
paging explicitly replace history/replay. Only one dashboard request runs at a
time, with a 15-second fetch deadline; queued filter changes supersede stale
responses. A failed request retains earlier data with a visible warning.
Manual map inspection after a filter action survives a delayed response.
Diagnostics distinguishes process totals, persisted contact and history-window
outcomes and, like report inspection, freezes its opening data.

Displayed dates, playback labels and custom inputs use
**IST (Asia/Kolkata, UTC+05:30)** independently of browser timezone. Custom inputs
convert to UTC in requests. Event JSON retains its original UTC-qualified API
timestamps. Displaying IST does not establish the physical OBU's body-clock basis
or suppress skew warnings.

Source evidence:
[`HistoryTrack:80-127`](https://github.com/kwatra/obu-jtt808/blob/5e7fb9f17f959bd3bbe22cff272794b61b51e853/jtt808_server/dashboard_assets/dashboard.js#L80-L127),
[`period controls:468-507`](https://github.com/kwatra/obu-jtt808/blob/5e7fb9f17f959bd3bbe22cff272794b61b51e853/jtt808_server/dashboard_assets/dashboard.js#L468-L507),
and [`request/snapshot handling:578-686`](https://github.com/kwatra/obu-jtt808/blob/5e7fb9f17f959bd3bbe22cff272794b61b51e853/jtt808_server/dashboard_assets/dashboard.js#L578-L686).

### Custom receive-time track

The custom report window adds two independently focusable native range inputs
on one visual track: Start above and End below, so coincident handles remain
pointer/touch reachable. It edits the same draft as the exact IST date inputs,
at JavaScript millisecond precision. Arrow keys step one minute; Page keys step
one hour; Home/End target track bounds. Dragging clamps only the moved handle
at the other endpoint. Equal/reversed dates and spans exceeding 31 days retain
the existing validation; Apply/Fit, not input events, requests history and
resets an explicit all-time replay override.

Landmarks read only `observed_buses[].last_ping.received_at`, independent of bus
selection, GPS, acceptance and the report page. Valid timezone-qualified
contacts no later than their server snapshot are plotted; missing/invalid/future
values receive descriptive legend entries without invented marks. Individual
ticks share numbered labels when close; exact IST times and per-contact
Start/End buttons remain in a wrapping, scrollable legend. Unchecked entries
are muted, and those buttons do not change bus selection.

Opening Custom initializes the current applied receive bounds (or the newly
chosen pending preset); All retained initializes a bounded 24-hour draft.
Its domain covers valid older contacts, the endpoints and server time without
a 24-hour/31-day display cap. Exact date edits can expand it. Domain and contact
times freeze until Custom is reopened, including during contact polling and
native dragging. Live cards continue updating independently. A broad domain is
not evidence that GPS history exists, and never bypasses the 31-day API limit.

Source:
[`contactLandmarks:30-40`](https://github.com/kwatra/obu-jtt808/blob/580a41ed98264692254385c9705ae5e0196df43c/jtt808_server/dashboard_assets/dashboard.js#L30-L40)
and [`CustomReportWindow:240-383`](https://github.com/kwatra/obu-jtt808/blob/580a41ed98264692254385c9705ae5e0196df43c/jtt808_server/dashboard_assets/dashboard.js#L240-L383).

Focused verification uses only new synthetic tests:
`python -m unittest tests.test_dashboard_report_window -v`.
The real Chromium case reuses installed Edge/Chrome and the existing CDP helper
for desktop mouse, mobile-emulated touch, keyboard focus, overlapping handles,
polling during drag and millisecond receive-bound application. It makes no
external tile requests and is not physical-device, Safari or Firefox evidence.

### Shared fit and empty-period behavior

This describes the whole-range fitter: Live and Playback with
**Fit only active buses** unchecked. The new default-on Playback option
adds the rolling activity filter described below.

Fit uses only selected buses' usable loaded track observations received within
the applied report window, including endpoints, and the active playback trim.
Eligible report-page observations also contribute. Outside-range and latest-only
reference markers never widen the fit, even when an explicit all-time replay is
loaded. Latest Live positions and honest replay reference markers may therefore
lie outside the fitted period/view.

Both modes share the complete fitted viewport: center, zoom and visible bounds.
With qualifying tracks, mode buttons restore that reference after manual
inspection. Explicit period/page/selection/range actions recompute it; ordinary
contact polling never moves it. Padding is 5 percent and fitted zoom is capped
at 16. Fitting creates no route lines or inferred travel across reporting gaps.

With no qualifying anchors, automatic fitting, **Fit selected range** and mode
switches leave the current viewport unchanged. A prominent notice says
**No usable tracks in the selected period. No zoom fit performed.**
Older inspection-only markers do not determine zoom. On an initially empty
page, the startup map is a neutral view, not a fitted result. Choose a wider
period containing usable tracks to resume fitting; the window is never
silently widened.

Source evidence:
[`fit/restore:269-304`](https://github.com/kwatra/obu-jtt808/blob/5e7fb9f17f959bd3bbe22cff272794b61b51e853/jtt808_server/dashboard_assets/dashboard.js#L269-L304),
[`rangePoints:450-467`](https://github.com/kwatra/obu-jtt808/blob/5e7fb9f17f959bd3bbe22cff272794b61b51e853/jtt808_server/dashboard_assets/dashboard.js#L450-L467).
The [regression guide](dashboard-ui-test-migration.md) separates controller
stubs from exact real-Leaflet geometry and historical migration evidence.

### Active-only playback camera

For the active-only camera, see
[the operator's active-fitting guide](../README.md#active-only-playback-fitting).
The feature is entirely browser-side: no query, schema, ingest or listener
change. `OperatorConsole.activeRangePoints` filters usable selected/period
observations to reported movement in the trailing ten corrected-GPS minutes,
clipped at the current replay start. It excludes inferred speed and future
snapshot timestamps. `followActivePlayback` follows qualifying current replay
positions at most five times per wall-clock second during animation; explicit
seeks/Fit act immediately, and the final instant bypasses that throttle.
`fitRange` retains a newer manual view across delayed history responses.

The per-bus replay limit is unchanged. Unlike retained activity aggregates,
camera membership can only use loaded reports; a sparse/partial sample may
miss active buses. No match preserves the view without falling back to old
latest positions. The rolling activity interval is not a UTC-aligned color
bucket, and it does not change bus selection or route drawing.
Implementation: [`dashboard.js:725-746`](../jtt808_server/dashboard_assets/dashboard.js#L725-L746)
and [`dashboard.js:1079-1118`](../jtt808_server/dashboard_assets/dashboard.js#L1079-L1118);
regressions: [`test_dashboard_active_fit.py`](../tests/test_dashboard_active_fit.py).

### GPS quality and route segmentation

Freshness is always based on GPS body time. Out-of-order detection compares GPS
time in receive order. Timestamp conflicts are derived from distinct persisted
location bodies sharing terminal and GPS time, preserving the existing event
identity and deduplication rules.

The map trail is deliberately different from the receive-ordered table. It
groups fixes by terminal and explicitly decoded OBU route number, orders
positioned non-zero fixes by GPS time, uses the earliest received alternative
when conflicting bodies share one GPS time, and breaks the line when either the
route changes or the GPS gap exceeds `JTT808_DASHBOARD_ROUTE_GAP`. When a route
number exists, the UI labels the corresponding track. When it is absent, the UI
says `Route unavailable from OBU`; it never infers a route from coordinates,
history, or undecoded bytes. Trail segments are coloured by speed. The API uses
the decoded OBU speed when it is valid; only an absent speed is inferred from
the great-circle distance and GPS-time interval between adjacent fixes, and the
playback telemetry box clearly labels that source. Playback animates selected
terminals concurrently against one GPS-time axis; an explicit empty selection
has no playback. Deterministic `Bus 1`, `Bus 2`, and subsequent labels keep terminal
tracks distinguishable while detailed playback data retains the raw terminal IDs.
The timeline shows start, end, and intermediate time labels, and draggable range
handles constrain playback without changing the underlying query. Warning markers
remain available but are disabled by default; turning them on shows stale,
clock-skewed, out-of-order, and other flagged fixes.

Route number is not a field in the implemented standard `0x0200` location body.
The physical Chemito inventory recorded in [the handoff](handoff.md#historical-checkpoint-archive)
contained no route number in a decoded message or extension; this is historical
evidence, not a fresh inventory check. The API and trail model are route-aware for a future explicitly
decoded OBU field, including changes over time on the same terminal, but raw or
proprietary values must not be labelled as routes without protocol evidence.

### Timestamp interpretation and the 5.5-hour warning

**Observed source evidence:** the `0x0200` location parser reads six BCD
(binary-coded decimal) bytes at body offsets 22 through 27 as `YYMMDDhhmmss`.
BCD stores two decimal digits per byte; those six bytes contain no UTC offset.
The baseline parser appends `Z` without a timezone conversion
([`protocol.py:390-409`](https://github.com/kwatra/obu-jtt808/blob/7ac62e044a88c0c7d50800896d846d22ee97f115/jtt808_server/protocol.py#L390-L409)).
Persistence stores that string unchanged
([`storage.py:242-259`](https://github.com/kwatra/obu-jtt808/blob/7ac62e044a88c0c7d50800896d846d22ee97f115/jtt808_server/storage.py#L242-L259)).
The field is called GPS time here, but it is an OBU-reported calendar timestamp,
not a GNSS week/time-of-week value or a timezone declaration. The wire format
alone does not establish whether this particular firmware reports UTC or local
wall time; do not infer a firmware clock configuration from the bus's country.

**Engineering inference:** if a device sends IST wall time (UTC+05:30), labelling
it `Z` moves the apparent instant 19,800 seconds into the future. For example,
17:30 IST represents 12:00 UTC, not 17:30 UTC. This exactly explains the reported
5.5-hour pattern, but is not yet proof of the physical device's setting.
Browser localization is not the source of this arithmetic: the backend computes
age and receive delay before JavaScript formats the dates.

**Limits of the evidence:** the committed sanitized location fixture encodes
`260731123438` at body offsets 22-27, but contains no independent receive
timestamp or firmware timezone read-back
([`fixtures.py:28-33`](https://github.com/kwatra/obu-jtt808/blob/7ac62e044a88c0c7d50800896d846d22ee97f115/tests/fixtures.py#L28-L33)).
Its parser test asserts the existing `Z` convention, not independent UTC truth.
The simulator deliberately converts even offset-qualified inputs to UTC before
encoding BCD
([`client.py:367-369`](https://github.com/kwatra/obu-jtt808/blob/7ac62e044a88c0c7d50800896d846d22ee97f115/jtt808_simulator/client.py#L367-L369)).
No raw vehicle directory or live database was read for this investigation.
To confirm the physical cause, obtain a sanitized pair of body timestamp and
independently synchronized UTC receive time for a fresh fix (not queued replay),
plus the exact firmware's timezone documentation or approved read-back.

**Opt-in correction:** `JTT808_DASHBOARD_GPS_UTC_OFFSETS` maps individual terminal
IDs to signed integer offset minutes in the range -840 through 840. An empty map
preserves all existing interpretation. Only after confirming an individual
device emits IST, configure its ID with `330`. This synthetic example is not a
live terminal assignment:

```powershell
$env:JTT808_DASHBOARD_GPS_UTC_OFFSETS = '{"000000000001":330}'
```

The dashboard subtracts the configured offset from the stored location clock
before computing age, receive delay, quality flags, trail times and playback.
Responses remain UTC-qualified and the browser displays them in IST.
Detailed telemetry exposes the configured offset, or explicitly labels
the legacy UTC assumption. A mixed fleet can leave UTC simulator IDs unconfigured.
Real delay, replay, out-of-order fixes and bad device clocks still trigger the
existing thresholds; this is not warning suppression.

This is a read-only interpretation of all retained `0x0200` history for that ID.
It changes neither parser output, raw evidence, stored timestamps, schema,
deduplication keys, receive-time filters, event logs nor acknowledgements.
Unverified vendor `0x0FF0` window fields are not corrected by this setting.
Fixed offsets do not model daylight-saving transitions or a device whose clock
basis changed during its retained history. Incorrect configuration misstates
freshness; do not use it to hide unexplained skew. Removing the override restores
legacy dashboard interpretation without a data migration. No live override,
deployment, or OBU configuration change is authorized by this example.

### Map tiles and privacy

Leaflet 1.9.4 is vendored locally (including its BSD-2-Clause license), so the
dashboard does not load executable code from a CDN. No tile provider is enabled
by default: route geometry still renders on a neutral grid, and no operational
coordinates are disclosed to a third party.

For approved **local synthetic UI review**, use
`python -m tools.preview_dashboard --port 9111 --map-tiles`, keep the synthetic
banner/attribution visible, and confirm tiles actually load in the browser.
This is the repository's preferred review command, not a changed privacy
default: omitting `--map-tiles` remains the explicit offline/no-external-request
preview. Tile requests disclose the browser IP and displayed map area; approval
for synthetic review does not authorize live/production location disclosure.
See [the preview guide](simulator.md#synthetic-dashboard-review).

The official OpenStreetMap tile policy was rechecked on 29 August 2026. It permits
normal modest interactive use, but requires the exact HTTPS URL, visible
attribution, ordinary browser referer/caching behavior, and prohibits bulk
download/prefetch. It also says not to submit confidential data and offers no
SLA. See <https://operations.osmfoundation.org/policies/tiles/>. For a disposable
local simulator view, an operator may opt in with:

```powershell
$env:JTT808_DASHBOARD_TILE_URL = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png'
$env:JTT808_DASHBOARD_TILE_ATTRIBUTION = '© OpenStreetMap contributors'
$env:JTT808_DASHBOARD_TILE_ATTRIBUTION_URL = 'https://www.openstreetmap.org/copyright'
```

Do not use that public service for sensitive live bus locations without a
documented data/privacy decision. For this one-bus pilot, the operator approved
disclosure of viewed tile coordinates on 29 August 2026, so the AWS installer
enables this exact template and attribution whenever the authenticated dashboard
is enabled. Production beyond this pilot should use an approved
OSM-compatible provider under suitable terms or self-hosted tiles. The UI makes
only viewport-driven Leaflet tile requests and implements no prefetch, offline
download, geocoding, or tile proxy. Never put an API key, access token, user
credential, or other secret in a client-side tile URL; the dashboard rejects
URL user information and query parameters and returns its tile template to the
browser by design.

### Secure HTTPS deployment

The authenticated pilot has already been deployed; its current recorded release
and firewall belong in [the handoff](handoff.md#current-state), not in a duplicate
deployment claim here. The following describes the security design and
simulator-first installation path, not authorization to update the live bus VM.
Do not run generic `deploy/aws/provision.ps1` against that existing instance:
it replaces the complete firewall and can rewrite service configuration.

The AWS provisioner has an opt-in Caddy configuration for a public HTTPS entry
point. It keeps `JTT808_DASHBOARD_HOST=127.0.0.1`, opens only public TCP 443 for
the dashboard, and reverse-proxies to loopback port 9110. Port 80 remains closed;
Caddy obtains certificates through an HTTPS-compatible ACME challenge. Port
9110 and metrics port 9108 remain private. Caddy requires Basic Auth, suppresses
access logging, strips the browser's `Authorization` header before proxying, and
adds HSTS and `noindex` headers.

Basic Auth protects credentials in transit when used over HTTPS, but it is not
an identity platform: use a unique high-entropy password, distribute it through
an approved secret channel, and rotate it when access changes. A later
identity-aware proxy with MFA is preferable for a wider or longer-lived user
group. The password itself is never accepted by the deployment script. Generate
a bcrypt hash interactively with Caddy and keep the hash file outside this
repository.

For an installation without approved public exposure, use an approved
administrative SSH tunnel:

```powershell
ssh -i <SSH_KEY_PATH> -L 9110:127.0.0.1:9110 ubuntu@<STATIC_IP>
```

Then browse <http://127.0.0.1:9110/>. The server rejects non-loopback Host
headers (DNS-rebinding defense), has no CORS opt-in or mutating routes, suppresses
HTTP access logs, applies a restrictive Content Security Policy and related
browser headers, and sets dashboard/API responses to `no-store`.

Before live enablement: review and commit the exact source, back up the database,
confirm the AWS account/Region/instance, choose the static IP or point the
approved DNS A record at it, generate and securely retain the password, confirm
the tile-provider decision, and obtain explicit approval for the deployment and
firewall change. Run the full test suite on the deployed revision, deploy in the
approved window, verify ingest/acknowledgements and regulatory continuity, and
verify that unauthenticated HTTPS receives `401` while ports 80, 9110, and 9108
remain closed. When a DNS name is supplied, the provisioner refuses dashboard
enablement unless it already resolves to the static IP. When the IP is used
directly, Caddy requests Let's Encrypt's six-day `shortlived` certificate
profile and renews it automatically.

## Live dashboard mode (5 September 2026)

**Historical implementation note, not the current contract.** The first Live
release separated latest accepted reports from historical playback and introduced
retained-contact activity, ticking ages and five sorts. Its latest-marker
recentering and stacked Bus-status presentation were superseded. Current
behavior is consolidated in [Observed buses](#observed-buses-selection-and-inspection),
[refreshes](#report-periods-replay-and-refreshes) and
[shared fit](#shared-fit-and-empty-period-behavior).
Deployment/test observations remain in the
[handoff archive](handoff.md#historical-checkpoint-archive).

## Exact Live/Playback zoom correction (5 September 2026)

**Historical correction, subsequently superseded by the complete viewport
contract.** Observed root cause in the prior
[`6221557` source](https://github.com/kwatra/obu-jtt808/blob/6221557fce52754ff7ffae0c991a9237b24182e0/jtt808_server/dashboard_assets/dashboard.js#L592-L603):
only entry to Live captured the existing zoom; Playback rendered through
[`fitPlaybackRange`](https://github.com/kwatra/obu-jtt808/blob/6221557fce52754ff7ffae0c991a9237b24182e0/jtt808_server/dashboard_assets/dashboard.js#L873-L885),
which recalculated it and allowed Leaflet's default animation. The synthetic
DOM/Leaflet regression reproduced manual Live zoom 9 changing to 11 after entry
to Playback. Equal fitting options did not establish equal transition zoom.
That correction preserved numeric zoom, but did not yet preserve the full
geographic viewport.

The retained `tests/dashboard_zoom.js` entry point now tests the
[current shared fit and unchanged empty view](#shared-fit-and-empty-period-behavior),
not the retired zoom-only behavior. Run it against a directory containing served
static `index.html` and `dashboard.js` with synthetic data:

```powershell
node tests\dashboard_zoom.js <served-assets-directory>
```

This harness uses a Leaflet stub; it is not a real-browser geometry or live
vehicle-payload test. See [test layers](dashboard-ui-test-migration.md#test-layers-and-intentional-presentation-changes).

## Playback-reference viewport correction (5 September 2026)

**Historical correction; its fallback behavior is no longer current.**
The operator reported that **Last 24 hours** still showed different map windows.
A real Chromium/Leaflet reproduction found equal numeric zoom (8) but different
centers and geographic bounds: Live centered on the latest marker, whereas
Playback's fitted center came from the selected historical extent. Preserving
`getZoom()` alone did not preserve the map window. Full center/zoom/bounds
restoration replaced that contract. Later 6 September changes restricted fit
anchors to selected-period observations, removed latest-position and neutral-fit
fallbacks, and made replay follow the report period by default. Use
[Shared fit and empty-period behavior](#shared-fit-and-empty-period-behavior)
and [Report periods](#report-periods-replay-and-refreshes), not those older defaults.

The retained real-Chromium/Leaflet entry point and broad regression now verify
the current contract. Their exact scenario counts, geometry tolerances and
coverage limitations are in the [regression guide](dashboard-ui-test-migration.md).

## Per-bus replay history (6 September 2026)

`GET /api/dashboard?playback=all` optionally adds a `playback` object without
changing the existing report fields or their pagination. `playback=window`
instead applies the report's receive-time bounds; when the report scope is
`all`, those bounds are absent too. Omitting `playback` preserves the prior
response shape and avoids the extra reads.

The object contains `scope`, `from`, `to`, `per_bus_limit`, sanitized `locations`,
segmented `trails`, and `buses` metadata (`terminal_id`, `loaded_reports`,
`has_more`). Each selected terminal gets its own newest
`min(200, JTT808_DASHBOARD_MAX_LOCATIONS)` reports, unaffected by the global
`limit` or `before_id`. At most 50 terminals can be loaded in one replay;
larger requests must select a smaller subset. Buses with no reports have a
zero count rather than invented positions. `has_more` explicitly marks
truncated per-bus history. These are bounded samples, not complete trips.

The frontend requests `playback=window` by default with its resolved
**Last active >3bus** report window. Applying a report period resets an
explicit `playback=all` override.
The API's window filter is receive-time based; the browser additionally clips
corrected GPS timestamps to those same inclusive bounds in `HistoryTrack`.
The JSON report evidence is not discarded by that browser interpretation.
An all-time Report window removes both bounds even with `playback=window`.
Explicit history/selection actions reload replay; contact polls do not.
See [Report periods, replay and refreshes](#report-periods-replay-and-refreshes)
for empty periods, all-time overrides, gap skipping and reference markers.

All playback reads use the existing read-only SQLite connection and location
sanitizer. Ingestion, acknowledgements, schema and protocol support are unchanged.

Evidence: [`dashboard.py:55-111`](https://github.com/kwatra/obu-jtt808/blob/5e7fb9f17f959bd3bbe22cff272794b61b51e853/jtt808_server/dashboard.py#L55-L111)
and [`dashboard.py:487-520`](https://github.com/kwatra/obu-jtt808/blob/5e7fb9f17f959bd3bbe22cff272794b61b51e853/jtt808_server/dashboard.py#L487-L520);
bounded-query/pagination cases are in
[`test_dashboard_per_bus_replay.py`](../tests/test_dashboard_per_bus_replay.py).

## Opt-in observed-bus inventory (6 September 2026)

`GET /api/dashboard?fleet=all` adds `observed_buses`: the full current sanitized
Bus status for every retained observed terminal identity, including unselected
buses, heartbeat-only buses and rejected identities. It ignores the report
receive-time window, `limit` and `before_id`; each poll reads current retained
contact and latest accepted location data. `bus_status`, counts, reports and
optional replay remain restricted to the requested `terminal_id` selection.
The inventory supports keeping unchecked bus cards visible without placing
those buses on the selected map or replay.

Each entry has the existing `terminal_id`, `last_ping` and `latest_location`
shape. A recent rejected contact does not establish authentication or a fresh
GPS fix; absent locations remain null and invalid latest fixes never fall back
to older fixes. The existing sanitizer and query-only connection are reused;
raw bytes, authentication material, peer addresses and detailed errors remain
excluded. Inventory status is loaded once and the selected subset is derived
from it. Omitting `fleet` or supplying an empty value preserves the prior
response shape and selected-only status reads. Other nonempty values are
rejected; existing query and replay limits remain unchanged.

The API interprets omitted `terminal_id` values as all known terminals unless
`selection=none` is present. For **Deselect all**, the frontend sends that
explicit parameter, keeps fetching the sanitized fleet inventory, omits replay,
defensively masks selected fields/counts to empty and skips all-terminal event
requests. Do not infer none from an empty terminal list alone. The original
inventory implementation is recorded at:
[`dashboard.py:129-138`](https://github.com/kwatra/obu-jtt808/blob/5e7fb9f17f959bd3bbe22cff272794b61b51e853/jtt808_server/dashboard.py#L129-L138),
[`dashboard.js:612-628`](https://github.com/kwatra/obu-jtt808/blob/5e7fb9f17f959bd3bbe22cff272794b61b51e853/jtt808_server/dashboard_assets/dashboard.js#L612-L628),
and [`test_dashboard_fleet_inventory.py`](../tests/test_dashboard_fleet_inventory.py).

Current explicit-none handling is pinned at
[`dashboard.py:53-58`](https://github.com/kwatra/obu-jtt808/blob/ddbae457434274a276908cc3db85f7e69fc5ea74/jtt808_server/dashboard.py#L53-L58)
and [`dashboard.js:816-831`](https://github.com/kwatra/obu-jtt808/blob/ddbae457434274a276908cc3db85f7e69fc5ea74/jtt808_server/dashboard_assets/dashboard.js#L816-L831).

## Ten-minute movement activity and last-active presets

This is a read-only dashboard addition. Runtime changes are confined to
`jtt808_server/dashboard.py` and `dashboard_assets/index.html`,
`dashboard_assets/dashboard.js`, and `dashboard_assets/dashboard.css`.
No ingest, persistence, migration, protocol, authentication, vendor or deployment
configuration changes are needed.

### Meaning of activity and the three presets

**Last active >1bus**, **Last active >2bus**, and **Last active >3bus** mean
**at least** 1, 2 or 3 **distinct selected terminal IDs** in each qualifying
ten-minute bucket. The browser defaults to the third option before it knows
server time or the terminal inventory. All means all observed IDs; unchecked
IDs never count. Deselect all produces zero movement and no matching period,
while keeping the full observed-card/landmark inventory.

A moving report must be an accepted logical `locations` row with finite
reported `speed_kph > 0`, status mask `0x2` set, the sanitized `positioned`
field true, finite coordinates within geographic bounds, and coordinates not
both zero. Invalid, timezone-less and future receive/corrected-GPS timestamps
do not count. Neither contact/heartbeat/rejected frames, repeated report rows
from one terminal in a bucket, inferred speed, interpolated markers, nor route
lines create another moving bus. This does not change location deduplication.
The positioned mask is the existing JT/T 808 location-fix indicator, not ACC.

Buckets are aligned to UTC multiples of 600 seconds (also aligned to IST's
ten-minute marks) and are **[start, end)**. There is no continuity assumption:
three buses reporting movement at different instants in one bucket is not
evidence that they moved simultaneously or throughout that bucket. Gray means
**no qualifying moving reports in retained evidence**, not confirmed parking.

The resolver inspects all retained selected movement, not only the last
24 hours or newest 200 reports per bus. It returns the latest consecutive
run whose buckets each meet the threshold. A below-threshold/missing bucket
ends a run. It never bridges a quiet gap or substitutes an all-time/24-hour
report page when there is no match. Live latest evidence remains independent.
A run longer than 31 days is explicitly clamped to its **last 31 days**, with
the original run start and a UI notice retained. The inclusive API end is one
millisecond before the next bucket boundary, or the snapshot time when the
last bucket is still ongoing. An ongoing last bucket is labelled partial;
its future remainder is unavailable. A lone observation exactly at the bucket
start gets the smallest ordered request (one millisecond); this does not
create movement evidence in that following millisecond.

### The two clock bases and frozen editing

The **custom/report strip** counts by logical report `first_received_at` over
retained history, including outside the draft. Its domain can expand to older
selected activity as well as all observed contact landmarks. Those landmarks
remain contact evidence only, including unchecked buses.

The **playback strip** counts by corrected GPS time of reports received within
the applied receive window, additionally clipped to that window's GPS bounds
as the existing replay contract requires. Explicit all-time replay removes
those bounds. The existing per-terminal `gps_utc_offsets` is applied before
counting; no stored timestamps change. An old buffered GPS report can color
the received strip without coloring the same instant on the GPS strip.
Counts inspect complete relevant retained reports even when the displayed route
is only its separate newest-200-per-bus sample. The visible strip follows the
sampled replay axis and active trim; it does not invent missing route points.

Gray is 0, blue 1, green 2, purple 3, and orange 4+; the tooltip and accessible
text always give the **exact** count. Each strip is keyboard-focusable:
arrows inspect ten minutes, Page keys one hour, Home/End the displayed bounds.
Pointer/touch inspection does not change either native report handle. The
precise IST fields, native handles, Apply/Fit, playback reset/trim and viewport
contracts remain. Selected-region outlines do not hide colored bins.

Contact polls omit activity aggregation and cannot replace the frozen report
period, replay or activity. Paging pins the resolved receive bounds and keeps
the loaded activity rather than resolving again. Update history, a new preset,
or a selection change explicitly refreshes/resolves history. Changing replay
to all-time refreshes its activity while preserving a resolved report period.
Custom domain, dates and activity stay fixed while editing, including polls
and history updates; **Update history then reopen Custom** to use newer activity.
Changing selection makes an old custom activity snapshot unavailable until
reopened, so old selected counts cannot masquerade as the new subset.

### Opt-in API and coverage

`GET /api/dashboard?activity=1` adds an `activity` object; omission preserves
the former response shape and avoids these scans. Add `active_min=1|2|3` to
resolve a latest run before loading reports. It requires `activity=1`, default
`scope=window`, no explicit `from`/`to`, and no pagination cursor.

Examples (all values here are safe query controls, not credentials):

```text
/api/dashboard?fleet=all&playback=window&activity=1&active_min=3&limit=1
/api/dashboard?scope=all&playback=all&activity=1&limit=1
/api/dashboard?fleet=all&playback=window&activity=1&active_min=1&selection=none
```

Optional `selection=none` explicitly excludes selected fields and activity
without hiding `fleet=all` inventory. It cannot be combined with terminal IDs.
Otherwise omitted IDs still mean all; repeated `terminal_id` selects a subset.
Activity, like replay, accepts at most 50 selected buses.

`activity` contains:

- `as_of`, `bucket_seconds: 600`, a movement-basis description;
- `receive` and `playback` series, each with `clock`, `from` (earliest eligible
  timestamp/domain hint), `to`, `coverage_from`, `coverage_to`, `truncated`,
  and chronological sparse `bins: [[UTC_bucket_start, distinct_bus_count], ...]`;
- `resolved`, null for an ordinary bounded/all-time query, otherwise
  `minimum_buses`, `matched`, `from`, inclusive `to`, `end_exclusive`,
  `run_from`, `clamped`, and `partial_last_bucket` for a matching run.

Zero bins are omitted. An omitted bin is known zero only within coverage.
Null `coverage_from` means a complete retained-history scan with no lower
coverage cutoff, not proof the bus existed before its first report.
Each series returns at most 20,000 **nonzero** bins. If output is truncated,
`coverage_from` is the oldest returned bucket; earlier time is **unavailable**,
not zero. The latest-run resolver still uses the complete scan before this
output cap. Future portions beyond `coverage_to` are also unavailable.
No terminal IDs, coordinates, raw/parsed values or private fields occur inside
the new activity object.

No match returns `filters.scope="empty"` with null bounds, zero selected
history counts, empty report rows, and empty windowed replay. A client can pin
this result with `scope=empty` for subsequent contact/page requests, without
re-running the search. An explicitly chosen `playback=all` still overrides the
empty report period for replay only; it never fabricates report-table rows.
The browser requires the requested activity shape and displays a clear error
if absent, rather than silently loading 24 hours from an old server/mock.

Implementation evidence in this source: `dashboard.py:59-68` (opt-in validation),
`dashboard.py:114-155` (resolution before independent history reads),
`dashboard.py:242-326` (movement, sparse coverage and consecutive-run rules);
`dashboard.js:243-313` (cached real-time gradient and exact accessible counts),
`dashboard.js:816-954` (request/freeze/default handling). Tests and migration
details are in [the regression guide](dashboard-ui-test-migration.md#activity-default-migration).

Pinned deployed sources:
[`dashboard.py:242-325`](https://github.com/kwatra/obu-jtt808/blob/ddbae457434274a276908cc3db85f7e69fc5ea74/jtt808_server/dashboard.py#L242-L325),
[`ActivityStrip:243-313`](https://github.com/kwatra/obu-jtt808/blob/ddbae457434274a276908cc3db85f7e69fc5ea74/jtt808_server/dashboard_assets/dashboard.js#L243-L313),
and [`request/accept:816-954`](https://github.com/kwatra/obu-jtt808/blob/ddbae457434274a276908cc3db85f7e69fc5ea74/jtt808_server/dashboard_assets/dashboard.js#L816-L954).

## TLS modes and rotation

With `JTT808_TLS_CLIENT_AUTH=none`, the OBU validates the server certificate if
its firmware has a trust store; the server does not request a client
certificate. `optional` requests a device certificate but still admits clients
without one. `required` enforces mTLS against `JTT808_TLS_CA_FILE`. Application
authentication and the device allow-list remain enabled in every mode.

On Unix, send `SIGHUP` after atomically replacing certificate/key files and the
device registry. New TLS handshakes use the reloaded server certificate and new
connections use the reloaded registry. Existing sessions continue unchanged.
Because loading a new CA augments an existing `SSLContext`, use a rolling process
restart when removing/revoking an old client CA. On Windows, or when the process
manager does not deliver `SIGHUP`, use the same rolling restart for all changes.

Never commit private keys. The test suite generates an ephemeral CA, server
certificate, and client certificate in a temporary directory and deletes them.

## Run locally

```powershell
Copy-Item config\devices.example.json config\devices.json
$env:PILOT_OBU_AUTH_CODE = '<secret supplied securely>'

python -m jtt808_server --check-config
python -m jtt808_server --migrate-only
python -m jtt808_server
```

The service logs JSON to stdout. `GET /healthz` reports process liveness,
`GET /readyz` reports listener/database readiness, and `GET /metrics` returns
Prometheus text. Bind the metrics port to loopback or a management network only.
The Python process does not automatically load `.env`; Compose does. For a
complete host-native server plus simulated OBU session, including the matching
local allow-list, follow [`simulator.md`](simulator.md).

## Container deployment

```powershell
Copy-Item .env.example .env
Copy-Item config\devices.example.json config\devices.json
# Populate .env through the deployment secret mechanism and mount real certs
# only if TLS is enabled.
docker compose build
docker compose run --rm jtt808 --check-config
docker compose run --rm jtt808 --migrate-only
docker compose up -d
docker compose ps
```

The image runs as an unprivileged user with a read-only root filesystem and a
writable named volume only for SQLite. The Compose health check uses `/readyz`.
Back up with SQLite's online backup command or stop the service before copying;
do not copy only the main file while WAL writes are active.

## Firewall and network guidance

- Allow the plain device port only from the private APN/VPN ranges, or from the
  mobile operator's confirmed egress ranges during the one-bus public pilot.
- Allow the TLS port only from networks containing TLS-capable OBUs.
- Do not expose port 9108 to the public internet.
- Do not expose dashboard port 9110. Use a loopback SSH tunnel or the opt-in
  Caddy HTTPS entry point on 443.
- Permit established return traffic so `0x8100` and `0x8001` reach the OBU.
- Do not create any route or rule that intercepts, NATs, or replaces the
  regulatory AIS 140 destination. This service is for an added vendor-channel
  destination only.

## Verification

```powershell
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
python -m unittest tests.test_server.ServerTests.test_plain_and_tls_listeners_complete_real_pilot_flow -v
python -m unittest tests.test_simulator -v
```

The first command covers framing, escaping, checksum/length rejection, 2019
headers, acknowledgements, real Chemito capture samples, replay handling,
SQLite, plain TCP, TLS, generated certificates, and required mTLS. The second is
self-contained server-side smoke test for both listeners. The simulator suite
drives registration, server-issued authentication, heartbeat and locations from
a reusable client over plain TCP, verified TLS, and required mTLS, including
reconnect/replay deduplication.

The large historical capture is deliberately not copied into this standalone
repository. If an operator has the approved sanitized 807-frame dataset, its
integration test remains available without making the normal suite depend on
that private data:

```powershell
$env:JTT808_REFERENCE_CAPTURE_DIR = 'D:\approved-captures\31-jul-2026'
python -m unittest tests.test_capture_replay -v
```
