# Project handoff and resume guide

## Current state

This section is the current resume entry. The dated records in the
[historical archive](#historical-checkpoint-archive) preserve engineering
evidence, including superseded behavior and unsuccessful deployment attempts.
They are not current instructions. The canonical repository is
<https://github.com/kwatra/obu-jtt808>; read `AGENTS.md` and its mandatory
document sequence before changing or deploying anything.

### Active CAN release

**The device-check bypass is deployed, enabled and finalized**, at
**9 December 2026, 12:13:52 UTC / 17:43:52 IST**.
The operator explicitly requested publication to `main`, deployment and a
restart with checks disabled, then confirmed bypassing registry membership,
enabled status, authentication comparison and prerequisite authentication on
the already public TCP6807 listener. This permits terminal impersonation,
unverified telemetry and storage growth; it is not device enrollment.
**The newer Authority API, configuration and service wiring remain undeployed.**

Published implementation:
[`e7ad45c997b94c5316977a3d44e36471cbfc1053`](https://github.com/kwatra/obu-jtt808/commit/e7ad45c997b94c5316977a3d44e36471cbfc1053).
Sanitized failure diagnostics:
[`cf4118df821c8d250f57b5b32d450bfb041f746e`](https://github.com/kwatra/obu-jtt808/commit/cf4118df821c8d250f57b5b32d450bfb041f746e).
Finalized source/tooling:
[`37bf0aa0d44e61c61c9df37a6ae078a80530dd1f`](https://github.com/kwatra/obu-jtt808/commit/37bf0aa0d44e61c61c9df37a6ae078a80530dd1f).
Every one of the 11 net changed application, helper, test and documentation
paths since `8a4dacba25b3a96e6504fa06ad7877e4e60c01e4` was read back
byte-for-byte through GitHub's `main` reference before deployment.

| Item | Verified current value |
|---|---|
| Runtime provenance | Prior composite `live-d4fa14b...-20261209T085241Z`, plus only the three uniquely anchored bypass feature deltas; not the complete application tree at the deployment SHA |
| Underlying source pins | `cli.py` and `config.py`: `828a42bd27f62c0e7e5d27035078f969aa7ab081`; `service.py`: `c9598989cee2898c1a58d84f0bc13b557089272e` |
| Deployment/tooling source | `37bf0aa0d44e61c61c9df37a6ae078a80530dd1f` |
| Active release | `/opt/obu-jtt808/releases/live-37bf0aa0d44e61c61c9df37a6ae078a80530dd1f-20261209T120640Z` |
| Manifest SHA-256 | `2e5a340536d56ad9135b2e1fba24eaae03f6ffc21912f59c70f58cf013a47a22` |
| Previous release / rollback target | `/opt/obu-jtt808/releases/live-d4fa14bef0186bc7e6f48f57b4ad9ef6601f9a46-20261209T085241Z` |
| Backup / rollback work | `/var/backups/obu-jtt808/device-checks-37bf0aa0d44e-20261209T120640Z` |
| Effective process setting | `JTT808_DISABLE_DEVICE_CHECKS=true`, read from the restarted process; loopback metric `jtt808_device_checks_disabled 1` |
| Persistent override | `/etc/systemd/system/obu-jtt808.service.d/90-disable-device-checks.conf`; the only protected-file addition |
| Latest application restart | `2026-12-09T12:10:03Z`; PID `708495`, active and ready, zero automatic restarts at finalization |
| CAN / APC pages | <https://13.234.212.151/can> / <https://13.234.212.151/apc>, existing authenticated Caddy |
| Full inventory checked at finalization | 44 cards; all six pre-existing active terminal/message-class streams resumed |
| Final database audit fence | Raw arrival `110496`, latest accepted `2026-12-09T12:12:23.458+00:00`; 110496 raw/messages, 43470 logical locations, unchanged schema |

| Changed runtime file | Verified SHA-256 |
|---|---|
| `cli.py` | `f5bbc31fe3ffa2e8cb206a2fd5028a8c1107ebffebe6d691503f2d337af5703f` |
| `config.py` | `15974591227614f47a372ab3101fbfffe48824a7a444b15c8b7b4bdbcf747c8d` |
| `service.py` | `27c76cd097a3ff58ce824cb1c94e1832bfc73a13b56df2ddbdd132dcfce6090f` |

After the restart, the audit observed accepted heartbeats (30), registration
(1), authentication (6), locations (444), CAN uploads (27) and JSON status
`0x0B12` (6). No `0x0B19` APC report appeared in that post-restart audit
through `12:12:24.473 UTC`; physical passenger-count reception is still
unverified. Accepted authentication is explicitly recorded as bypassed, not
proof that a secret matched or that a sender is genuine.

Checksums, parsing, unsupported-message/encryption/subpackaging rejection,
one-terminal-per-connection consistency, bounded resources, transactional
commit-before-success ACK and existing location deduplication remain enforced.
Registration returns public `DEVICE-CHECKS-DISABLED`, never an enrolled secret.
The registry, all inherited runtime outside the three files, existing protected
files and predecessor release were hash-checked unchanged. Encrypted online
SQLite and protected-file backups were verified by decryption; a full retained-row
comparison and schema audit passed. These remain same-VM backups, not off-host
disaster recovery.

Four 30-second observations and the complete 44-card dashboard/replay/privacy
audit passed. Installed-code legacy/2019 socket probes used temporary synthetic
databases, verified bypass/default enforcement and commit-before-ACK, and did
not write the production database. The 960-second VM rollback was disarmed only
after durable finalization. Temporary SSH was closed, the complete firewall
restored, and the independent 1,440-second watchdog retired and exited 0.
HTTPS returned authenticated 401 with verified TLS; the certificate now
observed expires `2026-12-16T01:55:42Z`. Its renewal mechanism was not changed
or independently investigated.

The full `python -m unittest discover -s tests -v` run passed 526 of 527
tests with one expected optional-capture skip in 166.145 seconds. After the
approved deployment-timeout adjustment, the 151 affected deployment regressions
passed in 37.238 seconds; the exact command and earlier failed attempts are in
the [bypass rollout record](#device-check-bypass-rollout-9-december-2026).
PowerShell/Bash syntax, document links and whitespace checks passed.

All served assets, static Vidya/J1939 mappings, DBC notice, protocol decoder,
storage and JSON-import APC page remain inherited. Live binary APC still creates
no passenger aggregation or JSON import; it does not populate `/apc`.
See [bypass semantics and reversal](server.md#explicit-device-check-bypass)
and the [dedicated deployment path](dashboard-deployment.md).
The flag persists across restart until explicitly reversed; restore
`false`/remove the override and perform an approved restart to restore
registry/authentication enforcement. A future inspection or rollout needs
fresh target, complete-firewall and composite-runtime pins.

### Source-IP rotation tooling

The [one-command rotation guide](source-ip-automation.md) documents the default
five-minute discovery window, authenticated source admission, configurable
five-day stale-firewall pruning, independent VM cleanup lease and recovery.
The first supervised automated run's evidence is in the
[16 September rotation archive](#automated-source-ip-rotation-16-september-2026).
Private settings, SSH trust/key paths, live registry contents, signed requests
and generated run evidence remain excluded from Git. A newer application
deployment requires freshly reviewed release/source/manifest pins before
another rotation; publishing the tooling does not deploy or authorize one.

After integration with the finalized CAN handoff, local
`python -m unittest discover -s tests -v` ran **328 tests in 138.175 seconds:
327 passed, one expected optional-capture skip**. The 97 focused rotation tests,
isolated VM-package imports, Python compilation, PowerShell/Bash syntax,
documentation links and whitespace checks passed. These are merged-source
checks, separate from the archived supervised AWS execution.

### Inherited location behavior

The operator requested ten-minute activity colors on both timelines,
latest-active report presets and a three-bus default on 6 September 2026. The current
[operator guide](../README.md#dashboard-operator-guide) and
[server reference](server.md#operator-dashboard) describe the implemented
behavior without the sequence of obsolete defaults.

Activity timelines and presets are now published and deployed from
[`ddbae457434274a276908cc3db85f7e69fc5ea74`](https://github.com/kwatra/obu-jtt808/commit/ddbae457434274a276908cc3db85f7e69fc5ea74).
The browser defaults to **Last active >3bus**, meaning at least three selected
buses with qualifying movement reports per ten-minute receive bucket. The
one/two/three-bus presets resolve the latest consecutive qualifying run, not
the latest bounded page. No match is explicit empty history, not a fallback.
Custom/report colors use receive time; playback colors use corrected GPS time.
Gray is zero, blue one, green two, purple three and orange four or more;
exact counts remain accessible. See the
[activity contract](server.md#ten-minute-movement-activity-and-last-active-presets).

All 18 source/doc/test files were read back byte-for-byte from `main`.
The release manifest records `dashboard_activity_timeline_and_presets_overlay`;
only `dashboard.py` and the three dashboard HTML/CSS/JS assets changed in the
runtime. Other backend modules, ingest, storage/schema, protocol, vendor files,
configuration and deployment source remain unchanged.

### Last finalized deployment

**Superseded application-release table:** the following September 6 values
document the earlier activity rollout. The [active CAN release](#active-can-release)
above now supplies the current source, manifest, backup and rollback target.
The unrelated active-only playback feature remains undeployed.

These are recorded observations, not a perpetual health claim. A newer
documentation/test commit on `main` alone does not establish a new live runtime.
Read the active symlink, immutable manifest and served hashes together before
an authorized update.

| Item | Last confirmed value |
|---|---|
| Source commit | `ddbae457434274a276908cc3db85f7e69fc5ea74` |
| Finalized UTC / IST | `2026-09-06T16:41:54Z` / 22:11:54 IST |
| Active release | `/opt/obu-jtt808/releases/live-ddbae457434274a276908cc3db85f7e69fc5ea74-20260906T163834Z` |
| Manifest SHA-256 | `c25b22b782a6823415ef957de231f5daee9851ea7e533cac604067c84376549f` |
| Previous release / rollback target | `/opt/obu-jtt808/releases/live-580a41ed98264692254385c9705ae5e0196df43c-20260906T115156Z` |
| Encrypted backup / rollback directory | `/var/backups/obu-jtt808/live-dashboard-ddbae4574342-20260906T163834Z` |
| Dashboard API SHA-256 | `76fd96aa59a04bd5664c1cc4ccbec5bed036f2aa7714955fd68d44159931d2bf` |
| Served JavaScript SHA-256 | `c9c64c3343101b3d8d1562847b7c5d546c164552f110dd9d032aefd21541eec2` |
| Served HTML SHA-256 | `789d72adb2e760d9bbd93c564229430f0c2180dae114af3f1cd56b0f8a1628d1` |
| Served CSS SHA-256 | `2b67cc56c66be170b7d98e3397e1a952dcee08151124136a32a3a6a7e50b628e` |

The inherited `/etc/obu-jtt808/deployed-commit` is an annotated overlay marker,
not the current dashboard source SHA. Its preserved SHA-256 is
`dc9e3e5224d6ff7aeee2d009c9fc4f8a807f30d389648edd511bd6edd7b8e457`.
Do not overwrite it to match Git. Vendored Leaflet on the VM has known CRLF-only
differences from Git's LF files; verify normalized equality and exact inherited
served bytes rather than rewriting vendor files.

### AWS and firewall baseline

**9 December device-check-bypass closure (latest independent readback):**
TCP6807 is `0.0.0.0/0`, already present and explicitly approved for preservation.
TCP22 is exactly `49.207.195.162/32`, `49.207.196.235/32`,
`49.207.201.173/32`, `49.207.204.12/32` plus `lightsail-connect`;
TCP443 is `0.0.0.0/0`. No IPv6 rule is present. Temporary controller
`49.207.223.77/32` was removed after each guarded operation. Public
22/80/9108/9110 were closed at closure; HTTPS returned authenticated 401
with verified TLS. These are recorded observations, never a future restore
payload. The rollout did not broaden network ingress, change the registry or
enroll devices. Application registry/authentication enforcement is now explicitly
bypassed as recorded in the [active release](#active-can-release).

**8 December APC-attempt recovery closure (historical readback):**
TCP6807 is exactly `106.194.104.5/32`, `106.210.37.52/32`,
`223.237.25.159/32` and `223.237.9.178/32`. TCP22 remains
`49.207.195.162/32`, `49.207.196.235/32`, `49.207.201.173/32` and
`49.207.204.12/32`, plus `lightsail-connect`; TCP443 remains `0.0.0.0/0`.
No IPv6 rule was added. Temporary controller SSH `49.207.198.235/32` was
removed after staging, activation and independent recovery inspection.
This deployment preserved all pre-existing firewall sources and the registry;
it did not rerun source discovery/enrollment. Earlier firewall lists below
are historical evidence, never future restore payloads.

**30 September DBC finalization:** the complete twelve-source September 19
TCP6807 rule below, TCP22 baseline and TCP443 rule were re-read unchanged.
Temporary controller SSH `49.207.195.155/32` was removed; no IPv6 exposure
or public 80/9108/9110 was added. These are dated observations, not a restore
payload for a later operation.

| Item | Recorded value |
|---|---|
| Account / Region / profile | `048364544825` / `ap-south-1` / `obu-pilot` |
| Instance / static IP resource | `obu-jtt808-pilot` / `obu-jtt808-pilot-ip` |
| Dashboard | `https://13.234.212.151/`, existing Caddy authentication |
| SSH host ED25519 fingerprint | `SHA256:QhEU3VH5/zeZwz7BmdZvE3VfRjdkddWpX4LlLUw7yy8` |
| Public TCP 22 baseline | `49.207.196.235/32` plus `lightsail-connect` |
| Public TCP 443 | `0.0.0.0/0` |
| Public TCP 6807 | `106.194.104.5/32`, `106.210.35.120/32`, `223.228.215.143/32`, `223.237.28.136/32`, `223.237.28.90/32`, `223.237.8.91/32`, `49.207.195.160/32` |

**19 September operational supersession (current at identity finalization):**
the complete TCP6807 rule was independently read as `106.194.104.5/32`,
`106.194.119.153/32`, `106.210.42.211/32`, `117.98.24.22/32`,
`223.228.208.17/32`, `223.228.219.8/32`, `223.237.11.35/32`,
`223.237.12.167/32`, `223.237.17.246/32`, `223.237.24.109/32`,
`223.237.25.52/32` and `223.237.8.155/32`. The application rollout preserved
all twelve sources and the registry; unknown-terminal test enrollment remained
revoked. TCP22/443 remain as in the table, with no IPv6 or public 80/9108/9110.
The temporary controller `49.207.195.157/32` SSH allowance was removed.
Earlier source lists below are historical evidence, never restore payloads.

**16 September operational supersession (current at that CAN finalization):**
after the separate source-IP rotation and again after this deployment, the
full TCP6807 rule was independently read as `106.194.104.5/32`,
`106.194.119.153/32`, `106.210.42.211/32`, `223.228.208.17/32`,
`223.228.219.8/32`, `223.237.12.167/32`, `223.237.17.246/32`,
`223.237.25.52/32` and `223.237.8.155/32`. TCP22/443 remain as above,
without IPv6 or public 80/9108/9110. The CAN rollout preserved the
post-rotation registry and did not restore removed or superseded source rules.
The following 14 September paragraph and the table's 6 September TCP6807
row are historical observations, not current restore payloads.

**14 September operational supersession:** the TCP6807 row above records
the 6 September application rollout, not the current source whitelist.
Following explicit approval, the complete rule was verified as
`106.194.104.5/32`, `106.210.42.211/32`, `223.228.208.17/32`,
`223.237.17.246/32`, `223.237.25.52/32`, `223.237.28.90/32`, and
`49.207.195.160/32`. TCP22/443, management-loopback restrictions and absence
of public 80/9108/9110 were preserved. Temporary SSH was restored and its
watchdog retired after the 19:36 IST CAN metadata inspection. Always capture
a fresh baseline; do not restore the superseded four source addresses.

The last rollout restored that exact firewall, closed the temporary controller
SSH rule, and retired its restoration watchdog. There were no IPv6 rules or
public 80/9108/9110. Dashboard 9110 and metrics/health 9108 remained loopback-only.
Profile availability and controller IP are environment-specific; re-read them,
the AWS identity and the complete firewall before any authorized change.

### Evidence and limitations

The following activity observations belong to the September 6 rollout.
For September 16's active window and newly accepted CAN/location arrivals,
use the [active CAN release](#active-can-release) above.

The deployed three-bus default resolved to
`2026-09-05T07:30:00.000Z` through `2026-09-05T07:49:59.999Z`
(5 September, 13:00:00 through 13:19:59.999 IST), with 120 logical location
reports in that receive window. The complete selected scan returned 69
nonzero receive buckets; windowed playback returned two nonzero GPS buckets.
The run was not clamped or partial. Explicit empty selection was also confirmed
without hiding the seven observed-bus inventory entries.
No traffic arrived during its 120-second
post-restart observation: **physical ingest continuity remains unverified**,
not failed or proven healthy. No cause for bus silence was inferred.
Regulatory portal continuity and physical TLS support were not independently
established by dashboard work.

Backups use SQLite's online backup API and encrypted, inspected protected-file
archives. They and their keys remain root-only on the same VM; this is not
off-host disaster recovery. Existing rows, schema, registry/authentication,
ingest configuration, Caddy and vendor assets were preserved.
No physical OBU or AIS 140/state/regulatory destination was changed.

Local and deployed-static browser coverage uses synthetic data only.
The [regression guide](dashboard-ui-test-migration.md) explains the real
Leaflet cases, controller stubs and historical CDP uncertainty. The optional
807-frame capture test requires the operator's sanitized dataset; absence is
a skip, not evidence of capture coverage.

The activity change was validated with
`python -m unittest discover -s tests -v`: **121 tests run, 120 passed, one
expected capture skip**, in 55.283 seconds. All four real Chromium harnesses ran.
New coverage includes the actual dashboard API over synthetic SQLite, real
default startup, distinct movement counts, both clock bases, color/alignment
checks, latest runs/no match, old history, selection, output coverage and frozen
polling. Existing temporal fixtures now explicitly select their original
24-hour preset; only the intended default assertion changed. All existing
methods, 27 broad/23 focused geometry cases and tolerances were retained.

The rollout exercised downloaded served assets against the broad real-Leaflet
harness, eight native slider checks and the new activity-controller harness:
zero browser errors and at most one concurrent dashboard request. These used
synthetic data, not live vehicle payloads. The deployed API's actual activity
resolution/empty-selection checks ran on the VM and exported only safe
counts/timestamps. VM readiness and authenticated
HTTPS were confirmed; the rollback timer was disarmed on finalization, the
complete original firewall was read back after closing temporary SSH, and
the SSH restoration watchdog exited after retirement.

### Resume safely

1. Use an isolated worktree, fetch/inspect `main`, and preserve unrelated
   changes. Do not assume another checkout or session has the same files.
2. Read the current operator/API guidance and run the focused tests for a
   bounded change; run `python -m unittest discover -s tests -v` for a full
   handoff. Browser absence must not be described as real-browser coverage.
3. An authorized live update needs fresh identity/firewall/release readback,
   committed source, a verified online backup, exact rollback, bounded
   activation and an independently guarded temporary SSH window. Keep the
   controller awake and restore/read back the original firewall afterward.
4. Do not use generic `deploy/aws/provision.ps1` against this live pilot: it can
   replace the complete firewall and interrupt the approved bus sources.
   Use the tracked code in `deploy/aws/dashboard/` and follow
   [the dashboard deployment guide](dashboard-deployment.md).
   Supply reviewed private local settings and fresh deployment evidence;
   a fresh clone includes reusable tools, not credentials or generated state.
   Root-only prior recipes under
   `/var/backups/obu-jtt808/controller-<source-prefix>/` remain historical
   evidence, not automatically safe source-pinned commands to rerun.
5. For renewed physical traffic, use sanitized on-VM accepted/raw aggregates
   and the [pilot runbook](pilot-runbook.md). Source-IP discovery is a separate
   approved operation governed by [the rotation runbook](bus-source-ip-rotation.md);
   global TCP6807 discovery requires an always-on cloud-side restoration
   watchdog, not the local SSH maintenance watchdog.

CAN support, vendor voltage meanings and route availability remain
evidence-limited; see the server reference and historical inventory below.
Never enable a physical OBU feature or alter a regulatory destination as part
of dashboard maintenance.

### Repository tooling maintenance after the activity release

The session-only deployment/inspection/packaging/main-readback recipes are now
maintained under `deploy/aws/dashboard/`. The
[new guide](dashboard-deployment.md) documents settings, source pins,
admission, watchdogs, backup, rollback and recovery. The original scratch
recipes and generated payloads have not been copied into Git. In particular,
credentials, SSH trust files, local target settings, baselines, archives,
prepared/served trees, browser profiles and deployment logs remain private
ignored state. Existing tracked browser fixtures remain the authoritative
test sources rather than copies harvested from a served directory.

Current guidance now consistently uses Last active >3bus, explicit none/empty
scopes, receive-time custom colors and GPS-time playback colors. Historical
records below retain their then-current defaults and observations.
`tools/check_doc_links.js` replaces the scratch documentation-link helper and
checks inline local Markdown links offline, with its own regression tests.

This is a **repository publication only**, not another AWS rollout. The last
activated runtime remains `ddbae457434274a276908cc3db85f7e69fc5ea74` as recorded
above. Local/mock coverage of the promoted tooling must not be described as
an AWS execution; the recorded AWS evidence applies to its session predecessors.

Local publication validation: `python -m unittest discover -s tests -v`
ran **158 tests: 157 passed and one expected optional-capture skip**, in
57.701 seconds, with installed Edge and all four real Chromium harnesses.
The 37 deployment/documentation-tool tests also passed together. An initial
integrated run exposed six new documentation-fixture setup errors:
`git init` exited 128 because the browser-discovery test's `patch.dict(os.environ)`
round trip removed an empty native Windows `GIT_CONFIG_VALUE_2`. The new test
now substitutes only the environment mapping without clearing/repopulating
native variables. No application behavior or assertion was relaxed.
Python compilation, existing PowerShell/Bash syntax checks and `git diff --check`
passed. The repository-owned checker found **86 inline local links across
10 Markdown files**, with no missing local targets/anchors. No external URL
or live AWS validation is implied by those results.

### Source update: active-only playback fitting (not deployed)

Playback now has a checked-by-default **Fit only active buses** checkbox beside
Fit selected range. It fits current replay positions of selected buses with
usable, reported movement in the trailing ten corrected-GPS minutes, clipped
to the period/trim. Seeking and checkbox actions fit immediately; animation
camera work is capped at five updates per second. No qualifying activity leaves
the exact viewport unchanged. Unchecked fitting and Live retain the whole-range
behavior. This is loaded-history evidence, not proof of complete fleet activity.
See [the operator guide](../README.md#active-only-playback-fitting).

Only the three HTML/CSS/JS runtime assets changed. Backend, vendor assets,
deployment code, configuration and protocol behavior remain unchanged.
This source update is **not an AWS activation**; the last deployed source
remains `ddbae457434274a276908cc3db85f7e69fc5ea74`.

Local result: `python -m unittest discover -s tests -v` ran **160 tests:
159 passed, one expected optional-capture skip**, in 61.750 seconds.
All five real Chromium harnesses ran, including the new desktop/mobile
native-checkbox and independent Leaflet-camera cases. Existing full-range
fixtures explicitly uncheck the new option; all original geometry assertions
and tolerances remain. The new browser oracle initially omitted Leaflet's
`invalidateSize({pan:false})` and disagreed on pixel-rounded center while bounds
matched; it now uses the existing oracle lifecycle without relaxing tolerances.

## Historical checkpoint archive

### Device-check bypass rollout, 9 December 2026

The operator requested a flag disabling device checks, publication to `main`,
production deployment and restart with the flag enabled. The approved scope
bypasses registry membership/enabled status, authentication comparison and the
authenticated-session prerequisite, while preserving protocol/storage/resource
controls and one terminal per connection. The operator acknowledged public
TCP6807 spoofing, injection and storage-growth risks, and approved the exact
controller SSH delta with a 1,440-second restoration watchdog plus a separate
960-second application rollback. No physical/regulatory destination changed.

Implementation was published in `e7ad45c997b94c5316977a3d44e36471cbfc1053`.
The first staging attempt at `2026-12-09T10:35:29Z` failed during preflight,
before backup, release switching or override creation. The firewall was restored
and watchdog retired with exit 0. A fresh diagnostic window confirmed the old
release, absent override, readiness, dashboard API and preflight; the original
failure cause was not established. Sanitized exception type/source-location
reporting was published in `cf4118df821c8d250f57b5b32d450bfb041f746e`
without exporting exception payloads.

The next attempt staged
`/var/backups/obu-jtt808/device-checks-cf4118df821c-20261209T104335Z`.
It restarted at `10:47:27 UTC`, PID `707192`, accepted three registrations and
six authentication messages, and resumed all six prior terminal/message-class
streams. Finalization failed at `10:50:34 UTC` with `TimeoutError` in
`remote_release.http_bytes`, called by the exhaustive dashboard `api_summary`.
The 15-second read limit, not a bypass admission assertion, stopped finalization.
Recovery read the absent durable marker, restored the exact old release and
removed the override. At `10:50:51 UTC`, PID `707709` was running the predecessor;
the override was absent. The complete firewall was restored and watchdog
retired with exit 0. This was an attempted rollout, not the active deployment.

The operator then explicitly approved 60-second dashboard reads for this
profile only, within the already bounded rollback window. No API/privacy/
replay assertion was removed, no old test was relaxed, and other profiles kept
their 15-second default. That adjustment was published in
`37bf0aa0d44e61c61c9df37a6ae078a80530dd1f`; all 11 net changed paths since
`8a4dacba25b3a96e6504fa06ad7877e4e60c01e4` were read back from `main`
byte-for-byte before the final attempt.

The final attempt used a fresh AWS identity, firewall baseline, controller
delta, release/hash inventory and online encrypted backup. The
`device-checks-37bf0aa0d44e-20261209T120640Z` work directory contains root-only
backup verification, protected-file inventory, before/after trees, traffic
fences and complete verification receipts. It finalized at `12:13:52 UTC`,
with the active release, manifest, three runtime hashes and observed traffic
recorded in [current state](#active-can-release). No previously retained row,
schema, registry record, inherited non-overlay byte or other protected file
changed. Durable finalization preceded timer disarming. All owned controller
watchdogs exited 0 after exact firewall restoration.

Local validation:

```powershell
python -m unittest discover -s tests -v
python -m unittest tests.test_device_checks_release tests.test_deployment_audit_phases tests.test_dashboard_deployment tests.test_dashboard_deployment_guards tests.test_can_deployment tests.test_can_fleet_deployment tests.test_can_signal_deployment tests.test_apc_deployment tests.test_source_ip_policy tests.test_source_identity_observation tests.test_source_identity_deployment tests.test_vidya_deployment -v
node tools\check_doc_links.js
git diff --check
```

The final full application run was 527 tests in 166.145 seconds, 526 passing
and one expected optional-capture skip. The subsequent final deployment-helper
run passed all 151 affected cases in 37.238 seconds. Earlier, an integrated
run hit `sqlite3.OperationalError: interrupted` in the unchanged two-second
54,000-arrival CAN inventory test; the isolated rerun and final full run passed.
No deadline/assertion was relaxed. Initial new bypass tests also had a wrong
subpackaging keyword and a legacy registration body under a 2019 header; only
those new fixtures were corrected. The existing PowerShell provisioner parsed,
Bash installer passed `bash -n`, and documentation links/whitespace passed.
The production-derived runtime and installed runtime probes used isolated
synthetic databases; they are not physical APC-count evidence.

### Source-IP-only resume entry before device bypass, 9 December 2026

**Source-IP-independent admission is deployed and finalized**, at
**9 December 2026, 09:03:58 UTC / 14:33:58 IST**. Only `service.py` changed
in production: the previously published
[`c9598989cee2898c1a58d84f0bc13b557089272e`](https://github.com/kwatra/obu-jtt808/commit/c9598989cee2898c1a58d84f0bc13b557089272e)
bytes were deployed using tooling frozen at
[`d4fa14bef0186bc7e6f48f57b4ad9ef6601f9a46`](https://github.com/kwatra/obu-jtt808/commit/d4fa14bef0186bc7e6f48f57b4ad9ef6601f9a46).
Enabled enrollment and per-connection authentication remain required.
**The newer Authority API, configuration and service wiring are not deployed.**
See the [successful source-policy rollout](#source-ip-policy-finalized-9-december-2026).

Authenticated binary APC acceptance, the DBC filename notice, original Vidya
mappings and all served assets remain inherited from the earlier
[finalized APC release](#apc-command-cap-removal-and-deployment-retry-9-december-2026).
The [source-policy rollback attempts](#source-ip-policy-attempt-and-confirmed-rollback-9-december-2026)
are historical, not the current runtime pin.

| Item | Verified current value |
|---|---|
| Runtime provenance | Composite: baseline `828a42bd27f62c0e7e5d27035078f969aa7ab081`, plus `service.py` from `c9598989cee2898c1a58d84f0bc13b557089272e` |
| Deployment/tooling source | `d4fa14bef0186bc7e6f48f57b4ad9ef6601f9a46`; not its complete application tree |
| Active release | `/opt/obu-jtt808/releases/live-d4fa14bef0186bc7e6f48f57b4ad9ef6601f9a46-20261209T085241Z` |
| Manifest SHA-256 | `43e0369107b733cc88822d004c16efa178827062415d9f8af819170d432b2344` |
| Previous release / rollback target | `/opt/obu-jtt808/releases/live-828a42bd27f62c0e7e5d27035078f969aa7ab081-20261209T054048Z` |
| Backup / rollback work | `/var/backups/obu-jtt808/live-dashboard-d4fa14bef018-20261209T085241Z` |
| Latest application restart | `2026-12-09T08:57:24Z`; PID `703784`, active and ready, zero automatic restarts at finalization |
| CAN / APC pages | <https://13.234.212.151/can> / <https://13.234.212.151/apc>, existing authenticated Caddy |
| Full inventory checked at finalization | 44 cards; six enabled identities; preflight had no active approved targets |
| Last accepted arrival in final database audit | `2026-12-09T09:03:05.773+00:00`; aggregate traffic resumed, but targeted physical continuity remains unverified |
| Published source readback | All 25 changed paths since the predecessor byte-verified from `main`; selected runtime also matched its historical `main` receipt |

| Changed runtime file | Verified SHA-256 |
|---|---|
| `apc.py` | `367e35b307c4c8330458e51622168068b698d67e899f971c707101e7f3a9acdb` |
| `dashboard.py` | `3fecc427189071fe65d29dcd809eb4f75d1f77f230c7cd7c37427b0f852912a9` |
| `protocol.py` | `2163ae47375c9cd02bc18a54aabb565a82548bd4850bcb701a2f5d1fd9a0904b` |
| `service.py` (only file changed in this rollout) | `56c7a059a32577c96aab6a19c1b12e30cdec235849ab30311ff0cfd8ccb5bc02` |
| `can.html` | `2231d6215a69fbc0b67a080aef2cb3760093b463e6da5103be6390dfefa9d6e0` |
| `apc.html` | `7acadf7367a659f99f7134e28b7faf9646213316ad598e81b34f1d18ade165e6` |
| `apc.js` | `92bb9cdc1f0a65c436c7ba5380cd5f0d63c0386ff6f448074f100578b83afb9b` |
| `apc.css` | `a74b979a0d07418e806fe0456fb6d17a6b62fbf54c91f16334c8ec4d53fa98cc` |

Decoding remains the reviewed static Vidya mappings: 27 scalar
measurements/limits plus nine indexed field slots across ten exact CAN IDs.
Legacy J1939 remains separately selectable. The original DBC is now archived
byte-for-byte under [`dbc`](../dbc/README.md); storing it does not make the
runtime load it dynamically. See the [mapping contract](vidya-can-dictionary.md).
The source-file notice is now served by the finalized `can.html`.

The active runtime accepts Chemito `0x0B19` through the existing authenticated,
transactional raw/decoded-message path; it creates no APC table, JSON import,
location or passenger aggregation. Binary arrivals do not populate the separate
JSON-import APC snapshot page. See
[acceptance semantics](apc-data.md#authenticated-binary-apc-acceptance).
Installed-code isolated socket/SQLite verification accepted four synthetic
reports, retained 16 arrivals, verified authentication, commit-before-ACK and
negative cases, and wrote nothing to the production database.

The operator approved preserving the already public TCP6807 rule and quiet-
fleet operation, then explicitly requested skipping repeated browser checks
and doubling verification time. Both controller and VM rollback windows were
960 seconds, retaining the 60-second controller reserve; the independent SSH
restoration watchdog was 1,440 seconds. Passing browser evidence from the prior
preparation was reused only after matching every served asset. Live served
hashes, full installed-code/profile audits, four 30-second observations and the
final complete audit passed. Finalization confirmed unchanged prior rows,
schema, 16 protected files, non-overlay runtime and predecessor release, then
durably marked finalization and disarmed the rollback timer. No authentication,
registry enrollment or physical/regulatory destination was changed.

The last full application command `python -m unittest discover -s tests -v`
for the source-policy implementation ran 487 tests in 133.318 seconds:
486 passed and one expected optional-capture skip. For the new rollout controls,
147 non-browser deployment regressions passed in 16.458 seconds; the exact
command is in the successful rollout record. Browser suites were not rerun
after the operator's skip instruction. Earlier failures and recovery evidence
remain in the archive; this success does not establish a performance fix.

At closure the exact [reviewed firewall](#aws-and-firewall-baseline) was
restored, temporary SSH closed, public 80/9108/9110 stayed closed and HTTPS
returned 401 with valid TLS. All owned watchdogs retired and exited 0.
The certificate expires December 12 at `17:25:42Z`; renewal was not changed
or verified. The source-IP-only controller now uses the remaining 960-second
rollback window minus a 60-second margin. Other profiles retain 480 seconds.
Activation took 128.250 seconds and finalization 123.453 seconds; all checks fit
the approved doubled window. The composite runtime provenance above, not the
complete application tree at the tooling commit, is authoritative when `main`
advances. Future changes require fresh target/pin inspection and backups.

### Source-IP policy finalized, 9 December 2026

The operator explicitly requested deployment with repeated browsers skipped and
verification time doubled, then selected **source-IP changes only; Authority API
undeployed**. Rollout controls were published in
`ab33afcbc73766965234c173f5ea9c939ab86db1`; a byte-exact Windows receipt-loading
correction followed in `d4fa14bef0186bc7e6f48f57b4ad9ef6601f9a46`. The first
local preparation correctly rejected normalized CRLF proof bytes before any
cloud mutation. The correction preserves the original receipt bytes and has a
mutation-rejection regression. Old incomplete preparations were retained.

All 25 changed paths from the deployed baseline to the final tooling pin were
read back byte-for-byte from `main`. The separately selected runtime source,
`c9598989cee2898c1a58d84f0bc13b557089272e`, also matched its historical
`main` receipt and was verified as an ancestor of the tooling commit. The
archive contained exactly `jtt808_server/service.py`, SHA-256
`56c7a059a32577c96aab6a19c1b12e30cdec235849ab30311ff0cfd8ccb5bc02`.
No Authority API module, new configuration, registry entry, service wiring or
Caddy change was included. Baseline backend path membership and hashes were
verified against the live release, and non-overlay runtime remained unchanged.

Fresh inspection confirmed account `048364544825`, Region `ap-south-1`,
instance `obu-jtt808-pilot`, IP `13.234.212.151`, the original APC source
`828a42bd27f62c0e7e5d27035078f969aa7ab081` and manifest
`4a64d6cab403c7149a975cf60decde2c22470106613d3259af2f1cd7a2212f65`.
Encrypted database and 16 protected-file backups at
`/var/backups/obu-jtt808/live-dashboard-d4fa14bef018-20261209T085241Z`
passed decryption byte comparison, registry inspection and SQLite integrity
`ok`. Staging completed at `08:54:49Z` and closed its temporary SSH window.

Under a separate fresh guarded window, the candidate restarted at `08:57:24Z`,
PID `703784`, and finalized at `09:03:58Z` / `14:33:58 IST`. Active release:
`/opt/obu-jtt808/releases/live-d4fa14bef0186bc7e6f48f57b4ad9ef6601f9a46-20261209T085241Z`.
Manifest SHA-256:
`43e0369107b733cc88822d004c16efa178827062415d9f8af819170d432b2344`.
The original APC release remains the retained rollback target. Final readiness
was `ready`, database `open`, plain listener present, zero automatic application
restarts, and the original Caddy PID `44399` unchanged.

Both controller and VM automatic rollback were 960 seconds, with a 60-second
controller reserve and an independent 1,440-second SSH restoration watchdog.
All browser evidence from preparation
`0ea8dbf1da4605d176fc98cf4878642282bf48a5` was hash-verified and explicitly
recorded as reused. No browser process was run for this retry; live served
assets were still downloaded and hash-checked. All four 30-second observations
passed. Activation command took 128.250 seconds; finalization took 123.453
seconds, including a 122.392-second complete audit.

Installed-code isolated socket/SQLite checks verified both header editions,
roaming acceptance despite nonmatching CIDRs, enabled enrollment, authentication,
negative cases, and commit-before-ACK. The source-policy check retained 24
synthetic arrivals; inherited APC acceptance retained 16 and accepted four.
Neither wrote to the production database. Full real-database audits confirmed
old rows, schema, protected configuration, predecessor and non-overlay runtime
unchanged. At the final database snapshot, raw/messages were 96,298, locations
35,834, accepted 54,079 and migrations one. Since backup there were 1,433 new
raw arrivals and 1,171 accepted; the latest accepted timestamp was
`09:03:05.773Z`. These aggregate observations do not certify every physical
device or fresh physical APC delivery; the preflight active-target set was empty.

Finalization durably wrote its marker and confirmed the independent VM rollback
timer inactive. Both temporary SSH windows restored the exact baseline
firewall, public 22/80/9108/9110 remained closed, HTTPS returned authenticated
401 with verified TLS, and both watchdogs retired and exited 0. No firewall
broadening, enrollment, physical OBU or regulatory-destination change occurred.
Certificate expiry remains December 12, `17:25:42Z`; renewal was not verified.

The final non-browser regression command passed **147 tests in 16.458 seconds**:

```powershell
python -m unittest tests.test_source_ip_policy tests.test_apc_deadline tests.test_apc_deployment tests.test_dashboard_deployment_guards tests.test_vidya_staged_resume tests.test_vidya_deployment tests.test_source_identity_deployment tests.test_main_readback tests.test_deployment_security tests.test_dashboard_deployment tests.test_can_deployment tests.test_can_signal_deployment tests.test_can_fleet_deployment -v
```

PowerShell provisioner parsing, Bash installer syntax, documentation links and
whitespace checks passed. These local checks are distinct from the AWS
finalization evidence above.

### Source-IP policy attempt and confirmed rollback, 9 December 2026

**Superseded by the successful rollout above.** The following records preserve
the earlier failures; their "not deployed" status applied at the time.

The second candidate,
`0ea8dbf1da4605d176fc98cf4878642282bf48a5`, was prepared after publishing
the first rollback record. No executable code changed between attempts.
Fresh encrypted backups were verified at
`/var/backups/obu-jtt808/live-dashboard-0ea8dbf1da46-20261209T080351Z`;
the candidate manifest was
`f2067992c0a4da14e26dab224698ce65d7afda8692e7dee08622b7ea9cc8fc6d`.
The original release/source/manifest and 16 protected files were rechecked
before staging. Backup integrity was `ok`, with byte-matching decryption.

The second activation restarted the candidate at `08:08:34Z` and completed
its first full audit in 119.109 seconds. Served Locations and all profile
browser checks passed; four 30-second observations completed at `08:13:22Z`.
During those observations the approved-fleet accepted count rose from 50,608
to 50,817 and location rows from 34,355 to 34,546. These are aggregate server
observations, not a per-device or physical-APC continuity certification; the
captured active-target set was empty.

Finalization exhausted its remaining 113.219-second command budget. Its last
reported phase was `profile_api` at 76.753 seconds; completion was not observed.
The unchanged controller deadline is the remaining 480-second rollback window
minus 60 seconds. No checks, observations or deadlines were relaxed. Recovery
at `08:16:06Z` confirmed the original APC release active and ready, PID
`702977`, started `08:16:04Z`, zero automatic restarts. The exact firewall
was restored, temporary SSH closed, HTTPS returned authenticated 401 with
verified TLS, and the watchdog retired and exited 0.
**The source-IP policy change is not deployed.** Investigate audit/served-check
latency before another authorized retry; do not extend deadlines or blindly
reuse the old backup. The application behavior remains that of the original
APC release until a future rollout finalizes.

#### First attempt

The operator authorized disabling source-CIDR ingest admission, publication to
`main`, production deployment, a service-only maintenance profile and quiet-fleet
operation. Enabled enrollment, connection authentication and all-zero
source-scoped identities remain enforced. The only runtime payload is
`jtt808_server/service.py`, SHA-256
`56c7a059a32577c96aab6a19c1b12e30cdec235849ab30311ff0cfd8ccb5bc02`.
The implementation and directly related tests/documentation are in
`c9598989cee2898c1a58d84f0bc13b557089272e`.

Local `python -m unittest discover -s tests -v` ran 487 tests in 133.318 seconds:
486 passed and one expected optional-capture skip. A prior browser run had a
Windows cleanup `EPERM`; the focused rerun and complete final run passed.
Documentation links, whitespace, PowerShell provisioner parsing and Bash
installer syntax also passed.

After two safe pre-staging refusals when concurrent documentation publication
advanced `main`, all 15 changed paths since the deployed predecessor were
read back byte-for-byte from `main` at
`4099a4b1813e242c9684ec626f3fcf2c8e60c10f`. Runtime and tests were unchanged
from the tested implementation. Staging created and verified encrypted database
and protected-configuration backups at
`/var/backups/obu-jtt808/live-dashboard-4099a4b1813e-20261209T074055Z`.
Backup SQLite integrity was `ok`, decryption matched, and 16 protected files
were inspected. The candidate manifest SHA-256 was
`e949648dcdb5ca9e2898425d92dda6828c095db54976bcb07305d8030f870825`.

Activation completed its first installed-runtime, API, database-row/schema,
protected-file and profile audit at `07:48:59Z`. A subsequent local browser
process returned nonzero; its original stderr was suppressed by the controller,
so the exact browser failure is unverified. The controller rolled back before
finalization. At `07:50:04Z`, recovery confirmed the original
`live-828a42bd27f62c0e7e5d27035078f969aa7ab081-20261209T054048Z`
release active, PID `700869`, started `07:50:02Z`, zero automatic restarts.
All ten profile browser checks then passed locally against the retained served
assets in 22.975 seconds; this does not establish a fix for the earlier failure.

The exact baseline firewall was restored, temporary SSH closed, HTTPS returned
401 with verified TLS, and the watchdog retired and exited 0. No approved
terminal was active at preflight; targeted physical continuity was not established.
The next preflight observed accepted arrivals through `07:49:51.059Z`, during
the first candidate window, so the quiet preflight was not an absence of all
subsequent traffic.
A fresh-backup staging attempt then stopped at the existing immutable upload
directory, before backup or application changes, and restored its firewall and
retired its watchdog. Preserve both attempts' evidence; use a new documented
source pin and fresh backups for a subsequent rollout, without relaxing gates.

### APC command-cap removal and deployment retry, 9 December 2026

The operator explicitly requested removing the 90-second command cap and
completing deployment. The acceptance controller now uses the remaining
independent 480-second rollback window minus a 60-second margin for activation/
finalization, with the same bound on served checks and read-only retries.
Complete audits, four observation intervals, SSH guards and other release
profiles remain unchanged. The full suite ran 480 tests in 145.380 seconds:
479 passed and one expected skip. The 38 focused lifecycle regressions passed.

The first freeze, `82058f0bb08955be86129ae1b051265374575878`, was published
and all 43 changed paths since the deployed source byte-verified from `main`.
Preparation stopped on its combined synthetic browser subprocess, before any
cloud mutation. The same ten frozen browser tests then passed in a diagnostic
run (23.180 seconds); the initial failure's specific assertion was not retained,
so its cause remains unverified. The incomplete preparation directory is
preserved without modification. A new source freeze is required, not a forged
or overwritten preparation receipt.

The fresh source freeze `828a42bd27f62c0e7e5d27035078f969aa7ab081` was
published and all 43 changed paths since the predecessor byte-verified from
`main`, including the reference PDF through verified Git-blob readback. Frozen
preparation passed; its browser phase took 35.781 seconds. The incomplete first
preparation was not overwritten.

AWS identity, instance, static address and the complete reviewed firewall were
freshly read back before both staging and activation. Staging under window
`6cb957c8c6fe41cb810166bb461f71c5` completed in 125.656 seconds. The pinned
SQLite snapshot and protected-file backups were encrypted and decrypt-byte
matched, with SQLite integrity, original-row retention, archive inspection and
root-only permissions verified. The exact work directory was
`/var/backups/obu-jtt808/live-dashboard-828a42bd27f6-20261209T054048Z`.
Staging closed SSH and retired watchdog `9b786dc1934b4d47a89839b84adc89dc`
before the fresh activation window.

Activation used window `a61ea71816a14d48bccf229401dc7c25` and watchdog
`4dfa56528df54f31b25af7ffb9115318`. It took 120.922 seconds, including the
complete first audit. Audit phase-entry times were 0.004 seconds for runtime
integrity, 0.032 for dashboard API, 34.581 for database preservation, 67.142 for
profile API and 103.345 for completion. These are entry timestamps, not each
phase's duration. Served checks and all four 30-second observations passed.
Finalization took 111.078 seconds; its full audit took 110.138 seconds. It
finished at `2026-12-09T05:51:57Z` and disarmed the independent rollback timer.

The installed-code APC socket check accepted four synthetic reports and retained
16 arrivals, verified authentication, commit-before-ACK and negative cases, and
did not write to the production database. Full preservation checks confirmed
the prior database rows, schema, protected files, non-overlay runtime and
predecessor release unchanged. The final API audit checked all 41 fleet cards.
No approved devices were active; no physical APC delivery or fresh physical
continuity is claimed.

A separate guarded inspection under window `cade4918153344359b6562b9a7f18293`
independently confirmed the new active source, manifest, ready service and seven
finalized lineage specifications at `2026-12-09T05:54:49Z`, after the original
eight-minute rollback horizon. Application PID `685826` was unchanged, active
and had zero automatic restarts. Its watchdog was
`65574f62c94f4b7d87716f541d2d7e68`. All three new windows restored the exact
firewall, closed temporary SSH and retired their watchdogs; all exited 0.
Public 80/9108/9110 remained closed; HTTPS returned 401 with verified TLS.
Certificate expiry remains December 12 at `17:25:42Z`; renewal is unverified.

### APC acceptance rollout and confirmed rollback, 9 December 2026

The operator requested authenticated binary APC acceptance, corrected checks
and a production deployment. They explicitly approved the existing public
TCP6807 rule, quiet-fleet rollout, related existing-test/documentation edits,
publication and bounded deployment. They later approved stopping the exact
orphaned staging helper and correcting online backup snapshot handling.
No authorization was given to weaken deadlines/audits, enroll devices, change
regulatory destinations or create paid resources.

At `2026-12-09T04:31:30Z`, fresh guarded inspection confirmed the original
Vidya release/source `df3b8d281f161f56da217cb37fc68705fea45685`,
manifest `7c983096ca857b68d6f4fb0168c235d09b936e5bc84cb4f0bc162036cb4f7d74`,
six enabled registry identities and no recently active approved identity.
Counts were 83,432 raw/message rows, 33,426 locations, 51,407 accepted
arrivals and one migration; the latest accepted arrival was
`2026-12-08T22:34:43.733+00:00`. Read-only inspection was corrected to
report recent rejected traffic without treating it as deployment permission.

Acceptance source `a6114bd84c9926253615ca17fd90ee24a8199430` was published
and all 38 changed paths since the deployed source byte-verified from `main`.
The change admits `0x0B19` through existing authentication/transactional
persistence and adds explicit eight-file deployment admission, approved
quiet-fleet operation and a mandatory installed-code synthetic socket check
using a disposable database. It does not import JSON snapshots, aggregate
passenger counts or create locations. Frozen preparation passed; the browser
phase took 37.453 seconds, below the unchanged 60-second limit.

The initial staging-only window
`08387f9736f744e4be410633c7afc019` / watchdog
`6027aa3846a04ec1bac179714b202c76` exceeded the 300-second stage limit.
Work `/var/backups/obu-jtt808/live-dashboard-a6114bd84c99-20261209T044354Z`
had no verified backup or candidate state. The surviving helper PID `683974`
repeatedly copied a 355,188,736-byte database as concurrent arrivals restarted
incremental backup. `/proc/683974/io` showed 47,393,263,616 bytes written
before cleanup. A bounded synthetic reproduction restarted 25 copy steps
without a pinned snapshot; the same concurrent-write case completed in three
steps with a read-only snapshot. With explicit approval the exact PID,
command, commit and work were revalidated, the helper stopped, and only its
temporary `application.sqlite3` and journal removed. Production PID `680671`
and protected files remained unchanged. The corrected copy releases its
snapshot on failure as well as success.

An independent reference-PDF commit was preserved during publication.
Windows `gh` failed its binary raw response with `transform: short source
buffer`; the tracked readback helper was corrected to report this explicitly,
verify `main` metadata and Git blob identity, decode base64 and require exact
committed bytes. A wrong-byte regression fails closed.

Candidate `90d64ed7d49b07448a50dddf967da66a188edfeb` was then published;
all 41 changed paths since the deployed source were byte-verified from `main`,
including the binary reference and all new tests. Frozen identity,
protocol/decoder/acceptance and inherited-map/CAN/Vidya/APC preparation passed;
the browser phase took 36.219 seconds. No executable source changed afterward.

Corrected staging used window `e1e2fc7a343c446d87e88001babb3e5b` /
watchdog `c5e9e0ffe4a7406c8adc627059c44c97` and completed in 186.407
seconds. Backup work:
`/var/backups/obu-jtt808/live-dashboard-90d64ed7d49b-20261209T050622Z`.
SQLite integrity, decrypted byte equality, encrypted protected-file archive,
registry archive, old-row retention, backend compatibility and candidate
checks passed. The verified snapshot at `05:09:14Z` had 84,429 raw/message
rows, 33,426 locations, 51,407 accepted arrivals and one migration.
The eight-file candidate release was
`/opt/obu-jtt808/releases/live-90d64ed7d49b07448a50dddf967da66a188edfeb-20261209T050622Z`,
manifest `2723101f3568e3ab2c0697e6a375e288dcc3e87b7c7162b773fa5e84df720042`.
Staging restored the exact firewall and retired its watchdog before activation.

Fresh activation window `577a76a3c8374b85a6a90ad1f400bf25` /
watchdog `6e8bd2f9fa2f449ea78e6846e0a32db7` verified the same staged
source, backup freshness, unchanged original service and inherited vendor
bytes. Activation then exceeded its unchanged 90-second command limit.
Phase-entry markers were runtime integrity at 0.004 seconds, dashboard API
at 0.033 seconds and database preservation at 34.619 seconds. These are
entry timestamps: the API phase took about 34.6 seconds; database preservation
was still running at timeout. There was no `profile_api` entry, no deployed
APC acceptance result, no served-browser result and no finalization.

The controller ran rollback and confirmed the original release at
`05:13:11Z`, active with PID `684879`, started `05:13:09Z`, with zero
automatic restarts. A fresh independent guarded readback confirmed the
original source/manifest, readiness and protected-file equality. At
`05:18:10Z`, the tracked `recovery-status` again reported `rolled_back`
with that same healthy process. No remaining candidate controller process
was observed. Rollback restores the release symlink, not an old database;
new arrivals remain retained.

A subsequent read-only, root-private benchmark decrypted the verified backup
in 4.357 seconds. The existing `EXCEPT` comparison verified raw/messages in
7.275/7.470 seconds but did not complete all tables within a diagnostic-only
25-second bound. A proposed primary-key/full-column, null-safe comparison
verified all four tables in 24.646 seconds. It was **not adopted**: this does
not demonstrate a complete activation audit within 90 seconds. No table,
column, inventory source or required audit was dropped. AWS five-minute
metrics showed CPU burst capacity approximately 100%; depleted CPU credits
are not supported as the cause. The precise complete-audit optimization
remains unresolved.

Local validation:

- `python -m unittest discover -s tests -v`: initially 473 tests in 159.749
  seconds (471 passed, one optional-capture skip, one CAN-scale deadline
  error); after snapshot correction, 475 in 157.879 seconds (473 passed,
  the same skip/error). Error:
  `test_28_buses_and_54000_arrivals_fit_unchanged_two_second_can_deadline`,
  SQLite `interrupted` in `dashboard.py` `_activity_counts`. All APC tests
  passed. Its unchanged two-test focused module passed in 2.759 seconds,
  which does not make either full run green.
- `python -m unittest tests.test_chemito_apc_acceptance tests.test_apc_deployment tests.test_dashboard_deployment -q`:
  52 passed before the snapshot correction.
- `python -m unittest tests.test_backup_snapshot tests.test_apc_deployment tests.test_dashboard_deployment -q`:
  50 passed.
- `python -m unittest tests.test_main_readback tests.test_backup_snapshot -v`:
  four passed, including concurrent WAL writes, failure cleanup and binary
  mismatch rejection. These were added after the 475-test full run.
- Python compilation, PowerShell provisioner parsing, Bash installer syntax,
  documentation link and whitespace checks passed. These are local results,
  separate from the unsuccessful production activation.

Every window restored the fresh exact firewall, closed temporary SSH and
retired its independent watchdog; all owned watchdog processes exited 0.
Public 80/9108/9110 remained closed; HTTPS returned 401 with verified TLS
and certificate expiry December 12 at `17:25:42Z`. Renewal was not checked
or changed. APC acceptance remains published but **not deployed**. No OBU,
enrollment, regulatory destination, production synthetic-data import or
schema change was performed. Do not retry using this now-stale backup or
unfinalized candidate, and do not weaken safety gates to force deployment.

<details>
<summary>Earlier deployment records and investigation history (not current guidance)</summary>

Statements such as "current", "latest" and "now" below apply only to the date
and source recorded in that entry. For the current release and behavior use
[Current state](#current-state) above. Original observations, hashes, failed
attempts and limitations are retained rather than rewritten as later evidence.

## APC overlay attempt and confirmed recovery, 8 December 2026

The operator authorized publishing the latest changes, deploying to the existing
AWS pilot and restarting the server. Initial inspection independently confirmed
the original `df3b8d` release/manifest, 32 observed cards, no active approved
terminals and last accepted arrival `2026-09-30T23:07:59.918+00:00`.
The original six-file local-import APC profile was published in `dddb145`.
Its frozen browser gates passed in 35.344 seconds, but concurrent `main`
publication of the Chemito body decoder made its source pin stale. Admission
stopped before opening SSH. That unused watchdog retired and exited 0.

After explicit scope review, source
`c940f26a3296a18ca249ec0afb43ff9a43d85dab` added a separate
`apc-snapshots-decoder-v1` admission: exactly `apc.py`, `dashboard.py`,
`protocol.py`, `can.html`, and `apc.html`/`apc.js`/`apc.css`.
The original profile remains six-file-only. All 34 deployed-source-to-candidate
changed paths were read back byte-for-byte from GitHub `main`. Frozen
preparation pinned the independent sample/expected JSON and decoder/service
regressions; inherited Locations, CAN, identity, Vidya and APC browser gates
passed in 40.578 seconds. The integrated
`python -m unittest discover -s tests -v` ran 461 tests in 146.014 seconds:
460 passed and one optional-capture skip. The earlier decoder-contract failure
was resolved by the separately published decoder; the intermittent CAN-scale
deadline test passed on this run, not proof that its performance cause is fixed.

Staging window `01543689c5d44c1e84935a9c89c44051`, watchdog
`b33e5898ac314d518b82dc18763b5ecb`, closed before a separate activation window.
Stage took 174.578 seconds. The encrypted online backup passed SQLite integrity,
decrypt/byte equality, protected/registry archive inspection and root-only
checks at `11:10:00Z`; its database had 66,499 raw frames/messages, 33,124
locations, 51,090 accepted frames and one migration. The work directory is
`/var/backups/obu-jtt808/live-dashboard-c940f26a3296-20261208T110717Z`.
The staged release has suffix `20261208T110717Z` and manifest
`b4f2b37aa3ca516c8a561716aa89c5fbdac0a5bd931b20fecdc489055219d509`.
It is **not** an active release pin.

Activation window `ad7256277ae64913a637fb34c1def10d`, watchdog
`3f72127bf979423f81421dccdb7d1479`, revalidated the same staged source in
1.328 seconds. After restart the VM verifier entered `runtime_integrity`,
requested APC HTML at `/assets/apc.html`, and failed with `HTTPError`.
The [failed verifier](https://github.com/kwatra/obu-jtt808/blob/c940f26a3296a18ca249ec0afb43ff9a43d85dab/deploy/aws/dashboard/remote_release.py#L883-L890)
did not include the [application's `/apc` HTML route](https://github.com/kwatra/obu-jtt808/blob/c940f26a3296a18ca249ec0afb43ff9a43d85dab/jtt808_server/dashboard.py#L1447-L1460);
a synthetic reproduction using
the actual VM `verify` path subsequently confirmed HTTP 404 for the wrong URL.
This was a deployment-tool routing defect, not the earlier 90-second profile
timeout. VM rollback emitted completion at `11:12:34Z`; the controller's
additional recovery confirmation failed, so it was not treated as sufficient
independent recovery evidence.

The operator then approved inspection-only recovery window
`dd8bf0a19f2e423097743c80d4039906`, watchdog
`b4c1504daa79493391a16ee0fb6460b4`. At `11:16:00Z`, `recovery-status`
confirmed the exact original release, previous-runtime and protected-tree
equality, readiness, and active app PID `680671`, start `11:12:33Z`, zero
automatic restarts. All three windows restored the entire reviewed firewall;
the temporary controller TCP22 `/32` was absent, public 22/80/9108/9110 closed,
and HTTPS returned 401 with verified TLS 1.3. All watchdogs retired and exited 0.
No imported APC data, enrollment, schema migration or regulatory change ran.
The failed candidate never reached full audits, served browsers or finalization.

The corrected helper uses `/apc` while retaining exact served-byte hashes.
Its new regression runs the actual VM verifier against the synthetic HTTP
server, rather than only testing controller URL selection. The focused
deployment suite ran 114 tests in 21.254 seconds, all passing. Existing tests
and all audit/query/activation/rollback/SSH deadlines remain unchanged.
The operator authorized fixing/publishing/preparing this correction, **not an
automatic deployment retry**. A new source, backup, guarded windows and explicit
activation decision are required. No claim is made that the earlier full-audit
performance issue or physical-bus continuity is resolved.

The corrected helper was published as
`7b41f1fd75d59196244f94c648df3663deedd7e1`; all 34 changed paths were again
read back byte-for-byte from `main`. Its first local frozen preparation
returned `RuntimeError` before writing a preparation receipt. The failing
subcommand/diagnostic was not retained by that invocation; its cause is unknown.
The incomplete immutable artifact directory was preserved, not overwritten.
Separate phase diagnosis using its frozen assets then passed 12 identity tests,
27 protocol/decoder/service tests, inherited Locations browsers and every
CAN/identity/Vidya/APC browser. These diagnostic reruns are not substituted for
a successful complete preparation receipt. A subsequent candidate must use
a new source/artifact directory and pass the entire preparation command.

## DBC source notice attempts, 30 September 2026

The operator authorized deploying the notice naming `Vidya_Bus_DBC.dbc`
and `WangHu V1.0`. The intended runtime difference was exactly `can.html`;
the decoder, API, JavaScript, storage, map assets and configuration were
unchanged. Neither attempt finalized, so the original `df3b8d` release
remains active.

The first candidate, `0e8e96011612b29d7596a75aa25850d607c45990`, staged
under window `6c6d9f64f1734ea7a8678a974641a18a`. Backup/staging took
148.203 seconds. Together with setup it left less than the required
540 seconds on the 720-second SSH guard. The controller stopped **before
activation**; its immutable candidate and backup remain at
`/var/backups/obu-jtt808/live-dashboard-0e8e96011612-20260930T160926Z`.
Watchdog `c05a31a2f28f48bdb7282c5d482dfe25` retired and exited 0 after
exact firewall restoration. Its staged manifest
`9a5b84aeb03a2155a7f8aa51b3bea28b202932dc293cdf01b35340d1035c8fe6`
is not an active runtime pin.

Tracked tools then added explicit staging-only and same-source staged
activation under separate, fully closed guarded windows. The shared
candidate checks retain the 900-second backup freshness limit and exact
previous/candidate/protected-tree equality; resume also checks the source
spec, application PID and retired rotation units. No API/audit/rollback/SSH
deadline was increased.

Candidate `cbafe90f7b07d99f80bc433a2c28c035b76fbde4` staged successfully
under window `e362e339d98d4d7a99b81074acb98029`, with backup verification
at `16:24:57Z`, 60,542 raw frames/messages, 32,179 locations and 47,334
accepted frames. The work directory is
`/var/backups/obu-jtt808/live-dashboard-cbafe90f7b07-20260930T162310Z`.
Its manifest is
`b59f2f932bb25045737d55bef60a44d9452bb46a613122e19f5ac8838e755dde`.
Staging guard `49ef1d6326da40249be1113d53aac364` retired and exited 0;
the app had not been activated in that window.

Fresh activation window `ec372bcf4faf4941881c569cfd5b2138` revalidated
that staged work in 1.219 seconds, then attempted activation. The full audit
exceeded the **unchanged 90-second activation-command deadline**.
Emitted phases placed completion of the general dashboard API work at
27.295 seconds and the start of profile-specific API work at 57.785 seconds,
after database preservation. The profile work had not returned by timeout.
This evidence identifies the unfinished phase, not a proven individual slow
query or permission to omit a source group.

Controller rollback and the installed recovery helper confirmed `rolled_back`
at `2026-09-30T16:29:15Z`, with the exact original `df3b8d` release,
preserved previous/protected bytes, readiness and app PID `290107`,
start `16:29:13Z`, zero automatic restarts. The notice candidate must not
be described as deployed; served-browser and finalization gates were not
reached. Activation watchdog `b7eb5517fca244da806dcf64216eab46` retired
and exited 0 after independently verified four-source firewall restoration.
Public 22/80/9108/9110 were closed to the controller; 443 required
authentication with valid TLS.

Local `python -m unittest discover -s tests -v` ran **424 tests in
155.465 seconds: 423 passed, one expected capture-data skip**. Frozen
preparation took 36.844 seconds with inherited-map/eight CAN browser suites
and the notice's served-page assertion. These are local synthetic checks,
not successful deployed-candidate validation. An earlier 418-test run
encountered the concurrently armed inspection watchdog in the existing
firewall test; the unchanged test passed when rerun without an active guard.
All 16 deployed-source-to-candidate paths were byte-read from GitHub `main`,
including the non-UTF-8 DBC through its exact Git blob.

## Initial Vidya finalization, 30 September 2026

**Vidya DBC dashboard finalized on 30 September 2026 at 18:13:57 IST /
12:43:57 UTC.** The exact four-file `vidya-dbc-v1` overlay is live over the
source-scoped identity release. The
[September 19 identity record](#source-scoped-identity-release-19-september-2026)
is preserved verbatim below, alongside the
[first DBC attempt and recovery](#vidya-dbc-rollout-and-recovery-30-september-2026).

| Item | Verified current value |
|---|---|
| Runtime source | [`df3b8d281f161f56da217cb37fc68705fea45685`](https://github.com/kwatra/obu-jtt808/commit/df3b8d281f161f56da217cb37fc68705fea45685) |
| Active release | `/opt/obu-jtt808/releases/live-df3b8d281f161f56da217cb37fc68705fea45685-20260930T123726Z` |
| Manifest SHA-256 | `7c983096ca857b68d6f4fb0168c235d09b936e5bc84cb4f0bc162036cb4f7d74` |
| Previous release / rollback target | `/opt/obu-jtt808/releases/live-544361f27b83f65bb873729f8ca6266a7a921c54-20260919T123240Z` |
| Backup / rollback work | `/var/backups/obu-jtt808/live-dashboard-df3b8d281f16-20260930T123726Z` |
| Application restart | `2026-09-30T12:38:34Z`; PID `278826`, zero automatic restarts observed |
| CAN page | <https://13.234.212.151/can>, existing authenticated Caddy |
| Historical observed inventory | 28 cards: six ordinary IDs and 22 zero-ID/source groups |
| Last accepted vehicle arrival | `2026-09-19T18:25:43.481Z` / 19 September, 23:55:43 IST |

| Changed runtime file | Verified SHA-256 |
|---|---|
| `can_signals.py` | `75c3b584d132df76d28ac1acc072b0a058679133aaf28a590cb036749eb6f28e` |
| `dashboard.py` | `a3f21a9cff5d47e8b1a9c388e355dd6cfb12f68ea418dc94a38cb8759e4e016e` |
| `can.html` | `d868815170f74f5fe931c7f8c78b20fcc342cc867da9e4b1f6dca550108016ab` |
| `can.js` | `8c092c5cf7106d680b81c730a2469fe0bee3ea65ca0fdc0e0509b8103d12ba10` |

The supplied `Vidya_Bus_DBC.dbc` now drives the page's default dictionary:
27 scalar measurements/limits and nine indexed field slots across ten exact
CAN IDs. Coverage includes SOC/SOH, battery voltage/current/temperatures,
motor speed/torque/controller readings, pedals/speed, mileage and indexed
cells/sensors. ID `18FEF217` is odometer/trip, not the earlier generic fuel
interpretation. Legacy J1939 remains an explicit diagnostic selection; API
clients omitting `decoder` retain legacy behavior. See the
[dictionary contract and source evidence](vidya-can-dictionary.md) and
[`can_signals.py:139-229`](https://github.com/kwatra/obu-jtt808/blob/df3b8d281f161f56da217cb37fc68705fea45685/jtt808_server/can_signals.py#L139-L229).
Reload `/can` and use **Search all recorded data** to inspect older uploads.
Not all 402 DBC fields are dashboard measurements, and matching bytes does
not establish physical-bus applicability or calibration.

**No renewed vehicle traffic was observed.** Preflight had no active approved
terminals, and raw/accepted counts did not grow during the rollout. The latest
accepted arrival above predates this work by eleven days. The dashboard
decodes retained data; it does not recover missing uploads or prove physical
ingest continuity. No source-IP rotation, enrollment, physical OBU or
regulatory-destination change was performed.

Final on-VM audits decoded 10,300 numeric readings from 100 retained uploads
for each of four known terminals; all four pages had more history. Independently
re-reading retained body bytes matched **1,160 motor-speed, SOC and odometer
points**. These are bounded historical samples, not a full capture scan.
`vehicle_mapping_verified=false` remains explicit. All 22 zero-ID/source
groups retained correct independent filtering: three authenticated/location
groups, nineteen rejection-only groups, 643 accepted location arrivals,
641 logical reports, and no retained CAN. Known-ID continuity and provisional
zero-ID identity semantics remain unchanged.

Full activation/finalization checks preserved all old rows, schema, registry,
protected files, previous release and non-overlay runtime. Final counts were
53,213 raw frames/messages, 27,078 locations and 40,028 accepted frames.
Storage/ingest/ACK/configuration, inherited location/vendor assets and Caddy
PID `44399` were unchanged. The final full audit took 61.391 seconds;
the 480-second VM rollback was disarmed only after durable finalization.
The encrypted verified backup remains root-only on the same VM, not off-host.

Window `c5404b18a7084f89a57460211f1a95d3` completed with exit 0.
The exact [twelve-source firewall](#aws-and-firewall-baseline) was independently
restored; temporary controller SSH was closed, public 80/9108/9110 stayed
closed, and HTTPS returned 401 with valid TLS. The independent 720-second
watchdog `81e72d9980f2494aa8539ba67d06c411` retired and exited 0.
Future rotation/deployment settings need freshly reviewed pins for this
release; old `544361f` settings are no longer a valid expected-live baseline.

`python -m unittest discover -s tests -v` ran **413 tests in 155.572 seconds:
412 passed, one expected capture-data skip**. The scaled CAN inventory tests
retain the two-second query deadline. Frozen preparation took 36.312 seconds;
inherited-map and all eight CAN integration browser suites passed against
frozen and downloaded served assets using synthetic fixtures. Real retained
comparisons ran on the VM without exporting raw payloads. All 24 paths in the
deployed-predecessor-to-source range were read back byte-for-byte from GitHub
`main`; the documentation-only handoff publication does not change this
runtime source.

## Vidya DBC rollout and recovery, 30 September 2026

The first candidate `0e8585bc2b3c0bc4a9d85d9d6b523be8cb99dceb`
activated under window `311b1a0364ad4e32ad149ec4c26db18a`, but failed
the first retained-source CAN fleet inventory audit before served-browser
verification. Its work directory is
`/var/backups/obu-jtt808/live-dashboard-0e8585bc2b3c-20260930T122011Z`;
candidate manifest was
`da2717b662c9aa8d2196c0e5e0c05d095e295aedb68632d86a79240cef1b4e6b`.
Automatic rollback reported restoration at `12:22:22Z`. The controller's
secondary recovery did not confirm the result, so this was not treated as
successful deployment or unquestioned rollback.

A new guarded inspection at `12:25:41Z` used the installed recovery helper
and verified outcome `rolled_back`, the exact `544361f` predecessor and
`aac7f43c` manifest, PID `278213`, zero autorestarts, inactive rollback timer
and preserved runtime/protected bytes. On that restored release, the comparable
location inventory returned HTTP 200 in approximately 4.344 seconds, while
the CAN inventory returned HTTP 503 in 2.002 seconds. Direct read-only
execution produced `sqlite3.OperationalError: interrupted` at the two-second
SQLite deadline. No DBC mapping error was inferred from that failure.

Repeated per-bus projected-location scans were replaced by a CAN-only batched
lookup. A first wide-row ranking still failed the scaled deadline; the final
implementation ranks narrow IDs/timestamps and fetches only the latest full
location rows. Output-equivalence and scaled inventory/history tests now
cover the correction; the location endpoint was not changed. See
[the bounded-inventory contract](vidya-can-dictionary.md#bounded-fleet-inventory)
and [`dashboard.py:1022`](https://github.com/kwatra/obu-jtt808/blob/df3b8d281f161f56da217cb37fc68705fea45685/jtt808_server/dashboard.py#L1022).
No API, audit, VM rollback or SSH guard deadline was extended.

The first rollout watchdog `cfc14f4731c44c1287eb4fe620bb77d6` and
diagnostic watchdog `c44fc5a6b46d4676bde55f46c0fb112d` both retired and
exited 0 after exact firewall restoration. Their private receipts and failed
candidate remain retained, not overwritten by the successful retry.
The corrected source `df3b8d281f161f56da217cb37fc68705fea45685` then
passed the real fleet inventory, full source-identity and DBC audits,
served-asset browser checks and finalization described in the
[active release](#active-can-release). No arrival growth occurred in either
attempt; successful decoding must not be described as restored live traffic.

## Source-scoped identity release, 19 September 2026

**Source-scoped zero-ID identity finalized on 19 September 2026 at 18:08:27 IST /
12:38:27 UTC.** The exact three-file `source-identity-v1` overlay is live over
the inherited shared-metric CAN fleet UI. The
[September 16 CAN record](#shared-metric-can-release-16-september-2026) and
[unsuccessful September 19 attempts](#source-identity-deployment-attempts-19-september-2026)
are preserved in the historical archive.

| Item | Verified current value |
|---|---|
| Runtime source | [`544361f27b83f65bb873729f8ca6266a7a921c54`](https://github.com/kwatra/obu-jtt808/commit/544361f27b83f65bb873729f8ca6266a7a921c54) |
| Active release | `/opt/obu-jtt808/releases/live-544361f27b83f65bb873729f8ca6266a7a921c54-20260919T123240Z` |
| Manifest SHA-256 | `aac7f43c08f93fbc2c35573d0c8783d249b254eea59cc4abc7b3cfa0ed168827` |
| Previous release / rollback target | `/opt/obu-jtt808/releases/live-86c79c64d606501295b9b57e8e6888d26878d390-20260916T140259Z` |
| Backup / rollback work | `/var/backups/obu-jtt808/live-dashboard-544361f27b83-20260919T123240Z` |
| Application restart | `2026-09-19T12:33:43Z`; PID `217073`, zero automatic restarts observed |
| CAN page | <https://13.234.212.151/can>, existing authenticated Caddy |
| Historical observed inventory | 28 cards: six ordinary IDs and 22 zero-ID/source groups |
| Zero-ID source evidence | Three authenticated/location-bearing groups; nineteen rejection-only groups |

| Changed runtime file | Verified SHA-256 |
|---|---|
| `storage.py` | `23b01ac8b7eaad6e89b94bf688c1341828ef8ec5e4ebe250a1fd8548066d5b8f` |
| `dashboard.py` | `3a6cd847a0f885c442e9daa97f02c9eac6646772a67416a63c90c6caddbc54d7` |
| `can.js` | `b6fd3194a099c8964b5259216feb4cbee654282ead458a549102b3821759330c` |

Only 12- or 20-digit all-zero wire terminal IDs use the provisional bus key
`<terminal-id>@<canonical-source-IP>`. Ordinary IDs retain their previous
identity across carrier IP changes. The wire ID is preserved; authentication
remains connection-local and enforced. Source-scoped future location dedup
and read-only historical projection prevent different zero-ID sources from
sharing location, log, activity or CAN selections. See
[`storage.py:19-29`](https://github.com/kwatra/obu-jtt808/blob/544361f27b83f65bb873729f8ca6266a7a921c54/jtt808_server/storage.py#L19-L29),
[`dashboard.py:330-390`](https://github.com/kwatra/obu-jtt808/blob/544361f27b83f65bb873729f8ca6266a7a921c54/jtt808_server/dashboard.py#L330-L390),
and [the deployment contract](source-identity-deployment.md).

The temporary test window's three authenticated sources had 643 accepted
location arrivals, projected as 641 logical reports: 294 at `223.228.200.4`,
229 at `157.33.160.32`, and 118 at `157.33.161.194`. The fourth nominated IP,
`157.33.160.89`, only sent registration requests. All 22 historical zero-ID
source groups received independent source-filter verification, including
explicitly empty CAN results: none had retained CAN uploads. These are recorded
sources, **not verified physical buses**; carrier NAT may share an IP, and a
changed IP produces a new provisional identity. Temporary zero-ID enrollment
remained revoked, with no accepted zero-ID frames after preflight.

Both known terminals active at preflight resumed accepted locations and CAN:
`007042279921` and `009217060546`. The aggregate snapshot recorded 62 new
accepted frames after its post-activation fence. The later per-terminal query
recorded 32 and 31 accepted frames, respectively, including eight locations
each and sixteen/fifteen CAN uploads. These separate live queries are not an
atomic count snapshot. Observations do not prove lossless physical ingestion
or regulatory continuity; `physical_ingest_continuity_verified=false` remains
explicit.

Full activation and finalization audits verified old rows/schema,
registry/protected files, previous immutable release, and non-overlay runtime
unchanged. Protocol/ACK handling, decoder, configuration, inherited map/vendor
assets and Caddy PID `44399` were preserved. The annotated deployed-commit
marker remains unchanged; unrelated active-only playback controls remain
undeployed. Backup is encrypted/root-only on the same VM, not off-host recovery.

The failed attempt's repeated full-audit timeout was corrected without
extending the 480-second VM rollback or 720-second SSH watchdog. Four
lightweight thirty-second observations each completed in 1.203-1.703 seconds;
the final full-audit command completed in 50.000 seconds. The durable
finalization marker was recorded and VM rollback disarmed. Deployment window
`52e56c65867d44099f33356eb6de427b` and watchdog
`85830801fcbb423ba3fd7308a1e8235c` both completed with exit 0. The exact
[twelve-source firewall](#aws-and-firewall-baseline) was independently read
back; temporary SSH was closed, public 80/9108/9110 remained closed, and HTTPS
required authentication with valid TLS. Private rotation settings were updated
to the finalized source/release/manifest only after watchdog retirement.

`python -m unittest discover -s tests -v` ran **397 tests in 131.901 seconds:
396 passed, one expected capture-data skip**. Python/PowerShell/Bash syntax,
documentation links and whitespace checks passed. Frozen preparation took
34.359 seconds. Inherited-map plus all seven integration browser suites passed
against frozen and downloaded served assets using synthetic fixtures; actual
retained-source checks ran on the VM without exporting live payloads.
All 34 paths in the deployed-predecessor-to-source range were read back
byte-for-byte from GitHub `main`. Reload an already-open dashboard to obtain
the new JavaScript.

## Source discovery and temporary zero-ID enrollment, 19 September 2026

The ordinary rotation `2447a32e3cb14bb38cfbd61b570335a3` admitted three
authenticated known-terminal sources: `007042279921` at `223.237.24.109/32`,
`009217060546` at `223.237.11.35/32`, and `009217060558` at
`117.98.24.22/32`. Its final reporting encountered a bounded SQLite evidence
timeout; independent guarded inspection subsequently verified closure,
guardian retirement, preserved state and 1,094 accepted locations. The failed
controller report is not presented as a clean controller success.

The separately authorized unknown-terminal test window
`79001053e97742d084d5f284271a6192` used temporary generated credentials, not
permanent enrollment or disabled authentication. For wire terminal
`000000000000`, retained evidence showed:

| Recorded source | Accepted authentications | Accepted location arrivals |
|---|---:|---:|
| `223.228.200.4` | 1 | 294 |
| `157.33.160.32` | 1 | 230 |
| `157.33.161.194` | 1 | 119 |
| `157.33.160.89` | 0 | 0 |

The fourth source sent two registration requests, not a successful
authentication. These are three authenticated source observations and **643
accepted location arrivals**, not proof of four physical buses. Source IP can
change or be shared behind carrier NAT.

The firewall was restored at `2026-09-19T10:52:54.475700Z`; the VM guardian
closed at `10:53:04.088157Z`. The controller exited 1 because its summary
evidence failed. Independent guarded inspection, recorded at
`10:56:01.624858Z`, verified revoked temporary enrollment, absence of generated
credentials, inactive/disabled guardian, preserved protected files/schema/old
rows and unchanged application PID `192371`. The final twelve-source firewall
retained the nine September 16 sources plus the three known-terminal sources
above; temporary unknown sources were not retained in TCP6807.

The ignored local `final-verification.json` under that run ID records the
independent result and original controller error. Credentials, registry
contents and raw captures were not published. Subsequent source-identity
deployment does not itself authorize another discovery window or enrollment.

## Source-identity deployment attempts, 19 September 2026

The first deployment window `52edb041f24f41eab76662a00a1cf6e7` stopped before
backup/activation because the new verifier imposed an unjustified sixteen-source
limit. A separate guarded read found 22 historical zero-ID/source groups:
three authenticated/location-bearing and nineteen rejection-only groups.
Together with six ordinary IDs, all 28 cards fit the existing fifty-bus
activity/replay and hundred-bus CAN inventory limits. The corrected verifier
checks every group without truncation; none of these zero-ID sources had
retained CAN uploads.

The next window `57124a5374db423bbd1c7f10c05d1985` staged and activated source
`231439b14754279073446ed5e5677eafb4e2d9e3`. The initial VM checks verified all
22 source groups, preserved old rows/schema/protected files, and renewed
accepted location/CAN traffic from both active known terminals. Downloaded
served assets passed synthetic browser checks. A later controller
`TimeoutExpired` prevented finalization: this was **not a successful rollout**.
Recovery explicitly reported `rolled_back` at `2026-09-19T12:07:25Z`, with
the September 16 `86c79c64d606501295b9b57e8e6888d26878d390` release active,
application PID `216544` and zero automatic restarts.

The exact twelve-source firewall was independently read back after restoration;
temporary controller SSH was closed, public 80/9108/9110 remained closed, and
HTTPS required authentication with valid TLS. Watchdog
`619c0f77cadd4457958a015d12206ba4` retired and exited 0. The encrypted
same-VM backup and failed-attempt record remain at
`/var/backups/obu-jtt808/live-dashboard-231439b14754-20260919T120326Z`.
Do not substitute its failed candidate manifest for the active release pins.

## Shared-metric CAN release, 16 September 2026

**Shared-metric CAN fleet UI finalized on 16 September 2026 at 19:36:00 IST /
14:06:00 UTC.** The exact four-file chart overlay is live. Its predecessor's
dated evidence is preserved in the
[first time-series archive](#can-time-series-release-15-september-2026).

| Item | Verified current value |
|---|---|
| Runtime source | [`86c79c64d606501295b9b57e8e6888d26878d390`](https://github.com/kwatra/obu-jtt808/commit/86c79c64d606501295b9b57e8e6888d26878d390) |
| Active release | `/opt/obu-jtt808/releases/live-86c79c64d606501295b9b57e8e6888d26878d390-20260916T140259Z` |
| Manifest SHA-256 | `a0cfbef1252685dfee617ac59f2092a4c81d3aefae0b91ee31a86d8c569d31ad` |
| Previous release / rollback target | `/opt/obu-jtt808/releases/live-04c2bd2936454ee01173276a1f6be7e38a04b110-20260915T132054Z` |
| Backup / rollback work | `/var/backups/obu-jtt808/live-dashboard-86c79c64d606-20260916T140259Z` |
| Application restart | 19:33:27 IST; PID `179720`, zero automatic restarts observed |
| CAN page | <https://13.234.212.151/can>, existing authenticated Caddy |
| Recorded CAN inventory at finalization | 2,223 uploads: 358 accepted and 1,865 originally rejected |
| Traffic observed after the initial activation snapshot | 529 new raw frames, all accepted, including 34 CAN uploads and 479 locations across four reporting buses |

The report-window list and default now match Locations: **Last active >3bus**.
The request's `>3h` was interpreted as that existing three-bus preset, not a
new three-hour window. The same location movement-activity resolver supplies
the latest consecutive qualifying ten-minute receive buckets. Fleet checkbox
cards, select/deselect-all and sorting use the location UI pattern; selection
controls all CAN views. Explicit none/no-match stays empty rather than
displaying previous buses. Custom dates and dual range handles use IST and
apply together.

**One plot per metric** combines the selected buses on shared time/value axes
with stable bus colors. Independent CAN sources remain separate paths; legends
and the inspection-source selector expose overlapping constants. Existing
raw/card views, historical scanning, null/error gaps, rejected-arrival styling,
receipt-time provenance and explicit scan limits remain. No decoder mappings
were added: the RPM/fuel calculations are still conditional interpretations,
not validated physical measurements; SOC and proprietary signals remain
unresolved. See the
[fleet/window contract](parsed-can-signals.md#location-matched-fleet-selection-and-report-windows)
and [plot contract](parsed-can-signals.md#recorded-time-series-plots).

Final VM checks confirmed exact active-three parity with `/api/dashboard`,
all three active presets, repeated-terminal selection, explicit none/empty
and the full seven-observed-bus inventory. The latest qualifying run began
at `2026-09-16T13:50:00.000Z` (19:20 IST); its active-three check ended at
`2026-09-16T14:05:54.874Z`, within the still-open receive bucket.

The live API's first bounded historical page per reporting terminal returned:

| Terminal | Uploads scanned | Source series | Scalar points | Numeric points | Distinct receipt instants | More history | New accepted CAN / locations after activation snapshot |
|---|---:|---:|---:|---:|---:|---|---:|
| `007042276345` | 500 | 3 | 1,498 | 1,498 | 500 | Yes | 8 / 140 |
| `007042279921` | 500 | 3 | 1,498 | 1,498 | 500 | Yes | 8 / 100 |
| `009217060546` | 500 | 3 | 1,461 | 1,461 | 500 | Yes | 9 / 99 |
| `009217060558` | 201 | 3 | 603 | 450 | 201 | No | 9 / 140 |

These are bounded page counts, not complete inventories where continuation
is present; all had zero envelope/body decode errors. The source-series count
is not the frontend chart count: equal metrics now share a chart across buses.
Unlike the quiet September 15 rollout, new accepted CAN and locations were
observed. The historical-debug path still records
`physical_ingest_continuity_verified=false`: observed arrivals are not a
lossless-delivery or regulatory-portal continuity claim.

| Changed runtime file | Verified SHA-256 |
|---|---|
| `dashboard.py` | `7145b265b794f89929114b74f494cd2aa308da37c20589d776b7856b7f984c89` |
| `can.html` | `fc5384678247d5888f0f3bd2af0be81339fa6ef8e2e971a16167f5c0dc793d4b` |
| `can.js` | `57b38eee5d0a9c058f062cd27744389ebb496b5ccf6d1e3ac5cde3e4380c6cdd` |
| `can.css` | `895a7d37a25e3bcde23ee1fe1fc31b804705010a695529ed691f25e1614f1fe8` |

The decoder, protocol/ACK path, old database rows/schema, registry/protected
files and inherited location/vendor assets remained unchanged. Caddy PID
`44399` stayed unchanged; location JavaScript remains
`c9c64c3343101b3d8d1562847b7c5d546c164552f110dd9d032aefd21541eec2`.
Unrelated active-only playback controls on `main` remain undeployed.

`python -m unittest discover -s tests -v` ran **231 tests in 125.403 seconds:
230 passed, one expected capture-data skip**. JS/Python syntax, the PowerShell
parser, `bash -n deploy/aws/remote-install.sh`, `node tools\check_doc_links.js`
and `git diff --check` passed. Frozen preparation took 38.375 seconds.
Inherited-location plus all five CAN browser suites passed against frozen
and downloaded served assets with synthetic fixtures; live query, history
and window-parity checks ran separately on the VM, without exporting raw
CAN payloads for browser tests.

All 16 implementation files and the complete 17-path
deployed-predecessor-to-main range were read back byte-for-byte from `main`.
The repeated chart profile reconstructed the explicit predecessor chain;
see [maintenance deployment](dashboard-deployment.md#repeated-chart-only-maintenance).
Backup is encrypted/root-only on the same VM, not off-host recovery.
Rollback was disarmed after durable finalization.

This rollout waited for the separately authorized source-IP rotation to close.
A separate guarded read confirmed rotation run
`a9b47668190b4a9c9ee2721748ce76c9` at phase `closed`, its service inactive and
disabled, before application activation. Deployment window
`f0231209198a484ab53f98b415bcb23b` preserved the new nine-source firewall and
registry, removed temporary SSH access from `49.207.221.61/32`, and verified public
22/80/9108/9110 closed from the controller with authenticated HTTPS/TLS valid.
Watchdog `358e3ac48f2243cbacfc9e5bd0efbcdc` retired and exited successfully.
Use the [16 September firewall supersession](#aws-and-firewall-baseline),
never the older source list, for the next fresh review.

## Automated source-IP rotation, 16 September 2026

The operator authorized the default five-minute discovery window and removal of
firewall addresses with accepted receive-time evidence strictly older than five
days. Run `a9b47668190b4a9c9ee2721748ce76c9` opened at
`2026-09-16T13:52:53.539355Z` (19:22:53.539 IST); the complete restricted
firewall was read back at `13:57:55.772698Z` (19:27:55.773 IST), 2.233 seconds
after the fixed deadline. Four existing enabled terminals qualified on new
authenticated source addresses within the first minute. Their accepted location
counts were 224, 284, 214 and 114: **836 total**. No eligible candidates remained
pending at the final scan.

Two positively stale firewall addresses were removed. Recent sources and one
unknown-age source were retained; old registry CIDRs remained restrictive
anchors. The final nine-source firewall is recorded in the
[superseding firewall entry](#aws-and-firewall-baseline), not as a reusable
restoration payload here. Ingest PID `165443` remained unchanged through two
SIGHUP reloads. The on-VM report confirmed readiness, preserved schema/old rows
and protected configuration; one non-whitelisted ingest peer was disconnected.
No OBU, regulatory destination or application runtime was changed by rotation.

Evidence was read from the root-only run directory under
`/var/backups/obu-jtt808/source-rotation-a9b47668190b4a9c9ee2721748ce76c9/`:
the sanitized `status.json` distinguishes admissions from accepted traffic,
and the encrypted online backup supports the preservation checks. The local
`final-status.json` receipt reported `firewall_closed` before SSH destruction.
An independent AWS readback confirmed the exact whitelist and original
SSH/HTTPS rules, with public 22/80/9108/9110 closed from the controller. A
separate guarded inspection subsequently read phase `closed`, systemd
`inactive` and `disabled` before the later CAN deployment. The temporary
controller SSH watchdog was retired.

Two preparation attempts stopped before public discovery because the saved
September 6 release pin was stale. Both restored the original firewall.
Sanitized file/function/line diagnostics located the refusal, and a guarded
inspection verified the active `04c2bd2936454ee01173276a1f6be7e38a04b110`
release and manifest before updating private pins. The later CAN deployment
was coordinated to start only after rotation closure. This is a dated
successful run, not a lossless-delivery claim or an absolute cleanup guarantee
during VM, network or AWS outages.

## CAN time-series release, 15 September 2026

**CAN time-series plots finalized on 15 September 2026 at 18:53:11 IST /
13:23:11 UTC.** The chart-only debug rollout used real retained readings
without requiring active buses. The predecessor's evidence is preserved in
the [numeric/history archive](#numerical-and-historical-can-release-15-september-2026).

| Item | Verified current value |
|---|---|
| Runtime source | [`04c2bd2936454ee01173276a1f6be7e38a04b110`](https://github.com/kwatra/obu-jtt808/commit/04c2bd2936454ee01173276a1f6be7e38a04b110) |
| Active release | `/opt/obu-jtt808/releases/live-04c2bd2936454ee01173276a1f6be7e38a04b110-20260915T132054Z` |
| Manifest SHA-256 | `efe9a6ba1fb7b030f7978be6db65af6ee281087083108342ccced53e3f452700` |
| Previous release / rollback target | `/opt/obu-jtt808/releases/live-b9cb777bd516acca28b8f41e36c6de5668f9fd58-20260915T124113Z` |
| Backup / rollback work | `/var/backups/obu-jtt808/live-dashboard-04c2bd293645-20260915T132054Z` |
| Application restart | 18:51:13 IST; PID `165443`, zero automatic restarts observed |
| CAN page | <https://13.234.212.151/can>, existing authenticated Caddy |
| Recorded CAN inventory | 2,033 uploads: 168 accepted and 1,865 originally rejected |
| Live continuity | **Not verified**; no raw or accepted growth during this debug rollout |

**Signals over time** plots scanned history by terminal/channel/source/
destination/PGN/SPN. Use terminal, receipt-window, outcome and signal selectors;
**Search all recorded data** includes older recordings. Times use server
receipt in IST, not reconstructed CAN sampling times. Pointer/slider inspection
exposes exact values, dates, original outcomes and arrival/record IDs.
Null/error indications and gaps over five minutes break paths; constants and
zero remain visible. Partial scans and the 50,000-point browser cap are
explicit. Existing cards and raw inspection remain available.
See the [plot contract](parsed-can-signals.md#recorded-time-series-plots).

The live API's first bounded page for each reporting terminal returned:

| Terminal | Uploads scanned | Series | Scalar points | Numeric points | Distinct receipt instants | More history |
|---|---:|---:|---:|---:|---:|---|
| `007042276345` | 500 | 3 | 1,498 | 1,498 | 500 | Yes |
| `007042279921` | 500 | 3 | 1,498 | 1,498 | 500 | Yes |
| `009217060546` | 500 | 3 | 1,430 | 1,430 | 500 | Yes |
| `009217060558` | 153 | 3 | 459 | 306 | 153 | No |

These are **not full-inventory counts** where continuation is shown; browser
auto-scan continues those pages. All four had zero decode errors. The last
terminal's 153 fuel-rate indications remain outside the supported numeric
range, not zero-filled. **No mappings were added:** RPM/fuel plots remain
conditional interpretations, not validated physical measurements. SOC, battery
temperature and other unmapped fields remain unresolved. The
[complete retained-data audit](parsed-can-signals.md#complete-retained-data-coverage-audit-15-september-2026)
documents the limits and questionable scalar values.

| Changed runtime file | Verified SHA-256 |
|---|---|
| `dashboard.py` | `e9038dc5deaab3699b3bba1310e1c351877738c1bf60082d431149ea3e636c9b` |
| `can.html` | `e15d309e0e7ba8e09dc09ddaa8706fd741a34d2624e0fa90e569c2da72092c59` |
| `can.js` | `133b775a1a4a37beab6170362af7bd3d3b0436bafbca675a64be3771a95b1908` |
| `can.css` | `d975cfd04d161a09d6864d584063bc107b966c6ba0946c9881d41a6693fa054c` |

The exact `can-plots-v1` overlay preserved the decoder, ingest/ACK path,
database rows/schema, registry, protected files and all location/vendor assets.
Caddy PID `44399` remained unchanged. Location JavaScript remains
`c9c64c3343101b3d8d1562847b7c5d546c164552f110dd9d032aefd21541eec2`;
the unrelated active-only controls on `main` remain undeployed.

`python -m unittest discover -s tests -v` ran **215 tests in 110.539 seconds:
214 passed, one expected capture-data skip**. The targeted six-module CAN
regression ran 38 tests, all passing. `node tools\check_doc_links.js`,
JS/Python syntax, the PowerShell parser, `bash -n deploy/aws/remote-install.sh`
and `git diff --check` passed. Immutable preparation took 31.875 seconds.
Old-location, raw CAN, numeric cards, historical scanning and plot regressions
passed in real Chromium against frozen and downloaded served static assets
using synthetic fixtures. Live recorded-series checks ran separately on the
VM; no raw CAN payload was exported for browser verification.

All 11 implementation files and the complete 13-path deployed-predecessor-to-main
range were read back byte-for-byte from `main`. Backup remains encrypted and
root-only on the same VM, not off-host recovery. Rollback was disarmed after
durable finalization. Window `5766e2cb93834c8fa18a07de58be0dc3` restored the
exact full firewall and seven-source TCP6807 whitelist, removing only temporary
SSH `49.207.218.92/32`. Public 22/80/9108/9110 were closed from the controller;
authenticated HTTPS and TLS remained valid. Watchdog
`6232faebbaf34dfaa6a6fb4d725f72bc` retired and exited successfully.
Future updates must review the chart-profile predecessor: the new builder
deliberately admits an initial numeric predecessor, not arbitrary subsequent
releases.

## Numerical and historical CAN release, 15 September 2026

**Numerical and historical CAN dashboard finalized on 15 September 2026 at
18:13:15 IST / 12:43:15 UTC.** The operator explicitly authorized this debug
deployment against recorded data, without a live-bus prerequisite. The earlier
[stopped attempt](#numeric-can-preflight-stopped-15-september-2026) remains a
historical result, not the current deployment status.

| Item | Verified current value |
|---|---|
| Runtime source | [`b9cb777bd516acca28b8f41e36c6de5668f9fd58`](https://github.com/kwatra/obu-jtt808/commit/b9cb777bd516acca28b8f41e36c6de5668f9fd58) |
| Active release | `/opt/obu-jtt808/releases/live-b9cb777bd516acca28b8f41e36c6de5668f9fd58-20260915T124113Z` |
| Manifest SHA-256 | `43232541067eb1b84bb32ac1cae6d67cb1727c3e95764d06350b83dcd444b977` |
| Previous release / rollback target | `/opt/obu-jtt808/releases/live-77ff6454175e1daee90ef596663ce9583f23ce6d-20260914T160746Z` |
| Backup / rollback work | `/var/backups/obu-jtt808/live-dashboard-b9cb777bd516-20260915T124113Z` |
| Application restart | 18:11:27 IST; PID `163355`, zero automatic restarts observed |
| CAN page | <https://13.234.212.151/can>, existing authenticated Caddy |
| Recorded CAN inventory | 2,033 uploads: 168 accepted and 1,865 originally rejected |
| Historical numeric evidence | Standard RPM/fuel interpretations returned for all four CAN-reporting terminals; original receipt dates and acceptance outcomes preserved |
| Live continuity | **Not verified**; no raw or accepted growth during this debug rollout |

The values-first panel searches retained history independently of raw-page
pagination. **Search all recorded data** removes the time restriction. The
client automatically scans up to 5,000 uploads in 500-upload requests; further
history remains explicitly pageable. No stored batch or original rejection
was rewritten. See [parsed readings](parsed-can-signals.md).

**Interpretation qualification:** the live historical check returned 0.125 rpm
for the latest SPN190 interpretation on each of four terminals and unusually
high fuel-rate interpretations on several. These are reproducible applications
of a sourced standard definition, **not verified physical measurements**.
Their atypical values reinforce that matching identifiers do not establish
the installed vehicle's signal dictionary. SOC/battery temperature and the
proprietary groups in the operator's screenshot remain unmapped. No supported
coolant-temperature reading was observed in the per-terminal historical
verification samples; decoder capability is not evidence the bus sent it.

Only `can_signals.py`, `dashboard.py`, `can.html`, `can.js`, and `can.css`
changed in the runtime. Ingest, schema, all old database rows, protected files,
registry, Caddy PID `44399`, vendor bytes and location HTML/CSS/JS were verified
unchanged. Location JavaScript remains SHA-256
`c9c64c3343101b3d8d1562847b7c5d546c164552f110dd9d032aefd21541eec2`;
the unrelated active-only controls on `main` remain undeployed.

| Changed runtime file | Verified SHA-256 |
|---|---|
| `can_signals.py` | `2079b50a04d53833cd38f3021e6c627f5ac151e242ff81f84004efa9a535a930` |
| `dashboard.py` | `751577a43ef4fb24dc4591b2a4dd3dedb70b28e55f1810e3f81a0e5563001b8d` |
| `can.html` | `23c025eaf6a6c139fea21b63e72489f30d4e37dc15081ad8e662279e7e36c64d` |
| `can.js` | `8c51f0dfb1110508b5b22f2253452e6c7f63c8ec8f2e491931d2b4cd6a429656` |
| `can.css` | `b39f47adef35b881193e39fe01904af2b5b9d0ef980e5bb010fedff32c5bb0e0` |

`python -m unittest discover -s tests -q` ran 207 tests in 89.202 seconds:
206 passed, one expected capture-data skip. Documentation links, JS/Python
syntax and whitespace checks passed. Frozen preparation took 23.5 seconds;
the inherited location, original CAN, numeric-card and historical-auto-scan
browser tests passed again against downloaded served static assets using
synthetic data. Live API verification separately checked retained numeric
output on the VM; no raw CAN payload was exported for browser testing.

All 11 files in this follow-up and the complete 18-path predecessor-to-main
range were read back byte-for-byte from `main`. The encrypted verified backup
is root-only on the same VM, not off-host recovery. Rollback was disarmed only
after durable finalization. Window `7f43cbedde8c4b8b94df106b6b7b6edb` restored
the exact seven-source TCP6807 whitelist and removed only the temporary
`49.207.218.92/32` SSH delta; 22/80/9108/9110 were closed from the controller.
Watchdog `3a9723150c604a0f8aa850b439158c3d` retired successfully. Use the
[historical debug procedure](dashboard-deployment.md#authorized-historical-debug-verification)
only for an explicitly authorized read-only numerical rollout.

The first-release evidence is preserved in the
[initial CAN archive](#initial-can-release-14-september-2026).

## Initial CAN release, 14 September 2026

**Finalized on 14 September 2026 at 21:41:57 IST / 16:11:57 UTC.**
This archived predecessor was superseded by the numerical/historical dashboard
recorded in [Current state](#current-state).

| Item | Verified CAN deployment value |
|---|---|
| Published/deployed feature source | [`77ff6454175e1daee90ef596663ce9583f23ce6d`](https://github.com/kwatra/obu-jtt808/commit/77ff6454175e1daee90ef596663ce9583f23ce6d) |
| Active release | `/opt/obu-jtt808/releases/live-77ff6454175e1daee90ef596663ce9583f23ce6d-20260914T160746Z` |
| Manifest SHA-256 | `8a6fae9e834ca9c1c35fab9c82390f14870589eae3a7da7d8e1a20d64201dbe9` |
| Previous release / rollback target | `/opt/obu-jtt808/releases/live-ddbae457434274a276908cc3db85f7e69fc5ea74-20260906T163834Z` |
| Encrypted verified backup / rollback work | `/var/backups/obu-jtt808/live-dashboard-77ff6454175e-20260914T160746Z` |
| Application restart | 21:38:08 IST; service PID `158126`, zero automatic restarts observed |
| CAN page | <https://13.234.212.151/can>, behind the existing Caddy authentication |
| Post-restart receipt fence | Raw arrival ID `28480` |
| CAN/location evidence after fence | Terminal `007042276345`: 15 accepted CAN uploads and 8 accepted locations; latest persisted batch contained 40 records |
| Retained CAN outcomes at finalization | 1,880 uploads: 15 accepted and 1,865 originally rejected; historical outcomes unchanged |
| Schema SHA-256 | `e018929ddbc454c4b4d76877bdb184694b9d551fbf7ec59c0723eacfb71db1b9`, unchanged |

The earlier 21:15 IST inspection observed three approved terminals with recent
accepted traffic. Deployment preflight at 21:37:48 IST observed **one**, before
the 21:38:08 restart. No cause is inferred for the other terminals' lack of
recent accepted traffic, and their fresh CAN acceptance is **unverified**.
The one preflight-reporting CAN terminal satisfied the required post-restart
CAN and location checks. These observations do not prove uninterrupted
physical delivery during restart or regulatory-portal continuity.

The `can-ingest-v1` profile changed exactly eight runtime paths: `protocol.py`,
`service.py`, `dashboard.py`, the three CAN page assets, and navigation-only
HTML/CSS on the location page. The location JavaScript stayed byte-identical
at SHA-256 `c9c64c3343101b3d8d1562847b7c5d546c164552f110dd9d032aefd21541eec2`.
The unrelated active-only playback controls from `85e0a3e` were not deployed.
This is a composite overlay, not a full checkout of the feature commit;
inspect the manifest's per-file derivation records before future updates.

| Served CAN/navigation asset | SHA-256 |
|---|---|
| `can.html` | `fb383734103a4f2c556fd03e62729f5650bd0dc9940fc40f0a0b47d69a6f0cdc` |
| `can.js` | `21d0411151f1931858f4e593e6196d1a1cba52417619275cfa559efbcf0083f6` |
| `can.css` | `9e80c68316701862624b3ed7ed990d3dbd79a76fb8eb19dc00f2505ce2fc9cd9` |
| `index.html` | `374e6587d26246c3bc9d47a2cd6c0ac140143d08f2c087a80eac1dbc02403c7f` |
| `dashboard.css` | `57acf0cac4ae9d3a0272f4aa9ad9bb176eb2d1e988019291299288911a4683a0` |

All 21 files in the feature/tool/test/documentation unit were confirmed
byte-for-byte through GitHub's `main` reference; the verifier covered the
complete deployed-base-to-main range, including earlier publications.
`python -m unittest discover -s tests -v` ran 186 tests: 185 passed and one
expected optional capture-data skip, in 91.080 seconds. Frozen composite
assets passed both the old-location and new-CAN real-browser checks before
activation; downloaded served static assets passed them again against
synthetic data with no location-browser errors. No live CAN payload was
exported for these browser checks.

All old rows in the four retained tables, all 16 protected files, schema,
registry, credentials, Caddy PID `44399`, vendor assets and non-overlay runtime
bytes were verified unchanged. The verified encrypted backup remains
root-only on the same VM, not off-host disaster recovery. The 480-second
rollback timer was disarmed only after durable finalization. The exact
seven-source whitelist recorded in the September 14 supersession below was
restored after temporary SSH; public 22/80/9108/9110 were closed from the
controller, HTTPS still required authentication, and the independent
720-second SSH watchdog acknowledged retirement.

Use the [CAN evidence/interpretation guide](can-data.md) and the
[explicit CAN release procedure](dashboard-deployment.md#initial-can-release-profile).
Source/header decoding is verified; complete vendor signal meanings,
installed firmware/OEM provenance and numeric RPM/SOC decoding remain outside
the established evidence of this initial release.

## Numeric CAN preflight stopped, 15 September 2026

The operator requested numerical CAN readings, deployment and GitHub
publication, then resumed the work on 15 September. Source
`fd0e559fd7fbf44e181a3ca890350fd1653a3dc0` adds opt-in read-only interpretation
for SPNs190/183/184/84/110 (RPM, fuel rate, instantaneous fuel economy,
wheel-based speed and engine coolant temperature), plus a values-first page.
The [signal guide](parsed-can-signals.md) distinguishes sourced definitions
from unverified vehicle applicability; SOC, battery temperature and proprietary
`FF41` fields remain unmapped.

All 15 implementation/test/tool/doc files were pushed to `main` and read back
byte-for-byte. The verifier covered the complete previous-runtime-source
`77ff6454175e1daee90ef596663ce9583f23ce6d` to new-main range (16 paths, including
the intervening handoff documentation). The unchanged default API/wire parser
and existing test assertions were preserved.

Local validation:

- `python -m unittest discover -s tests -v`: 201 tests in 88.306 seconds,
  200 passed and one expected optional historical-capture skip.
- After the final missing-profile verification guard was added,
  `python -m unittest tests.test_can_signal_deployment tests.test_can_deployment tests.test_dashboard_deployment tests.test_dashboard_deployment_guards -q`:
  42 passed, including the added guard.
- `node tools\check_doc_links.js`, JavaScript syntax, Python helper compilation,
  PowerShell parser validation, `bash -n` for the existing installer, and
  `git diff --check` passed.
- Frozen `can-signals-v1` preparation passed the inherited location browser
  and both CAN browser suites in 20.5 seconds. Synthetic checks include actual
  numeric cards, zero/sentinel handling, sources, stale views and paging.

Fresh AWS capture confirmed account `048364544825`, Region `ap-south-1`,
instance `obu-jtt808-pilot`, static IP `13.234.212.151`, and the same seven
TCP6807 sources. Only controller `49.207.218.92/32` was temporarily added to
TCP22. Window `5d15b1db83ba44d38628b7fdd6ca8b89` used independent watchdog
`6521b2f562014b919e6fc28b70352d56`.

At **01:43:26 UTC / 07:13:26 IST**, the VM reported the expected active
`live-77ff6454175e1daee90ef596663ce9583f23ce6d-20260914T160746Z` release and
manifest `8a6fae9e834ca9c1c35fab9c82390f14870589eae3a7da7d8e1a20d64201dbe9`.
Preflight then rejected the operation with
`No currently active approved registry identity`. It stopped before backup,
candidate creation or activation. No service restart, registry update,
database migration, ingest change or physical-device action was attempted.

The controller restored and verified the complete baseline firewall, including
the unchanged seven-source bus whitelist. Ports 22/80/9108/9110 were closed
from the controller; HTTPS remained TLS-verified and returned 401 without
authentication. The watchdog acknowledged retirement and exited successfully.
No rollback timer needed arming because activation never began.

This is **not a successful deployment** or proof that no packets of any kind
were arriving: the failed condition was the absence of recent accepted
traffic from an approved identity. A quiet-period exception was requested
while the operator was unavailable; no exception was applied and no guard
was weakened. Resume only after fresh approved CAN/location traffic is
established, or an explicitly approved, separately reviewed quiet-period
procedure. Re-read target/manifest/firewall and current `main`; do not reuse
the consumed window or assume a docs-only successor is the frozen runtime pin.

## Custom report-window slider checkpoint, 6 September 2026

Source `580a41ed98264692254385c9705ae5e0196df43c` added independent native
start/end handles and last-received-contact landmarks, with synchronized
millisecond IST inputs, frozen drafts and exact landmark Start/End buttons.
Only three frontend assets changed in the runtime; nine source/doc/test files
were read back from `main`. Checkpoint
`fee86fba878446c02390a46954a1cba3c4d430ec` recorded the completed deployment.
Finalization was `2026-09-06T11:55:02Z` (17:25:02 IST), release
`/opt/obu-jtt808/releases/live-580a41ed98264692254385c9705ae5e0196df43c-20260906T115156Z`,
manifest SHA-256
`4d23b2d36d02b13eff4dc3ef8f537e96c370704a3c48025b34be9edfccbdf7fc`.
Encrypted backup/rollback evidence was under
`/var/backups/obu-jtt808/live-dashboard-580a41ed9826-20260906T115156Z`;
the rollback target was the preceding `ade5c6d` release recorded below.

The full suite ran 112 tests in 45.781 seconds: 111 passed and the optional
capture skipped. All three then-existing real Chromium harnesses ran;
served assets passed the 27 broad viewport cases and eight native slider
checks. Original firewall restoration, temporary SSH closure and timer
retirement were confirmed. No traffic arrived during the 120-second
observation; the then-default 24-hour query returned no reports, and physical
ingest continuity remained unverified.

## Documentation maintenance checkpoint, 6 September 2026

Source `ade5c6d746effff1ac421b5df2c4fa913b3e1fb3` consolidated eight
documentation files and removed dead branches from two browser test helpers.
All ten changed files were read back from `main`; checkpoint
`491e90c707d7296f186311779062ddf9ab55c85f` recorded the completed rollout.
It finalized at `2026-09-06T11:27:20Z` (16:57:20 IST) as
`/opt/obu-jtt808/releases/live-ade5c6d746effff1ac421b5df2c4fa913b3e1fb3-20260906T112415Z`,
manifest SHA-256
`babd90b192d4ff9a1ae56ca0b6dab2561d7a7d0ba79ee51e69afb25f23cc840e`.
Its manifest type was `dashboard_documentation_maintenance_redeployment` with
`runtime_changed_files: []`: every runtime byte matched the preceding
`/opt/obu-jtt808/releases/live-5e7fb9f17f959bd3bbe22cff272794b61b51e853-20260906T105431Z`,
which remained its rollback target. Encrypted backups were under
`/var/backups/obu-jtt808/live-dashboard-ade5c6d746ef-20260906T112415Z`.

The full suite ran 104 tests in 42.937 seconds: 103 passed and the optional
807-frame capture skipped. Both then-existing real Chromium harnesses ran;
downloaded served assets passed all 27 broad viewport cases. The original
firewall was restored, temporary SSH closed and both rollback/restoration
timers retired. No traffic arrived during the 120-second observation, so
physical ingest continuity remained unverified.

## Latest checkpoint: playback follows the period, 6 September 2026

Source
[`5e7fb9f17f959bd3bbe22cff272794b61b51e853`](https://github.com/kwatra/obu-jtt808/commit/5e7fb9f17f959bd3bbe22cff272794b61b51e853)
was published to `main`, with all seven changed files read back byte-for-byte.
Only dashboard JavaScript and HTML changed in the runtime. Finalization was
observed at `2026-09-06T10:57:33Z` (16:27 IST).

Playback previously defaulted to all retained history independently of the
24-hour Report window, explaining the August start date. It now defaults to
Use report window; applying a period resets any explicit all-time override.
Windowed playback also clips GPS timestamps to the selected bounds, inclusively,
so a buffered old report received recently cannot extend the playback clock.
The original received report remains in the snapshot/report evidence. All
selected buses still load separate bounded histories independently of the
report page. Empty periods disable playback rather than falling back to old
fixes. All-time replay remains an explicitly labelled override, or follows an
all-time Report window. Existing fit and empty-period-view behavior remains.

| Item | Observed value |
|---|---|
| Active release | `/opt/obu-jtt808/releases/live-5e7fb9f17f959bd3bbe22cff272794b61b51e853-20260906T105431Z` |
| Manifest SHA-256 | `6a5c959bdc961c2a2a664e6f744b032c0c4ff84bb333d5dd3f8a283b9e24f7db` |
| Served JavaScript SHA-256 | `cda2c204a4f3bf49f2ec9ae52e8a53d9f48cffab32823d19bce2316596b67a9c` |
| Served HTML SHA-256 | `77ef2a218946c80556ace199280a5825bd059ea982993868453e93e59fa17394` |
| Previous release / rollback target | `/opt/obu-jtt808/releases/live-6b9fb9b2d2ce84923aaef1c7a8758bcf4236135c-20260906T103931Z` |
| Encrypted backup / rollback directory | `/var/backups/obu-jtt808/live-dashboard-5e7fb9f17f95-20260906T105431Z` |

`python -m unittest tests.test_dashboard_playback_period
tests.test_dashboard_fit_period tests.test_dashboard_zoom tests.test_dashboard_ux
tests.test_dashboard_rewrite tests.test_dashboard_viewport_browser
tests.test_dashboard_live tests.test_dashboard_per_bus_replay -q` passed
23 tests in 30.424 seconds without skips. Four new cases reproduced the old
behavior before the fix. Coverage includes per-bus playback, explicit overrides,
GPS boundary/old-buffered/future reports, empty periods and existing fitting.
Served assets passed 27 real Leaflet cases with zero browser errors; browser
assertions include the default windowed request and resetting an older replay
after selecting 24 hours.

Live `playback=window` readback used `2026-09-05T10:57:31.903Z` through
`2026-09-06T10:57:31.903Z` and returned zero reports/eligible GPS observations,
not an August replay range. Backend, CSS/vendor assets, protected configuration,
schema and old rows were unchanged. No traffic arrived during the 120-second
observation, so physical ingest continuity remains unverified. The original
firewall was restored exactly, temporary SSH closed, and the independent
watchdog retired. This supersedes the all-time playback defaults below.

## Latest checkpoint: empty-period view, 6 September 2026

Source
[`6b9fb9b2d2ce84923aaef1c7a8758bcf4236135c`](https://github.com/kwatra/obu-jtt808/commit/6b9fb9b2d2ce84923aaef1c7a8758bcf4236135c)
was published to `main`, with all ten changed files read back byte-for-byte.
Only the three frontend assets changed in the live runtime. Finalization was
observed at `2026-09-06T10:42:30Z` (16:12 IST).

The operator's screenshot showed the empty-period fallback, not Bus 2
contributing fit anchors: the footer read "No tracks in selected period /
neutral view". The fixed zoom-4 India view, with old markers still visible,
made the fitting result misleading. Empty periods now preserve the exact
current viewport during automatic fitting, explicit Fit, and mode switches.
A prominent notice states that no fit was performed and that older positions
are inspection-only, not zoom anchors. On an initially empty page the startup
view remains; it is not presented as a fitted extent. A wider period containing
usable tracks resumes fitting and hides the notice. Receive-time bounds and
GPS-time playback semantics are unchanged; the window is never silently widened.

| Item | Observed value |
|---|---|
| Active release | `/opt/obu-jtt808/releases/live-6b9fb9b2d2ce84923aaef1c7a8758bcf4236135c-20260906T103931Z` |
| Manifest SHA-256 | `684b05463243a3c0be7113823cc19eab607e6b7940b83944d7251f1066d52a2c` |
| Served JavaScript SHA-256 | `e2061b1e6e0a239ebe29214bd468b4fd42f871c134aa3c562cfbb0ef19265c96` |
| Served CSS SHA-256 | `9795a4ca8021b1f26e3feccf6fdd3f644b01465cb35e094addf639d3c8edb364` |
| Served HTML SHA-256 | `f52b898009b57f69d0d057957ed7d90ddb3ca4d2bd2fa434c5a92c5d7e96dc55` |
| Previous release / rollback target | `/opt/obu-jtt808/releases/live-7884bbf5e23fa77ceb9716611bf6a75084414ab3-20260906T102718Z` |
| Encrypted backup / rollback directory | `/var/backups/obu-jtt808/live-dashboard-6b9fb9b2d2ce-20260906T103931Z` |

`python -m unittest tests.test_dashboard_fit_period tests.test_dashboard_zoom
tests.test_dashboard_ux tests.test_dashboard_rewrite
tests.test_dashboard_viewport_browser tests.test_dashboard_live
tests.test_dashboard tests.test_bus_status tests.test_dashboard_rewrite_http -q`
passed 44 tests in 34.048 seconds without skips. The new empty-period regression
first reproduced a reset from zoom 12 to zoom 4. Existing empty-result cases now
assert the exact pre-action viewport rather than the superseded neutral view;
scenario counts and strict geometric tolerances remain. Served assets passed
27 real Leaflet cases, including four empty-view preservation cases, with a
rendered visible notice and zero browser errors.

Live readback showed seven observed buses but no report row in the default
24-hour query. Backend/vendor files, protected configuration, schema and old
rows were unchanged. No traffic arrived during the 120-second observation;
physical ingest continuity remains unverified. The exact original firewall
was restored, temporary SSH closed, and watchdog retirement acknowledged.
This supersedes the neutral-fit fallback described in earlier checkpoints.

## Latest checkpoint: period-control fitting fix, 6 September 2026

Source
[`7884bbf5e23fa77ceb9716611bf6a75084414ab3`](https://github.com/kwatra/obu-jtt808/commit/7884bbf5e23fa77ceb9716611bf6a75084414ab3)
was published to `main`, with all five changed files read back byte-for-byte.
Only `jtt808_server/dashboard_assets/dashboard.js` changed in the runtime.
Finalization was observed at `2026-09-06T10:30:15Z` (16:00 IST).

Two reproduced fitting bugs are corrected: choosing a Report window preset
previously left the old applied window active until Apply, and reference-only
positions could widen a trimmed range. Presets now apply immediately; Fit also
applies edited custom IST dates and surfaces invalid bounds. Fit anchors are
selected buses' usable track observations in the applied receive-time period
and playback trim, never outside-range reference markers. Reference markers
and all-retained replay remain available independently. A period without usable
tracks intentionally retains the neutral view rather than fitting old positions.
Queued filter responses preserve manual inspection performed after the filter
action, including when a preset change is followed by Apply.

| Item | Observed value |
|---|---|
| Active release | `/opt/obu-jtt808/releases/live-7884bbf5e23fa77ceb9716611bf6a75084414ab3-20260906T102718Z` |
| Manifest SHA-256 | `4647e00600f81992efdf237fb68b2defb216e0b06d3a853e3a0b6bc3826663ce` |
| Served JavaScript SHA-256 | `a1447a384fef718b2ad4663e7e8ba44e6d4e41f0478e3fdd99d8a9869b91f02a` |
| Previous release / rollback target | `/opt/obu-jtt808/releases/live-b19de807e0ed41ded1947b32b47cbde3ca69a862-20260906T095454Z` |
| Encrypted backup / rollback directory | `/var/backups/obu-jtt808/live-dashboard-7884bbf5e23f-20260906T102718Z` |

`python -m unittest tests.test_dashboard_fit_period tests.test_dashboard_zoom
tests.test_dashboard_ux tests.test_dashboard_rewrite
tests.test_dashboard_viewport_browser tests.test_dashboard_live -q` passed
14 tests in 30.071 seconds without skips. The new period/custom/trim cases
failed before the runtime fix; existing assertions were preserved. Committed
and served assets passed 27 exact real Leaflet viewport cases, including the
new preset-only and out-of-range-reference scenarios, with zero browser errors.
Backend, vendor assets, HTML/CSS, protected configuration, schema and old
database rows were unchanged. The API remained ready. No traffic arrived during
the 120-second observation, so physical ingest continuity remains unverified.
The original firewall was restored exactly, temporary SSH access closed, and
the independent watchdog retired. This supersedes the earlier deployed source
and period-control behavior below; inline card selection remains unchanged.

## Latest checkpoint: inline bus selection, 6 September 2026

Source
[`b19de807e0ed41ded1947b32b47cbde3ca69a862`](https://github.com/kwatra/obu-jtt808/commit/b19de807e0ed41ded1947b32b47cbde3ca69a862)
was published to `main`; all 16 changed files were read back byte-for-byte.
The dashboard API and three frontend assets were deployed together.
Finalization was observed at `2026-09-06T09:57:55Z` (15:27 IST).

Every observed-bus card now has a checkbox separate from its report button.
Unchecked cards remain visible below selected cards; the chosen sort key and
direction apply within both groups. Card movement is animated over 320 ms,
including interruption/reversal, with persistent controls, retained focus and
scroll position, and reduced-motion support. Select all and Deselect all sit
above the list and apply immediately. Selection still scopes maps, playback,
reports and events; the previous selected-period fitting behavior is retained.
The optional `fleet=all` response supplies a full sanitized `observed_buses`
inventory while existing selected response fields keep their selected scope.

| Item | Observed value |
|---|---|
| AWS target | Account `048364544825`, `ap-south-1`, `obu-jtt808-pilot`, `13.234.212.151` |
| Active release | `/opt/obu-jtt808/releases/live-b19de807e0ed41ded1947b32b47cbde3ca69a862-20260906T095454Z` |
| Manifest SHA-256 | `57d322b980654f2edec1ca9de72d8f472c3175d298b032dc26fdbeae06557890` |
| Previous release / rollback target | `/opt/obu-jtt808/releases/live-bb130cf667a16e7c625d50d58426599bea450db0-20260906T073234Z` |
| Encrypted backup / rollback directory | `/var/backups/obu-jtt808/live-dashboard-b19de807e0ed-20260906T095454Z` |
| Deployed dashboard API SHA-256 | `17045197b9240cf6c179f87d58e3c1fec4282128232be21c5c62373c44361d59` |
| Served HTML SHA-256 | `66cfde0708b316cd4e3e051123f442d921a677c571c4686fbd63c69d79d21269` |
| Served CSS SHA-256 | `d11d87f4d360edf0a00541749b01d0b14897d0c3521064793d92f231cc5ad31a` |
| Served JavaScript SHA-256 | `173d4abf33522b421cc95e8955ce81c569fd70f225665dece034d064296cc3f8` |

`python -m unittest discover -s tests -q` ran 95 tests, `OK (skipped=1)`;
the skip remains the optional operator-supplied reference capture. Committed
and served assets passed the real Chromium/Leaflet harness with 24 exact
viewport cases, zero browser/CSP errors, and real card-animation, reversal,
focus, scroll, keyboard and reduced-motion coverage. Animation measurements
used deterministic Web Animations timeline seeking, not an FPS benchmark.
Live API readback showed seven observed buses while a one-bus selection
returned one selected status; per-bus replay remained available.

Two earlier attempts did not finalize: one failed a watchdog-heartbeat check,
and the next exhausted the controller validation budget. Both were subsequently
confirmed rolled back to the previous release before retrying. The operator
reported possible laptop sleep; the precise cause was not independently proven.
The final retry reused the same published source and safety windows, finalized
successfully, and disarmed its rollback timer. Other backend/vendor files,
protected configuration, schema and old database rows remained unchanged.
No traffic arrived during the 120-second observation, so physical ingest
continuity remains unverified. The exact original firewall was restored,
temporary SSH closed, and watchdog retirement acknowledged. No physical OBU
or regulatory destination was changed. This supersedes the deployment and
observed-list selection behavior in earlier checkpoints below.

## Latest checkpoint: selected-period zoom, 6 September 2026

Source
[`bb130cf667a16e7c625d50d58426599bea450db0`](https://github.com/kwatra/obu-jtt808/commit/bb130cf667a16e7c625d50d58426599bea450db0)
was published to `main`, with all seven changed files read back byte-for-byte.
Only `jtt808_server/dashboard_assets/dashboard.js` changed in the live runtime.
Finalization was observed at `2026-09-06T07:35:35Z` (13:05 IST).

Fitting now uses selected buses' loaded track observations inside the applied
report receive-time window, including its endpoints. Old all-retained replay
tracks and latest-only references no longer widen the map. Eligible report-page
points also contribute, playback trimming remains effective, and a period
without usable tracks gets the neutral viewport. Older histories remain
available for replay; they may be outside the fitted view.

| Item | Observed value |
|---|---|
| Active release | `/opt/obu-jtt808/releases/live-bb130cf667a16e7c625d50d58426599bea450db0-20260906T073234Z` |
| Manifest SHA-256 | `016ed9d4f845a1660a129268fbc32f8986519a349d76313e5dcd844c18a8d167` |
| Served JavaScript SHA-256 | `1b32f76dc44af7e3c39f81cdf26a3e2c290745788c1877ca8e8fa8d1250009c5` |
| Previous release / rollback target | `/opt/obu-jtt808/releases/live-9e4b58d07358bdb1726717630f7696f5a305bb31-20260906T062608Z` |
| Encrypted backup / rollback directory | `/var/backups/obu-jtt808/live-dashboard-bb130cf667a1-20260906T073234Z` |

The nine targeted dashboard test modules ran 40 methods in 31.573 seconds,
all passing without skips. The committed and served browser harness includes
24 exact Leaflet viewport scenarios, including a distant 48-hour replay bus
that must not affect a 24-hour fit. Backend, vendor assets, HTML/CSS, protected
configuration, schema and old rows were preserved. The API remained ready with
tiles enabled and per-bus replay intact. No traffic arrived during the
120-second observation, so physical ingest continuity remains unverified.
The exact original firewall was restored, temporary SSH access closed, and the
independent restoration watchdog retired successfully. This supersedes the
earlier viewport/deployment checkpoints below.

## Latest checkpoint: per-bus replay, 6 September 2026

This checkpoint supersedes the deployment identities and empty-selection
behavior below. Source
[`9e4b58d07358bdb1726717630f7696f5a305bb31`](https://github.com/kwatra/obu-jtt808/commit/9e4b58d07358bdb1726717630f7696f5a305bb31)
was pushed to `main`; all 14 changed files were read back from `main` and matched
their committed bytes. The read-only `dashboard.py` API and three frontend
assets were deployed together. Finalization was observed at
`2026-09-06T06:29:09Z` (11:59 IST).

Playback now loads bounded history separately for each selected bus, defaulting
to all retained receive time rather than the report table's 24-hour/global-page
limit. Each bus advances on its recorded GPS timestamps. Optional global gap
skipping jumps to the next actual observation; no motion across unreported
segments or different dates is invented. The newest 200 reports per bus are
loaded, with partial-history disclosure. Select all and Deselect all are
explicit controls; applying no checked buses produces an empty workspace,
including maps, report counts and events.

| Item | Observed value |
|---|---|
| AWS target | Account `048364544825`, `ap-south-1`, `obu-jtt808-pilot`, `13.234.212.151` |
| Active release | `/opt/obu-jtt808/releases/live-9e4b58d07358bdb1726717630f7696f5a305bb31-20260906T062608Z` |
| Manifest SHA-256 | `febc8cc5f1e03e171388533b24faa6dbf88a39aaa577ef06f5b56695f5371803` |
| Previous release / rollback target | `/opt/obu-jtt808/releases/live-3e57e9f8d7a14ccb10d9a51f86d30f9fdfd1d08f-20260906T025407Z` |
| Encrypted backup / rollback directory | `/var/backups/obu-jtt808/live-dashboard-9e4b58d07358-20260906T062608Z` |
| Deployed dashboard API SHA-256 | `bbe63e146ebb90a7879be73a126ab08d510c202e1401c9f8f5997ea4351567fd` |
| Served HTML SHA-256 | `bc89ee0b64e798fb5455973397fcff0c866e8c27410f348ac3e1674a8fef507f` |
| Served CSS SHA-256 | `8f964d9fe0e346489240d7d20b1ad71bcdb5d8d89996cfd33df598f38da6684c` |
| Served JavaScript SHA-256 | `dac0d0b5055457380d103a7c7c06828cc59e17a6039fb4a5c796b77252546c4d` |

The on-VM `/api/dashboard?limit=1&playback=all` readback returned one report-table
row but 1,025 separate replay reports: Bus 2 had 25, and Buses 3 through 7 had
200 each. Every one of those six buses had multiple usable GPS timestamps and
distinct reported coordinates. Bus 1 had no location history and cannot be
animated. Only counts were exported for this live coverage check, not coordinates
or live payloads. The API was ready, `preview=false`, with external tiles enabled.

`python -m unittest discover -s tests -q` ran 87 tests in 41.202 seconds,
`OK (skipped=1)`; the skip remains the optional operator-supplied reference
capture. Coverage includes per-bus query bounds and pagination independence,
two buses moving under a shared clock, true empty selection, missing-playback
response errors, and gap skipping. The deployed static bytes also passed the
committed real Chromium/Leaflet harness: 23 exact viewport scenarios, zero
browser/CSP errors, and at most one dashboard request in flight.

All other backend/vendor files, protected configuration, schema and old
database rows were unchanged. No traffic arrived during the 120-second
post-restart observation, so physical ingest continuity remains unverified under
the approved quiet-fleet pilot exception. The deployment finalized successfully;
a subsequent controller-side network interruption affected the final public
probe, not activation. A fresh AWS/firewall/HTTPS readback then confirmed the
exact original firewall, closed temporary SSH, and working authenticated HTTPS.
The independent restoration watchdog completed and its retirement was acknowledged.
No physical OBU or regulatory destination was changed.

## Latest checkpoint: shared bus visibility, 6 September 2026

This checkpoint supersedes the earlier deployment identities below. Dashboard
asset commit
[`3e57e9f8d7a14ccb10d9a51f86d30f9fdfd1d08f`](https://github.com/kwatra/obu-jtt808/commit/3e57e9f8d7a14ccb10d9a51f86d30f9fdfd1d08f)
was published to `main` (all eight changed files read back byte-for-byte), and
its three frontend assets were deployed to the existing AWS pilot.
Finalization was observed at `2026-09-06T02:57:14Z` (08:27 IST).

The introductory banner is removed. Bus selection now filters the observed-bus
list and both map modes immediately, including pending/failed refreshes.
Playback adds explicitly labelled reference-only positions for selected buses
without an observation at the replay clock; missing coordinates remain
**unplaced**, not invented. References do not create routes or claim a position
at the replay time. The shared fitted viewport includes their coordinates.

| Item | Observed value |
|---|---|
| Active release | `/opt/obu-jtt808/releases/live-3e57e9f8d7a14ccb10d9a51f86d30f9fdfd1d08f-20260906T025407Z` |
| Manifest SHA-256 | `1e26f6d155e8b0b9a8e1024aadc167d52cd9794d075aa970d4fb5e63cdb37324` |
| Previous release / rollback target | `/opt/obu-jtt808/releases/live-a9927bee71c35e61467680533145c642ed28c4d3-20260905T173413Z` |
| Encrypted backup / rollback directory | `/var/backups/obu-jtt808/live-dashboard-3e57e9f8d7a1-20260906T025407Z` |
| Served HTML SHA-256 | `7ba03d5d0e85304054582b9dc40c5679fb4fff93b7b0a32bf4d68833f60f6144` |
| Served CSS SHA-256 | `d33f430a20825294f606c17d7fcd92c3cf17979ced5c495dfd8a6d1f6f79ab8e` |
| Served JavaScript SHA-256 | `d9e6e113491e630e6c6de6c24409409362f48c58972525667c59abb42181ac9a` |

The first attempt rolled back after an interrupted SSH readback; the retry
completed. The API was ready, `preview=false`, map tiles enabled, and seven
retained identities were reported. Backend/vendor code, protected configuration,
schema and old database rows were unchanged. Temporary SSH access was removed,
the original firewall restored, and the restoration watchdog retired.
No new traffic arrived during the 120-second post-restart observation, so ingest
continuity remains unverified under the operator's pilot/quiet-fleet approval.
No physical OBU or regulatory destination was changed.

> **Latest deployed state: the dashboard rewrite checkpoint immediately below.**
> It supersedes the earlier resume/deployment identities retained later in this file.
> Always perform a fresh live readback before another deployment.

## Dashboard rewrite checkpoint: 5 September 2026, 23:04 IST

The user approved the new dashboard and explicitly requested immediate pilot
deployment, with remaining test/documentation corrections in a separate thread.
The deployed asset source is
[`a9927bee71c35e61467680533145c642ed28c4d3`](https://github.com/kwatra/obu-jtt808/commit/a9927bee71c35e61467680533145c642ed28c4d3).
It was pushed to `main`; all 23 changed files in that commit were read back
through GitHub's `ref=main` contents API and matched the committed bytes.

The live dashboard is <https://13.234.212.151/> with the existing authentication.
The API reported `preview=false`, external map tiles enabled, and seven retained
terminal identities. Only `index.html`, `dashboard.css`, and `dashboard.js` were
overlaid. Backend Python, Leaflet, configuration, registry, authentication,
Caddy, schema, and previously retained database rows were preserved.

| Item | Observed value |
|---|---|
| AWS target | Account `048364544825`, `ap-south-1`, `obu-jtt808-pilot`, `13.234.212.151` |
| Active release | `/opt/obu-jtt808/releases/live-a9927bee71c35e61467680533145c642ed28c4d3-20260905T173413Z` |
| Manifest SHA-256 | `255f23d7542efece05f7591c56a7b7c6068a592cb5490a920dca6ff1e57e2751` |
| Previous release / rollback target | `/opt/obu-jtt808/releases/live-51fe4bd20950a3048131eb133887a46fc5a4bd98-20260905T143914Z` |
| Encrypted backup and rollback directory | `/var/backups/obu-jtt808/live-dashboard-a9927bee71c3-20260905T173413Z` |
| Preserved annotated deployed-marker SHA-256 | `dc9e3e5224d6ff7aeee2d009c9fc4f8a807f30d389648edd511bd6edd7b8e457` |
| Served HTML SHA-256 | `1569925354094ddbf05e685a9fc3ba1584a42f1808feb6bd8a7530e76242d255` |
| Served CSS SHA-256 | `95f36fd4f03fd33d062986e7e8b2059ead1c85ab9cbf7d92fcc3e82838964960` |
| Served JavaScript SHA-256 | `1c55f658ee37e6e1583b4a1618b5569132fb66c5d4cc80e374f751768b72aeff` |
| Retained counts after activation | 19,406 raw frames; 19,406 messages; 12,708 accepted arrivals; 9,936 locations; one migration |

The earlier `d17933c5` handoff identity was stale: live inspection established
`51fe4bd` as the actual prior release, including matching asset hashes. Its ten
backend Python files matched the new source after line-ending normalization.
The first guarded inspection stopped on that discrepancy without changing the
application; deployment used the subsequently observed and approved baseline.

Online SQLite and protected-file backups were encrypted, decrypted for byte/
integrity comparison, and retained root-only on the VM. Keys remain on that VM;
this is not off-host disaster recovery. The previous immutable release and
`rollback.sh` remain available. The activation rollback timer was disarmed after
finalization. Temporary controller SSH was removed, every local restoration
watchdog acknowledged retirement, and the original firewall was restored:
original SSH rule/console alias, public authenticated 443, unchanged seven-source
6807 allow-list, and no public 80/9108/9110. External HTTPS returned 401 without
credentials using a verified TLS connection.

The service was ready after restart. No frames arrived during the 120-second
post-restart observation; the last accepted frame remained
`2026-09-05T09:31:29.690+00:00` (15:01 IST). **Ingest continuity remains unverified
in this explicitly approved quiet-fleet window.** No physical OBU or regulatory
destination was changed.

The existing short core/browser checks passed against the committed assets;
the downloaded served assets also passed the broad real-Leaflet harness.
Remaining test-evidence work was deliberately nonblocking: focused fixture
receipt ordering, rejected-fetch/deadline coverage, documentation of test stubs,
and an intermittent CDP timeout whose cause was not established. The separate
Dashboard follow-up fixes thread owns those corrections; a later test/docs-only
commit does not change the deployed asset identity above.

> **Start with the [5 September 2026 resume checkpoint](#resume-checkpoint-5-september-2026).**
> The original update date and older release notes are retained as history.
> Where they disagree, the dated checkpoint below is the latest recorded state,
> not permission to skip a fresh live readback.

Last updated: 2 September 2026.

This is the starting point for a new machine or Codex task. The canonical
private repository is <https://github.com/kwatra/obu-jtt808>. Read `AGENTS.md`
and then the documents in its mandated order before changing or deploying
anything.

## Resume checkpoint: 5 September 2026

The operator accepted the Playback-window correction in this conversation at
18:34 IST on 5 September 2026 and requested a clean handoff. No further viewport
fix is pending. This records the completed deployment, not a new deployment or
authorization to mutate AWS, IAM, a registry, a database, or an OBU.

### Source and user-visible contract

Latest deployed runtime source:
[`d17933c5a35e0c5968835abdc04daaa8b47d612f`](https://github.com/kwatra/obu-jtt808/commit/d17933c5a35e0c5968835abdc04daaa8b47d612f).
It was fast-forward published to `main`; every one of its eight changed files
was fetched/read and blob-compared against both `origin/main` and GitHub's
contents API at `ref=main`. A later documentation-only commit does not change
this deployed runtime identity. Runtime changes were only `dashboard.js` and
the explanatory `index.html` text.

Live starts with Last 24 hours. Both modes use the **same fitted Playback
viewport**, including center, effective zoom and visible bounds. Clicking either
mode restores that reference after manual pan/zoom. Explicit history filters,
pages and playback-range edits recalculate it; ordinary Live polling does not
move it. Live markers use the latest accepted report only when that report has
a valid fix; they never substitute an older fix or historical interpolation.
Missing/invalid latest fixes do not prevent historical range
fitting. The prior "retain arbitrary manual zoom on a mode switch" and
"recenter on latest bus positions" contracts are superseded.

Source anchors:
[`setMapMode`](https://github.com/kwatra/obu-jtt808/blob/d17933c5a35e0c5968835abdc04daaa8b47d612f/jtt808_server/dashboard_assets/dashboard.js#L599-L611),
[`fitPlaybackRange` / `restorePlaybackViewport`](https://github.com/kwatra/obu-jtt808/blob/d17933c5a35e0c5968835abdc04daaa8b47d612f/jtt808_server/dashboard_assets/dashboard.js#L860-L902).
The full current contract is
[Playback-reference viewport correction](server.md#playback-reference-viewport-correction-5-september-2026).
Stable Bus labels, selected terminals, IST/body-clock correction, inline activity
dots, liveness sorting, route segmentation, concurrent playback, invalid-fix
handling, single-flight polling and disclosure defaults remain covered.

### Exact deployed identity and rollback

| Item | Recorded value |
|---|---|
| Active release | `/opt/obu-jtt808/releases/live-d17933c5a35e0c5968835abdc04daaa8b47d612f-20260905T125339Z` |
| Manifest | `.live-dashboard-manifest.json` in that release |
| Manifest SHA-256 | `911b605e9fba32a3fdc42cb1fa9b9293ce7eaf7c3583965d84f5b883858953e9` |
| Exact previous/rollback release | `/opt/obu-jtt808/releases/live-bf06c0366665869331348324ac384b2c403b08c5-20260905T123342Z` |
| Fresh final backup directory | `/var/backups/obu-jtt808/live-dashboard-d17933c5a35e-20260905T125339Z` |
| Rollback script | `rollback.sh` inside that backup directory, root-owned mode `0700` |
| Preserved `/etc/obu-jtt808/deployed-commit` SHA-256 | `dc9e3e5224d6ff7aeee2d009c9fc4f8a807f30d389648edd511bd6edd7b8e457` |

This was an **asset overlay**, not a whole-repository reinstall. The inherited
`deployed-commit` file is annotated and was deliberately preserved verbatim;
it is not the current dashboard-asset commit. Read the active symlink, manifest
chain and served hashes together. Do not overwrite that marker merely to make
it equal the latest Git SHA.

The final backup used SQLite's online backup API, AES-256-CBC with PBKDF2
(200,000 iterations), a fresh root-only `0600` key in a root-only `0700`
directory, decrypted byte equality, SQLite integrity/count checks, and a
decrypted protected-file archive with complete membership/digest/mode/owner
checks. All previously retained rows were compared read-only with `EXCEPT`;
none changed or disappeared. Schema and all 16 protected files' hashes,
ownership and modes were unchanged. Key/config/registry/database contents were
not exported. The final rollback script was syntax-checked and targets the
exact prior release above; it was not needed for the final successful release.
The backup and key remain on the same VM: this is not off-host disaster recovery.

### Served assets and real-browser evidence

| Served asset | SHA-256 |
|---|---|
| `dashboard.js` | `8385fe0647a5c4969ece326df6c999dd98c79b29b925a88f31cee7fc01987bc5` |
| `index.html` | `56fa55d4933614ad932a06a688bc54fc541c0a0064303336ab896c4b1d895e19` |
| `dashboard.css` (unchanged) | `805490185cecdd39f9698615348588917653199ea6bbcb4f9fbfd414c2f21a45` |
| `leaflet.js` (inherited bytes) | `3104b526504d0d61fd3099a4521e87f732ccc3174dec54e08de6ba8bde3e15ff` |
| `leaflet.css` (inherited bytes) | `a7837102824184820dfa198d1ebcd109ff6d0ff9a2672a074b9a1b4d147d04c6` |

The two changed runtime files were packaged from committed blobs with
`git -c core.autocrlf=false -c core.eol=lf archive` and matched `main` exactly.
Inherited Leaflet files have **CRLF-only differences** from Git's LF blobs.
The first attempt safely rolled back when the additional vendor hash check
found this. Before retry, normalized byte equality and exact prior-release
file/served hashes were both established. Vendor runtime files were not changed,
and the real browser consumed their exact served bytes, not normalized copies.
Do not mistake this known difference for permission to ignore any other mismatch.

All three committed JavaScript harnesses ran against downloaded **static assets
only**. `dashboard_viewport_browser.js` used real Edge `152.0.4191.53` and Leaflet
`1.9.4`; all 14 scenarios matched the independent Playback fit in zoom, center
and all four bounds, with zero browser errors. Cases include initial Last 24
hours, repeated mode switches, one-hour -> 24-hour changes, manual inspection,
Live updates, invalid latest reports, and narrowed ranges. No live API payload
or dashboard credential was downloaded. Reload a previously open browser page
after an asset release: API polling does not replace already-loaded JavaScript.

Local results for the deployed source:

```powershell
node --check jtt808_server\dashboard_assets\dashboard.js
python -m unittest tests.test_dashboard tests.test_bus_status tests.test_dashboard_live tests.test_dashboard_zoom tests.test_dashboard_viewport_browser -v
python -m unittest discover -s tests -v
git diff --check
```

Syntax/whitespace passed; focused suite: **32 passed**; full suite: **75 run,
74 passed, one expected historical-capture skip**. The new real-browser test
requires Node.js 22+ and installed Edge/Chrome, or `JTT808_TEST_BROWSER` pointing
to a Chromium executable. It uses built-ins, synthetic data and loopback HTTP;
no npm install or browser download is required. Browser absence is a skip,
not real-browser coverage. The affected older viewport expectations were updated
for the explicit full-window contract, not silently weakened to obtain a pass.

### Final cloud/network and ingestion observations

AWS profile `obu-pilot` was available in this execution environment and verified
as account `048364544825`, Region `ap-south-1`, instance `obu-jtt808-pilot`,
static IP `13.234.212.151`. The older "profile absent" statement below describes
the earlier environment only. A new machine must authenticate and verify its
own identity; never copy credentials through Git or chat.

Final complete public firewall, restored at **12:56:56 UTC on 5 September 2026**:

| TCP port | Sources |
|---|---|
| 22 | `49.207.196.235/32` plus `lightsail-connect` |
| 443 | `0.0.0.0/0` |
| 6807 | `106.194.104.5/32`, `106.210.35.120/32`, `223.228.215.143/32`, `223.237.28.136/32`, `223.237.28.90/32`, `223.237.8.91/32`, `49.207.195.160/32` |

There were no IPv6 rules or other public-port rules. Public probes from the
controller found 22/80/9108/9110 blocked and HTTPS 443 returning `401` over
verified TLS 1.3. On the VM, 9108 and 9110 were loopback-only; `obu-jtt808` and
`caddy` were active with zero automatic restarts and `/readyz` reported database
open/plain listener ready. These are dated observations, not a current health
claim for the next agent.

Only temporary controller `49.207.195.160/32` SSH access was added. Final
open/close operations were `29d449c3-792a-4933-b85c-e740593ca572` and
`b5661f6f-d92c-4df8-9780-231ce2799ae1`, both terminal `Succeeded`.
The earlier rolled-back attempt used `318a5b63-ca49-4ce8-a7e3-ca571f39fddf` /
`d4d9618c-dea2-4ae7-a804-f8f5ea76989b`, also `Succeeded`, restored at 12:52:12 UTC.
Each independent local 12-minute restoration watchdog was stopped only after
exact firewall readback and external SSH closure. No temporary SSH access or
watchdog remains from this work. Strict host checking used the pinned ED25519
fingerprint `SHA256:QhEU3VH5/zeZwz7BmdZvE3VfRjdkddWpX4LlLUw7yy8`.

**Ingest continuity remains unverified:** no approved bus traffic was present
before or after the final 120-second observation window. Counts stayed at
19,406 raw frames, 19,406 messages, 12,708 accepted frames, 9,936 locations and
one migration; last received/accepted timestamp was `2026-09-05T09:31:29.690Z`.
No inference was made about bus power, parking, network state or firmware.
The quiet-window dashboard-only deployment was explicitly authorized with this
limitation; that exception is not blanket authorization for future releases.
Regulatory/state portal continuity was not independently observed, and no
regulatory destination or OBU configuration was touched.

### Where to resume safely

1. Fetch and inspect `main` in an isolated clean worktree; preserve unrelated
   worktrees/user changes. Read `AGENTS.md` and its mandatory document sequence.
   This handoff requires no source change or redeployment just to resume.
2. Use the pinned code and current viewport contract above, not older recentering
   or manual-zoom-retention descriptions. Run the focused suite for dashboard
   work and require a real-browser result for viewport changes.
3. For an authorized live check, read back AWS identity, complete firewall,
   release/manifest/served hashes and management health. When bus traffic
   resumes, establish fresh approved-fleet accepted/raw growth using sanitized
   on-VM aggregates; UI acceptance is not ingest or regulatory evidence.
4. Never use the generic `provision.ps1` for this live pilot. Any approved
   follow-up must use a reviewed surgical overlay, fresh encrypted backup,
   exact rollback and guarded firewall restoration, without touching ingest
   configuration, registry/auth, schema or regulatory destinations.
5. A narrow approved SSH `/32` maintenance window used an independent **local**
   controller watchdog. A future **global TCP6807 discovery opening** is a
   different action: it requires explicit approval and an independent
   always-on **cloud-side AWS restoration watchdog** before opening. A local
   process or operator timer is not a substitute. No such opening is authorized
   by this checkpoint.

Detailed non-secret evidence is retained locally at
`deploy\aws\.state\playback-window\final-evidence-d17933c5a35e0c5968835abdc04daaa8b47d612f.json`
(SHA-256 `db9aac3aa3b2047c8c4927298a1709b6ab2914bb8d2b91c9dee0a0b0d52faa5b`).
That ignored artifact and its controller scripts are **not in a fresh clone**.
The on-VM root-only recipe/spec is under
`/var/backups/obu-jtt808/controller-d17933c5a35e/`; the final backup directory
contains its state, manifest references and protected verification records.
Read/review existing recipes under approved access, but never blindly rerun
their pinned release assumptions. Do not commit these generated state files,
protected archives or keys. The essential sanitized facts needed to resume are
recorded here so a new agent does not depend on another agent's chat history.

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

</details>
