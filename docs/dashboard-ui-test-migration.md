# Dashboard UI regression migration

The approved frontend replaces the application HTML, CSS and JavaScript rather
than adapting the previous implementation. The comparison baseline is
`51fe4bd20950a3048131eb133887a46fc5a4bd98`. The Python API, ingestion service,
protocol, storage and vendored Leaflet are not part of this rewrite.

Ten existing test methods depended on the former presentation or JavaScript
globals. Their original method names remain discoverable. The table below
records the migration, including behavior that must not disappear along with
an obsolete helper. It is a coverage map, not evidence of an AWS deployment.

| Existing test method | Former implementation dependency | Migrated responsibility |
| --- | --- | --- |
| `test_dashboard.DashboardHttpTests.test_dashboard_and_api_have_security_headers_and_no_cors` | Old title, controls, disclosure markup and helper names | Serve the actual new asset, required controls, initially closed secondary details, same CSP, DENY framing and no CORS. Existing dashboard count, sanitized event page and no-store assertions remain. |
| `test_dashboard.DashboardJavaScriptTests.test_checkbox_controls_queries_refresh_race_and_24_hour_initialization` | Inline checkbox list, old query and refresh globals | Dedicated `dashboard_controls.js queries` scenario: real controller handlers, default 24 hours, IST in UTC/Kolkata/New York, subset/all semantics, page reset, independently scoped logs, custom/all windows and latest selection intent after a delayed response. |
| `test_dashboard.DashboardJavaScriptTests.test_bus_labels_concurrent_playback_timeline_and_range_helpers` | Old track/map helpers and five decorative tick labels | Actual complete-inventory label assignment and `HistoryTrack`: concurrent bus positions, reported speed, inclusive selected points, GPS-ordered observation instants, held gaps, separate route segments and both range-handle crossing directions. |
| `test_bus_status.BusStatusAssetTests.test_bus_card_follows_map_and_is_expanded_without_opening_other_cards` | Ten disclosures with map and bus table open in a fixed order | The map and bus rail are outside disclosures/dialogs; secondary views are initially closed and report/diagnostic drill-downs exist. |
| `test_bus_status.BusStatusAssetTests.test_bus_table_labels_age_timer_missing_data_warnings_and_safe_text` | Table cells, old age formatter and ping-node inventory | Dedicated `dashboard_controls.js bus-status` scenario: stable inventory labels, monotonic ages, missing/future times, coordinates, stale/skew flags, rejected/invalid latest report, escaped rejection text, report drill-down and empty-state cleanup. |
| `test_dashboard_live.LiveDashboardJavaScriptTests.test_live_boundary_updates_polling_sorting_and_playback_dom` | Legacy live globals and marker/row stubs | Dedicated live harness: contact boundaries and validity, sorting, local clock updates, polling, current-versus-replay state, stable markers, selected identities and request/error handling. |
| `test_dashboard_zoom.DashboardZoomTests.test_effective_zoom_through_mode_transitions_and_pending_polls` | Old zoom state and viewport revision fields | Dedicated transition harness: shared reference restoration, manual inspection, explicit range changes, pending responses and current/neutral fallback. |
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
stubs. The focused viewport runner's Python test enables a 500ms delay before
the fixture receives each dashboard request, while retaining all 23 exact fits.

The three named control scenarios execute independently. The legacy live,
zoom and viewport entry points also have separate responsibilities; they are
not aliases for the new omnibus integration test.
`tests/test_dashboard_rewrite.py` additionally retains the independent core
checks in UTC/Los Angeles/Tokyo and the 23 real-Leaflet viewport scenarios.
`tests/test_dashboard_rewrite_http.py` exercises the real Python HTTP privacy
boundary. Synthetic fixtures never require the running approval preview.

The approved layout has a visible bus rail beside the map, not ten stacked
cards. Protocol details move into report and diagnostic dialogs; they are not
removed. Ages use spaced, compact units and explicit "ahead of server" text.
The replay control has labelled endpoints and actual observation instants,
not five uniformly spaced decorative labels. Empty-history fitting remains
available to restore a valid current-position fallback or the neutral view.
History is explicitly refreshed; contact polls must not replace an inspected
page, animation, selected range or manually inspected viewport.

Migration exposed one interaction regression rather than an obsolete
assertion: a dragged range handle stopped at the opposite endpoint instead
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

The follow-up adds bounded failure diagnostics: execution stage, recent CDP
commands and lifecycle events, fixture HTTP paths, network requests and browser
exit state. Three consecutive broad-browser runs with these diagnostics each
completed all 23 viewport scenarios without reproducing the timeout. The cause
therefore remains unresolved; passing reruns are not evidence it was fixed.
The existing 15-second CDP deadline and behavioral assertions remain unchanged.

## Reproduction

Run the migrated contracts and additional independent checks together:

```powershell
python -m unittest tests.test_dashboard tests.test_bus_status tests.test_dashboard_live tests.test_dashboard_zoom tests.test_dashboard_viewport_browser tests.test_dashboard_ux tests.test_dashboard_rewrite tests.test_dashboard_rewrite_http -v
python -m unittest discover -s tests -v
```

Real-browser checks require an installed Chromium-family browser and Node.js;
`JTT808_TEST_BROWSER` can select the executable. A release run must record
whether these checks actually ran, not treat an unavailable browser as proof
of map correctness. The separately supplied historical capture is expected
to skip when `JTT808_REFERENCE_CAPTURE_DIR` is unset.
