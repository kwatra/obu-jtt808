"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {dashboardHarness} = require("./dashboard_unit_support");
const assets = path.resolve(process.argv[2]);
const now = Date.parse("2026-09-06T10:00:00Z");
const hour = 3600000;
const iso = offset => new Date(now + offset).toISOString();
const ids = ["000000000001", "000000000002"];
const point = (terminal_id, offset, latitude, longitude) => ({
  terminal_id, gps_time: iso(offset), received_at: iso(offset),
  latitude, longitude, positioned: true, flags: {}, speed_kph: 10,
});
const recent = [point(ids[0], -hour, 12, 77), point(ids[0], -hour / 2, 12.01, 77.01)];
const old = [point(ids[1], -48 * hour, -40, -110), point(ids[1], -47 * hour, -41, -111)];

async function setup(points = [...recent, ...old]) {
  const h = dashboardHarness(assets, now);
  h.app.query.window = "all";
  h.get("history-window").value = "all";
  h.respond(({url}) => {
    const scope = url.searchParams.get("scope") || "window";
    const from = url.searchParams.get("from"), to = url.searchParams.get("to");
    const locations = points.filter(item => scope === "all"
      || (Date.parse(item.received_at) >= Date.parse(from) && Date.parse(item.received_at) <= Date.parse(to)));
    return {
      generated_at: iso(0), server: {ready: true},
      filters: {scope, from, to, terminal_ids: url.searchParams.getAll("terminal_id")},
      terminals: ids.map(terminal_id => ({terminal_id})),
      bus_status: ids.map(terminal_id => ({
        terminal_id, latest_location: points.find(item => item.terminal_id === terminal_id),
        last_ping: {received_at: iso(0), accepted: true},
      })),
      locations, trails: [], counts: {locations: locations.length}, pagination: {has_more: false},
      playback: {scope: "all", locations: points, trails: [], buses: [], per_bus_limit: 200},
      map: {external_tiles_enabled: false},
    };
  });
  h.initialize(); await h.app.flight;
  return h;
}

const cases = {
  async empty() {
    const h = await setup(old);
    h.userView([28.5, 77.2], 12);
    const before = {center: h.map.getCenter(), zoom: h.map.getZoom()};
    h.get("history-window").value = "24";
    h.get("history-window").dispatchEvent({type: "change"});
    await h.app.flight;
    assert.equal(h.app.scene.referencePoints.length, 0);
    assert.deepEqual({center: h.map.getCenter(), zoom: h.map.getZoom()}, before,
      "an empty 24h period must not reset to an India-wide view");
    assert.equal(h.get("fit-empty-notice").hidden, false);
    const noticeHTML = fs.readFileSync(path.join(assets, "index.html"), "utf8")
      .match(/<div id="fit-empty-notice"[\s\S]*?<\/div>/)?.[0];
    assert.match(noticeHTML ?? "", /No usable tracks/);
    const moves = h.mutations.length;
    h.get("fit-view").click();
    h.app.chooseMode("playback");
    h.app.chooseMode("live");
    assert.equal(h.mutations.length, moves, "empty Fit and mode switches perform no map movement");
    assert.deepEqual({center: h.map.getCenter(), zoom: h.map.getZoom()}, before);
    assert.ok(h.app.scene.markers.has(ids[1]), "old positions remain available for inspection, not fitting");
    h.get("history-window").value = "all";
    h.get("history-window").dispatchEvent({type: "change"});
    await h.app.flight;
    assert.equal(h.get("fit-empty-notice").hidden, true);
    assert.equal(h.app.scene.referencePoints.length, 2, "a period containing tracks resumes fitting");
  },
  async pending() {
    const h = await setup();
    let release;
    let first = true;
    h.respond(async ({url}) => {
      if (first) {
        first = false;
        await new Promise(resolve => { release = resolve; });
      }
      return {...h.app.history, filters: {scope: "window", from: url.searchParams.get("from"),
        to: url.searchParams.get("to"), terminal_ids: []}, locations: recent};
    });
    h.get("history-window").value = "24";
    h.get("history-window").dispatchEvent({type: "change"});
    h.app.applyHistory();
    h.userView([30, 85], 12);
    release();
    await h.app.flight;
    assert.equal(h.map.getZoom(), 12, "a queued period response must preserve newer manual inspection");
    assert.equal(h.maximumActive, 1);
    h.get("fit-view").click();
    assert.deepEqual(Array.from(h.app.scene.referencePoints, item => item.terminal_id), [ids[0], ids[0]]);
    assert.equal(h.map.getZoom(), 16, "explicit Fit restores only the selected period after the response");
  },
  async trim() {
    const distant = old.map(item => ({...item, received_at: iso(-hour / 4)}));
    const h = await setup([...recent, ...distant]);
    h.app.replay.setRange(h.app.replay.times.indexOf(Date.parse(recent[0].gps_time)), h.app.replay.times.length - 1);
    h.app.rangeChanged();
    assert.equal(h.app.scene.markers.get(ids[1]).kind, "outside-range",
      "out-of-range bus remains visible as an honest reference");
    assert.deepEqual(Array.from(h.app.scene.referencePoints, item => item.terminal_id), [ids[0], ids[0]],
      "a reference outside the trimmed period must never widen the fit");
    h.get("fit-view").click();
    assert.equal(h.app.scene.referencePoints.length, 2);
  },
  async preset() {
    const h = await setup();
    assert.ok(h.app.scene.referencePoints.some(item => item.terminal_id === ids[1]));
    h.get("history-window").value = "24";
    h.get("history-window").dispatchEvent({type: "change"});
    await h.app.flight;
    assert.equal(h.app.history.filters.from, iso(-24 * hour),
      "choosing a preset applies it rather than leaving an older window active");
    assert.equal(h.app.history.filters.to, iso(0));
    assert.deepEqual(Array.from(h.app.scene.referencePoints, item => item.terminal_id), [ids[0], ids[0]]);
    assert.ok(h.app.replay.byBus.has(ids[1]), "all-retained replay remains independent of fitting");
    h.get("fit-view").click();
    assert.equal(h.app.scene.referencePoints.length, 2);
    h.get("history-window").value = "0.25";
    h.get("history-window").dispatchEvent({type: "change"});
    await h.app.flight;
    assert.equal(h.app.scene.referencePoints.length, 0, "an empty period does not fall back to old bus positions");
  },
  async custom() {
    const h = await setup();
    h.get("history-window").value = "custom";
    h.get("history-window").dispatchEvent({type: "change"});
    h.get("history-from").value = "2026-09-05T15:30:00";
    h.get("history-to").value = "2026-09-06T15:30:00";
    h.get("fit-view").click();
    await h.app.flight;
    assert.equal(h.app.history.filters.from, iso(-24 * hour),
      "Fit uses the custom range shown in the controls, not the previously applied all-time range");
    assert.equal(h.app.history.filters.to, iso(0));
    assert.deepEqual(Array.from(h.app.scene.referencePoints, item => item.terminal_id), [ids[0], ids[0]]);
    h.get("history-from").value = "2026-09-07T15:30:00";
    h.get("fit-view").click();
    assert.equal(h.get("request-error").hidden, false, "invalid custom bounds are surfaced");
    assert.equal(h.app.history.filters.from, iso(-24 * hour), "invalid input preserves the loaded history");
  },
};

assert.ok(Object.hasOwn(cases, process.argv[3]), "Choose a named fitting case");
cases[process.argv[3]]().then(() => console.log(JSON.stringify({case: process.argv[3], passed: true})))
  .catch(error => { console.error(error); process.exitCode = 1; });
