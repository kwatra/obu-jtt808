"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const http = require("node:http");
const {ChromiumSession, delay} = require("./dashboard_cdp_support");
const {start, minute, now, snapshot} = require("./dashboard_active_fit_fixture");
const assets = path.resolve(process.argv[2]);
const browser = new ChromiumSession(process.argv[3]);
const files = new Map([["/", "index.html"], ...["dashboard.js", "dashboard.css", "leaflet.js", "leaflet.css"]
  .map(name => ["/assets/" + name, name])]);
const server = http.createServer((request, response) => {
  const url = new URL(request.url, "http://localhost");
  response.setHeader("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'");
  if (url.pathname === "/api/dashboard") {
    response.setHeader("Content-Type", "application/json");
    response.end(JSON.stringify(snapshot(url)));
  } else if (files.has(url.pathname)) {
    const name = files.get(url.pathname);
    response.setHeader("Content-Type", name.endsWith(".js") ? "text/javascript" : name.endsWith(".css") ? "text/css" : "text/html");
    response.end(fs.readFileSync(path.join(assets, name)));
  } else { response.writeHead(404); response.end(); }
});
const evaluate = code => browser.evaluate(code);
const camera = () => evaluate(`(() => { const map=operatorConsole.scene.map,c=map.getCenter(),b=map.getBounds();
  return [map.getZoom(),c.lat,c.lng,b.getSouth(),b.getWest(),b.getNorth(),b.getEast()]; })()`);
async function fitEquals(points) {
  const expected = await evaluate(`(() => {
    const size=operatorConsole.scene.map.getSize(),node=document.createElement("div");
    node.style.cssText="position:fixed;left:-10000px;top:0;width:"+size.x+"px;height:"+size.y+"px";
    document.body.append(node);
    const map=L.map(node,{zoomControl:false,attributionControl:false,zoomAnimation:false});
    map.fitBounds(L.latLngBounds(${JSON.stringify(points)}).pad(.05),{maxZoom:16,animate:false,reset:true});
    map.invalidateSize({pan:false});
    const c=map.getCenter(),b=map.getBounds(),result=[map.getZoom(),c.lat,c.lng,b.getSouth(),b.getWest(),b.getNorth(),b.getEast()];
    map.remove();node.remove();return result;
  })()`);
  const actual = await camera();
  assert.equal(actual[0], expected[0]);
  actual.slice(1).forEach((value, index) => assert.ok(Math.abs(value - expected[index + 1]) <= 1e-8,
    JSON.stringify({actual, expected, points})));
}
async function scrub(time) {
  await evaluate(`el("replay-cursor").value="${start + time * minute}";
    el("replay-cursor").dispatchEvent(new Event("input",{bubbles:true}));`);
}

async function main() {
  const viewports = [];
  try {
    await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
    const url = `http://127.0.0.1:${server.address().port}/`;
    await browser.launch(url, {preload: `Date.now=()=>${now};
      document.addEventListener("DOMContentLoaded",()=>{operatorConsole.query.window="24";el("history-window").value="24";});
      window.addEventListener("securitypolicyviolation",event=>{throw new Error(event.violatedDirective)});`});
    await browser.until("typeof operatorConsole!=='undefined' && operatorConsole.history && !operatorConsole.busy");
    assert.equal(await evaluate("el('fit-active-only').checked"), true, "native HTML default, not a fixture override");
    assert.equal(await evaluate("el('fit-active-control').hidden"), true);
    await evaluate("el('auto-sync').checked=false");
    for (const mobile of [false, true]) {
      await browser.send("Emulation.setDeviceMetricsOverride", {width: mobile ? 390 : 1440,
        height: mobile ? 844 : 1050, deviceScaleFactor: 1, mobile});
      await browser.send("Emulation.setTouchEmulationEnabled", {enabled: mobile});
      await evaluate("operatorConsole.chooseMode('live')");
      await delay(100);
      const live = await camera();
      await scrub(0);
      await delay(100);
      await fitEquals([[12, 77]]);
      assert.equal(await evaluate("el('fit-active-control').hidden"), false);
      const geometry = await evaluate(`(() => {
        el('fit-active-only').scrollIntoView({block:'center'});
        const input=el('fit-active-only').getBoundingClientRect(),button=el('fit-view').getBoundingClientRect();
        return {x:input.x+input.width/2,y:input.y+input.height/2,
          adjacent:input.left>=button.right && Math.abs(input.y-button.y)<30,
          overflow:document.documentElement.scrollWidth>innerWidth};
      })()`);
      assert.equal(geometry.adjacent, true, "checkbox remains beside Fit on both viewports");
      assert.equal(geometry.overflow, false);
      if (mobile) {
        await browser.send("Input.dispatchTouchEvent", {type: "touchStart", touchPoints: [{x: geometry.x, y: geometry.y, id: 0}]});
        await browser.send("Input.dispatchTouchEvent", {type: "touchEnd", touchPoints: []});
      } else {
        await evaluate("el('fit-active-only').focus()");
        await browser.send("Input.dispatchKeyEvent", {type: "keyDown", key: " ", code: "Space", windowsVirtualKeyCode: 32});
        await browser.send("Input.dispatchKeyEvent", {type: "keyUp", key: " ", code: "Space", windowsVirtualKeyCode: 32});
      }
      assert.equal(await evaluate("el('fit-active-only').checked"), false);
      assert.deepEqual(await camera(), live, "unchecked restores whole-period geometry");
      await scrub(12);
      assert.deepEqual(await camera(), live, "unchecked clock changes do not follow active buses");
      await evaluate("el('fit-active-only').click()");
      await fitEquals([[12.04, 77.04], [24, 88]]);
      await scrub(16);
      await fitEquals([[24.1, 88.1]]);
      await scrub(26);
      await fitEquals([[24.12, 88.12]]);
      const before = await camera();
      await scrub(26 + 1 / minute);
      assert.deepEqual(await camera(), before, "expired activity does not fit stale buses");
      assert.match(await evaluate("el('active-fit-note').textContent"), /No active buses/);
      await scrub(12);
      const current = await camera();
      await evaluate("operatorConsole.request()");
      assert.deepEqual(await camera(), current, "contact polling cannot reset paused active fitting");
      await evaluate("operatorConsole.chooseMode('live')");
      assert.deepEqual(await camera(), live);
      viewports.push(mobile ? "mobile" : "desktop");
    }
    assert.equal(browser.errors.length, 0, JSON.stringify(browser.errors));
    assert.ok(browser.network.every(request => request.startsWith(url) || request.startsWith("data:")));
    console.log(JSON.stringify({viewports, browser_errors: browser.errors.length, synthetic_only: true}));
  } finally {
    await browser.close();
    server.closeAllConnections();
    await new Promise(resolve => server.close(resolve));
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
