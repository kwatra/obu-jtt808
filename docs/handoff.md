# Project handoff and resume guide

Last updated: 2 September 2026.

This is the starting point for a new machine or Codex task. The canonical
private repository is <https://github.com/kwatra/obu-jtt808>. Read `AGENTS.md`
and then the documents in its mandated order before changing or deploying
anything.

## Current outcome

This repository contains the one-bus JT/T 808 pilot server, simulator, AWS
automation, operational runbooks, and the secure operator dashboard. The
service retains raw arrivals (including rejected and duplicate frames), stores
accepted locations in SQLite, and preserves the observed Chemito legacy
JT/T 808-2011/2013-compatible flow as well as the implemented 2019 versioned
header flow. Its core safety and protocol invariants remain non-negotiable;
see `AGENTS.md` and `docs/server.md`.

The current remote `origin/main` includes these dashboard releases:

- secure, read-only dashboard and loopback-only JSON API;
- Caddy HTTPS reverse proxy with Basic Auth, public TCP 443 only, and no public
  dashboard or metrics ports;
- Leaflet 1.9.4 vendored locally, bounded history queries, time filters,
  quality/freshness flags, speed-aware trail playback, per-panel disclosure
  controls, and keyboard-accessible UI;
- a sanitized Advanced ingestion-event viewer. It deliberately does **not**
  expose raw bytes, parsed payloads, peer addresses, authentication material,
  or error details; and
- a specific bus-source-IP discovery/rotation runbook.

## Live pilot status

The live one-bus pilot exists. This corrects the obsolete pre-deployment state
that was recorded in the original handoff.

- AWS account: `048364544825`; Region: `ap-south-1`.
- Lightsail instance: `obu-jtt808-pilot`; static IPv4: `13.234.212.151`.
- Physical terminal: `009217030975`, using the separate approved operational
  destination. Do not modify, proxy, replace, redirect, or inspect a
  regulatory/state/AIS 140 destination.
- The dashboard is live at `https://13.234.212.151/`, behind Caddy Basic Auth.
  Its bcrypt password hash is intentionally not in Git. Never request, print,
  commit, or put the plaintext password/hash in a command line or chat.
- TCP 443 is public for the authenticated dashboard. TCP 80 is closed. TCP
  9110 (dashboard) and 9108 (metrics/health) stay bound to loopback. Preserve
  these boundaries.
- The ordinary JT/T 808 listener is TCP 6807 and is restricted to the currently
  approved physical-bus source `223.237.28.90/32`. The full rotation record,
  prior source, exact port set, AWS operation IDs, and required 15-minute
  discovery safety window are in
  [`bus-source-ip-rotation.md`](bus-source-ip-rotation.md). The short future
  invocation is: **“Rotate the bus source IP.”**
- The operator confirmed the state portal was healthy during the pilot work.
  Treat that as historical evidence, not a current health check; verify
  regulatory continuity before any OBU-related change.
- OpenStreetMap standard tiles were explicitly approved for this one-bus,
  authenticated pilot on 29 August 2026. The deployment configures the
  documented HTTPS template and attribution. For a wider deployment, revisit
  the provider/privacy decision and terms.

The last recorded deployed application revision was `79901c1` (`Make dashboard
panels collapsible`). Repository `origin/main` is currently at `a6e634b`
(`Add animated speed-aware route playback`), which is newer. Do **not** assume
that `a6e634b` is deployed: read `/etc/obu-jtt808/deployed-commit` on the VM
before planning any release. A release needs explicit user approval; this
handoff update does not authorize one.

## Critical deployment warning

Do not run `deploy/aws/provision.ps1` blindly against the physical-bus instance.
It uses `put-instance-public-ports`, which replaces the complete Lightsail port
set and would set TCP 6807 to the invoking workstation's source CIDR. That can
interrupt the bus. It is suitable for the simulator-first workflow documented
in `docs/aws-lightsail-deployment.md`, but a live-bus firewall change must use
the reviewed port set and the process in `docs/bus-source-ip-rotation.md` (or a
separately reviewed equivalent). Always read back account, Region, instance,
and every proposed firewall rule, then obtain explicit approval.

The remote installer preserves an existing live device registry; nevertheless,
never rely on that fact in place of an encrypted, application-consistent SQLite
backup and an inspected registry backup before a deployment. Do not deploy,
change AWS, change the OBU, or modify Caddy without user approval.

## Data received and CAN status

The read-only live inventory taken during this pilot conversation contained
2,906 raw frames, all valid plain legacy traffic:

