"use strict";

const assert = require("node:assert/strict");
const path = require("node:path");
const {harness} = require("./dashboard_dom_support");
const assets = path.resolve(process.argv[2]);
const scenario = process.argv[3];
const flush = () => new Promise(setImmediate);
const terminals = ["000000000001", "000000000002"];

async function queries() {
  const h = harness(assets);
  h.stubSnapshots(); h.initialize(); await h.app.flight;
  assert.equal(h.get("history-window").value, "24");
  assert.equal(h.get("history-from").value, "2026-08-26T17:30:00");
  assert.equal(h.get("history-to").value, "2026-08-27T17:30:00");
  const first = h.requests[0].url.searchParams;
  assert.equal(Date.parse(first.get("to")) - Date.parse(first.get("from")), 86400000);
  assert.deepEqual(first.getAll("terminal_id"), []);
  assert.equal(h.run('inputIST(Date.parse("2026-08-27T20:00:00Z"))'), "2026-08-28T01:30:00");
  assert.match(h.run('formatIST("2026-08-27T12:00:00Z")'), /17:30:00 IST$/);
  assert.match(h.run('ageText("2026-08-27T17:30:00Z", Date.parse("2026-08-27T12:00:00Z"))'), /ahead of server/);
  h.app.data = {terminals: terminals.map(terminal_id => ({terminal_id}))};
  h.app.labels = new Map(terminals.map((id, index) => [id, `Bus ${index + 1}`]));
  h.app.openSelection();
  let boxes = h.get("selection-options").querySelectorAll("input");
  assert.match(h.get("selection-options").textContent, /Bus 1.*000000000001.*Bus 2.*000000000002/);
  boxes.forEach(box => { box.checked = false; });
  boxes[1].checked = true;
  h.get("selection-apply").click(); await h.app.flight;
  assert.deepEqual(h.requests.at(-1).url.searchParams.getAll("terminal_id"), [terminals[1]]);
  h.app.openSelection();
  boxes = h.get("selection-options").querySelectorAll("input");
  assert.deepEqual(boxes.map(box => box.checked), [false, true]);
  h.app.cursors = [null, 9]; h.app.page = 1;
  boxes.forEach(box => { box.checked = true; });
  h.get("selection-apply").click(); await h.app.flight;
  assert.deepEqual(h.requests.at(-1).url.searchParams.getAll("terminal_id"), []);
  assert.equal(h.requests.at(-1).url.searchParams.has("before_id"), false);
  assert.equal(h.app.page, 0);
  h.respond(async () => ({entries: [], pagination: {has_older: false}, redacted_fields: []}));
  await h.app.loadEvents(true);
  assert.equal(h.requests.at(-1).url.pathname, "/api/logs");
  assert.deepEqual(h.requests.at(-1).url.searchParams.getAll("terminal_id"), []);
  assert.equal(h.requests.at(-1).url.searchParams.has("from"), false);
  h.app.openSelection(); h.get("selection-all").click(); h.get("selection-apply").click(); await h.app.flight;
  assert.deepEqual(h.requests.at(-1).url.searchParams.getAll("terminal_id"), []);
  await h.app.loadEvents(true);
  assert.deepEqual(h.requests.at(-1).url.searchParams.getAll("terminal_id"), []);
  h.app.query = {window: "custom", from: "2026-08-28T00:15:00", to: "2026-08-28T01:15:00"};
  assert.equal(h.app.parameters().get("from"), "2026-08-27T18:45:00.000Z");
  assert.equal(h.app.parameters().get("to"), "2026-08-27T19:45:00.000Z");
  h.app.query = {window: "all"};
  assert.equal(h.app.parameters().get("scope"), "all");
  assert.equal(h.app.parameters().has("from"), false);
  assert.equal(h.app.parameters().has("to"), false);
  const before = h.renders.length;
  let release, held = true;
  h.respond(async () => { if (held) await new Promise(resolve => { release = resolve; }); return {}; });
  const inFlight = h.app.request();
  h.app.openSelection();
  h.get("selection-options").querySelectorAll("input").forEach(box => { box.checked = true; });
  h.get("selection-apply").click();
  h.app.openSelection(); h.get("selection-all").click(); h.get("selection-apply").click();
  h.app.openSelection(); h.get("selection-none").click(); h.get("selection-options").querySelectorAll("input")[0].checked = true; h.get("selection-apply").click();
  held = false; release(); await inFlight; await flush();
  assert.equal(h.renders.length, before + 1, "superseded payload never reaches rendering");
  assert.deepEqual(h.requests.at(-1).url.searchParams.getAll("terminal_id"), [terminals[0]]);
  assert.equal(h.get("selection-options").querySelectorAll("input")[0].checked, true);
  assert.equal(h.get("selection-options").querySelectorAll("input")[1].checked, false);
  for (const request of h.requests) {
    assert.equal(request.options.credentials, "same-origin");
    assert.equal(request.options.headers.Accept, "application/json");
  }
}

