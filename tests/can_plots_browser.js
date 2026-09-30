"use strict";
const assert = require("node:assert/strict");
const {ChromiumSession, delay} = require("./dashboard_cdp_support");
const browser = new ChromiumSession(process.argv[2], ".can-plots-browser-");
const base = process.argv[3];
const preload = `
  window.plotMock = "";
  const originalFetch = window.fetch.bind(window);
  window.fetch = async (url, options) => {
    if (!String(url).startsWith("/api/can?") || !window.plotMock) return originalFetch(url, options);
    if (window.plotMock === "503") return new Response("{}", {status:503});
    const response = await originalFetch(url, options), data = await response.json();
    if (window.plotMock === "invalid") data.history.series[0].points[0][3] = "not-a-number";
    return new Response(JSON.stringify(data), {status:200});
  };
`;
const selector = '.can-plot-series[data-plot-terminal="000000000001"][data-spn="190"][data-source="69"][data-channel="0"]';
async function settled(failed = false) {
  await browser.until("typeof canConsole!=='undefined' && !canConsole.busy && !canConsole.pending && canConsole.snapshot");
  assert.equal(await browser.evaluate("canConsole.failed"), failed, await browser.evaluate("canElement('can-error').textContent"));
}
async function main() {
  try {
    await browser.launch(base + "/can?decoder=j1939", {preload});
    await settled();
    await browser.evaluate("canElement('can-window').value='24';canElement('can-window').dispatchEvent(new Event('change'))");
    await settled();
    await browser.evaluate("canElement('can-auto').checked=false");
    assert.ok(await browser.evaluate("canConsole.historyScanned>500"));
    assert.equal(await browser.evaluate("canConsole.snapshot.uploads.every(u=>u.readings.length===0)"), true);
    const series = "document.querySelector(" + JSON.stringify(selector) + ")";
    const chart = series + ".closest('.can-plot')";
    assert.equal(await browser.evaluate(series + ".dataset.points"), "6");
    assert.equal(await browser.evaluate(series + ".dataset.numeric"), "5");
    assert.equal(await browser.evaluate(series + ".querySelectorAll('polyline').length"), 2, "Null and long time gaps must break paths");
    assert.equal(await browser.evaluate(series + ".querySelectorAll('polyline.rejected').length"), 2);
    assert.equal(await browser.evaluate(series + ".querySelectorAll('.sample-dot').length"), 1);
    assert.match(await browser.evaluate(chart + ".textContent"), /rpm.*Server receipt time \/ IST/);
    assert.equal(await browser.evaluate("Array.from(document.querySelectorAll('.can-chart')).some(n=>/NaN|Infinity/.test(n.outerHTML))"), false);
    assert.match(await browser.evaluate(chart + ".textContent"), /CAN2.*No numeric readings/);
    await browser.evaluate(`{
      const source=${chart}.querySelector('select');
      source.value=Array.from(source.options).find(option=>option.textContent.includes('000000000001 / CAN1 / source 0x45')).value;
      source.dispatchEvent(new Event('change'));
    }`);
    await browser.evaluate(`{
      const slider=${chart}.querySelector('input'); slider.value='0'; slider.dispatchEvent(new Event('input'));
    }`);
    assert.match(await browser.evaluate(chart + ".querySelector('.can-plot-detail').textContent"), /0 rpm.*rejected on receipt.*arrival #.*record 1/);
    await browser.evaluate(`{
      const slider=${chart}.querySelector('input'); slider.value='2'; slider.dispatchEvent(new Event('input'));
    }`);
    assert.match(await browser.evaluate(chart + ".querySelector('.can-plot-detail').textContent"), /not_available/);
    assert.equal(await browser.evaluate(chart + ".querySelector('.cursor-point').getAttribute('visibility')"), "hidden");
    await browser.evaluate("canElement('can-plot-signal').value='183'; canElement('can-plot-signal').dispatchEvent(new Event('change'))");
    assert.equal(await browser.evaluate("Array.from(document.querySelectorAll('.can-plot')).every(c=>c.dataset.spn==='183')"), true);
    await browser.evaluate("canElement('can-plot-signal').value=''; canElement('can-plot-signal').dispatchEvent(new Event('change'))");
    const count = await browser.evaluate("canConsole.plotPoints");
    for (const mode of ["503", "invalid"]) {
      await browser.evaluate(`window.plotMock=${JSON.stringify(mode)}; canConsole.request()`);
      await settled(true);
      assert.equal(await browser.evaluate("canConsole.plotPoints"), count);
      assert.match(await browser.evaluate("canElement('can-plot-status').textContent"), /STALE.*Previous plot retained/);
    }
    await browser.evaluate("window.plotMock=''; canConsole.request()");
    await settled();
    assert.equal(await browser.evaluate("canConsole.plotPoints"), count, "Refreshing a cursor must not duplicate samples");
    await browser.evaluate("canConsole.plotPoints=50000; canConsole.plotSeries.clear(); canConsole.request()");
    await settled();
    assert.equal(await browser.evaluate("canConsole.plotTruncated"), true);
    assert.match(await browser.evaluate("canElement('can-plot-status').textContent"), /Plot limit: 50,000.*Narrow/);
    await browser.evaluate("canConsole.latest()");
    await settled();
    for (const [width, height] of [[1440, 1050], [390, 844]]) {
      await browser.send("Emulation.setDeviceMetricsOverride", {width, height, deviceScaleFactor: 1, mobile: width < 500});
      await delay(80);
      assert.equal(await browser.evaluate("document.documentElement.scrollWidth>innerWidth"), false);
      assert.ok(await browser.evaluate(chart + ".querySelector('svg').getBoundingClientRect().height>100"));
    }
    await browser.evaluate("canConsole.applySelection(['000000000099'])");
    await settled();
    assert.match(await browser.evaluate("canElement('can-plots').textContent"), /No decoded signal samples/);
    assert.equal(browser.errors.length, 0, JSON.stringify(browser.errors));
    assert.ok(browser.network.every(url => url.startsWith(base) || url.startsWith("data:")));
    console.log(JSON.stringify({plots_visible: true, historical_scan: true, gaps_preserved: true, mobile: true}));
  } finally { await browser.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
