# JT/T 808 OBU client simulator

`jtt808_simulator` is a runnable test OBU for the pilot server. It opens a real
TCP connection, registers with `0x0100`, extracts the authentication code from
the successful `0x8100` response, authenticates with `0x0102`, sends heartbeat
`0x0002` and location `0x0200` messages, and validates every `0x8001` response.
It can use plain TCP, TLS with server verification, or mTLS.

The simulator does not configure or contact any OBU, vendor, regulatory, or
state endpoint. It connects only to the host and port in its own JSON file.

For the existing AWS pilot's recorded release/firewall and verification limits,
read [the current handoff](handoff.md#current-state). Local simulator or browser
success does not prove physical-bus ingest or regulatory continuity.

## Fastest local bring-up (PowerShell)

Use two terminals from the repository root. Python 3.11 or newer is required;
the runtime itself has no third-party dependencies.

One-time setup:

```powershell
Copy-Item config\devices.local.example.json config\devices.json
Copy-Item config\simulator.example.json config\simulator.json
New-Item -ItemType Directory -Force data | Out-Null
```

Terminal 1 — server:

```powershell
$env:SIMULATOR_OBU_AUTH_CODE = 'local-only-change-me'
$env:JTT808_DEVICE_REGISTRY = 'config/devices.json'
$env:JTT808_DATABASE_PATH = 'data/simulator-smoke.sqlite3'
$env:JTT808_TLS_ENABLED = 'false'

python -m jtt808_server --check-config
python -m jtt808_server --migrate-only
python -m jtt808_server
```

Terminal 2 — simulator:

```powershell
python -m jtt808_simulator --config config/simulator.json --check-config
python -m jtt808_simulator --config config/simulator.json
```

The finite sample sends one registration, authentication and immediate
heartbeat plus five locations, then exits zero with a summary similar to:

```json
{"acknowledgements":8,"authentications":1,"heartbeats":1,"locations":5,"registrations":1,"replayed_locations":0,"sessions_completed":1,"status":"complete"}
```

The server logs each accepted frame as JSON. Inspect local persistence with:

```powershell
python -c "import sqlite3; c=sqlite3.connect('data/simulator-smoke.sqlite3'); print(c.execute('select count(*) from raw_frames').fetchone()); print(c.execute('select count(*) from locations').fetchone())"
Invoke-RestMethod http://127.0.0.1:9108/readyz
Invoke-WebRequest http://127.0.0.1:9108/metrics | Select-Object -Expand Content
```

`.env` is read by Docker Compose, not automatically by the Python process.
That is why the host-native commands set environment variables explicitly.
The client never needs `SIMULATOR_OBU_AUTH_CODE`: the server keeps that secret
and sends it in the standard registration response, just as it does for an OBU.

## Docker Compose bring-up

Create local, git-ignored runtime files:

```powershell
Copy-Item .env.example .env
Copy-Item config\devices.local.example.json config\devices.json
Copy-Item config\simulator.example.json config\simulator.json
```

Replace `SIMULATOR_OBU_AUTH_CODE` in `.env` with a disposable local value, then:

```powershell
docker compose build
docker compose run --rm jtt808 --check-config
docker compose run --rm jtt808 --migrate-only
docker compose up -d jtt808
docker compose ps
docker compose --profile simulator run --rm --no-deps simulator
docker compose logs jtt808
```

The profile overrides the sample's host to the Compose service name `jtt808`.
The host remains `127.0.0.1` when the same JSON is run directly. Stop the local
stack with `docker compose down`; omit `-v` unless intentionally deleting the
SQLite volume.

## Simulator configuration

Start from `config/simulator.example.json`. The server allow-list and client
must use the same terminal identity. Legacy traffic requires 12 decimal digits;
JT/T 808-2019 traffic requires 20.

| JSON path | Meaning |
|---|---|
| `server.host`, `server.port` | The only destination the simulator contacts |
| `server.transport` | `plain` or `tls` |
| `server.connect_timeout_seconds` | TCP/TLS connection deadline |
| `server.response_timeout_seconds` | Deadline for each platform reply |
| `terminal.terminal_id` | Must exist in `config/devices.json` |
| `terminal.edition` | `legacy` for observed Chemito headers; `2019` for versioned headers |
| `terminal.protocol_version` | Version byte used only when edition is `2019` |
| `terminal.*` | Synthetic registration fields sent in `0x0100` |
| `traffic.location_count` | Number of logical locations per session |
| `traffic.continuous` | Keep sending until Ctrl+C; otherwise use the finite count |
| `traffic.location_interval_seconds` | Delay between locations |
| `traffic.heartbeat_interval_seconds` | Periodic heartbeat interval; zero disables periodic heartbeats but retains the post-auth heartbeat |
| `traffic.sessions` | Number of full connect/register/auth/disconnect sessions |
| `traffic.replay_each_location` | Extra identical bodies sent with new serials, for dedup testing |
| `traffic.start_time` | Fixed ISO-8601 body timestamp for deterministic replay, or `null` for current UTC |
| `traffic.timestamp_step_seconds` | Body timestamp increment per synthetic fix |
| `traffic.include_chemito_extensions` | Add all 17 location TLVs observed in repository captures |
| `traffic.location_source` | `synthetic` or `capture` |
| `traffic.capture_path` | `.Log` file or directory when the source is `capture` |
| `traffic.capture_limit` | Limit capture locations loaded; zero means all |

Command-line `--host`, `--port`, and `--transport` override only the endpoint,
which is useful in containers. Unknown JSON keys are rejected so misspellings
cannot silently change a test.

### Ten-point route between custom locations

Supply both route endpoints as `LATITUDE,LONGITUDE`:

```powershell
python -m jtt808_simulator `
  --config config\simulator.json `
  --start-location "12.963634,77.738725" `
  --end-location "12.960048827348318,77.7408327457949"
```

The endpoints are included and eight points are linearly interpolated between
them. This route override selects synthetic finite traffic, one session, exactly
10 locations and no replay. The configured location interval and timestamp step
still apply. Either supply both endpoint arguments or neither. Endpoint
coordinates must use valid latitude and longitude ranges.

### Deterministic replay/dedup exercise

Synthetic body timestamps are encoded as UTC, including when `traffic.start_time`
has an explicit offset: `2026-08-27T17:30:00+05:30` produces BCD wall-clock digits
for `2026-08-27T12:00:00Z`. An IST-qualified input therefore does not simulate a
device that puts IST wall time on the wire. Leave synthetic simulator IDs out of
`JTT808_DASHBOARD_GPS_UTC_OFFSETS`; applying `330` to UTC traffic would make the
dashboard fix appear 5.5 hours too old. Capture replay retains the captured body
digits and needs independent evidence of the original device's clock basis.
See [dashboard timestamp interpretation](server.md#timestamp-interpretation-and-the-55-hour-warning)
for the opt-in read-only correction and its evidence limits.

Set:

```json
{
  "sessions": 2,
  "reconnect_delay_seconds": 0,
  "replay_each_location": 1,
  "start_time": "2026-07-31T12:34:38Z"
}
```

inside `traffic`. The simulator sends each location twice in each of two socket
sessions, with a different JT/T 808 serial each time. The server should retain
every raw frame but only one logical location for each unique body. This proves
deduplication is independent of socket, arrival time, and message serial.

### Sanitized repository capture replay

To reuse an operator-supplied sanitized 31 July capture dataset without replaying
its terminal identity or authentication data:

```json
"traffic": {
  "location_source": "capture",
  "capture_path": "D:/approved-captures/31-jul-2026",
  "capture_limit": 10,
  "location_count": 10,
  "continuous": false,
  "location_interval_seconds": 0,
  "heartbeat_interval_seconds": 30,
  "sessions": 1,
  "reconnect_delay_seconds": 0,
  "replay_each_location": 0,
  "start_time": null,
  "timestamp_step_seconds": 30,
  "latitude": 0,
  "longitude": 0,
  "latitude_step": 0,
  "longitude_step": 0,
  "altitude_m": 0,
  "speed_kph": 0,
  "direction_degrees": 0,
  "mileage_km": 0,
  "satellite_count": 0,
  "signal_strength": 0,
  "supply_voltage_v": 0,
  "include_chemito_extensions": true
}
```

The capture directory is operator-supplied and intentionally excluded from this
standalone repository. Only valid unencrypted `0x0200` bodies are selected. Each is put under the
configured simulator identity and a fresh serial; registration/authentication
frames and captured peer addresses are never replayed.

## Optional paired APC packets

APC means automatic passenger counting. To send a synthetic Chemito binary
`0x0B19` report after each logical location (and its optional location replays),
add this top-level object to your simulator JSON:

```json
"apc": {
  "enabled": true,
  "line_number": 885,
  "apc_upload_type": 0,
  "business_type": 1,
  "station_number": 3,
  "station_serial_number": 1,
  "manual_trigger": false,
  "reissued": false,
  "station_type": "ordinary",
  "mileage_km": 0,
  "door_location": 1,
  "current_passengers": 25,
  "passengers_get_on": 8,
  "passengers_get_off": 3
}
```

Run the same `--check-config` and simulator commands shown above. Omitting `apc`
or setting `enabled` to `false` preserves location-only traffic. The example
values above are the defaults except for `enabled`, which defaults to `false`.
The result summary adds `apc_reports` (zero when disabled), counting only APC
reports whose `0x8001` reply matches the serial/message ID and has result zero.
An APC rejection, malformed/mismatched reply or response timeout fails the run.

| APC field | Allowed values / meaning |
|---|---|
| `line_number`, `station_number` | Unsigned 32-bit reported identifiers, fixed for the run |
| `apc_upload_type` | 0 count, 1 closing timeout, 2 power-down reboot, 3 abnormal dropout |
| `business_type`, `station_serial_number` | Unsigned byte; business type 1 is the vendor's UP reference |
| `manual_trigger`, `reissued` | Boolean flag bits, not instructions to trigger a sensor or replay |
| `station_type` | `ordinary`, `start` or `end` |
| `mileage_km` | Independent fixed APC value, 0-6553.5, rounded to 0.1 km; not the location mileage extension |
| `door_location` | 1-8; no inferred front/back mapping |
| `current_passengers`, `passengers_get_on`, `passengers_get_off` | Independent unsigned 16-bit values, fixed for the run |

APC uses the configured terminal/header edition, transport and fresh serials.
Finite/continuous location timing and reconnect sessions also govern APC;
there is no independent APC timer or APC-only mode. Location replay does not
multiply APC reports. Capture mode still loads only location bodies and pairs
them with **synthetic configured counts**, never captured passenger evidence.

The 47-byte APC body copies coordinates, altitude, speed, direction and the fix
flag from its paired location. Both APC start/end clocks equal that location's
body clock, representing an instantaneous synthetic snapshot. Synthetic clocks
use UTC as described above; captures retain their original digits. The vendor
format itself declares no timezone or count/reset semantics. Counts are not
incremented, summed or reconciled as occupancy.

Southern/western location flags are rejected because their APC encoding is
unverified. Altitudes above 32767 cannot fit APC's signed 16-bit field and are
rejected rather than wrapped. Invalid APC coordinates, directions and calendar
values are rejected too. Each pair is constructed/validated before its location
is sent; a later invalid pair stops the run, retaining earlier acknowledged
traffic. No APC extensions are emitted. The server and its authorization/
persistence behavior are unchanged, and binary reports **do not populate**
the JSON-import `/apc` page or create locations. See the
[binary APC contract](apc-data.md#chemito-binary-apc-sample-and-decoder-contract-test)
and [acceptance limits](apc-data.md#authenticated-binary-apc-acceptance).

Implementation: [`APCConfig`](../jtt808_simulator/config.py),
[`build_apc_body` and sending flow](../jtt808_simulator/client.py);
new regressions are in [`test_simulator.py`](../tests/test_simulator.py).
This option neither changes a physical OBU nor authorizes deployment or live
synthetic-data injection.

## TLS and mTLS client setup

TLS here is a transport wrapper around unchanged JT/T 808 bytes. Configure it
only against the server TLS listener:

```json
"server": {
  "host": "127.0.0.1",
  "port": 6808,
  "transport": "tls",
  "connect_timeout_seconds": 10,
  "response_timeout_seconds": 10
},
"tls": {
  "ca_file": "certs/ca.crt",
  "server_hostname": "localhost",
  "client_certificate_file": null,
  "client_key_file": null,
  "minimum_version": "TLSv1.2",
  "insecure_skip_verify": false
}
```

`ca_file` must trust the server chain, and `server_hostname` must match the
certificate. For required mTLS, set the client certificate and matching key.
The Compose container sees those paths under `/app/certs`. Never commit private
keys. `insecure_skip_verify` exists only for disposable local diagnostics and
must remain false in a pilot.

The TLS listener does not imply a physical OBU supports TLS. Unless the exact
firmware is proven to initiate TLS and validate the chosen certificate, retain
the plain listener and protect it with a private APN, VPN, or equivalent layered
network. Never modify or intercept the regulatory destination to test TLS.

## Automated whole-flow verification

```powershell
python -m pip install -r requirements-dev.txt
python -m unittest tests.test_simulator -v
python -m unittest discover -s tests -v
```

The focused suite generates an ephemeral CA/server/client PKI and verifies:
legacy and 2019 client frames, Chemito extensions and escaping, config rejection,
capture-body loading, registration-issued authentication, heartbeat/location
acknowledgements, plain TCP and verified TLS concurrently, required mTLS,
reconnects, new-serial replay, and persistence deduplication. The generated keys
exist only in a temporary test directory and are deleted automatically.

## Synthetic dashboard review

For local UI approval without a device listener, registry secrets, AWS or a
physical OBU, use the repository's preferred synthetic review command:

```powershell
python -m tools.preview_dashboard --port 9111 --map-tiles
```

Open <http://127.0.0.1:9111/> and confirm both the **SYNTHETIC PREVIEW** banner and
OpenStreetMap attribution/tiles actually render. This uses the real read-only
dashboard API over a disposable synthetic SQLite database; it is not a
JT/T 808 socket smoke test. Four synthetic terminals include replayable tracks
with gaps, stale reports and a rejected ping without a fix. Two terminals
continue producing stationary locations. Stop with Ctrl+C; the tool removes its
disposable database. Implementation:
[`preview_dashboard.py:29-78`](https://github.com/kwatra/obu-jtt808/blob/5e7fb9f17f959bd3bbe22cff272794b61b51e853/tools/preview_dashboard.py#L29-L78),
[`preview_dashboard.py:102-172`](https://github.com/kwatra/obu-jtt808/blob/5e7fb9f17f959bd3bbe22cff272794b61b51e853/tools/preview_dashboard.py#L102-L172).

The server and preview default remain **external tiles off**. For an explicitly
offline/no-external-request review, omit `--map-tiles`. Opting in discloses the
browser IP and displayed map area to OpenStreetMap; approval for local synthetic
review does not authorize exporting live/production locations. If the provider
is unavailable, report the missing basemap rather than claiming the grid-only
view is a completed map review.

The dashboard starts with **Last active >3bus**: the latest consecutive
ten-minute receive buckets containing movement reports from at least three
selected buses. This is not a request for the latest three contacts. A
single-bus socket smoke test may have no matching default period; choose
**Last active >1bus** or **Last 24 hours** to inspect it. The preview's
subsequent stationary reports update contact, not moving-bus counts.

Use [the operator guide](../README.md#dashboard-operator-guide) for the current
interaction contract. A concise review checklist:

1. Toggle inline card checkboxes: unchecked cards stay below selected cards.
   Exercise all five sorts in both directions, Select all and Deselect all.
   None empties maps, playback, reports/counts and events, not the observed rail.
2. Choose a Report window preset; it applies immediately. Custom IST dates use
   Apply or Fit. Replay defaults to Use report window, per bus and independent
   of report pages; applying a period resets an all-time override.
3. Inspect an empty period: Play is disabled and no older history is substituted.
   With no fit anchors, the viewport stays unchanged and the no-fit notice is
   visible. A startup neutral map is not a fitted result.
4. Fit a populated period/trim in both modes. Latest-only/outside-range references
   cannot widen it. Contact polls update current cards/Live positions without
   replacing historical tracks, replay or the viewport.
5. Inspect the ten-minute activity strips on Custom and Playback: gray 0,
   blue 1, green 2, purple 3, orange 4+. Pointer/touch/keyboard gives exact
   counts. The custom strip uses receive time; playback uses corrected GPS time.
   Unchecked buses do not count, and unavailable coverage is not displayed as zero.

This visual review is separate from deterministic browser fixtures and real
socket tests. Run the focused suites documented in the
[regression guide](dashboard-ui-test-migration.md#reproduction); report actual
results and skips rather than inferring them from a working preview.

Deployment helpers are documented separately in
[the dashboard deployment guide](dashboard-deployment.md). A simulator run or
local preview does not authorize an AWS operation.
