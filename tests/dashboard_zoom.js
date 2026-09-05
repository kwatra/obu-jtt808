"use strict";

const assert = require("node:assert/strict");
const path = require("node:path");
const {dashboardHarness} = require("./dashboard_unit_support");

const assets = path.resolve(process.argv[2]);
const terminal = "000000000001";
const now = Date.parse("2026-09-05T12:00:00Z");
const iso = offset => new Date(now + offset).toISOString();
const point = (offset, latitude, longitude = 77) => ({
  terminal_id: terminal, gps_time: iso(offset), received_at: iso(offset),
  latitude, longitude, positioned: true, flags: {}, speed_kph: 10,
});
function snapshot(points, latest = point(-1000, 13), version = 0) {
  return {
    generated_at: iso(version * 100), fixture_version: version,
    server: {ready: true}, filters: {terminal_ids: [], scope: "window", from: iso(-86400000), to: iso(0)},
    terminals: [{terminal_id: terminal}],
    bus_status: [{terminal_id: terminal, last_ping: {received_at: iso(0), accepted: true},
      latest_location: latest}],
    locations: points, trails: points.length ? [{terminal_id: terminal, points}] : [],
    counts: {locations: points.length}, pagination: {has_more: false},
    map: {external_tiles_enabled: false},
  };
}
const broad = [point(-180000, 12), point(-120000, 14), point(-60000, 16)];
const narrow = [point(-120000, 12), point(-60000, 12.002)];

(async () => {
  const h = dashboardHarness(assets, now);
  let payload = snapshot(broad, point(-1000, 13), 0);
  h.respond(() => payload);
  h.initialize();
  await h.app.flight;
  assert.equal(h.map.getZoom(), 11, "initial history extent determines numeric zoom");
  const transitions = [];
  const transition = mode => {
    const before = h.mutations.length;
    h.app.chooseMode(mode);
    assert.equal(h.map.getZoom(), h.app.scene.reference.zoom, `${mode}: effective zoom equals reference`);
    assert.ok(h.mutations.slice(before).every(change => change.zoom === h.app.scene.reference.zoom),
      `${mode}: no transient or stale zoom`);
    transitions.push({mode, zoom: h.map.getZoom()});
  };
  for (const mode of ["playback", "live", "playback", "live"]) transition(mode);

  h.userView([28, 84], 9);
  assert.equal(h.map.getZoom(), 9);
  transition("playback");
  assert.equal(h.map.getZoom(), 11, "mode action restores reference after manual zoom");
  h.userView([28, 84], 18);
  transition("live");
  assert.equal(h.map.getZoom(), 11);

  h.app.replay.setRange(1, 2);
  h.app.rangeChanged();
  assert.equal(h.app.replay.start, 1);
  assert.equal(h.app.scene.referencePoints.length, 2, "trim includes both range endpoints");
  assert.ok(h.app.scene.referencePoints.every(item => Date.parse(item.gps_time) >= Date.parse(broad[1].gps_time)));
  assert.equal(h.map.getZoom(), 11);
  h.app.replay.setRange(2, 2);
  h.app.rangeChanged();
  assert.equal(h.app.scene.referencePoints.length, 1, "single inclusive endpoint remains a real observation");
  assert.equal(h.map.getZoom(), 16, "explicit fit is capped at zoom 16");

  h.userView([25, 82], 7);
  const pollingView = {center: h.map.getCenter(), zoom: h.map.getZoom()};
  payload = snapshot(narrow, point(-500, 19), 1);
  await h.app.request();
  assert.deepEqual({center: h.map.getCenter(), zoom: h.map.getZoom()}, pollingView,
    "status-only polling cannot override a manual view");
  assert.equal(h.app.history.fixture_version, 0, "status poll keeps history pinned");
  transition("playback");
  assert.equal(h.map.getZoom(), 16, "mode action restores the previously trimmed reference");

  let release;
  let captured;
  h.respond(async () => {
    const current = captured;
    await new Promise(resolve => { release = resolve; });
    return current;
  });
  captured = snapshot(narrow, point(-500, 19), 2);
  const filterFlight = h.app.request({history: true});
  await h.flush();
  h.userView([30, 86], 6);
  const manual = {center: h.map.getCenter(), zoom: h.map.getZoom()};
  release();
  await filterFlight;
  assert.deepEqual({center: h.map.getCenter(), zoom: h.map.getZoom()}, manual,
    "late explicit filter preserves a newer manual view");
  assert.equal(h.app.scene.reference.zoom, 16, "late filter still stores its new calculated reference");
  transition("live");
  assert.equal(h.map.getZoom(), 16, "next mode action restores the stored filter reference");

  const fallback = dashboardHarness(assets, now);
  fallback.respond(snapshot([], point(-1000, 13), 3));
  fallback.initialize();
  await fallback.app.flight;
  assert.equal(fallback.app.scene.referencePoints.length, 1);
  assert.equal(fallback.map.getZoom(), 16, "no history falls back to valid current fixes at max 16");
  fallback.userView([30, 86], 8);
  fallback.app.chooseMode("playback");
  assert.equal(fallback.map.getZoom(), 16);

  const neutral = dashboardHarness(assets, now);
  neutral.respond(snapshot([], null, 4));
  neutral.initialize();
  await neutral.app.flight;
  assert.equal(neutral.app.scene.referencePoints.length, 0);
  assert.equal(neutral.map.getZoom(), 4, "no history and no valid current fix use neutral zoom 4");
  neutral.userView([30, 86], 10);
  neutral.app.chooseMode("playback");
  assert.equal(neutral.map.getZoom(), 4, "mode action restores neutral reference");

  console.log(JSON.stringify({
    effective_zoom_transitions: transitions,
    inclusive_trim_points: 1,
    pending_poll_zoom: pollingView.zoom,
    pending_filter_manual_zoom: manual.zoom,
    no_history_fallback_zoom: 16,
    no_fix_neutral_zoom: 4,
  }));
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
