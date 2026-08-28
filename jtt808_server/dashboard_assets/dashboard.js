"use strict";

const state = {
  map: null,
  tileLayer: null,
  routeLayer: null,
  markerLayer: null,
  warningMarkerLayer: null,
  showWarningDots: true,
  autoRefresh: null,
  terminal: "",
  tileUrl: "",
  loading: false,
  currentBeforeId: null,
  newerCursors: [],
};

const byId = (id) => document.getElementById(id);

function isoForInput(date) {
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 19);
}

function formatDate(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "medium",
  }).format(date);
}

function formatAge(seconds) {
  if (!Number.isFinite(seconds)) return "—";
  const future = seconds < 0;
  const absolute = Math.abs(seconds);
  let value;
  if (absolute < 60) value = `${Math.round(absolute)} sec`;
  else if (absolute < 3600) value = `${Math.round(absolute / 60)} min`;
  else if (absolute < 86400) value = `${(absolute / 3600).toFixed(1)} hr`;
  else value = `${(absolute / 86400).toFixed(1)} days`;
  return future ? `${value} in future` : `${value} old`;
}

function formatDelay(seconds) {
  if (!Number.isFinite(seconds)) return "—";
  const sign = seconds < 0 ? "−" : "+";
  const absolute = Math.abs(seconds);
  return absolute < 60 ? `${sign}${absolute.toFixed(1)}s` : `${sign}${(absolute / 60).toFixed(1)}m`;
}

function setText(id, value) {
  byId(id).textContent = value;
}

function queryParameters(beforeId) {
  const params = new URLSearchParams();
  const terminal = byId("terminal-filter").value;
  if (terminal) params.set("terminal_id", terminal);
  const range = byId("range-filter").value;
  if (range === "all") {
    params.set("scope", "all");
  }
  let from;
  let to;
  if (range === "all") {
    from = null;
    to = null;
  } else if (range === "custom") {
    from = new Date(byId("from-filter").value);
    to = new Date(byId("to-filter").value);
  } else {
    to = new Date();
    from = new Date(to.getTime() - Number(range) * 3600000);
  }
  if (from && !Number.isNaN(from.getTime())) params.set("from", from.toISOString());
  if (to && !Number.isNaN(to.getTime())) params.set("to", to.toISOString());
  if (beforeId) params.set("before_id", String(beforeId));
  params.set("limit", "500");
  return params;
}

