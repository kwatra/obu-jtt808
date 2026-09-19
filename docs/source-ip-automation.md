# One-command source-IP discovery and expiry

The Windows entry point is [`rotate-source-ips.ps1`](../deploy/aws/rotate-source-ips.ps1).
It prepares one bounded discovery window, watches persisted packets on the VM,
and automatically adds sources **only after authentication evidence**. It does
not change a physical OBU, a regulatory destination, application code, or device
secrets. This is a new automation path for an operator-approved run, not a
background recurring service or authorization to execute it now.

**Defaults:** five minutes of discovery; prune firewall addresses whose last
accepted traffic is more than five days old. Both are parameters:

```powershell
# Read-only AWS identity/firewall plan; no SSH or firewall mutation.
.\deploy\aws\rotate-source-ips.ps1

# Review the printed target, then type yes once.
.\deploy\aws\rotate-source-ips.ps1 -Execute

# Seven-minute window; retain addresses with accepted data in the last ten days.
.\deploy\aws\rotate-source-ips.ps1 -WindowMinutes 7 -StaleDays 10 -Execute

# Noninteractive approval of the same bounded operation.
.\deploy\aws\rotate-source-ips.ps1 -WindowMinutes 5 -StaleDays 5 -Execute -Yes

# Optional restriction of automatic admission, not a new device registration.
.\deploy\aws\rotate-source-ips.ps1 -TerminalId 000000000001 -Execute
```

The terminal in the example is synthetic, not a live assignment. Windows
PowerShell and PowerShell 7 are supported. The Python equivalent can be invoked
from any working directory by absolute path:

```powershell
python deploy\aws\source_rotation\controller.py --window-minutes 5 --stale-days 5 --execute
```

## Explicit unknown-terminal test window

The default authenticated-only behavior below remains unchanged. To exercise
new, unapproved terminal IDs for **this window only**, opt in explicitly:

```powershell
.\deploy\aws\rotate-source-ips.ps1 -AllowUnknownTerminals -WindowMinutes 5 -StaleDays 5 -Execute -Yes
# Python equivalent:
python deploy\aws\source_rotation\controller.py --allow-unknown-terminals --window-minutes 5 --stale-days 5 --execute --yes
```

This mode cannot be combined with `-TerminalId`. Two distinct valid `0x0100`
registration arrivals with the same body, terminal ID and source IPv4 qualify
for temporary enrollment. Checksums, body parsing, encryption/subpackage
rejection and source/churn bounds remain enforced. The existing bound is five
candidate sources per claimed terminal and 50 overall; excess churn is reported.
Unknown authentication-only traffic does not qualify. Existing records,
including disabled records, are never replaced or enabled by this option.

Each new identity receives a random test credential in a root-owned,
service-group-readable file. Registration retry obtains it through the existing
`0x8100` response; ordinary `0x0102` authentication is still required. Only
observed qualifying `/32`s enter the temporary registry record. The option
does not disable authentication globally, accept malformed frames, deploy
application code, or send OBU configuration commands.

The guardian closes public discovery, removes its exact temporary records,
reloads the registry and removes the generated credential files at expiry or
early closure. Known terminals' authenticated source additions are preserved.
Test-only sources **never enter the signed final whitelist**. A test source
already present in the baseline is not removed merely because it also carried
test traffic; registry revocation denies subsequent unknown-terminal messages,
including on previously authenticated connections.
Revocation failures remain visible and retryable, and prevent a `closed` claim.
The final `test_cleanup.revoked` field must be true before treating cleanup as
complete. Controller recovery closes the firewall but does not by itself prove
registry revocation; verify the VM guardian afterward.

This is trust-on-first-registration **test data**, not verified vehicle identity.
It permits all-zero IDs too. Multiple devices sharing `000000000000` can share
one credential and mix into one dashboard identity; neither an IP nor a
registration proves a distinct bus. Retained frames and accepted test locations
remain in SQLite after revocation, and may appear in historical dashboards.
The final `summary.test_sources` separates their counts and explicitly records
`identity_verified: false`. Secrets and raw payloads never appear in controller
output. Persistent enrollment requires a separate approved registry change.

## One-time private settings