async function usability() {
  const h = harness(assets);
  h.stubSnapshots(); h.initialize(); await h.app.flight;
  const poll = h.timers.find(timer => timer.ms === 30000);
  assert.equal(h.timers.filter(timer => timer.ms === 30000).length, 1);
  assert.equal(h.timers.filter(timer => timer.ms === 1000).length, 1);
  assert.equal(h.requests.length, 1);
  poll.callback(); await h.app.flight;
  assert.equal(h.requests.length, 2);
  h.get("auto-sync").checked = false; h.get("auto-sync").dispatchEvent({type: "change"});
  poll.callback(); await flush();
  assert.equal(h.requests.length, 2);
  assert.match(h.get("sync-status").textContent, /paused/);
  h.get("auto-sync").checked = true; h.app.mode = "playback"; h.app.animation = 7;
  h.app.syncStatus(); poll.callback(); await h.app.flight;
  assert.match(h.get("sync-status").textContent, /replay stays fixed/);
  assert.equal(h.app.animation, 7);
  h.app.pause(); poll.callback(); await h.app.flight;
  assert.equal(h.requests.length, 4);
  h.get("history-window").value = "custom";
  h.get("history-from").value = ""; h.get("history-to").value = "";
  const requests = h.requests.length;
  h.get("service-state").textContent = "Service ready";
  h.get("history-form").dispatchEvent({type: "submit"});
  assert.equal(h.requests.length, requests);
  assert.match(h.get("request-error-text").textContent, /Choose both/);
  assert.equal(h.get("service-state").textContent, "Service ready");
  for (const [from, to, warning] of [
    ["2026-09-05T15:00", "2026-09-05T14:00", /earlier/],
    ["2026-09-05T15:00", "2026-10-07T15:00", /31 days/],
  ]) {
    h.get("history-from").value = from; h.get("history-to").value = to;
    h.get("history-form").dispatchEvent({type: "submit"});
    assert.equal(h.requests.length, requests); assert.match(h.get("request-error-text").textContent, warning);
  }
  h.get("history-to").value = "2026-09-05T16:00";
  h.get("history-form").dispatchEvent({type: "submit"}); await h.app.flight;
  assert.equal(h.requests.at(-1).url.searchParams.get("from"), "2026-09-05T09:30:00.000Z");
  h.run(`operatorConsole.replay = new HistoryTrack({trails:[{terminal_id:"000000000001",points:[
    {gps_time:"2026-09-05T08:00:00Z",latitude:12,longitude:77},
    {gps_time:"2026-09-05T08:01:00Z",latitude:12.01,longitude:77.01},
    {gps_time:"2026-09-05T08:02:00Z",latitude:12.02,longitude:77.02}]}]});operatorConsole.renderTimeline();`);
  assert.equal(h.get("replay-play").disabled, false);
  assert.match(h.get("range-start-time").textContent, /IST/);
  assert.equal(h.get("replay-start").getAttribute("aria-valuetext"), h.get("range-start-time").textContent);
  h.get("replay-start").value = "1"; h.get("replay-start").dispatchEvent({type: "input"});
  assert.equal(h.app.replay.start, 1);
  assert.equal(h.app.mode, "playback");
  assert.ok(h.app.scene.referencePoints.every(point => point.latitude >= 12.01));
  h.get("replay-reset").click();
  assert.equal(h.app.replay.start, 0); assert.equal(h.app.replay.end, 2);
  const fits = h.app.scene.fits.length; h.get("fit-view").click();
  assert.equal(h.app.scene.fits.length, fits + 1);
  h.run("operatorConsole.replay=new HistoryTrack({});operatorConsole.renderTimeline()");
  assert.equal(h.get("replay-play").disabled, true);
  assert.equal(h.get("replay-reset").disabled, true);
  assert.match(h.get("replay-summary").textContent, /No positioned fixes/);
  assert.equal(h.get("range-first").textContent, "No fixes");
  h.get("fit-view").click();
  assert.equal(h.app.scene.referencePoints.length, 0, "empty fit explicitly restores neutral view");
  h.get("diagnostics-open").click(); assert.equal(h.get("diagnostics-dialog").open, true);
}

