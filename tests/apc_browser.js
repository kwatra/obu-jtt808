"use strict";
const assert = require("node:assert/strict");
const {ChromiumSession, delay} = require("./dashboard_cdp_support");
const browser = new ChromiumSession(process.argv[2], ".apc-browser-");
const base = process.argv[3];
const preload = `
  window.failAPC=false;
  const original=window.fetch.bind(window);
  window.fetch=(url,options)=>window.failAPC ? Promise.resolve(new Response("{}",{status:503})) : original(url,options);
  window.exportedBlob=null;
  URL.createObjectURL=blob=>{window.exportedBlob=blob;return "blob:test";};
  URL.revokeObjectURL=()=>{};
  HTMLAnchorElement.prototype.click=function(){window.exportName=this.download;};
`;
async function settled() {
  await browser.until("typeof pending!=='undefined' && !pending && snapshot!==null");
}
async function main() {
  try {
    await browser.launch(base + "/apc", {preload, timezone: "America/Los_Angeles"});
    await settled();
    assert.equal(await browser.evaluate("field('apc-rows').children.length"), 100);
    assert.match(await browser.evaluate("field('apc-rows').firstChild.textContent"), /101/);
    assert.match(await browser.evaluate("field('apc-rows').textContent"), /18:04:35/);
    assert.equal(await browser.evaluate("window.injected===true"), false);
    assert.equal(await browser.evaluate("field('apc-rows').querySelector('script')"), null);
    await browser.evaluate("field('apc-csv').click()");
    const csv = await browser.evaluate("window.exportedBlob.text()");
    assert.match(csv, /cumulative_operator_declared/);
    assert.match(csv, /"'=1\+1"/);
    assert.equal(csv.split("\r\n").length, 101, "Export only the displayed page");
    assert.equal(await browser.evaluate("window.exportName"), "apc-cumulative-snapshots-page.csv");
    await browser.evaluate("field('apc-older').click()");
    await settled();
    assert.equal(await browser.evaluate("field('apc-rows').children.length"), 2);
    assert.equal(await browser.evaluate("field('apc-older').disabled"), true);
    await browser.evaluate("field('apc-imei').value='000000000000002';field('apc-filters').requestSubmit()");
    await settled();
    assert.equal(await browser.evaluate("field('apc-rows').children.length"), 0);
    await browser.evaluate("field('apc-imei').value='';field('apc-from').value='2023-01-26T18:04:35';field('apc-to').value='2023-01-26T18:04:35';field('apc-filters').requestSubmit()");
    await settled();
    assert.equal(await browser.evaluate("field('apc-rows').children.length"), 100);
    const before = await browser.evaluate("field('apc-rows').textContent");
    await browser.evaluate("window.failAPC=true;field('apc-filters').requestSubmit()");
    await browser.until("!pending && !field('apc-error').hidden");
    assert.equal(await browser.evaluate("field('apc-rows').textContent"), before);
    assert.match(await browser.evaluate("field('apc-error').textContent"), /503.*stale/);
    assert.equal(await browser.evaluate("field('apc-csv').disabled"), true);
    await browser.evaluate("window.failAPC=false;field('apc-filters').requestSubmit()");
    await settled();
    for (const [width, height] of [[1440, 1050], [390, 844]]) {
      await browser.send("Emulation.setDeviceMetricsOverride", {width, height, deviceScaleFactor: 1, mobile: width < 500});
      await delay(80);
      assert.equal(await browser.evaluate("document.documentElement.scrollWidth>innerWidth"), false);
    }
    assert.equal(browser.errors.length, 0, JSON.stringify(browser.errors));
    assert.ok(browser.network.every(url => url.startsWith(base) || url.startsWith("data:")));
    console.log(JSON.stringify({apc_browser: true, browser_errors: 0}));
  } finally { await browser.close(); }
}
main().catch(error => {console.error(error); process.exitCode=1;});
