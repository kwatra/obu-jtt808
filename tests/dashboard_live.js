"use strict";

const assert = require("node:assert/strict");
const path = require("node:path");
const {dashboardHarness} = require("./dashboard_unit_support");

const assets = path.resolve(process.argv[2]);
const first = "000000000001";
const second = "000000000002";
const third = "000000000003";
const serverNow = Date.parse("2026-09-05T12:00:00Z");
const iso = offset => new Date(serverNow + offset).toISOString();
const point = (terminal_id, latitude, offset = -1000, extra = {}) => ({
  terminal_id, latitude, longitude: 77.6, positioned: true,
  gps_time: iso(offset), received_at: iso(offset + 100), flags: {},
  speed_kph: 20, speed_source: "obu", ...extra,
});
const status = (terminal_id, age, latitude = 12.9, accepted = true) => ({
  terminal_id,
  last_ping: age == null ? null : {
    received_at: iso(-age), message_id: "0x0002", accepted,
    error_code: accepted ? null : "not_authenticated",
  },
  latest_location: latitude == null ? null : point(terminal_id, latitude),
});
const trails = [
  {terminal_id: first, points: [point(first, 12, -180000), point(first, 14, -120000)]},
  {terminal_id: second, points: [point(second, 16, -150000), point(second, 18, -90000)]},
];
function snapshot(statuses, selected = [], history = trails, version = 0) {
  return {
    generated_at: iso(version * 100),
    fixture_version: version,
    server: {ready: true},
    filters: {terminal_ids: selected, scope: "window", from: iso(-86400000), to: iso(0)},
    terminals: [first, second, third].map(terminal_id => ({terminal_id})),
    bus_status: statuses,
    locations: history.flatMap(trail => trail.points),
    trails: history,
    counts: {locations: history.flatMap(trail => trail.points).length},
    pagination: {has_more: false},
    map: {external_tiles_enabled: false},
  };
}
const cardIds = h => h.get("fleet-list").children.map(card => card.dataset.bus);

