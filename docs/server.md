# JT/T 808 pilot server

> **Current dashboard contract:** use
> [Playback-reference viewport correction](#playback-reference-viewport-correction-5-september-2026).
> It supersedes the older Live-recentering and zoom-only/manual-retention notes
> retained below. For the deployed revision, rollback, current recorded firewall
> and unverified ingest continuity, start at the
> [5 September 2026 handoff checkpoint](handoff.md#resume-checkpoint-5-september-2026).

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

An enabled device must exist in the registry and, when configured, its source
address must match a device-specific CIDR. Registration returns the configured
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
dashboard's **Advanced** log viewer. Source-CIDR and device authorization are
evaluated after framing, so a complete bounded frame from a non-allow-listed
source is retained with `accepted=0` and a short error code such as
`device_not_allowed`. Accepted frames, checksum/body failures, truncated
candidates and oversized candidates are retained under the same configured
bounds. This is not an unbounded packet capture: TCP bytes that never form a
delimited candidate are counted only within the junk limit, connection and
rate-limit events remain in structured service logs, and raw bodies or
authentication material are never written to those service logs.
Traffic denied by an upstream AWS/network firewall never reaches this process
and therefore cannot appear in its ingestion log.

## Configuration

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
| `JTT808_DASHBOARD_GPS_UTC_OFFSETS` | `{}` | Opt-in JSON map of terminal IDs to body-clock UTC offset minutes, used only by the dashboard; see timestamp interpretation below |
| `JTT808_DASHBOARD_TILE_URL` | empty | Optional HTTPS `{z}/{x}/{y}` tile template; empty keeps external requests disabled |
| `JTT808_DASHBOARD_TILE_ATTRIBUTION`, `JTT808_DASHBOARD_TILE_ATTRIBUTION_URL` | empty | Required plain-text credit and HTTPS link when tiles are enabled |

## Operator dashboard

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
`scope` of `window` or `all`, timezone-qualified `from`/`to` receive timestamps,
a bounded `limit`, and a positive `before_id` pagination cursor. Interactive
windows cannot exceed 31 days; `scope=all` browses the complete retained history
in bounded pages. It returns only safe aggregates and selected location fields.
It never returns raw/body bytes, peer addresses/ports,
authentication material, arbitrary parsed payloads, event digests, or detailed
error text.

The three-dot **Advanced** menu opens a bounded historical ingestion-event
viewer backed by `GET /api/logs`. It renders sanitized JSON lines and supports
accepted/rejected filtering, the current terminal filter, selectable page size,
and cursor-based loading of older retained events. The raw-format view includes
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
- the latest positioned, non-zero fix plus the latest observation, so a newer
  zero/unpositioned report cannot masquerade as a valid location;
- GPS-versus-receive delay, altitude, speed, recorder speed, direction,
  mileage, ignition/fix state, satellite count, wireless signal strength,
  inferred supply voltage, alarm/status words and active bit positions,
  extended vehicle-signal bits, markers, chronological trail, and recent
  table;
- safe registration identity, decoded message-type inventory, the vendor `ES`
  integer, vendor time-window/counters marked as unverified, and the IDs and
  lengths (but never values) of undecoded location extensions; and
- explicit stale, zero-coordinate, out-of-order, receive/GPS clock-skew,
  future-timestamp, and unpositioned flags.

The two status cards, decoded-data section, each decoded-data detail card, map,
and retained-location table use native keyboard-accessible disclosure controls.
They start expanded and can be collapsed independently without stopping data
refresh; reopening the map recalculates its viewport size.
The outer **Telemetry and device details** panel is the deliberate exception:
it starts collapsed to keep the live map and status summary prominent.

Dashboard default-state update (5 September 2026): all dashboard disclosures
except **GPS-time trail** now start collapsed. The map remains expanded so the
selected buses and playback range are immediately visible. Its initial viewport
and subsequent playback-range-handle updates fit only actual points from the
selected playback tracks whose GPS times fall within the inclusive playback
start/end range, with a small margin; route gaps remain separate and are never
bridged or inferred for viewport fitting.

Bus-status addition (5 September 2026): **Bus status** is a second expanded-by-default
card, immediately below the map. It shows the stable Bus ID and raw terminal ID,
latest retained frame receive timestamp in IST with a ticking age (for example,
`5m56s ago`), last reported coordinates, location GPS time, and frame/telemetry
details. This is current retained activity for the selected terminals, independent
of the receive-time window, history pagination, and playback handles. No selected
terminals means all known terminals, consistent with the map.

The additive `bus_status` API field contains one record per selected known terminal,
with allow-listed latest-frame metadata and the existing safe representation of
its latest accepted location report. A ping may be a heartbeat or a rejected frame;
it does not establish authentication, a live connection, or a fresh fix. Location
receive/GPS times are shown separately because the last location can predate the
last ping. Zero or unpositioned latest reports are marked as having no valid fix,
not silently replaced by an older positioned report. Missing locations remain
explicit, GPS-quality warnings remain visible, and no place names are inferred or
reverse-geocoded. GPS time retains each terminal's existing dashboard-only clock
correction. Ping ages use the response's server time plus monotonic browser elapsed
time, not the browser's wall clock; future receive times are marked as clock-ahead
rather than clamped to zero. All data access remains read-only with no schema change.

Local UI refinement (5 September 2026): the dashboard groups bus selection and
history controls separately, exposes section links and a keyboard skip link, and
places the map ahead of playback and optional diagnostics. **Auto-refresh** can
be paused; automatic refresh also waits during playback rather than resetting a
running replay. Manual **Refresh now** still fetches current data. Invalid custom
IST ranges are explained before a request is sent. Playback has labelled start/end
times, **Reset range**, and **Fit selected range** controls, with explicit no-fix
and single-fix states. Map labels distinguish replay markers from the latest
plottable location in the current history page.

On narrow screens, Bus status and retained-location rows become labelled stacked
cards with every field still available. Playback details wrap instead of being
truncated, touch targets are enlarged, and event logs retain a bounded scrollable
dialog. Map and Bus status still start expanded; the other existing disclosures
stay closed. These changes can be tried without deployment using the synthetic
[local preview command](../README.md#local-dashboard-design-preview).

Local integration with `9844c29` (5 September 2026) supersedes the UI refinement
note's playback polling pause: the manual Auto-refresh toggle is retained, but
when enabled, Bus status keeps refreshing during Playback without changing the
historical range, viewport, or animation. The redesign preserves the newer
Live/Playback shared-viewport contract, inline live-activity dots and sortable
bus table. Fit selected range updates the shared reference and restores the
non-manual view indicator. These combined changes remain a local preview,
not evidence of a new deployment.

The terminal filter is a scrollable list of native checkboxes with **Select all**
and **Deselect all** buttons. Checked terminals produce repeated `terminal_id`
parameters for both dashboard and ingestion-log queries. No checked terminals
means no terminal filter, so **Deselect all still shows all data**, not an empty
result. Bus labels are assigned by sorted IDs across the complete terminal list,
so narrowing the selection does not renumber buses; raw IDs remain alongside the
checkbox labels and in detailed telemetry/playback views.
The browser initially selects **Last 24 hours** and initializes the custom inputs
to the same duration. The API also defaults to 24 hours; an explicit
`JTT808_DASHBOARD_DEFAULT_HOURS` override still controls API requests that omit
time bounds, not the browser's explicitly supplied range.
Displayed calendar timestamps, playback timeline labels and custom From/To
inputs use **IST (Asia/Kolkata, UTC+05:30)** regardless of the browser's timezone.
Custom inputs are converted from IST to UTC when constructing API queries.
The sanitized Advanced JSON event log retains its original UTC-qualified API
timestamps. Display timezone is independent of the device body-clock correction:
showing IST does not establish that an OBU encodes IST or remove skew warnings.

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
playback telemetry box clearly labels that source. Playback animates all selected
terminals concurrently against one GPS-time axis; no terminal selection means all
terminals. Deterministic `Bus 1`, `Bus 2`, and subsequent labels keep terminal
tracks distinguishable while detailed playback data retains the raw terminal IDs.
The timeline shows start, end, and intermediate time labels, and draggable range
handles constrain playback without changing the underlying query. Warning markers
remain available but are disabled by default; turning them on shows stale,
clock-skewed, out-of-order, and other flagged fixes.

Route number is not a field in the implemented standard `0x0200` location body.
The current physical Chemito OBU has not supplied it in any decoded message or
extension. The API and trail model are route-aware for a future explicitly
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

### Secure HTTPS deployment plan (not yet executed)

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

Until public deployment is explicitly approved, use the existing administrative
SSH path:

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

The map now defaults to **Live**. The adjacent **Playback** button and persistent
mode text distinguish current retained reports from historical playback. Live
uses the existing read-only `bus_status` response, independently of the history
window, pagination cursor and playback handles. It places one marker at each
selected bus's latest accepted location report only when that report is
positioned, non-zero, finite and in coordinate range. A newer invalid report
removes that bus's marker; it never substitutes an older fix or interpolates a
Live position. The Bus status row still explains the missing/invalid fix.

**Live activity is not GPS freshness:** a bus is green when its latest retained
frame was received from zero through **60.000 seconds** ago, inclusive. At
60.001 seconds it is non-live (gray). Missing, invalid or future receive times
are also non-live, not assumed current. Rejected frames count as retained pings;
green establishes neither authentication, a connected socket nor a fresh accepted
GPS position. GPS-age/skew/fix warnings and IST/corrected body timestamps retain
their separate meanings. Current ping state also colors bus labels during
Playback, but those positions remain explicitly historical.

The existing 30-second polling cadence is retained: it bounds database/network
load while automatically updating map positions and status rows. Only one
dashboard request can be in flight; intervening automatic refreshes are skipped.
Pending terminal/filter changes supersede the stale response and run once after
it finishes. Browsers supporting `AbortSignal.timeout` abort a request after
15 seconds and surface an error; the next poll retries. Older browsers retain
single-flight behavior but use their native network timeout.
Between responses, a one-second timer recomputes ping ages, green/gray labels,
status dots and Live-state sort order from server response time plus monotonic
browser elapsed time. Background-tab timer throttling can delay repainting;
the next tick uses elapsed time, not a count of timer callbacks. Polling means
new arrivals can take up to the polling interval plus request latency to appear;
this is not a push stream or proof of real-time delivery.

Live fits actual marker positions on first load and on return to Live. Later
refreshes reuse marker objects and only refit when changed coordinates leave
the viewport's inner margin. Panning or zooming pauses auto-fit without pausing
Live updates, with an explicit status message; clicking **Live** resumes fitting
and requests fresh data. Empty position sets leave an empty map, not an invented
location. Changing playback position or either range handle, or pressing Play
or Playback, visibly leaves Live. Background refreshes continue updating Bus
status but do not reset the historical tracks, range, viewport or running
animation. Applying filters/paging reloads that historical view. Return to Live
uses the newest retained reports, not the playback cursor. Existing concurrent
playback, within-segment interpolation and route-gap separation are unchanged.

Bus status defaults to **Last ping, descending**, with ascending terminal ID as
the deterministic tie-breaker. The sort and order selectors also support numeric
Bus ID, terminal ID, corrected location GPS time and Live state. Unknown time
values sort last in either direction. Sorting does not renumber the globally
assigned Bus labels or change terminal filters. Rows/labels use DOM text rather
than interpreting received fields as HTML. Map and Bus status remain the only
expanded panels by default; the browser's history default remains 24 hours.

Implementation: `jtt808_server/dashboard_assets/dashboard.js`
(`isLivePing`, `updatePingAges`, `renderLivePositions`, `compareBusStatuses`,
`setMapMode`, `loadDashboard`). Regression coverage:
`tests/test_dashboard_live.py` and `tests/dashboard_live.js`, alongside the
existing dashboard and bus-status tests. This release changes only dashboard
assets: no protocol, persistence, configuration, schema or API-contract changes.

Live zoom and table-layout follow-up (5 September 2026): initial Live zoom now
uses the same actual-point playback-range bounds, margin and maximum zoom as
Playback, rather than zooming farther into sparse current positions. Without
any playback points, it falls back to the actual current marker bounds.
Returning to Live carries the current map zoom across from Playback; clicking
Live to recenter also keeps a manually chosen zoom. Subsequent automatic
recentering changes the center only, not the zoom. Marker positions remain
latest accepted reports, independent of historical playback points. The
green/gray activity dot now sits directly beside each Bus ID, with an
accessible Live/Not live label and a tooltip, rather than occupying a separate
column. It is a status indicator, not a clickable control; Live-state sorting
and the exact 60-second activity rule are unchanged.

## Exact Live/Playback zoom correction (5 September 2026)

This supersedes the earlier Live zoom follow-up's transition behavior. Switching
Live -> Playback -> Live now preserves the effective Leaflet `map.getZoom()`
at each transition, including manually selected zooms above the range-fit cap.
Only the center may move. Explicit playback-range edits still fit actual
selected track points in the inclusive range, with the existing margin and
maximum zoom of 16; subsequent mode switches carry that resulting zoom unchanged.
Mode switches and same-query Live refreshes preserve the playback range by GPS
timestamp instead of resetting the handles to the whole history page. If those
timestamps leave the refreshed bounded page, the handles clamp to available
points. Explicit filter/page changes still initialize the new history range.

Initial Live rendering uses the selected playback extent, or valid latest
marker positions when history is empty. If neither has a usable latest marker,
the initial map zoom remains 4. Live polling never changes that zoom, including
when the first valid fix arrives later. It may recenter while auto-fit is enabled.
Pan/zoom still pauses automatic recentering; the Live button resumes it without
changing zoom. An outstanding filter response cannot overwrite a zoom selected
after its request began.

Observed root cause in the prior
[`6221557` source](https://github.com/kwatra/obu-jtt808/blob/6221557fce52754ff7ffae0c991a9237b24182e0/jtt808_server/dashboard_assets/dashboard.js#L592-L603):
only entry to Live captured the existing zoom; Playback rendered through
[`fitPlaybackRange`](https://github.com/kwatra/obu-jtt808/blob/6221557fce52754ff7ffae0c991a9237b24182e0/jtt808_server/dashboard_assets/dashboard.js#L873-L885),
which recalculated it and allowed Leaflet's default animation. The new synthetic
DOM/Leaflet regression reproduced manual Live zoom 9 changing to 11 after entry
to Playback. Equal fitting options did not establish equal transition zoom.
The correction uses explicit transition preservation and synchronous map zoom
operations, so deferred zoom animation cannot apply a stale fitted value.

`tests/dashboard_zoom.js` exercises actual registered mode/range/poll handlers
and records effective zoom immediately, after deferred callbacks, and for every
intervening map mutation. It covers initial rendering, both transition directions,
manual zoom, range edits, selected terminals, pending responses, empty history,
no-fix startup and Live polling. Run it against a directory containing served
`index.html` and `dashboard.js` to exercise deployed bytes with synthetic data:

```powershell
node tests\dashboard_zoom.js <served-assets-directory>
```

This harness is not a physical-browser rendering or live vehicle-payload test.
No server, protocol, configuration, registry, schema, auth or regulatory
destination changes accompany this frontend correction.

## Playback-reference viewport correction (5 September 2026)

This later correction supersedes the zoom-only transition contract above.
The operator reported that **Last 24 hours** still showed different map windows.
A real Chromium/Leaflet reproduction found equal numeric zoom (8) but different
centers and geographic bounds: Live centered on the latest marker, whereas
Playback's fitted center came from the selected historical extent. Preserving
`getZoom()` alone did not preserve the map window. The prior Live code also
retained its zoom across explicit history-filter changes and depended on a valid
latest marker before fitting, even when historical track points were available.

Both modes now use one Playback-derived viewport: Leaflet fits the selected
inclusive historical range, and the dashboard retains its effective center and
zoom. Initial load, explicit filter/page changes, and playback-range edits compute
that viewport. Clicking either **Live** or **Playback** restores it, rather than
preserving an arbitrary manual zoom or recentering on current bus positions.
The same-query viewport remains fixed during polling, including historical data
updates received while Playback is running. Manual pan/zoom is available for
inspection until a mode button or explicit range/filter action restores/refits
the reference view. Live markers and Bus status continue updating normally;
a current position outside the historical viewport does not drag that viewport.

Historical bounds do not depend on whether a latest report has a valid fix.
When no selected historical points exist, both modes use actual valid latest
positions as the fallback; with neither, both use the default zoom 4 view.
If history first becomes available through polling after that fallback, fitting
waits for an explicit mode action rather than moving the map during the poll.
No new location, route or valid fix is inferred.

`tests/dashboard_viewport_browser.js` uses the installed Chromium browser and
vendored Leaflet 1.9.4, not a map stub. It serves synthetic data on loopback and
compares actual zoom, center and all four visible bounds with an independent
Leaflet Playback fit at the same map dimensions. Coverage includes initial
24-hour rendering, repeated mode changes, one-hour -> 24-hour filter changes,
manual inspection, Live updates, invalid latest fixes, and narrowed playback
ranges. The ordinary DOM tests retain their unrelated assertions; their
zoom-only/manual-retention and Live-recentering expectations now assert the
explicit Playback-reference behavior instead.

The browser test uses Node.js 22+ built-ins and an installed Edge/Chrome binary;
`JTT808_TEST_BROWSER` can select another Chromium path. It requires no downloaded
browser, npm package, external tiles, live API data, or dashboard credentials.
Runtime changes are limited to `dashboard.js` and the explanatory HTML help text.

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

The frontend defaults replay to all retained time, keeps the report table's
24-hour default, and reloads replay on explicit history/selection actions, not
contact polls. Its all/none controls distinguish all terminals from no selected
terminals; the no-selection view masks report data and never requests
all-terminal logs. GPS-time replay preserves the existing clock correction,
quality flags and segment boundaries. Optional gap skipping changes the shared
clock only across intervals without selected-bus samples; it does not create
coordinates or align observations from different dates.

All playback reads use the existing read-only SQLite connection and location
sanitizer. Ingestion, acknowledgements, schema and protocol support are unchanged.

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
