"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const assets = process.argv[2];
const html = fs.readFileSync(path.join(assets, "index.html"), "utf8");
const source = fs.readFileSync(path.join(assets, "dashboard.js"), "utf8");

class Element {
  constructor() {
    this.children = [];
    this.listeners = {};
    this.dataset = {};
    this.style = {};
    this.value = "";
    this.classList = {add() {}, remove() {}, toggle() {}};
  }
  set textContent(value) { this.text = String(value); this.children = []; }
  get textContent() { return this.text || ""; }
  appendChild(child) { this.children.push(child); return child; }
  append(...children) { children.forEach(child => this.appendChild(child)); }
  replaceChildren(...children) { this.children = children; }
  addEventListener(event, callback) { this.listeners[event] = callback; }
  querySelectorAll(selector) {
    return this.children.flatMap(child => [
      ...(child.type === "checkbox" && (!selector.endsWith(":checked") || child.checked) ? [child] : []),
      ...child.querySelectorAll(selector),
    ]);
  }
}

function harness() {
  const elements = new Map();
  const get = id => {
    assert.ok(html.includes(`id="${id}"`), `Missing served DOM element: ${id}`);
    if (!elements.has(id)) elements.set(id, new Element());
    return elements.get(id);
  };
  const deferred = [];
  const intervals = new Map();
  const mutations = [];
  let initialize;
  let mapOptions;
  let pendingResponse;
  let hold = false;
  let payload;
  let elapsed = 0;
  const map = {
    zoom: 4, handlers: {}, layers: new Set(),
    getZoom() { return this.zoom; },
    getCenter() { return this.center; },
    on(events, callback) {
      events.split(" ").forEach(event => { (this.handlers[event] ||= []).push(callback); });
    },
    fire(event) { (this.handlers[event] || []).forEach(callback => callback()); },
    setView(center, zoom, options = {}) {
      const apply = () => {
        this.fire("zoomstart");
        this.zoom = Math.max(0, Math.min(19, Math.round(zoom)));
        this.center = center;
        mutations.push({zoom: this.zoom, center});
        this.fire("zoomend");
      };
      // Model Leaflet's delayed default zoom animation and effective zoom limits.
      if (this.loaded && mapOptions.zoomAnimation !== false && options.animate !== false) deferred.push(apply);
      else apply();
      this.loaded = true;
      return this;
    },
    getBoundsZoom(bounds) {
      const lat = bounds.points.map(point => point[0]);
      return Math.max(...lat) - Math.min(...lat) > 1 ? 11 : 16;
    },
    fitBounds(bounds, options) {
      return this.setView(bounds.getCenter(), Math.min(options.maxZoom, this.getBoundsZoom(bounds)), options);
    },
    getBounds() { return {pad: () => ({contains: () => false})}; },
    invalidateSize() {},
    removeLayer(layer) { this.layers.delete(layer); },
    hasLayer(layer) { return this.layers.has(layer); },
  };
  const layer = () => ({
    addTo(target) { if (target === map) map.layers.add(this); return this; },
    clearLayers() {}, setLatLng() {}, bindPopup() { return this; },
  });
  const bounds = points => ({
    points, pad: () => bounds(points), getCenter: () => points[0],
  });
  const L = {
    map: (_id, options) => { mapOptions = options; return map; },
    layerGroup: layer, marker: layer, polyline: layer, circleMarker: layer,
    tileLayer: layer, divIcon: options => options, latLngBounds: bounds,
  };
  const context = {
    console, Date, Intl, URLSearchParams, Error, L,
    performance: {now: () => elapsed},
    document: {
      getElementById: get, createElement: () => new Element(),
      createTextNode: text => { const element = new Element(); element.textContent = text; return element; },
      addEventListener: (_event, callback) => { initialize = callback; },
    },
    window: {
      L, setTimeout: callback => deferred.push(callback),
      setInterval: (callback, delay) => { intervals.set(delay, callback); return delay; },
      clearInterval: id => intervals.delete(id),
    },
    fetch: async () => {
      const captured = JSON.parse(JSON.stringify(payload));
      if (hold) await new Promise(resolve => { pendingResponse = resolve; });
      return {ok: true, json: async () => captured};
    },
  };
  vm.createContext(context);
  vm.runInContext(source, context);
  const run = code => vm.runInContext(code, context);
  run("renderLatest = renderActivity = renderCounts = renderDecodedObuData = () => {}");
  get("range-filter").value = "24";
  const flush = async () => {
    await new Promise(setImmediate);
    while (deferred.length) deferred.shift()();
  };
  const click = id => get(id).listeners.click();
  const evidence = [];
  const transition = async (id, label, zoom = map.getZoom()) => {
    const before = mutations.length;
    click(id);
    assert.equal(map.getZoom(), zoom, `${label}: immediate effective zoom`);
    await flush();
    assert.equal(map.getZoom(), zoom, `${label}: settled effective zoom`);
    assert.ok(mutations.slice(before).every(change => change.zoom === zoom), `${label}: no transient/stale zoom`);
    evidence.push({sequence: label, zoom});
  };
  return {
    map, get, run, flush, click, transition, evidence, mutations, deferred,
    start: async data => { payload = data; initialize(); await flush(); },
    setPayload: data => { payload = data; elapsed += 30000; },
    poll: () => intervals.get(30000)(),
    hold: () => { hold = true; },
    release: () => { hold = false; pendingResponse(); },
    userZoom: value => { map.fire("zoomstart"); map.zoom = value; map.fire("zoomend"); },
  };
}

