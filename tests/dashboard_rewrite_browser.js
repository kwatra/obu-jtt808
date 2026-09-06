"use strict";

// No DOM/Leaflet mocks: same-origin synthetic HTTP, real Chromium, real vendored Leaflet.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const http = require("node:http");
const {spawn} = require("node:child_process");

const assets = path.resolve(process.argv[2]);
const browserPath = process.argv[3];
const profile = fs.mkdtempSync(path.join(process.cwd(), ".dashboard-rewrite-browser-"));
const CSP = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'";
const ids = ["000000000001", "000000000002", "000000000003", "000000000004"];
const fixtureNow = Date.parse("2026-06-15T00:00:00Z");
const iso = offset => new Date(fixtureNow + offset).toISOString();
const untrusted = "<img src=x onerror=\"globalThis.injectionExecuted=true\"><script>globalThis.injectionExecuted=true</script>";
let version = 0;
let invalidLatest = false;
let historyShape = "normal";
let oldReplayOutlier = false;
let earlierIdentity = false;
let failDashboard = false;
let failEvents = false;
let holdNext = false;
let active = 0;
let maximumActive = 0;
const held = [];
const requests = [];
const eventRequests = [];
const evidence = [];
const viewportFailures = [];
const errors = [];
const network = [];
const startedAt = Date.now();
const diagnostics = {stage: "fixture setup", http: [], commands: [], lifecycle: []};
function diagnosticRecord(list, entry) {
  list.push({at_ms: Date.now() - startedAt, ...entry});
  if (list.length > 40) list.shift();
}
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
async function waitForHeld(label) {
  // Browser-side busy is set before the HTTP request reaches the fixture server.
  for (let attempt = 0; attempt < 120 && !held.length; attempt += 1) await delay(20);
  assert.equal(held.length, 1, `${label}: fixture server received exactly one held request`);
}
function point(terminal, offset, latitude, longitude, extra = {}) {
  return {terminal_id: terminal, gps_time: iso(offset), received_at: iso(offset + 1000),
    latitude, longitude, positioned: true, flags: {}, speed_kph: 22,
    speed_source: "obu", direction_degrees: 90, route_number: "17", ...extra};
}
function snapshot(url) {
  const selected = url.searchParams.getAll("terminal_id");
  const visible = id => !selected.length || selected.includes(id);
  const from = url.searchParams.get("from");
  const to = url.searchParams.get("to");
  const narrow = Date.parse(to) - Date.parse(from) < 2 * 3600000;
  const base = narrow ? 0.002 : 0.4;
  const older = url.searchParams.has("before_id");
  const shift = older ? -0.7 : 0;
  let trails = [
    {terminal_id: ids[0], route_number: "17", points: [0, 1, 2].map(i =>
      point(ids[0], (-8 + i) * 60000, 12 + base * i + shift, 77 + base * i))},
    {terminal_id: ids[0], route_number: "17", points: [0, 1].map(i =>
      point(ids[0], (-3 + i) * 60000, 14 + base * i + shift, 79 + base * i))},
    {terminal_id: ids[1], route_number: "19", points: [0, 1].map(i =>
      point(ids[1], (-7 + i) * 60000, 19 + base * i + shift, 72 + base * i))},
  ].filter(trail => visible(trail.terminal_id));
  let locations = [...trails.flatMap(trail => trail.points),
    point(ids[3], -4 * 60000, 17, 75),
    point(ids[2], -60000, 0, 0, {flags: {zero_coordinate: true}})].filter(row => visible(row.terminal_id));
  if (["none", "neutral", "empty"].includes(historyShape)) { trails = []; locations = []; }
  if (historyShape === "singleton") {
    trails = [];
    locations = [point(ids[3], -4 * 60000, 17, 75)].filter(row => visible(row.terminal_id));
  }
  const latest = [
    point(ids[0], -2000, 25 + version / 100, 85, invalidLatest ? {positioned: false, flags: {unpositioned: true}} : {}),
    point(ids[1], -8 * 3600000, 23, 80),
    point(ids[2], -1000, 0, 0, {flags: {zero_coordinate: true}}),
    null,
  ];
  const inventory = historyShape === "empty" ? [] : earlierIdentity ? ["000000000000", ...ids] : ids;
  const observed_buses = ids.map((terminal_id, index) => ({
    terminal_id,
    last_ping: index === 3 ? null : {received_at: iso(index === 0 ? 0 : index === 1 ? -120000 : -1000),
      message_id: "0x0200", accepted: index !== 2, error_code: index === 2 ? "checksum_mismatch" : null},
    latest_location: historyShape === "neutral" ? null : latest[index],
  })).filter(() => historyShape !== "empty");
  if (earlierIdentity && historyShape !== "empty") {
    observed_buses.push({terminal_id: "000000000000", last_ping: {received_at: iso(0), accepted: false}, latest_location: null});
  }
  const bus_status = observed_buses.filter(bus => visible(bus.terminal_id));
  return {
    generated_at: iso(version * 100), fixture_version: version, preview: true,
    server: {ready: true, database: "synthetic", listeners: ["tcp"], configured_devices: 0},
    filters: {terminal_ids: selected, scope: url.searchParams.get("scope") || "window", from, to},
    terminals: inventory.map(terminal_id => ({terminal_id, accepted_frames: 8, rejected_frames: 1, last_received_at: iso(0)})),
    bus_status, observed_buses, locations, trails,
    playback: {scope: url.searchParams.get("playback") || "all", per_bus_limit: 200,
      locations: oldReplayOutlier ? [...locations, point(ids[2], -48 * 3600000, -45, -120)] : locations, trails,
      buses: bus_status.map(bus => ({terminal_id: bus.terminal_id, has_more: false}))},
    latest_valid_location: point(ids[0], -3600000, 11, 76),
    latest_observed_location: locations[locations.length - 1] || null,
    device_details: [{terminal_id: ids[0], registration: {manufacturer: untrusted, terminal_model: "Synthetic", received_at: iso(-3600000)}}],
    device_activity: {}, message_breakdown: [], thresholds: {stale_after_seconds: 300, clock_skew_seconds: 300},
    counts: {locations: locations.length + (older || historyShape === "empty" ? 0 : 10), received: 24, accepted: 20, rejected: 4,
      auth_successes: 1, heartbeats: 2, duplicates: 1, timestamp_conflicts: 0},
    connections: {active: 1, opened_since_start: 2},
    pagination: {has_more: !older && historyShape === "normal", next_before_id: older ? null : 100},
    map: {external_tiles_enabled: false, tile_url: ""},
  };
}
const server = http.createServer((request, response) => {
  const url = new URL(request.url, "http://127.0.0.1");
  diagnosticRecord(diagnostics.http, {path: url.pathname});
  if (url.pathname === "/api/dashboard") {
    requests.push(url);
    active += 1;
    maximumActive = Math.max(maximumActive, active);
    response.once("finish", () => { active -= 1; });
    const payload = snapshot(url);
    const failure = failDashboard;
    failDashboard = false;
    const finish = () => {
      response.writeHead(failure ? 503 : 200, {"Content-Type": "application/json", "Cache-Control": "no-store"});
      response.end(JSON.stringify(failure ? {error: "Synthetic dashboard outage"} : payload));
    };
    if (holdNext) { holdNext = false; held.push(finish); } else finish();
    return;
  }
  if (url.pathname === "/api/logs") {
    eventRequests.push(url);
    const failure = failEvents;
    failEvents = false;
    response.writeHead(failure ? 503 : 200, {"Content-Type": "application/json", "Cache-Control": "no-store"});
    response.end(JSON.stringify(failure ? {error: "Synthetic events outage"} : {
      entries: [{id: url.searchParams.has("before_id") ? 4 : 8, received_at: iso(-1000),
        terminal_id: ids[2], accepted: false, error_code: untrusted}],
      pagination: {has_older: !url.searchParams.has("before_id"), next_before_id: 8},
      redacted_fields: ["raw_body", "auth_material"],
    }));
    return;
  }
  const name = url.pathname === "/" ? "index.html" : url.pathname.replace(/^\/assets\//, "");
  if (!["index.html", "dashboard.js", "dashboard.css", "leaflet.js", "leaflet.css"].includes(name)) {
    response.writeHead(404); response.end(); return;
  }
  response.writeHead(200, {
    "Content-Type": name.endsWith(".js") ? "text/javascript" : name.endsWith(".css") ? "text/css" : "text/html",
    "Content-Security-Policy": CSP, "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
  });
  response.end(fs.readFileSync(path.join(assets, name)));
});

let browser;
let socket;
let session;
let nextId = 0;
const pending = new Map();
function send(method, params = {}, sessionId = session) {
  return new Promise((resolve, reject) => {
    const id = ++nextId;
    const command = {id, method, sessionId, expression: params.expression?.slice(0, 240), status: "pending"};
    diagnosticRecord(diagnostics.commands, command);
    const trace = diagnostics.commands[diagnostics.commands.length - 1];
    const timeout = setTimeout(() => {
      trace.status = "timeout"; pending.delete(id); reject(new Error(`CDP timeout: ${method}`));
    }, 15000);
    pending.set(id, {resolve, reject, timeout, trace});
    socket.send(JSON.stringify({id, method, params, sessionId}));
  });
}
async function evaluate(expression) {
  const result = await send("Runtime.evaluate", {expression, awaitPromise: true, returnByValue: true});
  assert.equal(result.exceptionDetails, undefined, JSON.stringify(result.exceptionDetails));
  return result.result.value;
}
async function until(expression, label = expression) {
  for (let attempt = 0; attempt < 120; attempt += 1) {
    if (await evaluate(expression)) return;
    await delay(40);
  }
  throw new Error(`Timed out: ${label}`);
}
async function settled() {
  await until("typeof operatorConsole !== 'undefined' && operatorConsole.scene?.map && operatorConsole.data && !operatorConsole.busy");
  await delay(80);
}
const click = id => evaluate(`document.getElementById(${JSON.stringify(id)}).click()`);
async function change(id, value, event = "change") {
  await evaluate(`(() => {const input=document.getElementById(${JSON.stringify(id)});
    input.value=${JSON.stringify(String(value))}; input.dispatchEvent(new Event(${JSON.stringify(event)}, {bubbles:true}));})()`);
}
async function escapeDialog(id) {
  assert.equal(await evaluate(`document.getElementById(${JSON.stringify(id)}).open`), true);
  await send("Input.dispatchKeyEvent", {type: "keyDown", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27});
  await send("Input.dispatchKeyEvent", {type: "keyUp", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27});
  await until(`!document.getElementById(${JSON.stringify(id)}).open`, `native Escape closes ${id}`);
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
    actual[field].forEach((value, index) => assert.ok(Math.abs(value - expected[field][index]) < 1e-8,
      `${label}: ${field}[${index}] ${value} != ${expected[field][index]}`));
  }
}
async function fitMatches(label, source = "history") {
  diagnostics.stage = `viewport: ${label}`;
  await settled();
  const result = await evaluate(`(() => {
    const map=operatorConsole.scene.map, replay=operatorConsole.replay;
    const points=${source === "window" ? "operatorConsole.history.locations.filter(usableFix)" : source === "history" ? "replay.pointsInRange()" : source === "references"
      ? "[...operatorConsole.history.locations, ...operatorConsole.history.bus_status.slice(0, 2).map(bus => bus.latest_location)]"
      : source === "latest" ? "(operatorConsole.data.bus_status || []).map(bus=>bus.latest_location).filter(usableFix)" : "[]"};
    const box=document.createElement("div"), size=map.getSize();
    Object.assign(box.style,{position:"fixed",left:"-5000px",width:size.x+"px",height:size.y+"px"});
    document.body.appendChild(box);
    const reference=L.map(box,{zoomAnimation:false,attributionControl:false});
    if(points.length) reference.fitBounds(L.latLngBounds(points.map(p=>[p.latitude,p.longitude])).pad(0.05),{maxZoom:16,animate:false});
    else reference.setView([20,78],4,{animate:false});
    reference.invalidateSize({pan:false});
    const view=m=>({zoom:m.getZoom(),center:[m.getCenter().lat,m.getCenter().lng],
      bounds:[m.getBounds().getSouth(),m.getBounds().getWest(),m.getBounds().getNorth(),m.getBounds().getEast()],
      size:[m.getSize().x,m.getSize().y]});
    const result={actual:view(map),expected:view(reference),points:points.map(p=>[p.latitude,p.longitude]),
      mode:operatorConsole.mode,range:[replay.start,replay.end],leaflet:L.version};
    reference.remove();box.remove();return result;
  })()`);
  assert.equal(result.leaflet, "1.9.4");
  assert.deepEqual(result.actual.size, result.expected.size, `${label}: same actual map pixel size`);
  assert.ok(result.actual.size[0] > 100 && result.actual.size[1] > 100, `${label}: rendered map`);
  evidence.push({label, ...result});
  // Keep collecting independent scenarios; all exact-fit failures fail the run below.
  try { sameView(result.actual, result.expected, label); }
  catch (error) { viewportFailures.push(error.message); }
  return result;
}
async function markers() {
  return evaluate(`(() => {const out=[];operatorConsole.scene.map.eachLayer(layer=>{
    if(layer instanceof L.Marker) out.push({text:layer.getElement()?.textContent,
      latitude:layer.getLatLng().lat,longitude:layer.getLatLng().lng});});return out;})()`);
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
  assert.equal(await evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), true);
  evidence.push({label, actual, expected, points: [], leaflet: await evaluate("L.version"),
    empty_period_view_preserved: true});
}
async function applyWindow(value) {
  await change("history-window", value);
  await click("apply-history");
  await settled();
}
async function selectBus(id) {
  await evaluate(`document.querySelectorAll("#fleet-list .bus-select").forEach(input=>{
    if(input.checked !== (input.value===${JSON.stringify(id)})) input.click();})`);
  await settled();
}

