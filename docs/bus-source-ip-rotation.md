# Bus source-IP discovery and firewall rotation

> **Current-state and authorization notice (5 September 2026):** the one-source
> values and three-rule JSON examples below record the earlier one-bus rotation,
> not the current complete allow-list. The
> [handoff checkpoint](handoff.md#resume-checkpoint-5-september-2026) records the
> latest verified seven-source TCP6807 baseline. Read back and preserve every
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

This runbook discovers a changed public source IPv4 address for the physical
pilot OBU without changing the OBU or any regulatory/AIS 140 destination. It
temporarily relaxes only the JT/T 808 listener firewall rule, observes the
source of a frame that identifies as the approved bus terminal, and then
restores a `/32` allow-list.

## Quick invocation

Tell Codex: **“Rotate the bus source IP.”**

This means: follow this runbook using the `obu-pilot` AWS profile; read back the
account, Region, instance, and exact proposed firewall changes; and stop for
explicit human approval before changing AWS. After approval, temporarily open
TCP 6807 for no more than 15 minutes, identify only terminal `009217030975`,
restrict TCP 6807 to the newly observed `/32`, preserve HTTPS and SSH, update
only that terminal's registry CIDR, verify accepted traffic, and append the
evidence to this file.

## Pilot identifiers and current recorded state

- AWS CLI profile: `obu-pilot`
- AWS account: `048364544825`
- Region: `ap-south-1`
- Lightsail instance: `obu-jtt808-pilot`
- Static IPv4 address: `13.234.212.151`
- JT/T 808 listener: TCP `6807`
- Physical bus terminal: `009217030975`
- Current bus source: `223.237.28.90/32`, discovered 28 August 2026
- Previous bus source: `117.98.25.229/32`, last seen 27 August 2026
- Separate simulator/operator source: `49.207.196.235/32`; it remains the SSH
  administration source but is not currently allowed on TCP 6807

Treat addresses in this section as observations, not permanent configuration.
Always repeat the readback below before changing a rule.

## Safety properties

- Do not change the physical OBU or any regulatory/state/AIS 140 destination.
- Do not change ports 22, 443, 9108, or 9110. Port 9108 and 9110 remain
  loopback-only.
- Keep TCP 443 public for the authenticated dashboard and preserve the exact
  SSH rule, including the `lightsail-connect` alias.
- `put-instance-public-ports` replaces the complete Lightsail port set. Every
  intended rule must be present in each request.
- Opening TCP 6807 to `0.0.0.0/0` is temporary discovery only. Use a fixed
  observation deadline and restore the recorded rules if no valid bus frame
  arrives.
- A changed source will initially fail the device-registry CIDR check. The
  server still retains the arrival as rejected raw provenance, allowing its
  terminal identity and peer IP to be inspected. Never acknowledge that frame
  as successful until the source has been approved and configured.
- Do not infer the bus IP from arbitrary connection attempts. Accept only the
  peer IP attached to a parseable frame whose terminal ID is `009217030975`.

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

Build a JSON file containing the complete intended temporary port set:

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

Apply it only after the approval readback:

```powershell
aws lightsail put-instance-public-ports `
  --instance-name $instance `
  --port-infos file://temporary-ports.json `
  --profile $profile --region $region
```

Immediately read the rules back. Start a 15-minute deadline; do not leave the
listener globally open while waiting indefinitely.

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
5. Replace the Lightsail rules again, changing TCP 6807 from `0.0.0.0/0` to
   the approved final list. For a strict one-bus listener use only
   `<NEW_BUS_IP>/32`. Add `49.207.196.235/32` only when simulator access is
   deliberately required.
6. Read the firewall back and verify TCP 6807 is no longer public.

Keep the unchanged 443 and SSH objects from the temporary JSON in the final
request.

## 5. Verify and record evidence

- `obu-jtt808` and `caddy` are active.
- `/readyz` reports the database open and the plain listener ready.
- TCP 9108 and 9110 listen only on `127.0.0.1`.
- Public HTTPS still returns an authentication challenge.
- The device registry contains the same two enabled records and no secret was
  printed or copied.
- A new frame from the physical terminal is accepted after the registry change.
- Received-frame counts never decrease and the discovery frame remains stored.
- Record opening time, closing time, old IP, new IP, AWS operation IDs,
  registry hashes, and final firewall readback.

The quickest rollback is to restore the backed-up registry, restart the
service, and reapply the exact pre-change Lightsail port JSON. Never alter or
delete the SQLite database or raw-frame evidence during rollback.

## Completed rotation: 28 August 2026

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
