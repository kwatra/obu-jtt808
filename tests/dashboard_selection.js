"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {dashboardHarness} = require("./dashboard_unit_support");
const assets = path.resolve(process.argv[2]);
const now = Date.parse("2026-09-05T12:00:00Z");
const iso = seconds => new Date(now + seconds * 1000).toISOString();
const ids = ["000000000001", "000000000002", "000000000003", "000000000004", "000000000005"];
const point = (terminal_id, seconds, latitude, longitude, extra = {}) => ({
  terminal_id, gps_time: iso(seconds), received_at: iso(seconds + 1),
  latitude, longitude, positioned: true, flags: {}, ...extra,
});
const a0 = point(ids[0], -60, 12, 77), a1 = point(ids[0], 0, 12.1, 77.1);
const b = point(ids[1], 30, 14, 78), c = point(ids[2], -15, 19, 72);
const latestOnly = point(ids[3], -3600, 25, 85);
const invalid = point(ids[4], 0, 0, 0, {flags: {zero_coordinate: true}});
const snapshot = {
  generated_at: iso(120), server: {ready: true}, filters: {terminal_ids: [], scope: "all"},
  terminals: ids.map(terminal_id => ({terminal_id})),
  bus_status: [a1, b, null, latestOnly, invalid].map((latest_location, index) => ({
    terminal_id: ids[index], latest_location, last_ping: {received_at: iso(0), accepted: true},
  })),
  locations: [a0, a1, b, c], trails: [{terminal_id: ids[0], points: [a0, a1]}],
  counts: {locations: 204}, pagination: {has_more: true, next_before_id: 100},
  map: {external_tiles_enabled: false}, thresholds: {},
};
const list = values => Array.from(values).sort();

