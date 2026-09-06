"use strict";

// Existing temporal/geometry fixtures exercise 24h and the whole-range (unchecked) fitter.
const preset24 = `document.addEventListener("DOMContentLoaded", () => {
  operatorConsole.query.window="24"; document.getElementById("history-window").value="24";
  document.getElementById("fit-active-only").checked=false;
});`;
function withActivity(payload, url) {
  if (!url.searchParams.has("activity") || payload.activity) return payload;
  const selected = url.searchParams.getAll("terminal_id");
  const none = url.searchParams.get("selection") === "none";
  const now = Date.parse(payload.generated_at);
  function series(points, clock) {
    const bins = new Map();
    let first = null;
    for (const point of points || []) {
      const receive = Date.parse(point.received_at), gps = Date.parse(point.gps_time);
      const time = clock === "received_at" ? receive : gps;
      if (none || (selected.length && !selected.includes(point.terminal_id)) || !Number.isFinite(time)
        || receive > now || gps > now) continue;
      first = first == null ? time : Math.min(first, time);
      if (!point.positioned || point.flags?.zero_coordinate || point.flags?.unpositioned
        || !Number.isFinite(point.latitude) || !Number.isFinite(point.longitude)
        || Math.abs(point.latitude) > 90 || Math.abs(point.longitude) > 180
        || (!point.latitude && !point.longitude) || !Number.isFinite(point.speed_kph) || point.speed_kph <= 0) continue;
      const bucket = Math.floor(time / 600000) * 600000;
      if (!bins.has(bucket)) bins.set(bucket, new Set());
      bins.get(bucket).add(point.terminal_id);
    }
    return {clock, truncated: false, from: first == null ? null : new Date(first).toISOString(),
      to: payload.generated_at, coverage_from: null, coverage_to: payload.generated_at,
      bins: [...bins].sort(([a], [b]) => a - b).map(([time, buses]) => [new Date(time).toISOString(), buses.size])};
  }
  return {...payload, activity: {bucket_seconds: 600, resolved: null,
    receive: series(payload.locations, "received_at"),
    playback: series(payload.playback?.locations || payload.locations, "corrected_gps_time")}};
}
module.exports = {preset24, withActivity};
