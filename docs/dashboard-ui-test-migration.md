# Dashboard UI regression migration

## Active-only playback fitting

Playback now defaults to **Fit only active buses**, using a trailing ten-minute
corrected-GPS movement window. Existing full-range geometry cases explicitly
uncheck it in `dashboard_dom_support.js`, `dashboard_unit_support.js` and the
shared `preset24` browser preload. They retain every original geometry
assertion and tolerance. The actual-default harness leaves it checked, and
the unit helper exposes `fitActive: true` for dedicated camera cases.

`python -m unittest tests.test_dashboard_active_fit -v` runs new controller
coverage in three timezones and an independent real-Chromium/Leaflet harness
at desktop and mobile widths. It checks the native checked default,
keyboard/touch checkbox activation, exact zoom/center/four bounds, immediate
seeking, overlapping activity, expiration, empty-camera preservation,
unchecked/Live compatibility, polling, selection, buffered reports,
period/trim bounds and animation throttling. Fixtures are synthetic and
external requests are rejected; no AWS or vehicle data is used.

## Activity-default migration

The requested **Last active >3bus** default intentionally supersedes the
24-hour *initialization* assertions in the historical coverage description
below. Existing time-window, fitting and race cases still test their original
24-hour scenarios by selecting that preset explicitly before startup.
No scenario, method, geometric tolerance or non-default assertion was removed
or relaxed. The API's omitted-bound default remains configured/unchanged.

Exact migrated bootstrap/fixture paths:

- `tests/dashboard_dom_support.js`: explicitly sets the old temporal/control
  fixtures to 24h before initialization; existing per-case overrides remain.
- `tests/dashboard_unit_support.js`: same explicit 24h fixture bootstrap,
  with `actualDefault: true` reserved for the new real-default controller tests.
- `tests/dashboard_activity_fixture.js` (new): shared synthetic activity fields
  from each existing fixture's own reports, plus `preset24` preloading.
  This is test-only data, never a frontend fallback.
- `tests/dashboard_rewrite_browser.js`, `tests/dashboard_viewport_browser.js`,
  and `tests/dashboard_report_window_browser.js`: explicit 24h preloads;
  the first two include activity in their synthetic HTTP fixtures.
- `tests/dashboard_report_window_fixture.js`: includes the synthetic activity
  contract for both its native-browser and controlled-handle tests.
- `tests/test_dashboard.py`: its existing HTTP asset/default assertion now
  requires the exact selected **Last active >3bus** option. All other assertions
  in that method are retained.

The broad 27 and focused 23 real-Leaflet viewport cases, `1e-8`-degree
tolerances, and eight existing custom-window cases remain intact. Their fixture
activity is not a test of SQLite aggregation.

New coverage in `tests/test_dashboard_activity.py` is deliberately separate:
seven backend methods cover distinct 0/1/2/3/4 counts, duplicates, invalid
fixes/speeds/times, rejected contact, exact boundaries, selection/none, quiet
gaps, latest runs, no match, >200/45-day-old history, pagination independence,
31-day clamping, offset/buffered clocks, output truncation, safe fields and
query-only access. One controller method runs `tests/dashboard_activity.js`
without the migrated 24h default or an automatic activity fixture: genuine
active3 bootstrap, missing-activity errors, frozen polling/paging/custom drafts,
Update history, trim/reset/cache behavior, empty selection/no match, and rapid
latest-intent filter changes under the existing single-flight 15-second deadline.

The ninth method starts the **actual `DashboardServer` over synthetic SQLite**
and runs `tests/dashboard_activity_browser.js` through installed Chromium/CDP.
It verifies actual HTML/startup/default/API integration, exact labels/counts,
receive-versus-buffered-GPS differences, real CSS colors, transparent selected
fill, strip/handle time-domain alignment within one pixel, desktop pointer and
mobile-emulated touch inspection, keyboard counts, trim/reset, no-match Live
independence, no page overflow, no browser/CSP errors and no external requests.
This is stronger than a fixture-only HTTP test, but remains synthetic and is
not physical-phone, Safari/Firefox, live-ingest or deployment evidence.

```powershell
python -m unittest tests.test_dashboard_activity -v
node tests\dashboard_activity.js jtt808_server\dashboard_assets
python -m unittest discover -s tests -v
```

The actual-server browser runner is normally launched by that Python wrapper,
which seeds and closes the synthetic server/database. Its CLI is
`node tests\dashboard_activity_browser.js "<CHROMIUM_EXECUTABLE>" "<SYNTHETIC_LOOPBACK_URL>/"`;
do not point it at a live dashboard or the approval preview. All four browser
runners use installed Edge/Chrome (or `JTT808_TEST_BROWSER`) and Node.js 22+
with built-ins only: no new dependency, npm install or browser download.

## Current regression contract

