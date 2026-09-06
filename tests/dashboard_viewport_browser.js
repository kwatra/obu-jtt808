"use strict";

// Focused real-Chromium viewport regression: production Leaflet, synthetic loopback data.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const http = require("node:http");
const {ChromiumSession, delay} = require("./dashboard_cdp_support");

const assets = path.resolve(process.argv[2]);
const browserPath = process.argv[3];
const receiptDelayMs = Number(process.argv[4] ?? 0);
assert.ok(Number.isInteger(receiptDelayMs) && receiptDelayMs >= 0 && receiptDelayMs <= 1000,
  "Optional fixture receipt delay must be an integer from 0 to 1000 milliseconds");
const CSP = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'";
const ids = ["000000000001", "000000000002", "000000000003", "000000000004"];
const fixtureNow = Date.parse("2026-06-15T00:00:00Z");
const iso = offset => new Date(fixtureNow + offset).toISOString();
let version = 0;
let invalidLatest = false;
let historyShape = "normal";
let holdNext = false;
let active = 0;
let maximumActive = 0;
const held = [];
const requests = [];
const evidence = [];
const pendingReceipts = new Set();
let delayedReceipts = 0;

function point(terminal_id, offset, latitude, longitude, extra = {}) {
  return {
    terminal_id, gps_time: iso(offset), received_at: iso(offset + 1000),
    latitude, longitude, positioned: true, flags: {}, speed_kph: 22,
    speed_source: "obu", direction_degrees: 90, ...extra,
  };
}

function snapshot(url) {
  const selected = url.searchParams.getAll("terminal_id");
  const visible = id => !selected.length || selected.includes(id);
  const from = url.searchParams.get("from"), to = url.searchParams.get("to");
  const narrow = Date.parse(to) - Date.parse(from) < 2 * 3600000;
  const scale = narrow ? 0.002 : 0.4;
  const older = url.searchParams.has("before_id");
  const shift = older ? -0.7 : 0;
  let trails = [
    {terminal_id: ids[0], points: [0, 1, 2].map(index =>
      point(ids[0], (-8 + index) * 60000, 12 + scale * index + shift, 77 + scale * index))},
    {terminal_id: ids[0], points: [0, 1].map(index =>
      point(ids[0], (-3 + index) * 60000, 14 + scale * index + shift, 79 + scale * index))},
    {terminal_id: ids[1], points: [0, 1].map(index =>
      point(ids[1], (-7 + index) * 60000, 19 + scale * index + shift, 72 + scale * index))},
  ].filter(trail => visible(trail.terminal_id));
  let locations = [
    ...trails.flatMap(trail => trail.points),
    point(ids[3], -4 * 60000, 17, 75),
    point(ids[2], -60000, 0, 0, {flags: {zero_coordinate: true}}),
  ].filter(location => visible(location.terminal_id));
  if (historyShape === "none" || historyShape === "neutral" || historyShape === "empty") {
    trails = [];
    locations = [];
  } else if (historyShape === "singleton") {
    trails = [];
    locations = [point(ids[3], -4 * 60000, 17, 75)].filter(location => visible(location.terminal_id));
  }
  const latest = [
    point(ids[0], -2000, 25 + version / 100, 85,
      invalidLatest ? {positioned: false, flags: {unpositioned: true}} : {}),
    point(ids[1], -8 * 3600000, 23, 80),
    point(ids[2], -1000, 0, 0, {flags: {zero_coordinate: true}}),
    null,
  ];
  const inventory = historyShape === "empty" ? [] : ids;
  const observed_buses = historyShape === "empty" ? [] : ids.map((terminal_id, index) => ({
    terminal_id,
    last_ping: index === 3 ? null : {
      received_at: iso(index === 0 ? 0 : index === 1 ? -120000 : -1000),
      accepted: index !== 2,
    },
    latest_location: historyShape === "neutral" ? null : latest[index],
  }));
  const bus_status = observed_buses.filter(bus => visible(bus.terminal_id));
  return {
    generated_at: iso(version * 100), fixture_version: version,
    server: {ready: true}, filters: {terminal_ids: selected, scope: url.searchParams.get("scope") || "window", from, to},
    terminals: inventory.map(terminal_id => ({terminal_id})),
    bus_status, observed_buses, locations, trails,
    playback: {scope: url.searchParams.get("playback") || "all", per_bus_limit: 200, locations, trails,
      buses: bus_status.map(bus => ({terminal_id: bus.terminal_id, has_more: false}))},
    counts: {locations: locations.length + (older ? 0 : 10)},
    pagination: {has_more: historyShape === "normal" && !older, next_before_id: older ? null : 100},
    map: {external_tiles_enabled: false},
  };
}

