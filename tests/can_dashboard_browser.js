"use strict";

const assert = require("node:assert/strict");
const {ChromiumSession, delay} = require("./dashboard_cdp_support");
const browser = new ChromiumSession(process.argv[2], ".can-browser-");
const base = process.argv[3];
const evaluate = expression => browser.evaluate(expression);
const preload = `
  window.addEventListener("securitypolicyviolation", event => { throw new Error(event.violatedDirective); });
  window.canActive=0; window.canMaximum=0; window.canRequests=[]; window.canMock="";
  const originalFetch=window.fetch.bind(window), originalTimeout=window.setTimeout.bind(window);
  window.setTimeout=(fn,ms,...args)=>originalTimeout(fn,window.canMock==="timeout"&&ms===15000?80:ms,...args);
  window.fetch=async (url,options)=>{
    if (!String(url).startsWith("/api/can?")) return originalFetch(url,options);
    window.canActive++; window.canMaximum=Math.max(window.canMaximum,window.canActive);
    window.canRequests.push(String(url));
    const mode=window.canMock;
    try {
      if(mode==="timeout") return await new Promise((resolve,reject)=>options.signal.addEventListener("abort",
        ()=>reject(new DOMException("Aborted","AbortError")),{once:true}));
      if(mode==="503") return new Response('{"error":"CAN data unavailable"}',{status:503});
      if(mode==="invalid") return new Response('{"uploads":[]}',{status:200});
      const response=await originalFetch(url,options);
      await new Promise(resolve=>originalTimeout(resolve,120));
      if(mode==="zero" || mode==="unsupported") {
        const value=await response.json();
        if(mode==="zero"){value.uploads[0].decoded.items=[];value.uploads[0].decoded.item_count=0;}
        else {value.uploads[0].decoded=null;value.uploads[0].decode_error="application_encryption_unsupported";}
        return new Response(JSON.stringify(value),{status:200});
      }
      return response;
    } finally {window.canActive--;}
  };
`;

