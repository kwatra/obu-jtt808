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

- Observed legacy JT/T 808-2011/2013-compatible Chemito header family.
- JT/T 808-2019 versioned headers and 20-digit terminal identities for the same
  implemented pilot message set.
- Registration `0x0100`/`0x8100`, authentication `0x0102`, terminal common
  response `0x0001`, heartbeat `0x0002`, location `0x0200`, and platform common
  response `0x8001`.
- Observed Chemito `0x0107`, `0x0B12`, `0x0FF0`, and all 17 captured location
  extensions. Unknown extensions remain lossless raw values.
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
| `deploy/aws/` | AWS CLI, cloud-init and host installation automation |
| `Dockerfile`, `compose.yaml` | Unprivileged container deployment and simulator profile |

## Resume on another machine

Start with [`AGENTS.md`](AGENTS.md) and [`docs/handoff.md`](docs/handoff.md).
Together they record the required reading order, non-negotiable regulatory/TLS
safety boundaries, last verification results, AWS deployment status, exact
first-run commands, known limitations, and the next pilot actions. A fresh clone
is sufficient; no required deployment secret or generated state is stored in
Git.

## Current dashboard and handoff checkpoint

The latest deployed runtime source is
[`d17933c5a35e0c5968835abdc04daaa8b47d612f`](https://github.com/kwatra/obu-jtt808/commit/d17933c5a35e0c5968835abdc04daaa8b47d612f)
(5 September 2026). Subsequent documentation-only commits do not imply a newer
runtime deployment. Read the dated
[resume checkpoint](docs/handoff.md#resume-checkpoint-5-september-2026)
for exact release/rollback paths, current firewall, operational evidence,
limitations, and the next agent's starting steps. Older deployment statements
in the guides are historical where this checkpoint explicitly supersedes them.

The dashboard starts in **Live**, with **Last 24 hours**, IST display and stable
Bus labels. Live and Playback share the full **Playback-calculated map window**:
center, effective zoom and visible bounds, not merely a zoom number. Live polls
update latest-position markers and Bus status without moving that window.
Mode buttons restore it after manual inspection; explicit filter or playback
range changes recalculate it. Invalid latest fixes do not erase valid historical
bounds. See the
[current viewport contract](docs/server.md#playback-reference-viewport-correction-5-september-2026).
Reload an already-open dashboard once after an asset deployment; API polling
does not reload its JavaScript.

For focused dashboard work:

```powershell
node --check jtt808_server\dashboard_assets\dashboard.js
python -m unittest tests.test_dashboard tests.test_bus_status tests.test_dashboard_live tests.test_dashboard_zoom tests.test_dashboard_viewport_browser -v
```

The real-browser regression uses Node.js 22+ and installed Edge/Chrome, with
`JTT808_TEST_BROWSER` available to select another Chromium executable. It runs
the actual vendored Leaflet against synthetic loopback data and compares zoom,
center and all four bounds; no npm dependencies, live credentials or vehicle
payloads are required. Its Python wrapper skips if a browser/Node is absent.
The ordinary full-suite command remains in [Tests](#tests).

The live pilot is already deployed: do not use the generic provisioner to update
it. The last rollout retained all old rows/schema and restored the exact
firewall, but **ingest continuity was unverified because no approved bus traffic
was present before or after the observation window**. UI acceptance is not
evidence of fresh bus traffic or regulatory portal continuity.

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

## Tests

```powershell
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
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

## Local dashboard design preview

To try the dashboard without AWS, device secrets, or a physical OBU:

```powershell
python -m tools.preview_dashboard --port 9111
```

Open <http://127.0.0.1:9111/>. The clearly labelled synthetic preview includes
four sample terminals, replayable tracks with reporting gaps, a stale bus, and
a rejected ping without a location. It uses a disposable temporary database and
the real read-only dashboard API. No device listener is opened, no production
configuration is read, and external map tiles remain disabled. The first two
sample buses keep generating stationary locations so refresh and ping ages can
be exercised. Stop with Ctrl+C to clean up the temporary database.

The command serves the current working-tree HTML/CSS/JavaScript, so refresh the
browser after editing assets. It neither publishes nor deploys the changes.

To opt into an OpenStreetMap basemap for the synthetic preview, run instead:

```powershell
python -m tools.preview_dashboard --port 9111 --map-tiles
```

Reload the browser after restarting the preview. This flag affects only the
preview process; it does not change production configuration. Tile requests go
directly from the browser to OpenStreetMap, disclosing the browser's IP address
and displayed map area. Attribution remains visible on the map. The default
command above still disables external tiles.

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

## From-scratch dashboard approval preview

The uncommitted dashboard rewrite replaces the application HTML, CSS and
JavaScript with a new operator console. It does not replace the read-only Python
API or vendored Leaflet, and it is not a deployed release. Start the synthetic
preview with the existing `python -m tools.preview_dashboard --port 9111`
command above; external map tiles remain off by default.

The left-hand bus list answers who has contacted the operational channel.
Selecting a bus opens its own latest retained ping, accepted location report,
device identity and safe vendor fields. A rejected ping can be recent without
being authenticated; a latest invalid position never falls back to an older
fix. OBU means onboard telematics unit. Its ACC/ignition and speed fields are
reported values, not proof of the bus's current physical state.

Live and Playback share the fitted history viewport. History controls select
receive time, while replay uses corrected GPS/body time. The bounded history
page, counts and replay stay fixed during automatic contact refreshes; use
**Update history**, **Apply**, or the page controls to replace them. Cursor
pages retain the same receive-time bounds. The map states how many reports
the page contains, and counts cover the full selected window rather than just
that page. Held replay positions across gaps are labelled; inspecting an
interpolated marker opens its source observation, not fabricated report data.

**Diagnostics** separates server/process totals, persisted activity and
history-window message outcomes. Report and diagnostic dialogs freeze their
opening snapshot so polling cannot close a disclosure during inspection.
The separate sanitized event viewer applies bus/status filters and pagination,
but explicitly does not apply the history time window. All display timestamps
and custom inputs use IST; the event JSON retains the API's UTC-qualified
timestamps. Voltage inference and vendor meanings remain marked unverified.

The ten existing UI-coupled methods have been migrated to the new controls
and controller without removing their behavioral cases. Their responsibilities,
intentional presentation changes and the preserved range-crossing interaction
are recorded in [the regression migration map](docs/dashboard-ui-test-migration.md).
Additional coverage lives in `tests/test_dashboard_rewrite.py` and
`tests/test_dashboard_rewrite_http.py`: the former exercises the new core and
real Chromium/Leaflet, and the latter checks the real Python HTTP boundary.
The historical deployed-dashboard contracts and release records elsewhere in
these guides are not evidence that this frontend has been published.

### Shared bus selection and playback visibility

**Select buses** applies uniformly to the observed-bus list, Live map and
Playback map, including while a selection refresh is pending or fails.
An empty selection means all observed terminals. The introductory marketing
banner has been removed; the refresh controls remain.

Playback keeps selected buses visible where reported coordinates exist.
Before a bus's first replay observation, outside the trimmed range, or when its
reports are absent from the bounded page, a blue-grey dashed **reference-only**
marker identifies the actual source and timestamp. A latest-report reference
comes from the frozen history snapshot, not subsequent contact polls. It is
not a claim about the bus's position at the replay clock and creates no route
line. Buses without usable coordinates remain explicitly listed as **unplaced**.
The shared fitted viewport includes these reference positions so selected buses
do not disappear off-screen. History is still paginated, not a complete trip.
See [the handoff](docs/handoff.md) for the actual deployed revision.

### Per-bus replay and explicit selection (6 September 2026)

This extends the visibility-only behavior above: playback now loads separate
timestamped history for every selected bus, independently of the report table's
global page. **Replay history** defaults to **All retained / per bus** so buses
last heard from more than 24 hours ago can replay too. It loads the newest 200
reports per bus (or the lower configured cap), not every retained report;
truncation is marked **partial history**. **Use report window** restricts replay
to the report table's receive-time window instead.

All buses share the actual GPS clock. They do not move simultaneously if their
observations occurred on different dates. The optional **Skip periods with no
reports** control jumps global gaps longer than the configured route-gap
threshold to the next recorded observation. Buses with no usable location
history cannot be animated. Contact polling preserves the loaded replay.

**Select all** checks all buses and includes future arrivals; **Deselect all**
clears all checkboxes. Applying an empty selection now means **no buses** across
the list, maps, reports and events, superseding the earlier empty-means-all
behavior. The read-only API contract is described in
[`docs/server.md`](docs/server.md#per-bus-replay-history-6-september-2026).

### Fit the selected period

Automatic fitting and **Fit selected range** use only selected buses' loaded
track observations received inside the applied **Report window** (for example,
24 hours), including its endpoints. All-retained playback can still contain
older buses, but those old positions do not widen the fitted viewport.
The report page supplies eligible track points too, independently of the
per-bus replay cap. Playback trimming remains effective within this period.
Latest-only markers are not fit anchors; if the selected period contains no
usable tracks, the map uses its neutral view instead of fitting old positions.
Live and Playback share this reference, and contact polls do not replace it.

### Inline bus-card selection

Each observed-bus card now has its own checkbox. Checking or unchecking it
immediately changes the map, replay, report and event selection. Unchecked
cards remain available below checked cards, with the chosen sort key and
direction applied independently inside both groups. **Select all** and
**Deselect all** sit above the cards; there is no selection dialog or Apply step.

Cards slide between positions over 320 milliseconds. A rapid reversal starts
from the card's current painted position rather than jumping, and routine
contact refreshes preserve the checkbox node and keyboard focus. Reduced-motion
preferences disable the slides. Unselected buses continue to receive current
contact updates through the opt-in `fleet=all` API inventory; they are excluded
from map/replay fitting and selected report/event results, not from the list.

### Period controls and fitting

Choosing a preset Report window applies it immediately. **Fit selected range**
also applies edited custom IST dates before fitting, rather than using the
previous window. Invalid dates remain an explicit error. Fit anchors never
include reference markers outside a trimmed playback range, even when those
reports arrived inside the report window. References can remain visible without
changing the fitted extent. If no usable tracks fall in the chosen period,
the neutral view is intentional; old bus positions do not substitute for them.

### Empty-period view (supersedes the neutral-fit fallback above)

When the chosen period contains no usable tracks, automatic fitting, **Fit
selected range**, and Live/Playback switches leave the current map view
unchanged. A prominent notice explains that no zoom fit was performed. Older
latest/replay markers remain available for inspection but do not set the zoom.
On a fresh page without any eligible tracks, the initial map view remains;
this is not a fitted extent. Selecting a period with usable tracks restores
normal fitting and hides the notice.

### Playback follows the period (supersedes the all-time default above)

Playback defaults to **Use report window**. Applying a Report window also
returns playback to that period, including after an explicit all-time override.
Each selected bus still loads its own bounded history independently of the
report table page. Windowed playback admits only GPS timestamps inside the
selected bounds, inclusively: a buffered report received recently cannot move
the playback start back several days. Such reports remain available in the
receive-time report table. An empty period has no playback fixes and disables
Play rather than falling back to older data. **All retained / overrides period**
is still available explicitly; alternatively choose the all-time Report window.
