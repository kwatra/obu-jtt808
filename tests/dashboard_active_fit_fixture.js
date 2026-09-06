"use strict";

const {withActivity} = require("./dashboard_activity_fixture");
const start = Date.parse("2026-09-06T09:00:00Z"), minute = 60000, now = start + 60 * minute;
const ids = Array.from({length: 6}, (_, index) => String(index + 1).padStart(12, "0"));
const point = (bus, time, latitude, longitude, speed_kph, extra = {}) => ({
  terminal_id: ids[bus], gps_time: new Date(start + time * minute).toISOString(),
  received_at: new Date(start + time * minute).toISOString(),
  latitude, longitude, speed_kph, positioned: true, flags: {}, ...extra,
});
const reports = [
  point(0, 0, 12, 77, 20), point(0, 5, 12.03, 77.03, 20), point(0, 6, 12.04, 77.04, 0),
  point(1, 12, 24, 88, 30), point(1, 16, 24.1, 88.1, 30), point(1, 17, 24.12, 88.12, 0),
  point(2, 8, -30, -100, 0), point(2, 40, -30, -100, 0),
  point(3, 3, -20, 100, null), point(3, 4, -20.01, 100.01, null),
  point(4, 5, -40, -110, 50, {positioned: false, flags: {unpositioned: true}}),
];
const latest = [...ids.slice(0, 5).map(id => reports.filter(report => report.terminal_id === id).at(-1)),
  point(5, -2 * 1440, 50, 150, 40)];

function snapshot(url) {
  const selected = url.searchParams.getAll("terminal_id");
  const none = url.searchParams.get("selection") === "none";
  const selectedBus = id => !none && (!selected.length || selected.includes(id));
  const scope = url.searchParams.get("scope") || "window";
  const from = scope === "all" ? null : url.searchParams.get("from") || new Date(now - 86400000).toISOString();
  const to = scope === "all" ? null : url.searchParams.get("to") || new Date(now).toISOString();
  const within = row => scope === "all" || (Date.parse(row.received_at) >= Date.parse(from)
    && Date.parse(row.received_at) <= Date.parse(to));
  const locations = reports.filter(row => selectedBus(row.terminal_id) && within(row));
  const replay = url.searchParams.get("playback") === "all"
    ? reports.filter(row => selectedBus(row.terminal_id)) : locations;
  const trails = [0, 1, 3].map(bus => ({terminal_id: ids[bus],
    points: replay.filter(row => row.terminal_id === ids[bus]).map(row => bus === 3
      ? {...row, speed_kph: 20, speed_source: "inferred"} : {...row, speed_source: "obu"})}));
  const inventory = ids.map((terminal_id, index) => ({terminal_id, latest_location: latest[index],
    last_ping: {received_at: new Date(now).toISOString(), accepted: true}}));
  return withActivity({
    generated_at: new Date(now).toISOString(), server: {ready: true}, thresholds: {route_gap_seconds: 300},
    filters: {scope, from, to, terminal_ids: selected}, terminals: ids.map(terminal_id => ({terminal_id})),
    observed_buses: inventory, bus_status: inventory.filter(bus => selectedBus(bus.terminal_id)),
    locations, trails, counts: {locations: locations.length}, pagination: {has_more: false},
    playback: {scope: url.searchParams.get("playback") || "window", locations: replay, trails,
      buses: ids.filter(selectedBus).map(terminal_id => ({terminal_id, has_more: false})), per_bus_limit: 200},
    map: {external_tiles_enabled: false},
  }, url);
}

module.exports = {start, minute, now, ids, snapshot};
