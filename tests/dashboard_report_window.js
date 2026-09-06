"use strict";

const assert = require("node:assert/strict");
const path = require("node:path");
const {dashboardHarness} = require("./dashboard_unit_support");
const {now, hour, day, ids, contacts, iso, snapshot} = require("./dashboard_report_window_fixture");
const assets = path.resolve(process.argv[2]);

async function setup() {
  const h = dashboardHarness(assets, now);
  h.respond(({url}) => snapshot(url));
  h.initialize(); await h.app.flight;
  return h;
}
function change(h, id, value, event = "input") {
  h.get(id).value = String(value); h.get(id).dispatchEvent({type: event});
}
function custom(h) { change(h, "history-window", "custom", "change"); }
const read = (h, id) => h.run(`parseIST(el(${JSON.stringify(id)}).value)`);
const legend = h => h.get("report-range-legend").children;

const cases = {
  async landmarks() {
    const h = await setup();
    h.app.applySelection(new Set([ids[1]])); await h.app.flight;
    custom(h);
    assert.equal(h.app.customWindow.contacts.length, ids.length, "all observed buses, not selected subset");
    assert.deepEqual(Array.from(h.app.customWindow.contacts, contact => contact.time),
      contacts.map((contact, index) => index < 4 ? Date.parse(contact) : NaN));
    assert.equal(h.app.customWindow.domain.min, Date.parse(contacts[0]), "40-day contact is in domain");
    assert.equal(h.app.customWindow.domain.max, now);
    assert.ok(legend(h)[0].textContent.includes("Bus 1 / unchecked"));
    assert.ok(legend(h)[1].textContent.includes("Bus 2") && !legend(h)[1].textContent.includes("unchecked"));
    assert.equal(h.get("report-range-marks").querySelectorAll(".contact-tick").length, 4);
    const marks = h.get("report-range-marks").querySelectorAll(".contact-mark");
    assert.equal(marks.length, 2, "near/identical contacts share legible labels");
    assert.match(marks[1].title, /Bus 2.*2026-09-03T15:30:00.690/);
    assert.match(marks[1].title, /Bus 3/);
    assert.ok(!marks[1].title.includes("2026-09-06T14:30"), "GPS is not used as last contact");
    for (let index = 4; index < 8; index++) {
      assert.equal(legend(h)[index].querySelectorAll("button").length, 0, "unknown/future cannot set a fabricated time");
    }
    assert.match(legend(h)[6].textContent, /Future contact/);
    assert.deepEqual([...h.app.selection], [ids[1]]);
    assert.deepEqual(h.requests.at(-1).url.searchParams.getAll("terminal_id"), [ids[1]]);
    const withoutClock = h.run("contactLandmarks(operatorConsole.observedBuses(), NaN)");
    assert.ok(Array.from(withoutClock).every(contact => Number.isNaN(contact.time)), "no server clock means no verified landmarks");
    h.app.applySelection(new Set()); await h.app.flight;
    assert.equal(h.app.customWindow.contacts.length, ids.length);
    assert.ok(legend(h).every(row => row.classList.contains("is-unselected")));
    assert.equal(h.app.noneSelected, true, "landmarks never turn empty selection into all buses");
    h.app.clock = {server: now + 600000, monotonic: 0};
    h.app.data = snapshot(new URL("http://localhost"), 600);
    custom(h);
    assert.equal(h.app.customWindow.contacts[1].time, now + 600000, "reopening explicitly refreshes frozen contacts");
  },
  async synchronization() {
    const h = await setup(); custom(h);
    const count = h.requests.length;
    change(h, "history-from", "2026-07-01T05:30:00.123");
    assert.equal(Number(h.get("report-range-start").value), Date.parse("2026-07-01T00:00:00.123Z"));
    assert.equal(h.app.customWindow.domain.min, Date.parse("2026-07-01T00:00:00.123Z"));
    change(h, "report-range-start", now - day - 1234);
    assert.equal(read(h, "history-from"), now - day - 1234);
    change(h, "report-range-end", now - hour);
    assert.equal(read(h, "history-to"), now - hour);
    assert.equal(h.get("report-range-start").getAttribute("aria-valuetext"),
      "Start: 2026-09-05 15:29:59.456 IST");
    assert.equal(h.requests.length, count, "draft edits never fetch");
    assert.equal(h.app.query.window, "24");
    change(h, "history-from", "");
    assert.equal(h.get("report-range-start").disabled, true);
    assert.match(h.get("report-range-status").textContent, /Choose both/);
    change(h, "history-from", "2026-09-05T15:30:00.1");
    assert.equal(read(h, "history-from"), Date.parse("2026-09-05T10:00:00.100Z"));
    assert.equal(h.get("report-range-start").disabled, false);
    change(h, "history-to", "2026-09-08T15:30:00");
    assert.equal(h.app.customWindow.domain.max, Date.parse("2026-09-08T10:00:00Z"));
  },
  async crossing() {
    const h = await setup(); custom(h);
    const end = read(h, "history-to");
    change(h, "report-range-start", end + 10);
    assert.equal(read(h, "history-from"), end);
    assert.equal(read(h, "history-to"), end, "other thumb never moves");
    assert.match(h.get("report-range-status").textContent, /earlier than/);
    const count = h.requests.length;
    h.app.applyHistory();
    assert.equal(h.requests.length, count);
    assert.equal(h.get("request-error").hidden, false);
    h.get("report-range-start").dispatchEvent({type: "keydown", key: "ArrowLeft"});
    assert.equal(read(h, "history-from"), end - 60000);
    change(h, "report-range-end", end - 2 * hour);
    assert.equal(read(h, "history-to"), end - 60000);
    h.get("report-range-end").dispatchEvent({type: "keydown", key: "PageUp"});
    assert.equal(read(h, "history-to"), end);
    change(h, "history-from", "2026-09-09T15:30:00");
    assert.match(h.get("report-range-status").textContent, /earlier than/, "inverted exact dates are not normalized");
  },
  async initialization() {
    const h = await setup();
    for (const preset of ["1", "168", "720"]) {
      change(h, "history-window", preset, "change"); await h.app.flight;
      h.get("history-from").value = "2020-01-01T00:00";
      custom(h);
      assert.equal(read(h, "history-from"), Date.parse(h.app.history.filters.from));
      assert.equal(read(h, "history-to"), Date.parse(h.app.history.filters.to));
      assert.equal(read(h, "history-to") - read(h, "history-from"), Number(preset) * hour);
    }
    h.get("fit-view").click(); await h.app.flight;
    change(h, "history-from", "2026-08-31T15:30:00.690");
    h.get("fit-view").click(); await h.app.flight;
    custom(h);
    assert.equal(read(h, "history-from"), Date.parse("2026-08-31T10:00:00.690Z"));
    change(h, "history-window", "all", "change"); await h.app.flight;
    custom(h);
    assert.equal(read(h, "history-to") - read(h, "history-from"), day, "unbounded all-time starts with a bounded draft");
    const p = await setup();
    let release;
    p.respond(async ({url}) => {
      await new Promise(resolve => { release = resolve; });
      return snapshot(url);
    });
    change(p, "history-window", "6", "change");
    custom(p);
    assert.equal(read(p, "history-to") - read(p, "history-from"), 6 * hour, "pending preset wins over old loaded window");
    release(); await p.app.flight;
  },
  async polling() {
    const h = await setup(); custom(h);
    change(h, "report-range-start", now - 4 * day);
    const domain = {...h.app.customWindow.domain}, from = h.get("history-from").value;
    const oldContacts = Array.from(h.app.customWindow.contacts, item => item.time);
    let release;
    h.respond(async ({url}) => {
      await new Promise(resolve => { release = resolve; });
      return snapshot(url, 600);
    });
    h.get("report-range-start").dispatchEvent({type: "pointerdown"});
    h.app.request(); h.app.request();
    change(h, "report-range-end", now - 2 * day);
    release(); await h.app.flight;
    assert.deepEqual({...h.app.customWindow.domain}, domain);
    assert.equal(h.get("history-from").value, from);
    assert.equal(read(h, "history-to"), now - 2 * day);
    assert.deepEqual(Array.from(h.app.customWindow.contacts, item => item.time), oldContacts);
    assert.equal(h.app.data.observed_buses[1].last_ping.received_at, iso(600000));
    assert.equal(h.maximumActive, 1);
    assert.equal(h.app.query.window, "24");
    assert.equal(h.requests.at(-1).url.searchParams.has("playback"), false);
    assert.equal(h.get("report-range-start").value, String(now - 4 * day));
  },
  async validation() {
    const h = await setup(); custom(h);
    change(h, "history-from", h.run(`inputIST(${now - 31 * day})`));
    h.app.applyHistory(); await h.app.flight;
    assert.equal(h.requests.at(-1).url.searchParams.get("from"), iso(-31 * day));
    const count = h.requests.length, query = {...h.app.query};
    change(h, "history-from", h.run(`inputIST(${now - 31 * day - 1})`));
    assert.match(h.get("report-range-status").textContent, /31 days/);
    h.get("fit-view").click();
    assert.match(h.get("request-error-text").textContent, /31 days/);
    assert.equal(h.requests.length, count);
    assert.deepEqual({...h.app.query}, query, "rejection preserves previously applied range");
    assert.equal(h.app.customWindow.domain.min, Date.parse(contacts[0]), "broad domain is not silently restricted");
  },
  async exact() {
    const h = await setup(); custom(h);
    h.app.replayScope = "all"; h.get("replay-window").value = "all";
    legend(h)[1].querySelectorAll("button")[0].click();
    legend(h)[3].querySelectorAll("button")[1].click();
    assert.equal(read(h, "history-from"), Date.parse(contacts[1]));
    assert.equal(read(h, "history-to"), Date.parse(contacts[3]));
    const requests = h.requests.length;
    h.get("fit-view").click(); await h.app.flight;
    assert.equal(h.requests.length, requests + 1);
    assert.equal(h.requests.at(-1).url.searchParams.get("from"), contacts[1]);
    assert.equal(h.requests.at(-1).url.searchParams.get("to"), contacts[3]);
    assert.equal(h.requests.at(-1).url.searchParams.get("playback"), "window");
    assert.equal(h.app.history.locations.length, 3, "inclusive exact receive bounds include both endpoint contacts");
    assert.equal(h.app.replay.times.length, 0, "different GPS time must not become period playback");
    assert.equal(h.app.noneSelected, false);
    assert.equal(h.app.selection.size, 0);
  },
};
assert.ok(Object.hasOwn(cases, process.argv[3]));
cases[process.argv[3]]().then(() => console.log(JSON.stringify({case: process.argv[3], passed: true})))
  .catch(error => { console.error(error); process.exitCode = 1; });