async function settled(failed = false) {
  await browser.until("typeof canConsole !== 'undefined' && !canConsole.busy && !canConsole.pending && (canConsole.snapshot || canConsole.failed)");
  assert.equal(await evaluate("canConsole.failed"), failed, await evaluate("canElement('can-error').textContent"));
}
async function change(id, value) {
  if (id === "can-terminal") {
    await evaluate(`canConsole.applySelection(${JSON.stringify(value ? [value] : [])}, ${!value})`);
    await settled();
    return;
  }
  await evaluate(`canElement(${JSON.stringify(id)}).value=${JSON.stringify(value)};
    canElement(${JSON.stringify(id)}).dispatchEvent(new Event("change",{bubbles:true}));`);
  await settled();
}
async function click(id) {
  await evaluate(`canElement(${JSON.stringify(id)}).click()`);
  await settled();
}
async function main() {
  try {
    await browser.launch(base + "/can?decoder=j1939", {timezone: "America/Los_Angeles", preload});
    await settled();
    await change("can-window", "24");
    assert.equal(await evaluate("canElement('can-preview').hidden"), false);
    assert.equal(await evaluate("canElement('can-total').textContent"), "26");
    assert.equal(await evaluate("canElement('can-accepted').textContent"), "19");
    assert.equal(await evaluate("canElement('can-records').rows.length"), 2);
    assert.match(await evaluate("canElement('can-selected').textContent"), /17:30:00 IST/);
    assert.match(await evaluate("canElement('can-records').textContent"), /Flag conflict/);
    assert.match(await evaluate("canElement('can-records').textContent"), /CAN1 \(channel bit 0\)/);
    assert.match(await evaluate("canElement('can-records').textContent"), /EEC1.*Electronic Engine Controller 1/);
    assert.match(await evaluate("canElement('can-records').textContent"), /Numeric signal decoding not enabled/);
    assert.match(await evaluate("canElement('can-clock').textContent"), /12 34 56 07 89.*format unverified/);
    assert.equal(await evaluate("document.querySelector('.page-links a[href=\"/\"]').textContent"), "Locations");
    const initialIds = await evaluate("canConsole.snapshot.uploads.map(item=>item.raw_frame_id)");
    await click("can-older");
    assert.equal(await evaluate("canElement('can-auto').checked"), false);
    const olderIds = await evaluate("canConsole.snapshot.uploads.map(item=>item.raw_frame_id)");
    assert.equal(olderIds.length, 6);
    assert.ok(olderIds.every(id => !initialIds.includes(id)));
    assert.equal(await evaluate("canElement('can-older').disabled"), true);
    assert.ok(await evaluate("window.canRequests.at(-1).includes('before_id=') && window.canRequests.at(-1).includes('from=') && window.canRequests.at(-1).includes('to=')"));
    await click("can-latest");
    await change("can-terminal", "000000000001");
    assert.equal(await evaluate("canElement('can-total').textContent"), "13");
    assert.equal(await evaluate("canConsole.snapshot.uploads.every(item=>item.terminal_id==='000000000001')"), true);
    await change("can-terminal", "000000000002");
    await change("can-outcome", "rejected");
    assert.equal(await evaluate("canElement('can-total').textContent"), "7");
    assert.match(await evaluate("canElement('can-outcome-note').textContent"), /Originally rejected.*Structurally decoded.*unchanged/);
    await evaluate("canElement('can-id-filter').value='18F004';canElement('can-id-filter').dispatchEvent(new Event('input'))");
    assert.equal(await evaluate("canElement('can-records').rows.length"), 1);
    await evaluate("canElement('can-id-filter').value='DEADBEEF';canElement('can-id-filter').dispatchEvent(new Event('input'))");
    assert.match(await evaluate("canElement('can-record-empty').textContent"), /No CAN IDs/);
    await evaluate("canElement('can-id-filter').value='<script>';canElement('can-id-filter').dispatchEvent(new Event('input'))");
    assert.equal(await evaluate("canElement('can-filter-error').hidden"), false);
    assert.equal(await evaluate("canElement('can-records').querySelector('script')"), null);
    await evaluate("canElement('can-id-filter').value='';canElement('can-id-filter').dispatchEvent(new Event('input'))");
    await change("can-terminal", "000000000099");
    assert.match(await evaluate("canElement('can-uploads').textContent"), /No CAN uploads/);
    assert.equal(await evaluate("canElement('can-records').rows.length"), 0);
    await change("can-terminal", "");
    await change("can-outcome", "all");
    await change("can-window", "all");
    assert.equal(await evaluate("canConsole.snapshot.filters.scope"), "all");
    assert.equal(await evaluate("canConsole.snapshot.filters.from"), null);

    // Filter changes during an in-flight read queue one fresh request, never stale rendering.
    await evaluate(`canConsole.request();
      canConsole.applySelection(['000000000001']);
      canConsole.applySelection(['000000000002']);`);
    await settled();
    assert.equal(await evaluate("canConsole.snapshot.uploads.every(item=>item.terminal_id==='000000000002')"), true);
    const goodSnapshot = await evaluate("JSON.stringify(canConsole.snapshot)");
    for (const mode of ["503", "invalid", "timeout"]) {
      await evaluate(`window.canMock=${JSON.stringify(mode)};canConsole.request()`);
      await settled(true);
      assert.equal(await evaluate("JSON.stringify(canConsole.snapshot)"), goodSnapshot);
      assert.equal(await evaluate("canElement('can-error').hidden"), false);
      assert.match(await evaluate("canElement('can-error').textContent"), /previous snapshot is stale/);
    }
    await evaluate("window.canMock='';canConsole.request()");
    await settled();
    assert.equal(await evaluate("canElement('can-error').hidden"), true);
    await evaluate("window.canMock='zero';canConsole.latest()");
    await settled();
    assert.match(await evaluate("canElement('can-record-empty').textContent"), /zero CAN records/);
    await evaluate("window.canMock='unsupported';canConsole.latest()");
    await settled();
    assert.match(await evaluate("canElement('can-record-empty').textContent"), /application_encryption_unsupported/);
    await evaluate("window.canMock='';canElement('can-auto').checked=true;canConsole.latest()");
    await settled();
    await evaluate("canElement('can-uploads').querySelectorAll('button')[1].click()");
    const inspected = await evaluate("canConsole.selected");
    assert.equal(await evaluate("canElement('can-auto').checked"), false);
    await evaluate("canConsole.request()");
    await settled();
    assert.equal(await evaluate("canConsole.selected"), inspected, "manual inspection is stable");
    await evaluate("canElement('can-auto').checked=true;canElement('can-auto').dispatchEvent(new Event('change'))");
    await settled();
    assert.equal(await evaluate("canConsole.selected===canConsole.snapshot.uploads[0].raw_frame_id"), true);
    const viewports = [];
    for (const [name, width, height] of [["desktop", 1440, 1050], ["mobile", 390, 844]]) {
      await browser.send("Emulation.setDeviceMetricsOverride", {width, height, deviceScaleFactor: 1, mobile: name === "mobile"});
      await delay(80);
      assert.equal(await evaluate("document.documentElement.scrollWidth>innerWidth"), false, name + " page overflow");
      assert.equal(await evaluate("getComputedStyle(document.querySelector('.can-table-scroll')).overflowX"), "auto");
      await evaluate("canElement('fleet-list').querySelector('input').focus()");
      assert.equal(await evaluate("document.activeElement.className"), "bus-select");
      assert.ok(await evaluate("document.querySelector('.page-links a[href=\"/\"]').getBoundingClientRect().width>0"));
      viewports.push(name);
    }
    assert.equal(browser.errors.length, 0, JSON.stringify(browser.errors));
    assert.ok(browser.network.every(url => url.startsWith(base) || url.startsWith("data:")), "CAN page makes no external requests");
    console.log(JSON.stringify({
      maximum_concurrent_can_requests: await evaluate("window.canMaximum"),
      browser_errors: browser.errors.length, viewports,
    }));
  } finally { await browser.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
