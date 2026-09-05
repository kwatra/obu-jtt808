"use strict";

const assert = require("node:assert/strict");
const path = require("node:path");
const {
  stamp, formatIST, inputIST, parseIST, recentContact, usableFix, busOrder, HistoryTrack,
} = require(path.join(path.resolve(process.argv[2]), "dashboard.js"));
const now = Date.parse("2026-06-15T00:00:00Z");
const iso = offset => new Date(now + offset).toISOString();
let cases = 0;
function check(name, run) {
  try { run(); cases += 1; }
  catch (error) { error.message = `${name}: ${error.message}`; throw error; }
}
function point(id, offset, latitude = 12, longitude = 77, extra = {}) {
  return {terminal_id: id, gps_time: iso(offset), received_at: iso(offset + 1000),
    latitude, longitude, positioned: true, flags: {}, ...extra};
}

check("explicit IST is independent of the host timezone", () => {
  assert.equal(stamp("2026-06-15T05:30:00+05:30"), now);
  for (const value of [null, undefined, "", " ", "not-a-time"]) {
    assert.ok(Number.isNaN(stamp(value)));
    assert.match(formatIST(value), /unknown/i);
  }
  assert.equal(inputIST(now), "2026-06-15T05:30:00");
  assert.equal(parseIST("2026-06-15T05:30"), now);
  assert.equal(parseIST("2026-06-15T05:30:00"), now);
  assert.equal(parseIST("2026-01-01T00:00"), Date.parse("2025-12-31T18:30:00Z"));
  assert.equal(parseIST("2024-02-29T23:59:59"), Date.parse("2024-02-29T18:29:59Z"));
  for (const value of ["", "invalid", "2026-02-29T12:00", "2026-06-15T24:00",
    "2026-13-01T12:00", "2026-06-15T12:60", "2026-06-15T05:30Z",
    "2026-06-15T05:30+05:30"]) assert.ok(Number.isNaN(parseIST(value)), value);
  assert.match(formatIST(iso(0)), /15 Jun 2026.*05:30:00 IST$/);
  assert.equal(formatIST(now), formatIST(iso(0)));
});

check("retained contact has closed 0..60000ms bounds, irrespective of acceptance", () => {
  for (const accepted of [true, false]) {
    for (const age of [0, 1, 59999, 60000]) {
      assert.equal(recentContact({received_at: iso(-age), accepted}, now), true);
    }
    for (const age of [-1, 60001, 86400000]) {
      assert.equal(recentContact({received_at: iso(-age), accepted}, now), false);
    }
  }
  for (const ping of [null, undefined, {}, {received_at: "invalid"}]) {
    assert.equal(recentContact(ping, now), false);
  }
  assert.equal(recentContact({received_at: iso(0)}, NaN), false);
});

check("latest fix validation never infers a position from invalid data", () => {
  assert.equal(usableFix(point("A", 0)), true);
  for (const [latitude, longitude] of [[0, 77], [12, 0], [-90, -180], [90, 180]]) {
    assert.equal(usableFix(point("A", 0, latitude, longitude)), true);
  }
  for (const [latitude, longitude] of [[0, 0], [90.001, 1], [-90.001, 1],
    [1, 180.001], [1, -180.001], [NaN, 1], [1, Infinity], ["12", 77]]) {
    assert.equal(usableFix(point("A", 0, latitude, longitude)), false);
  }
  for (const extra of [{positioned: false}, {flags: {zero_coordinate: true}},
    {flags: {unpositioned: true}}]) assert.equal(usableFix(point("A", 0, 12, 77, extra)), false);
  assert.equal(usableFix(null), false);
});

