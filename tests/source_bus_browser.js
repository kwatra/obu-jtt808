"use strict";
const assert = require("node:assert/strict");
const {ChromiumSession} = require("./dashboard_cdp_support");
const browser = new ChromiumSession(process.argv[2], ".source-bus-browser-");
const base = process.argv[3];
const keys = ["192.0.2.11", "192.0.2.12", "192.0.2.13"].map(ip => `000000000000@${ip}`);

async function main() {
  try {
    await browser.launch(base + "/");
    await browser.until("typeof operatorConsole!=='undefined' && operatorConsole.data && !operatorConsole.busy");
    assert.equal(await browser.evaluate("operatorConsole.failed"), false);
    assert.deepEqual(await browser.evaluate("operatorConsole.observedBuses().map(bus=>bus.terminal_id).sort()"), keys);
    assert.equal(await browser.evaluate("operatorConsole.replay.byBus.size"), 3);
    assert.equal(await browser.evaluate("operatorConsole.scene.markers.size"), 3);
    await browser.evaluate(`operatorConsole.selectBus(${JSON.stringify(keys[0])}, false)`);
    await browser.until("!operatorConsole.busy && !operatorConsole.pending");
    assert.equal(await browser.evaluate("operatorConsole.selectedBuses().length"), 2);
    assert.equal(await browser.evaluate(`operatorConsole.scene.markers.has(${JSON.stringify(keys[0])})`), false);
    await browser.send("Page.navigate", {url: base + "/can?decoder=j1939"});
    await browser.until("typeof canConsole!=='undefined' && canConsole.snapshot && !canConsole.busy");
    assert.equal(await browser.evaluate("canConsole.failed"), false);
    assert.deepEqual(await browser.evaluate("canConsole.terminals.map(bus=>bus.terminal_id).sort()"), keys);
    assert.equal(await browser.evaluate("document.querySelectorAll('.can-plot[data-spn=\"190\"] .can-plot-series').length"), 3);
    await browser.evaluate(`canConsole.applySelection([${JSON.stringify(keys[1])}])`);
    await browser.until("!canConsole.busy && !canConsole.pending");
    await browser.evaluate("canElement('can-window').value='all';canElement('can-window').dispatchEvent(new Event('change'))");
    await browser.until("!canConsole.busy && !canConsole.pending");
    assert.equal(await browser.evaluate("canConsole.failed"), false);
    assert.ok(await browser.evaluate(`canConsole.snapshot.uploads.every(item=>item.terminal_id===${JSON.stringify(keys[1])})`));
    assert.equal(await browser.evaluate("document.querySelectorAll('.can-plot[data-spn=\"190\"] .can-plot-series').length"), 1);
    await browser.send("Emulation.setDeviceMetricsOverride",
      {width: 390, height: 844, deviceScaleFactor: 1, mobile: true});
    assert.equal(await browser.evaluate("document.documentElement.scrollWidth>innerWidth"), false);
    assert.equal(browser.errors.length, 0, JSON.stringify(browser.errors));
    assert.ok(browser.network.every(url => url.startsWith(base) || url.startsWith("data:")));
    console.log(JSON.stringify({source_scoped_map: true, source_scoped_can: true, errors: 0}));
  } finally {
    await browser.close();
  }
}
main().catch(error => {console.error(error); process.exitCode = 1;});