**Application identity-policy update:** on a deployed `source-identity-v1`
release, the shared-zero-ID dashboard limitation described above is superseded
by [source-scoped grouping](server.md#provisional-source-scoped-all-zero-identities).
Each observed `(IP, all-zero terminal ID)` has a separate provisional bus key,
including in retained history. This does not create per-IP authentication
secrets, prove a physical bus identity, extend admission beyond the window or
relax the five-source churn bound. Existing/disabled registry records and known
nonzero terminal identities retain their prior behavior.

Use Python 3.11+, AWS CLI v2 with `aws configure export-credentials`, and OpenSSH.
The controller uses the Python standard library; it does not require a new
Python AWS SDK. The VM needs its existing Linux/systemd service, Python, OpenSSL,
and `ss` with TCP socket-destruction support. No IAM permission, paid resource,
cloud CLI installation, or general AWS credential is installed on the VM.

Place reviewed settings at `deploy\aws\.state\source-rotation\settings.json`,
or supply `-Settings <path>`. Reuse the
[dashboard private settings schema and host-trust procedure](dashboard-deployment.md#fresh-clone-private-settings-and-trust).
The existing example is deliberately invalid until its placeholder values are
filled and `reviewed` is true:

```powershell
New-Item -ItemType Directory -Force deploy\aws\.state\source-rotation | Out-Null
Copy-Item deploy\aws\dashboard\local-settings.example.json `
  deploy\aws\.state\source-rotation\settings.json
```

Supply the current account, profile, Region (`ap-south-1`), immutable instance ARN,
attached static IP, SSH username/key, pinned known-hosts file digest, and current
release/source/manifest pins. Do not put key contents, AWS credentials, registry
contents, or OBU secrets in these settings. `browserPath` is unused. The keys
and host-trust file must remain outside the repository. Changed host trust or
runtime pins stop the operation; the tool does not accept a changed host key.

If preparation reports `guardian_preparation_failed`, its `trace` contains only
file/function/line locations, not exception contents, credentials or raw packets.
A failure at `checked_release` can mean that another approved deployment made
`expectedPrevious` stale. Inspect the live release through the guarded
[inspection procedure](dashboard-deployment.md#fresh-baseline-independent-watchdog-and-inspection),
review the observed source/manifest, then update the private pins; do not disable
the check or blindly substitute the newest Git commit.

Each invocation reads the **complete current firewall**, validates its restricted
shape, and prints that fresh baseline for approval. It does not overwrite the
live firewall with the older `reviewedFirewall` list in the settings file.
An empty ingest whitelist is represented by **no TCP6807 rule**, never an empty
CIDR list or a public rule. TCP22 administrative sources/`lightsail-connect` and
authenticated TCP443 remain unchanged. The tool writes reusable `next-settings.json`
under the run's ignored state directory after successful closure.

## What happens during the window

1. The controller verifies AWS identity, exact instance/static-IP attachment,
   the complete firewall, and SSH trust. A read-only plan is the default.
2. A guarded, controller-only SSH `/32` bootstrap installs the isolated root-only
   helper and an independent systemd guardian on the existing VM. A verified
   encrypted SQLite online backup and protected-configuration backup precede
   registry changes. Keys remain root-only on the same VM; this is not off-host
   disaster recovery.
3. The guardian tests an exact signed AWS firewall request against the unchanged
   bootstrap rules. It must report a live heartbeat before discovery opens.
   An authenticated SSH control channel is established before the bootstrap
   firewall is restored and its watchdog retired. The controller then sends a
   fresh signed begin request over that existing channel. Only the VM's locked,
   unexpired guardian transition can reopen SSH and discovery; an expired
   handoff cannot leave an unowned SSH exception. If the existing connection
   does not survive restoration, the run aborts without an unguarded reopening.
4. The guardian opens TCP6807 for the requested window and scans new raw-frame
   rows while the controller renews its safety lease. Two valid `0x0102`
   authentication attempts must match an enabled registry identity's configured
   secret. Matching is performed entirely on the VM; only sanitized evidence
   crosses SSH. A claimed ID, registration request, arbitrary TCP connection,
   unknown/disabled device, bad checksum, wrong token, encryption or subpackaging
   cannot auto-enroll a source.
5. Eligible public IPv4 `/32` sources are added to that terminal's registry
   immediately when processed, with atomic validation/reload. The running service
   must confirm the reload; a failure is explicit and rolls back the registry.
   Existing secrets, enabled states and other record fields remain unchanged.
   Admissions update the cloud guardian's signed final firewall target before
   registry activation. The controller requests fresh candidate status about
   every two seconds, immediately processes eligible candidates, and normally
   renews the safety lease every 20 seconds. Network/processing time adds to
   polling latency; this is not a promise of zero-latency admission.
6. At expiry the guardian applies and reads back the complete restricted
   whitelist and original SSH/HTTPS rules. It also disconnects established
   non-whitelisted TCP6807 peers, so an old discovery connection cannot outlive
   the network exception merely because it was already established.

**While the public discovery exception is active, adding a `/32` does not make
TCP6807 private.** The registry starts accepting authenticated new sources
during that interval; the accumulated firewall whitelist becomes exclusive
at closure. The window is not restarted by activity, admission, or lease renewal.
Window input is 1-15 whole minutes; five minutes means 300 seconds from the VM's
begin transition. The guardian checks expiry between bounded operations;
in-flight processing, AWS propagation/readback and socket cleanup take additional
time. Managed scan/planner waits are limited to eight seconds and admission waits
to 18 seconds, including rollback reserve. Kernel/filesystem stalls cannot be
given an absolute time guarantee.

The admission scope is existing enabled identities, not every vehicle reaching
the listener. Optional `-TerminalId` restricts that scope further. The tool never
learns a new device or its secret from `0x0100` registration traffic. Matching
shared/default credentials is still weaker identity evidence than per-device
secrets: retain the pilot's network and credential controls. Raw rejected and
duplicate arrivals remain in SQLite.

## Five-day address ageing

`-StaleDays` / `--stale-days` accepts 1-3650 whole days, default **5**.
Age is computed from **accepted frame receive time**, including authenticated
heartbeat/location and duplicate arrivals, not GPS/body time, socket age,
message serial, or arbitrary connection attempts. Exactly five days is retained;
strictly older than five days is eligible. Fresh traffic on a shared IP protects
that IP across configured enabled terminals, even outside a requested admission
scope. Newly admitted sources are protected for this run.

Addresses without a trustworthy retained accepted timestamp are **unknown age**:
they are retained and reported, not silently guessed to be five days old.
Truncated/invalid history is not evidence of staleness. A malformed
or future accepted timestamp prevents pruning even when an older valid row exists.
An address can only be removed from the final firewall if the VM independently confirms the age again
when the controller proposes removal. Removals remain provisional throughout
the window: previously pruned addresses are still checked for fresh accepted
traffic, even if they resume without new authentication. At closure the guardian
rechecks age before and after the AWS update. If any proposed removal becomes
fresh, remains connected, or cannot be verified, it uses a separately signed
conservative target retaining all pre-existing and admitted addresses. In that
case `pruning_deferred: true` explicitly reports that pruning was deferred for
this run, rather than dropping an active bus or inventing a new signed request.
Existing source entries otherwise stay.

Pruning removes the stale **firewall address**. It deliberately leaves the
registry's old source restrictions in place as deny-by-default anchors: an empty
`source_cidrs` means **allow any source** in the existing server, so clearing the
last entry would weaken authorization. A later authenticated discovery can add
the replacement without disabling the terminal or touching its secret. If every
firewall source expires, TCP6807 is closed entirely until another approved run.

## Controller loss, interruption and recovery

The VM has both a fixed overall deadline and a **120-second renewable lease**.
The controller normally renews every 20 seconds, including fresh AWS-signed
requests for exactly the current restricted firewall. Lost SSH, Ctrl+C or a
controller crash ends discovery early when that lease expires. A 15-minute
requested window does not require a single old AWS signature to remain valid
for 15 minutes. Leases cannot extend the fixed overall deadline. Control input
has a size limit and timeout and is read before the guardian lock; a stalled
SSH upload cannot hold the deadline watchdog's lock.

Fresh signed bundles allow at most five seconds of controller-ahead clock skew,
matching the individual signed-request checks; bundles aged 30 seconds or more
are still rejected. This avoids rejecting a just-issued request during the SSH
handoff without extending the VM's monotonic discovery deadline or cleanup lease.

Only fixed-payload signed AWS read/restore envelopes cross SSH; the AWS secret
access key stays on the operator's computer. These envelopes are sensitive
short-lived capabilities and remain root-only, never in console output or Git.
They are removed from private guardian state after confirmed closure. A
session token, if used by the AWS profile, is included in its signed request;
no reusable access-key/secret pair is transferred.

The guardian is independent of the controller **but still depends on the VM,
network and AWS control plane**. A VM outage, AWS outage or signatures becoming
too old during a prolonged failure can prevent cloud cleanup. The service
retries and records a visible failure; this is not an absolute closure guarantee.
Do not treat a local test or successful SSH bootstrap as proof of cloud cleanup.
No new operation is admitted while a previous guardian lacks a closed record.

Every run prints its ID and writes only ignored local evidence under
`deploy\aws\.state\source-rotation\<run-id>\`. On an unconfirmed result, first
read the live firewall, then use the journalled exact-target recovery:

```powershell
.\deploy\aws\rotate-source-ips.ps1 -Recover <run-id> -Execute
```

Recovery validates the target and refuses unrelated firewall drift. It restores
the journalled conservative restricted target without opening discovery or
rewriting the registry, or preserves a known restricted final target already
visible in AWS. A lost admission response may leave a source in the recovery whitelist
without completed registry admission; that does not bypass the server's
authentication/source checks. Recovery never guesses that deletion is still
authorized by current VM evidence.
Inspect the root-only VM status under the printed
backup path before a later run if cleanup remains uncertain. Never blindly use a
different run's restoration JSON.

Do **not** call `close-instance-public-ports` with `0.0.0.0/0` to remove just that
source: the 14 September preflight showed that it removed the entire TCP6807
rule. This tool uses exact full-rule `put-instance-public-ports` restoration,
with preserved SSH/HTTPS and explicitly approved additions/pruning.

## Evidence and validation

Console/run evidence distinguishes discovered candidates, registry admission,
accepted authentication, accepted locations, and final firewall closure.
No traffic in a window is a valid no-discovery result, not proof of bus power,
parking, modem failure or regulatory continuity. Configuration admission alone
does not establish fresh telemetry. The final on-VM report is retained in
`status.json`; the controller obtains a sanitized final receipt over the existing
SSH observer channel established at the start, before the guardian closes that
connection. Candidate polling continues through the window, with no reserved
eight-second blind interval. Authentication arriving too late to finish admission
is reported as `pending_candidates` and `finished_with_pending_candidates`, not
silently reported as enabled. The fixed discovery deadline is never extended to
drain these late candidates. The `firewall_closed`
receipt proves the guardian read back the cloud rules and removed denied ingest
sockets; it deliberately does **not** claim the later SSH socket cleanup succeeded.
The controller reports `host_ssh_cleanup_verified: false` in that case, while
independently confirming the final AWS firewall. Only the VM's later `closed`
record confirms complete host cleanup. Failed host cleanup remains retryable
without resubmitting an expired AWS request; signed material is removed only
after complete cleanup.

Final scan or preservation-report failures are recorded under `evidence_errors`
and do not prevent SSH socket cleanup or guardian retirement. A failed evidence
field is removed rather than reusing an older successful result. The controller
still saves the verified firewall and next settings, but reports
`finished_with_incomplete_evidence` and exits nonzero. A `closed` record proves
host cleanup, not successful evidence collection; inspect `evidence_errors`
before claiming packet totals or historical-row preservation.

The isolated VM package imports the existing application only after checking
the active release, source pin and manifest digest. Packet polling does not
repeatedly decrypt the full SQLite backup: deep preservation checks and accepted
telemetry totals are collected at final closure, after restricting the firewall.
Stale-history planning runs during preparation and lease updates, not every
one-second packet scan.

The first supervised automated run completed on **16 September 2026**, separately
from the earlier manual discovery. Its dated results and limitations are recorded
in the [handoff archive](handoff.md#automated-source-ip-rotation-16-september-2026).
That run does not authorize another run or establish that every failure path has
been exercised on AWS. Publishing this tooling after integrating newer shared
deployment helpers is not a new cloud execution; compatibility is checked locally.

```powershell
python -m unittest tests.test_source_rotation_contract tests.test_source_rotation_registry tests.test_source_rotation_remote tests.test_source_rotation_controller tests.test_source_rotation_packaging -v
python -m compileall -q deploy\aws\source_rotation
node tools\check_doc_links.js
```

The tests use synthetic frames, registries, clocks and mocked cloud/host operations.
They must cover the default 300-second deadline, lease loss, authentication-only
admission, stale-age boundaries/shared sources, all-sources-pruned closure,
unchanged authorization fields and independent restoration—not just CLI parsing.