function serve(request, response) {
  const url = new URL(request.url, "http://127.0.0.1");
  if (url.pathname === "/api/dashboard") {
    requests.push(url);
    active += 1;
    maximumActive = Math.max(maximumActive, active);
    response.once("finish", () => { active -= 1; });
    const payload = snapshot(url);
    const finish = () => {
      response.writeHead(200, {"Content-Type": "application/json", "Cache-Control": "no-store"});
      response.end(JSON.stringify(payload));
    };
    if (holdNext) { holdNext = false; held.push(finish); } else finish();
    return;
  }
  const name = url.pathname === "/" ? "index.html" : url.pathname.replace(/^\/assets\//, "");
  if (!["index.html", "dashboard.js", "dashboard.css", "leaflet.js", "leaflet.css"].includes(name)) {
    response.writeHead(404);
    response.end();
    return;
  }
  response.writeHead(200, {
    "Content-Type": name.endsWith(".js") ? "text/javascript"
      : name.endsWith(".css") ? "text/css" : "text/html",
    "Content-Security-Policy": CSP,
    "Cache-Control": "no-store",
  });
  response.end(fs.readFileSync(path.join(assets, name)));
}
const server = http.createServer((request, response) => {
  if (receiptDelayMs && new URL(request.url, "http://127.0.0.1").pathname === "/api/dashboard") {
    delayedReceipts += 1;
    const timer = setTimeout(() => {
      pendingReceipts.delete(timer);
      serve(request, response);
    }, receiptDelayMs);
    pendingReceipts.add(timer);
  } else serve(request, response);
});

const browser = new ChromiumSession(browserPath, ".dashboard-viewport-");
const evaluate = expression => browser.evaluate(expression);
const click = id => evaluate(`document.getElementById(${JSON.stringify(id)}).click()`);
async function change(id, value, event = "change") {
  await evaluate(`(() => {const input=document.getElementById(${JSON.stringify(id)});
    input.value=${JSON.stringify(String(value))};
    input.dispatchEvent(new Event(${JSON.stringify(event)},{bubbles:true}));})()`);
}
async function settled() {
  await browser.until("typeof operatorConsole !== 'undefined' && operatorConsole.scene?.map && operatorConsole.data && !operatorConsole.busy",
    "dashboard settles");
  await delay(80);
}
async function waitForHeld(label) {
  for (let attempt = 0; attempt < 120 && !held.length; attempt += 1) await delay(20);
  assert.equal(held.length, 1, `${label}: synthetic server received the held request`);
}
async function releaseHeld(label) {
  await waitForHeld(label);
  held.shift()();
}
const viewExpression = `(() => {
  const map=operatorConsole.scene.map;
  return {zoom:map.getZoom(),center:[map.getCenter().lat,map.getCenter().lng],
    bounds:[map.getBounds().getSouth(),map.getBounds().getWest(),map.getBounds().getNorth(),map.getBounds().getEast()],
    size:[map.getSize().x,map.getSize().y]};
})()`;
function sameView(actual, expected, label) {
  assert.equal(actual.zoom, expected.zoom, `${label}: zoom`);
  for (const field of ["center", "bounds"]) {
    actual[field].forEach((value, index) => {
      assert.ok(Math.abs(value - expected[field][index]) < 1e-8,
        `${label}: ${field}[${index}] ${value} != ${expected[field][index]}`);
    });
  }
}
async function fitMatches(label, source = "history") {
  await settled();
  const result = await evaluate(`(() => {
    const map=operatorConsole.scene.map,replay=operatorConsole.replay;
    const points=${source === "history"
      ? "replay.pointsInRange()"
      : source === "references"
        ? "[...operatorConsole.history.locations, ...operatorConsole.history.bus_status.slice(0, 2).map(bus => bus.latest_location)]"
      : source === "latest"
        ? "(operatorConsole.data.bus_status||[]).map(bus=>bus.latest_location).filter(usableFix)"
        : "[]"};
    const box=document.createElement("div"),size=map.getSize();
    Object.assign(box.style,{position:"fixed",left:"-5000px",width:size.x+"px",height:size.y+"px"});
    document.body.appendChild(box);
    const reference=L.map(box,{zoomAnimation:false,attributionControl:false});
    if(points.length) reference.fitBounds(L.latLngBounds(points.map(point=>[point.latitude,point.longitude])).pad(0.05),
      {maxZoom:16,animate:false});
    else reference.setView([20,78],4,{animate:false});
    reference.invalidateSize({pan:false});
    const view=item=>({zoom:item.getZoom(),center:[item.getCenter().lat,item.getCenter().lng],
      bounds:[item.getBounds().getSouth(),item.getBounds().getWest(),item.getBounds().getNorth(),item.getBounds().getEast()],
      size:[item.getSize().x,item.getSize().y]});
    const result={actual:view(map),expected:view(reference),points:points.map(point=>[point.latitude,point.longitude]),
      mode:operatorConsole.mode,range:[replay.start,replay.end],leaflet:L.version};
    reference.remove();box.remove();return result;
  })()`);
  assert.equal(result.leaflet, "1.9.4");
  assert.deepEqual(result.actual.size, result.expected.size, `${label}: identical map pixel dimensions`);
  assert.ok(result.actual.size[0] > 100 && result.actual.size[1] > 100);
  sameView(result.actual, result.expected, label);
  evidence.push({label, ...result});
  return result;
}
async function applyWindow(value) {
  await change("history-window", value);
  await click("apply-history");
  await settled();
}
async function unchangedView(label, expected) {
  await settled();
  const actual = await evaluate(viewExpression);
  sameView(actual, expected, label);
  assert.deepEqual(actual.size, expected.size, `${label}: unchanged map size`);
  assert.equal(await evaluate("operatorConsole.scene.referencePoints.length"), 0);
  assert.equal(await evaluate(`(() => {const notice=document.getElementById("fit-empty-notice");
    return !notice.hidden && notice.getBoundingClientRect().height > 0;})()`), true);
  assert.match(await evaluate('document.getElementById("fit-empty-notice").textContent'), /No zoom fit performed/);
  evidence.push({label, actual, expected, points: [], leaflet: await evaluate("L.version"),
    empty_period_view_preserved: true});
}
async function selectBus(id) {
  await evaluate(`document.querySelectorAll("#fleet-list .bus-select").forEach(input=>{
    if(input.checked !== (input.value===${JSON.stringify(id)})) input.click();
  })`);
  await settled();
}

(async () => {
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  await browser.launch(`http://127.0.0.1:${server.address().port}/`, {
    preload: `Date.now=()=>${fixtureNow};`,
  });
  const baseline = await fitMatches("desktop initial live / full 24-hour history");
  assert.equal(baseline.points.length, 8);
  for (const mode of ["playback", "live", "playback", "live"]) {
    await evaluate("void operatorConsole.scene.map.setView([28,84],12,{animate:false})");
    await click(`mode-${mode}`);
    await fitMatches(`manual inspection then ${mode}`);
  }
  await applyWindow("1");
  await fitMatches("explicit one-hour history filter");

  await applyWindow("24");
  holdNext = true;
  await change("history-window", "1");
  await click("apply-history");
  await browser.until("operatorConsole.busy");
  await evaluate("void operatorConsole.scene.map.setView([28,84],12,{animate:false})");
  const delayedManual = await evaluate(viewExpression);
  await releaseHeld("delayed filter");
  await settled();
  sameView(await evaluate(viewExpression), delayedManual,
    "late filter response preserves newer manual inspection");
  await click("mode-playback");
  await fitMatches("mode restores new filter reference after delayed response");

  await applyWindow("24");
  await change("replay-start", 2, "input");
  const trimmed = await fitMatches("inclusive playback start trim");
  assert.equal(trimmed.range[0], 2);
  assert.ok(trimmed.points.length < baseline.points.length);
  await click("mode-live");
  await fitMatches("trimmed range shared into live");
  await click("replay-reset");
  await fitMatches("explicit full range reset");

  invalidLatest = true;
  version += 1;
  await evaluate("operatorConsole.request({history:false})");
  await settled();
  await click("mode-live");
  await fitMatches("invalid latest retains historical reference");

  await selectBus(ids[1]);
  const selected = await fitMatches("selected Bus 2 historical geometry only");
  assert.equal(selected.points.length, 2);
  await click("selection-all");
  await settled();
  assert.deepEqual(requests.at(-1).searchParams.getAll("terminal_id"), []);
  await fitMatches("empty selection means all observed terminals");

  holdNext = true;
  const beforeRace = requests.length;
  version += 1;
  await click("sync-now");
  await browser.until("operatorConsole.busy");
  await change("history-window", "1");
  await click("apply-history");
  await change("history-window", "24");
  await click("apply-history");
  await evaluate("void operatorConsole.request({history:false});void operatorConsole.request({history:false})");
  await waitForHeld("race request counted only after fixture receipt");
  assert.equal(requests.length, beforeRace + 1);
  version += 1;
  holdNext = true;
  await releaseHeld("superseded race response");
  await releaseHeld("final race response");
  await settled();
  assert.equal(requests.length, beforeRace + 2);
  assert.equal(Date.parse(requests.at(-1).searchParams.get("to"))
    - Date.parse(requests.at(-1).searchParams.get("from")), 86400000);
  await fitMatches("single-flight final filter wins");

  await applyWindow("all");
  await click("history-older");
  await settled();
  assert.equal(requests.at(-1).searchParams.get("before_id"), "100");
  await fitMatches("older bounded history page");
  await click("history-newer");
  await settled();

  await applyWindow("24");
  await browser.send("Emulation.setDeviceMetricsOverride",
    {width: 390, height: 844, deviceScaleFactor: 1, mobile: true});
  await delay(250);
  await fitMatches("mobile resize recomputes full Leaflet reference");
  await evaluate("void operatorConsole.scene.map.setView([28,84],12,{animate:false})");
  await click("mode-playback");
  await fitMatches("mobile manual view then Playback");
  await click("mode-live");
  await fitMatches("mobile Live shares complete Playback viewport");

  const viewBeforeNoTracks = await evaluate(viewExpression);
  historyShape = "none";
  invalidLatest = false;
  await click("history-reload");
  await settled();
  await unchangedView("no period tracks preserve view despite valid latest-only positions", viewBeforeNoTracks);
  historyShape = "neutral";
  await click("history-reload");
  await settled();
  await unchangedView("no history and no latest preserve the same viewport", viewBeforeNoTracks);
  historyShape = "singleton";
  await click("history-reload");
  await settled();
  await click("mode-playback");
  const singleton = await fitMatches("one historical bus determines fit despite reference-only selected buses");
  assert.equal(singleton.points.length, 1, "only the loaded track determines the fit");
  assert.equal(await evaluate("operatorConsole.replay.pointsInRange().length"), 1);
  assert.equal(await evaluate("operatorConsole.scene.markers.size"), 3);

  historyShape = "empty";
  holdNext = true;
  await click("history-reload");
  await browser.until("operatorConsole.busy");
  await evaluate("void operatorConsole.scene.map.setView([28,84],12,{animate:false})");
  const pendingEmptyManual = await evaluate(viewExpression);
  await releaseHeld("pending empty response");
  await settled();
  sameView(await evaluate(viewExpression), pendingEmptyManual,
    "pending empty response preserves newer manual inspection");
  await click("mode-live");
  await unchangedView("empty inventory preserves inspection after pending filter", pendingEmptyManual);
  await click("mode-playback");
  await unchangedView("empty inventory keeps the same Playback viewport", pendingEmptyManual);

  assert.equal(evidence.length, 23, "all 23 independent real-viewport scenarios must run");
  assert.deepEqual(browser.errors, []);
  assert.equal(maximumActive, 1);
  console.log(JSON.stringify({
    browser: (await browser.send("Browser.getVersion", {}, null)).product,
    real_leaflet_viewports: evidence,
    browser_errors: browser.errors.length,
    maximum_concurrent_dashboard_requests: maximumActive,
    fixture_receipt_delay_ms: receiptDelayMs,
    delayed_dashboard_receipts: delayedReceipts,
    synthetic_only: true,
  }));
})().catch(error => {
  console.error(JSON.stringify({
    real_leaflet_viewports: evidence,
    browser_errors: browser.errors.length,
    maximum_concurrent_dashboard_requests: maximumActive,
  }));
  console.error(error);
  process.exitCode = 1;
}).finally(async () => {
  pendingReceipts.forEach(timer => clearTimeout(timer));
  held.splice(0).forEach(finish => finish());
  await browser.close();
  server.closeAllConnections();
  await new Promise(resolve => server.close(resolve));
});
