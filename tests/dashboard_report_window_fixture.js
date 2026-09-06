"use strict";
const {withActivity} = require("./dashboard_activity_fixture");

const now = Date.parse("2026-09-06T10:00:00.690Z");
const hour = 3600000, day = 24 * hour;
const ids = Array.from({length: 8}, (_, index) => String(index + 1).padStart(12, "0"));
const iso = offset => new Date(now + offset).toISOString();
const contacts = [iso(-40 * day), iso(-3 * day), iso(-3 * day), iso(-3 * day + 100),
  null, "2026-02-30T10:00:00Z", iso(1), "2026-09-05T12:00:00"];
function snapshot(url, version = 0) {
  const selected = url.searchParams.getAll("terminal_id");
  const visible = id => !selected.length || selected.includes(id);
  const from = url.searchParams.get("from"), to = url.searchParams.get("to");
  const point = (terminal_id, index) => ({
    terminal_id, received_at: contacts[index], gps_time: iso(-hour),
    positioned: true, flags: {}, latitude: 12 + index / 10, longitude: 77, speed_kph: 10,
  });
  const observed_buses = ids.map((terminal_id, index) => ({
    terminal_id, last_ping: contacts[index] ? {received_at: version && index === 1 ? iso(version * 1000) : contacts[index], accepted: false} : null,
    latest_location: index < 4 ? point(terminal_id, index) : null,
  }));
  const locations = ids.slice(0, 4).map(point).filter(item => visible(item.terminal_id)
    && (url.searchParams.get("scope") === "all"
      || (Date.parse(item.received_at) >= Date.parse(from) && Date.parse(item.received_at) <= Date.parse(to))));
  return withActivity({
    generated_at: iso(version * 1000), server: {ready: true},
    filters: {scope: url.searchParams.get("scope") || "window", from, to, terminal_ids: selected},
    terminals: ids.map(terminal_id => ({terminal_id})), observed_buses,
    bus_status: observed_buses.filter(bus => visible(bus.terminal_id)),
    locations, trails: [], counts: {locations: locations.length}, pagination: {has_more: false},
    playback: {scope: url.searchParams.get("playback") || "window", per_bus_limit: 200, locations, trails: [], buses: []},
    map: {external_tiles_enabled: false},
  }, url);
}
module.exports = {now, hour, day, ids, contacts, iso, snapshot};
