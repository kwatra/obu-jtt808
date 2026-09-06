"use strict";

const assert = require("node:assert/strict");
const path = require("node:path");
const {dashboardHarness} = require("./dashboard_unit_support");
const {start, minute, now, ids, snapshot} = require("./dashboard_active_fit_fixture");
const assets = path.resolve(process.argv[2]);
const terminals = h => Array.from(h.app.scene.referencePoints, point => point.terminal_id);
const view = h => ({center: h.map.getCenter(), zoom: h.map.getZoom()});
function scrub(h, time) {
  h.get("replay-cursor").value = String(start + time * minute);
  h.get("replay-cursor").dispatchEvent({type: "input"});
}
async function setup() {
  const h = dashboardHarness(assets, now, {fitActive: true});
  h.respond(({url}) => snapshot(url));
  h.initialize(); await h.app.flight;
  return h;
}

async function main() {
  const h = await setup();
  assert.equal(h.get("fit-active-only").checked, true);
  assert.equal(h.get("fit-active-control").hidden, true);
  const full = view(h), fullPoints = terminals(h);
  h.app.chooseMode("playback");
  assert.equal(h.get("fit-active-control").hidden, false);
  assert.deepEqual(terminals(h), [ids[0]], "future, stationary, invalid and latest-only buses cannot widen the fit");
  assert.equal(h.app.scene.markers.size, 5, "fitting is not a second bus selection filter");
  assert.notDeepEqual(view(h), full);
  const requests = h.requests.length;
  scrub(h, 5);
  assert.deepEqual(terminals(h), [ids[0]], "inferred trail speed is not OBU movement");
  scrub(h, 12);
  assert.deepEqual(terminals(h), [ids[0], ids[1]], "overlapping recent activity fits both current replay positions");
  assert.equal(h.app.scene.referencePoints[0].latitude, 12.04, "fit current held position, not the whole bus route");
  scrub(h, 15);
  assert.deepEqual(terminals(h), [ids[0], ids[1]], "exact ten-minute boundary is inclusive");
  scrub(h, 15 + 1 / minute);
  assert.deepEqual(terminals(h), [ids[1]], "a bus expires one millisecond beyond the activity window");
  scrub(h, 26);
  assert.deepEqual(terminals(h), [ids[1]]);
  const lastActive = view(h);
  scrub(h, 26 + 1 / minute);
  assert.deepEqual(terminals(h), []);
  assert.deepEqual(view(h), lastActive, "no activity preserves the exact viewport");
  assert.match(h.get("active-fit-note").textContent, /No active buses.*View unchanged/);
  assert.equal(h.get("fit-empty-notice").hidden, true, "stationary history is not falsely called absent");
  scrub(h, 12);
  h.get("replay-cursor").dispatchEvent({type: "keydown", key: "Home"});
  assert.deepEqual(terminals(h), [ids[0]], "keyboard seeking refits immediately");
  h.get("fit-active-only").checked = false;
  h.get("fit-active-only").dispatchEvent({type: "change"});
  assert.deepEqual(terminals(h), fullPoints);
  const unchecked = view(h);
  scrub(h, 26);
  assert.deepEqual(view(h), unchecked);
  h.get("fit-active-only").checked = true;
  h.get("fit-active-only").dispatchEvent({type: "change"});
  assert.deepEqual(terminals(h), [ids[1]]);
  h.app.chooseMode("live");
  assert.deepEqual(view(h), full, "Live restores period fitting, not the last active camera");
  assert.equal(h.get("fit-active-control").hidden, true);
  assert.equal(h.requests.length, requests, "checkbox and playback clock do not fetch additional data");

  const source = await setup();
  source.app.history.locations = [];
  scrub(source, 5);
  assert.deepEqual(terminals(source), [ids[0]], "an inferred-only trail cannot establish activity without raw page points");
  source.app.history.generated_at = new Date(start + 6 * minute).toISOString();
  scrub(source, 12);
  assert.deepEqual(terminals(source), [ids[0]], "future observations cannot establish moving activity");

  scrub(h, 12);
  const frozen = view(h);
  await h.app.request();
  assert.deepEqual(view(h), frozen, "contact polling cannot refit a paused cursor");
  let release;
  h.respond(async ({url}) => { await new Promise(resolve => { release = resolve; }); return snapshot(url); });
  h.app.request({history: true});
  h.userView([1, 2], 7);
  release(); await h.app.flight;
  assert.deepEqual(view(h), {center: {lat: 1, lng: 2}, zoom: 7}, "late history respects newer manual inspection");
  h.get("fit-view").click();
  assert.notEqual(h.map.getZoom(), 7);
  h.respond(({url}) => snapshot(url));
  await h.app.applySelection(new Set([ids[1]]));
  await h.app.flight;
  assert.deepEqual(terminals(h), [ids[1]]);
  h.get("selection-none").click(); await h.app.flight;
  assert.deepEqual(terminals(h), []);

  const trim = await setup();
  trim.app.replay.setRange(trim.app.replay.times.indexOf(start + 6 * minute), trim.app.replay.end);
  trim.app.rangeChanged();
  assert.deepEqual(terminals(trim), [], "movement before the trim start cannot qualify a bus");
  trim.app.history.filters.from = new Date(start + 6 * minute).toISOString();
  trim.app.replay.setRange(0, trim.app.replay.end);
  scrub(trim, 6);
  assert.deepEqual(terminals(trim), [], "movement outside receive bounds cannot qualify a bus");
  trim.app.history.filters.scope = "empty";
  scrub(trim, 16);
  assert.deepEqual(terminals(trim), [], "an empty report period cannot use all-retained references");

  const buffered = await setup();
  buffered.app.history.filters.from = new Date(start + 6 * minute).toISOString();
  buffered.app.history.locations = buffered.app.history.locations.map(point => point.terminal_id === ids[0]
    && Date.parse(point.gps_time) === start + 5 * minute
    ? {...point, received_at: new Date(start + 6.5 * minute).toISOString()} : point);
  buffered.run("operatorConsole.replay=new HistoryTrack(operatorConsole.replayData,operatorConsole.history.filters)");
  scrub(buffered, 6);
  assert.deepEqual(terminals(buffered), [], "buffered moving reports before the GPS period cannot establish activity");

  const animation = await setup();
  animation.get("replay-rate").value = "300";
  animation.get("replay-skip-gaps").checked = false;
  animation.app.togglePlay();
  const fits = () => animation.mutations.filter(item => item.kind === "fit").length;
  const initialFits = fits();
  animation.advance(100); animation.context.__animation(100);
  assert.equal(fits(), initialFits, "camera fitting is throttled independently of marker updates");
  animation.advance(100); animation.context.__animation(200);
  assert.equal(fits(), initialFits + 1);
  assert.ok(Math.abs(animation.map.getCenter().lat - 12.006) < 1e-10, "playback drives the camera along current positions");
  animation.app.pause();
  animation.app.replay.cursor = animation.app.replay.times[animation.app.replay.end];
  animation.app.scene.renderPositions();
  assert.equal(animation.app.activeFitCursor, animation.app.replay.cursor, "the final instant bypasses the throttle");
  console.log(JSON.stringify({passed: true, maximum_concurrent_requests: h.maximumActive}));
}
main().catch(error => { console.error(error); process.exitCode = 1; });