const first = "000000000001";
const second = "000000000002";
const time = minute => new Date(Date.UTC(2026, 8, 5, 10, minute)).toISOString();
function snapshot() {
  return {
    server: {ready: true}, generated_at: time(5),
    filters: {terminal_ids: [second]}, terminals: [first, second].map(terminal_id => ({terminal_id})),
    bus_status: [{
      terminal_id: second, last_ping: {received_at: time(5), accepted: true},
      latest_location: {
        terminal_id: second, positioned: true, latitude: 13, longitude: 77,
        gps_time: time(5), received_at: time(5), flags: {},
      },
    }],
    locations: [], counts: {locations: 0}, pagination: {},
    map: {external_tiles_enabled: false},
    trails: [first, second].map((terminal_id, bus) => ({
      terminal_id, route_number: null,
      points: [0, 1, 2, 3].map(minute => ({
        terminal_id, latitude: 12 + minute + 30 * (1 - bus), longitude: 77,
        gps_time: time(minute), received_at: time(minute), speed_kph: 10, flags: {},
      })),
    })),
  };
}

(async () => {
  const h = harness();
  const payload = snapshot();
  await h.start(payload);
  assert.equal(h.map.getZoom(), 11, "Initial Live uses selected historical extent");
  assert.equal(h.run("state.playbackTracks.size"), 1, "Selected terminals remain filtered");
  await h.transition("playback-mode", "initial Live -> Playback");
  await h.transition("live-mode", "initial Playback -> Live");
  h.userZoom(9);
  await h.transition("playback-mode", "manual Live 9 -> calculated Playback 11", 11);
  await h.transition("live-mode", "calculated Playback 11 -> Live");
  h.userZoom(18);
  await h.transition("playback-mode", "manual Live 18 -> calculated Playback 11", 11);
  h.userZoom(8);
  await h.transition("live-mode", "manual Playback 8 -> calculated Live 11", 11);

  h.get("playback-range-start").value = "2";
  h.get("playback-range-start").listeners.input();
  await h.flush();
  assert.equal(h.run("state.playbackRangeStart"), 2);
  assert.equal(h.map.getZoom(), 16, "Explicit range edit may choose a new fitted zoom");
  await h.transition("live-mode", "narrow range Playback -> Live");
  assert.equal(h.run("state.playbackRangeStart"), 2, "Mode transition preserves range");
  await h.transition("playback-mode", "narrow range Live -> Playback");
  assert.equal(h.run("state.playbackRangeStart"), 2);
  await h.transition("live-mode", "narrow range round trip");

  h.hold();
  h.poll();
  await h.transition("playback-mode", "pending Live poll -> Playback");
  h.userZoom(7);
  h.release();
  await h.flush();
  assert.equal(h.map.getZoom(), 7, "Late Live response cannot fit Playback");
  await h.transition("live-mode", "late-response Playback -> calculated Live", 16);
  h.userZoom(7);
  const beforePoll = h.mutations.length;
  payload.bus_status[0].latest_location.latitude = 19;
  payload.trails[1].points.push({...payload.trails[1].points[3], gps_time: time(4), latitude: 20});
  h.setPayload(payload);
  h.poll();
  await h.flush();
  assert.equal(h.map.getZoom(), 7, "Live polling must never change zoom");
  assert.ok(h.mutations.slice(beforePoll).every(change => change.zoom === 7));
  assert.equal(h.run("state.playbackTimes[state.playbackRangeStart]"), Date.parse(time(2)));
  assert.equal(h.run("state.playbackTimes[state.playbackRangeEnd]"), Date.parse(time(3)));
  await h.transition("playback-mode", "refreshed Live -> calculated Playback", 16);
  await h.transition("live-mode", "refreshed Playback -> Live");

  // A pending resize or fit cannot overwrite a newer manual zoom/transition.
  h.get("playback-range-end").value = "2";
  h.get("playback-range-end").listeners.input();
  h.userZoom(10);
  await h.transition("live-mode", "range edit then manual zoom before deferred callbacks", 16);
  assert.equal(h.map.getZoom(), 16);
  for (const invalid of [null, {...payload.bus_status[0].latest_location, latitude: 0, longitude: 0}]) {
    payload.bus_status[0].latest_location = invalid;
    h.setPayload(payload);
    h.poll();
    await h.flush();
    assert.equal(h.map.getZoom(), 16);
  }
  const empty = harness();
  const noHistory = snapshot();
  noHistory.trails = [];
  await empty.start(noHistory);
  assert.equal(empty.map.getZoom(), 16, "No history starts from valid latest marker extent");
  await empty.transition("playback-mode", "empty history Live -> Playback");
  await empty.transition("live-mode", "empty history Playback -> Live");
  empty.hold();
  empty.click("playback-mode");
  empty.run("loadDashboard({reset: true})");
  empty.userZoom(6);
  empty.release();
  await empty.flush();
  assert.equal(empty.map.getZoom(), 6, "Pending filter response cannot overwrite a newer manual zoom");
  await empty.transition("live-mode", "filter response after manual zoom restores calculated window", 16);

  const noFix = harness();
  const noPositions = snapshot();
  noPositions.trails = [];
  noPositions.bus_status[0].latest_location = null;
  await noFix.start(noPositions);
  assert.equal(noFix.map.getZoom(), 4);
  noFix.setPayload(snapshot());
  noFix.poll();
  await noFix.flush();
  assert.equal(noFix.map.getZoom(), 4, "First valid fix arriving through Live polling cannot alter zoom");
  await noFix.transition("playback-mode", "no-fix startup then Live poll -> calculated Playback", 11);
  await noFix.transition("live-mode", "no-fix startup then Playback -> Live");
  console.log(JSON.stringify({
    effective_zoom_transitions: [...h.evidence, ...empty.evidence, ...noFix.evidence],
    live_poll_zoom: 7, no_fix_startup_poll_zoom: 4, pending_filter_manual_zoom: 6,
  }));
})().catch(error => { console.error(error); process.exitCode = 1; });
