# One-bus JT/T 808 pilot runbook

This runbook changes only the added operational/vendor-channel destination. It
must not overwrite, redirect, proxy, or otherwise modify any AIS 140 regulatory
destination. The pilot is successful only if our feed works **and** the bus
remains visible on the regulatory/state backend.

## 1. Go/no-go prerequisites

Record the bus registration, OBU terminal identity, SIM/operator, firmware
version, current destination list, current APN, named vendor/operator contacts,
rollback owner, and test window.

Obtain written answers to these questions before touching the OBU:

1. Is there a free operational destination slot, separate from all regulatory
   destinations?
2. Does this exact firmware support the Chemito JT/T 808 channel at an added
   destination?
3. Does it support TLS as a client? If yes, which TLS versions, trust anchors,
   SNI/hostname behavior, and optional client-certificate mechanism?
4. Does the SIM have an IP/URL whitelist, and is our address permitted?
5. What read-back command returns the complete destination list?

**TLS is conditional.** A TLS listener on the server does not make a plaintext
OBU speak TLS. If the answer to question 3 is not an evidenced yes, use the plain
listener through a private APN/VPN. Do not point a plaintext OBU at the TLS port.

## 2. Establish baseline and rollback

- Export or photograph the complete pre-change OBU configuration.
- Confirm the bus is currently live on the vendor and state/regulatory portals;
  record timestamps and screenshots/reference IDs.
- Record the exact rollback command and prior slot value. Have the vendor
  contact available during the test.
- Take a database backup and retain the deployment version/image digest.
- Define the stop condition: regulatory silence, repeated registration failure,
  unexpected traffic volume, incorrect device identity, or inability to read
  back the full destination list.

No baseline means no change.

## 3. Prepare the server

1. Copy `.env.example` to `.env` and
   `config/devices.example.json` to `config/devices.json`.
2. Add exactly the pilot terminal identity. Obtain a per-device authentication
   secret; do not reuse `123456`. Inject it from the deployment secret manager.
3. Set the device's expected private/source CIDR. Use a host route for a known
   stable private address where practical.
4. For TLS, install a certificate whose name the OBU is configured to validate.
   Keep the private key outside git. Set client auth to `required` only after the
   vendor proves the OBU presents a compatible certificate.
5. Validate and migrate before opening a firewall:

```powershell
docker compose build
docker compose run --rm jtt808 --check-config
docker compose run --rm jtt808 --migrate-only
docker compose up -d
docker compose ps
```

6. Confirm `/healthz`, `/readyz`, and `/metrics` from the management network.
7. Run the local plain/TLS smoke test against the same source revision:

```powershell
python -m unittest tests.test_server.ServerTests.test_plain_and_tls_listeners_complete_real_pilot_flow -v
python -m unittest tests.test_simulator -v
```

Then run the configurable client against the staged deployment using a dedicated
simulator allow-list identity, and remove that identity before opening the bus
firewall rule. Exact plain/TLS/mTLS setup is in
[`simulator.md`](simulator.md). The test certificates are ephemeral and
must never be used on a bus.

## 4. Firewall and listener exposure

- Plain TCP: allow only the private APN/VPN or the confirmed mobile-operator
  egress address/range for this pilot.
- TLS TCP: open only if the test OBU supports TLS and this is the chosen mode.
- Metrics/health: management network or loopback only.
- Deny all other inbound access. Preserve outbound return traffic on established
  device connections.
- Verify that no rule affects the existing regulatory destinations or routes.

Capture the firewall change ticket and effective rule set as evidence.

## 5. Change one OBU

1. Read the complete destination list again immediately before the change.
2. Add our address to the confirmed empty operational slot. **Never overwrite an
   occupied slot.**
3. Read the complete list back. Compare every pre-existing destination byte for
   byte and confirm ours is the only addition.
4. Watch structured logs. Expected first flow is registration `0x0100` ->
   registration response `0x8100` -> authentication `0x0102` -> common response
   `0x8001`, followed by heartbeat/location traffic.
5. Within the agreed monitoring window, confirm the same bus remains current on
   the regulatory/state portal. A configuration read-back is not proof of
   delivery.

If the regulatory feed stops, execute rollback immediately, confirm it resumes,
close our listener exposure if necessary, and preserve logs/configuration for
root-cause analysis. Do not continue troubleshooting on a bus that is out of
compliance.

## 6. Observe before declaring success

Run one moving bus through normal service, a depot/off period, a coverage gap if
safe, and reconnect. Observe at least a complete operating day; a longer window
covering a depot cycle is preferable.

Monitor:

- `jtt808_authentication_total` failures;
- `jtt808_frames_rejected_total` by reason;
- `jtt808_location_duplicates_total` and
  `jtt808_location_timestamp_conflicts_total`;
- active connections, connection timeouts/rate limits, and response counts;
- database/WAL growth, disk capacity, backup success, and process restarts;
- end-to-end freshness using the location body timestamp, never arrival time;
- continuing state/regulatory portal visibility.

A duplicate location should still have a raw row and a success acknowledgement.
If duplicates persist after verified acknowledgements, preserve the evidence as
a firmware finding rather than changing the de-duplication key to serial/socket.

## 7. Evidence package

Retain, under the pilot's access and retention controls:

- approved change and firewall tickets;
- before/after full OBU configuration read-backs;
- server image/source revision and redacted effective configuration;
- certificate fingerprints and validity periods, never private keys;
- structured logs covering startup, registration, authentication, first live
  location, reconnect, and shutdown;
- raw-frame database backup plus a checksum;
- metrics snapshots at baseline, first contact, end of route, and end of pilot;
- screenshots/reference IDs proving regulatory continuity;
- a short result noting coordinates, cadence, live/zero fields, duplicates,
  rejection counts, and unresolved Chemito extensions.

## 8. Rollback

1. Remove only the added operational destination or restore the recorded prior
   slot value.
2. Read back the full destination list and confirm it matches the baseline.
3. Confirm the regulatory feed is live and current.
4. Close the pilot firewall rule.
5. Stop the deployment only after the OBU no longer targets it; retain the
   database and logs according to the pilot evidence/retention decision.

Do not expand to a second bus until the one-bus result, regulatory continuity,
rollback evidence, and open issues have been reviewed and signed off.