(async () => {
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  diagnostics.stage = "launching browser";
  browser = spawn(browserPath, ["--headless=new", "--disable-gpu", "--no-first-run",
    "--no-default-browser-check", "--remote-debugging-port=0", "--remote-debugging-address=127.0.0.1",
    "--window-size=1440,1050", "--user-data-dir=" + profile, "about:blank"],
  {stdio: ["ignore", "ignore", "pipe"]});
  const endpoint = await new Promise((resolve, reject) => {
    let output = "";
    const timeout = setTimeout(() => reject(new Error("Browser did not expose CDP")), 20000);
    browser.once("error", error => { clearTimeout(timeout); reject(error); });
    browser.stderr.on("data", data => {
      output += data.toString();
      const match = output.match(/DevTools listening on (ws:\/\/[^\s]+)/);
      if (match) { clearTimeout(timeout); resolve(match[1]); }
    });
  });
  diagnostics.stage = "connecting CDP";
  socket = new WebSocket(endpoint);
  await new Promise((resolve, reject) => {
    socket.addEventListener("open", resolve); socket.addEventListener("error", reject);
  });
  socket.addEventListener("message", event => {
    const message = JSON.parse(event.data);
    if (message.method === "Runtime.exceptionThrown") errors.push(message.params.exceptionDetails);
    if (message.method === "Network.requestWillBeSent") network.push(message.params.request.url);
    if (["Page.frameNavigated", "Page.domContentEventFired", "Page.loadEventFired",
      "Runtime.executionContextCreated", "Runtime.executionContextDestroyed",
      "Inspector.targetCrashed", "Target.detachedFromTarget"].includes(message.method)) {
      diagnosticRecord(diagnostics.lifecycle, {method: message.method,
        url: message.params.frame?.url, context_id: message.params.context?.id,
        sessionId: message.sessionId});
    }
    const callback = pending.get(message.id);
    if (!callback) return;
    pending.delete(message.id); clearTimeout(callback.timeout);
    callback.trace.status = message.error ? "error" : "complete";
    if (message.error) callback.reject(new Error(JSON.stringify(message.error)));
    else callback.resolve(message.result);
  });
  diagnostics.stage = "creating and attaching target";
  const target = await send("Target.createTarget", {url: "about:blank"});
  session = (await send("Target.attachToTarget", {targetId: target.targetId, flatten: true})).sessionId;
  await send("Runtime.enable");
  await send("Page.enable");
  await send("Network.enable");
  await send("Emulation.setTimezoneOverride", {timezoneId: "America/Los_Angeles"});
  await send("Page.addScriptToEvaluateOnNewDocument", {source: `
    Date.now=()=>${fixtureNow};
    window.__dashboardIntervals=[]; window.__cspViolations=[];
    const originalInterval=window.setInterval.bind(window);
    window.setInterval=(callback,ms,...args)=>{
      window.__dashboardIntervals.push({callback,ms});return originalInterval(callback,ms,...args);
    };
    document.addEventListener("securitypolicyviolation",event=>window.__cspViolations.push(event.violatedDirective));
  `});
  diagnostics.stage = "navigating to fixture";
  await send("Page.navigate", {url: `http://127.0.0.1:${server.address().port}/`});
  diagnostics.stage = "waiting for first dashboard snapshot";
  await settled();
  diagnostics.stage = "initial rendered assertions";
  assert.equal(await evaluate('Intl.DateTimeFormat().resolvedOptions().timeZone'), "America/Los_Angeles");
  const initial = await evaluate(`({
    mode:operatorConsole.mode,window:document.getElementById("history-window").value,
    sort:document.getElementById("fleet-sort").value,order:document.getElementById("fleet-order").value,
    ist:document.getElementById("snapshot-time").textContent,
    preview:!document.getElementById("preview-notice").hidden,
    pressed:document.getElementById("mode-live").getAttribute("aria-pressed"),
    timeline:document.getElementById("replay-cursor").min
  })`);
  assert.deepEqual({...initial, ist: undefined, timeline: undefined},
    {mode: "live", window: "24", sort: "ping", order: "desc", preview: true, pressed: "true", ist: undefined, timeline: undefined});
  assert.match(initial.ist, /15 Jun 2026.*05:30:00 IST/);
  assert.equal(Number(initial.timeline), fixtureNow - 8 * 60000, "cursor is a millisecond timestamp, not an index");
  assert.equal(await evaluate('(()=>{const ids=[...document.querySelectorAll("[id]")].map(node=>node.id);return new Set(ids).size===ids.length;})()'), true);
  assert.equal(await evaluate('document.getElementById("map-canvas").getAttribute("role")'), "region");
  assert.equal(await evaluate('Boolean(document.querySelector(\'a[href="#workspace"]\'))'), true);
  assert.equal(Date.parse(requests[0].searchParams.get("to")) - Date.parse(requests[0].searchParams.get("from")), 86400000);
  assert.deepEqual(requests[0].searchParams.getAll("terminal_id"), []);
  assert.equal(requests[0].searchParams.get("playback"), "window", "playback starts inside the report period");
  assert.equal(await evaluate('document.getElementById("replay-window").value'), "window");
  const baseline = await fitMatches("desktop initial live / full 24-hour history");
  assert.equal(baseline.points.length, 8, "seven segment observations plus one singleton; invalid report excluded");
  oldReplayOutlier = true;
  await applyWindow("24");
  await change("replay-window", "all");
  await settled();
  assert.ok(await evaluate(`operatorConsole.replay.times[0] < ${fixtureNow - 86400000}`),
    "all-retained replay still contains the older bus");
  const periodFit = await fitMatches("24h zoom excludes a distant 48h replay bus", "window");
  sameView(periodFit.actual, baseline.actual, "out-of-period replay cannot widen the fitted viewport");
  await change("history-window", "all");
  await settled();
  assert.equal(await evaluate("operatorConsole.history.filters.scope"), "all",
    "a period preset applies without another Apply click");
  const allPeriod = await fitMatches("all-time preset includes the older bus without an Apply click");
  assert.equal(allPeriod.points.length, 9);
  await change("replay-start", 1, "input");
  assert.equal(await evaluate(`operatorConsole.scene.markers.get(${JSON.stringify(ids[2])}).kind`), "outside-range");
  const noReferenceFit = await fitMatches("trim excludes distant reference even in an all-time report window");
  assert.equal(noReferenceFit.points.length, 8);
  sameView(noReferenceFit.actual, baseline.actual, "outside-range reference never widens the fit");
  await change("history-window", "24");
  await settled();
  const presetFit = await fitMatches("24h preset fits only its tracks without an Apply click", "window");
  sameView(presetFit.actual, baseline.actual, "new preset immediately replaces the old all-time fit");
  assert.equal(await evaluate('document.getElementById("replay-window").value'), "window");
  assert.equal(await evaluate(`operatorConsole.replay.times.every(time =>
    time >= Date.parse(operatorConsole.history.filters.from) && time <= Date.parse(operatorConsole.history.filters.to))`), true,
  "selecting 24h also bounds the playback clock despite an older report in the fixture payload");
  await click("mode-live");
  oldReplayOutlier = false;
  await applyWindow("24");
  assert.equal((await markers()).length, 2);
  const cards = await evaluate('[...document.querySelectorAll("#fleet-list [data-bus]")].map(node=>({id:node.dataset.bus,text:node.textContent,aria:node.getAttribute("aria-label")}))');
  assert.deepEqual(cards.map(card => card.id), [ids[0], ids[2], ids[1], ids[3]]);
  assert.match(cards[1].text, /Recent contact/);
  assert.match(cards[1].text, /Last ping rejected/);
  assert.match(cards[1].text, /no usable fix/i);
  assert.match(cards[2].text, /No recent contact/);
  assert.match(cards[2].text, /Stale GPS time/);
  assert.match(cards[3].text, /Unknown/);
  await send("Emulation.setEmulatedMedia", {features: [{name: "prefers-reduced-motion", value: "no-preference"}]});
  holdNext = true;
  const cardMotion = await evaluate(`(() => {
    const card=document.querySelector('[data-bus="${ids[0]}"]');
    const input=card.querySelector(".bus-select"),list=document.getElementById("fleet-list");
    window.__selectionCheckbox=input;
    input.focus({preventScroll:true});
    const scroll=list.scrollTop;
    input.click();
    const ordered=[...list.children].map(node=>({id:node.dataset.bus,selected:node.querySelector("input").checked}));
    const animation=card.getAnimations()[0];
    animation.pause();animation.currentTime=0;
    const start=card.getBoundingClientRect().top;
    animation.currentTime=160;
    const middle=card.getBoundingClientRect().top;
    animation.currentTime=320;
    const end=card.getBoundingClientRect().top;
    animation.currentTime=160;
    const beforeReverse=card.getBoundingClientRect().top;
    input.click();
    const afterReverse=card.getBoundingClientRect().top;
    const focusRetained=document.activeElement===input;
    operatorConsole.cardAnimations.forEach(item=>item.finish());
    return {start,middle,end,beforeReverse,afterReverse,ordered,focusRetained,
      sameCheckbox:card.querySelector("input")===input,scrollPreserved:list.scrollTop===scroll,
      reportOpened:document.getElementById("report-dialog").open,
      duration:animation.effect.getTiming().duration};
  })()`);
  assert.deepEqual(cardMotion.ordered.map(item => item.id), [ids[2], ids[1], ids[3], ids[0]]);
  assert.deepEqual(cardMotion.ordered.map(item => item.selected), [true, true, true, false]);
  assert.ok(cardMotion.start < cardMotion.middle && cardMotion.middle < cardMotion.end, "unchecked card slides down through intermediate positions");
  assert.ok(Math.abs(cardMotion.beforeReverse - cardMotion.afterReverse) < 1, "rapid reversal starts at the current painted position without a jump");
  assert.equal(cardMotion.duration, 320);
  assert.equal(cardMotion.focusRetained, true);
  assert.equal(cardMotion.sameCheckbox, true);
  assert.equal(cardMotion.scrollPreserved, true);
  assert.equal(cardMotion.reportOpened, false, "selection must not open a report");
  await waitForHeld("inline selection animation");
  held.shift()(); await settled();
  assert.equal(await evaluate(`document.querySelector('[data-bus="${ids[0]}"] input')===window.__selectionCheckbox`), true,
    "response repaint retains the focused control");
  assert.equal(await evaluate("document.activeElement===window.__selectionCheckbox"), true,
    "response repaint retains keyboard focus");
  await send("Emulation.setEmulatedMedia", {features: [{name: "prefers-reduced-motion", value: "reduce"}]});
  await click("selection-none"); await settled();
  assert.equal(await evaluate('document.querySelectorAll("#fleet-list .bus-select").length'), 4);
  assert.equal(await evaluate('document.querySelectorAll("#fleet-list .bus-select:checked").length'), 0);
  assert.equal(await evaluate("operatorConsole.cardAnimations.size"), 0);
  assert.equal((await markers()).length, 0);
  await click("selection-all"); await settled();
  assert.equal(await evaluate('document.querySelectorAll("#fleet-list .bus-select:checked").length'), 4);
  await evaluate(`document.querySelector('[data-bus="${ids[0]}"] .bus-select').focus({preventScroll:true})`);
  await send("Input.dispatchKeyEvent", {type: "keyDown", key: " ", code: "Space", windowsVirtualKeyCode: 32});
  await send("Input.dispatchKeyEvent", {type: "keyUp", key: " ", code: "Space", windowsVirtualKeyCode: 32});
  await settled();
  assert.equal(await evaluate(`document.querySelector('[data-bus="${ids[0]}"] input').checked`), false);
  assert.equal(await evaluate("operatorConsole.cardAnimations.size"), 0, "reduced-motion changes reorder without animation");
  await click("selection-all"); await settled();
  await send("Emulation.setEmulatedMedia", {features: [{name: "prefers-reduced-motion", value: "no-preference"}]});
  await change("fleet-sort", "bus");
  await change("fleet-order", "asc");
  assert.deepEqual(await evaluate('[...document.querySelectorAll("#fleet-list [data-bus]")].map(node=>node.dataset.bus)'), ids);
  await change("fleet-sort", "ping");
  await change("fleet-order", "desc");
  await evaluate(`window.__stationaryMarker=operatorConsole.scene.markers.get("${ids[1]}").marker;
    window.__stationaryMoves=0;window.__stationaryMarker.on("move",()=>window.__stationaryMoves++);
    window.__stationaryCard=document.querySelector('[data-bus="${ids[1]}"]');`);
  await evaluate("operatorConsole.request({history:false})");
  await settled();
  const beforeAgeTick = requests.length;
  const beforeAgeView = await evaluate(viewExpression);
  await evaluate('window.__dashboardIntervals.find(item=>item.ms===1000).callback()');
  assert.equal(requests.length, beforeAgeTick, "age repaint is local, not another HTTP request");
  assert.equal(await evaluate(`operatorConsole.scene.markers.get("${ids[1]}").marker===window.__stationaryMarker`), true);
  assert.equal(await evaluate("window.__stationaryMoves"), 0, "unchanged coordinates do not produce Leaflet move events");
  assert.equal(await evaluate(`document.querySelector('[data-bus="${ids[1]}"]')===window.__stationaryCard`), true);
  sameView(await evaluate(viewExpression), beforeAgeView, "age repaint cannot move the map");
  await change("fleet-sort", "contact");
  assert.deepEqual(await evaluate('[...document.querySelectorAll("#fleet-list [data-bus]")].map(node=>node.dataset.bus)'), [ids[0], ids[2], ids[1], ids[3]]);
  await evaluate(`window.__savedClock=operatorConsole.clock;
    operatorConsole.clock={server:${fixtureNow + 60001},monotonic:performance.now()};
    window.__dashboardIntervals.find(item=>item.ms===1000).callback();`);
  assert.deepEqual(await evaluate('[...document.querySelectorAll("#fleet-list [data-bus]")].map(node=>node.dataset.bus)'), ids,
    "one-second repaint reclassifies contact and sorts ties by terminal");
  assert.equal(await evaluate('document.querySelectorAll("#fleet-list .contact-dot.recent").length'), 0);
  assert.equal(await evaluate('document.querySelectorAll(".map-bus-label .contact-dot.recent").length'), 0);
  assert.match(await evaluate(`document.querySelector('[data-bus="${ids[0]}"]').textContent`), /1m 0s ago/);
  assert.equal(requests.length, beforeAgeTick);
  sameView(await evaluate(viewExpression), beforeAgeView, "contact reclassification cannot move the map");
  await evaluate('operatorConsole.clock=window.__savedClock;window.__dashboardIntervals.find(item=>item.ms===1000).callback()');
  await change("fleet-sort", "ping");

  for (const mode of ["playback", "live", "playback", "live"]) {
    await evaluate('void operatorConsole.scene.map.setView([28,84],12,{animate:false})');
    await click(`mode-${mode}`);
    await fitMatches(`manual inspection then ${mode}`);
  }
  await applyWindow("1");
  await fitMatches("explicit one-hour history filter");
  assert.equal(Date.parse(requests.at(-1).searchParams.get("to")) - Date.parse(requests.at(-1).searchParams.get("from")), 3600000);
  await applyWindow("24");
  holdNext = true;
  await applyWindowWhileBusy("1");
  await until("operatorConsole.busy");
  await waitForHeld("delayed explicit filter");
  await evaluate("void operatorConsole.scene.map.setView([28,84],12,{animate:false})");
  const delayedFilterManualView = await evaluate(viewExpression);
  held.shift()();
  await settled();
  sameView(await evaluate(viewExpression), delayedFilterManualView,
    "late explicit history response cannot override newer manual inspection");
  await click("mode-playback");
  await fitMatches("mode restores new filter reference after delayed response preserves manual view");
  await applyWindow("24");
  await change("replay-start", 2, "input");
  const trimmed = await fitMatches("inclusive playback start trim");
  assert.equal(trimmed.range[0], 2);
  assert.ok(trimmed.points.length < baseline.points.length);
  await click("mode-live");
  await fitMatches("trimmed range shared into live");
  await click("replay-reset");
  await fitMatches("explicit full range reset");
  const firstTwoTimes = await evaluate("operatorConsole.replay.times.slice(0,2)");
  await change("replay-cursor", firstTwoTimes[0], "input");
  await evaluate('document.getElementById("replay-cursor").focus()');
  await send("Input.dispatchKeyEvent", {type: "keyDown", key: "ArrowRight", code: "ArrowRight", windowsVirtualKeyCode: 39});
  await send("Input.dispatchKeyEvent", {type: "keyUp", key: "ArrowRight", code: "ArrowRight", windowsVirtualKeyCode: 39});
  assert.equal(await evaluate("operatorConsole.replay.cursor"), firstTwoTimes[1],
    "keyboard advances to the next observed instant, not one millisecond");
  assert.equal(await evaluate('Number(document.getElementById("replay-cursor").value)'), firstTwoTimes[1]);
  assert.match(await evaluate('document.getElementById("replay-cursor").getAttribute("aria-valuetext")'), /IST/);
  await evaluate("window.__playingHistory=operatorConsole.history;window.__playingReplay=operatorConsole.replay");
  await click("replay-play");
  version += 1;
  await evaluate("operatorConsole.request({history:false})");
  await settled();
  assert.equal(await evaluate("operatorConsole.animation!==null"), true, "status poll cannot stop running replay");
  assert.equal(await evaluate("operatorConsole.history===window.__playingHistory && operatorConsole.replay===window.__playingReplay"), true);
  assert.ok(await evaluate("operatorConsole.replay.cursor") > firstTwoTimes[1], "animation continues advancing across the poll");
  await click("replay-play");
  assert.equal(await evaluate("operatorConsole.animation"), null);

  await click("mode-playback");
  await change("replay-cursor", fixtureNow - 7.5 * 60000, "input");
  const interpolatedMarker = (await markers()).find(marker => marker.text.includes("Bus 1"));
  assert.equal(interpolatedMarker.latitude, 12.2);
  assert.equal(interpolatedMarker.longitude, 77.2);
  await evaluate(`void operatorConsole.scene.markers.get("${ids[0]}").marker.fire("click")`);
  assert.match(await evaluate('document.getElementById("report-context").textContent'), /source observation/i);
  assert.match(await evaluate('document.getElementById("report-content").textContent'), /12\.000000, 77\.000000/);
  assert.doesNotMatch(await evaluate('document.getElementById("report-content").textContent'), /12\.200000, 77\.200000/);
  await escapeDialog("report-dialog");
  await change("replay-cursor", fixtureNow - 5 * 60000, "input");
  const replayLabels = await evaluate('document.getElementById("replay-observations").textContent');
  assert.match(replayLabels, /HELD/);
  await evaluate(`window.__historyBefore=operatorConsole.history;window.__replayBefore=operatorConsole.replay;
    window.__cursorBefore=operatorConsole.replay.cursor;
    window.__rangeBefore=[operatorConsole.replay.start,operatorConsole.replay.end];
    void operatorConsole.scene.map.setView([28,84],12,{animate:false});`);
  const manual = await evaluate(viewExpression);
  version += 1;
  invalidLatest = true;
  await evaluate("operatorConsole.request({history:false})");
  await settled();
  assert.equal(await evaluate(`operatorConsole.history===window.__historyBefore && operatorConsole.replay===window.__replayBefore
    && operatorConsole.replay.cursor===window.__cursorBefore
    && JSON.stringify([operatorConsole.replay.start,operatorConsole.replay.end])===JSON.stringify(window.__rangeBefore)`), true);
  assert.equal(await evaluate("operatorConsole.data.fixture_version"), version);
  sameView(await evaluate(viewExpression), manual, "status-only refresh retains manual playback view");
  await click("mode-live");
  await fitMatches("invalid latest retains historical reference");
  const remaining = await markers();
  assert.equal(remaining.length, 1);
  assert.equal(remaining[0].latitude, 23, "invalid A removed; neither trail nor global latest_valid_location substituted");
  await evaluate(`document.querySelector('[data-bus="${ids[0]}"] .bus-report').click()`);
  assert.match(await evaluate('document.getElementById("report-content").textContent'), /older valid report is not substituted/i);
  assert.equal(await evaluate('document.querySelectorAll("#report-content img,#report-content script").length'), 0);
  assert.equal(await evaluate('document.getElementById("report-content").textContent.includes(' + JSON.stringify(untrusted) + ')'), true);
  await evaluate(`window.__reportNode=document.getElementById("report-content").firstElementChild;
    document.querySelector("#report-content details").open=true;`);
  const reportText = await evaluate('document.getElementById("report-content").textContent');
  version += 1;
  await evaluate("operatorConsole.request({history:false})");
  await settled();
  assert.equal(await evaluate("operatorConsole.data.fixture_version"), version);
  assert.equal(await evaluate('document.getElementById("report-dialog").open'), true);
  assert.equal(await evaluate('document.querySelector("#report-content details").open'), true);
  assert.equal(await evaluate('document.getElementById("report-content").firstElementChild===window.__reportNode'), true);
  assert.equal(await evaluate('document.getElementById("report-content").textContent'), reportText,
    "inspection remains the labelled opening snapshot while current data updates");
  await escapeDialog("report-dialog");

  await selectBus(ids[1]);
  assert.deepEqual(requests.at(-1).searchParams.getAll("terminal_id"), [ids[1]]);
  assert.equal(await evaluate('document.querySelector("#fleet-list [data-bus]").dataset.bus'), ids[1]);
  assert.match(await evaluate('document.querySelector("#fleet-list [data-bus]").textContent'), /Bus 2/);
  const selected = await fitMatches("selected Bus 2 historical geometry only");
  assert.equal(selected.points.length, 2);
  await click("logs-open");
  await until("!operatorConsole.events.busy");
  assert.deepEqual(eventRequests.at(-1).searchParams.getAll("terminal_id"), [ids[1]]);
  assert.equal(eventRequests.at(-1).searchParams.has("from"), false);
  assert.equal(eventRequests.at(-1).searchParams.has("to"), false);
  await escapeDialog("events-dialog");
  assert.equal(await evaluate('document.querySelectorAll("#fleet-list .bus-select").length'), 4, "unselected cards remain available");
  await click("selection-all");
  await settled();
  assert.deepEqual(requests.at(-1).searchParams.getAll("terminal_id"), []);
  assert.equal(await evaluate("operatorConsole.selection.size"), 0);
  assert.equal(await evaluate('document.querySelectorAll("#fleet-list [data-bus]").length'), 4);
  await fitMatches("empty selection means all observed terminals");

  holdNext = true;
  const beforeRace = requests.length;
  const beforeRaceVersion = await evaluate("operatorConsole.data.fixture_version");
  version += 1;
  await click("sync-now");
  await until("operatorConsole.busy");
  await applyWindowWhileBusy("1");
  await applyWindowWhileBusy("24");
  await evaluate("void operatorConsole.request({history:false}); void operatorConsole.request({history:false})");
  await waitForHeld("pending filter race");
  assert.equal(requests.length, beforeRace + 1, "only one dashboard request may be in flight");
  version += 1;
  holdNext = true;
  held.shift()();
  await waitForHeld("newest queued revision starts after the old request ends");
  assert.equal(await evaluate("operatorConsole.data.fixture_version"), beforeRaceVersion,
    "superseded response cannot become visible while the current filter is loading");
  held.shift()();
  await settled();
  assert.equal(requests.length, beforeRace + 2, "latest pending history filter coalesces intermediate revisions");
  assert.equal(maximumActive, 1);
  assert.equal(await evaluate('operatorConsole.history.filters.to !== null'), true);
  assert.equal(await evaluate("operatorConsole.history.fixture_version"), version);
  assert.equal(Date.parse(requests.at(-1).searchParams.get("to")) - Date.parse(requests.at(-1).searchParams.get("from")), 86400000);
  await fitMatches("single-flight final filter wins");

  holdNext = true;
  const beforeSelectionRace = requests.length;
  await click("sync-now");
  await until("operatorConsole.busy");
  for (const terminal of [ids[0], ids[1]]) {
    await evaluate(`document.querySelectorAll("#fleet-list .bus-select").forEach(input=>{
      if(input.checked !== (input.value===${JSON.stringify(terminal)})) input.click();});`);
  }
  await waitForHeld("pending selection race");
  assert.equal(requests.length, beforeSelectionRace + 1);
  held.shift()();
  await settled();
  assert.equal(requests.length, beforeSelectionRace + 2);
  assert.deepEqual(requests.at(-1).searchParams.getAll("terminal_id"), [ids[1]]);
  assert.deepEqual(await evaluate('[...document.querySelectorAll("#fleet-list .bus-select:checked")].map(node=>node.value)'), [ids[1]]);
  assert.equal(await evaluate(`document.querySelector('#fleet-list input[value="${ids[1]}"]').checked`), true);
  assert.equal(maximumActive, 1);
  await click("selection-all");
  await settled();

  const beforeFailure = await evaluate("operatorConsole.data.fixture_version");
  failDashboard = true;
  version += 1;
  await click("sync-now");
  await settled();
  assert.equal(await evaluate('document.getElementById("request-error").hidden'), false);
  assert.match(await evaluate('document.getElementById("request-error-text").textContent'), /Synthetic dashboard outage/);
  assert.equal(await evaluate("operatorConsole.data.fixture_version"), beforeFailure);
  await click("retry-request");
  await settled();
  assert.equal(await evaluate('document.getElementById("request-error").hidden'), true);
  assert.equal(await evaluate("operatorConsole.data.fixture_version"), version);
  await click("auto-sync");
  assert.match(await evaluate('document.getElementById("sync-status").textContent'), /paused/i);
  const pausedRequests = requests.length;
  await evaluate('window.__dashboardIntervals.find(item=>item.ms===30000).callback()');
  await delay(120);
  assert.equal(requests.length, pausedRequests, "paused periodic callback cannot fetch");
  await click("auto-sync");
  await evaluate('window.__dashboardIntervals.find(item=>item.ms===30000).callback()');
  await settled();
  assert.equal(requests.length, pausedRequests + 1);

  const boundedWindow = await evaluate("({from:operatorConsole.history.filters.from,to:operatorConsole.history.filters.to})");
  const pageBeforeFailure = await evaluate('document.getElementById("page-number").textContent');
  const rowsBeforeFailure = await evaluate('document.getElementById("history-records").textContent');
  failDashboard = true;
  await click("history-older");
  await settled();
  assert.equal(requests.at(-1).searchParams.get("before_id"), "100");
  assert.equal(requests.at(-1).searchParams.get("from"), boundedWindow.from);
  assert.equal(requests.at(-1).searchParams.get("to"), boundedWindow.to);
  assert.equal(await evaluate('document.getElementById("request-error").hidden'), false);
  assert.equal(await evaluate('document.getElementById("page-number").textContent'), pageBeforeFailure,
    "failed paging cannot label the retained page as the requested page");
  assert.equal(await evaluate('document.getElementById("history-records").textContent'), rowsBeforeFailure);
  await click("retry-request");
  await settled();
  assert.equal(requests.at(-1).searchParams.get("before_id"), "100");
  assert.equal(requests.at(-1).searchParams.get("from"), boundedWindow.from);
  assert.equal(requests.at(-1).searchParams.get("to"), boundedWindow.to);
  assert.notEqual(await evaluate('document.getElementById("page-number").textContent'), pageBeforeFailure);
  await click("history-newer");
  await settled();
  assert.equal(requests.at(-1).searchParams.has("before_id"), false);
  assert.equal(requests.at(-1).searchParams.get("from"), boundedWindow.from);
  assert.equal(requests.at(-1).searchParams.get("to"), boundedWindow.to);
  await click("history-reload");
  await settled();
  assert.notEqual(requests.at(-1).searchParams.get("to"), boundedWindow.to,
    "explicit history reload starts a fresh receive-time window");

  await change("history-window", "custom");
  await change("history-from", "2026-06-14T05:30:00");
  await change("history-to", "2026-06-15T05:30:00");
  await click("apply-history");
  await settled();
  assert.equal(requests.at(-1).searchParams.get("from"), "2026-06-14T00:00:00.000Z");
  assert.equal(requests.at(-1).searchParams.get("to"), "2026-06-15T00:00:00.000Z");
  const beforeInvalidWindow = requests.length;
  for (const invalidFrom of ["2026-06-16T05:30:00", "", "2026-05-01T05:30:00"]) {
    await change("history-from", invalidFrom);
    await click("apply-history");
    assert.equal(requests.length, beforeInvalidWindow, "inverted, missing, and over-31-day ranges cannot fetch");
    assert.equal(await evaluate('document.getElementById("request-error").hidden'), false);
  }
  await applyWindow("all");
  assert.equal(requests.at(-1).searchParams.get("scope"), "all");
  assert.equal(requests.at(-1).searchParams.has("from"), false);
  assert.match(await evaluate('document.getElementById("history-page-note").textContent'), /not a complete trip/);
  await click("history-older");
  await settled();
  assert.equal(requests.at(-1).searchParams.get("before_id"), "100");
  await fitMatches("older bounded history page");
  await click("history-newer");
  await settled();
  assert.equal(requests.at(-1).searchParams.has("before_id"), false);
  await evaluate('document.querySelector("#history-records [data-report]").click()');
  assert.match(await evaluate('document.getElementById("report-context").textContent'), /HISTORICAL/);
  assert.match(await evaluate('document.getElementById("report-content").textContent'), /IST/);
  await escapeDialog("report-dialog");
  await click("diagnostics-open");
  assert.match(await evaluate('document.getElementById("diagnostics-content").textContent'), /synthetic/);
  const diagnosticsText = await evaluate('document.getElementById("diagnostics-content").textContent');
  await evaluate('void (window.__diagnosticsNode=document.getElementById("diagnostics-content").firstElementChild)');
  version += 1;
  await evaluate("operatorConsole.request({history:false})");
  await settled();
  assert.equal(await evaluate("operatorConsole.data.fixture_version"), version);
  assert.equal(await evaluate('document.getElementById("diagnostics-dialog").open'), true);
  assert.equal(await evaluate('document.getElementById("diagnostics-content").firstElementChild===window.__diagnosticsNode'), true);
  assert.equal(await evaluate('document.getElementById("diagnostics-content").textContent'), diagnosticsText);
  await escapeDialog("diagnostics-dialog");
  await click("logs-open");
  await until("!operatorConsole.events.busy");
  assert.equal(await evaluate('document.querySelectorAll("#events-lines img,#events-lines script").length'), 0);
  assert.equal(await evaluate('document.getElementById("events-lines").textContent.includes("<img")'), true);
  await change("event-status", "rejected");
  await until("!operatorConsole.events.busy");
  assert.equal(eventRequests.at(-1).searchParams.get("status"), "rejected");
  await change("event-limit", "50");
  await until("!operatorConsole.events.busy");
  assert.equal(eventRequests.at(-1).searchParams.get("limit"), "50");
  await click("events-older");
  await until("!operatorConsole.events.busy");
  assert.equal(eventRequests.at(-1).searchParams.get("before_id"), "8");
  failEvents = true;
  await click("events-refresh");
  await until("!operatorConsole.events.busy");
  assert.equal(await evaluate('document.getElementById("events-error").hidden'), false);
  await click("events-refresh");
  await until("!operatorConsole.events.busy");
  assert.equal(await evaluate('document.getElementById("events-error").hidden'), true);
  await escapeDialog("events-dialog");

  await applyWindow("24");
  await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 844, deviceScaleFactor: 1, mobile: true});
  await delay(250);
  await fitMatches("mobile resize recomputes full Leaflet reference");
  assert.equal(await evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), true, "mobile has no document-wide horizontal overflow");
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
  assert.equal(await evaluate("operatorConsole.replay.times.length"), 0);
  await unchangedView("no period tracks preserve view despite valid latest-only positions", viewBeforeNoTracks);
  historyShape = "neutral";
  await click("history-reload");
  await settled();
  await unchangedView("no history and no latest preserve the same viewport", viewBeforeNoTracks);
  assert.equal((await markers()).length, 0);
  historyShape = "singleton";
  await click("history-reload");
  await settled();
  await click("mode-playback");
  const singleton = await fitMatches("one historical bus determines fit despite reference-only selected buses");
  assert.equal(await evaluate('document.getElementById("fit-empty-notice").hidden'), true);
  assert.equal(singleton.points.length, 1, "only the loaded track determines the fit");
  assert.equal(await evaluate("operatorConsole.replay.pointsInRange().length"), 1);
  assert.equal(await evaluate('document.getElementById("replay-play").disabled'), true);
  assert.equal((await markers()).length, 3);
  assert.deepEqual(await evaluate("Array.from(operatorConsole.scene.markers.values()).map(entry => entry.kind).sort()"),
    ["latest-only", "latest-only", "observed"]);
  assert.equal(await evaluate('document.querySelectorAll("#replay-observations [data-bus]").length'), 4);
  assert.match(await evaluate('document.getElementById("replay-observations").textContent'), /UNPLACED/);
  assert.equal(await evaluate(`(() => {let lines=0;operatorConsole.scene.map.eachLayer(layer=>{
    if(layer instanceof L.Polyline) lines++;});return lines;})()`), 0);
  await evaluate(`window.__labelHistory=operatorConsole.history;window.__labelReplay=operatorConsole.replay;
    document.querySelector("#history-records [data-report]").click();`);
  assert.match(await evaluate('document.getElementById("report-title").textContent'), /Bus 4/);
  const frozenReportText = await evaluate('document.getElementById("report-content").textContent');
  earlierIdentity = true;
  version += 1;
  await evaluate("operatorConsole.request({history:false})");
  await settled();
  assert.equal(await evaluate("operatorConsole.history===window.__labelHistory && operatorConsole.replay===window.__labelReplay"), true);
  assert.equal(await evaluate(`operatorConsole.labels.get("${ids[0]}")`), "Bus 2");
  assert.equal(await evaluate(`operatorConsole.labels.get("${ids[3]}")`), "Bus 5");
  assert.match(await evaluate(`document.querySelector('[data-bus="${ids[3]}"]').textContent`), /Bus 5/);
  assert.match(await evaluate('document.getElementById("history-records").textContent'), /Bus 5/);
  assert.match(await evaluate('document.querySelector("#history-records [data-report]").getAttribute("aria-label")'), /Bus 5/);
  assert.match(await evaluate('document.getElementById("report-title").textContent'), /Bus 5/);
  assert.equal(await evaluate('document.getElementById("report-content").textContent'), frozenReportText,
    "new identity updates labels, never the frozen historical evidence");
  assert.equal(await evaluate(`operatorConsole.scene.markers.get("${ids[3]}").name.textContent`), "Bus 5");
  await escapeDialog("report-dialog");
  historyShape = "empty";
  holdNext = true;
  await click("history-reload");
  await until("operatorConsole.busy");
  await evaluate("void operatorConsole.scene.map.setView([28,84],12,{animate:false})");
  const pendingEmptyManualView = await evaluate(viewExpression);
  await waitForHeld("pending empty history");
  held.shift()();
  await settled();
  sameView(await evaluate(viewExpression), pendingEmptyManualView, "empty response preserves newer manual inspection");
  assert.equal(await evaluate('document.querySelectorAll("#fleet-list [data-bus]").length'), 0);
  assert.equal((await markers()).length, 0);
  assert.match(await evaluate('document.getElementById("fleet-list").textContent'), /No retained terminal activity/);
  assert.match(await evaluate('document.getElementById("history-records").textContent'), /No accepted location reports/);
  assert.equal(await evaluate('document.getElementById("replay-play").disabled'), true);
  assert.equal(await evaluate('document.getElementById("replay-reset").disabled'), true);
  await click("mode-live");
  await unchangedView("empty terminal inventory preserves inspection after pending filter", pendingEmptyManualView);
  await click("mode-playback");
  await unchangedView("empty terminal inventory keeps the same playback viewport", pendingEmptyManualView);
  assert.equal(await evaluate("globalThis.injectionExecuted===true"), false);
  assert.deepEqual(await evaluate("window.__cspViolations"), []);
  assert.deepEqual(errors, []);
  assert.equal(network.some(url => !url.startsWith(`http://127.0.0.1:${server.address().port}/`) && !url.startsWith("data:")), false,
    "no remote maps, fonts, or API destinations");
  console.log(JSON.stringify({browser: (await send("Browser.getVersion")).product,
    semantic_checks: "passed", dashboard_requests: requests.length, maximum_concurrent_dashboard_requests: maximumActive,
    event_requests: eventRequests.length, card_selection_motion: cardMotion, real_leaflet_viewports: evidence, viewport_failures: viewportFailures,
    csp_violations: 0, browser_errors: 0, synthetic_only: true}));
  assert.deepEqual(viewportFailures, [], "every real Leaflet reference fit must match");
})().catch(error => {
  console.error(JSON.stringify({real_leaflet_viewports: evidence, dashboard_requests: requests.map(url => url.toString()),
    cdp_diagnostics: {...diagnostics, elapsed_ms: Date.now() - startedAt,
      browser_exit_code: browser?.exitCode, websocket_state: socket?.readyState, network_requests: network}}));
  console.error(error);
  process.exitCode = 1;
}).finally(async () => {
  held.splice(0).forEach(finish => finish());
  for (const callback of pending.values()) clearTimeout(callback.timeout);
  socket?.close();
  if (browser && browser.exitCode === null) {
    const exited = new Promise(resolve => browser.once("exit", resolve));
    browser.kill(); await exited;
  }
  server.closeAllConnections();
  await new Promise(resolve => server.close(resolve));
  fs.rmSync(profile, {recursive: true, force: true, maxRetries: 10, retryDelay: 100});
});

async function applyWindowWhileBusy(value) {
  await change("history-window", value);
  await click("apply-history");
}
