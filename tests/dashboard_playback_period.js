"use strict";

const assert = require("node:assert/strict");
const path = require("node:path");
const {dashboardHarness} = require("./dashboard_unit_support");
const assets = path.resolve(process.argv[2]);
const now = Date.parse("2026-09-06T10:00:00Z"), hour = 3600000;
const iso = offset => new Date(now + offset).toISOString();
const ids = ["000000000001", "000000000002", "000000000003"];
const point = (terminal_id, offset, latitude, received = offset) => ({
  terminal_id, gps_time: iso(offset), received_at: iso(received),
  latitude, longitude: 77, positioned: true, flags: {}, speed_kph: 10,
});
const recent = [point(ids[0], -3 * hour, 12), point(ids[0], -hour, 12.1),
  point(ids[1], -3 * hour, 14), point(ids[1], -hour, 14.1)];
const old = point(ids[2], -72 * hour, 19);

async function setup(extra = []) {
  const h = dashboardHarness(assets, now);
  const points = [...recent, old, ...extra];
  h.respond(({url}) => {
    const scope = url.searchParams.get("scope") || "window";
    const from = url.searchParams.get("from"), to = url.searchParams.get("to");
    const locations = points.filter(item => scope === "all"
      || (Date.parse(item.received_at) >= Date.parse(from) && Date.parse(item.received_at) <= Date.parse(to)));
    const playbackScope = url.searchParams.get("playback") || "window";
    const replay = playbackScope === "all" ? points : locations;
    return {
      generated_at: iso(0), server: {ready: true},
      filters: {scope, from, to, terminal_ids: []},
      terminals: ids.map(terminal_id => ({terminal_id})),
      bus_status: ids.map(terminal_id => ({terminal_id,
        latest_location: points.find(item => item.terminal_id === terminal_id),
        last_ping: {received_at: iso(0), accepted: true}})),
      locations: locations.slice(0, 1), trails: [], counts: {locations: locations.length},
      pagination: {has_more: false}, map: {external_tiles_enabled: false},
      playback: {scope: playbackScope, from, to, locations: replay,
        trails: ids.map(terminal_id => ({terminal_id, points: replay.filter(item => item.terminal_id === terminal_id)})),
        buses: ids.map(terminal_id => ({terminal_id, has_more: false})), per_bus_limit: 200},
    };
  });
  h.initialize(); await h.app.flight;
  return h;
}
const change = (h, id, value) => {
  h.get(id).value = value;
  h.get(id).dispatchEvent({type: "change"});
};
const cases = {
  async initial() {
    const h = await setup();
    assert.equal(h.get("replay-window").value, "window");
    assert.equal(h.requests[0].url.searchParams.get("playback"), "window");
    assert.equal(h.app.replay.times[0], now - 3 * hour);
    assert.equal(h.app.replay.times.at(-1), now - hour);
    assert.equal(h.app.history.locations.length, 1);
    assert.equal(h.app.replay.byBus.size, 2, "all buses in the period replay independently of the one-row report page");
    h.app.replay.cursor = now - 3 * hour;
    h.app.replay.step(hour, false, 4 * hour);
    assert.equal(h.app.replay.positions(h.app.replay.cursor).length, 2);
  },
  async override() {
    const h = await setup();
    change(h, "replay-window", "all"); await h.app.flight;
    assert.equal(h.app.replay.times[0], now - 72 * hour, "all-time replay requires an explicit override");
    change(h, "history-window", "24"); await h.app.flight;
    assert.equal(h.get("replay-window").value, "window");
    assert.equal(h.requests.at(-1).url.searchParams.get("playback"), "window");
    assert.equal(h.app.replay.times[0], now - 3 * hour, "choosing 24h also resets the playback period");
    change(h, "history-window", "all"); await h.app.flight;
    assert.equal(h.app.replay.times[0], now - 72 * hour, "the all-time report window still replays all retained history");
  },
  async gps() {
    const delayed = point(ids[2], -72 * hour, 19, -hour);
    const future = point(ids[2], 1, 19.1, -hour);
    const edges = [point(ids[1], -24 * hour, 14), point(ids[1], 0, 14.1)];
    const h = await setup([delayed, future, ...edges]);
    assert.ok(h.app.history.playback.locations.some(item => item.gps_time === delayed.gps_time),
      "buffered reports received in the window remain retained in the snapshot");
    assert.equal(h.app.replay.times[0], now - 24 * hour);
    assert.equal(h.app.replay.times.at(-1), now);
    assert.ok(h.app.replay.times.every(time => time >= now - 24 * hour && time <= now),
      "old buffered or future GPS clocks cannot extend a windowed replay");
    assert.ok(!h.app.replay.byBus.has(ids[2]), "both segment and singleton paths honor GPS-time bounds");
  },
  async empty() {
    const h = await setup();
    change(h, "history-window", "0.25"); await h.app.flight;
    assert.equal(h.app.replay.times.length, 0);
    assert.equal(h.get("replay-play").disabled, true);
    assert.equal(h.get("range-first").textContent, "No fixes");
    assert.equal(h.get("range-last").textContent, "No fixes");
    assert.equal(h.get("replay-cursor").disabled, true);
    assert.ok(h.app.scene.markers.has(ids[2]), "an old latest marker is not a replay-clock observation");
  },
};
assert.ok(Object.hasOwn(cases, process.argv[3]), "Choose a named playback case");
cases[process.argv[3]]().then(() => console.log(JSON.stringify({case: process.argv[3], passed: true})))
  .catch(error => { console.error(error); process.exitCode = 1; });
