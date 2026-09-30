"use strict";
const assert = require("node:assert/strict");
const {ChromiumSession} = require("./dashboard_cdp_support");
const browser = new ChromiumSession(process.argv[2], ".can-history-browser-");
const base = process.argv[3];
async function main() {
  try {
    await browser.launch(base + "/can?decoder=j1939");
    await browser.until("typeof canConsole!=='undefined' && !canConsole.busy && !canConsole.pending && canConsole.snapshot");
    await browser.evaluate("canElement('can-window').value='24';canElement('can-window').dispatchEvent(new Event('change'))");
    await browser.until("!canConsole.busy && !canConsole.pending && canConsole.snapshot");
    assert.equal(await browser.evaluate("canElement('can-reading-scope').value"), "history");
    assert.equal(await browser.evaluate("canConsole.snapshot.uploads.every(u=>u.readings.length===0)"), true);
    assert.equal(await browser.evaluate("canElement('can-signals').textContent.includes('2,000rpm')"), true);
    assert.equal(await browser.evaluate("canElement('can-signals').textContent.includes('60°C')"), true);
    assert.equal(await browser.evaluate("canElement('can-raw-details').open"), false);
    assert.ok(await browser.evaluate("canConsole.historyScanned>500"));
    assert.equal(await browser.evaluate("canConsole.snapshot.history.has_more"), false);
    assert.equal(await browser.evaluate("canElement('can-signals').textContent.includes('REJECTED ON RECEIPT')"), true);
    assert.equal(browser.errors.length, 0);
    console.log(JSON.stringify({historical_values_visible: true, automatic_history_scan: true}));
  } finally {await browser.close();}
}
main().catch(error => {console.error(error); process.exitCode=1;});