| Message | Count | Meaning |
|---|---:|---|
| `0x0002` | 717 | heartbeat |
| `0x0100` | 4 | registration |
| `0x0102` | 19 | authentication |
| `0x0200` | 2,161 | location report |
| `0x0B12` | 3 | Chemito JSON status |
| `0x0FF0` | 2 | Chemito time window |

Every observed location had mileage (`0x01`), recorder speed (`0x03`), extended
vehicle signals (`0x25`, always zero in this inventory), wireless signal
strength (`0x30`), satellite count (`0x31`), a Chemito `0x42` value currently
displayed only as *unverified inferred supply voltage*, and raw retained
vendor-extension values `0x14`–`0x18`, `0x1A`, `0x24`, `0x28`, `0x41`, `0x43`,
and `0x50`. Do not assign a meaning to the undecoded values without vendor
protocol evidence. The OBU has supplied no explicit route number; the route
trail stays route-aware for a future explicitly decoded field but never infers
routes from location history.

No `0x0705` JT/T 808 CAN-bus upload appeared in that inventory. JT/T 808 does
define `0x0705`, but the current server would retain an arrival as raw evidence
and reject it as an unsupported uplink; it does not decode or accept CAN
uploads yet. CAN availability depends on this exact Chemito model/firmware,
physical CAN wiring, passive/listen-only capability, enabled vendor
configuration, and a CAN ID/signal map (usually a DBC). A concise vendor
request is pending: ask for support, pinout/bitrate/protocol, configuration,
JT/T 808 `0x0705` behavior, passive mode, DBC/signal documentation, and whether
the additional operational destination can receive it without changing the
regulatory/state/AIS 140 destination. Do not ask the vendor to make a remote
configuration change without written approval.

## Security boundaries that must remain true

- Never expose SQLite, raw frames, device registry/authentication secrets,
  Caddy credential material, or port 9108 publicly.
- The dashboard process/API has no mutating routes and uses a read-only SQLite
  connection. Keep the API response allow-list and sanitized event-viewer
  boundary intact.
- Preserve raw frames, including rejected and duplicates. Deduplicate location
  events only by terminal, body timestamp, and complete-body digest—never by
  socket, arrival time, or serial.
- Keep application-layer encryption and subpackaging explicitly unsupported
  until bounded implementations exist. Never acknowledge corrupt checksums as
  successful, and persist before a success acknowledgement.
- TLS is an optional TCP wrapper, not proof that the installed physical OBU
  supports TLS. Keep the plain listener restricted to the approved source or
  an approved private APN/VPN range.

## Current Git and validation state

On 2 September 2026, `git fetch origin --prune` confirmed that the starting
worktree was at `a6e634b` and matched `origin/main`. This worktree is a detached
Codex worktree; its parent working copy has `main` checked out independently
and was behind the remote at that time. Do not reset, clean, or alter that
other working copy. Commit/push this handoff update from the current worktree
or create a fresh worktree from `origin/main`.

The current source was validated on 2 September 2026 with:

```powershell
python -m unittest discover -s tests -v
```

Result: 51 tests passed; one historical 807-frame capture test skipped because
`JTT808_REFERENCE_CAPTURE_DIR` was unset. The test output includes expected
test-harness asyncio slow-callback diagnostics and expected rejected-message
logs; the suite result was `OK`.

The `obu-pilot` AWS CLI profile is not available in this Codex execution
environment as of this handoff (`aws` reported that the profile was absent).
It may exist in the operator's separate PowerShell profile/session. Do not
copy or request access keys. On a new machine, configure or sign in to the
profile through the documented AWS procedure, verify identity with
`aws sts get-caller-identity --profile obu-pilot`, and compare it with the
recorded account before any AWS action.

## Resume checklist for the next Codex agent

1. Fetch, inspect, and preserve the working tree:

   ```powershell
   git fetch origin --prune
   git status --short --branch
   git log -5 --oneline --decorate
   ```

2. Read `AGENTS.md`, then the six required documents in its exact order. Read
   this handoff and `docs/bus-source-ip-rotation.md` before any AWS/OBU work.
3. For a read-only live check, confirm the AWS identity first; inspect the
   Lightsail port state, the VM's `/etc/obu-jtt808/deployed-commit`, systemd
   status, Caddy status, and loopback listeners. Do not output secrets, raw
   frames, or SQLite contents into chat/logs.
4. Before any change: obtain explicit approval, take/verify an
   application-consistent SQLite backup, record the deployed commit and full
   firewall/registry state, and preserve regulatory continuity.