check("numeric and identity sorts have deterministic ties and unknown-last dates", () => {
  const labels = new Map([["A", "Bus 1"], ["B", "Bus 2"], ["C", "Bus 10"]]);
  const buses = [
    {terminal_id: "C", last_ping: {received_at: iso(0)}, latest_location: point("C", -20)},
    {terminal_id: "B", last_ping: {received_at: iso(-10)}, latest_location: point("B", -10)},
    {terminal_id: "A", last_ping: null, latest_location: null},
  ];
  const ids = (key, direction) => [...buses].sort((a, b) => busOrder(a, b, key, direction, labels, now)).map(b => b.terminal_id);
  assert.deepEqual(ids("ping", "desc"), ["C", "B", "A"]);
  assert.deepEqual(ids("ping", "asc"), ["B", "C", "A"]);
  assert.deepEqual(ids("gps", "desc"), ["B", "C", "A"]);
  assert.deepEqual(ids("gps", "asc"), ["C", "B", "A"]);
  assert.deepEqual(ids("bus", "asc"), ["A", "B", "C"]);
  assert.deepEqual(ids("bus", "desc"), ["C", "B", "A"]);
  assert.deepEqual(ids("terminal", "asc"), ["A", "B", "C"]);
  assert.deepEqual(ids("terminal", "desc"), ["C", "B", "A"]);
  assert.deepEqual(ids("contact", "desc"), ["B", "C", "A"]);
  for (const direction of ["asc", "desc"]) {
    assert.ok(busOrder({terminal_id: "A"}, {terminal_id: "B"}, "ping", direction, labels, now) < 0);
    const x = {...buses[1], terminal_id: "A"};
    assert.ok(busOrder(x, buses[1], "ping", direction, labels, now) < 0);
  }
});

const trackSnapshot = {
  trails: [
    {terminal_id: "A", points: [point("A", 20000, 14, 79), point("A", 0, 12, 77)]},
    {terminal_id: "A", points: [point("A", 60000, 20, 85), point("A", 80000, 22, 87)]},
    {terminal_id: "B", points: [point("B", 10000, 30, 90), point("B", 70000, 36, 96)]},
  ],
  locations: [point("A", 0), point("S", 40000, 19, 72),
    point("bad", 30000, 0, 0), point("unpositioned", 30000, 18, 73, {positioned: false}),
    point("invalid-time", 0, 18, 73, {gps_time: "invalid"})],
};

check("history uses sorted distinct instants and bounded actual observations", () => {
  const before = JSON.stringify(trackSnapshot);
  const track = new HistoryTrack(trackSnapshot);
  assert.deepEqual(track.times, [0, 10000, 20000, 40000, 60000, 70000, 80000].map(offset => now + offset));
  assert.equal(track.start, 0);
  assert.equal(track.end, 6);
  assert.equal(track.cursor, now);
  assert.equal(track.pointsInRange().length, 7, "singleton supplement must not duplicate trail observation");
  assert.deepEqual(track.positions(now - 1), []);
  assert.deepEqual(track.positions(now + 80001), []);
  assert.deepEqual(track.positions(now).map(position => position.terminal_id), ["A"]);
  assert.equal(JSON.stringify(trackSnapshot), before, "snapshot must not be mutated");
});

check("interpolation stays inside a segment; gaps and singleton ends are held", () => {
  const track = new HistoryTrack(trackSnapshot);
  const at = offset => new Map(track.positions(now + offset).map(position => [position.terminal_id, position]));
  const middle = at(10000).get("A");
  assert.equal(middle.kind, "interpolated");
  assert.equal(middle.point.latitude, 13);
  assert.equal(middle.point.longitude, 78);
  assert.equal(at(10000).get("B").kind, "observed");
  const gap = at(50000).get("A");
  assert.equal(gap.kind, "held");
  assert.equal(gap.point.latitude, 14, "must not draw or interpolate through the 20..60s gap");
  assert.equal(at(40000).get("S").kind, "observed");
  assert.equal(at(50000).get("S").kind, "held");
  assert.equal(at(50000).get("S").point.latitude, 19);
  assert.equal(at(60000).get("A").kind, "observed");
  assert.equal(at(70000).get("A").point.latitude, 21);
  assert.equal(at(80000).get("B").kind, "held");
});

