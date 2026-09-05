"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const assets = process.argv[2];
const html = fs.readFileSync(path.join(assets, "index.html"), "utf8");
const css = fs.readFileSync(path.join(assets, "dashboard.css"), "utf8");
assert.match(html, /id="live-mode"[^>]*aria-pressed="true"/);
assert.match(html, /id="playback-mode"[^>]*aria-pressed="false"/);
assert.match(html, /value="ping" selected/);
assert.match(html, /value="descending" selected/);
assert.match(html, /value="24" selected/);
assert.doesNotMatch(html, /<th[^>]*>Live state<\/th>/);
for (const selector of [".bus-location-label", ".bus-live-dot", ".bus-marker"]) {
  assert.ok(css.includes(`${selector}.live { background: #087f67; }`));
  assert.ok(css.includes(`${selector}.not-live { background: #68756f; }`));
}

class Element {
  constructor() {
    this.children = [];
    this.listeners = {};
    this.dataset = {};
    this.style = {};
    this.value = "";
    this.className = "";
    this._text = "";
    this.classList = {
      add: name => this.classList.toggle(name, true),
      remove: name => this.classList.toggle(name, false),
      toggle: (name, on) => {
        const classes = new Set(this.className.split(" ").filter(Boolean));
        if (on) classes.add(name); else classes.delete(name);
        this.className = [...classes].join(" ");
      },
    };
  }
  set textContent(value) { this.replaceChildren(); this._text = String(value); }
  get textContent() { return this._text + this.children.map(child => child.textContent).join(""); }
  set innerHTML(_value) { throw new Error("Unsafe HTML assignment"); }
  appendChild(child) {
    if (child.parent) child.parent.children = child.parent.children.filter(item => item !== child);
    child.parent = this;
    this.children.push(child);
    return child;
  }
  append(...children) { children.forEach(child => this.appendChild(child)); }
  replaceChildren(...children) {
    this.children.forEach(child => { child.parent = null; });
    this.children = [];
    this._text = "";
    this.append(...children);
  }
  addEventListener(name, listener) { this.listeners[name] = listener; }
  querySelectorAll(selector) {
    return this.children.flatMap(child => [
      ...(child.type === "checkbox" && (!selector.endsWith(":checked") || child.checked) ? [child] : []),
      ...child.querySelectorAll(selector),
    ]);
  }
}
const elements = new Map();
const get = id => {
  assert.ok(html.includes(`id="${id}"`), `Element ${id} must exist in served HTML`);
  if (!elements.has(id)) elements.set(id, new Element());
  return elements.get(id);
};
const map = {
  layers: new Set(), handlers: {}, fits: [], views: [], inside: true,
  zoom: 4, zoomBounds: [],
  setView(position, zoom, options) {
    this.handlers.zoomstart?.();
    this.views.push({position, zoom, options});
    this.zoom = zoom;
    this.center = position;
    return this;
  },
  getZoom() { return this.zoom; },
  getCenter() { return this.center; },
  getBoundsZoom(bounds) {
    this.zoomBounds.push(bounds);
    const latitudes = bounds.points.map(point => point[0]);
    return Math.max(...latitudes) - Math.min(...latitudes) > 1 ? 11 : 16;
  },
  removeLayer(layer) { this.layers.delete(layer); },
  hasLayer(layer) { return this.layers.has(layer); },
  on(events, handler) { events.split(" ").forEach(event => { this.handlers[event] = handler; }); },
  getBounds() { return {pad() { return {contains: () => map.inside}; }}; },
  fitBounds(bounds, options) {
    this.handlers.zoomstart?.();
    this.fits.push({bounds, options});
    this.zoom = Math.min(options.maxZoom, this.getBoundsZoom(bounds));
    this.center = bounds.points[0];
  },
  invalidateSize() {},
};
function layer(position, options) {
  return {
    position, options, moves: 0,
    addTo(target) { if (target === map) map.layers.add(this); return this; },
    clearLayers() {},
    bindPopup(popup) { this.popup = popup; return this; },
    setLatLng(next) { this.position = next; this.moves += 1; },
  };
}
const L = {
  map: () => map, layerGroup: () => layer(), tileLayer: () => layer(),
  marker: layer, circleMarker: layer, polyline: layer,
  divIcon: options => {
    assert.ok(options.html instanceof Element, "Marker labels must use DOM, not HTML strings");
    return options;
  },
  latLngBounds: points => ({
    points, pad: margin => ({points, margin}),
    getCenter: () => points[0],
  }),
};
let elapsed = 0;
let initialize;
let nextTimer = 0;
const timers = new Map();
const requests = [];
const pending = [];
let hold = false;
let rejectRequest = false;
let activeRequests = 0;
let maximumRequests = 0;
let payload;
const now = Date.parse("2026-08-27T12:00:00Z");
const first = "000000000001";
const second = "000000000002";
const third = "000000000003";
const terminals = [first, second, third].map(terminal_id => ({terminal_id}));
const iso = delta => new Date(now + delta).toISOString();
const status = (terminal_id, age, latitude = 12.9) => ({
  terminal_id,
  last_ping: {received_at: age === null ? null : iso(-age), message_id: "0x0002", accepted: false, error_code: "not_authenticated"},
  latest_location: latitude === null ? null : {
    terminal_id, latitude, longitude: 77.6, positioned: true, gps_time: iso(-3600000),
    received_at: iso(-3590000), speed_kph: 10, direction_degrees: 90,
    acc_on: false, alarm: 0, flags: {stale: true},
  },
});
const trails = [first, second].map((terminal_id, index) => ({
  terminal_id, route_number: "A",
  points: [0, 1, 2].map(minute => ({
    terminal_id, latitude: 12 + index + minute, longitude: 77 + minute,
    gps_time: iso(-600000 + minute * 60000), received_at: iso(-600000 + minute * 60000),
    speed_kph: 20, direction_degrees: 90, flags: {},
  })),
}));
function snapshot(statuses, selected = []) {
  return {
    generated_at: iso(elapsed), terminals, bus_status: statuses,
    filters: {terminal_ids: selected}, server: {ready: true},
    locations: [], trails, map: {external_tiles_enabled: false},
    counts: {locations: 0}, pagination: {has_more: false},
  };
}
const context = {
  console, Date, Intl, URLSearchParams, L, Error,
  AbortSignal: {timeout: ms => { assert.equal(ms, 15000); return {}; }},
  performance: {now: () => elapsed},
  document: {
    getElementById: get, createElement: () => new Element(),
    createTextNode: text => { const node = new Element(); node.textContent = text; return node; },
    addEventListener: (_event, listener) => { initialize = listener; },
  },
  window: {
    L,
    setInterval(callback, delay) { timers.set(++nextTimer, {callback, delay}); return nextTimer; },
    clearInterval(id) { timers.delete(id); },
    setTimeout(callback) { callback(); },
  },
  fetch: async (url, options) => {
    requests.push(new URL(url, "http://localhost"));
    assert.equal(options.credentials, "same-origin");
    assert.equal(options.headers.Accept, "application/json");
    activeRequests += 1;
    maximumRequests = Math.max(maximumRequests, activeRequests);
    try {
      if (hold) await new Promise(resolve => pending.push(resolve));
      if (rejectRequest) throw new Error("Request timed out");
      return {ok: true, json: async () => JSON.parse(JSON.stringify(payload))};
    } finally {
      activeRequests -= 1;
    }
  },
};
vm.createContext(context);
vm.runInContext(fs.readFileSync(path.join(assets, "dashboard.js"), "utf8"), context);
const run = source => vm.runInContext(source, context);
const call = (name, ...args) => {
  context.testArgs = args;
  return run(`${name}(...testArgs)`);
};
const flush = () => new Promise(setImmediate);
const rows = () => get("bus-status-rows").children;
const rowIds = () => rows().map(row => row.children[1].textContent);
const marker = id => run(`state.liveMarkers.get("${id}")`);
const timer = delay => [...timers.values()].find(item => item.delay === delay);
const change = (id, value) => {
  get(id).value = value;
  get(id).listeners.change();
};

