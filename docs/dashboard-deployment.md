# Dashboard deployment and inspection

These tools maintain the **existing pilot**, not a new server. They can overlay
only a nonempty subset of `dashboard.py`, `index.html`, `dashboard.js` and
`dashboard.css`. **Documentation/tooling-only publication needs no rollout.**
Do not manufacture runtime changes to satisfy an old four-file recipe.
Read [the handoff](handoff.md#current-state), [server reference](server.md)
and [pilot safety runbook](pilot-runbook.md) first.

The four-file restriction describes the default dashboard workflow. The
separate [initial CAN release profile](#initial-can-release-profile) below
admits its specific backend/assets change only when explicitly selected.
Default packaging and remote admission still reject backend changes.

The separate [device-check bypass controller](../deploy/aws/dashboard/device_checks_deploy.py)
is an explicitly selected three-file maintenance path, not an extension of
the default or source-IP-only profiles. Its
[remote helper](../deploy/aws/dashboard/device_checks_release.py) admits only
uniquely anchored feature hunks in `cli.py`, `config.py` and `service.py`,
derived from the freshly hash-matched composite runtime. It rejects unrelated
runtime changes and undeployed Authority API wiring. Committed helpers and all
changed files must first match the GitHub `main` readback receipt.

For an approved `JTT808_DISABLE_DEVICE_CHECKS=true` rollout, it preserves the
registry and every other protected file, adding only
`/etc/systemd/system/obu-jtt808.service.d/90-disable-device-checks.conf`.
It verifies an encrypted online SQLite/protected-file backup, runs an
[isolated installed-code probe](../deploy/aws/dashboard/device_checks_probe.py)
without writing production data, and arms a 960-second VM rollback that
removes that exact override as well as restoring the old release. A separate
1,440-second controller SSH-restoration watchdog is required. Four 30-second
observations check the restarted process and previously active location/CAN
streams; the final audit verifies retained rows, schema, runtime hashes and
the exact single protected-file addition before durable finalization.
This profile explicitly allows 60 seconds per dashboard API read, within
that bounded rollback window; existing profiles keep their 15-second default.
All API content, replay and privacy assertions remain unchanged.
An ambiguous result is recovered by inspecting the durable marker first,
never by retrying activation. These controls do not make unauthenticated
public ingest safe; see [the bypass risks](server.md#explicit-device-check-bypass).

After separately capturing a fresh approved firewall baseline and starting
the tracked watchdog, invoke this path from the repository root:

```powershell
python -m deploy.aws.dashboard.device_checks_deploy $Commit `
  --feature-base $ReviewedFeatureBase --runtime-sources $PrivateRuntimeSources `
  --settings $Settings --window $Window --watchdog-run $Run `
  --allow-network --authorize-change
```

`$PrivateRuntimeSources` is a private JSON map of the three application paths
to their full historical source SHAs. Each blob must match the just-inspected
live file exactly; these are not permission to reuse a historical restore
payload. The feature base is the reviewed pre-change `main`, not the live
composite's tooling commit. State and receipts stay in ignored deployment
state. The bypass remains enabled across restarts until explicitly reversed;
no OBU commands or regulatory destinations are changed.

This promotion descends from the session recipes used for source
[`ddbae457434274a276908cc3db85f7e69fc5ea74`](https://github.com/kwatra/obu-jtt808/commit/ddbae457434274a276908cc3db85f7e69fc5ea74).
The originals remain historical engineering evidence. **The refactored,
repository-owned tools have local/mock validation, not a verified AWS run.**
Their publication does not deploy anything. The last finalized runtime remains
the handoff's dated observation, not whichever Git commit is newest.

## Safety contract

- No new resources, IAM changes, full-firewall replacement, public TCP6807
  opening, registry edit, migration, device command or AIS 140/state/regulatory
  destination change is implemented.
- Only a fresh controller IPv4 `/32` can be added to existing TCP22. Complete
  reviewed firewall and AWS account/Region/instance ARN/static-IP attachment
  must match. Restoration removes **only that owned delta**, reads back the
  entire baseline, and reports unrelated drift instead of replacing other rules.
- A Windows controller watchdog provides a 720-second independent restoration
  deadline. PID **and creation identity**, heartbeat age below 15 seconds,
  remaining time, baseline hash and unique run ID are checked. Prior watchdogs
  must acknowledge retirement/completion before a new opening.
- The VM requires a fresh SQLite online backup plus inspected protected-file
  archive, encrypted and verified by decryption. Keys and archives remain
  root-only on that VM. **This is not off-host disaster recovery.**
- Every inherited runtime byte outside the selected overlay stays unchanged,
  including backend Python and vendored Leaflet. All inherited backend Python
  hashes must match the reviewed source after LF normalization. The inherited
  annotated deployed marker is preserved, not rewritten to the new Git SHA.
- Activation switches an immutable release symlink atomically with an independent
  **480-second systemd rollback timer**. A lifecycle lock and deadline guard
  finalization. The finalization marker is atomically installed and fsynced
  **before** stopping the rollback timer. Backup freshness is bounded to 900 seconds.
- Four verifications, each after a 30-second observation interval, separate
  fresh accepted/raw fleet growth from mere service readiness. A quiet-fleet
  exception must be explicitly approved for that attempt. No arrivals means
  **physical ingest continuity unverified**, not proven healthy or diagnosed.
- Mutations are not blindly retried, including AWS CLI retries
  (`AWS_MAX_ATTEMPTS=1`). Limited SSH retries apply only to readback.
  After ambiguous activation/finalization, inspect recovery before retrying.

Code anchors: [cloud guard](../deploy/aws/dashboard/cloud_guard.py),
[controller](../deploy/aws/dashboard/deploy_window.py),
[root-only remote helper](../deploy/aws/dashboard/remote_release.py).
The remote helper is a standalone standard-library script for Linux/systemd;
the controller watchdog is intentionally **Windows-only**. Never use `python -O`
or `PYTHONOPTIMIZE`: safety assertions are mandatory and optimized CLI execution
is rejected. Generic [provisioning](aws-lightsail-deployment.md) is a different,
simulator-first operation and is not an existing-pilot update path.

## Fresh clone: private settings and trust

Prerequisites: Python 3.11+, Git, AWS CLI, OpenSSH, GitHub CLI and authenticated
access to the canonical private repository. Browser preparation additionally
needs the existing Node.js 22+ and installed Edge/Chrome/Chromium. These tools do
not install software, obtain credentials, discover SSH keys or enroll host trust.
Use the AWS identity procedure in the [AWS guide](aws-lightsail-deployment.md);
never copy access keys into a repository, command line, chat or artifact.

From the clone root, establish explicit paths:

```powershell
$Repo = (git rev-parse --show-toplevel).Trim()
$Tool = Join-Path $Repo 'deploy\aws\dashboard'
$Settings = Join-Path $Tool 'local-settings.json'
$State = Join-Path $Repo 'deploy\aws\.state\dashboard'
Copy-Item (Join-Path $Tool 'local-settings.example.json') $Settings
```

Edit the private copy, never the example. The example uses documentation IP
ranges, placeholder pins and `reviewed: false`; it is deliberately unusable.
The strict schema in [settings.py](../deploy/aws/dashboard/settings.py) rejects
unknown fields, missing pins and unreviewed settings. It accepts no embedded
AWS credentials, SSH key contents, OBU credentials or HTTPS passwords.

| Setting | Required operator input |
|---|---|
| `schemaVersion`, `reviewed` | `1`, then `true` only after reviewing all actual values |
| `profile`, `region`, `account` | Existing authenticated AWS profile, exact Region and 12-digit account |
| `instance`, `staticIpResource`, `instanceArn`, `ip` | Exact existing target, static-IP resource, full immutable ARN and IPv4 |
| `sshUser` | Existing SSH account, normally `ubuntu`; no new account is created |
| `keyPath` | Existing private key outside the repository; it is never copied or printed |
| `knownHostsPath`, `knownHostsSha256` | Existing out-of-band-verified OpenSSH trust file outside the repository and its SHA-256 |
| `browserPath` | Optional installed Chromium executable; empty uses `JTT808_TEST_BROWSER`, conventional Windows installations, then PATH |
| `expectedPrevious.release` | Freshly reviewed immutable VM release path |
| `expectedPrevious.sourceCommit` | Its full 40-hex manifest source SHA, **not** a newer docs-only main SHA |
| `expectedPrevious.manifestSha256` | SHA-256 of that immutable release's manifest |
| `reviewedFirewall` | Entire reviewed AWS rule list: TCP22 host sources plus `lightsail-connect`, existing public 443, approved TCP6807 host sources; no IPv6 |

Relative filesystem paths resolve beside the settings file, independently of
the invoking directory. Home/environment expansion is supported. Artifact
locations are fixed under this clone's ignored `deploy\aws\.state\dashboard`;
they are never written beside reusable source. Settings may instead live
outside the repository and be selected with `--settings`.

Provision host trust **out of band**: compare the server's ED25519 fingerprint
through an independently trusted channel before constructing `knownHostsPath`.
Do not use blind `ssh-keyscan`, `StrictHostKeyChecking=no` or trust-on-first-use
as verification. The handoff fingerprint is historical evidence, not permission
to accept a changed key. Compute the reviewed file pin locally:

```powershell
(Get-FileHash 'D:\secure\pilot-known-hosts' -Algorithm SHA256).Hash.ToLowerInvariant()
python "$Tool\settings.py" --settings $Settings
```

Validation reads private settings locally and prints only status and a settings
digest. It does not contact AWS, read the key, or validate live release state.
`--help` and module imports also do not load settings or perform operations.

## Source admission and local preparation

All Git commands inside the helpers run at the root derived from their source
location, not the shell's current directory. Scripts can be invoked by absolute
path from another directory. The following network commands are examples for
a separately authorized future operation, **not actions taken by this promotion**.

After review/publication, explicitly fetch and read back the intended `main`:

```powershell
$Base = '<40-hex reviewed previous deployed source>'
$Commit = '<40-hex reviewed published source>'
git -C $Repo fetch origin main
python "$Tool\verify_main.py" $Base $Commit --allow-network
python "$Tool\package_release.py" $Commit --base $Base --settings $Settings
python "$Tool\deploy_window.py" $Commit --prepare --settings $Settings
```

`verify_main.py` is **read-only with respect to Git/GitHub**. It checks main's SHA
at both start and end and byte-compares every added/modified path through the
GitHub contents API with `ref=main`. It writes only ignored verification evidence.
Renames, deletions and type changes are explicitly rejected; handle such a
publication through a separately reviewed verifier rather than ignoring paths.
The repository identity is defined once in `settings.py`.

For a non-byte-preserving raw response, such as the archived GB18030 DBC,
readback resolves that path through `ref=main` and requires its Git blob ID
to match the committed bytes. It then fetches and base64-decodes the exact
Git blob, verifies size and complete byte equality, and still checks `main`
before and after the whole readback. A changed file or moving branch is not
accepted as an encoding fallback.

Packaging requires that readback cover the reviewed deployed-source-to-new-main
range, and local `origin/main` must name the new commit. It archives committed
blobs using command-scoped LF Git options, never changing Git configuration,
the index or working files. Runtime additions/deletions and changes outside the
four-file dashboard allow-list are rejected. Server, simulator, runtime config,
container and packaging configuration are protected. Docs/tests/controller-tool
changes may accompany the overlay; they are **not** copied into the live release.
With no dashboard runtime change, packaging reports `deployment_required: false`
and creates no deployment archive. Stop there for a docs/tooling-only update.

Archives/specs are immutable per source commit. Do not overwrite artifacts after
a failed run. Inspect their provenance; retain old attempt evidence before using
a separately reviewed new artifact directory/clone if preparation must be repeated.

Preparation copies **every committed JavaScript test dependency**, including
`dashboard_activity_fixture.js`, and the five static assets into ignored state.
It runs the synthetic core under UTC, Los Angeles and Tokyo, the broad real
Leaflet harness (at least 27 viewports, zero errors/CSP violations, maximum one
dashboard request), eight native custom-window checks, and the activity
controller (`active3`, maximum one request). It requires browser execution
within the bounded deployment budget. Prepared membership/hashes are checked
again against committed files before deployment; served static bytes later run
the same harness. No live vehicle payload is exported for browser testing.
Preparation uses synthetic loopback test servers, not the preview service or AWS.

Do all slow source/browser work **before** arming a watchdog. If browser
preparation fails, fix or investigate locally; do not weaken assertions or
extend safety windows to accommodate it.

## Fresh baseline, independent watchdog and inspection

Obtain explicit approval of the account, Region, exact existing resource
names/ARN/IP, original firewall, proposed controller TCP22 `/32` addition and
deadline before any mutation. Publication approval does not provide this.

Capture is read-only network activity: AWS identity/target/firewall reads, public
HTTPS/port probes, and controller IPv4 from `checkip.amazonaws.com`. It is not
an application or firewall change:

```powershell
$Window = [guid]::NewGuid().ToString('N')
$Run = [guid]::NewGuid().ToString('N')
python "$Tool\cloud_guard.py" capture --window $Window --settings $Settings --allow-network
```

Capture never overwrites a baseline. It must exactly match the private reviewed
firewall, have closed SSH from this controller, and be at most 900 seconds old
when a window opens. A changed controller IPv4, target or settings requires
fresh review and a new window. Do not edit an armed window's settings/baseline.
Restoration can use an older baseline only to remove its already-owned SSH delta;
the freshness limit must not prevent cleanup.

Start the watchdog in an **independent normal Windows process** from a trusted
PowerShell console, not a session-attached agent tool process:

```powershell
$Python = (Get-Command python).Source
$WindowState = Join-Path $State "windows\$Window"
$WatchdogArgs = @(
  "`"$Tool\cloud_guard.py`"", 'watchdog', '--seconds', '720',
  '--run-id', $Run, '--window', $Window, '--settings', "`"$Settings`"",
  '--allow-network', '--authorize-change'
)
$Watchdog = Start-Process -FilePath $Python -ArgumentList $WatchdogArgs -PassThru `
  -RedirectStandardOutput (Join-Path $WindowState 'watchdog.stdout.log') `
  -RedirectStandardError (Join-Path $WindowState 'watchdog.stderr.log')
Start-Sleep -Seconds 2
python "$Tool\cloud_guard.py" status --run-id $Run --window $Window --settings $Settings
```

Confirm that the process is running and its `watchdog-<run>.json` is armed with
a fresh heartbeat before continuing. `status` is local-only and requires at
least 600 seconds remaining. The opening command independently checks
PID creation identity and heartbeat; merely seeing a PID is insufficient.
`Start-Process` on Windows permits survival after this invoking CLI/session exits,
but **not** laptop sleep, power loss, OS shutdown, lost AWS credentials or network.
Keep the controller powered, awake and connected for the whole window. For
unattended execution, use an approved always-on Windows controller; don't mistake
this for a cloud-side watchdog. Global TCP6807 discovery has a different
[always-on cloud-side restoration requirement](bus-source-ip-rotation.md).

To inspect the release without activation, use the freshly armed window:

```powershell
python "$Tool\inspect_window.py" --settings $Settings --window $Window `
  --watchdog-run $Run --allow-network --authorize-change
python "$Tool\cloud_guard.py" retire --run-id $Run --window $Window `
  --settings $Settings --allow-network --authorize-change
```

Inspection opens/restores only bounded SSH; it emits sanitized release,
manifest, backend/static hashes, aggregate fleet counts, readiness/listeners
and protection metadata. It saves root-only inspection evidence on the VM,
but does not modify the app, services, registry or database. Compare observed
release/source/manifest to the reviewed pins. A discrepancy is a stop/review
condition, not permission to silently substitute a new baseline.

If inspection changes the expected previous pins, update the private settings
**after** retiring its watchdog. Repeat source admission/preparation as needed.
Deployment uses a new capture, window and watchdog; don't reuse a consumed or
retired run. Never copy session baselines or historical restoration payloads
into a new clone to bypass these reads.

## Authorized deployment and retirement

After local preparation and fresh live inspection, capture a new baseline and
start its independent watchdog using the commands above. Then:

```powershell
python "$Tool\deploy_window.py" $Commit --settings $Settings --window $Window `
  --watchdog-run $Run --allow-network --authorize-change
```

Only when an explicit quiet-fleet exception was approved for this attempt:

```powershell
python "$Tool\deploy_window.py" $Commit --settings $Settings --window $Window `
  --watchdog-run $Run --allow-network --authorize-change --allow-quiet-fleet
```

These are **alternative commands**, not two attempts to run consecutively.
The controller checks published main again, then opens the bounded SSH delta,
transfers only the standalone remote script, committed-blob archive and
allow-listed admission spec. It never transfers private settings, AWS credentials,
SSH private keys or trust files. Stage verifies the exact previous
release/source/manifest, backend compatibility, root-only encrypted backup,
old-row preservation, complete runtime tree and new immutable release.

Before activation, inherited Leaflet served bytes must equal the prior runtime
hash and Git after CRLF normalization; their exact inherited bytes are preserved.
Activation arms VM rollback before switching the symlink. The controller checks
served asset hashes, reruns frozen synthetic harnesses, observes four 30-second
intervals, and checks health/firewall/deadlines before finalizing. Plain listener,
schema, registry/authentication, Caddy and management loopback bindings remain
unchanged. A same-VM encrypted backup is not proof of off-host recovery.

The controller always attempts SSH restoration in `finally`. After success
**or failure**, independently verify exact restoration and retire the watchdog:

```powershell
python "$Tool\cloud_guard.py" check --window $Window --settings $Settings --allow-network
python "$Tool\cloud_guard.py" public --window $Window --settings $Settings --allow-network
python "$Tool\cloud_guard.py" retire --run-id $Run --window $Window `
  --settings $Settings --allow-network --authorize-change
```

Require closed TCP22 from the controller, unchanged complete firewall, authenticated
HTTPS (`401` without credentials), closed public 80/9108/9110, and acknowledged
watchdog retirement/completion. Keep operation IDs and sanitized results in the
ignored artifact evidence. Reload an already-open dashboard browser after an
asset update; API polling cannot replace its JavaScript.

## Failure and recovery

Do not retry a cloud mutation merely because the client timed out. Check the
firewall and existing attempt evidence first. If SSH restoration is unconfirmed:

```powershell
python "$Tool\cloud_guard.py" restore --window $Window --settings $Settings `
  --allow-network --authorize-change
```

This removes only the originally added controller TCP22 `/32`; it cannot repair
unrelated drift. If another rule changed, restoration reports failure even after
closing owned SSH. Escalate that drift rather than replacing the full firewall.
Do not kill or silently delete an unretired watchdog to reopen a window.

An interrupted controller can leave activation/finalization uncertain. Allow
the VM rollback timer to act, then use a **new approved inspection window**
to read the recorded root-only work directory:

```powershell
$Work = '<exact /var/backups/obu-jtt808/live-dashboard-... attempt directory>'
python "$Tool\inspect_window.py" --settings $Settings --window $Window `
  --watchdog-run $Run --recovery-work $Work --allow-network --authorize-change
```

Recovery distinguishes `rolled_back` from a release with a durable `finalized`
marker. A finalization response lost after the marker is installed is not
permission to force rollback. A timer/stop error is not proof that activation
failed. The attempt's root-only `rollback.sh` targets the exact previous release;
manual execution needs separately approved access and review. If rollback is
confirmed, a later authorized deployment can supply `--recovery-work $Work`;
the controller rejects an unconfirmed/finalized prior outcome. Retirement and
complete firewall readback remain mandatory after recovery inspection.

## Artifacts, provenance and local validation

The tracked tools are `cloud_guard.py`, `deploy_window.py`, `remote_release.py`,
`package_release.py`, `inspect_window.py`, `verify_main.py` and their shared
`settings.py`/package initializer. The eight original guard cases are retained
in [the migrated tests](../tests/test_dashboard_deployment_guards.py);
[additional offline tests](../tests/test_dashboard_deployment.py) cover settings,
permissions, paths, SHA/baseline drift, additive restoration, subset packaging,
LF checks and main readback.

Never commit local settings, baseline/firewall snapshots, watchdog records,
known-host trust files, keys/certificates, logs, archives/specs, prepared/served
trees, browser profiles, live registry/payloads, SQLite or generated state.
The default artifact tree and local settings patterns are ignored. Ignore rules
are not encryption or a substitute for restricted local filesystem access.
Do not move generated artifacts into the code directory or force-add them.
The helper intentionally keeps original session artifacts untouched.

Offline verification (no cloud, SSH, GitHub or browser execution):

```powershell
python -m unittest tests.test_dashboard_deployment tests.test_dashboard_deployment_guards -v
python -m compileall -q deploy\aws\dashboard
python deploy\aws\dashboard\cloud_guard.py --help
git diff --check
```

The parent publication workflow runs the complete repository suite separately.
Report local results as local, a future cloud execution as cloud, and physical
traffic/regulatory continuity only when independently observed.

## Initial CAN release profile

The operator authorized CAN publication/deployment on 14 September 2026.
[`can_deploy.py`](../deploy/aws/dashboard/can_deploy.py) and
[`can_release.py`](../deploy/aws/dashboard/can_release.py) reuse the tracked
SSH guard, backup, immutable-tree, rollback and finalization machinery.
`remote_release.py stage --can-profile` explicitly selects `can-ingest-v1`;
omitting it preserves the dashboard-only admission contract.

The complete eight-file CAN payload is mandatory: `protocol.py`, `service.py`,
`dashboard.py`, the three `can.html`/`can.js`/`can.css` assets, and CAN navigation
in `index.html`/`dashboard.css`. Only the three new CAN assets may be added.
Configuration, registry, schema, simulator, vendor assets and other runtime
bytes remain inherited. Candidate configuration is checked under the actual
service user/group before activation, with bytecode writes disabled.

The location JavaScript is inherited byte-for-byte. Navigation is reconstructed
from the committed additive CAN change over the reviewed deployed HTML/CSS;
removing those exact navigation lines must reproduce the previous normalized
files. This excludes the already-published but undeployed active-only playback
controls. The manifest records the derivation source hashes and preserved
location-JavaScript hash: its source commit is **not a full-tree deployment**.
Future changes must review these per-file provenance differences.

Before a deployment window, with the same explicit private settings:

```powershell
$FeatureBase = '85e0a3e39a40d4557c8c3c5ba4cac696b2a13ead'
python "$Tool\verify_main.py" $Base $Commit --allow-network
python "$Tool\can_deploy.py" $Commit --base $Base --feature-base $FeatureBase `
  --prepare --settings $Settings
```

After a local commit, `--local-only-prepare` may accompany `--prepare` to run
offline preparation before publication. Activation always requires main
readback and re-derives/byte-compares the complete prepared package. Artifacts
are immutable under ignored `can-<commit>` state directories. The old-location
browser harnesses come from the reviewed deployed base; the CAN browser uses
the new committed regression and synthetic data. Both run on the prepared
assets before opening SSH, and again on downloaded served static bytes.

Then capture a **new** baseline and arm the independent 720-second watchdog
using the procedure above. Activate only under the approved window:

```powershell
python "$Tool\can_deploy.py" $Commit --base $Base --feature-base $FeatureBase `
  --settings $Settings --window $Window --watchdog-run $Run `
  --allow-network --authorize-change
```

There is no quiet-fleet exception for this profile. Preflight records approved
terminals actively reporting CAN; every such terminal must produce newly
persisted, accepted CAN and location arrivals after restart before finalization.
Previously quiet terminals are not represented as newly verified. Four
30-second observations, old-row/schema/protected-file comparisons, served
hashes, real synthetic browsers and exact firewall restoration remain required.
CAN payloads are inspected only on the VM; exported evidence contains counts
and outcome metadata, not vehicle data bytes.

The controller retains both frozen remote helper modules under a root-only
`controller-can-<commit-prefix>` directory. For CAN recovery, run that installed
`remote_release.py recovery-status --work <recorded-work>` inside a new
authorized SSH window: it needs its adjacent `can_release.py`. Do not use the
older single-file stdin recovery recipe for a CAN-profile state. Never blindly
retry an ambiguous activation; the durable finalization marker protects a
successful release even if the controller response was lost.

The first CAN-profile AWS execution finalized on 14 September 2026 at
21:41:57 IST from `77ff6454175e1daee90ef596663ce9583f23ce6d`.
The [active CAN handoff](handoff.md#active-can-release) records the exact
release, backup, preserved state, served hashes, live CAN/location counts
and retired SSH/rollback guards. This is verified execution of the explicit
CAN profile; it does not retroactively turn every earlier tooling-promotion
claim into a tested cloud operation.

## Numeric CAN readings profile

### Repeated chart-only maintenance

The four-file `can-plots-v1` profile also supports a chart-profile predecessor.
For the 16 September fleet/window update, provide the current chart spec with
`--previous-can-spec`, its numeric predecessor with `--ancestor-can-spec`, and
the initial CAN spec with `--initial-can-spec`. Additional intermediate chart
ancestors can be provided by repeating `--ancestor-can-spec`, newest first.
The bounded chain validates every source/baseline link and reconstructs each
intermediate specification from committed Git content before deriving the
preserved location assets. Missing, reordered, duplicated or unrelated ancestry
is rejected. It does not admit additional runtime paths or a decoder change.

```powershell
python "$Tool\can_deploy.py" $Commit --base $Base --feature-base $FeatureBase `
  --previous-can-spec $CurrentChartSpec --ancestor-can-spec $NumericSpec `
  --initial-can-spec $InitialCanSpec --prepare --settings $Settings
```

Pass the same arguments for execution under a freshly inspected target and
armed SSH window. Prepared and served tests include
`CANFleetBrowserTests` as well as the prior raw/card/history/plot regressions.
Live verification checks all three active-period presets, active3 parity with
Locations, repeated bus selection, explicit none/empty behavior, full fleet
inventory retention and real historical numeric points. The approved
`--historical-data` mode still does not claim current physical-bus continuity.
Read the current full firewall after any IP-rotation operation before capture;
do not overlap rotation and application rollout windows.

### Chart-only maintenance over a numeric release

The separate `can-plots-v1` profile admits exactly four modified runtime files:
`dashboard.py` and `can.html`/`can.js`/`can.css`. It adds no runtime files and
cannot change the decoder, ingestion/ACK path, configuration or location UI.
The initial numeric-upgrade procedure below remains specific to the initial
CAN predecessor; for charts, pass the current numeric predecessor spec as
`--previous-can-spec` **and** its original CAN predecessor spec as
`--initial-can-spec`. The builder checks the ancestry link and both served-file
hash sets while reconstructing the inherited map from committed provenance.
The current target/release/manifest must still be read back against fresh
private settings before activation.

```powershell
python "$Tool\can_deploy.py" $Commit --base $Base --feature-base $FeatureBase `
  --previous-can-spec $NumericSpec --initial-can-spec $InitialCanSpec `
  --prepare --settings $Settings
```

Use those same two spec arguments for deployment in a fresh SSH window.
The explicitly approved `--historical-data` debug mode also admits this
read-only chart profile. Finalization checks real retained numeric samples at
multiple receipt instants, without claiming physical live-bus continuity.
The frozen and served browser checks include the plot regression, covering
historical paging, actual SVG paths, gaps, constant/zero values, inspection,
filters, failures and mobile layout. Old-location bytes, root-only backup,
rollback, protected-file checks and exact firewall restoration remain intact.

The explicit `can-signals-v1` profile admits exactly five runtime paths:
`jtt808_server/can_signals.py`, `dashboard.py` and the three existing CAN
HTML/JS/CSS assets. Only `can_signals.py` may be added. The wire parser,
service/ACK path, configuration, schema and location UI must not change.
Default dashboard admission and the initial eight-file CAN profile remain
separate and unchanged.

Select this profile with `can_deploy.py --previous-can-spec <path>`. The input
must describe the initial `can-ingest-v1` predecessor, with its source equal
to the newly reviewed `expectedPrevious.sourceCommit`. It is not a generic
upgrade switch for arbitrary future backends. The predecessor's location
assets are re-derived from committed provenance and their declared hashes,
not copied blindly from an old restore payload. Remote preflight checks the
current release/manifest/backend and inherited navigation hashes. The map
HTML/CSS/JS and vendor bytes remain identical in the candidate release.

For the initial numeric upgrade, `$Base` is the deployed CAN source,
`$FeatureBase` is its descendant before numerical implementation (runtime
must be unchanged between them), and `$PreviousSpec` is the verified initial
CAN `spec.json`. After publication and main readback:

```powershell
python "$Tool\can_deploy.py" $Commit --base $Base --feature-base $FeatureBase `
  --previous-can-spec $PreviousSpec --prepare --settings $Settings
```

The same explicit `--previous-can-spec` argument is required for activation
inside a newly captured/armed SSH window. Preparation freezes that input.
The location browser uses the predecessor's original map-source tests,
not the newer, undeployed active-only controls. Both the original CAN and
numeric-card browser suites run against prepared and served assets.

Backup, service-identity validation, rollback, four observations, per-target
CAN/location continuity, protected-file checks and complete firewall
restoration remain mandatory. Finalization additionally requires at least one
numeric reading from a post-restart accepted upload. Zero-valued measurements
count; unavailable/error indications do not. Scalar readings and their
provenance may be returned as verification evidence; raw payloads, credentials
and registry contents are not exported. This verifies a standard
interpretation, not a calibrated vehicle-specific measurement.

### Authorized historical debug verification

On 15 September the operator explicitly requested deployment against past
recorded data, without production/live-bus gating. `can_deploy.py
--historical-data` now selects this **explicit** alternative for the five-file
read-only numeric profile only. The ordinary initial-CAN and live numeric
paths keep their existing traffic requirements.

The historical path requires retained CAN history from an approved terminal,
then verifies the new `/api/can?signals=1&history=1&scope=all` output per approved
terminal after activation. At least one actual numeric value must be present.
It records `physical_ingest_continuity_verified: false`; historical parsing is
not live-bus continuity evidence. One post-activation observation replaces the
four live-traffic intervals. Backup, rollback timer, actual service-user config
validation, old-row/schema/protected-file preservation, served browsers,
source pins and complete SSH firewall restoration remain mandatory.

## Initial APC snapshot overlay

`apc_deploy.py` explicitly selects `apc-snapshots-v1` over a reviewed
`vidya-dbc-v1` predecessor. It admits exactly six runtime paths:
`apc.py`, `dashboard.py`, `can.html`, and the three `apc.html`/`apc.js`/`apc.css`
assets. Only the APC module and APC assets may be added. Inherited Locations,
CAN JavaScript/CSS, decoder, ingest, configuration and vendor bytes stay unchanged.
This is not a full-tree checkout and does not activate unrelated older
Locations features that remain absent from the inherited runtime.

Use the same explicit base, feature-base, predecessor/ancestor specifications,
private settings, preparation, guarded staging/activation and retirement
arguments as `source_identity_deploy.py`, but invoke
`python "$Tool\apc_deploy.py"` instead. Preparation and served-asset checks
require all inherited synthetic browser suites plus the real APC browser.
The complete source-identity and Vidya audits remain mandatory; no audit,
query, activation, rollback or SSH deadline is extended.

Initial APC deployment requires that `apc_imports` does not already exist.
On-VM verification checks the read-only `/api/apc?limit=1` response, its explicit
unavailable-storage/cumulative/unverified semantics, and continued absence of
that table. No importer, MQTT client, data upload or APC migration is executed.
Physical-ingest continuity retains the existing per-active-terminal gates;
empty APC output is not evidence that a passenger sensor is connected.
Existing imported APC data or a different predecessor needs separate review.
Publishing this profile or passing local/mock checks does not prove deployment.

## Initial APC snapshots with the Chemito body decoder

`apc_deploy.py --binary-decoder` selects the separate
`apc-snapshots-decoder-v1` profile. It admits exactly the six snapshot-overlay
paths above **plus `jtt808_server/protocol.py`**, over the same reviewed Vidya
predecessor. The original six-file profile still rejects any protocol change;
the remote stage also requires both `--apc-profile` and `--binary-decoder`.
The manifest type is `apc_snapshots_decoder_v1_overlay`. All other backend,
Locations, CAN, configuration, vendor and regulatory boundaries remain unchanged.

Preparation additionally pins and runs the protocol/CAN regressions, original
independent APC sample contract, decoder edge cases and service rejection tests.
The synthetic hex and expected JSON are checked against the frozen commit.
Valid binary APC remains unsupported by the ingest service: it retains decoded
rejected evidence and sends result 3, not success. Malformed bodies retain raw
evidence and receive result 2; encrypted/subpackaged bodies remain unsupported.
No binary APC acceptance, passenger aggregation, import, schema migration,
dashboard integration, device operation or firmware compatibility is established.
The shared timestamp helper retains its default UTC behavior for other messages;
APC itself keeps an unspecified timezone and count semantics.

The same initial no-APC-table requirement, source-identity/Vidya/APC audits,
browser suites, backup, rollback and firewall/watchdog deadlines apply. This
opt-in is not authorization to deploy: review the frozen source, exact seven
files and current AWS target before opening a fresh bounded window.

The VM's actual `verify` path checks APC HTML at `/apc`, not
`/assets/apc.html`; the latter is deliberately not a public asset route.
The deployment regression exercises this verifier against a real synthetic
dashboard HTTP server and checks served byte hashes before the full API audit.
Controller-only browser/routing tests are not a substitute for this VM path.

## Authenticated binary APC acceptance profile

`apc_deploy.py --binary-decoder --accept-binary` selects `apc-acceptance-v1`,
the exact eight-file initial overlay over the reviewed Vidya predecessor:
the seven decoder-profile paths above plus `jtt808_server/service.py`.
The original six/seven-file profiles still reject a service change. Both
controller and remote admission require the separate acceptance opt-in.
No configuration, registry, schema, Locations or vendor file is admitted.
The runtime service change adds only `0x0B19` to normal supported uplinks.

Frozen preparation requires the independent APC sample, decoder, authenticated
acceptance/socket and service-error regressions, all inherited source-identity,
Locations, CAN and Vidya checks and the APC browser. Full on-VM verification
additionally runs the installed release's real loopback socket/SQLite acceptance
check as the unprivileged service user, using only a temporary database and
synthetic registry. It checks both header editions, authentication-before-upload,
repeated arrivals, committed parsed counts, malformed/encrypted/subpackaged
rejections and checksum non-acknowledgement. Finalization requires that evidence.
Production rows are not populated with synthetic APC uploads.

If no approved devices are active, this profile additionally requires the
operator-approved `--allow-quiet-fleet` flag. The existing per-active-terminal
continuity requirements remain when devices are active. Synthetic capability
is not fresh physical-APC delivery. Staging, backup, preservation audits, served
hashes/browsers, independent rollback, four observations and all existing
API-query, overall rollback and SSH deadlines remain unchanged.

Following the operator's explicit instruction on 9 December, this acceptance
profile no longer has the fixed 90-second activation/finalization command cap.
Those commands instead use the time remaining in the independent 480-second
rollback window, minus a 60-second margin. Served-browser commands and
read-only SSH retries also honor that remaining budget; elapsed time is
recomputed before each retry. Intermediate reservations that assumed a
90-second audit do not reject an otherwise in-budget acceptance rollout.
All four 30-second observations and complete audits remain mandatory. Other
release profiles retain their existing command limits. See the
[deadline regressions](../tests/test_apc_deadline.py), which exercise full
audits longer than 90 seconds and rollback at the outer boundary.

For a target whose reviewed existing TCP6807 rule is already `0.0.0.0/0`,
private settings may explicitly include `"preservePublicIngest": true`.
This admits that exact existing IPv4 ingest rule only; it cannot broaden SSH,
accept mixed public/source CIDRs, open another port, or change the complete
baseline. Capture must match the reviewed live firewall before opening; the
only mutation remains the temporary controller TCP22 `/32`, removed on closure.
Without that flag the original host-source-only validation remains in force.
This accommodates the operator's separately approved roaming-device exposure,
not a recommendation to expose a plaintext production listener publicly.

Read-only inspection remains available when rejected traffic is arriving without
any currently active approved identity. Inspection records that state rather
than treating it as deployment authorization or successful physical ingestion.

## Service-only source-IP policy maintenance

`apc_deploy.py --binary-decoder --accept-binary --source-ip-independent`
selects an explicitly admitted **service.py-only** successor over the initial
finalized APC acceptance release. It cannot change configuration, registry,
storage, protocol, assets or any other runtime file. The manifest type is
`source_ip_independent_v1_overlay`; the inherited APC profile and its complete
reviewed ancestry remain required. Omitting the new opt-in rejects this payload.
Use the fresh deployed APC source as both `--base` and `--feature-base`, its
verified specification as `--previous-can-spec`, and every earlier specification
newest-to-oldest through the initial CAN release.

All inherited API/identity/Vidya/APC audits, encrypted online backup,
row/schema/protected-file preservation, guarded staging/activation and four
observations remain mandatory. Following the operator's explicit instruction
on 9 December, this service-only profile doubles both the controller and
independent VM rollback window to **960 seconds**, retaining the 60-second
controller reserve. All other profiles retain 480 seconds.
Installed-code verification additionally runs real loopback registration,
authentication and heartbeat exchanges for both header editions with deliberately
nonmatching registry CIDRs. It requires successful roaming admission, rejection
of bad secrets, unauthenticated/unknown/disabled devices, and committed raw rows
before ACK, using only a disposable database as the unprivileged service user.
Finalization requires that evidence as well as the inherited APC socket check.
Quiet-fleet approval remains explicit; no fresh physical continuity is claimed
without accepted arrivals. This changes application admission, not AWS firewall
rules, enrollment or provisional all-zero source-scoped bus identity.

For an explicitly approved retry, preparation may use
`--reuse-browser-evidence <previous-preparation-directory>`. The previous
immutable bundle must pass all recorded file hashes, contain passing Locations
and complete source-IP profile browser evidence, and have exactly the same
served-asset hashes as the new candidate. The original browser results and
source commit are recorded as reused evidence, not a new browser run.
`--skip-browser-checks` during stage/activation requires this frozen proof.
Live served assets are still downloaded and hash-checked; only the browser
processes are skipped. These options are restricted to source-IP maintenance.
Use a fresh independent SSH watchdog with `--seconds 1440`; activation requires
at least 1,020 seconds remaining. The normal 720-second option remains the
default; heartbeat, process-identity, restoration and retirement checks are
unchanged for both admitted durations.

If later commits on `main` include unrelated runtime changes,
`--runtime-source <full-reviewed-ancestor-SHA>` selects the already published
service-only application source while helpers remain pinned to the current
published deployment commit. Both pins are recorded. The selected runtime
must descend from the deployed baseline, precede the tooling commit, have a
verified historical `main` readback, and change exactly `service.py` relative
to that baseline. All other backend bytes and served assets are inherited.
This does not admit newer configuration, modules or Authority API wiring.

## Single full audit for identity-based deployments

For source-identity, Vidya and APC profiles (including service-only source-IP
maintenance), activation now performs the runtime/protected-tree and served-hash
checks, readiness/listener checks, schema/count checks, enrollment-revocation
checks and a fresh ingest baseline without repeating the exhaustive audit.
Its receipt explicitly says `activation_only: true` and
`full_preservation_check: false`; it is not finalization evidence.

The four existing observation intervals remain unchanged. Finalization runs
the complete fresh dashboard/API, decrypted-backup row-preservation, retained
source-isolation, DBC and applicable APC/source-IP socket audits exactly once
in the normal activation-to-finalization path. It also checks that the
application PID still matches the activation baseline. No API results are
cached or carried forward as a fresh audit. An explicit full `verify` or
finalized-release recovery inspection still runs the complete audit.

This supersedes the repeated activation/finalization full audits described
above for these profiles only. Other profiles, staging backups, query limits,
rollback deadlines and SSH guards are unchanged. A failure detected by the
deferred exhaustive audit can keep the candidate active longer than an
activation-time audit would; the independent rollback remains armed until the
full final audit passes and the finalization marker is durably installed.
Publication and local tests of this optimization do not establish an AWS run
or a measured production speedup.

## Consistent online backup under concurrent ingestion

The SQLite copy pins an explicit read-only WAL snapshot before incremental
backup and releases it on success or error. Without this transaction, new
arrivals can restart each backup step indefinitely, even when no approved bus
is active. The snapshot does not stop live ingestion; its lifetime retains WAL
history, so existing disk-space checks still apply. Encryption/decryption byte
comparison, SQLite integrity, old-row retention, protected-file verification
and all existing stage, freshness and rollback deadlines remain required.

The synthetic [backup regressions](../tests/test_backup_snapshot.py) commit
new rows between copy steps, require a complete consistent pre-copy image,
and verify error propagation and snapshot release. A timed-out SSH stage is
not proof that its remote helper stopped. Inspect the exact helper/work and
active release under a fresh guard before retrying; stopping a surviving helper
and removing its specifically identified temporary plaintext require approval.

Published-file readback also handles Windows `gh` raw-response decoding
failures explicitly: it reports the unavailable raw path, verifies the file's
`main` metadata names the expected Git blob, fetches and base64-decodes that
blob, then requires exact committed bytes. The start/end `main` pin checks and
all-file verification remain unchanged; a failed raw request alone is never
accepted as evidence. See [binary readback tests](../tests/test_main_readback.py).