5. For CAN work, wait for vendor model/firmware and signal-map evidence. A
   later implementation should add bounded `0x0705` parsing, explicit support,
   raw retention, tests, and a safe dashboard representation before enabling
   the OBU upload.

## Secrets and generated state

Never commit `.env`, `config/devices.json`, `config/simulator.json`,
`deploy/aws/.state/`, AWS credentials, SSH or TLS private keys, Caddy password
hashes, production certificates, SQLite databases, raw captures, OBU
authentication secrets, or live device registries. If any appears in Git,
logs, chat, or a screenshot, stop, rotate/revoke it as appropriate, and record
the incident before continuing.

## Live dashboard source update: 5 September 2026

The dashboard now starts in explicit **Live** mode and refreshes latest retained
bus positions and Bus status every 30 seconds without overlapping dashboard
requests. Green denotes a retained ping received 0-60 seconds ago (inclusive);
gray denotes older, missing, invalid or future receive times. Ages, colors,
status dots and Live-state sorting tick between requests. A rejected frame can
make activity green without proving authentication or GPS freshness.

Live renders only valid coordinates from the latest accepted location report
for each selected terminal; a latest zero/unpositioned report has no marker,
rather than reusing or inventing a location. Playback remains explicitly
historical and concurrent; automatic refreshes do not reset its range, viewport
or animation. Pan/zoom pauses Live auto-fit, not data updates, and the Live
button resumes fitting. Sorting defaults to latest ping first with terminal-ID
tie-breaking and preserves global Bus labels. The full interaction and timing
contract is in [Live dashboard mode](server.md#live-dashboard-mode-5-september-2026).

Local validation on this source update:

```powershell
node --check jtt808_server\dashboard_assets\dashboard.js
python -m unittest tests.test_dashboard tests.test_bus_status tests.test_dashboard_live -v
python -m unittest discover -s tests -v
git diff --check
```

The focused run passed all 30 tests. The full suite ran 73 tests: 72 passed and
the operator-supplied historical capture test skipped as expected. The new Node
DOM/Leaflet harness exercises exact boundary milliseconds, rejected activity,
polling races, ticking colors/order, invalid fixes, stable labels, selection,
viewport behavior and switching between Live and playback. HTTP coverage checks
successive read-only snapshots, clock correction and safe response fields.
No existing test assertions were relaxed.

Only `dashboard.js`, `dashboard.css` and `index.html` are runtime changes.
No ingest, database, registry, server configuration or Caddy change is required.
This source record does not prove an AWS activation: read the deployed commit,
immutable release manifest, served asset hashes and operational evidence before
assuming which release is live. Existing historical deployment statements above
remain historical, not a substitute for a fresh VM read-back.

Follow-up: Live now begins at the fitted playback-range zoom and preserves the
current zoom when returning from Playback or recentering. Current telemetry
still controls Live marker coordinates, never historical interpolation.
Bus status places its accessible green/gray activity dot directly beside Bus ID
and no longer has a separate Live-state column. The focused DOM coverage also
checks matching initial zoom, mode-return/manual-zoom retention, no-history
fallback, and inline-dot placement/ticking.

Exact transition correction (5 September 2026): a subsequent reproduction
showed that the preceding follow-up still refitted on entry to Playback (manual
Live zoom 9 became 11 in the synthetic transition harness). Mode changes now
preserve the effective map zoom in both directions; explicit range edits alone
may choose a new fitted zoom, and Live polling cannot change zoom. Same-query
refreshes/transitions retain the playback handle timestamps. Synchronous zoom
operations and request/viewport ordering prevent stale fits from overwriting a
newer manual selection. The detailed behavior and limits are recorded in
`server.md` under **Exact Live/Playback zoom correction**; the new
`tests/dashboard_zoom.js` harness can also run against downloaded served static
assets without requesting or exporting live API payloads. Existing regression
tests and assertions are unchanged. Only `dashboard.js` changes at runtime.

Playback-window follow-up (5 September 2026): the operator's Last 24 hours
recheck showed that equal numeric zoom was insufficient. A new real-browser
test with vendored Leaflet reproduced identical zoom 8 but different centers
and visible bounds. Live now restores the full fitted Playback viewport, not
the latest-marker center. Explicit filter/range changes recalculate that
reference; polling never moves it. Mode buttons restore the reference after
manual inspection. History still determines the viewport when the latest fix
is invalid. See **Playback-reference viewport correction** in `server.md`.
The earlier zoom-only/manual-retention assertions were updated for this explicit
behavior change, and a real Chromium/Leaflet regression was added. Only
`dashboard.js` and explanatory `index.html` text change at runtime; the prior
deployment and continuity statements remain historical.
