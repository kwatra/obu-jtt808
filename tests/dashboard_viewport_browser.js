"use strict";

// Real Chromium + vendored Leaflet, using only Node's built-in HTTP/CDP clients.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const http = require("node:http");
const {spawn} = require("node:child_process");

const assets = path.resolve(process.argv[2]);
const browserPath = process.argv[3];
const profile = fs.mkdtempSync(path.join(os.tmpdir(), "jtt808-viewport-"));
const terminal = "000000000001";
let latestLatitude = 13.3;
let noLiveFix = false;
const errors = [];
const requests = [];
const fixtureNow = Date.now();
const iso = offset => new Date(fixtureNow + offset).toISOString();
function snapshot(url) {
  const from = Date.parse(url.searchParams.get("from"));
  const to = Date.parse(url.searchParams.get("to"));
  const broad = to - from > 23 * 3600000;
  const points = [0, 1, 2, 3].map(index => ({
    terminal_id: terminal, latitude: 12 + index * (broad ? 0.4 : 0.002),
    longitude: 77 + index * (broad ? 0.5 : 0.002),
    gps_time: iso((-4 + index) * 60000), received_at: iso((-4 + index) * 60000),
    positioned: true, speed_kph: 20, direction_degrees: 90, flags: {},
  }));
  return {
    generated_at: iso(0), server: {ready: true}, filters: {terminal_ids: []},
    terminals: [{terminal_id: terminal}], locations: [],
    trails: [{terminal_id: terminal, route_number: null, points}],
    bus_status: [{
      terminal_id: terminal, last_ping: {received_at: iso(0), message_id: "0x0200", accepted: true},
      latest_location: noLiveFix ? null : {...points[3], latitude: latestLatitude},
    }],
    latest_valid_location: null, latest_observed_location: null, thresholds: {},
    device_activity: {}, device_details: [], message_breakdown: [],
    counts: {locations: 0, received: 4, accepted: 4, rejected: 0, auth_successes: 1,
      heartbeats: 0, duplicates: 0, timestamp_conflicts: 0},
    connections: {active: 1, opened_since_start: 1},
    pagination: {has_more: false}, map: {external_tiles_enabled: false},
  };
}
const server = http.createServer((request, response) => {
  const url = new URL(request.url, "http://127.0.0.1");
  if (url.pathname === "/api/dashboard") {
    requests.push(url.toString());
    response.writeHead(200, {"Content-Type": "application/json", "Cache-Control": "no-store"});
    response.end(JSON.stringify(snapshot(url)));
    return;
  }
  const name = url.pathname === "/" ? "index.html" : url.pathname.replace(/^\/assets\//, "");
  if (!["index.html", "dashboard.js", "dashboard.css", "leaflet.js", "leaflet.css"].includes(name)) {
    response.writeHead(404); response.end(); return;
  }
  response.writeHead(200, {
    "Content-Type": name.endsWith(".js") ? "text/javascript" : name.endsWith(".css") ? "text/css" : "text/html",
    "Cache-Control": "no-store",
  });
  response.end(fs.readFileSync(path.join(assets, name)));
});

let browser;
let socket;
let nextId = 0;
const pending = new Map();
function send(method, params = {}, sessionId) {
  return new Promise((resolve, reject) => {
    const id = ++nextId;
    const timeout = setTimeout(() => { pending.delete(id); reject(new Error(`CDP timeout: ${method}`)); }, 15000);
    pending.set(id, {resolve, reject, timeout});
    socket.send(JSON.stringify({id, method, params, sessionId}));
  });
}
let session;
async function evaluate(expression) {
  const result = await send("Runtime.evaluate", {expression, awaitPromise: true, returnByValue: true}, session);
  assert.equal(result.exceptionDetails, undefined, JSON.stringify(result.exceptionDetails));
  return result.result.value;
}
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
async function settled() {
  for (let attempt = 0; attempt < 80; attempt += 1) {
    if (await evaluate("typeof state !== 'undefined' && state.map !== null && !state.loading")) {
      await delay(100);
      return;
    }
    await delay(50);
  }
  throw new Error("Dashboard failed to initialize");
}
const viewportScript = `(() => {
  const map = state.map;
  const view = m => ({zoom:m.getZoom(), center:[m.getCenter().lat,m.getCenter().lng],
    bounds:[m.getBounds().getSouth(),m.getBounds().getWest(),m.getBounds().getNorth(),m.getBounds().getEast()]});
  const points = playbackPointsInRange(state.playbackTracks,state.playbackTimes,
    state.playbackRangeStart,state.playbackRangeEnd).map(p => [p.latitude,p.longitude]);
  const container = document.createElement("div");
  const size = map.getSize();
  Object.assign(container.style,{position:"fixed",left:"-5000px",width:size.x+"px",height:size.y+"px"});
  document.body.appendChild(container);
  const reference = L.map(container,{zoomAnimation:false,attributionControl:false});
  reference.fitBounds(L.latLngBounds(points).pad(0.05),{maxZoom:16,animate:false});
  // Compare settled pixel centers, not Leaflet's pre-invalidation cached center.
  reference.invalidateSize({pan:false});
  const result = {actual:view(map),playbackReference:view(reference),range:byId("range-filter").value,
    live:state.liveMode,size:[size.x,size.y],leaflet:L.version};
  reference.remove(); container.remove();
  return result;
})()`;
const evidence = [];
async function matchesPlayback(label) {
  await settled();
  const result = await evaluate(viewportScript);
  evidence.push({label, ...result});
  assert.equal(result.leaflet, "1.9.4");
  assert.equal(result.actual.zoom, result.playbackReference.zoom, `${label}: real Leaflet zoom`);
  for (const field of ["center", "bounds"]) {
    result.actual[field].forEach((value, index) => {
      assert.ok(Math.abs(value - result.playbackReference[field][index]) < 1e-8,
        `${label}: ${field}[${index}] ${value} != Playback ${result.playbackReference[field][index]}`);
    });
  }
}

(async () => {
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  browser = spawn(browserPath, ["--headless=new", "--disable-gpu", "--no-first-run",
    "--no-default-browser-check", "--remote-debugging-port=0", "--remote-debugging-address=127.0.0.1",
    "--window-size=1440,1000", "--user-data-dir=" + profile, "about:blank"], {stdio: ["ignore", "ignore", "pipe"]});
  const endpoint = await new Promise((resolve, reject) => {
    let output = "";
    const timeout = setTimeout(() => reject(new Error("Browser did not expose CDP")), 20000);
    browser.once("error", reject);
    browser.stderr.on("data", data => {
      output += data.toString();
      const match = output.match(/DevTools listening on (ws:\/\/[^\s]+)/);
      if (match) { clearTimeout(timeout); resolve(match[1]); }
    });
  });
  socket = new WebSocket(endpoint);
  await new Promise((resolve, reject) => { socket.addEventListener("open", resolve); socket.addEventListener("error", reject); });
  socket.addEventListener("message", event => {
    const message = JSON.parse(event.data);
    if (message.method === "Runtime.exceptionThrown") errors.push(message.params.exceptionDetails);
    const callback = pending.get(message.id);
    if (!callback) return;
    pending.delete(message.id);
    clearTimeout(callback.timeout);
    if (message.error) callback.reject(new Error(JSON.stringify(message.error)));
    else callback.resolve(message.result);
  });
  const target = await send("Target.createTarget", {url: "about:blank"});
  session = (await send("Target.attachToTarget", {targetId: target.targetId, flatten: true})).sessionId;
  await send("Runtime.enable", {}, session);
  await send("Page.enable", {}, session);
  await send("Page.navigate", {url: `http://127.0.0.1:${server.address().port}/`}, session);
  await matchesPlayback("initial Last 24 hours Live");
  for (const id of ["playback-mode", "live-mode", "playback-mode", "live-mode"]) {
    await evaluate(`byId("${id}").click()`);
    await matchesPlayback(id);
  }
  await evaluate('byId("range-filter").value="1"; byId("apply-filter").click()');
  await matchesPlayback("one-hour Live filter");
  await evaluate('byId("range-filter").value="24"; byId("apply-filter").click()');
  await matchesPlayback("back to Last 24 hours Live");
  await evaluate('state.map.setView([14,79],12,{animate:false}); byId("playback-mode").click()');
  await matchesPlayback("manual Live inspection then Playback restores full range");
  await evaluate('state.map.setView([14,79],13,{animate:false}); byId("live-mode").click()');
  await matchesPlayback("manual Playback inspection then Live restores full range");
  latestLatitude = 15;
  await evaluate("loadDashboard()");
  await matchesPlayback("Live refresh moves latest marker, not Playback viewport");
  noLiveFix = true;
  await evaluate("loadDashboard()");
  await matchesPlayback("invalid latest fix retains historical viewport");
  await evaluate('byId("playback-range-start").value="2"; byId("playback-range-start").dispatchEvent(new Event("input"))');
  await matchesPlayback("explicit Playback range fit");
  await evaluate('byId("live-mode").click()');
  await matchesPlayback("range fit carried to Live with no latest fix");
  await send("Page.reload", {}, session);
  await delay(200);
  await matchesPlayback("initial Last 24 hours with history but no latest fix");
  assert.equal(errors.length, 0, JSON.stringify(errors));
  assert.ok(requests.length >= 5);
  console.log(JSON.stringify({
    real_browser_viewports: evidence, browser_errors: errors.length,
    browser_version: (await send("Browser.getVersion")).product,
  }));
})().catch(error => {
  console.error(JSON.stringify({real_browser_viewports: evidence}));
  console.error(error);
  process.exitCode = 1;
}).finally(async () => {
  socket?.close();
  if (browser && browser.exitCode === null) {
    const exited = new Promise(resolve => browser.once("exit", resolve));
    browser.kill();
    await exited;
  }
  await new Promise(resolve => server.close(resolve));
  fs.rmSync(profile, {recursive: true, force: true, maxRetries: 10, retryDelay: 100});
});
