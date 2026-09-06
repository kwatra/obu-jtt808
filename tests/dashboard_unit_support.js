"use strict";

const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const {Element, createDocument} = require("./dashboard_dom_support");
const {withActivity} = require("./dashboard_activity_fixture");

class Point {
  constructor(x, y) { this.x = x; this.y = y; }
  add(other) { return new Point(this.x + other.x, this.y + other.y); }
  subtract(other) { return new Point(this.x - other.x, this.y - other.y); }
  divideBy(value) { return new Point(this.x / value, this.y / value); }
  round() { return new Point(Math.round(this.x), Math.round(this.y)); }
}

class Bounds {
  constructor(points, margin = 0) {
    this.points = points.map(point => Array.isArray(point)
      ? {lat: Number(point[0]), lng: Number(point[1])}
      : {lat: Number(point.lat), lng: Number(point.lng)});
    this.margin = margin;
  }
  pad(margin) { return new Bounds(this.points, margin); }
  getNorthEast() {
    return {
      lat: Math.max(...this.points.map(point => point.lat)),
      lng: Math.max(...this.points.map(point => point.lng)),
    };
  }
  getSouthWest() {
    return {
      lat: Math.min(...this.points.map(point => point.lat)),
      lng: Math.min(...this.points.map(point => point.lng)),
    };
  }
  getCenter() {
    const northEast = this.getNorthEast(), southWest = this.getSouthWest();
    return {lat: (northEast.lat + southWest.lat) / 2, lng: (northEast.lng + southWest.lng) / 2};
  }
}

class Layer {
  addTo(target) {
    if (typeof target.addLayer === "function") target.addLayer(this);
    else target.layers?.add(this);
    this.target = target;
    return this;
  }
  bindPopup(callback) { this.popup = callback; return this; }
}

class LayerGroup extends Layer {
  constructor() { super(); this.layers = new Set(); }
  addLayer(layer) { this.layers.add(layer); }
  clearLayers() { this.layers.clear(); }
}

class Marker extends Layer {
  constructor(position, options = {}) {
    super();
    this.position = {lat: Number(position[0]), lng: Number(position[1])};
    this.options = options;
    this.element = options.icon?.html || new Element("span");
    this.handlers = new Map();
    this.moves = 0;
  }
  getLatLng() { return {...this.position}; }
  getElement() { return this.element; }
  setLatLng(position) {
    this.position = {lat: Number(position[0]), lng: Number(position[1])};
    this.moves += 1;
    this.fire("move");
    return this;
  }
  on(type, callback) {
    if (!this.handlers.has(type)) this.handlers.set(type, []);
    this.handlers.get(type).push(callback);
    return this;
  }
  fire(type) { for (const callback of this.handlers.get(type) || []) callback(); }
}

class FakeMap {
  constructor(options, mutations) {
    this.options = options;
    this.mutations = mutations;
    this.layers = new Set();
    this.handlers = new Map();
    this.zoom = 4;
    this.center = {lat: 20, lng: 78};
    this.size = new Point(801, 501);
  }
  on(types, callback) {
    for (const type of types.split(" ")) {
      if (!this.handlers.has(type)) this.handlers.set(type, []);
      this.handlers.get(type).push(callback);
    }
    return this;
  }
  fire(type) { for (const callback of this.handlers.get(type) || []) callback(); }
  setView(center, zoom, options = {}) {
    this.fire("movestart");
    const value = Array.isArray(center) ? {lat: Number(center[0]), lng: Number(center[1])}
      : {lat: Number(center.lat), lng: Number(center.lng)};
    this.center = value;
    this.zoom = Math.max(0, Math.min(19, Math.round(zoom)));
    this.mutations.push({kind: "view", center: {...value}, zoom: this.zoom, options});
    return this;
  }
  fitBounds(bounds, options = {}) {
    const zoom = Math.min(options.maxZoom ?? 19, this.getBoundsZoom(bounds));
    this.mutations.push({kind: "fit", points: bounds.points.map(point => ({...point})),
      margin: bounds.margin, zoom, options});
    return this.setView(bounds.getCenter(), zoom, options);
  }
  getBoundsZoom(bounds) {
    const latitudes = bounds.points.map(point => point.lat);
    const longitudes = bounds.points.map(point => point.lng);
    const span = Math.max(
      Math.max(...latitudes) - Math.min(...latitudes),
      Math.max(...longitudes) - Math.min(...longitudes),
    );
    return span > 1 ? 11 : 16;
  }
  getZoom() { return this.zoom; }
  getCenter() { return {...this.center}; }
  getSize() { return this.size; }
  project(value, zoom) {
    const point = Array.isArray(value) ? {lat: value[0], lng: value[1]} : value;
    const scale = 2 ** zoom;
    return new Point(Number(point.lng) * scale, Number(point.lat) * scale);
  }
  unproject(point, zoom) {
    const scale = 2 ** zoom;
    return {lat: point.y / scale, lng: point.x / scale};
  }
  invalidateSize() { return this; }
  addLayer(layer) { this.layers.add(layer); }
  removeLayer(layer) { this.layers.delete(layer); }
  eachLayer(callback) { this.layers.forEach(callback); }
}