(async () => {
  const html = fs.readFileSync(path.join(assets, "index.html"), "utf8");
  for (const text of ["THE OPERATIONAL CHANNEL", "Every report, in context.",
    "See who has been heard from. Then inspect what was actually reported."]) assert.ok(!html.includes(text));
  assert.ok(html.includes('id="sync-now"'), "removing the banner preserves refresh controls");

  const h = dashboardHarness(assets, now);
  h.respond(snapshot); h.initialize(); await h.app.flight;
  h.app.chooseMode("playback");
  h.app.replay.cursor = now; h.app.scene.renderPositions();
  assert.deepEqual(list(h.app.cards.keys()), ids);
  assert.deepEqual(list(h.app.scene.markers.keys()), ids.slice(0, 4));
  assert.equal(h.app.scene.markers.get(ids[0]).kind, "observed");
  assert.equal(h.app.scene.markers.get(ids[1]).kind, "upcoming");
  assert.equal(h.app.scene.markers.get(ids[2]).kind, "held");
  assert.equal(h.app.scene.markers.get(ids[3]).kind, "latest-only");
  assert.match(h.app.scene.markers.get(ids[1]).label.title, /after the replay clock/);
  assert.match(h.app.scene.markers.get(ids[3]).label.title, /no usable fix in the selected replay history/);
  assert.deepEqual(list(h.get("replay-observations").children.map(node => node.dataset.bus)), ids);
  assert.match(h.get("replay-observations").textContent, /UNPLACED/);
  assert.match(h.get("map-position-count").textContent, /4 of 5 selected buses placed/);
  assert.deepEqual(list(new Set(h.app.scene.referencePoints.map(item => item.terminal_id))), ids.slice(0, 3));
  h.app.scene.markers.get(ids[3]).marker.fire("click");
  assert.match(h.get("report-context").textContent, /REFERENCE ONLY.*NOT A POSITION AT THE REPLAY CLOCK/);
  h.get("report-dialog").close();

  const frozenReference = h.app.scene.markers.get(ids[3]).point;
  const poll = structuredClone(snapshot);
  poll.bus_status[3].latest_location = point(ids[3], 100, 30, 90);
  h.app.accept(poll, false);
  assert.equal(h.app.scene.markers.get(ids[3]).point, frozenReference,
    "contact polling must not move a frozen reference-only position");

  const index = h.app.replay.times.indexOf(now);
  h.app.replay.setRange(index, index); h.app.rangeChanged();
  assert.equal(h.app.scene.markers.size, 4, "trimming must not silently remove other selected buses");
  assert.equal(h.app.scene.markers.get(ids[1]).kind, "outside-range");
  assert.equal(h.app.scene.markers.get(ids[2]).kind, "outside-range");
  assert.equal(h.app.scene.lines.layers.size, 0, "reference positions never manufacture route lines");

  let release;
  h.respond(() => new Promise(resolve => { release = resolve; }));
  h.app.applySelection(new Set([ids[1], ids[3]]));
  assert.deepEqual(list(h.app.cards.keys()), ids, "unselected cards remain available");
  assert.deepEqual(h.get("fleet-list").children.slice(0, 2).map(card => card.dataset.bus).sort(), [ids[1], ids[3]]);
  assert.deepEqual(list(h.app.scene.markers.keys()), [ids[1], ids[3]],
    "pending selection applies immediately to both table and map");
  assert.deepEqual(list(h.get("replay-observations").children.map(node => node.dataset.bus)), [ids[1], ids[3]]);
  assert.deepEqual(h.requests.at(-1).url.searchParams.getAll("terminal_id"), [ids[1], ids[3]]);
  assert.deepEqual(h.get("history-records").querySelectorAll("[data-report-terminal]").map(node => node.dataset.reportTerminal), [ids[1]],
    "unselected report rows disappear immediately while the selection request is pending");
  release({ok: false, status: 503, payload: {error: "Fixture unavailable"}});
  await h.app.flight;
  assert.equal(h.get("request-error").hidden, false);
  assert.deepEqual(list(h.app.selectedBuses().map(bus => bus.terminal_id)), [ids[1], ids[3]]);
  assert.deepEqual(list(h.app.scene.markers.keys()), [ids[1], ids[3]],
    "failed refresh must not reintroduce unselected buses from retained data");

  h.respond(snapshot);
  await h.app.request({history: true});
  assert.deepEqual(list(h.app.selectedBuses().map(bus => bus.terminal_id)), [ids[1], ids[3]]);
  assert.deepEqual(list(h.app.scene.markers.keys()), [ids[1], ids[3]],
    "the shared predicate also guards an overbroad response");
  h.app.chooseMode("live");
  assert.deepEqual(list(h.app.scene.markers.keys()), [ids[1], ids[3]]);
  h.app.chooseMode("playback");
  h.get("selection-all").click();
  await h.app.flight;
  assert.deepEqual(list(h.app.cards.keys()), ids);
  assert.deepEqual(list(h.app.scene.markers.keys()), ids.slice(0, 4));
  assert.equal(h.requests.at(-1).url.searchParams.has("terminal_id"), false);

  h.app.accept({...snapshot, locations: [], trails: []}, true);
  assert.equal(h.app.replay.times.length, 0);
  assert.deepEqual(list(h.app.scene.markers.keys()), [ids[0], ids[1], ids[3]]);
  assert.ok(Array.from(h.app.scene.markers.values()).every(entry => entry.kind === "latest-only"));
  assert.equal(h.get("replay-observations").children.length, 5);
  const b0 = point(ids[1], -60, 14, 78), b1 = point(ids[1], 0, 14.1, 78.1);
  const perBus = structuredClone(snapshot);
  perBus.locations = [a1];
  perBus.trails = [];
  perBus.bus_status.forEach((bus, index) => { bus.latest_location = index === 0 ? a1 : index === 1 ? b1 : null; });
  perBus.playback = {scope: "all", per_bus_limit: 200, locations: [a0, a1, b0, b1],
    trails: [{terminal_id: ids[0], points: [a0, a1]}, {terminal_id: ids[1], points: [b0, b1]}],
    buses: ids.map(terminal_id => ({terminal_id, has_more: false}))};
  h.respond(perBus);
  await h.app.request({history: true});
  assert.equal(h.requests.at(-1).url.searchParams.get("playback"), "window");
  assert.equal(h.app.history.locations.length, 1, "report page remains independent");
  assert.equal(h.app.replay.byBus.size, 2, "both bus histories load despite a one-bus report page");
  h.app.replay.cursor = now - 60000;
  const before = h.app.playbackPositions().map(entry => entry.point.latitude);
  h.app.replay.step(30000, false, 300000);
  h.app.scene.renderPositions();
  const after = h.app.playbackPositions().map(entry => entry.point.latitude);
  assert.equal(after.length, 2);
  assert.ok(after.every((latitude, index) => latitude > before[index]), "both buses move with the shared clock");
  assert.ok(h.app.playbackPositions().every(entry => entry.kind === "interpolated"));
  assert.ok(!Array.from(h.app.scene.markers.values()).some(entry => entry.kind === "latest-only"));
  h.respond(perBus); await h.app.request();
  assert.equal(h.requests.at(-1).url.searchParams.has("playback"), false, "contact polls do not reload replay");
  assert.equal(h.app.replay.cursor, now - 30000, "contact polling preserves the replay clock");

  h.get("replay-window").value = "window";
  h.get("replay-window").dispatchEvent({type: "change"});
  await h.app.flight;
  assert.equal(h.requests.at(-1).url.searchParams.get("playback"), "window");
  const {HistoryTrack} = require(path.join(assets, "dashboard.js"));
  const gapTrack = new HistoryTrack({locations: [a0, a1, point(ids[1], 3600, 14, 78)], trails: []});
  gapTrack.cursor = now;
  assert.equal(gapTrack.step(1000, true, 300000), 3600000);
  assert.equal(gapTrack.cursor, now + 3600000, "gap skip lands on an actual observation");
  gapTrack.cursor = now;
  gapTrack.step(1000, false, 300000);
  assert.equal(gapTrack.cursor, now + 1000, "gap skipping can be disabled");

  const checkboxes = () => Array.from(h.app.cardControls.values(), controls => controls.checkbox);
  assert.ok(checkboxes().every(input => input.checked));
  let finishNone;
  h.respond(() => new Promise(resolve => { finishNone = resolve; }));
  h.get("selection-none").click();
  assert.ok(checkboxes().every(input => !input.checked));
  assert.equal(h.app.noneSelected, true);
  assert.equal(h.app.cards.size, 5, "NONE retains unselected cards for reselection");
  assert.equal(h.app.scene.markers.size, 0);
  assert.equal(h.app.replay.times.length, 0);
  assert.equal(h.app.history.locations.length, 0);
  assert.equal(h.app.history.counts.locations, 0);
  assert.equal(h.requests.at(-1).url.searchParams.has("playback"), false);
  finishNone({ok: false, status: 503, payload: {error: "Fixture unavailable"}});
  await h.app.flight;
  assert.equal(h.app.selectedBuses().length, 0, "failed refresh must not make NONE become ALL");
  h.respond(perBus); await h.app.request({history: true});
  assert.equal(h.app.selectedBuses().length, 0, "an all-terminal response must remain masked while NONE is selected");
  const requestCount = h.requests.length;
  await h.app.loadEvents(true);
  assert.equal(h.requests.length, requestCount, "NONE never fetches all-terminal logs");
  assert.equal(h.app.events.data.entries.length, 0);
  assert.match(h.get("events-scope").textContent, /No buses selected/);
  h.get("selection-all").click();
  assert.ok(checkboxes().every(input => input.checked));
  await h.app.flight;
  assert.equal(h.app.noneSelected, false);
  assert.equal(h.app.cards.size, 5);
  assert.equal(h.app.replay.byBus.size, 2);
  const retainedReplay = h.app.replay;
  h.respond({...perBus, playback: null});
  await h.app.request({history: true});
  assert.equal(h.get("request-error").hidden, false);
  assert.match(h.get("request-error-text").textContent, /Per-bus playback history is missing/);
  assert.equal(h.app.replay, retainedReplay, "a missing new API field cannot silently fall back to one bus");
  h.respond({...perBus, observed_buses: null});
  await h.app.request({history: true});
  assert.match(h.get("request-error-text").textContent, /Complete observed-bus inventory is missing/);
  assert.equal(h.app.cards.size, 5, "a malformed inventory response cannot remove existing selection controls");
  assert.equal(h.maximumActive, 1);
  console.log("Shared selection, per-bus motion, all/none scope, gap skipping, references and header removal passed");
})().catch(error => { console.error(error); process.exitCode = 1; });