async function busStatus() {
  const h = harness(assets);
  const now = Date.parse("2026-08-27T12:00:00Z");
  for (const [time, expected] of [
    ["2026-08-27T11:54:04Z", "5m 56s ago"], ["2026-08-27T12:00:00Z", "0s ago"],
    ["2026-08-27T11:00:00Z", "1h 0m ago"], ["2026-08-26T10:57:56Z", "1d 1h ago"],
    ["2026-08-27T12:00:30Z", "30s ahead of server"], [null, "Unknown"], ["invalid", "Unknown"],
  ]) assert.equal(h.run(`ageText(${JSON.stringify(time)},${now})`), expected);
  h.app.labels = new Map([["000000000001", "Bus 1"], ["000000000002", "Bus 2"], ["000000000003", "Bus 3"]]);
  const statuses = [
    {terminal_id: "000000000003", last_ping: null, latest_location: null},
    {terminal_id: "000000000002", last_ping: {received_at: "2026-08-27T11:54:04Z", message_id: "0x0002", accepted: true},
      latest_location: {latitude: 13.1, longitude: 77.7, gps_time: "2026-08-27T10:00:00Z",
        received_at: "2026-08-27T10:00:01Z", positioned: true, acc_on: true, speed_kph: 24,
        flags: {stale: true, clock_skewed: true}, alarm: 0}},
  ];
  h.app.data = {bus_status: statuses, terminals: [...h.app.labels].map(([terminal_id]) => ({terminal_id})), thresholds: {}};
  h.app.clock = {server: now, monotonic: 0}; h.app.renderFleet();
  const cards = () => h.get("fleet-list").children;
  assert.equal(cards().length, 2);
  assert.match(cards()[0].textContent, /Bus 2.*000000000002/);
  assert.match(cards()[1].textContent, /Bus 3/);
  assert.match(cards()[0].textContent, /5m 56s ago/);
  h.advance(2000); h.app.renderFleet();
  assert.match(cards()[0].textContent, /5m 58s ago/);
  assert.match(cards()[0].textContent, /13\.100000, 77\.700000/);
  assert.match(cards()[0].textContent, /Stale GPS time/);
  assert.match(cards()[1].textContent, /Unknown.*No location received/);
  h.app.openBus("000000000002");
  const detail = h.get("report-content").textContent;
  assert.match(detail, /0x0002/); assert.match(detail, /24 km\/h \/ OBU reported/);
  assert.match(detail, /Receive \/ GPS clock skew/); assert.match(detail, /IST/);
  statuses[1].last_ping.accepted = false;
  statuses[1].last_ping.error_code = "<img src=x onerror=alert(1)>";
  statuses[1].latest_location.positioned = false;
  statuses[1].latest_location.flags = {zero_coordinate: true, unpositioned: true};
  h.app.data.bus_status = [statuses[1]]; h.app.renderFleet(); h.app.openBus("000000000002");
  assert.equal(cards().length, 1); assert.match(cards()[0].textContent, /Bus 2.*no usable fix/i);
  assert.match(cards()[0].textContent, /Last ping rejected/);
  assert.match(h.get("report-content").textContent, /<img src=x onerror=alert\(1\)>/);
  assert.equal(h.get("report-content").querySelectorAll("img").length, 0);
  assert.equal(h.get("report-content").querySelectorAll("script").length, 0);
  h.app.data.bus_status = []; h.app.renderFleet();
  assert.match(h.get("fleet-list").textContent, /No retained terminal activity/);
  assert.equal(h.app.cards.size, 0);
  h.advance(3000); h.app.renderFleet();
}

const scenarios = {queries, usability, "bus-status": busStatus};
if (!scenarios[scenario]) throw new Error(`Unknown control scenario: ${scenario}`);
scenarios[scenario]().then(() => console.log(JSON.stringify({scenario, timezone: process.env.TZ || "system", result: "passed"})))
  .catch(error => { console.error(error); process.exitCode = 1; });
