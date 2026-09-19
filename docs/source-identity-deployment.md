# Source-scoped zero-ID overlay

`source-identity-v1` is a separate, exact deployment profile, not a general
backend update or a source-IP rotation. It admits **only modifications** to:

- `jtt808_server/storage.py`;
- `jtt808_server/dashboard.py`;
- `jtt808_server/dashboard_assets/can.js`.

No runtime file can be added, removed or renamed. The approved scope changes
future all-zero-terminal location identity and read-only historical projection;
the JT/T 808 wire terminal ID remains digits. The dashboard key is the 12- or
20-digit zero ID followed by `@` and a canonical recorded source IP. This key
distinguishes recorded sources, **not independently verified physical buses**.
Known terminal IDs retain their original identity across source changes.

This guide describes reusable tooling and local validation, **not an AWS
deployment result**. The current runtime record remains in the
[handoff](handoff.md#current-state). Follow the
[existing dashboard guard/backup procedure](dashboard-deployment.md) and
[pilot safety boundaries](pilot-runbook.md). Do not use the generic provisioner.

## Admission and inherited runtime

The [thin controller](../deploy/aws/dashboard/source_identity_deploy.py) reuses
the [CAN controller](../deploy/aws/dashboard/can_deploy.py),
[profile builder](../deploy/aws/dashboard/can_release.py), independent SSH guard
and [remote lifecycle](../deploy/aws/dashboard/remote_release.py). Existing
dashboard/initial-CAN/numeric/chart profiles retain their own admission and
traffic requirements. `--can-profile` alone cannot admit this new profile.
The remote stage explicitly requires `--source-identity-profile`.

The immediate predecessor must be a chart-profile spec. Every intervening chart,
numeric and initial CAN spec is reconstructed from committed Git content,
newest-to-oldest, ending at the original `can-ingest-v1`. Missing, altered,
duplicated, reordered or unrelated specifications fail admission. The original
location JavaScript, projected navigation HTML/CSS and vendor assets are
inherited; **main's undeployed active-only map controls are not copied**.
CAN HTML/CSS and the decoder are also inherited from the chart predecessor.

Preparation reads committed blobs, not dirty runtime files. It pins local
executable dashboard tooling, Python server/simulator/test dependencies and
JavaScript fixtures to the frozen commit; unrelated source-rotation controller files are
not executed or deployed. Admission requires no runtime differences between
`--base` and `--feature-base`, followed by precisely the three changes above.
The complete deployed-base-to-main range must have successful
[`verify_main.py`](../deploy/aws/dashboard/verify_main.py) byte readback.
Main is checked again before opening SSH and before finalization.

Preparation is immutable under ignored
`deploy\aws\.state\dashboard\source-identity-<commit>`. It freezes the archive,
admission spec, supplied ancestry, three remote helpers, inherited-map tests,
served assets, settings digest and browser receipt. Execution reconstructs the
package and compares these files again against Git and the fresh reviewed
settings. A settings/firewall/pin change invalidates preparation. Do not edit
receipts to reuse it; preserve failed-attempt evidence and prepare in a
separately reviewed clean clone if necessary.

## Required predecessor specifications

For the approved September 2026 composite predecessor, supply these exact
specifications as explicit **local file paths**:

| Argument | Specification source commit |
|---|---|
| `--previous-can-spec` | `86c79c64d606501295b9b57e8e6888d26878d390` |
| first `--ancestor-can-spec` | `04c2bd2936454ee01173276a1f6be7e38a04b110` |
| second `--ancestor-can-spec` | `b9cb777bd516acca28b8f41e36c6de5668f9fd58` |
| `--initial-can-spec` | `77ff6454175e1daee90ef596663ce9583f23ce6d` |

Use previously retained `spec.json` evidence, not hand-written substitutes.
The corresponding installed root-only controller directories on the VM use
`/var/backups/obu-jtt808/controller-can-<first-12-source-hex>/spec.json`.
Reading them needs a separately guarded authorized inspection. Their contents
are derivation evidence, not permission to restore historical firewall/config.
The initial specification carries the older map baseline and feature-base pins;
do not replace them with current main.

Fresh private settings must still match the actual current runtime:

```text
expectedPrevious.sourceCommit:
  86c79c64d606501295b9b57e8e6888d26878d390
expectedPrevious.release:
  /opt/obu-jtt808/releases/live-86c79c64d606501295b9b57e8e6888d26878d390-20260916T140259Z
expectedPrevious.manifestSha256:
  a0cfbef1252685dfee617ac59f2092a4c81d3aefae0b91ee31a86d8c569d31ad
```

These are expected pins, not evidence they still match. Inspect the target,
complete firewall, manifest, runtime hashes, registry/protected-file hashes and
source-rotation cleanup first. Stop if a rotation is active or zero-ID test
enrollment remains enabled. Do not reopen unknown-terminal enrollment, rotate
source IPs, copy an old firewall list, or change authentication to obtain
traffic for this rollout.

## Prepare, then deploy only inside a fresh guard

After the runtime/tools/tests have been reviewed, committed and published,
set explicit paths from the repository root:

```powershell
$Repo = (git rev-parse --show-toplevel).Trim()
$Tool = Join-Path $Repo 'deploy\aws\dashboard'
$Settings = Join-Path $Tool 'local-settings.json'
$Base = '86c79c64d606501295b9b57e8e6888d26878d390'
$FeatureBase = 'a8b5f874b1d28b6ba10e6eb3d73ba7be20de6f42'
$Commit = '<new full frozen commit SHA>'
$PreviousSpec = '<private local 86c79c64d606 spec.json>'
$PlotSpec = '<private local 04c2bd293645 spec.json>'
$NumericSpec = '<private local b9cb777bd516 spec.json>'
$InitialSpec = '<private local 77ff6454175e spec.json>'

git -C $Repo fetch origin main
python "$Tool\verify_main.py" $Base $Commit --allow-network
python "$Tool\source_identity_deploy.py" $Commit --base $Base --feature-base $FeatureBase `
  --previous-can-spec $PreviousSpec --ancestor-can-spec $PlotSpec `
  --ancestor-can-spec $NumericSpec --initial-can-spec $InitialSpec `
  --prepare --settings $Settings
```

`$FeatureBase` is the reviewed last commit before these three runtime edits,
not an automatically discovered branch tip. `--local-only-prepare` may accompany
`--prepare` for committed local validation before publication; it cannot bypass
execution's published-main admission.

Preparation requires real installed Chromium/Node execution with synthetic
data: inherited-map browser checks and all seven integration suites (raw CAN,
numeric cards, history, plots, fleet/window, source-identity CAN and source-pair
map/CAN integration). The source-pair map test consumes the inherited map
JavaScript through the same patched asset directory as the served checks.
Every frozen source-bus identity case also runs before browser timing (currently
12; the exact count is derived from the frozen class, with at least 11 required).
Missing
browsers, skips, source drift or exceeding the existing 60-second preparation
budget are failures, not permission to weaken the rollback window.
The Python harness executes the byte-matched local source/test tree rather
than a partial extracted test package: every committed Python test and
JavaScript fixture is pinned, including indirect imports. This avoids omitting
the source-bus fixture's simulator and shared-test dependencies.

Only after preparation, use the existing
[fresh capture/watchdog procedure](dashboard-deployment.md#fresh-baseline-independent-watchdog-and-inspection)
with a **new** window and independent 720-second watchdog. Keep the controller
awake. The only firewall delta is the approved temporary controller TCP22 `/32`;
all bus-source rules are preserved. Then:

```powershell
python "$Tool\source_identity_deploy.py" $Commit --base $Base --feature-base $FeatureBase `
  --previous-can-spec $PreviousSpec --ancestor-can-spec $PlotSpec `
  --ancestor-can-spec $NumericSpec --initial-can-spec $InitialSpec `
  --settings $Settings --window $Window --watchdog-run $Run `
  --allow-network --authorize-change
```

There is no `--historical-data`, `--allow-quiet-fleet` or unknown-enrollment
switch on this wrapper. Retained zero-ID verification is part of its explicit
profile, not a blanket relaxation of the original CAN traffic gate.

## What must pass before finalization

1. Fresh release/source/manifest and all baseline backend hashes match; the
   predecessor manifest's file hashes and inherited static source hashes match.
2. Online SQLite backup and protected-file archive are encrypted, decrypted and
   verified using the existing root-only procedure. Keys remain on the same VM:
   this is **not off-host recovery**.
3. Candidate configuration passes under the actual service user/group with the
   inherited environment; all non-overlay runtime bytes remain unchanged.
4. The independent 480-second VM rollback timer is armed before activation.
   Downloaded served static bytes match and rerun the inherited-map plus seven
   integration suites against synthetic data. No vehicle payload is downloaded.
5. The [read-only evidence helper](../deploy/aws/dashboard/source_identity.py)
   independently groups retained raw arrivals by zero wire ID and canonical
   source. It requires at least two **location-bearing** source pairs for the
   same zero ID. The complete inventory, including known terminals and every
   rejected-only zero source, must fit the existing 50-bus activity/replay and
   100-bus CAN-inventory bounds. Exceeding a bound fails with actual zero-source
   and total-bus counts plus both limits; no source is silently truncated.
   The evidenced 22 zero-source groups plus six ordinary IDs fit these bounds:
   all 28 cards remain visible and all 22 source groups receive full verification.
   Successful historical `0x0102` counts alone establish the three historical
   authentication observations; the other 19 rejection-only sources are not
   labelled authenticated or verified physical buses.
   CAN presence is **not required**:
   location-only and registration-only sources can legitimately have zero CAN.
   For every source without retained CAN, counts must be exactly zero, uploads
   and history/series empty, and scan errors/cursors/continuation absent.
   Sources with retained CAN still require full independent source verification.
   A registration-only group may also have zero locations; neither missing
   measurement type is borrowed from a known bus or fabricated. API inventory, selected
   location counts, logs, CAN uploads/history/series and movement activity must
   remain source-separated. Returned raw arrival IDs are checked against their
   recorded source in SQLite. Historical page limits remain explicit.
6. Both 12- and 20-digit zero-ID enrollment remain revoked. No accepted zero-ID
   arrival may appear after preflight. Zero-ID verification uses retained data
   only; the tools never re-enroll a test identity.
7. **Every independently known terminal active at preflight** must produce new
   accepted traffic after the post-restart fence. If it was sending locations
   or CAN in the preflight interval, each of those observed message classes
   must resume for that same terminal. Aggregate fleet growth cannot substitute
   for a missing terminal. Four 30-second observations are retained.
8. Old rows/schema, registry/protected files, Caddy PID, management-loopback
   listeners and the exact immutable previous release remain unchanged.
   Finalization durably records its marker before disarming VM rollback.
9. Finally, remove only owned temporary SSH access, verify the complete original
   firewall and closed public 22/80/9108/9110, verify HTTPS still requires
   authentication, and acknowledge independent watchdog retirement.

The shared controller retains `can-finalized.json`, `served-browser.json` and
`can-firewall-final.json` under the window state directory. Its
`can_deployment_complete` event includes `release_profile: source-identity-v1`,
the frozen commit, work/backup directory and manifest hash. Detailed
`can.source_identity` evidence includes:

- `retained.source_groups`, per-group location/CAN counts, explicit
  `can_absence_verified`, bounded history scan counts/continuation flags and
  source-filter verification;
- actual `total_bus_inventory`, both API bounds, historical-authentication,
  location-bearing and rejection-only source-group totals, and accepted
  location **arrival** counts (separate from logical deduplicated reports);
- `zero_enrollment_revoked`, `new_accepted_zero_frames: 0`;
- `known_targets_required`, each known terminal's post-restart accepted count
  and required/resumed message classes;
- `zero_live_traffic_required: false`,
  `physical_ingest_continuity_verified: false`, `live_payload_exported: false`.

Observed arrivals are not a lossless physical-delivery, calibrated-signal,
regulatory-portal or hardware-identity claim. A quiet known fleet can finalize
with retained evidence but must retain that limitation explicitly.

On failure, the shared controller attempts exact rollback and firewall
restoration. Do not blindly rerun a mutation after an ambiguous response.
Recovery uses the installed `remote_release.py` beside **both**
`can_release.py` and `source_identity.py`; the prior single-file helper cannot
verify this profile. Preserve the recorded work directory and use a new
authorized inspection window, following
[failure/recovery](dashboard-deployment.md#failure-and-recovery).

## Local validation

```powershell
python -m unittest tests.test_source_identity_deployment tests.test_source_identity_browser `
  tests.test_can_deployment tests.test_can_signal_deployment tests.test_can_fleet_deployment `
  tests.test_can_plots.CANPlotDeploymentTests `
  tests.test_can_history.CANHistoryTests.test_explicit_historical_finalization_needs_numeric_values_not_live_arrivals `
  tests.test_dashboard_deployment tests.test_dashboard_deployment_guards -v
python -m compileall -q deploy\aws\dashboard
node --check tests\source_identity_browser.js
node tools\check_doc_links.js
git diff --check
```

These tests use synthetic SQLite/loopback data and mocked cloud/controller
operations. They do not establish that this tooling ran against AWS.

## Bounded observations and full final audits

The identity profile distinguishes **full verification** from its four
30-second **continuity observations**. At 22 zero-source groups and two active
known terminals, a full verification performs 75 JSON API requests in addition
to runtime hashing, decrypting the verified backup and exact old-row `EXCEPT`
comparisons. Repeating that entire audit inside each generic 45-second poll
is not a bounded observation strategy for this inventory.

The controller now requests `verify --observation-only` for these four polls.
This mode is admitted only for an already activated source-identity release.
Every observation still checks immutable old/new runtime trees, served overlay
hashes, protected files, readiness, listeners, schema/count floors, unchanged
application/Caddy PIDs, complete bounded source inventory, revoked zero
enrollment, no new accepted zero arrivals, and per-known-terminal post-restart
message counts. It neither decrypts the old backup again nor repeats the full
retained-source API matrix. Its receipt explicitly reports
`observation_only: true` and `full_preservation_check: false`; it does not
claim that old-row/API verification was performed during that poll.

**Activation and finalization still perform the full, unchanged preservation
and source-separation assertions.** They check every retained source, including
all rejection-only sources and complete CAN-absence assertions. Neither cached
API evidence nor an observation receipt can finalize the release. Finalization
must independently verify all old rows, schema, protected/runtime bytes and
all source-filtered APIs again, and every preflight-active known terminal and
its required location/CAN message classes must have resumed.

The 480-second VM rollback and 720-second independent SSH watchdog are unchanged.
Observation SSH calls retain their 45-second timeout; controller admission
reserves all three read-only transport attempts plus retry pauses and rollback
margin. Full finalization has the same 90-second command allowance as activation,
rather than the previous 60 seconds. It requires sufficient controller/watchdog
time first, a bounded 20-second main readback, and another budget check immediately
before finalization. Existing non-identity profiles retain their prior scheduling.
Insufficient time still causes rollback, not an extension of either guard.

Identity helpers emit timed `verification_phase` records for runtime integrity,
dashboard API, database preservation, profile API and completion. Observation
receipts are saved separately as `observation-*.json`; full receipts additionally
include `verification_seconds`. Controller completion/timeout records identify
the operation and elapsed time. On timeout, only allow-listed phase names and
elapsed times are recovered from partial SSH stdout; command arguments, stderr,
credentials and payloads are not echoed. A phase start is not a successful check.
Use these records to distinguish API cost from preservation cost; total elapsed
time alone cannot identify a slow SQL statement.

Run the additional offline regression suite:

```powershell
python -m unittest tests.test_source_identity_observation -v
```

It covers the 22-source matrix, absence of repeated observation API calls,
continued strict final audits, exact old-row byte comparison, revoked/known
identity gates, application restart detection, sanitized timeout evidence and
rollback after a simulated observation timeout. A virtual-clock controller
case uses 63-second full audits, a 50-second served-browser phase and two-second
observations: it completes in 304 seconds within the unchanged 480-second
window. This is a scheduling regression, **not a VM performance measurement**.
Changes to these executable tools require a new committed source and immutable
preparation; preserve earlier failed-window artifacts rather than replacing them.