async function loadDashboard(options = {}) {
  if (state.loading) return;
  if (options.reset) {
    state.currentBeforeId = null;
    state.newerCursors = [];
  }
  state.loading = true;
  const button = byId("refresh");
  button.disabled = true;
  byId("error-banner").classList.add("hidden");
  try {
    const response = await fetch(`/api/dashboard?${queryParameters(state.currentBeforeId)}`, {
      credentials: "same-origin",
      headers: { Accept: "application/json" },
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || `Dashboard request failed (${response.status})`);
    render(payload);
  } catch (error) {
    const banner = byId("error-banner");
    banner.textContent = error instanceof Error ? error.message : "Dashboard request failed";
    banner.classList.remove("hidden");
    setServerState(false, "Unavailable");
  } finally {
    button.disabled = false;
    state.loading = false;
  }
}

function render(data) {
  setServerState(data.server.ready, data.server.ready ? "Server ready" : "Server not ready");
  setText("updated-label", `Updated ${formatDate(data.generated_at)}`);
  updateTerminals(data.terminals, data.filters.terminal_id || "");
  renderLatest(data.latest_valid_location, data.latest_observed_location, data.thresholds);
  renderActivity(data.device_activity, data.connections);
  renderCounts(data.counts, data.connections);
  renderMap(data.locations, data.trails, data.map);
  renderTable(data.locations, data.counts.locations, data.pagination);
}

function setServerState(ready, label) {
  const indicator = byId("server-indicator");
  indicator.className = `status-dot ${ready ? "good" : "bad"}`;
  setText("server-label", label);
}

function updateTerminals(terminals, selected) {
  const select = byId("terminal-filter");
  const signature = terminals.map((item) => item.terminal_id).join("|");
  if (select.dataset.signature !== signature) {
    while (select.options.length > 1) select.remove(1);
    terminals.forEach((item) => {
      const option = document.createElement("option");
      option.value = item.terminal_id;
      option.textContent = item.terminal_id;
      select.appendChild(option);
    });
    select.dataset.signature = signature;
  }
  select.value = selected;
}

function renderLatest(location, observed, thresholds) {
  const badge = byId("freshness-badge");
  const warningObservation = observed && (!observed.positioned || observed.flags.zero_coordinate);
  if (!location) {
    setText("freshness-value", "No valid fix");
    setText("freshness-detail", observed ? "Telemetry is arriving, but no positioned non-zero fix is available." : "Waiting for location telemetry.");
    badge.textContent = observed ? "Invalid fix" : "No data";
    badge.className = `badge ${observed ? "warning" : "neutral"}`;
    ["latest-gps", "latest-received", "latest-coordinates", "latest-motion", "latest-alarm", "latest-status"].forEach((id) => setText(id, "—"));
    renderFlags(observed ? observed.flags : null, byId("latest-flags"));
    return;
  }
  const stale = location.flags.stale;
  const skewed = location.flags.clock_skewed;
  setText("freshness-value", formatAge(location.gps_age_seconds));
  setText("freshness-detail", warningObservation ? "A newer report was received but is unpositioned or has zero coordinates; this is the last valid fix." : `End-to-end freshness uses GPS time. Stale threshold: ${thresholds.stale_after_seconds}s.`);
  badge.textContent = stale ? "Stale" : skewed ? "Clock skew" : "Fresh";
  badge.className = `badge ${stale || skewed ? "warning" : "good"}`;
  setText("latest-gps", formatDate(location.gps_time));
  setText("latest-received", formatDate(location.received_at));
  setText("latest-coordinates", `${location.latitude.toFixed(6)}, ${location.longitude.toFixed(6)}`);
  setText("latest-motion", `${location.speed_kph.toFixed(1)} km/h · ${location.direction_degrees}°`);
  setText("latest-alarm", location.alarm_hex);
  setText("latest-status", location.status_hex);
  renderFlags(location.flags, byId("latest-flags"));
}

function renderFlags(flags, container) {
  container.replaceChildren();
  if (!flags) return;
  const labels = {
    stale: "Stale GPS time",
    zero_coordinate: "Zero coordinate",
    out_of_order: "Out of order",
    clock_skewed: "Clock skew",
    future_timestamp: "Future timestamp",
    unpositioned: "Not positioned",
  };
  const active = Object.entries(labels).filter(([key]) => flags[key]);
  if (!active.length) {
    const ok = document.createElement("span");
    ok.className = "flag ok";
    ok.textContent = "Quality checks clear";
    container.appendChild(ok);
    return;
  }
  active.forEach(([key, label]) => {
    const item = document.createElement("span");
    item.className = `flag ${key === "future_timestamp" || key === "zero_coordinate" ? "danger" : ""}`;
    item.textContent = label;
    container.appendChild(item);
  });
}

function renderActivity(activity, connections) {
  setText("active-connections", `${connections.active} active`);
  setText("last-frame", formatDate(activity.last_frame_at));
  setText("last-accepted", formatDate(activity.last_accepted_at));
  setText("last-auth", formatDate(activity.last_authentication_at));
  setText("last-heartbeat", formatDate(activity.last_heartbeat_at));
  setText("last-location", formatDate(activity.last_location_at));
}

function renderCounts(counts, connections) {
  setText("count-received", counts.received.toLocaleString());
  setText("count-accepted", counts.accepted.toLocaleString());
  setText("count-rejected", counts.rejected.toLocaleString());
  setText("count-auth", counts.auth_successes.toLocaleString());
  setText("count-heartbeats", counts.heartbeats.toLocaleString());
  setText("count-duplicates", counts.duplicates.toLocaleString());
  setText("count-conflicts", counts.timestamp_conflicts.toLocaleString());
  setText("count-connections", connections.opened_since_start.toLocaleString());
}

function ensureMap() {
  if (state.map) return;
  if (!window.L) throw new Error("The local Leaflet asset did not load");
  state.map = L.map("map", { preferCanvas: true, zoomControl: true, attributionControl: false }).setView([20.5937, 78.9629], 4);
  state.markerLayer = L.layerGroup().addTo(state.map);
  state.warningMarkerLayer = L.layerGroup().addTo(state.map);
}

function toggleWarningDots() {
  state.showWarningDots = byId("warning-dots-toggle").checked;
  if (!state.map || !state.warningMarkerLayer) return;
  const visible = state.map.hasLayer(state.warningMarkerLayer);
  if (state.showWarningDots && !visible) state.warningMarkerLayer.addTo(state.map);
  if (!state.showWarningDots && visible) state.map.removeLayer(state.warningMarkerLayer);
}

function renderMap(locations, trails, mapConfig) {
  ensureMap();
  state.markerLayer.clearLayers();
  state.warningMarkerLayer.clearLayers();
  if (state.routeLayer) state.map.removeLayer(state.routeLayer);
  if (state.tileLayer && state.tileUrl !== mapConfig.tile_url) {
    state.map.removeLayer(state.tileLayer);
    state.tileLayer = null;
    state.tileUrl = "";
  }
  const note = byId("map-note");
  const attribution = byId("map-attribution");
  const mapElement = byId("map");
  if (mapConfig.external_tiles_enabled) {
    if (!state.tileLayer) {
      state.tileLayer = L.tileLayer(mapConfig.tile_url, {
        maxZoom: 19,
        updateWhenIdle: true,
        keepBuffer: 2,
      }).addTo(state.map);
      state.tileUrl = mapConfig.tile_url;
    }
    note.classList.add("hidden");
    attribution.textContent = mapConfig.tile_attribution;
    attribution.href = mapConfig.tile_attribution_url;
    attribution.classList.remove("hidden");
    mapElement.classList.remove("no-basemap");
  } else {
    if (state.tileLayer) {
      state.map.removeLayer(state.tileLayer);
      state.tileLayer = null;
      state.tileUrl = "";
    }
    note.textContent = "Basemap tiles are disabled to avoid disclosing operational coordinates to an external provider. The received trail remains visible; configure an approved provider or self-hosted tiles to add street context.";
    note.classList.remove("hidden");
    attribution.classList.add("hidden");
    mapElement.classList.add("no-basemap");
  }

  const usable = locations.filter((item) => !(item.latitude === 0 && item.longitude === 0));
  const points = usable.map((item) => [item.latitude, item.longitude]);
  state.routeLayer = L.layerGroup().addTo(state.map);
  trails.forEach((trail) => {
    const trailPoints = trail.points.map((item) => [item.latitude, item.longitude]);
    if (trailPoints.length > 1) {
      L.polyline(trailPoints, { color: "#087f67", weight: 4, opacity: 0.82 })
        .addTo(state.routeLayer);
    }
  });
  usable.forEach((item, index) => {
    const warning = Object.values(item.flags).some(Boolean);
    const marker = L.circleMarker([item.latitude, item.longitude], {
      radius: index === 0 ? 7 : 4,
      color: "#ffffff",
      weight: 2,
      fillColor: warning ? "#b76809" : "#087f67",
      fillOpacity: 0.95,
    });
    const popup = document.createElement("div");
    const strong = document.createElement("strong");
    strong.textContent = formatDate(item.gps_time);
    popup.append(strong, document.createElement("br"));
    popup.append(document.createTextNode(`${item.speed_kph.toFixed(1)} km/h · ${item.direction_degrees}°`));
    marker.bindPopup(popup);
    marker.addTo(warning ? state.warningMarkerLayer : state.markerLayer);
  });
  toggleWarningDots();
  if (points.length) state.map.fitBounds(L.latLngBounds(points).pad(0.15), { maxZoom: 16 });
  else state.map.setView([20.5937, 78.9629], 4);
  window.setTimeout(() => state.map.invalidateSize(), 0);
}

function qualityLabels(flags) {
  const labels = [];
  if (flags.stale) labels.push("Stale");
  if (flags.zero_coordinate) labels.push("Zero");
  if (flags.out_of_order) labels.push("Order");
  if (flags.clock_skewed) labels.push("Skew");
  if (flags.unpositioned) labels.push("No fix");
  return labels;
}

function appendCell(row, value) {
  const cell = document.createElement("td");
  cell.textContent = value;
  row.appendChild(cell);
  return cell;
}

function renderTable(locations, totalLocations, pagination) {
  const body = byId("location-rows");
  body.replaceChildren();
  locations.forEach((item) => {
    const row = document.createElement("tr");
    appendCell(row, formatDate(item.gps_time));
    appendCell(row, formatDelay(item.receive_delay_seconds));
    appendCell(row, `${item.latitude.toFixed(6)}, ${item.longitude.toFixed(6)}`);
    appendCell(row, `${item.speed_kph.toFixed(1)} km/h`);
    appendCell(row, `${item.direction_degrees}°`);
    appendCell(row, `${item.alarm_hex} / ${item.status_hex}`);
    const quality = document.createElement("td");
    const wrapper = document.createElement("div");
    wrapper.className = "quality";
    const labels = qualityLabels(item.flags);
    if (!labels.length) labels.push("OK");
    labels.forEach((label) => {
      const flag = document.createElement("span");
      flag.className = `flag ${label === "OK" ? "ok" : ""}`;
      flag.textContent = label;
      wrapper.appendChild(flag);
    });
    quality.appendChild(wrapper);
    row.appendChild(quality);
    body.appendChild(row);
  });
  setText("row-count", `${locations.length} of ${totalLocations.toLocaleString()} locations`);
  setText("page-detail", state.currentBeforeId ? "Showing an older retained-data page" : "Showing the latest matching locations");
  byId("older-page").disabled = !pagination.has_more;
  byId("older-page").dataset.beforeId = pagination.next_before_id || "";
  byId("newer-page").disabled = state.newerCursors.length === 0;
  byId("empty-table").classList.toggle("hidden", locations.length > 0);
}

function toggleCustomRange() {
  const custom = byId("range-filter").value === "custom";
  byId("from-wrap").classList.toggle("hidden", !custom);
  byId("to-wrap").classList.toggle("hidden", !custom);
}

document.addEventListener("DOMContentLoaded", () => {
  const now = new Date();
  byId("to-filter").value = isoForInput(now);
  byId("from-filter").value = isoForInput(new Date(now.getTime() - 6 * 3600000));
  byId("range-filter").addEventListener("change", toggleCustomRange);
  byId("warning-dots-toggle").addEventListener("change", toggleWarningDots);
  byId("apply-filter").addEventListener("click", () => loadDashboard({ reset: true }));
  byId("refresh").addEventListener("click", loadDashboard);
  byId("terminal-filter").addEventListener("change", () => loadDashboard({ reset: true }));
  byId("older-page").addEventListener("click", () => {
    const next = Number(byId("older-page").dataset.beforeId);
    if (!next) return;
    state.newerCursors.push(state.currentBeforeId);
    state.currentBeforeId = next;
    loadDashboard();
  });
  byId("newer-page").addEventListener("click", () => {
    if (!state.newerCursors.length) return;
    state.currentBeforeId = state.newerCursors.pop();
    loadDashboard();
  });
  loadDashboard();
  state.autoRefresh = window.setInterval(loadDashboard, 30000);
});