check("interpolated display retains the actual source observation and safe report fields", () => {
  const source = point("A", 0, 12, 77, {
    alarm_hex: "0x00000001", satellite_count: 11, supply_voltage_v: 24.1,
  });

  check("route changes never bridge segments and OBU speeds are not interpolated", () => {
    const track = new HistoryTrack({trails: [
      {terminal_id: "A", route_number: "17", points: [
        point("A", 0, 12, 77, {speed_kph: 0, speed_source: "obu"}),
        point("A", 10000, 13, 78, {speed_kph: 40, speed_source: "obu"}),
      ]},
      {terminal_id: "A", route_number: "18", points: [
        point("A", 20000, 14, 79, {speed_kph: 12, speed_source: "inferred"}),
        point("A", 30000, 15, 80, {speed_kph: 25, speed_source: "obu"}),
      ]},
    ]});
    const middle = track.positions(now + 5000)[0];
    assert.equal(middle.point.speed_kph, 0);
    assert.equal(middle.point.speed_source, "obu");
    assert.equal(middle.point.route_number, "17");
    const betweenRoutes = track.positions(now + 15000)[0];
    assert.equal(betweenRoutes.kind, "held");
    assert.equal(betweenRoutes.point.latitude, 13);
    assert.equal(betweenRoutes.point.route_number, "17");
    const nextRoute = track.positions(now + 25000)[0];
    assert.equal(nextRoute.point.route_number, "18");
    assert.equal(nextRoute.point.speed_source, "inferred");
    assert.equal(nextRoute.point.speed_kph, 12);
  });
  const track = new HistoryTrack({
    trails: [{terminal_id: "A", points: [
      {gps_time: source.gps_time, received_at: source.received_at, latitude: 12, longitude: 77},
      {gps_time: iso(20000), received_at: iso(21000), latitude: 14, longitude: 79},
    ]}],
    locations: [source],
  });
  const position = track.positions(now + 10000)[0];
  assert.equal(position.kind, "interpolated");
  assert.equal(position.point.latitude, 13);
  assert.equal(position.observation.latitude, 12);
  assert.equal(position.observation.longitude, 77);
  assert.equal(position.observation.gps_time, source.gps_time);
  assert.equal(position.observation.received_at, source.received_at);
  assert.equal(position.observation.alarm_hex, "0x00000001");
  assert.equal(position.observation.satellite_count, 11);
  assert.equal(position.observation.supply_voltage_v, 24.1);
  assert.equal(position.observation.positioned, true);
  assert.equal(source.latitude, 12, "interpolation must not mutate the historical report");
});

check("trimming is inclusive, clamps cursor, and cannot import observations before the range", () => {
  const track = new HistoryTrack(trackSnapshot);
  track.cursor = now + 5000;
  track.setRange(2, 4);
  assert.equal(track.cursor, now + 20000);
  assert.deepEqual(track.pointsInRange().map(point => stamp(point.gps_time)).sort((a, b) => a - b),
    [20000, 40000, 60000].map(offset => now + offset));
  assert.equal(track.positions(now + 30000).some(position => position.terminal_id === "B"), false);
  assert.equal(track.positions(now + 30000).find(position => position.terminal_id === "A").kind, "held");
  track.cursor = now + 80000;
  track.setRange(2, 4);
  assert.equal(track.cursor, now + 60000);
  track.setRange(-10, 10000);
  assert.equal(track.start, 0);
  assert.equal(track.end, 6);
  track.setRange(4, 1);
  assert.ok(track.start >= 0 && track.end >= track.start && track.end < track.times.length);
});

check("empty and singleton tracks cannot invent lines or before-first positions", () => {
  const empty = new HistoryTrack({});
  empty.setRange(-1, 999);
  assert.deepEqual(empty.times, []);
  assert.deepEqual(empty.positions(now), []);
  assert.deepEqual(empty.pointsInRange(), []);
  const single = new HistoryTrack({locations: [point("S", 0, 19, 72)]});
  assert.deepEqual(single.times, [now]);
  assert.equal(single.start, 0);
  assert.equal(single.end, 0);
  assert.equal(single.pointsInRange().length, 1);
  assert.equal(single.positions(now)[0].kind, "observed");
  assert.deepEqual(single.positions(now - 1), []);
});

console.log(JSON.stringify({core_cases: cases, timezone: process.env.TZ || "system", synthetic_only: true}));
