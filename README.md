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
