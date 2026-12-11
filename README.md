# JT/T 808 pilot server and OBU simulator

This is a self-contained, deployable JT/T 808 ingest service and OBU client
simulator, built for the observed Chemito-style bus traffic. The server exposes
independently configurable plain TCP and TLS-wrapped listeners, validates and
persists frames, authenticates allow-listed devices, acknowledges pilot-critical
messages, and safely deduplicates retransmitted locations. The simulator drives
the full device flow over real sockets.

TLS is a transport wrapper, not part of the JT/T 808 application protocol. It
works only when the physical OBU firmware can initiate TLS. Otherwise retain the
plain listener inside a private APN, VPN, or equivalent layered private network.
Never modify or intercept the regulatory AIS 140 destination for this service.

## Supported scope

For a complete source-pinned inventory, see
[Server functionality](docs/server-functionality.md), including protocol,
storage, dashboards, CAN dictionaries, local APC imports and explicit limitations.

For proposed PM-eBus passenger-count JSON, see
[APC requirements and local imports](docs/apc-data.md). The read-only `/apc`
page displays operator-declared cumulative snapshots; live MQTT ingestion,
device mapping, reset rules and aggregated authority reports are not implemented.

- Observed legacy JT/T 808-2011/2013-compatible Chemito header family.
- JT/T 808-2019 versioned headers and 20-digit terminal identities for the same
  implemented pilot message set.
- Registration `0x0100`/`0x8100`, authentication `0x0102`, terminal common
  response `0x0001`, heartbeat `0x0002`, location `0x0200`, and platform common
  response `0x8001`.
- Observed Chemito `0x0107`, `0x0B12`, `0x0FF0`, and all 17 captured location
  extensions. Unknown extensions remain lossless raw values.
- Bounded CAN uploads `0x0705` and a dedicated read-only **CAN data** page;
  [CAN handling and interpretation limits](docs/can-data.md) distinguish
  retained records, metadata discrepancies and unverified J1939 candidates.
