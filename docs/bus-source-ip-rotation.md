# Bus source-IP discovery and firewall rotation

> **Current-state and authorization notice:** the one-source
> values and three-rule JSON examples below record the earlier one-bus rotation,
> not the current complete allow-list. The
> [current handoff state](handoff.md#current-state) records the
> last verified runtime and complete firewall baseline. Read back and preserve every
> current rule before any authorized action; never replace it with a historical
> example.
>
> A future global TCP6807 discovery opening requires explicit approval and an
> independent, always-on **cloud-side AWS restoration watchdog**, armed before
> opening with a bounded deadline. A local agent/controller process or operator
> timer is insufficient for that exposure. The narrowly approved temporary
> SSH `/32` maintenance workflow used for dashboard overlays is a separate
> operation and does not authorize global TCP6807 access. Nothing in this
> runbook or the latest dashboard deployment authorizes an OBU/regulatory change.

The repository now includes [dashboard SSH maintenance tools](dashboard-deployment.md)
under `deploy/aws/dashboard/`. Their controller watchdog is for a temporary
TCP22 `/32` only. It is **not** the always-on cloud-side TCP6807 discovery
watchdog required here, and publishing those tools does not authorize a rotation.

This runbook discovers a changed public source IPv4 address for the physical
pilot OBU without changing the OBU or any regulatory/AIS 140 destination. It
temporarily relaxes only the JT/T 808 listener firewall rule, observes the
source of a frame that identifies as the approved bus terminal, and then
restores the approved restricted allow-list, preserving other approved sources.

## Quick invocation

### Opt-in automated invocation

The [one-command automation guide](source-ip-automation.md) adds a separately
approved automatic path: a default five-minute window, on-VM authentication
verification, immediate registry admission, configurable five-day stale-firewall
pruning, and a renewable cloud-side cleanup lease. Run
`deploy\aws\rotate-source-ips.ps1` for its read-only plan. `-Execute` approves the
printed target and this automated admission/pruning policy for one bounded run;
it does not authorize a recurring public listener, new identities or OBU changes.
The manual candidate-approval procedure below remains available and unchanged.

Tell Codex: **“Rotate the bus source IP.”**

This means: follow this runbook using the `obu-pilot` AWS profile; read back the
account, Region, instance, and exact proposed firewall changes; and stop for
explicit human approval before changing AWS. After approval, temporarily open
TCP 6807 for no more than 15 minutes, identify only terminal `009217030975`,
replace only that bus's approved source entry with the newly approved `/32`,
preserve other approved TCP6807 sources, HTTPS and SSH, update only that
terminal's registry CIDR, verify accepted traffic, and append the evidence to
this file. The independent cloud-side restoration watchdog must be armed and
verified before opening. This invocation does not authorize IAM changes or new
paid resources; if a compliant watchdog is unavailable, do not open discovery.

## Pilot identifiers and historical source observations

- AWS CLI profile: `obu-pilot`
- AWS account: `048364544825`
- Region: `ap-south-1`
- Lightsail instance: `obu-jtt808-pilot`
- Static IPv4 address: `13.234.212.151`
- JT/T 808 listener: TCP `6807`
- Physical bus terminal: `009217030975`
- Bus source discovered on 28 August 2026: `223.237.28.90/32`
- Previous bus source: `117.98.25.229/32`, last seen 27 August 2026
- Separate simulator/operator source at that checkpoint: `49.207.196.235/32`;
  it remained the SSH administration source but was removed from TCP 6807

The source notes describe the 28 August rotation only; they are not the current
complete firewall. Read [the handoff](handoff.md#current-state), then repeat the
live readback below before any approved rule change.

## Safety properties

- Do not change the physical OBU or any regulatory/state/AIS 140 destination.
- Do not change ports 22, 443, 9108, or 9110. Port 9108 and 9110 remain
  loopback-only.
- Keep TCP 443 public for the authenticated dashboard and preserve the exact
  SSH rule, including the `lightsail-connect` alias.
- `put-instance-public-ports` replaces the complete Lightsail port set. Every
  intended rule must be present in each request.
- Opening TCP 6807 to `0.0.0.0/0` is temporary discovery only. Use a fixed
  observation deadline of at most 15 minutes and an independently verified,
  always-on cloud-side AWS restoration watchdog armed before opening. Restore
  the recorded full rules if no qualifying bus frame arrives.
- A changed source will initially fail the device-registry CIDR check. The
  server still retains the arrival as rejected raw provenance, allowing its
  terminal identity and peer IP to be inspected. Never acknowledge that frame
  as successful until the source has been approved and configured.
- Do not infer the bus IP from arbitrary connection attempts. Accept only the
  peer IP attached to a parseable frame whose terminal ID is `009217030975`.
  A claimed terminal ID alone is not authentication; require explicit candidate
  approval and accepted authenticated traffic during final verification.

## 1. Read back and record the exact target

```powershell
$profile = 'obu-pilot'
$region = 'ap-south-1'
$instance = 'obu-jtt808-pilot'

aws sts get-caller-identity --profile $profile
aws lightsail get-instance `
  --instance-name $instance --profile $profile --region $region
aws lightsail get-instance-port-states `
  --instance-name $instance --profile $profile --region $region
```

Confirm the account, Region, instance name, static IP, and full existing port
set with a human before continuing. Back up `/etc/obu-jtt808/devices.json` and
record its SHA-256 digest on the VM.

## 2. Temporarily open only TCP 6807

Derive the complete temporary port set from the fresh readback, changing only
TCP6807 discovery exposure. Preserve all other ports, source lists and aliases
exactly. Record the opening deadline and exact restore payload outside Git.
Arm and verify the independent cloud-side watchdog before applying the change;
do not rely on the operator laptop remaining awake or connected.

<details>
<summary>Historical 28 August three-rule example — not a current restore payload</summary>

This example records the earlier one-bus configuration. It must not replace a
freshly read complete firewall:

```json
[
  {
    "fromPort": 6807,
    "toPort": 6807,
    "protocol": "tcp",
    "cidrs": ["0.0.0.0/0"]
  },
  {
    "fromPort": 443,
    "toPort": 443,
    "protocol": "tcp",
    "cidrs": ["0.0.0.0/0"]
  },
  {
    "fromPort": 22,
    "toPort": 22,
    "protocol": "tcp",
    "cidrs": ["49.207.196.235/32"],
    "cidrListAliases": ["lightsail-connect"]
  }
]
```

</details>

Apply the newly reviewed complete payload only after the approval readback and
watchdog verification:

```powershell
aws lightsail put-instance-public-ports `
  --instance-name $instance `
  --port-infos file://temporary-ports.json `
  --profile $profile --region $region
```

Immediately read the rules back against the approved payload. Enforce the
already armed deadline; do not leave the listener globally open while waiting
indefinitely. If verification or controller access fails, restoration must not
depend on this session recovering.

## 3. Identify the new bus peer

On the VM, inspect only metadata for arrivals after the opening time:

```sql
SELECT id, received_at, terminal_id, peer_ip, valid, accepted, error_code
FROM raw_frames
WHERE received_at >= '<OPENING_TIME_UTC>'
  AND terminal_id = '009217030975'
ORDER BY id DESC
LIMIT 20;
```

The candidate must be a valid IPv4 peer attached to the physical terminal ID.
Ignore connection-only activity, malformed frames, unknown terminals, and the
simulator terminal. Record the new address and retain the rejected arrival as
evidence.

If no qualifying frame arrives within 15 minutes, restore the original port
set immediately and investigate power, cellular/APN, vendor slot, or device
state without changing any regulatory destination.

## 4. Lock the two authorization layers

After approving `<NEW_BUS_IP>`:

1. Back up `/etc/obu-jtt808/devices.json` again.
2. Replace only the physical bus record's old source CIDR with
   `<NEW_BUS_IP>/32`; do not change its terminal ID or authentication material.
3. Validate the registry using `python3 -m jtt808_server --check-config` under
   the service account.
4. Restart `obu-jtt808` so the registry is reloaded.
5. Replace the Lightsail rules again, changing TCP6807 from `0.0.0.0/0` to
   the approved final list derived from the pre-change baseline. Replace only
   the target bus source entry; retain every other approved source unless
   its removal was separately approved. Do not infer source ownership from
   an old document or add a simulator/operator address without approval.
6. Read the firewall back and verify TCP 6807 is no longer public.

Keep every unaffected rule from the fresh baseline in the final request,
including unchanged HTTPS and SSH sources/aliases.

## 5. Verify and record evidence

- `obu-jtt808` and `caddy` are active.
- `/readyz` reports the database open and the plain listener ready.
- TCP 9108 and 9110 listen only on `127.0.0.1`.
- Public HTTPS still returns an authentication challenge.
- The device registry retains the baseline identities, enabled states and
  authentication material, with only the approved target source-CIDR change;
  no secret was printed or exported.
- A new frame from the physical terminal is accepted after the registry change.
- Received-frame counts never decrease and the discovery frame remains stored.
- Record opening time, closing time, old IP, new IP, AWS operation IDs,
  registry hashes, and final firewall readback.
- Retire the discovery watchdog only after verifying the complete restricted
  firewall; record the restoration and retirement evidence.

The quickest rollback is to restore the backed-up registry, restart the
service, and reapply the exact pre-change Lightsail port JSON. Never alter or
delete the SQLite database or raw-frame evidence during rollback.

## Completed rotation: 28 August 2026

**Historical evidence, not the current firewall or a new authorization.**
The original observations below are preserved. They do not establish that an
always-on cloud-side watchdog was used in that earlier operation; every future
global discovery opening must satisfy the current prerequisite above.

- Target: account `048364544825`, Region `ap-south-1`, instance
  `obu-jtt808-pilot`, static IP `13.234.212.151`.
- Pre-change TCP 6807 sources: `117.98.25.229/32` and
  `49.207.196.235/32`.
- Temporary opening operation: `d54e2273-0421-4b0c-af27-27460f2d144b`.
- TCP 6807 was globally reachable from approximately `14:54:23Z` until
  `14:55:32Z`, about 69 seconds. TCP 443 and SSH were preserved; no IPv6 rule
  was added.
- Discovery evidence: a valid frame for terminal `009217030975` arrived from
  `223.237.28.90` at `14:54:59.823Z`. It was rejected with
  `authentication_failed` while the old source CIDR was still configured, as
  expected, and remains in raw-frame storage.
- Final firewall operation: `3d3dfc61-b871-4cbf-8c0f-57c09d3fe9b4`.
- Final TCP 6807 source: `223.237.28.90/32` only.
- Registry backup:
  `/var/backups/obu-jtt808/source-ip-rotation-20260828T145632Z`.
- Registry SHA-256 before:
  `277f871282126f2849112f5cedd41004c5ef83cf57f7dd905d67d9eb7879f70a`.
- Registry SHA-256 after:
  `9798061b6c73924388ff4df2ac29022c6c7f51bd3cbc5d4505cc1fe21c55e0fb`.
- Post-change evidence: an accepted `0x0200` location report arrived from the
  new source at `14:56:56.206Z`.
