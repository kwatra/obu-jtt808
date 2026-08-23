# JT/T 808 pilot server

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