(async () => {
  // Adjacent milliseconds, missing/invalid/future clocks and rejected pings.
  for (const [age, expected] of [[0, true], [59999, true], [60000, true], [60001, false], [-1, false]]) {
    assert.equal(call("isLivePing", status(first, age).last_ping, now), expected);
  }
  assert.equal(call("isLivePing", null, now), false);
  assert.equal(call("isLivePing", {received_at: "invalid"}, now), false);
  assert.equal(call("isLivePing", status(first, 0).last_ping, NaN), false);
  const valid = status(first, 0).latest_location;
  for (const location of [null, {...valid, latitude: NaN}, {...valid, longitude: Infinity},
    {...valid, latitude: 91}, {...valid, longitude: -181}, {...valid, latitude: 0, longitude: 0},
    {...valid, positioned: false}, {...valid, flags: {zero_coordinate: true}}]) {
    assert.equal(call("hasValidPosition", location), false);
  }
  assert.equal(call("hasValidPosition", {...valid, latitude: 0}), true);

  run("renderLatest = renderActivity = renderCounts = renderDecodedObuData = () => {}");
  get("range-filter").value = "24";
  payload = snapshot([status(third, null, null), status(first, 60000), status(second, 1000)]);
  initialize();
  await flush();
  assert.equal(run("state.liveMode"), true);
  assert.equal(get("live-mode").ariaPressed, "true");
  assert.deepEqual(rowIds(), [second, first, third]);
  assert.equal(run("state.liveMarkers.size"), 2);
  assert.equal(run("state.busMarkers.size"), 0, "Live must not show interpolated/historical playback markers");
  assert.equal(marker(first).element.className, "bus-location-label live");
  assert.ok(marker(first).element.title.includes("GPS warnings: Stale"));
  assert.ok(marker(first).element.title.includes("not proof of authentication"));
  assert.deepEqual(Array.from(marker(first).marker.position), [12.9, 77.6]);
  assert.equal(map.fits.length, 1);
  assert.equal(map.views.length, 1);
  assert.equal(map.fits[0].options.animate, false);
  assert.equal(map.fits[0].options.reset, true);
  assert.equal(map.getZoom(), 11, "Initial Live zoom must use the playback extent, not sparse current positions");
  assert.equal(map.zoomBounds[0].points.length, 6);
  assert.equal(map.zoomBounds[0].margin, 0.05);
  assert.equal(run("state.liveAutoFit"), true, "Programmatic fitting must not pause auto-fit");
  assert.equal(timer(30000).delay, 30000);
  assert.equal(timer(1000).delay, 1000);
  assert.equal(requests.length, 1);

  const originalMarker = marker(first).marker;
  const originalRow = rows().find(row => row.children[1].textContent === first);
  assert.equal(originalRow.children.length, 6, "No separate Live-state column");
  assert.equal(originalRow.children[0].children[0].className, "bus-live-dot live");
  assert.equal(originalRow.children[0].children[0].ariaLabel, "Live");
  assert.equal(originalRow.children[0].children[0].role, "img");
  assert.equal(originalRow.children[0].textContent, "Bus 1");
  assert.ok(originalRow.children[0].children[0].title.includes("not proof of authentication"));
  elapsed = 1000;
  timer(1000).callback();
  assert.equal(marker(first).element.className, "bus-location-label not-live");
  assert.equal(originalRow.children[0].children[0].className, "bus-live-dot not-live");
  assert.equal(originalRow.children[0].children[0].ariaLabel, "Not live");
  assert.ok(originalRow.children[2].textContent.includes("1m1s ago"));
  assert.equal(rows().find(row => row.children[1].textContent === first), originalRow);
  assert.equal(requests.length, 1, "Liveness tick must not fetch");
  assert.equal(map.views.length, 1, "Liveness tick must not move the map");
  assert.equal(map.fits.length, 1, "Liveness tick must not refit the map");

  // Sort state/direction remain independent of global Bus N label assignment.
  change("bus-status-sort", "bus");
  assert.deepEqual(rowIds(), [third, second, first]);
  change("bus-status-direction", "ascending");
  assert.deepEqual(rowIds(), [first, second, third]);
  change("bus-status-sort", "terminal");
  assert.deepEqual(rowIds(), [first, second, third]);
  change("bus-status-sort", "gps");
  assert.deepEqual(rowIds(), [first, second, third], "Missing GPS is last even ascending");
  change("bus-status-sort", "live");
  assert.deepEqual(rowIds(), [first, third, second]);
  change("bus-status-direction", "descending");
  assert.deepEqual(rowIds(), [second, first, third]);
  elapsed = 61001;
  timer(1000).callback();
  assert.deepEqual(rowIds(), [first, second, third], "Live-state order must tick without a fetch");
  change("bus-status-sort", "ping");
  assert.deepEqual(rowIds(), [second, first, third]);

  elapsed = 62000;
  payload = snapshot([status(first, -62000), status(second, -62000), status(third, null, null)]);
  timer(30000).callback();
  await flush();
  assert.deepEqual(rowIds(), [first, second, third], "Equal ping times break ties by terminal");
  assert.equal(marker(first).marker, originalMarker);
  assert.equal(originalMarker.moves, 0, "Identical coordinates must not jitter");
  assert.equal(marker(first).element.className, "bus-location-label live");
  assert.equal(map.views.length, 1);
  assert.ok(rows()[0].children[5].textContent.includes("rejected"));

  // Automatic new coordinates update existing markers without fitting while in view.
  payload.bus_status[0] = status(first, -62000, 13.0);
  timer(30000).callback();
  await flush();
  assert.equal(originalMarker.moves, 1);
  assert.deepEqual(Array.from(originalMarker.position), [13.0, 77.6]);
  assert.equal(map.views.length, 1);
  map.inside = false;
  payload.bus_status[0] = status(first, -62000, 14.0);
  timer(30000).callback();
  await flush();
  assert.equal(map.views.length, 1, "Live movement cannot recenter away from Playback's window");
  assert.equal(map.fits.length, 1, "Live movement cannot refit Playback's window");
  assert.equal(map.getZoom(), 11, "Live movement retains the playback zoom");
  map.handlers.dragstart();
  assert.equal(run("state.liveAutoFit"), false);
  assert.ok(get("map-mode-status").textContent.includes("manual view"));
  payload.bus_status[0] = status(first, -62000, 15.0);
  timer(30000).callback();
  await flush();
  assert.equal(map.views.length, 1);
  assert.deepEqual(Array.from(originalMarker.position), [15.0, 77.6]);
  get("live-mode").listeners.click();
  await flush();
  assert.equal(map.views.length, 2);
  assert.equal(map.fits.length, 1, "Live button restores the cached Playback window, not latest marker bounds");
  assert.equal(map.getZoom(), 11, "Live recenter preserves the shared zoom");
  assert.equal(run("state.liveAutoFit"), true);
  map.handlers.zoomstart();
  assert.equal(run("state.liveAutoFit"), false);
  map.zoom = 9;
  get("live-mode").listeners.click();
  await flush();
  assert.equal(map.getZoom(), 11, "Live restores the calculated Playback zoom after manual inspection");

  // Selection applies to both surfaces but never renumbers Bus 2.
  payload = snapshot([status(second, -62000)], [second]);
  await run("loadDashboard({reset: true})");
  assert.deepEqual(rowIds(), [second]);
  assert.equal(rows()[0].children[0].textContent, "Bus 2");
  assert.equal(marker(second).element.textContent, "Bus 2 · Live");
  assert.equal(run("state.liveMarkers.size"), 1);
  payload = snapshot([status(first, -62000), status(second, -62000)]);
  get("deselect-all-terminals").listeners.click();
  await flush();
  assert.deepEqual(requests.at(-1).searchParams.getAll("terminal_id"), []);
  assert.equal(run("state.liveMarkers.size"), 2);

  // Invalid latest reports remove markers rather than reusing old fixes.
  payload.bus_status[0].latest_location.latitude = 0;
  payload.bus_status[0].latest_location.longitude = 0;
  payload.bus_status[0].latest_location.flags.zero_coordinate = true;
  payload.bus_status[1].latest_location = null;
  timer(30000).callback();
  await flush();
  assert.equal(run("state.liveMarkers.size"), 0);
  assert.ok(rows()[0].children[3].textContent.includes("No valid fix"));
  assert.ok(rows()[1].children[3].textContent.includes("No location"));
  assert.ok(get("live-position-note").textContent.includes("0 of 2"));
  payload.bus_status[0].last_ping.error_code = "<img src=x onerror=alert(1)>";
  timer(30000).callback();
  await flush();
  assert.ok(rows()[0].children[5].textContent.includes("<img src=x onerror=alert(1)>"));
  assert.equal(rows()[0].children[5].children.length, 0);

  // Playback range/position change switches mode visibly, preserving the actual input.
  get("playback-range-start").value = "1";
  get("playback-range-start").listeners.input();
  assert.equal(run("state.liveMode"), false);
  assert.equal(get("live-mode").ariaPressed, "false");
  assert.equal(get("playback-mode").ariaPressed, "true");
  assert.ok(get("map-mode-status").textContent.includes("Playback mode"));
  assert.equal(run("state.playbackRangeStart"), 1);
  assert.equal(run("state.busMarkers.size"), 2);
  assert.equal(run(`state.busMarkerElements.get("${first}").className`), "bus-marker live");
  assert.ok(run(`state.busMarkerElements.get("${first}").title`).includes("Historical playback position"));
  const rangeFit = map.fits.at(-1);
  assert.ok(rangeFit.bounds.points.every(point => point[0] >= 13));
  assert.equal(rangeFit.bounds.margin, 0.05);
  const playbackZoom = map.getZoom();
  get("play-route").listeners.click();
  const playbackTimer = run("state.playbackTimer");
  assert.ok(playbackTimer);
  const playbackTimes = run("state.playbackTimes");
  const fitsBeforePoll = map.fits.length;
  payload = snapshot([status(first, -62000, 16.0), status(second, -62000, 17.0)]);
  payload.trails = [];
  timer(30000).callback();
  await flush();
  assert.equal(run("state.playbackTimer"), playbackTimer, "Background poll must not interrupt playback");
  assert.equal(run("state.playbackTimes"), playbackTimes);
  assert.equal(run("state.playbackRangeStart"), 1);
  assert.equal(map.fits.length, fitsBeforePoll);
  assert.ok(rows()[0].children[3].textContent.startsWith("16.000000"), "Status updates during playback");
  get("live-mode").listeners.click();
  await flush();
  assert.equal(run("state.playbackTimer"), null);
  assert.equal(run("state.busMarkers.size"), 0);
  assert.equal(run("state.liveMarkers.size"), 2);
  assert.equal(map.getZoom(), playbackZoom, "Returning to Live must retain playback's range zoom");
  assert.deepEqual(Array.from(marker(first).marker.position), [16, 77.6]);
  payload.trails = trails;
  timer(30000).callback();
  await flush();
  get("route-progress").value = "2";
  get("route-progress").listeners.input({currentTarget: get("route-progress")});
  assert.equal(run("state.liveMode"), false);
  assert.equal(run("state.playbackIndex"), 2);
  map.zoom = 8;
  get("live-mode").listeners.click();
  await flush();
  assert.equal(map.getZoom(), 11, "Returning to Live restores the calculated Playback range, not a manual zoom");
  get("playback-mode").listeners.click();
  assert.equal(run("state.liveMode"), false);
  get("live-mode").listeners.click();
  await flush();

  // Slow automatic requests cannot overlap; pending filter edits supersede a stale response.
  hold = true;
  const requestCount = requests.length;
  timer(30000).callback();
  timer(30000).callback();
  get("refresh").listeners.click();
  assert.equal(requests.length, requestCount + 1);
  const checkbox = get("terminal-filter").querySelectorAll('input[type="checkbox"]')[1];
  checkbox.checked = true;
  get("terminal-filter").listeners.change();
  payload = snapshot([status(first, -62000)]);
  hold = false;
  pending.shift()();
  await flush();
  assert.equal(requests.length, requestCount + 2);
  assert.deepEqual(requests.at(-1).searchParams.getAll("terminal_id"), [second]);
  assert.equal(maximumRequests, 1);

  rejectRequest = true;
  timer(30000).callback();
  await flush();
  assert.ok(get("error-banner").textContent.includes("timed out"));
  assert.equal(run("state.loading"), false);
  rejectRequest = false;
  payload = snapshot([]);
  timer(30000).callback();
  await flush();
  assert.equal(run("state.liveMarkers.size"), 0);
  assert.equal(rows().length, 0);
  timer(1000).callback();
  payload = snapshot([status(first, -62000)]);
  payload.trails = [];
  await run("loadDashboard({reset: true})");
  assert.equal(map.getZoom(), 16, "Without playback fixes, an explicit filter fit uses actual current positions");
  assert.equal(map.zoomBounds.at(-1).points.length, 1);
  console.log("Live DOM: boundary, colours, timers, polling, sorting, selection, playback, invalid fixes, shared zoom and inline dots OK");
})().catch(error => { console.error(error); process.exitCode = 1; });