This is a test coverage map, not deployment evidence. Use
[the current operator reference](server.md#operator-dashboard) for behavior and
[the handoff](handoff.md#current-state) for dated runtime/firewall verification.
The frontend contract includes:

- inline checkboxes on every observed card; unchecked cards remain below checked
  cards; five sorts in both directions within each partition; Select all and
  Deselect all above the list; none empties maps/replay/reports/events without
  hiding the inventory;
- immediate Report window presets, custom IST bounds via Apply or Fit, default
  windowed per-bus replay independent of report-page limits/cursors, explicit
  labelled all-time override reset by applying a period, and inclusive GPS-time
  clipping inside `HistoryTrack`;
- only selected period/trim observations as fit anchors, shared complete
  Live/Playback geometry, and unchanged viewport plus a visible no-fit notice
  when no anchors qualify; latest-only/outside-range references never widen it;
- latest accepted Live positions versus honest replay reference positions,
  no invented fixes/routes, Play disabled for empty periods, frozen history/replay
  during contact polls, single-flight fetches and explicit retained-data errors.

The Python API additions are tested separately: optional `fleet=all` supplies
`observed_buses` while selected fields retain their scope; optional
`playback=window|all` returns each selected bus's newest
`min(200, JTT808_DASHBOARD_MAX_LOCATIONS)` reports, at most 50 buses. These are
read-only additions, not changes to ingestion, protocol, schema or raw retention.

## Historical rewrite migration

The 5 September rewrite replaced application HTML, CSS and JavaScript rather
than adapting the previous implementation. Its comparison baseline was
`51fe4bd20950a3048131eb133887a46fc5a4bd98`; Python API and vendored Leaflet were
outside that original rewrite. Subsequent 6 September per-bus/fleet API additions
must not be described as part of an assets-only release.

Ten existing test methods depended on the former presentation or JavaScript
globals. Their original method names remain discoverable. The table below
records the migration, including behavior that must not disappear along with
an obsolete helper. It is a coverage map, not evidence of an AWS deployment.

| Existing test method | Former implementation dependency | Migrated responsibility |
| --- | --- | --- |
| `test_dashboard.DashboardHttpTests.test_dashboard_and_api_have_security_headers_and_no_cors` | Old title, controls, disclosure markup and helper names | Serve the actual new asset, required controls, initially closed secondary details, same CSP, DENY framing and no CORS. Existing dashboard count, sanitized event page and no-store assertions remain. |
| `test_dashboard.DashboardJavaScriptTests.test_checkbox_controls_queries_refresh_race_and_24_hour_initialization` | Inline checkbox list, old query and refresh globals | Dedicated `dashboard_controls.js queries` scenario: real controller handlers, explicit 24-hour fixture, IST in UTC/Kolkata/New York, subset/all semantics, page reset, independently scoped logs, custom/all windows and latest selection intent after a delayed response. Current default startup is covered separately by the activity suite. |
| `test_dashboard.DashboardJavaScriptTests.test_bus_labels_concurrent_playback_timeline_and_range_helpers` | Old track/map helpers and five decorative tick labels | Actual complete-inventory label assignment and `HistoryTrack`: concurrent bus positions, reported speed, inclusive selected points, GPS-ordered observation instants, held gaps, separate route segments and both range-handle crossing directions. |
| `test_bus_status.BusStatusAssetTests.test_bus_card_follows_map_and_is_expanded_without_opening_other_cards` | Ten disclosures with map and bus table open in a fixed order | The map and bus rail are outside disclosures/dialogs; secondary views are initially closed and report/diagnostic drill-downs exist. |
| `test_bus_status.BusStatusAssetTests.test_bus_table_labels_age_timer_missing_data_warnings_and_safe_text` | Table cells, old age formatter and ping-node inventory | Dedicated `dashboard_controls.js bus-status` scenario: inventory-derived labels stable under selection/sorting, monotonic ages, missing/future times, coordinates, stale/skew flags, rejected/invalid latest report, escaped rejection text, report drill-down and empty-state cleanup. |
| `test_dashboard_live.LiveDashboardJavaScriptTests.test_live_boundary_updates_polling_sorting_and_playback_dom` | Legacy live globals and marker/row stubs | Dedicated live harness: contact boundaries and validity, sorting, local clock updates, polling, current-versus-replay state, stable markers, selected identities and request/error handling. |
| `test_dashboard_zoom.DashboardZoomTests.test_effective_zoom_through_mode_transitions_and_pending_polls` | Old zoom state and viewport revision fields | Dedicated transition harness: shared reference restoration, manual inspection, explicit range changes, pending responses and unchanged empty-period views. |
| `test_dashboard_viewport_browser.DashboardViewportBrowserTests.test_live_viewport_matches_real_leaflet_playback_fit` | Old DOM IDs and browser initialization globals | Dedicated real-Chromium/Leaflet harness: compare center, effective zoom and all geographic bounds against an independent fit at the same pixel dimensions. |
| `test_dashboard_ux.DashboardUsabilityTests.test_combined_dashboard_controls_have_unique_ids` | Former controls and preview/accessibility IDs | Unique new controls, accessible skip target/map region, default automatic refresh, explicit synthetic notice and distinct dialogs. |
| `test_dashboard_ux.DashboardUsabilityTests.test_refresh_range_validation_and_playback_controls` | Old refresh/range globals and advanced-panel link | Dedicated `dashboard_controls.js usability` scenario: 30-second polling and pause, uninterrupted replay, invalid custom ranges without a request, IST submission, labelled range handles, trim/reset/fit, empty history and diagnostics access. |

## Test layers and intentional presentation changes

`tests/dashboard_dom_support.js` supplies a minimal DOM, controlled clock/timers,
fake fetch responses and a map-scene stub for isolated controller assertions.
Its ID lookup rejects IDs absent from the real HTML; it does not install
compatibility controls or retired application globals. The `queries` and
`usability` scenarios in `tests/dashboard_controls.js` additionally call
`stubSnapshots()`, replacing the entire `OperatorConsole.accept` operation with
recording. They exercise request/control handling, not snapshot acceptance or
end-to-end rendering. The bus-status scenario instead invokes the real
render/report methods against the minimal DOM.

`tests/dashboard_unit_support.js` reuses that DOM but runs the actual controller,
snapshot acceptance and map-scene implementation with fake Leaflet geometry,
controlled timers and fake fetch. Its deadline spy delegates to the native
`AbortSignal.timeout`; live tests reject fetch promises with network and abort
errors and assert loading cleanup, retained data and subsequent poll recovery.
These are controlled transport-failure tests, not real network failures or a
wall-clock wait for a 15-second timeout. Real map checks use installed Chromium,
the actual vendored Leaflet and synthetic HTTP responses, not these DOM/map
stubs. The focused viewport runner's Python test adds 500 ms before each
dashboard request reaches the fixture's handler/accounting, while retaining all
23 exact viewport cases. Held-response race checks wait for actual fixture
receipt, not merely browser-side busy state. Its direct Node entry point also
runs normally with no injected receipt delay.

The three named control scenarios execute independently. The legacy live,
zoom and viewport entry points also have separate responsibilities; they are
not aliases for the new omnibus integration test.
The counts below distinguish browser scenarios from unittest method counts;
dated execution results belong in [the handoff](handoff.md#current-state).

Deployment recipe guards are separate from dashboard behavior coverage.
The [tracked deployment guide](dashboard-deployment.md) lists local/mock
commands for configuration, packaging, SSH watchdogs and release safety;
those tests do not open ports, execute SSH or prove an AWS rollout.
`python -m unittest tests.test_doc_links -v` covers the portable offline
Markdown helper; `node tools\check_doc_links.js` checks the current repository's
inline local file/heading links. External, reference-style and HTML links
remain outside that checker's scope.

`tests/test_dashboard_rewrite.py` is configured to execute independent core checks in
UTC/Los Angeles/Tokyo and the **27 broad real-Leaflet viewport cases**, four of
which now assert exact unchanged empty-period views rather than retired
fallback fits. `tests/test_dashboard_viewport_browser.py` is configured for the separate
**23 focused cases** with 500 ms receipt delay, also including four unchanged
empty views. Fit assertions compare exact zoom plus center/all four bounds
within `1e-8` degrees against an independent Leaflet map at identical pixel
dimensions. Empty cases compare the full pre-action view and visible notice.
Neither scenario counts nor geometry tolerances were relaxed. Obsolete
latest-position/neutral-fit oracle branches are not current expected behavior.

Bus-label stability is limited to selection/sorting over the same full inventory.
`OperatorConsole.accept` derives ordinals from all sorted terminal IDs; a newly
observed earlier ID can renumber an existing Bus 4 to Bus 5. The broad browser
suite explicitly covers that change. Labels are not permanent vehicle identities.

`tests/test_dashboard_rewrite_http.py` exercises the real Python HTTP privacy
boundary. `test_dashboard_per_bus_replay.py` checks per-bus bounds, report-page
independence, explicit windows and the 50-bus ceiling;
`test_dashboard_fleet_inventory.py` checks full/selected scopes, sanitization,
read-only access and one inventory read per snapshot.
`test_dashboard_selection.py`, `test_dashboard_fit_period.py` and
`test_dashboard_playback_period.py` retain separate controller regressions for
selection, period/trim fitting, delayed manual inspection, buffered old/future
GPS times, inclusive boundaries and empty replay.

The real-browser runners serve their own synthetic JSON over loopback HTTP,
not the real SQLite API and not the running approval preview. Normal geometry
fixtures contain four terminal IDs, seven segment observations plus one
singleton usable fix and an invalid zero-coordinate report. Variants include
no history with latest positions, no history/no latest, an empty inventory,
one singleton and an older distant replay outlier. These deliberately controlled
payloads test frontend handling; backend query/privacy tests establish actual
API semantics. Chromium loads actual vendored Leaflet under a no-external-tiles
CSP. Synthetic static-asset testing exports no live API payloads or credentials.

The approved layout has a visible bus rail beside the map, not ten stacked
cards. Protocol details move into report and diagnostic dialogs; they are not
removed. Ages use spaced, compact units and explicit "ahead of server" text.
The replay control has labelled endpoints and actual observation instants,
not five uniformly spaced decorative labels. Empty periods preserve the existing
viewport and explain why no fit occurred; an initial neutral map is not a
successful fit. Older reference markers are inspection-only, never fallback
fit anchors. History is explicitly refreshed; contact polls must not replace an inspected
page, animation, selected range or manually inspected viewport.

The historical migration exposed one interaction regression rather than an
obsolete assertion: a dragged range handle stopped at the opposite endpoint instead
of moving that endpoint when crossing it. The range input handler in
`jtt808_server/dashboard_assets/dashboard.js` now preserves the established
crossing behavior. The original exact endpoint expectations remain:
start crossing yields `(2, 2)` and end crossing yields `(1, 1)`. This is a
bounded control fix, not a change to the approved visual design.

## Unresolved browser-harness observation

The frozen `a9927bee71c35e61467680533145c642ed28c4d3` audit reported one
`CDP timeout: Runtime.evaluate` in the broad browser test, followed by a passing
isolated rerun. Its empty dashboard-request and viewport-checkpoint arrays do
not establish whether navigation or asset loading had completed. No application
defect or specific browser/host cause was established.

The historical follow-up added bounded failure diagnostics: execution stage,
recent CDP commands and lifecycle events, fixture HTTP paths, network requests
and browser exit state. Three consecutive broad-browser runs at that checkpoint
each completed the then-current 23 viewport scenarios without reproducing the
timeout. The cause therefore remains unresolved; passing reruns are not evidence it was fixed.
The existing 15-second CDP deadline and behavioral assertions remain unchanged.

## Reproduction

The custom report-window track adds eight independent cases in
`tests/test_dashboard_report_window.py`; existing methods remain unchanged.
Seven controlled cases cover last-contact timestamp validity, unchecked-bus
landmarks, millisecond IST synchronization, crossing, initialization, frozen
drafts during polls, the 31-day limit and exact Apply bounds. The eighth runs
`dashboard_report_window_browser.js` with real Chromium: desktop mouse and
mobile-emulated touch, coincident native handles, keyboard tab/step behavior,
polling during dragging, no draft requests and exact inclusive application.
Its fixtures are synthetic and make no external requests. This is not evidence
of Safari/Firefox or physical-phone behavior.

```powershell
python -m unittest tests.test_dashboard_report_window -v
```

Run the migrated contracts and additional independent checks together:

```powershell
python -m unittest tests.test_dashboard tests.test_bus_status tests.test_dashboard_live tests.test_dashboard_zoom tests.test_dashboard_viewport_browser tests.test_dashboard_ux tests.test_dashboard_rewrite tests.test_dashboard_rewrite_http -v
python -m unittest tests.test_dashboard_selection tests.test_dashboard_fleet_inventory tests.test_dashboard_per_bus_replay tests.test_dashboard_fit_period tests.test_dashboard_playback_period -v
python -m unittest discover -s tests -v
```

For direct focused real-browser comparisons with normal and delayed receipt:

```powershell
node tests\dashboard_viewport_browser.js jtt808_server\dashboard_assets "<CHROMIUM_EXECUTABLE>"
node tests\dashboard_viewport_browser.js jtt808_server\dashboard_assets "<CHROMIUM_EXECUTABLE>" 500
```

The asset-directory argument may instead reference downloaded **static assets
only** to validate served bytes against synthetic data. That is not a live API,
ingest or regulatory test. No npm install, browser download, AWS access or preview
server is required. Browser profiles are created under the working directory
and cleaned up by the runners.

Real-browser checks require an installed Chromium-family browser and Node.js 22+;
`JTT808_TEST_BROWSER` can select the executable. A release run must record
whether these checks actually ran, not treat an unavailable browser as proof
of map correctness. The separately supplied historical capture is expected
to skip when `JTT808_REFERENCE_CAPTURE_DIR` is unset.

For visual local approval, separately use
`python -m tools.preview_dashboard --port 9111 --map-tiles` and verify real
basemap rendering/attribution. That approved synthetic-review preference does
not change the preview/server defaults or the automated fixtures: external
tiles remain off unless explicitly enabled. Tile requests disclose browser IP
and map area; live/production disclosure needs its own approval.
