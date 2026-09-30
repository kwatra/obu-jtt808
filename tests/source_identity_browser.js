"use strict";
const assert = require("node:assert/strict");
const {ChromiumSession} = require("./dashboard_cdp_support");
const browser = new ChromiumSession(process.argv[2], ".source-identity-browser-");
const base = process.argv[3];
const ids = ["000000000000@192.0.2.11", "000000000000@192.0.2.12", "000000000123"];

async function settled() {
  await browser.until("typeof canConsole !== 'undefined' && !canConsole.busy && !canConsole.pending && canConsole.snapshot");
  assert.equal(await browser.evaluate("canConsole.failed"), false,
    await browser.evaluate("canElement('can-error').textContent"));
}

async function main() {
  try {
    await browser.launch(base + "/can?decoder=j1939");
    await settled();
    await browser.evaluate("canElement('can-auto').checked=false");
    assert.deepEqual(await browser.evaluate(
      "Array.from(document.querySelectorAll('#fleet-list input')).map(node=>node.value).sort()"), ids);
    assert.equal(await browser.evaluate("canConsole.snapshot.activity.resolved.matched"), true);
    const series = await browser.evaluate(
      "Array.from(document.querySelectorAll('.can-plot[data-spn=\"190\"] .can-plot-series')).map(node=>node.dataset.plotTerminal).sort()");
    assert.deepEqual(series, ids, "Same CAN address/metric must retain each zero source separately");
    await browser.evaluate("canElement('can-window').value='all';canElement('can-window').dispatchEvent(new Event('change'))");
    await settled();
    for (const identity of ids) {
      await browser.evaluate(`canConsole.applySelection([${JSON.stringify(identity)}])`);
      await settled();
      const snapshot = await browser.evaluate("canConsole.snapshot");
      assert.deepEqual(snapshot.filters.terminal_ids, [identity]);
      assert.equal(snapshot.uploads.length, 2);
      assert.ok(snapshot.uploads.every(row => row.terminal_id === identity));
      assert.ok(snapshot.history.series.every(row => row.terminal_id === identity));
      assert.deepEqual(await browser.evaluate(
        "Array.from(document.querySelectorAll('.can-plot[data-spn=\"190\"] .can-plot-series')).map(node=>node.dataset.plotTerminal)"),
        [identity]);
      if (identity.includes("@")) {
        assert.ok(snapshot.uploads.every(row => row.bus_key === identity
          && row.wire_terminal_id === "000000000000" && row.identity_basis === "source_ip_and_terminal"));
      }
    }
    await browser.evaluate("canElement('selection-none').click()");
    await settled();
    assert.equal(await browser.evaluate("canConsole.snapshot.counts.received"), 0);
    assert.equal(await browser.evaluate("document.querySelectorAll('.can-plot-series').length"), 0);
    assert.equal(await browser.evaluate("document.querySelectorAll('#fleet-list input').length"), 3);
    assert.equal(browser.errors.length, 0, JSON.stringify(browser.errors));
    assert.ok(browser.network.every(url => url.startsWith(base) || url.startsWith("data:")));
    console.log(JSON.stringify({source_identity_browser:true, synthetic_only:true, browser_errors:0}));
  } finally {
    await browser.close();
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