(async () => {
  const h = dashboardHarness(assets, serverNow);
  for (const [age, expected] of [[0, true], [59999, true], [60000, true], [60001, false], [-1, false]]) {
    assert.equal(h.run(`recentContact(${JSON.stringify(status(first, age).last_ping)},${serverNow})`), expected);
  }
  assert.equal(h.run(`recentContact(null,${serverNow})`), false);
  assert.equal(h.run(`recentContact({received_at:"invalid"},${serverNow})`), false);
  assert.equal(h.run(`recentContact(${JSON.stringify(status(first, 0).last_ping)},NaN)`), false);
  assert.equal(h.run(`recentContact(${JSON.stringify(status(first, 0, 12.9, false).last_ping)},${serverNow})`), true,
    "a rejected retained frame still counts as contact");

  const valid = point(first, 12.9);
  for (const location of [
    null,
    {...valid, positioned: false},
    {...valid, latitude: 0, longitude: 0},
    {...valid, latitude: 91},
    {...valid, longitude: -181},
    {...valid, flags: {zero_coordinate: true}},
    {...valid, flags: {unpositioned: true}},
  ]) assert.equal(h.run(`usableFix(${JSON.stringify(location)})`), false);
  assert.equal(h.run(`usableFix(${JSON.stringify({...valid, latitude: 0})})`), true);

  let payload = snapshot([
    status(third, null, null),
    status(first, 60000, 12.9, false),
    status(second, 1000, 13.2),
  ]);
  payload.bus_status[1].latest_location.gps_time = iso(-2000);
  h.respond(() => payload);
  h.initialize();
  await h.app.flight;
  assert.equal(h.app.mode, "live");
  assert.deepEqual(cardIds(h), [second, first, third], "default last-ping descending order");
  assert.equal(h.app.labels.get(first), "Bus 1");
  assert.equal(h.app.labels.get(second), "Bus 2");
  assert.equal(h.app.scene.markers.size, 2);
  assert.equal(h.app.scene.markers.get(first).name.textContent, "Bus 1");
  assert.equal(h.app.scene.markers.get(first).dot.classList.contains("recent"), true);
  assert.match(h.get("fleet-list").children[1].textContent, /Last ping rejected/);
  const initialReference = structuredClone(h.app.scene.reference);
  const initialMutations = h.mutations.length;
  const initialRequests = h.requests.length;
  const firstCard = h.app.cards.get(first);
  const firstCheckbox = h.app.cardControls.get(first).checkbox;
  const firstMarker = h.app.scene.markers.get(first).marker;
  const ageTimer = h.timer(1000);
  const pollTimer = h.timer(30000);
  assert.ok(ageTimer && pollTimer);

  for (const [key, direction, expected] of [
    ["ping", "asc", [first, second, third]], ["ping", "desc", [second, first, third]],
    ["gps", "asc", [first, second, third]], ["gps", "desc", [second, first, third]],
    ["bus", "asc", [first, second, third]], ["bus", "desc", [third, second, first]],
    ["terminal", "asc", [first, second, third]], ["terminal", "desc", [third, second, first]],
    ["contact", "asc", [third, first, second]], ["contact", "desc", [first, second, third]],
  ]) {
    h.get("fleet-sort").value = key;
    h.get("fleet-sort").dispatchEvent({type: "change"});
    h.get("fleet-order").value = direction;
    h.get("fleet-order").dispatchEvent({type: "change"});
    assert.deepEqual(cardIds(h), expected, `${key}/${direction}: correct order, unknown times last`);
    assert.equal(h.app.cards.get(first), firstCard, "sorting moves rather than replaces the bus card");
    h.app.selection = new Set([first, third]); h.app.renderFleet();
    assert.deepEqual(cardIds(h), [...expected.filter(id => id !== second), second],
      `${key}/${direction}: selected group first, same sort within each group`);
    h.app.selection = new Set([second]); h.app.renderFleet();
    assert.deepEqual(cardIds(h), [second, ...expected.filter(id => id !== second)],
      `${key}/${direction}: unselected group retains its own sort`);
    h.app.selection.clear(); h.app.renderFleet();
  }
  h.get("fleet-sort").value = "contact";
  h.get("fleet-sort").dispatchEvent({type: "change"});
  assert.deepEqual(cardIds(h), [first, second, third]);
  h.advance(1000);
  ageTimer.callback();
  assert.equal(h.requests.length, initialRequests, "one-second repaint must not fetch");
  assert.equal(h.mutations.length, initialMutations, "one-second repaint must not move the viewport");
  assert.equal(h.app.cards.get(first), firstCard, "one-second repaint preserves the card node");
  assert.equal(h.app.cardControls.get(first).checkbox, firstCheckbox, "one-second repaint preserves the checkbox");
  assert.equal(h.app.scene.markers.get(first).marker, firstMarker, "one-second repaint preserves the marker");
  assert.equal(h.app.scene.markers.get(first).dot.classList.contains("recent"), false);
  assert.match(firstCard.textContent, /1m 1s ago/);
  assert.deepEqual(cardIds(h), [second, first, third],
    "one-second repaint reclassifies contact and re-sorts without HTTP");
  h.get("fleet-sort").value = "ping";
  h.get("fleet-sort").dispatchEvent({type: "change"});

  payload = snapshot([
    status(first, -61000, 12.9, false),
    status(second, -61000, 13.2),
    status(third, null, null),
  ], [], trails, 1);
  pollTimer.callback();
  await h.app.flight;
  assert.deepEqual(cardIds(h), [first, second, third], "equal pings use stable terminal tie-breaking");
  assert.equal(h.app.scene.markers.get(first).marker, firstMarker);
  assert.equal(firstMarker.moves, 0, "same coordinates do not jitter");
  assert.equal(JSON.stringify(h.app.scene.reference), JSON.stringify(initialReference));

  payload = snapshot([
    status(first, -61000, 15),
    status(second, -61000, 13.2),
  ], [], trails, 2);
  const beforeMove = h.mutations.length;
  pollTimer.callback();
  await h.app.flight;
  assert.equal(firstMarker.moves, 1);
  assert.deepEqual(firstMarker.getLatLng(), {lat: 15, lng: 77.6});
  assert.equal(h.mutations.length, beforeMove, "Live polling updates positions without moving the viewport");
  assert.equal(JSON.stringify(h.app.scene.reference), JSON.stringify(initialReference));

  payload.bus_status[0].latest_location = {
    ...payload.bus_status[0].latest_location,
    latitude: 0, longitude: 0, positioned: false, flags: {zero_coordinate: true},
  };
  pollTimer.callback();
  await h.app.flight;
  assert.equal(h.app.scene.markers.has(first), false, "invalid latest report removes the marker");
  assert.match(h.app.cards.get(first).textContent, /no usable fix/i);
  h.app.openBus(first);
  assert.match(h.get("report-content").textContent, /older valid report is not substituted/i);
  assert.doesNotMatch(h.get("report-content").textContent, /12\.900000/);

  h.app.chooseMode("playback");
  h.app.replay.setRange(1, h.app.replay.times.length - 1);
  h.app.replay.cursor = h.app.replay.times[1];
  h.app.animation = 91;
  const pinned = {
    history: h.app.history,
    replay: h.app.replay,
    start: h.app.replay.start,
    end: h.app.replay.end,
    cursor: h.app.replay.cursor,
    animation: h.app.animation,
    reference: structuredClone(h.app.scene.reference),
  };
  payload = snapshot([status(first, 0, 17), status(second, 0, 18)], [], [], 3);
  pollTimer.callback();
  await h.app.flight;
  assert.equal(h.app.history, pinned.history);
  assert.equal(h.app.replay, pinned.replay);
  assert.deepEqual(
    [h.app.replay.start, h.app.replay.end, h.app.replay.cursor, h.app.animation],
    [pinned.start, pinned.end, pinned.cursor, pinned.animation],
    "contact polling preserves Playback range, cursor, and animation",
  );
  assert.equal(JSON.stringify(h.app.scene.reference), JSON.stringify(pinned.reference));
  assert.equal(h.app.data.fixture_version, 3, "current contact data still updates in Playback");

  payload = snapshot([status(second, 0, 18)], [second], trails, 4);
  h.app.selection = new Set([second]);
  await h.app.request({history: true});
  assert.deepEqual(h.requests.at(-1).url.searchParams.getAll("terminal_id"), [second]);
  assert.equal(h.app.labels.get(second), "Bus 2", "filtering does not renumber global labels");
  h.app.selection = new Set();
  payload = snapshot([status(first, 0), status(second, 0)], [], trails, 5);
  await h.app.request({history: true});
  assert.deepEqual(h.requests.at(-1).url.searchParams.getAll("terminal_id"), [],
    "empty selection means all terminals");

  let release;
  let held = true;
  let captured;
  h.respond(async () => {
    const current = captured;
    if (held) await new Promise(resolve => { release = resolve; });
    return current;
  });
  captured = snapshot([status(first, 0)], [first], trails, 6);
  const beforeRace = h.requests.length;
  h.app.selection = new Set([first]);
  const flight = h.app.request({history: true});
  await h.flush();
  h.app.selection = new Set([second]);
  h.app.request({history: true});
  h.app.selection = new Set();
  h.app.request({history: true});
  captured = snapshot([status(first, 0), status(second, 0)], [], trails, 7);
  held = false;
  release();
  await flight;
  assert.equal(h.requests.length, beforeRace + 2, "pending filter intents coalesce to the newest request");
  assert.deepEqual(h.requests.at(-1).url.searchParams.getAll("terminal_id"), []);
  assert.equal(h.app.data.fixture_version, 7, "superseded response is not rendered");
  assert.equal(h.maximumActive, 1, "dashboard requests remain single-flight");

  let fail = true;
  h.respond(async () => fail
    ? {ok: false, status: 503, payload: {error: "Synthetic outage"}}
    : snapshot([], [], [], 8));
  await h.app.request();
  assert.equal(h.get("request-error").hidden, false);
  assert.match(h.get("request-error-text").textContent, /Synthetic outage/);
  fail = false;
  h.get("retry-request").click();
  await h.app.flight;
  assert.equal(h.get("request-error").hidden, true);
  assert.equal(h.app.data.fixture_version, 8);

  h.respond(snapshot([status(first, 0, 12), status(second, 0, 13)], [], trails, 9));
  await h.app.request({history: true});
  h.app.chooseMode("playback");
  h.app.replay.setRange(1, h.app.replay.end);
  h.app.replay.cursor = h.app.replay.times[1];
  h.app.animation = 91;
  const failures = [
    new TypeError("Synthetic network disconnect"),
    new DOMException("Synthetic request aborted", "AbortError"),
  ];
  for (const [index, error] of failures.entries()) {
    const retained = {current: h.app.data, history: h.app.history, replay: h.app.replay,
      range: [h.app.replay.start, h.app.replay.end, h.app.replay.cursor, h.app.animation],
      reference: JSON.stringify(h.app.scene.reference)};
    let rejectFetch;
    h.respond(() => new Promise((_resolve, reject) => { rejectFetch = reject; }));
    const failedFlight = h.app.request();
    await h.flush();
    assert.equal(h.app.busy, true);
    assert.equal(h.get("sync-now").disabled, true);
    assert.match(h.get("sync-status").textContent, /Fetching/);
    assert.equal(h.app.data, retained.current);
    assert.equal(h.app.history, retained.history);
    assert.equal(h.timeouts.at(-1).ms, 15000);
    assert.equal(h.requests.at(-1).options.signal, h.timeouts.at(-1).signal,
      "fetch receives the exact signal created for its 15000ms deadline");
    rejectFetch(error);
    await failedFlight;
    assert.equal(h.app.busy, false, `${error.name}: loading state is cleared`);
    assert.equal(h.app.failed, true);
    assert.equal(h.get("sync-now").disabled, false);
    assert.equal(h.get("request-error").hidden, false);
    assert.ok(h.get("request-error-text").textContent.includes(error.message));
    assert.match(h.get("sync-status").textContent, /Update failed.*previous snapshot retained/);
    assert.equal(h.app.data, retained.current, "rejected fetch cannot replace current data");
    assert.equal(h.app.history, retained.history, "rejected fetch cannot replace historical evidence");
    assert.equal(h.app.replay, retained.replay);
    assert.deepEqual([h.app.replay.start, h.app.replay.end, h.app.replay.cursor, h.app.animation], retained.range);
    assert.equal(JSON.stringify(h.app.scene.reference), retained.reference);

    const beforeRecovery = h.requests.length;
    h.respond(snapshot([status(first, 0, 14 + index)], [], [], 10 + index));
    pollTimer.callback();
    await h.app.flight;
    assert.equal(h.requests.length, beforeRecovery + 1, "the next scheduled poll still runs");
    assert.equal(h.app.data.fixture_version, 10 + index);
    assert.equal(h.app.busy, false);
    assert.equal(h.app.failed, false);
    assert.equal(h.get("request-error").hidden, true);
    assert.equal(h.get("sync-now").disabled, false);
    assert.match(h.get("sync-status").textContent, /Contact updates every 30s.*replay stays fixed/);
    assert.equal(h.app.history, retained.history, "successful contact recovery keeps history frozen");
    assert.equal(h.app.replay, retained.replay);
    assert.deepEqual([h.app.replay.start, h.app.replay.end, h.app.replay.cursor, h.app.animation], retained.range);
    assert.equal(JSON.stringify(h.app.scene.reference), retained.reference);
  }
  assert.equal(h.timeouts.length, h.requests.length);
  assert.ok(h.timeouts.every(timeout => timeout.ms === 15000));
  h.requests.forEach((request, index) => assert.equal(request.options.signal, h.timeouts[index].signal));

  console.log(JSON.stringify({
    live_cases: [
      "contact-boundary", "latest-fix-validation", "one-second-local-repaint",
      "stable-label-sort", "marker-reuse", "poll-without-viewport-movement",
      "playback-pinning", "selection", "single-flight-latest-intent", "failure-retry",
      "15000ms-fetch-deadline", "network-rejection", "abort-rejection", "poll-recovery-retains-history",
    ],
    maximum_concurrent_dashboard_requests: h.maximumActive,
  }));
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
