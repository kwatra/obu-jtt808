"use strict";

// Deterministic DOM/clock support for controller tests; map geometry is tested in Chromium.
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const {withActivity} = require("./dashboard_activity_fixture");

class Element {
  constructor(tag = "div") {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.parentNode = null;
    this.attributes = {};
    this.dataset = {};
    this.style = {};
    this.value = "";
    this.checked = false;
    this.disabled = false;
    this.hidden = false;
    this.open = false;
    this.listeners = new Map();
    this.className = "";
    this.classList = {
      contains: name => this.className.split(/\s+/).includes(name),
      toggle: (name, force) => {
        const names = new Set(this.className.split(/\s+/).filter(Boolean));
        const include = force ?? !names.has(name);
        if (include) names.add(name); else names.delete(name);
        this.className = [...names].join(" ");
      },
    };
    this.classList.add = name => this.classList.toggle(name, true);
    this.classList.remove = name => this.classList.toggle(name, false);
    this.ownText = "";
  }
  get textContent() { return this.ownText + this.children.map(child => child.textContent).join(""); }
  set textContent(value) { this.ownText = String(value); this.children = []; }
  get firstElementChild() { return this.children[0] || null; }
  get lastElementChild() { return this.children.at(-1) || null; }
  contains(node) { return node === this || this.children.some(child => child.contains(node)); }
  // Geometry and animation are exercised with real Leaflet/Chromium, not this DOM stub.
  getBoundingClientRect() { return {left: 0, top: 0, width: 0, height: 0}; }
  append(...nodes) {
    for (let child of nodes) {
      if (typeof child === "string") { const text = new Element("#text"); text.textContent = child; child = text; }
      child.remove(); child.parentNode = this; this.children.push(child);
    }
  }
  prepend(...nodes) { const previous = [...this.children]; this.replaceChildren(...nodes, ...previous); }
  appendChild(node) { this.append(node); return node; }
  replaceChildren(...nodes) { this.children.forEach(child => { child.parentNode = null; }); this.children = []; this.ownText = ""; this.append(...nodes); }
  insertBefore(child, before) {
    child.remove(); child.parentNode = this;
    const index = before ? this.children.indexOf(before) : this.children.length;
    this.children.splice(index, 0, child);
  }
  remove() {
    if (this.parentNode) this.parentNode.children.splice(this.parentNode.children.indexOf(this), 1);
    this.parentNode = null;
  }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return this.attributes[name] ?? null; }
  addEventListener(type, callback) {
    if (!this.listeners.has(type)) this.listeners.set(type, []);
    this.listeners.get(type).push(callback);
  }
  dispatchEvent(event) {
    const detail = {target: this, currentTarget: this, preventDefault() {}, ...event};
    for (const callback of this.listeners.get(event.type) || []) callback(detail);
  }
  click() { if (!this.disabled) this.dispatchEvent({type: "click"}); }
  showModal() { this.open = true; }
  close() { this.open = false; this.dispatchEvent({type: "close"}); }
  matches(selector) {
    if (selector === "input:checked") return this.tagName === "INPUT" && this.checked;
    if (selector.startsWith(".")) return this.classList.contains(selector.slice(1));
    if (selector.startsWith("[data-")) {
      const key = selector.slice(6, -1).replace(/-([a-z])/g, (_, letter) => letter.toUpperCase());
      return key in this.dataset;
    }
    return this.tagName.toLowerCase() === selector;
  }
  querySelectorAll(selector) {
    return this.children.flatMap(child => [...(child.matches(selector) ? [child] : []), ...child.querySelectorAll(selector)]);
  }
}

function createDocument(assets) {
  const html = fs.readFileSync(path.join(assets, "index.html"), "utf8");
  const elements = new Map(), root = new Element("body");
  for (const match of html.matchAll(/<([\w-]+)\b([^>]*\bid="([^"]+)"[^>]*)>/g)) {
    const node = new Element(match[1]), attrs = match[2];
    node.checked = /\bchecked\b/.test(attrs); node.hidden = /\bhidden\b/.test(attrs); node.disabled = /\bdisabled\b/.test(attrs);
    node.value = attrs.match(/\bvalue="([^"]*)"/)?.[1] || "";
    node.type = attrs.match(/\btype="([^"]*)"/)?.[1] || "";
    if (node.tagName === "SELECT") {
      const options = html.slice(match.index).split("</select>")[0];
      node.value = options.match(/<option value="([^"]+)" selected/)?.[1] || options.match(/<option value="([^"]+)"/)?.[1] || "";
    }
    elements.set(match[3], node); root.append(node);
  }
  const get = id => {
    if (!elements.has(id)) throw new Error(`Missing real HTML id: ${id}`);
    return elements.get(id);
  };
  return {html, root, get};
}

function harness(assets, now = Date.parse("2026-08-27T12:00:00Z")) {
  const {html, root, get} = createDocument(assets);
  const timers = [], requests = [], renders = [];
  let initialize, elapsed = 0, responder = async () => ({});
  class FixedDate extends Date {
    constructor(...args) { super(...(args.length ? args : [now])); }
    static now() { return now; }
  }
  const context = {
    console, Date: FixedDate, Intl, URLSearchParams, AbortSignal,
    performance: {now: () => elapsed},
    document: {
      getElementById: get, createElement: tag => new Element(tag),
      createTextNode: text => { const node = new Element("#text"); node.textContent = text; return node; },
      querySelectorAll: selector => root.querySelectorAll(selector),
      addEventListener: (type, callback) => { if (type === "DOMContentLoaded") initialize = callback; },
    },
    window: {setInterval: (callback, ms) => { timers.push({callback, ms}); return timers.length; }},
    requestAnimationFrame: () => 100, cancelAnimationFrame() {},
    fetch: async (url, options) => {
      requests.push({url: new URL(url, "http://localhost"), options});
      let payload = await responder(url);
      if (!Object.hasOwn(payload, "observed_buses")) payload.observed_buses = payload.bus_status || [];
      if (new URL(url, "http://localhost").searchParams.has("playback") && !Object.hasOwn(payload, "playback")) {
        payload.playback = {scope: "all", per_bus_limit: 200, locations: payload.locations || [],
          trails: payload.trails || [], buses: []};
      }
      payload = withActivity(payload, new URL(url, "http://localhost"));
      return {ok: true, json: async () => payload};
    },
  };
  vm.createContext(context);
  const run = code => vm.runInContext(code, context);
  run(fs.readFileSync(path.join(assets, "dashboard.js"), "utf8"));
  run(`MapScene = class {
    constructor(owner) { this.owner=owner;this.inspectionRevision=0;this.referencePoints=[];this.fits=[]; }
    fit(points,preserve) { this.referencePoints=points;this.fits.push({points,preserve}); }
    restore() {} drawHistory() {} renderPositions() {} configure() {}
  }`);
  const app = run("operatorConsole");
  app.query.window = "24"; get("history-window").value = "24";
  get("fit-active-only").checked = false;
  return {html, get, run, app, timers, requests, renders, root, initialize: () => initialize(),
    advance: ms => { elapsed = ms; }, respond: callback => { responder = callback; },
    stubSnapshots: () => { app.accept = (data, replaceHistory) => { renders.push({data, replaceHistory}); }; }};
}

module.exports = {Element, createDocument, harness};
