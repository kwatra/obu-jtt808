"use strict";
const assert = require("node:assert/strict");
const {ChromiumSession, delay} = require("./dashboard_cdp_support");
const browser = new ChromiumSession(process.argv[2], ".vidya-browser-");
const base = process.argv[3];
const evaluate = expression => browser.evaluate(expression);
async function settled() {
  await browser.until("typeof canConsole!=='undefined' && !canConsole.busy && !canConsole.pending && (canConsole.snapshot||canConsole.failed)");
  assert.equal(await evaluate("canConsole.failed"), false, await evaluate("canElement('can-error').textContent"));
}
async function main() {
  try {
    await browser.launch(base + "/can");
    await settled();
    assert.equal(await evaluate("canElement('can-decoder').value"), "vidya-v1");
    await evaluate("canElement('can-auto').checked=false;canElement('can-history-all').click()");
    await settled();
    assert.match(await evaluate("canElement('can-signals').textContent"), /80%|100%/);
    assert.match(await evaluate("canElement('can-signals').textContent"), /12,345\.6km/);
    assert.doesNotMatch(await evaluate("canElement('can-signals').textContent"), /fuel|SPN null|SPN 190/);
    assert.equal(await evaluate("document.querySelectorAll('.can-plot[data-signal=\"vidya-v1:MCU_STS1.MotorSpeed\"] .can-plot-series').length"), 2);
    const soc = '[data-terminal="000000000001"] [data-signal="vidya-v1:B2V_ST2.B2V_ST2_SOC"]';
    assert.match(await evaluate(`document.querySelector(${JSON.stringify(soc)}).textContent`), /Outside supported numeric range.*REJECTED/);
    await evaluate("canElement('can-plot-signal').value='vidya-v1:IP_MileageInfo.ODO';canElement('can-plot-signal').dispatchEvent(new Event('change'))");
    assert.equal(await evaluate("document.querySelectorAll('.can-plot').length"), 1);
    await evaluate("canElement('can-raw-details').open=true;canElement('can-uploads').querySelector('button').click()");
    assert.match(await evaluate("canElement('can-records').textContent"), /Vidya DBC.*IP_MileageInfo/);
    assert.doesNotMatch(await evaluate("canElement('can-records').textContent"), /fuel/);
    for (const [width, height] of [[1440, 1050], [390, 844]]) {
      await browser.send("Emulation.setDeviceMetricsOverride", {width, height, deviceScaleFactor: 1, mobile: width < 500});
      await delay(80);
      assert.equal(await evaluate("document.documentElement.scrollWidth>innerWidth"), false);
    }
    await evaluate("canElement('can-decoder').value='j1939';canElement('can-decoder').dispatchEvent(new Event('change'))");
    await settled();
    assert.ok(await evaluate("document.querySelectorAll('.can-plot[data-spn=\"190\"]').length>0"));
    assert.equal(await evaluate("document.querySelectorAll('.can-plot[data-signal^=\"vidya-v1:\"]').length"), 0);
    await evaluate("canElement('can-decoder').value='vidya-v1';canElement('can-decoder').dispatchEvent(new Event('change'))");
    await settled();
    assert.equal(await evaluate("document.querySelectorAll('.can-plot[data-spn=\"190\"]').length"), 0);
    assert.equal(browser.errors.length, 0, JSON.stringify(browser.errors));
    assert.ok(browser.network.every(url => url.startsWith(base) || url.startsWith("data:")));
    console.log(JSON.stringify({browser_errors: 0, vidya_default: true, legacy_preserved: true}));
  } finally { await browser.close(); }
}
main().catch(error => {console.error(error); process.exitCode=1;});
