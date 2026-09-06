"use strict";

// Actual DashboardServer + actual Chromium/Leaflet. The Python wrapper supplies synthetic SQLite only.
const assert = require("node:assert/strict");
const {ChromiumSession, delay} = require("./dashboard_cdp_support");
const browser = new ChromiumSession(process.argv[2], ".activity-browser-");
const evaluate = expression => browser.evaluate(expression);
async function settled() {
  await browser.until("typeof operatorConsole !== 'undefined' && !operatorConsole.busy && (operatorConsole.history || operatorConsole.failed)");
  assert.equal(await evaluate("operatorConsole.failed"), false, await evaluate("el('request-error-text').textContent"));
}
async function change(id, value) {
  await evaluate(`el(${JSON.stringify(id)}).value=${JSON.stringify(value)};
    el(${JSON.stringify(id)}).dispatchEvent(new Event("change",{bubbles:true}));`);
  await settled();
}
async function key(key, code) {
  await browser.send("Input.dispatchKeyEvent", {type: "keyDown", key, code: key, windowsVirtualKeyCode: code});
  await browser.send("Input.dispatchKeyEvent", {type: "keyUp", key, code: key, windowsVirtualKeyCode: code});
}
const evidence = [];
async function exercise(mobile) {
  await browser.send("Emulation.setDeviceMetricsOverride", {width: mobile ? 390 : 1440,
    height: mobile ? 844 : 1100, deviceScaleFactor: 1, mobile});
  await browser.send("Emulation.setTouchEmulationEnabled", {enabled: mobile});
  await change("history-window", "all");
  await change("history-window", "custom");
  await evaluate("el('report-range-track').scrollIntoView({block:'center'})");
  await delay(80);
  const geometry = await evaluate(`(() => {
    const strip=el('report-activity'), box=strip.getBoundingClientRect(), handle=el('report-range-start').getBoundingClientRect();
    const fill=el('report-range-fill'), model=operatorConsole.customWindow, data=operatorConsole.activity;
    const green=Date.parse(data.receive.bins.find(([,n])=>n===2)[0])+300000;
    return {left:box.left,right:box.right,handleLeft:handle.left+20,handleRight:handle.right-20,
      width:box.width,y:box.top+box.height/2,x:box.left+(green-model.domain.min)/(model.domain.max-model.domain.min)*box.width,
      gradient:getComputedStyle(strip).backgroundImage,fill:getComputedStyle(fill).backgroundColor,
      overflow:document.documentElement.scrollWidth>innerWidth,domain:{...model.domain}};
  })()`);
  assert.ok(Math.abs(geometry.left - geometry.handleLeft) <= 1);
  assert.ok(Math.abs(geometry.right - geometry.handleRight) <= 1);
  assert.match(geometry.gradient, /rgb\(38, 131, 74\)/, "two buses really paint green");
  assert.match(geometry.gradient, /rgb\(164, 173, 181\)/, "quiet bins really paint gray");
  assert.equal(geometry.fill, "rgba(0, 0, 0, 0)", "selected overlay cannot obscure activity");
  assert.equal(geometry.overflow, false);
  if (mobile) {
    await browser.send("Input.dispatchTouchEvent", {type: "touchStart", touchPoints: [{x: geometry.x, y: geometry.y, id: 0}]});
    await browser.send("Input.dispatchTouchEvent", {type: "touchEnd", touchPoints: []});
  } else {
    await browser.send("Input.dispatchMouseEvent", {type: "mouseMoved", x: geometry.x, y: geometry.y});
  }
  assert.match(await evaluate("el('report-activity-detail').textContent"), /2 distinct selected buses/);
  const draft = await evaluate("[el('history-from').value,el('history-to').value]");
  await evaluate("el('report-activity').focus()");
  await key("ArrowRight", 39);
  assert.match(await evaluate("el('report-activity').getAttribute('aria-valuetext')"), /0 distinct selected buses/);
  assert.deepEqual(await evaluate("[el('history-from').value,el('history-to').value]"), draft, "inspection does not move native handles");
  await evaluate("operatorConsole.request()");
  assert.deepEqual(await evaluate("({...operatorConsole.customWindow.domain})"), geometry.domain, "contact refresh cannot rescale custom activity");
  await evaluate("el('replay-activity').scrollIntoView({block:'center'})");
  await delay(80);
  const playback = await evaluate(`(() => {
    const strip=el('replay-activity'), box=strip.getBoundingClientRect(), cursor=el('replay-cursor').getBoundingClientRect();
    const model=operatorConsole.playbackActivity, bins=model.series.bins;
    return {left:box.left,right:box.right,cursorLeft:cursor.left+8,cursorRight:cursor.right-8,
      gradient:getComputedStyle(strip).backgroundImage,bins,receive:operatorConsole.activity.receive.bins,
      sample:Date.parse(bins.find(([,count])=>count===2)[0])+60000};
  })()`);
  assert.ok(Math.abs(playback.left - playback.cursorLeft) <= 1, JSON.stringify(playback));
  assert.ok(Math.abs(playback.right - playback.cursorRight) <= 1, JSON.stringify(playback));
  assert.match(playback.gradient, /rgb\(38, 131, 74\)/);
  assert.notDeepEqual(playback.bins, playback.receive, "buffered GPS belongs to its real clock, not receive bin");
  await evaluate(`operatorConsole.playbackActivity.inspect(${playback.sample})`);
  assert.match(await evaluate("el('replay-activity-detail').textContent"), /Corrected GPS.*2 distinct selected buses/);
  const trimmed = await evaluate(`(() => {
    operatorConsole.replay.setRange(2,operatorConsole.replay.times.length-1);operatorConsole.rangeChanged();
    return {min:operatorConsole.playbackActivity.min,expected:operatorConsole.replay.times[2],
      gradient:getComputedStyle(el('replay-activity')).backgroundImage};
  })()`);
  assert.equal(trimmed.min, trimmed.expected);
  assert.notEqual(trimmed.gradient, playback.gradient, "trim remaps colors to the visible GPS domain");
  await evaluate("el('replay-reset').click()");
  assert.equal(await evaluate("getComputedStyle(el('replay-activity')).backgroundImage"), playback.gradient);
  evidence.push(mobile ? "mobile" : "desktop");
}
async function main() {
  try {
    await browser.launch(process.argv[3], {timezone: "America/Los_Angeles",
      preload: `window.addEventListener("securitypolicyviolation",e=>{throw new Error(e.violatedDirective)});`});
    await settled();
    assert.equal(await evaluate("el('history-window').value"), "active3", "real HTML/startup default");
    assert.equal(await evaluate("operatorConsole.activity.resolved.minimum_buses"), 3);
    assert.deepEqual(await evaluate("operatorConsole.activity.receive.bins.map(([,n])=>n)"), [1, 2, 3, 4]);
    assert.equal(await evaluate("operatorConsole.history.filters.from"), "2026-08-27T11:40:00.000Z");
    assert.equal(await evaluate("operatorConsole.history.filters.to"), "2026-08-27T11:59:59.999Z");
    assert.equal(await evaluate("operatorConsole.history.counts.locations"), 8);
    assert.deepEqual(await evaluate("[...el('history-window').options].slice(0,3).map(o=>o.textContent)"),
      ["Last active >1bus", "Last active >2bus", "Last active >3bus"]);
    await evaluate("el('auto-sync').checked=false");
    await exercise(false);
    await exercise(true);
    await change("history-window", "active2");
    await evaluate("operatorConsole.applySelection(new Set(['000000000001']))");
    await settled();
    assert.equal(await evaluate("operatorConsole.history.filters.scope"), "empty");
    assert.equal(await evaluate("el('replay-play').disabled"), true);
    assert.match(await evaluate("el('activity-period-note').textContent"), /No matching active period/);
    await evaluate("operatorConsole.chooseMode('live')");
    assert.equal(await evaluate("operatorConsole.scene.markers.size"), 1, "Live latest evidence still renders");
    assert.equal(browser.errors.length, 0, JSON.stringify(browser.errors));
    assert.ok(browser.network.every(url => url.startsWith(process.argv[3]) || url.startsWith("data:")), "no external requests");
    console.log(JSON.stringify({viewports: evidence, browser_errors: browser.errors.length, actual_api: true}));
  } finally { await browser.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
