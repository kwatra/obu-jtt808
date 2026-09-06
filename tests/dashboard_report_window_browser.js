"use strict";

// Native range hit testing cannot be verified by the deterministic DOM harness.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const http = require("node:http");
const {ChromiumSession, delay} = require("./dashboard_cdp_support");
const {preset24} = require("./dashboard_activity_fixture");
const {now, day, contacts, snapshot} = require("./dashboard_report_window_fixture");
const assets = path.resolve(process.argv[2]);
const browser = new ChromiumSession(process.argv[3], ".report-window-browser-");
const screenshotDir = process.argv[4] ? path.resolve(process.argv[4]) : null;
const CSP = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'";
let version = 0, active = 0, maximumActive = 0, holdNext = false;
let release;
const requests = [];
const server = http.createServer((request, response) => {
  const url = new URL(request.url, "http://127.0.0.1");
  if (url.pathname === "/api/dashboard") {
    requests.push(url);
    active += 1; maximumActive = Math.max(maximumActive, active);
    response.once("finish", () => { active -= 1; });
    const finish = () => {
      response.writeHead(200, {"Content-Type": "application/json", "Cache-Control": "no-store"});
      response.end(JSON.stringify(snapshot(url, version)));
    };
    if (holdNext) { holdNext = false; release = finish; } else finish();
    return;
  }
  const name = url.pathname === "/" ? "index.html" : url.pathname.replace(/^\/assets\//, "");
  if (!["index.html", "dashboard.js", "dashboard.css", "leaflet.js", "leaflet.css"].includes(name)) {
    response.writeHead(404); response.end(); return;
  }
  response.writeHead(200, {"Content-Type": name.endsWith(".js") ? "text/javascript"
    : name.endsWith(".css") ? "text/css" : "text/html", "Content-Security-Policy": CSP});
  response.end(fs.readFileSync(path.join(assets, name)));
});
const evaluate = expression => browser.evaluate(expression);
async function change(id, value, type = "input") {
  await evaluate(`(() => {const node=document.getElementById(${JSON.stringify(id)});
    node.value=${JSON.stringify(String(value))};node.dispatchEvent(new Event(${JSON.stringify(type)}, {bubbles:true}));})()`);
}
async function settled() {
  await browser.until("typeof operatorConsole !== 'undefined' && operatorConsole.data && !operatorConsole.busy");
}
async function key(key, code, virtualKey) {
  await browser.send("Input.dispatchKeyEvent", {type: "keyDown", key, code,
    windowsVirtualKeyCode: virtualKey, nativeVirtualKeyCode: virtualKey});
  await browser.send("Input.dispatchKeyEvent", {type: "keyUp", key, code,
    windowsVirtualKeyCode: virtualKey, nativeVirtualKeyCode: virtualKey});
}
async function pointer(type, x, y, mobile) {
  if (mobile) {
    await browser.send("Input.dispatchTouchEvent", {type: {down: "touchStart", move: "touchMove", up: "touchEnd"}[type],
      touchPoints: type === "up" ? [] : [{x, y, id: 0, radiusX: 2, radiusY: 2}]});
  } else {
    await browser.send("Input.dispatchMouseEvent", {type: {down: "mousePressed", move: "mouseMoved", up: "mouseReleased"}[type],
      x, y, button: "left", buttons: type === "up" ? 0 : 1, clickCount: type === "move" ? 0 : 1});
  }
}
async function thumb(id) {
  return evaluate(`(() => {
    const input=el(${JSON.stringify(id)}), box=input.getBoundingClientRect();
    return {x:box.left+20+(Number(input.value)-Number(input.min))/(Number(input.max)-Number(input.min))*(box.width-40),
      y:box.top+box.height/2, value:Number(input.value)};
  })()`);
}
let checks = 0;
async function exercise(name) {
  const mobile = name === "mobile";
  version = 0;
  await evaluate("operatorConsole.request()");
  await browser.send("Emulation.setDeviceMetricsOverride",
    {width: mobile ? 390 : 1440, height: mobile ? 844 : 1100, deviceScaleFactor: 1, mobile});
  await browser.send("Emulation.setTouchEmulationEnabled", {enabled: mobile});
  await change("history-window", "custom", "change");
  await evaluate("el('auto-sync').checked=false; el('report-range-track').scrollIntoView({block:'center'})");
  await delay(100);
  const geometry = await evaluate(`(() => {
    const marks=[...document.querySelectorAll(".contact-mark")].map(node=>node.getBoundingClientRect());
    const cards=[...document.querySelectorAll(".contact-landmark")];
    return {marks:marks.length, separated:marks.every((box,i)=>!i || box.left>=marks[i-1].right),
      cards:cards.length, labelsFit:cards.every(node=>node.scrollWidth<=node.clientWidth+1),
      overflow:document.documentElement.scrollWidth>innerWidth};
  })()`);
  assert.equal(geometry.marks, 2, `${name}: near-time cluster labels`);
  assert.equal(geometry.separated, true, `${name}: labels do not overlap`);
  assert.equal(geometry.cards, 8);
  assert.equal(geometry.labelsFit, true);
  assert.equal(geometry.overflow, false, `${name}: no horizontal page overflow`);
  if (screenshotDir) {
    fs.mkdirSync(screenshotDir, {recursive: true});
    const shot = await browser.send("Page.captureScreenshot", {format: "png"});
    fs.writeFileSync(path.join(screenshotDir, `${name}.png`), Buffer.from(shot.data, "base64"));
  }
  const overlap = "2026-09-03T15:30:00.690";
  await change("history-from", overlap); await change("history-to", overlap);
  assert.equal(await evaluate("el('report-range-start').disabled || el('report-range-end').disabled"), false);
  const domain = await evaluate("({...operatorConsole.customWindow.domain})");
  const requestCount = requests.length;
  const start = await thumb("report-range-start");
  await evaluate(`window.__rangeEvents=[];for(const type of ["pointerdown","input","pointerup"])
    document.addEventListener(type,event=>window.__rangeEvents.push({type,target:event.target.id,value:event.target.value,x:event.clientX,y:event.clientY}),{capture:true,once:true})`);
  await pointer("down", start.x, start.y, mobile);
  holdNext = true; release = null; version += 1;
  await evaluate("void operatorConsole.request()");
  for (let i = 0; i < 100 && !release; i++) await delay(20);
  assert.equal(typeof release, "function", "poll reached synthetic server");
  await pointer("move", start.x - 20, start.y, mobile);
  release(); release = null; await settled();
  assert.deepEqual(await evaluate("({...operatorConsole.customWindow.domain})"), domain, "poll cannot rescale active native drag");
  await pointer("move", start.x - 50, start.y, mobile);
  await pointer("up", start.x - 50, start.y, mobile);
  const afterStart = await thumb("report-range-start");
  assert.ok(afterStart.value < start.value, `${name}: upper native handle is hit-testable at coincident times: ${JSON.stringify({start, afterStart,
    events: await evaluate("window.__rangeEvents"), active: await evaluate("document.activeElement.id")})}`);
  assert.equal((await thumb("report-range-end")).value, start.value, "start drag never moves end");
  checks++;
  const end = await thumb("report-range-end");
  await pointer("down", end.x, end.y, mobile);
  await pointer("move", end.x + 30, end.y, mobile);
  await pointer("up", end.x + 30, end.y, mobile);
  assert.ok((await thumb("report-range-end")).value > end.value, `${name}: lower native handle is hit-testable`);
  assert.equal((await thumb("report-range-start")).value, afterStart.value);
  assert.equal(requests.length, requestCount + 1, "only explicit contact poll, no drag requests");
  checks++;
  await evaluate("el('report-range-start').focus()");
  await key("ArrowRight", "ArrowRight", 39);
  assert.equal((await thumb("report-range-start")).value, afterStart.value + 60000);
  await key("Tab", "Tab", 9);
  assert.equal(await evaluate("document.activeElement.id"), "report-range-end", "both native sliders in tab order");
  const keyboardEnd = (await thumb("report-range-end")).value;
  await key("ArrowLeft", "ArrowLeft", 37);
  assert.equal((await thumb("report-range-end")).value, keyboardEnd - 60000);
  assert.match(await evaluate("el('report-range-end').getAttribute('aria-valuetext')"), /IST/);
  assert.equal(await evaluate("Intl.DateTimeFormat().resolvedOptions().timeZone"), "America/Los_Angeles");
  checks++;
  await evaluate(`(() => {
    const rows=document.querySelectorAll(".contact-landmark");
    rows[1].querySelectorAll("button")[0].click();
    rows[3].querySelectorAll("button")[1].click();
    operatorConsole.replayScope="all";el("replay-window").value="all";
    el("apply-history").click();
  })()`);
  await settled();
  assert.equal(requests.at(-1).searchParams.get("from"), contacts[1]);
  assert.equal(requests.at(-1).searchParams.get("to"), contacts[3]);
  assert.equal(requests.at(-1).searchParams.get("playback"), "window");
  assert.equal(await evaluate("operatorConsole.history.locations.length"), 3);
  assert.equal(await evaluate("operatorConsole.query.window"), "custom", "native form validation accepts precise milliseconds");
  checks++;
  await change("history-from", "2026-07-01T05:30:00.123");
  assert.equal(await evaluate("Number(el('report-range-start').min)"), Date.parse("2026-07-01T00:00:00.123Z"));
  const count = requests.length;
  await evaluate("el('apply-history').click()");
  await delay(30);
  assert.equal(requests.length, count, "31-day rejection does not request");
  assert.match(await evaluate("el('request-error-text').textContent"), /31 days/);
  await change("history-window", "24", "change"); await settled();
}

(async () => {
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  await browser.launch(`http://127.0.0.1:${server.address().port}/`, {
    timezone: "America/Los_Angeles",
    preload: `${preset24}Date.now=()=>${now};window.addEventListener("securitypolicyviolation",event=>{throw new Error(event.violatedDirective)});`,
  });
  await settled();
  for (const name of ["desktop", "mobile"]) await exercise(name);
  assert.equal(browser.errors.length, 0, JSON.stringify(browser.errors));
  assert.equal(maximumActive, 1);
  assert.ok(browser.network.every(url => /^(http:\/\/127\.0\.0\.1[:/]|data:)/.test(url)), "synthetic offline test makes no external requests");
  console.log(JSON.stringify({viewports: ["desktop", "mobile"], native_input_checks: checks,
    browser_errors: browser.errors.length, maximum_concurrent_dashboard_requests: maximumActive}));
})().catch(error => { console.error(error); process.exitCode = 1; })
  .finally(async () => {
    release?.();
    await browser.close();
    await new Promise(resolve => server.close(resolve));
  });
