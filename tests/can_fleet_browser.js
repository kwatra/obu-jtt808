"use strict";
const assert = require("node:assert/strict");
const {ChromiumSession, delay} = require("./dashboard_cdp_support");
const browser = new ChromiumSession(process.argv[2], ".can-fleet-browser-");
const base = process.argv[3];
const ids = ["000000000001", "000000000002", "000000000003", "000000000004"];
const preload = `
  window.canRequests = []; window.canHold = false; window.canFault = false;
  const originalFetch = window.fetch.bind(window);
  window.fetch = async(url, options) => {
    if (!String(url).startsWith("/api/can?")) return originalFetch(url, options);
    window.canRequests.push(String(url));
    if (window.canFault) return new Response("{}", {status:503});
    const response = await originalFetch(url, options);
    if (window.canHold) await new Promise(resolve => setTimeout(resolve, 150));
    return response;
  };
`;
async function settled() {
  await browser.until("typeof canConsole!=='undefined' && !canConsole.busy && !canConsole.pending && canConsole.snapshot");
  assert.equal(await browser.evaluate("canConsole.failed"), false, await browser.evaluate("canElement('can-error').textContent"));
}
async function change(id, value) {
  await browser.evaluate(`canElement(${JSON.stringify(id)}).value=${JSON.stringify(value)};canElement(${JSON.stringify(id)}).dispatchEvent(new Event('change'))`);
  await settled();
}
async function checkbox(id) {
  await browser.evaluate(`document.querySelector('#fleet-list input[value="${id}"]').click()`);
  await settled();
}
async function main() {
  try {
    await browser.launch(base + "/can?decoder=j1939", {timezone:"America/Los_Angeles", preload});
    await settled();
    await browser.evaluate("canElement('can-auto').checked=false");
    assert.equal(await browser.evaluate("canElement('can-window').value"), "active3");
    assert.ok(await browser.evaluate("window.canRequests[0].includes('active_min=3')"));
    assert.equal(await browser.evaluate("canConsole.snapshot.filters.from"), "2026-08-23T10:00:00.000Z");
    assert.equal(await browser.evaluate("canConsole.snapshot.filters.to"), "2026-08-23T10:19:59.999Z");
    assert.equal(await browser.evaluate("canElement('fleet-list').querySelectorAll('input:checked').length"), 4);
    assert.equal(await browser.evaluate("document.querySelectorAll('.can-plot').length"), 5);
    assert.equal(await browser.evaluate("document.querySelectorAll('.can-plot[data-spn=\"190\"]').length"), 1);
    const rpm = "document.querySelector('.can-plot[data-spn=\"190\"]')";
    assert.equal(await browser.evaluate(rpm + ".querySelectorAll('.can-plot-series').length"), 4);
    const strokes = await browser.evaluate(rpm + ".querySelectorAll('polyline') && Array.from(" + rpm + ".querySelectorAll('polyline')).map(line=>getComputedStyle(line).stroke)");
    assert.equal(new Set(strokes).size, 3, "Different bus lines must use distinct colors");
    const geometries = await browser.evaluate("Array.from(" + rpm + ".querySelectorAll('polyline')).map(line=>line.getAttribute('points'))");
    assert.equal(new Set(geometries).size, 1, "Equal values at equal times share the exact same chart axes");
    assert.ok(await browser.evaluate(rpm + ".querySelector('polyline.rejected')!==null"));
    assert.match(await browser.evaluate(rpm + ".textContent"), /CAN2.*No numeric readings/);
    assert.equal(await browser.evaluate("document.querySelectorAll('.can-chart').length"), 5);
    await checkbox(ids[0]);
    assert.match(await browser.evaluate("canElement('can-scope').textContent"), /No qualifying active period/);
    assert.equal(await browser.evaluate("canElement('fleet-list').querySelectorAll('input').length"), 4);
    assert.equal(await browser.evaluate("document.querySelectorAll('.can-chart').length"), 0);
    await change("can-window", "all");
    assert.equal(await browser.evaluate("document.querySelectorAll('.can-plot-series[data-plot-terminal=\"000000000001\"]').length"), 0);
    assert.equal(await browser.evaluate("canConsole.snapshot.uploads.some(u=>u.terminal_id==='000000000001')"), false);
    assert.equal(await browser.evaluate("canElement('fleet-list').lastElementChild.dataset.bus"), ids[0]);
    const originalColors = await browser.evaluate("Array.from(document.querySelectorAll('.can-plot-series')).map(g=>[g.dataset.plotTerminal,g.querySelector('polyline')?.getAttribute('stroke')]).filter(v=>v[1])");
    await change("fleet-sort", "terminal");
    await change("fleet-order", "asc");
    assert.deepEqual(await browser.evaluate("Array.from(document.querySelectorAll('.can-plot-series')).map(g=>[g.dataset.plotTerminal,g.querySelector('polyline')?.getAttribute('stroke')]).filter(v=>v[1])"), originalColors);
    await browser.evaluate("canElement('selection-none').click()");
    await settled();
    assert.equal(await browser.evaluate("canConsole.snapshot.counts.received"), 0);
    assert.equal(await browser.evaluate("canConsole.snapshot.filters.selection"), "none");
    assert.ok(await browser.evaluate("window.canRequests.at(-1).includes('selection=none')"));
    assert.equal(await browser.evaluate("document.querySelectorAll('.can-chart,.can-signal-card').length"), 0);
    assert.equal(await browser.evaluate("canElement('fleet-list').querySelectorAll('input').length"), 4);
    await checkbox(ids[0]);
    assert.equal(await browser.evaluate("canConsole.snapshot.uploads.every(u=>u.terminal_id==='000000000001')"), true);
    await browser.evaluate("canElement('selection-all').click()");
    await settled();
    await change("can-window", "custom");
    const requests = await browser.evaluate("window.canRequests.length");
    await browser.evaluate("canElement('can-from').value='2026-08-23T15:30';canElement('can-to').value='2026-08-23T15:40';canElement('can-from').dispatchEvent(new Event('input'))");
    assert.equal(await browser.evaluate("window.canRequests.length"), requests);
    await browser.evaluate("canElement('can-apply-history').click()");
    await settled();
    assert.equal(await browser.evaluate("canConsole.snapshot.filters.from"), "2026-08-23T10:00:00.000Z");
    assert.equal(await browser.evaluate("canConsole.snapshot.counts.received"), 10);
    await browser.evaluate("canElement('can-from').value='2026-08-23T15:50';canElement('can-apply-history').click()");
    assert.match(await browser.evaluate("canElement('can-error').textContent"), /From must be earlier.*displayed window has not changed/);
    assert.equal(await browser.evaluate("canConsole.snapshot.counts.received"), 10);
    await browser.evaluate("canElement('can-from').value='2026-08-23T15:30';canElement('can-range-start').value=String(Date.parse('2026-08-23T10:01:00Z'));canElement('can-range-start').dispatchEvent(new Event('input'))");
    assert.equal(await browser.evaluate("canParseIST(canElement('can-from').value)"), Date.parse("2026-08-23T10:01:00Z"));
    assert.equal(await browser.evaluate("canConsole.snapshot.filters.from"), "2026-08-23T10:00:00.000Z", "Dragging must not request history");
    for (const [width, height] of [[1440,1050], [390,844]]) {
      await browser.send("Emulation.setDeviceMetricsOverride", {width,height,deviceScaleFactor:1,mobile:width<500});
      await delay(80);
      assert.equal(await browser.evaluate("document.documentElement.scrollWidth>innerWidth"), false);
      assert.ok(await browser.evaluate(rpm + ".querySelector('svg').getBoundingClientRect().height>100"));
    }
    await change("can-window", "all");
    await browser.evaluate("window.canHold=true;canConsole.request();canConsole.applySelection(['000000000001']);canConsole.applySelection(['000000000002'])");
    await settled();
    assert.equal(await browser.evaluate("canConsole.snapshot.uploads.every(u=>u.terminal_id==='000000000002')"), true);
    assert.equal(await browser.evaluate("Array.from(document.querySelectorAll('.can-plot-series')).every(g=>g.dataset.plotTerminal==='000000000002')"), true);
    await browser.evaluate("window.canFault=true;canConsole.applySelection(['000000000003'])");
    await browser.until("!canConsole.busy && !canConsole.pending && canConsole.failed");
    assert.equal(await browser.evaluate("document.querySelectorAll('.can-chart,.can-signal-card').length"), 0, "Failed selection must not show another bus's old values");
    assert.equal(browser.errors.length, 0, JSON.stringify(browser.errors));
    assert.ok(browser.network.every(url=>url.startsWith(base)||url.startsWith("data:")));
    console.log(JSON.stringify({shared_metric_plots:true, active_window_parity:true, fleet_selection:true, custom_ist:true}));
  } finally { await browser.close(); }
}
main().catch(error=>{console.error(error);process.exitCode=1;});
