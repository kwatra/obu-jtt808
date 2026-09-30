"use strict";
const assert = require("node:assert/strict");
const {ChromiumSession, delay} = require("./dashboard_cdp_support");
const browser = new ChromiumSession(process.argv[2], ".can-signals-browser-");
const base = process.argv[3];
const evaluate = expression => browser.evaluate(expression);
const preload = `
  window.canMock="";
  window.canNow=Date.now();
  Date.now=()=>window.canNow;
  const originalFetch=window.fetch.bind(window);
  window.fetch=async(url, options)=>{
    if(!String(url).startsWith("/api/can?")) return originalFetch(url,options);
    if(window.canMock==="503") return new Response("{}",{status:503});
    const response=await originalFetch(url,options);
    if(!window.canMock) return response;
    const value=await response.json();
    if(window.canMock==="missing-source") delete value.uploads[0].readings[0].source_address;
    if(window.canMock==="sentinel-number") value.uploads[0].readings[0].value=8191.875;
    return new Response(JSON.stringify(value),{status:200});
  };
`;
const first = '[data-terminal="000000000001"]';
const second = '[data-terminal="000000000002"]';
const card = (bus, spn, id) => `${bus} .can-signal-card[data-spn="${spn}"][data-can-id="${id}"]`;
const text = selector => evaluate(`document.querySelector(${JSON.stringify(selector)})?.textContent`);
async function settled(failed = false) {
  await browser.until("typeof canConsole!=='undefined' && !canConsole.busy && !canConsole.pending && (canConsole.snapshot||canConsole.failed)");
  assert.equal(await evaluate("canConsole.failed"), failed, await evaluate("canElement('can-error').textContent"));
}
async function main() {
  try {
    await browser.launch(base + "/can?decoder=j1939", {preload});
    await settled();
    await evaluate("canElement('can-window').value='24';canElement('can-window').dispatchEvent(new Event('change'))");
    await settled();
    await evaluate("canElement('can-auto').checked=false; window.canNow=Date.parse(canConsole.snapshot.generated_at); canConsole.signals()");
    assert.equal(await evaluate("canElement('can-raw-details').open"), false);
    assert.equal(await evaluate("canElement('can-preview').hidden"), false);
    assert.ok(await evaluate("canElement('can-signals').getBoundingClientRect().height>0"));
    assert.match(await text(card(second, 190, "18F00446")), /0rpm/);
    assert.match(await text(card(first, 110, "18FEEE45")), /60°C/);
    assert.match(await text(card(first, 183, "18FEF245")), /5L\/h/);
    assert.match(await text(card(first, 184, "18FEF245")), /5km\/L/);
    assert.match(await text(card(first, 84, "18FEF145")), /50km\/h/);
    const unavailable = card(first, 190, "18F00445");
    assert.match(await text(unavailable), /Not available/);
    assert.doesNotMatch(await text(unavailable), /2,000/);
    assert.match(await text(unavailable), /REJECTED ON RECEIPT/);
    assert.match(await text(`${first} [data-category="soc"]`), /Not decoded.*vehicle-specific CAN dictionary/);
    assert.equal(await evaluate("document.querySelector('#can-signals script')"), null);
    assert.match(await text(card(first, 110, "18FEEE45")), /CAN1.*source 0x45/);
    assert.match(await text(card(second, 110, "18FEEE46")), /50°C/);

    const goodSnapshot = await evaluate("JSON.stringify(canConsole.snapshot)");
    for (const mode of ["503", "missing-source", "sentinel-number"]) {
      await evaluate(`window.canMock=${JSON.stringify(mode)}; canConsole.request()`);
      await settled(true);
      assert.equal(await evaluate("JSON.stringify(canConsole.snapshot)"), goodSnapshot);
      assert.match(await text(card(first, 110, "18FEEE45")), /STALE \/ update failed/);
    }
    await evaluate("window.canMock=''; canConsole.request()");
    await settled();
    await evaluate("window.canNow+=301000; canConsole.signals()");
    assert.match(await text(card(first, 110, "18FEEE45")), /STALE \/ older than 5 minutes/);
    await evaluate("window.canNow=Date.parse(canConsole.snapshot.generated_at); canElement('can-raw-details').open=true; canElement('can-uploads').querySelectorAll('button')[2].click()");
    assert.equal(await evaluate("canElement('can-reading-scope').value"), "selected");
    assert.match(await text(card(first, 190, "18F00445")), /2,000rpm/);
    assert.equal(await evaluate(`document.querySelector(${JSON.stringify(second)})`), null);
    await evaluate("canElement('can-older').click()");
    await settled();
    assert.match(await evaluate("canElement('can-signals-scope').textContent"), /Older page \/ not live/);
    assert.equal(await evaluate(`document.querySelector(${JSON.stringify(card(first, 110, "18FEEE45"))})`), null,
      "Values outside the page are not retained");
    for (const [width, height] of [[1440, 1050], [390, 844]]) {
      await browser.send("Emulation.setDeviceMetricsOverride", {width, height, deviceScaleFactor: 1, mobile: width < 500});
      await delay(80);
      assert.equal(await evaluate("document.documentElement.scrollWidth>innerWidth"), false);
    }
    assert.equal(browser.errors.length, 0, JSON.stringify(browser.errors));
    assert.ok(browser.network.every(url => url.startsWith(base) || url.startsWith("data:")));
    console.log(JSON.stringify({browser_errors: browser.errors.length, numeric_values_visible: true,
      sentinel_does_not_reuse_older_value: true}));
  } finally { await browser.close(); }
}
main().catch(error => {console.error(error); process.exitCode=1;});