- Chemito binary APC uploads `0x0B19`: bounded decoding, existing device/session
  authentication and durable raw/decoded persistence before a success response.
  Binary APC is not converted into local JSON imports, locations or passenger totals;
  see [APC acceptance and its limits](docs/apc-data.md#authenticated-binary-apc-acceptance).
- Unencrypted application messages only. Non-zero application encryption and
  subpackaged messages are explicitly rejected as unsupported.
- Plain TCP plus optional verified TLS 1.2+ and optional/required mTLS.

This is not a blanket implementation of every message in every JT/T 808 edition.
See [server protocol and operations](docs/server.md) for the exact boundaries.

## Project layout

| Path | Purpose |
|---|---|
| `AGENTS.md` | Mandatory resume instructions, safety boundaries and verification |
| `jtt808_server/` | Parser, framing, service, persistence, auth, metrics and CLI |
| `jtt808_server/dashboard_assets/` | Vendored Leaflet and the dependency-free operator UI |
| `jtt808_simulator/` | Configurable plain/TLS/mTLS test OBU and CLI |
| `config/` | Device-registry and simulator examples; live files are ignored |
| `tests/` | Unit, generated-PKI, socket end-to-end and optional capture tests |
| `docs/server.md` | Protocol scope, configuration, TLS, storage and deployment |
| `docs/simulator.md` | Complete server/client bring-up and simulator JSON reference |
| `docs/pilot-runbook.md` | One-bus rollout, evidence, regulatory continuity and rollback |
| `docs/handoff.md` | Cross-machine project state, verified results and exact next actions |
| `docs/aws-lightsail-deployment.md` | AWS account/IAM setup and one-command Lightsail deployment |
| `docs/dashboard-deployment.md` | Existing-pilot overlay, SSH guard, backup, rollback and local state |
| `docs/can-data.md` | CAN upload parsing, historical read-only inspection, API and evidence boundaries |
| `docs/pm-ebus-obu-apc-reference.md` | Deduplicated tender requirements for OBU/APC, central communication and source-page appendix |
| `docs/authority-api.md` | Proposed HTTPS pull API for the Authority: endpoints, auth, access control, rate limit and 90-day window |
| `deploy/aws/` | Simulator-first AWS CLI, cloud-init and host installation automation |
| `deploy/aws/dashboard/` | Reusable guarded dashboard deployment and main-readback tools |
| `tools/check_doc_links.js` | Offline inline Markdown link/heading checker |
| `Dockerfile`, `compose.yaml` | Unprivileged container deployment and simulator profile |

## Supplied reference documents

The [reference-document index](docs/references/README.md) links the supplied
Chemito protocol PDFs and sanitized APC API document.

## Resume on another machine

Start with [`AGENTS.md`](AGENTS.md) and [`docs/handoff.md`](docs/handoff.md).
Together they record the required reading order, non-negotiable regulatory/TLS
safety boundaries, last verification results, AWS deployment status, exact
first-run commands, known limitations, and the next pilot actions. A fresh clone
contains the reusable code, not operator credentials or deployment state.
For the existing pilot, follow [the dashboard deployment guide](docs/dashboard-deployment.md)
to supply reviewed local settings, SSH trust material and a fresh baseline.

## Current dashboard and handoff checkpoint

The existing authenticated pilot dashboard is <https://13.234.212.151/>.
[Current state in the handoff](docs/handoff.md#current-state) is the single
deployment record: source commit, release/rollback paths, firewall, dated
observations and limitations. A newer Git commit alone does not prove deployment.
Historical checkpoints preserve evidence, not current operating instructions.

The Fieldnotes dashboard starts in **Live**, **Last active >3bus**, and
**Use report window** for playback. All times and custom inputs use IST.
Inline bus-card checkboxes select map, playback, report and event data.
Read the [operator guide](#dashboard-operator-guide) below for periods,
empty results, all-time overrides and fitting.
Refresh an already-open browser after an asset deployment; API polling does
not reload its JavaScript.

The latest-active presets mean **at least** 1, 2 or 3 selected buses reporting
movement in each consecutive ten-minute receive-time bucket. Both custom and
playback timelines show gray 0, blue 1, green 2, purple 3 and orange 4+, with
exact counts accessible by pointer, touch or keyboard. These count distinct
buses with movement reports, not continuous/simultaneous movement or proof of parking.
See [activity semantics](docs/server.md#ten-minute-movement-activity-and-last-active-presets)
for the separate clock bases, empty results and coverage limits.

For focused dashboard work:

```powershell
node --check jtt808_server\dashboard_assets\dashboard.js
python -m unittest tests.test_dashboard tests.test_bus_status tests.test_dashboard_live tests.test_dashboard_zoom tests.test_dashboard_viewport_browser -v
python -m unittest tests.test_dashboard_fit_period tests.test_dashboard_playback_period tests.test_dashboard_selection tests.test_dashboard_rewrite tests.test_dashboard_rewrite_http -v
python -m unittest tests.test_dashboard_report_window tests.test_dashboard_activity -v
```

The real-browser regression uses Node.js 22+ and installed Edge/Chrome, with
`JTT808_TEST_BROWSER` available to select another Chromium executable. It runs
the actual vendored Leaflet against synthetic loopback data and compares zoom,
center and all four bounds; no npm dependencies, live credentials or vehicle
payloads are required. Its Python wrapper skips if a browser/Node is absent.
The ordinary full-suite command remains in [Tests](#tests).

Do not use the generic provisioner to update this live pilot. Recent rollouts
preserved old rows/schema and restored the exact firewall, but **physical ingest
continuity remains unverified during quiet-fleet observations**. UI acceptance
is not evidence of fresh bus traffic or regulatory portal continuity.
The reusable tools now live in `deploy\aws\dashboard`; generated packages,
baselines, logs and watchdog records remain local and ignored. This tooling
promotion is not another AWS deployment.

## Local server and client

Requires Python 3.11 or newer. Runtime code uses only the standard library.
From this directory:

```powershell
Copy-Item config\devices.local.example.json config\devices.json
Copy-Item config\simulator.example.json config\simulator.json
New-Item -ItemType Directory -Force data | Out-Null
```

Terminal 1:

```powershell
$env:SIMULATOR_OBU_AUTH_CODE = 'local-only-change-me'
$env:JTT808_DEVICE_REGISTRY = 'config/devices.json'
$env:JTT808_DATABASE_PATH = 'data/simulator-smoke.sqlite3'

python -m jtt808_server --check-config
python -m jtt808_server --migrate-only
python -m jtt808_server
```

Terminal 2:

```powershell
python -m jtt808_simulator --config config/simulator.json --check-config
python -m jtt808_simulator --config config/simulator.json
```

The simulator learns its authentication code from the server's successful
registration response; the client configuration does not contain that secret.
For TLS/mTLS, capture replay, continuous traffic, reconnect and deliberate
duplicate modes, follow [the simulator guide](docs/simulator.md).

To add the read-only dashboard to the same local process, set this before
starting the server:

```powershell
$env:JTT808_DASHBOARD_ENABLED = 'true'
$env:JTT808_DASHBOARD_HOST = '127.0.0.1'
$env:JTT808_DASHBOARD_PORT = '9110'
```

Then open `http://127.0.0.1:9110/`. External basemap tiles are disabled by
default so location requests do not leave the machine. The map still shows the
received markers and trail, and the time selector can browse the complete
retained history using bounded pages. Configuration, data-quality rules,
tile-provider options, and the opt-in Caddy HTTPS deployment plan are in
[`docs/server.md`](docs/server.md#operator-dashboard).

With only one simulated bus, the three-bus default can legitimately have no
matching period. Select **Last active >1bus** or **Last 24 hours** to inspect
that simulator; this is not evidence of an ingest failure.

## Tests

For a bounded, operator-invoked source-IP rotation, see the
[one-command discovery and five-day address expiry guide](docs/source-ip-automation.md).
`deploy\aws\rotate-source-ips.ps1` defaults to a read-only plan; `-Execute` enables
the reviewed five-minute window. `-WindowMinutes` and `-StaleDays` are configurable.
This is separate from simulator provisioning and never changes an OBU destination.

For a deliberately temporary unapproved-device test, `-AllowUnknownTerminals`
adds registration-based test enrollment, including all-zero IDs. Authentication
stays enabled; new records and credentials are revoked at expiry, and test-only
IPs are not retained in the final firewall. See the
[test-window contract and identity limitations](docs/source-ip-automation.md#explicit-unknown-terminal-test-window)
before using this opt-in mode.

```powershell
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
node tools\check_doc_links.js
```

The normal suite is self-contained. It uses sanitized committed frame constants
and generates temporary CA, server and client certificates. If you separately
hold the approved sanitized 807-frame reference dataset:

```powershell
$env:JTT808_REFERENCE_CAPTURE_DIR = 'D:\approved-captures\31-jul-2026'
python -m unittest tests.test_capture_replay -v
```

Raw vehicle captures can contain location and identity data. They are excluded
from this repository and must remain under the pilot's access and retention
controls.

The documentation checker runs offline with the existing Node.js installation.
It checks inline local file/heading links in tracked and new non-ignored
Markdown files; it does not fetch external URLs or validate reference-style
or HTML links. It derives the repository from its own path rather than the
caller directory. Use `--help` for its optional `--root` argument.

## Local dashboard design preview

For local UI review without AWS, device secrets, or a physical OBU:

```powershell
python -m tools.preview_dashboard --port 9111 --map-tiles
```

Open <http://127.0.0.1:9111/>. The clearly labelled synthetic preview includes
four sample terminals, replayable tracks with reporting gaps, a stale bus, and
a rejected ping without a location. It uses a disposable temporary database and
the real read-only dashboard API. No device listener is opened and no production
configuration is read. The first two sample buses keep generating stationary
locations so refresh and ping ages can
be exercised. Stop with Ctrl+C to clean up the temporary database.

The command serves current working-tree assets and enables the approved
OpenStreetMap basemap for synthetic UI review. Confirm tiles and attribution
actually render; the flag alone is not visual evidence. Tile requests disclose
the browser's IP address and displayed map area to OpenStreetMap. This does not
change production configuration or authorize exporting live vehicle data.
Refresh the browser after editing assets; the preview neither publishes nor
deploys changes.

For an explicitly offline/no-external-request preview:

```powershell
python -m tools.preview_dashboard --port 9111
```

The tool and server remain privacy-safe by default: without `--map-tiles`, the
preview uses geometry only. Reload after restarting with different tile options.

## Docker Compose

```powershell
Copy-Item .env.example .env
Copy-Item config\devices.local.example.json config\devices.json
Copy-Item config\simulator.example.json config\simulator.json
# Replace SIMULATOR_OBU_AUTH_CODE in .env.

docker compose build
docker compose run --rm jtt808 --check-config
docker compose run --rm jtt808 --migrate-only
docker compose up -d jtt808
docker compose --profile simulator run --rm --no-deps simulator
```

Production setup, firewall guidance, health/metrics endpoints, TLS certificate
rotation, database handling and pilot rollback are covered in the three guides
under `docs/`.

## Dashboard operator guide

### Provisional test buses sharing an all-zero ID

On the `source-identity-v1` application release, all-zero terminal IDs use
`terminal-id@source-IP` as the bus key throughout locations, replay, selection,
activity and CAN. Nonzero terminals keep their existing identity across IP
rotation. These are **provisional source identities**, not verified physical buses.
Registration-only/rejected sources can have cards but no accepted locations.
See the [source-identity contract](docs/server.md#provisional-source-scoped-all-zero-identities)
for retained-history interpretation, the explicit source-IP disclosure, duplicate
handling and the unchanged temporary-enrollment boundary.

### Observed buses and selection

The bus cards show retained contact and latest accepted reports, not proof of
current connectivity or motion. A rejected ping can be recent without proving
authentication. An invalid latest fix never falls back to an older Live fix.
OBU means onboard telematics unit; ACC/ignition and speed are reported values.

Checkboxes select buses for maps, playback, report rows/counts and events.
Unchecked cards remain below checked cards for reselection. The chosen sort
key/direction applies within each group. Bus numbers come from the full sorted
terminal inventory, not the selected subset; a newly observed earlier terminal
ID can renumber them. They are UI labels, not a vehicle registry.
**Select all** includes future observed identities; **Deselect all** means no
buses, not all buses. Selection masks apply even while refreshes are pending
or fail. The API's optional `fleet=all` inventory keeps unchecked cards current.

Cards slide over 320 ms with interruption/reversal support, persistent checkbox
focus and scroll position. Reduced-motion preferences disable animation.
The separate report button opens a frozen inspection of contact, location,
device identity and sanitized vendor fields.

### Report window and playback

**Report window** filters receive timestamps. Presets apply immediately;
custom IST dates use **Apply** or **Fit selected range**. Invalid ranges show
an error. Counts cover the selected window, while report rows use bounded
cursor pages with pinned receive-time bounds.

**Replay history** defaults to **Use report window**. Applying a period resets
an all-time override. Each selected bus loads its own newest
`min(200, JTT808_DASHBOARD_MAX_LOCATIONS)` reports, independently of the report
page, for at most 50 buses. **Partial history** means this is not a complete trip.
Windowed playback also restricts corrected GPS/body timestamps to the selected
bounds, inclusively. Buffered old GPS reports remain report evidence but cannot
extend the windowed playback clock.

All buses share one GPS clock and follow their own observations; they cannot
move simultaneously when their reports occurred on different dates.
Interpolation stays inside reported segments. Optional gap skipping advances
across intervals with no selected-bus reports to the next observation.
An empty period displays **No fixes** and disables Play. For older trips,
choose a wider/all-time Report window or explicitly select
**All retained / overrides period** in Replay history.

Before-first, outside-range and latest-only markers are labelled reference
positions, not positions at the playback clock. They create no invented route
lines and may lie outside the fitted map. Unusable coordinates remain
**unplaced**. Interpolated-marker inspection opens its source report.

### Custom report-window handles

Choose **Custom IST range** for one receive-time track with an upper Start
handle and a lower End handle. Both remain reachable when their times coincide.
Exact IST date inputs synchronize with the handles, including milliseconds;
Arrow keys move one minute, Page keys one hour, and Home/End reach track bounds.
**Apply** or **Fit selected range** loads the draft; dragging never fetches.

Numbered marks and the scrollable legend identify every observed bus's last
contact **receive time**, including unchecked buses (muted), not GPS time.
Nearby contacts share a number, with individual ticks and exact legend times.
Legend **Start/End** buttons copy that contact into the draft without selecting
the bus. Missing, invalid or future contacts are labelled without a plotted time.
Contact does not establish a location, authentication, or an active connection.

Opening Custom uses the applied period (last 24 hours when coming from All
retained). The track includes older contacts, selected bounds and server time;
earlier exact inputs can expand it. The track and contact snapshot stay fixed
while editing/polling; reopen Custom to refresh landmarks. A track can span
more than 31 days, but the selected request still must be ordered and at most
31 days. Invalid drafts show an error, never silently widen history.

### Fitting and empty periods

The full-range behavior below applies to Live and to Playback with
**Fit only active buses** unchecked. Playback enables the active-only option
by default; its additional behavior is described next.

Fit uses selected buses' usable loaded track observations received within the
applied report window and active playback trim. Eligible report-page points
also contribute. Outside-range and latest-only reference markers never widen
the fit, even if older replay data is explicitly loaded.

Live and Playback share the complete fitted viewport: zoom, center and bounds.
Mode buttons restore a valid fit after manual inspection. If no qualifying
tracks exist, fitting and mode changes leave the current view unchanged and
show **No usable tracks in the selected period. No zoom fit performed.**
On an initially empty page, the initial map view is not a fitted result.
Older markers can remain visible for inspection without determining the zoom.

### Active-only playback fitting

In Playback, **Fit only active buses** appears beside **Fit selected range**
and starts checked. The camera follows current replay positions of selected
buses that have a usable report with OBU-reported speed above zero in the
preceding **10 corrected-GPS minutes**, including both endpoints. The rolling
window is clipped to the playback period/trim; receive-window restrictions still
apply. This is not the UTC-aligned bucket used to color the timeline.

Scrubbing, keyboard seeking and Fit update immediately. During Play, camera
updates are capped at five per second; the final instant is always handled.
Stationary, inferred-speed-only, future, invalid and reference-only evidence
cannot establish activity. Other selected buses remain available on the map
and in the observed table; the checkbox changes fitting, not selection.
With no qualifying activity, the current viewport stays unchanged and a notice
explains why. Uncheck to restore whole-range fitting; Live is unchanged.

This uses **loaded history**, not every retained location. Partial replay
samples can miss movement, so absence is not proof a bus was parked. An active
bus's displayed position can still be interpolated or held under the existing
replay rules. Contact polling does not re-fit a paused cursor. To inspect freely
while the replay clock advances, uncheck active-only fitting.

### Refreshes, diagnostics and evidence

Automatic 30-second updates refresh contact/Live markers without replacing
frozen history, replay or its viewport. Ages tick between requests.
**Update history**, period changes and paging replace the relevant history;
newer manual map inspection survives delayed filter responses. Dashboard
requests are single-flight and use a 15-second fetch deadline. Errors retain
the prior snapshot with an explicit warning, not a success-shaped fallback.

**Diagnostics** distinguishes process totals, persisted activity and selected
history-window outcomes. Report/diagnostic dialogs freeze their opening data.
The sanitized ingestion-event viewer applies bus/status filters and pagination
but deliberately not the report time window. Event JSON keeps UTC-qualified
API timestamps; other displayed times and custom inputs use IST.
Voltage inference and undecoded vendor meanings remain explicitly unverified.

See [the server reference](docs/server.md#operator-dashboard) for API and
privacy boundaries, and [the regression guide](docs/dashboard-ui-test-migration.md)
for controller, HTTP, real-browser and historical migration coverage.
