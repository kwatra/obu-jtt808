"use strict";

const assert = require("node:assert/strict");
const path = require("node:path");
const {dashboardHarness} = require("./dashboard_unit_support");
const {withActivity} = require("./dashboard_activity_fixture");
const assets = path.resolve(process.argv[2]);
const now = Date.parse("2026-09-06T12:00:00Z"), bin = 600000;
const base = now - 40 * 86400000;
const ids = [1, 2, 3, 4].map(id => String(id).padStart(12, "0"));
const iso = time => new Date(time).toISOString();
const data = [];
[1, 2, 0, 3, 4].forEach((count, index) => {
  for (let bus = 0; bus < Math.max(1, count); bus++) data.push({
    terminal_id: ids[bus], received_at: iso(base + index * bin), gps_time: iso(base + index * bin),
    latitude: 12 + bus / 10, longitude: 77 + index / 10, positioned: true, flags: {},
    speed_kph: count ? 20 : 0,
  });
});
function snapshot(url, version = 0) {
  const p = url.searchParams, selected = p.getAll("terminal_id"), none = p.get("selection") === "none";
  const points = data.filter(point => !none && (!selected.length || selected.includes(point.terminal_id)));
  const buses = ids.map(terminal_id => ({terminal_id, last_ping: {received_at: iso(now + version * 1000)},
    latest_location: data.findLast(point => point.terminal_id === terminal_id)}));
  const all = withActivity({generated_at: iso(now + version * 1000), locations: points}, new URL("http://localhost/?activity=1"));
  let scope = p.get("scope") || "window", from = p.get("from"), to = p.get("to"), resolved = null;
  if (p.has("active_min")) {
    const minimum = Number(p.get("active_min"));
    const qualifying = all.activity.receive.bins.filter(([, count]) => count >= minimum).map(([time]) => Date.parse(time));
    let start = qualifying.at(-1), end = start + bin;
    for (const time of qualifying.slice(0, -1).reverse()) {
      if (time !== start - bin) break;
      start = time;
    }
    from = qualifying.length ? iso(start) : null; to = qualifying.length ? iso(end - 1) : null;
    scope = qualifying.length ? "window" : "empty";
    resolved = {minimum_buses: minimum, matched: qualifying.length > 0, from, to, clamped: false};
  }
  const inRange = point => scope === "all" || (scope !== "empty" && Date.parse(point.received_at) >= Date.parse(from)
    && Date.parse(point.received_at) <= Date.parse(to));
  const locations = points.filter(inRange);
  const playback = p.get("playback") === "all" ? points : scope === "empty" ? [] : locations;
  const value = {
    generated_at: iso(now + version * 1000), server: {ready: true}, filters: {scope, from, to, terminal_ids: selected},
    terminals: ids.map(terminal_id => ({terminal_id})), observed_buses: buses,
    bus_status: buses.filter(bus => !none && (!selected.length || selected.includes(bus.terminal_id))),
    locations: p.has("before_id") ? locations.slice(0, 1) : locations.slice(-1), trails: [],
    counts: {locations: locations.length}, pagination: {has_more: !p.has("before_id") && locations.length > 1, next_before_id: 5},
    playback: {scope: p.get("playback") || "window", locations: playback, trails: [], per_bus_limit: 200, buses: []},
    map: {external_tiles_enabled: false},
  };
  if (p.has("activity")) value.activity = {...all.activity, resolved,
    playback: withActivity({...value, locations: playback}, new URL("http://localhost/?activity=1")).activity.playback};
  return value;
}
async function setup() {
  const h = dashboardHarness(assets, now, {actualDefault: true});
  h.respond(({url}) => snapshot(url));
  h.initialize(); await h.app.flight;
  assert.equal(h.get("request-error").hidden, true, h.get("request-error-text").textContent);
  return h;
}
async function change(h, id, value) {
  h.get(id).value = value; h.get(id).dispatchEvent({type: "change"}); await h.app.flight;
}
async function main() {
  const h = await setup();
  assert.equal(h.app.query.window, "active3");
  assert.equal(h.get("history-window").value, "active3");
  assert.equal(h.requests[0].url.searchParams.get("active_min"), "3");
  assert.equal(h.requests[0].url.searchParams.has("from"), false, "bootstrap does not need clock or inventory");
  assert.equal(h.app.history.filters.from, iso(base + 3 * bin));
  assert.equal(h.app.history.filters.to, iso(base + 5 * bin - 1));
  assert.equal(h.app.history.locations.length, 1);
  assert.equal(h.app.history.counts.locations, 7);
  assert.match(h.get("replay-activity").style.backgroundImage, /#8a60af/);
  assert.match(h.get("replay-activity-detail").textContent, /3 distinct selected buses/);
  const history = h.app.history, activity = h.app.activity, replay = h.app.replay;
  h.respond(({url}) => snapshot(url, 50));
  await h.app.request();
  assert.equal(h.app.history, history); assert.equal(h.app.activity, activity); assert.equal(h.app.replay, replay);
  assert.equal(h.requests.at(-1).url.searchParams.has("activity"), false);
  assert.equal(h.requests.at(-1).url.searchParams.has("active_min"), false);
  assert.equal(h.requests.at(-1).url.searchParams.get("from"), history.filters.from);
  h.get("history-older").click(); await h.app.flight;
  assert.equal(h.requests.at(-1).url.searchParams.has("active_min"), false);
  assert.equal(h.requests.at(-1).url.searchParams.has("activity"), false);
  assert.equal(h.app.activity, activity, "page cannot replace full movement counts");
  await change(h, "history-window", "custom");
  const custom = h.app.customWindow, domain = {...custom.domain}, image = h.get("report-activity").style.backgroundImage;
  assert.equal(custom.domain.min, base, "older movement expands beyond current contacts");
  assert.match(image, /#467aab/); assert.match(image, /#26834a/); assert.match(image, /#a4adb5/);
  custom.activity.inspect(base + bin);
  assert.match(h.get("report-activity").getAttribute("aria-valuetext"), /2 distinct selected buses/);
  custom.activity.inspect(base + 2 * bin);
  assert.match(h.get("report-activity-detail").textContent, /0 distinct selected buses/);
  const drafted = h.get("history-from").value;
  await h.app.request();
  assert.deepEqual({...custom.domain}, domain); assert.equal(h.get("history-from").value, drafted);
  assert.equal(h.get("report-activity").style.backgroundImage, image);
  h.get("report-activity").dispatchEvent({type: "keydown", key: "ArrowLeft"});
  assert.match(h.get("report-activity-detail").textContent, /2 distinct selected buses/);
  h.get("history-reload").click(); await h.app.flight;
  assert.equal(h.requests.at(-1).url.searchParams.get("active_min"), "3", "explicit history update re-resolves applied preset, not custom draft");
  assert.equal(h.get("history-from").value, drafted);
  assert.equal(h.get("report-activity").style.backgroundImage, image, "custom activity stays frozen");
  await change(h, "history-window", "all");
  const fullImage = h.get("replay-activity").style.backgroundImage;
  assert.match(fullImage, /#26834a/); assert.match(fullImage, /#a4adb5/);
  h.app.replay.setRange(1, 3); h.app.rangeChanged();
  assert.notEqual(h.get("replay-activity").style.backgroundImage, fullImage);
  const cached = h.get("replay-activity").style.backgroundImage;
  for (let i = 0; i < 20; i++) { h.app.replay.cursor++; h.app.renderTimeline(); }
  assert.equal(h.get("replay-activity").style.backgroundImage, cached, "animation does not repaint bin nodes or gradient");
  assert.equal(h.get("replay-activity").children.length, 0);
  h.get("replay-reset").click(); assert.equal(h.get("replay-activity").style.backgroundImage, fullImage);
  await change(h, "history-window", "active3");
  h.app.applySelection(new Set([ids[0]])); await h.app.flight;
  assert.equal(h.app.history.filters.scope, "empty");
  assert.equal(h.app.history.locations.length, 0); assert.equal(h.app.replay.times.length, 0);
  assert.match(h.get("activity-period-note").textContent, /No matching active period/);
  await h.app.request();
  assert.equal(h.requests.at(-1).url.searchParams.get("scope"), "empty");
  assert.equal(h.requests.at(-1).url.searchParams.has("active_min"), false);
  assert.equal(h.app.selectedBuses().length, 1, "no match does not hide independent Live evidence");
  await change(h, "replay-window", "all");
  assert.equal(h.app.history.locations.length, 0, "explicit replay override cannot fabricate report rows");
  assert.ok(h.app.replay.times.length);
  assert.equal(h.app.activity.resolved.matched, false, "replay override preserves the resolved empty report period");
  await change(h, "history-window", "active1");
  assert.equal(h.app.replayScope, "window", "new preset resets an explicit replay override");
  assert.equal(h.app.history.activity.resolved.minimum_buses, 1);
  h.app.applySelection(new Set()); await h.app.flight;
  assert.equal(h.requests.at(-1).url.searchParams.get("selection"), "none");
  assert.equal(h.app.activity.receive.bins.length, 0);
  assert.equal(h.app.observedBuses().length, 4);
  h.app.applySelection(new Set(), true); await h.app.flight;
  assert.equal(h.app.activity.resolved.matched, true);
  let release;
  h.respond(async ({url}) => { await new Promise(resolve => { release = resolve; }); return snapshot(url); });
  h.get("history-window").value = "active2"; h.get("history-window").dispatchEvent({type: "change"});
  h.get("history-window").value = "active3"; h.get("history-window").dispatchEvent({type: "change"});
  h.app.applySelection(new Set([ids[0], ids[1]]));
  h.respond(({url}) => snapshot(url));
  release(); await h.app.flight;
  assert.equal(h.app.activity.resolved.minimum_buses, 3); assert.equal(h.app.activity.resolved.matched, false);
  assert.equal(h.maximumActive, 1);
  assert.ok(h.timeouts.every(item => item.ms === 15000));
  const missing = dashboardHarness(assets, now, {actualDefault: true});
  missing.respond(({url}) => { const value = snapshot(url); delete value.activity; return value; });
  missing.initialize(); await missing.app.flight;
  assert.equal(missing.app.history, null);
  assert.match(missing.get("request-error-text").textContent, /activity is missing/);
  assert.equal(missing.requests.length, 1, "no invented 24h fallback");
  const strip = h.app.playbackActivity;
  strip.set({bins: [[iso(base + bin), 2]], coverage_from: iso(base + bin), coverage_to: iso(base + 3 * bin)},
    base, base + 4 * bin);
  strip.inspect(base); assert.match(strip.node.title, /unavailable/);
  strip.inspect(base + 2 * bin); assert.match(strip.node.title, /0 distinct/);
  strip.inspect(base + 4 * bin); assert.match(strip.node.title, /unavailable/);
  strip.set({bins: [[iso(base), 2]], coverage_from: null, coverage_to: iso(now)}, base, base);
  assert.match(strip.node.style.backgroundImage, /#26834a 0% 100%/, "one GPS instant still has an honest activity color");
  assert.equal(h.run("activityInk(2)"), "#26834a");
  assert.equal(new Set([0, 1, 2, 3, 4, null].map(count => h.run(`activityInk(${count})`))).size, 6);
  console.log(JSON.stringify({passed: true, default: "active3", maximumActive: h.maximumActive}));
}
main().catch(error => { console.error(error); process.exitCode = 1; });