function dashboardHarness(assets, now = Date.parse("2026-09-05T12:00:00Z"), {actualDefault = false, fitActive = actualDefault} = {}) {
  const {get, root} = createDocument(assets);
  const source = fs.readFileSync(path.join(assets, "dashboard.js"), "utf8");
  const timers = [], requests = [], mutations = [], resizeObservers = [], timeouts = [];
  let initialize, elapsed = 0, active = 0, maximumActive = 0;
  let responder = async () => ({});
  class FixedDate extends Date {
    constructor(...args) { super(...(args.length ? args : [now])); }
    static now() { return now; }
  }
  class ResizeObserver {
    constructor(callback) { this.callback = callback; resizeObservers.push(this); }
    observe() {}
    trigger(width = 801, height = 501) {
      this.callback([{contentRect: {width, height}}]);
    }
  }
  let map;
  const L = {
    map: (_id, options) => { map = new FakeMap(options, mutations); return map; },
    control: {zoom: () => ({addTo() { return this; }})},
    layerGroup: () => new LayerGroup(),
    tileLayer: () => new Layer(),
    marker: (position, options) => new Marker(position, options),
    circleMarker: (position, options) => new Marker(position, options),
    polyline: () => new Layer(),
    divIcon: options => options,
    latLngBounds: points => new Bounds(points),
  };
  const context = {
    console, Date: FixedDate, Intl, URLSearchParams, L, ResizeObserver,
    AbortSignal: {
      timeout(ms) {
        const signal = AbortSignal.timeout(ms);
        timeouts.push({ms, signal});
        return signal;
      },
    },
    performance: {now: () => elapsed},
    document: {
      getElementById: get,
      createElement: tag => new Element(tag),
      createTextNode: text => { const node = new Element("#text"); node.textContent = text; return node; },
      querySelectorAll: selector => root.querySelectorAll(selector),
      addEventListener: (type, callback) => { if (type === "DOMContentLoaded") initialize = callback; },
    },
    window: {
      setInterval(callback, ms) { timers.push({callback, ms}); return timers.length; },
    },
    requestAnimationFrame: callback => {
      context.__animation = callback;
      return 91;
    },
    cancelAnimationFrame() { context.__animation = null; },
    fetch: async (url, options) => {
      const request = {url: new URL(url, "http://localhost"), options};
      requests.push(request);
      active += 1;
      maximumActive = Math.max(maximumActive, active);
      try {
        const result = await responder(request);
        const response = result && Object.hasOwn(result, "payload") ? result : {payload: result};
        let payload = structuredClone(response.payload);
        if (!Object.hasOwn(payload, "observed_buses") && response.ok !== false) payload.observed_buses = payload.bus_status || [];
        if (request.url.searchParams.has("playback") && !Object.hasOwn(payload, "playback") && response.ok !== false) {
          payload.playback = {scope: request.url.searchParams.get("playback"), per_bus_limit: 200,
            locations: payload.locations || [], trails: payload.trails || [],
            buses: (payload.bus_status || []).map(bus => ({terminal_id: bus.terminal_id, has_more: false}))};
        }
        if (!actualDefault && response.ok !== false) payload = withActivity(payload, request.url);
        return {
          ok: response.ok ?? true,
          status: response.status ?? (response.ok === false ? 503 : 200),
          json: async () => payload,
        };
      } finally {
        active -= 1;
      }
    },
  };
  vm.createContext(context);
  vm.runInContext(source, context);
  const run = code => vm.runInContext(code, context);
  const app = run("operatorConsole");
  if (!actualDefault) { app.query.window = "24"; get("history-window").value = "24"; }
  get("fit-active-only").checked = fitActive;
  return {
    app, context, get, run, timers, requests, mutations, resizeObservers, timeouts,
    get map() { return map; },
    get maximumActive() { return maximumActive; },
    initialize() { initialize(); },
    respond(callback) { responder = typeof callback === "function" ? callback : async () => callback; },
    advance(ms) { elapsed += ms; },
    timer(ms) { return timers.find(timer => timer.ms === ms); },
    userView(center, zoom) { map.setView(center, zoom, {animate: false}); },
    flush: () => new Promise(setImmediate),
  };
}

module.exports = {dashboardHarness};
