"use strict";

const state = {
  map: null,
  tileLayer: null,
  routeLayer: null,
  markerLayer: null,
  warningMarkerLayer: null,
  busMarkers: new Map(),
  busMarkerElements: new Map(),
  historyLabels: [],
  busLabels: new Map(),
  playbackTracks: new Map(),
  playbackTimes: [],
  playbackIndex: 0,
  playbackRangeStart: 0,
  playbackRangeEnd: 0,
  playbackTimer: null,
  playbackViewport: null,
  showWarningDots: false,
  autoRefresh: null,
  terminal: "",
  tileUrl: "",
  loading: false,
  pendingFilterReset: false,
  currentBeforeId: null,
  newerCursors: [],
  logBeforeId: null,
  logEntries: [],
  pingTimes: [],
  pingClock: null,
  statusRows: new Map(),
  statusOrder: "",
  statusSort: "ping",
  statusDescending: true,
  liveMode: true,
  liveMarkers: new Map(),
  liveAutoFit: true,
  fittingMap: false,
  viewportRevision: 0,
  mapData: null,
  mapQueryKey: null,
  lastRefreshFailed: false,
};

const byId = (id) => document.getElementById(id);
const DISPLAY_TIME_ZONE = "Asia/Kolkata";
const LIVE_WINDOW_MS = 60000;
const REFRESH_INTERVAL_MS = 30000;

function selectedTerminalIds() {
  return [...byId("terminal-filter").querySelectorAll('input[type="checkbox"]:checked')]
    .map((checkbox) => checkbox.value)
    .filter(Boolean);
}

function setAllTerminals(checked) {
  byId("terminal-filter").querySelectorAll('input[type="checkbox"]').forEach((checkbox) => {
    checkbox.checked = checked;
  });
  return loadDashboard({ reset: true });
}

function isoForInput(date) {
  const ist = new Date(date.getTime() + 330 * 60000);
  return ist.toISOString().slice(0, 19);
}

function formatDate(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat("en-IN", {
    dateStyle: "medium",
    timeStyle: "medium",
    timeZone: DISPLAY_TIME_ZONE,
  }).format(date) + " IST";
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
  selectedTerminalIds().forEach((terminalId) => params.append("terminal_id", terminalId));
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
    from = new Date(`${byId("from-filter").value}+05:30`);
    to = new Date(`${byId("to-filter").value}+05:30`);
    if (Number.isNaN(from.getTime()) || Number.isNaN(to.getTime())) {
      throw new Error("Choose both a From and To date and time (IST), then apply the range.");
    }
    if (from >= to) throw new Error("The From time must be earlier than the To time.");
    if (to - from > 31 * 86400000) {
      throw new Error("Choose a range of 31 days or less, or use All retained data.");
    }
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
  if (state.loading) {
    if (options.reset) state.pendingFilterReset = true;
    return;
  }
  if (options.reset) {
    state.currentBeforeId = null;
    state.newerCursors = [];
    state.mapQueryKey = null;
  }
  state.loading = true;
  const button = byId("refresh");
  button.disabled = true;
  updateRefreshStatus();
  byId("error-banner").classList.add("hidden");
  const viewportRevision = state.viewportRevision;
  let requestStarted = false;
  try {
    const parameters = queryParameters(state.currentBeforeId);
    requestStarted = true;
    const response = await fetch(`/api/dashboard?${parameters}`, {
      credentials: "same-origin",
      headers: { Accept: "application/json" },
      signal: globalThis.AbortSignal?.timeout?.(15000),
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || `Dashboard request failed (${response.status})`);
    state.lastRefreshFailed = false;
    if (!state.pendingFilterReset) render(payload, viewportRevision !== state.viewportRevision);
  } catch (error) {
    const banner = byId("error-banner");
    banner.textContent = error instanceof Error ? error.message : "Dashboard request failed";
    banner.classList.remove("hidden");
    state.lastRefreshFailed = true;
    if (requestStarted) setServerState(false, "Unavailable");
  } finally {
    button.disabled = false;
    state.loading = false;
    updateRefreshStatus();
    if (state.pendingFilterReset) {
      state.pendingFilterReset = false;
      loadDashboard({ reset: true });
    }
  }
}

function updateRefreshStatus() {
  const message = state.loading ? "Updating…"
    : state.lastRefreshFailed ? "Refresh failed · use Refresh now to retry"
    : !byId("auto-refresh-toggle").checked ? "Auto-refresh paused"
    : !state.liveMode ? "Bus status refreshes every 30s; playback stays fixed"
    : "Auto-refresh every 30s";
  setText("refresh-status", message);
}

function autoRefreshDashboard() {
  if (byId("auto-refresh-toggle").checked) return loadDashboard();
}

async function loadLogs(options = {}) {
  if (options.reset) {
    state.logBeforeId = null;
    state.logEntries = [];
  }
  const params = new URLSearchParams({
    status: byId("log-status-filter").value,
    limit: byId("log-limit-filter").value,
  });
  selectedTerminalIds().forEach((terminalId) => params.append("terminal_id", terminalId));
  if (state.logBeforeId) params.set("before_id", String(state.logBeforeId));
  const errorBanner = byId("log-error");
  errorBanner.classList.add("hidden");
  try {
    const response = await fetch(`/api/logs?${params}`, {
      credentials: "same-origin",
      headers: { Accept: "application/json" },
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || `Log request failed (${response.status})`);
    state.logEntries.push(...payload.entries);
    state.logBeforeId = payload.pagination.next_before_id;
    byId("older-logs").disabled = !payload.pagination.has_older;
    byId("log-lines").textContent = state.logEntries.length
      ? state.logEntries.map((entry) => JSON.stringify(entry)).join("\n")
      : "No ingestion events match these filters.";
    setText("log-detail", `${state.logEntries.length} sanitized event${state.logEntries.length === 1 ? "" : "s"} shown · dashboard terminal filter applied`);
  } catch (error) {
    errorBanner.textContent = error instanceof Error ? error.message : "Log request failed";
    errorBanner.classList.remove("hidden");
  }
}

function openLogViewer() {
  byId("advanced-menu").open = false;
  const dialog = byId("log-viewer");
  if (!dialog.open) dialog.showModal();
  loadLogs({ reset: true });
}

function render(data, preserveZoom = false) {
  byId("preview-banner").hidden = data.preview !== true;
  setServerState(data.server.ready, data.server.ready ? "Server ready" : "Server not ready");
  setText("updated-label", `Updated ${formatDate(data.generated_at)}`);
  const selectedTerminals = data.filters.terminal_ids
    || (data.filters.terminal_id ? [data.filters.terminal_id] : []);
  updateTerminals(data.terminals, selectedTerminals);
  setText("filter-context", data.filters.scope === "all"
    ? "Map & history · All retained data"
    : `Map & history · ${formatDate(data.filters.from)} – ${formatDate(data.filters.to)}`);
  renderLatest(data.latest_valid_location, data.latest_observed_location, data.thresholds);
  renderActivity(data.device_activity, data.connections);
  renderCounts(data.counts, data.connections);
  renderDecodedObuData(data.latest_valid_location, data.device_details, data.message_breakdown);
  renderBusStatus(data.bus_status, data.terminals, data.generated_at);
  const mapKey = JSON.stringify([
    selectedTerminals, byId("range-filter").value, state.currentBeforeId,
    byId("range-filter").value === "custom"
      ? [byId("from-filter").value, byId("to-filter").value] : null,
  ]);
  if (state.mapQueryKey !== mapKey) state.playbackViewport = null;
  state.mapData = [data.locations, data.trails, data.map, selectedTerminals, data.terminals];
  if (state.liveMode || state.mapQueryKey !== mapKey) {
    renderMap(...state.mapData, preserveZoom || state.mapQueryKey === mapKey, state.mapQueryKey === mapKey);
  }
  state.mapQueryKey = mapKey;
  renderTable(data.locations, data.counts.locations, data.pagination);
}

function pingNowMs() {
  return state.pingClock
    ? state.pingClock.serverMs + performance.now() - state.pingClock.loadedAt : NaN;
}

function isLivePing(ping, nowMs) {
  const receivedMs = ping?.received_at ? Date.parse(ping.received_at) : NaN;
  const age = nowMs - receivedMs;
  return Number.isFinite(age) && age >= 0 && age <= LIVE_WINDOW_MS;
}

function hasValidPosition(location) {
  return Boolean(location?.positioned && !location.flags?.zero_coordinate
    && Number.isFinite(location.latitude) && Math.abs(location.latitude) <= 90
    && Number.isFinite(location.longitude) && Math.abs(location.longitude) <= 180
    && !(location.latitude === 0 && location.longitude === 0));
}

function compareBusStatuses(first, second, nowMs, labels) {
  const timestamp = (value) => value ? Date.parse(value) : NaN;
  const key = (status) => {
    if (state.statusSort === "bus") return Number(labels.get(status.terminal_id)?.slice(4));
    if (state.statusSort === "terminal") return status.terminal_id;
    if (state.statusSort === "gps") return timestamp(status.latest_location?.gps_time);
    if (state.statusSort === "live") return Number(isLivePing(status.last_ping, nowMs));
    return timestamp(status.last_ping?.received_at);
  };
  const a = key(first);
  const b = key(second);
  const missingA = typeof a === "number" && !Number.isFinite(a);
  const missingB = typeof b === "number" && !Number.isFinite(b);
  if (missingA !== missingB) return missingA ? 1 : -1;
  const comparison = a < b ? -1 : a > b ? 1 : 0;
  return comparison * (state.statusDescending ? -1 : 1)
    || first.terminal_id.localeCompare(second.terminal_id);
}

function updateBusStates(nowMs) {
  const labels = state.busLabels;
  const entries = [...state.statusRows.values()];
  entries.forEach(({ status, dot }) => {
    const live = isLivePing(status.last_ping, nowMs);
    dot.className = `bus-live-dot ${live ? "live" : "not-live"}`;
    dot.ariaLabel = live ? "Live" : "Not live";
    dot.title = `${dot.ariaLabel}: retained ping activity, not proof of authentication or a fresh fix`;
  });
  entries.sort((a, b) => compareBusStatuses(a.status, b.status, nowMs, labels));
  const order = entries.map(({ status }) => status.terminal_id).join("|");
  if (order !== state.statusOrder) {
    entries.forEach(({ row }) => byId("bus-status-rows").appendChild(row));
    state.statusOrder = order;
  }
  state.liveMarkers.forEach(({ element, status }) => {
    const live = isLivePing(status.last_ping, nowMs);
    element.className = `bus-location-label ${live ? "live" : "not-live"}`;
    element.textContent = `${labels.get(status.terminal_id) || "Bus"} · ${live ? "Live" : "Not live"}`;
    element.title = `Retained ping ${formatPingAge(status.last_ping?.received_at, nowMs)}; `
      + `location GPS ${formatDate(status.latest_location.gps_time)}; `
      + `location received ${formatDate(status.latest_location.received_at)}. `
      + `GPS warnings: ${qualityLabels(status.latest_location.flags || {}).join(", ") || "none"}. `
      + "Ping activity is not proof of authentication or a fresh fix.";
  });
  const historicalLabels = [
    ...state.historyLabels,
    ...[...state.busMarkerElements].map(([terminalId, element]) =>
      ({ terminalId, element, baseClass: "bus-marker" })),
  ];
  historicalLabels.forEach(({ terminalId, element, baseClass }) => {
    const status = state.statusRows.get(terminalId)?.status;
    const live = isLivePing(status?.last_ping, nowMs);
    element.className = `${baseClass} ${live ? "live" : "not-live"}`;
    element.title = `Historical playback position; current retained ping is ${live ? "Live" : "Not live"}. `
      + "Not proof of authentication or a fresh fix.";
  });
}

function formatPingAge(value, nowMs) {
  const receivedMs = value ? Date.parse(value) : NaN;
  if (!Number.isFinite(receivedMs) || !Number.isFinite(nowMs)) return "Unknown age";
  const delta = nowMs - receivedMs;
  const seconds = Math.floor(Math.abs(delta) / 1000);
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor(seconds % 86400 / 3600);
  const minutes = Math.floor(seconds % 3600 / 60);
  const duration = `${days ? `${days}d` : ""}${days || hours ? `${hours}h` : ""}${days || hours || minutes ? `${minutes}m` : ""}${seconds % 60}s`;
  return delta < 0 ? `in ${duration} (clock ahead)` : `${duration} ago`;
}

function updatePingAges() {
  if (!state.pingClock) return;
  const nowMs = pingNowMs();
  state.pingTimes.forEach((element) => {
    element.textContent = `${formatDate(element.dateTime)} (${formatPingAge(element.dateTime, nowMs)})`;
  });
  updateBusStates(nowMs);
}

function renderBusStatus(statuses, terminals, generatedAt) {
  const body = byId("bus-status-rows");
  body.replaceChildren();
  state.pingTimes = [];
  state.statusRows.clear();
  state.statusOrder = "";
  state.pingClock = { serverMs: Date.parse(generatedAt), loadedAt: performance.now() };
  const labels = assignBusLabels(terminals);
  state.busLabels = labels;
  const byTerminal = new Map(statuses.map((status) => [status.terminal_id, status]));
  labels.forEach((label, terminalId) => {
    const status = byTerminal.get(terminalId);
    if (!status) return;
    const row = document.createElement("tr");
    const busCell = appendCell(row, label);
    const dot = document.createElement("span");
    dot.role = "img";
    busCell.appendChild(dot);
    appendCell(row, terminalId);
    const ping = status.last_ping;
    const location = status.latest_location;
    row.className = ping && !ping.accepted ? "bus-row--rejected"
      : location && Object.values(location.flags || {}).some(Boolean) ? "bus-row--warning"
      : "bus-row--normal";
    const pingCell = appendCell(row, "");
    if (ping?.received_at) {
      const time = document.createElement("time");
      time.dateTime = ping.received_at;
      pingCell.appendChild(time);
      state.pingTimes.push(time);
    } else {
      pingCell.textContent = "No ping received";
    }
    const positioned = hasValidPosition(location);
    appendCell(row, positioned
      ? `${location.latitude.toFixed(6)}, ${location.longitude.toFixed(6)}`
      : location ? "No valid fix in latest report" : "No location received");
    appendCell(row, location ? formatDate(location.gps_time) : "Not available");
    const details = [];
    if (ping) {
      details.push(`Last frame ${ping.message_id || "unknown"}: ${ping.accepted ? "accepted" : "rejected"}`);
      if (!ping.accepted && ping.error_code) details.push(ping.error_code);
    }
    if (location) {
      details.push(`Location received ${formatDate(location.received_at)}`);
      details.push(`${displayNumber(location.speed_kph, 1, " km/h")} (reported)`);
      details.push(`Ignition ${location.acc_on ? "on" : "off"}`);
      const flags = qualityLabels(location.flags);
      if (location.flags.future_timestamp) flags.push("Future GPS time");
      if (flags.length) details.push(`GPS warnings: ${flags.join(", ")}`);
      if (location.alarm) details.push(`Alarm ${location.alarm_hex}`);
    }
    appendCell(row, details.join(" · ") || "No activity details").className = "bus-status-details";
    state.statusRows.set(terminalId, { row, status, dot });
    body.appendChild(row);
  });
  state.statusOrder = [...state.statusRows.keys()].join("|");
  setText("bus-status-count", `${body.children.length} bus${body.children.length === 1 ? "" : "es"}`);
  byId("empty-bus-status").classList.toggle("hidden", body.children.length > 0);
  updatePingAges();
}

function setServerState(ready, label) {
  const indicator = byId("server-indicator");
  indicator.className = `status-dot ${ready ? "good" : "bad"}`;
  setText("server-label", label);
}

function updateTerminals(terminals, selected) {
  const container = byId("terminal-filter");
  const labels = assignBusLabels(terminals);
  const signature = [...labels.keys()].join("|");
  if (container.dataset.signature !== signature) {
    container.replaceChildren();
    labels.forEach((busLabel, terminalId) => {
      const label = document.createElement("label");
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.value = terminalId;
      const text = document.createElement("span");
      text.textContent = `${busLabel} · ${terminalId}`;
      label.append(checkbox, text);
      container.appendChild(label);
    });
    container.dataset.signature = signature;
  }
  const selectedSet = new Set(selected);
  container.querySelectorAll('input[type="checkbox"]').forEach((checkbox) => {
    checkbox.checked = selectedSet.has(checkbox.value);
  });
  setText("selection-summary", selectedSet.size
    ? `${selectedSet.size} of ${labels.size} selected`
    : `All ${labels.size} buses`);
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

function displayNumber(value, digits = 1, suffix = "") {
  return Number.isFinite(value) ? `${Number(value).toFixed(digits)}${suffix}` : "Not reported";
}

function appendDetail(list, label, value) {
  const wrapper = document.createElement("div");
  const term = document.createElement("dt");
  const description = document.createElement("dd");
  term.textContent = label;
  description.textContent = value ?? "Not reported";
  wrapper.append(term, description);
  list.appendChild(wrapper);
}

function renderDecodedObuData(location, devices, messages) {
  const telemetry = byId("telemetry-details");
  telemetry.replaceChildren();
  if (location) {
    appendDetail(telemetry, "Terminal ID", location.terminal_id);
    appendDetail(telemetry, "Body-clock UTC offset", location.gps_timezone_configured
      ? `${location.gps_utc_offset_minutes} minutes (configured; dashboard only)`
      : "0 minutes (legacy UTC assumption; not verified)");
    appendDetail(telemetry, "Route number", location.route_number || "Unavailable from OBU");
    appendDetail(telemetry, "Altitude", displayNumber(location.altitude_m, 0, " m"));
    appendDetail(telemetry, "Ignition / ACC", location.acc_on ? "On" : "Off");
    appendDetail(telemetry, "Position fix", location.positioned ? "Positioned" : "Not positioned");
    appendDetail(telemetry, "Mileage", displayNumber(location.mileage_km, 1, " km"));
    appendDetail(telemetry, "Recorder speed", displayNumber(location.recorder_speed_kph, 1, " km/h"));
    appendDetail(telemetry, "Satellites", Number.isFinite(location.satellite_count) ? String(location.satellite_count) : "Not reported");
    appendDetail(telemetry, "Wireless signal", Number.isFinite(location.signal_strength) ? String(location.signal_strength) : "Not reported");
    appendDetail(telemetry, "Supply voltage", displayNumber(location.supply_voltage_v, 1, location.supply_voltage_inferred ? " V (inferred)" : " V"));
    appendDetail(telemetry, "Vehicle-signal bits", Number.isInteger(location.extended_vehicle_signals) ? `0x${location.extended_vehicle_signals.toString(16).toUpperCase().padStart(8, "0")}` : "Not reported");
    appendDetail(telemetry, "Active alarm bits", location.alarm_active_bits.length ? location.alarm_active_bits.join(", ") : "None");
    appendDetail(telemetry, "Active status bits", location.status_active_bits.length ? location.status_active_bits.join(", ") : "None");
    appendDetail(telemetry, "Location extensions", location.location_extensions.map((item) => `${item.id} ${item.name} (${item.bytes}B)`).join(", ") || "None");
  } else {
    appendDetail(telemetry, "Latest telemetry", "No location report available");
  }

  const deviceContainer = byId("device-details");
  deviceContainer.replaceChildren();
  devices.forEach((device) => {
    const block = document.createElement("section");
    block.className = "device-block";
    const heading = document.createElement("h4");
    heading.textContent = device.terminal_id;
    block.appendChild(heading);
    const list = document.createElement("dl");
    list.className = "detail-list compact";
    const registration = device.registration;
    appendDetail(list, "Manufacturer", registration?.manufacturer || "Not provided");
    appendDetail(list, "Model", registration?.terminal_model || "Not provided");
    appendDetail(list, "Hardware ID", registration?.terminal_hardware_id || "Not provided");
    appendDetail(list, "Plate", registration?.plate || "Not provided");
    appendDetail(list, "Province / city", registration ? `${registration.province} / ${registration.city}` : "Not provided");
    appendDetail(list, "Registration received", registration ? formatDate(registration.received_at) : "Not available");
    appendDetail(list, "Vendor ES", device.vendor_status ? `${device.vendor_status.es} (meaning unverified)` : "Not reported");
    appendDetail(list, "Vendor time window", device.time_window ? `${formatDate(device.time_window.window_start)} – ${formatDate(device.time_window.window_end)}` : "Not reported");
    appendDetail(list, "Vendor counters", device.time_window ? `${device.time_window.counters.join(", ")} (meaning unverified)` : "Not reported");
    appendDetail(list, "Undecoded extensions", device.unknown_location_extensions.map((item) => `${item.id} (${item.bytes}B)`).join(", ") || "None");
    block.appendChild(list);
    deviceContainer.appendChild(block);
  });
  if (!devices.length) deviceContainer.textContent = "No device metadata available.";

  const messageContainer = byId("message-breakdown");
  messageContainer.replaceChildren();
  messages.forEach((message) => {
    const item = document.createElement("div");
    const title = document.createElement("strong");
    const detail = document.createElement("span");
    title.textContent = `${message.message_id} · ${message.name.replaceAll("_", " ")}`;
    detail.textContent = `${message.received.toLocaleString()} received · ${message.accepted.toLocaleString()} accepted · ${message.rejected.toLocaleString()} rejected · latest ${formatDate(message.latest_received_at)}`;
    item.append(title, detail);
    messageContainer.appendChild(item);
  });
  if (!messages.length) messageContainer.textContent = "No messages match this time window.";
}

function ensureMap() {
  if (state.map) return;
  if (!window.L) throw new Error("The local Leaflet asset did not load");
  state.map = L.map("map", {
    preferCanvas: true, zoomControl: true, attributionControl: false, zoomAnimation: false,
  }).setView([20.5937, 78.9629], 4);
  state.markerLayer = L.layerGroup().addTo(state.map);
  state.warningMarkerLayer = L.layerGroup().addTo(state.map);
  const pauseFit = () => {
    if (state.fittingMap) return;
    state.viewportRevision += 1;
    if (!state.liveMode) return;
    state.liveAutoFit = false;
    updateMapMode();
  };
  state.map.on("dragstart zoomstart", pauseFit);
}

function updateMapMode() {
  byId("live-mode").ariaPressed = String(state.liveMode);
  byId("playback-mode").ariaPressed = String(!state.liveMode);
  byId("live-mode").classList.toggle("secondary", !state.liveMode);
  byId("playback-mode").classList.toggle("secondary", state.liveMode);
  setText("map-mode-status", state.liveMode
    ? `Live mode · latest received positions · ${state.liveAutoFit ? "Playback-range view" : "manual view; click Live to restore Playback range"}`
    : "Playback mode · historical positions frozen for playback; click Live to return");
}

function setMapMode(live) {
  state.viewportRevision += 1;
  state.liveMode = live;
  stopPlayback();
  if (live) {
    state.liveAutoFit = true;
  }
  updateMapMode();
  if (state.mapData) {
    renderMap(...state.mapData, true, true);
    restorePlaybackViewport();
  }
}

function renderLivePositions() {
  const statuses = [...state.statusRows.values()].map(({ status }) => status);
  const usable = statuses.filter((status) => hasValidPosition(status.latest_location));
  const terminalIds = new Set(usable.map((status) => status.terminal_id));
  state.liveMarkers.forEach(({ marker }, terminalId) => {
    if (!terminalIds.has(terminalId)) {
      state.map.removeLayer(marker);
      state.liveMarkers.delete(terminalId);
    }
  });
  usable.forEach((status) => {
    const location = status.latest_location;
    const position = [location.latitude, location.longitude];
    const existing = state.liveMarkers.get(status.terminal_id);
    if (existing) {
      const previous = existing.status.latest_location;
      if (previous.latitude !== location.latitude || previous.longitude !== location.longitude) {
        existing.marker.setLatLng(position);
      }
      existing.status = status;
      return;
    }
    const element = document.createElement("span");
    const marker = L.marker(position, {
      zIndexOffset: 1000,
      icon: L.divIcon({
        className: "bus-location-label-wrap", html: element,
        iconSize: [110, 26], iconAnchor: [55, 13],
      }),
    }).addTo(state.map);
    state.liveMarkers.set(status.terminal_id, { marker, element, status });
  });
  updateBusStates(pingNowMs());
  setText("live-position-note", `${usable.length} of ${statuses.length} buses have a valid latest reported position. `
    + "Missing, zero or unpositioned latest reports have no marker. Green means retained activity within 60 seconds, not a fresh GPS fix.");
}

function toggleWarningDots() {
  state.showWarningDots = byId("warning-dots-toggle").checked;
  if (!state.map || !state.warningMarkerLayer) return;
  const visible = state.map.hasLayer(state.warningMarkerLayer);
  if (state.showWarningDots && !visible) state.warningMarkerLayer.addTo(state.map);
  if (!state.showWarningDots && visible) state.map.removeLayer(state.warningMarkerLayer);
}

function renderMap(locations, trails, mapConfig, selectedTerminals, terminals, preserveZoom = false, preserveRange = false) {
  ensureMap();
  stopPlayback();
  state.busMarkers.forEach((marker) => state.map.removeLayer(marker));
  state.busMarkers.clear();
  state.busMarkerElements.clear();
  state.historyLabels = [];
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
  state.busLabels = assignBusLabels(terminals);
  updateMapMode();
  byId("live-position-note").classList.toggle("hidden", !state.liveMode);
  if (state.liveMode) {
    setText("route-availability", "Latest accepted location report per selected bus; no inferred positions");
    preparePlayback(trails, selectedTerminals, preserveRange);
    clearPlaybackFacts();
    renderLivePositions();
    if (!preserveZoom) fitPlaybackRange();
    window.setTimeout(() => state.map.invalidateSize(), 0);
    return;
  }
  state.liveMarkers.forEach(({ marker }) => state.map.removeLayer(marker));
  state.liveMarkers.clear();
  state.routeLayer = L.layerGroup().addTo(state.map);
  const routeNumbers = [...new Set(trails.map((trail) => trail.route_number).filter(Boolean))];
  setText("route-availability", routeNumbers.length ? `Routes from OBU: ${routeNumbers.join(", ")}` : "Route unavailable from OBU");
  trails.forEach((trail) => {
    const trailPoints = trail.points.map((item) => [item.latitude, item.longitude]);
    if (trailPoints.length > 1) {
      trail.points.slice(1).forEach((point, index) => {
        const previous = trail.points[index];
        L.polyline(
          [[previous.latitude, previous.longitude], [point.latitude, point.longitude]],
          { color: speedColor(point.speed_kph), weight: 5, opacity: 0.88 },
        ).addTo(state.routeLayer);
      });
      if (trail.route_number) {
        const label = document.createElement("span");
        label.className = "route-label";
        label.textContent = `Route ${trail.route_number}`;
        L.marker(trailPoints[Math.floor(trailPoints.length / 2)], {
          interactive: false,
          icon: L.divIcon({ className: "route-label-wrap", html: label }),
        }).addTo(state.routeLayer);
      }
    }
  });
  preparePlayback(trails, selectedTerminals, preserveRange);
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
    const busLabel = state.busLabels.get(item.terminal_id);
    strong.textContent = `${busLabel || "Bus"} · ${formatDate(item.gps_time)}`;
    popup.append(strong, document.createElement("br"));
    popup.append(document.createTextNode(`${item.speed_kph.toFixed(1)} km/h · ${item.direction_degrees}°`));
    if (item.route_number) {
      popup.append(document.createElement("br"), document.createTextNode(`Route ${item.route_number}`));
    }
    marker.bindPopup(popup);
    marker.addTo(warning ? state.warningMarkerLayer : state.markerLayer);
  });
  latestLocationByTerminal(usable).forEach((item, terminalId) => {
    const label = document.createElement("span");
    label.className = "bus-location-label";
    label.textContent = `${state.busLabels.get(terminalId) || "Bus"} · latest`;
    state.historyLabels.push({ terminalId, element: label, baseClass: "bus-location-label" });
    L.marker([item.latitude, item.longitude], {
      zIndexOffset: 900,
      icon: L.divIcon({
        className: "bus-location-label-wrap",
        html: label,
        iconSize: [100, 26],
        iconAnchor: [50, 13],
      }),
    }).addTo(state.markerLayer);
  });
  toggleWarningDots();
  updateBusStates(pingNowMs());
  if (!preserveZoom) fitPlaybackRange();
  window.setTimeout(() => state.map.invalidateSize(), 0);
}

function assignBusLabels(locations) {
  const terminalIds = [...new Set(
    locations
      .map((item) => typeof item === "string" ? item : item.terminal_id)
      .filter(Boolean),
  )].sort();
  return new Map(terminalIds.map((terminalId, index) => [
    terminalId,
    `Bus ${index + 1}`,
  ]));
}

function latestLocationByTerminal(locations) {
  const latest = new Map();
  locations.forEach((item) => {
    const current = latest.get(item.terminal_id);
    if (!current || new Date(item.received_at) > new Date(current.received_at)) {
      latest.set(item.terminal_id, item);
    }
  });
  return latest;
}

function speedColor(speedKph) {
  if (!Number.isFinite(speedKph) || speedKph < 1) return "#68756f";
  if (speedKph < 20) return "#2767a8";
  if (speedKph < 40) return "#087f67";
  return "#c45316";
}

function buildPlaybackTracks(trails, selectedTerminals) {
  const selected = new Set(selectedTerminals);
  const tracks = new Map();
  trails.forEach((trail) => {
    if (selected.size && !selected.has(trail.terminal_id)) return;
    if (!tracks.has(trail.terminal_id)) tracks.set(trail.terminal_id, []);
    const segment = trail.points
      .map((point) => ({
        ...point,
        terminal_id: trail.terminal_id,
        route_number: point.route_number || trail.route_number,
      }))
      .sort((first, second) => new Date(first.gps_time) - new Date(second.gps_time));
    if (segment.length) tracks.get(trail.terminal_id).push(segment);
  });
  tracks.forEach((segments) => {
    segments.sort((first, second) =>
      new Date(first[0].gps_time) - new Date(second[0].gps_time));
  });
  return tracks;
}

function buildPlaybackTimes(tracks) {
  return [...new Set(
    [...tracks.values()].flatMap((segments) =>
      segments.flatMap((points) =>
        points.map((point) => new Date(point.gps_time).getTime()).filter(Number.isFinite))),
  )].sort((first, second) => first - second);
}

function playbackPointsInRange(tracks, times, startIndex, endIndex) {
  const startTime = times[startIndex];
  const endTime = times[endIndex];
  if (!Number.isFinite(startTime) || !Number.isFinite(endTime) || startTime > endTime) return [];
  return [...tracks.values()].flatMap((segments) =>
    segments.flatMap((points) => points.filter((point) => {
      const time = new Date(point.gps_time).getTime();
      return Number.isFinite(time)
        && time >= startTime
        && time <= endTime
        && Number.isFinite(point.latitude)
        && Number.isFinite(point.longitude)
        && !(point.latitude === 0 && point.longitude === 0);
    })));
}

function fitPlaybackRange() {
  if (!state.map) return;
  let points = playbackPointsInRange(
    state.playbackTracks,
    state.playbackTimes,
    state.playbackRangeStart,
    state.playbackRangeEnd,
  ).map((point) => [point.latitude, point.longitude]);
  const hasHistory = points.length > 0;
  if (!points.length) {
    points = [...state.statusRows.values()]
      .map(({ status }) => status.latest_location)
      .filter(hasValidPosition)
      .map((location) => [location.latitude, location.longitude]);
  }
  state.fittingMap = true;
  try {
    state.map.invalidateSize({ pan: false });
    // Use Leaflet's identical projected center and effective zoom in both modes.
    const options = { maxZoom: 16, animate: false, reset: true };
    if (points.length) state.map.fitBounds(L.latLngBounds(points).pad(0.05), options);
    else state.map.setView([20.5937, 78.9629], 4, options);
    state.map.invalidateSize({ pan: false });
    state.playbackViewport = { center: state.map.getCenter(), zoom: state.map.getZoom(), hasHistory };
  } finally {
    state.fittingMap = false;
  }
}

function restorePlaybackViewport() {
  if (!state.playbackViewport) {
    fitPlaybackRange();
    return;
  }
  state.fittingMap = true;
  try {
    const { center, zoom } = state.playbackViewport;
    state.map.setView(center, zoom, { animate: false, reset: true });
  } finally {
    state.fittingMap = false;
  }
}

function positionWithinSegment(points, timeMs) {
  if (!points.length || timeMs < new Date(points[0].gps_time).getTime()) return null;
  const last = points[points.length - 1];
  if (timeMs >= new Date(last.gps_time).getTime()) return { ...last };
  for (let index = 1; index < points.length; index += 1) {
    const upper = points[index];
    const upperTime = new Date(upper.gps_time).getTime();
    if (timeMs > upperTime) continue;
    if (timeMs === upperTime) return { ...upper };
    const lower = points[index - 1];
    const lowerTime = new Date(lower.gps_time).getTime();
    const ratio = upperTime === lowerTime ? 0 : (timeMs - lowerTime) / (upperTime - lowerTime);
    return {
      ...lower,
      gps_time: new Date(timeMs).toISOString(),
      latitude: lower.latitude + (upper.latitude - lower.latitude) * ratio,
      longitude: lower.longitude + (upper.longitude - lower.longitude) * ratio,
    };
  }
  return { ...last };
}

function positionAtTime(segments, timeMs) {
  let latest = null;
  for (const points of segments) {
    const startTime = new Date(points[0].gps_time).getTime();
    if (timeMs < startTime) break;
    const endTime = new Date(points[points.length - 1].gps_time).getTime();
    if (timeMs <= endTime) return positionWithinSegment(points, timeMs);
    latest = { ...points[points.length - 1] };
  }
  return latest;
}

function positionsForPlaybackTime(tracks, timeMs) {
  const positions = new Map();
  tracks.forEach((segments, terminalId) => {
    const point = positionAtTime(segments, timeMs);
    if (point) positions.set(terminalId, point);
  });
  return positions;
}

function timelineTickTimes(times, startIndex, endIndex, maximumTicks = 5) {
  if (!times.length || endIndex < startIndex) return [];
  const count = Math.min(maximumTicks, endIndex - startIndex + 1);
  if (count === 1) return [times[startIndex]];
  return [...new Set(Array.from({ length: count }, (_unused, index) => {
    const ratio = index / (count - 1);
    return times[Math.round(startIndex + (endIndex - startIndex) * ratio)];
  }))];
}

function clampPlaybackRange(startIndex, endIndex, changed, maximumIndex) {
  let start = Math.max(0, Math.min(maximumIndex, startIndex));
  let end = Math.max(0, Math.min(maximumIndex, endIndex));
  if (start > end && changed === "start") end = start;
  if (start > end && changed === "end") start = end;
  return { start, end };
}

function preparePlayback(trails, selectedTerminals, preserveRange = false) {
  const previousTimes = preserveRange ? [
    state.playbackTimes[state.playbackRangeStart],
    state.playbackTimes[state.playbackRangeEnd],
    state.playbackTimes[state.playbackIndex],
  ] : [];
  state.playbackTracks = buildPlaybackTracks(trails, selectedTerminals);
  state.playbackTimes = buildPlaybackTimes(state.playbackTracks);
  if (state.playbackViewport && !state.playbackViewport.hasHistory && state.playbackTimes.length) {
    state.playbackViewport = null;
  }
  state.playbackIndex = 0;
  state.playbackRangeStart = 0;
  state.playbackRangeEnd = Math.max(0, state.playbackTimes.length - 1);
  if (previousTimes.every(Number.isFinite) && previousTimes.length && state.playbackTimes.length) {
    const atOrAfter = (time) => {
      const index = state.playbackTimes.findIndex((value) => value >= time);
      return index < 0 ? state.playbackTimes.length - 1 : index;
    };
    state.playbackRangeStart = atOrAfter(previousTimes[0]);
    const afterEnd = state.playbackTimes.findIndex((value) => value > previousTimes[1]);
    state.playbackRangeEnd = Math.max(
      state.playbackRangeStart, afterEnd < 0 ? state.playbackTimes.length - 1 : afterEnd - 1,
    );
    state.playbackIndex = Math.max(state.playbackRangeStart,
      Math.min(state.playbackRangeEnd, atOrAfter(previousTimes[2])));
  }
  const progress = byId("route-progress");
  const rangeStart = byId("playback-range-start");
  const rangeEnd = byId("playback-range-end");
  [progress, rangeStart, rangeEnd].forEach((control) => {
    control.min = "0";
    control.max = String(Math.max(0, state.playbackTimes.length - 1));
  });
  progress.min = String(state.playbackRangeStart);
  progress.max = String(state.playbackRangeEnd);
  progress.value = String(state.playbackIndex);
  rangeStart.value = String(state.playbackRangeStart);
  rangeEnd.value = String(state.playbackRangeEnd);
  const disabled = state.playbackTimes.length < 2;
  progress.disabled = disabled;
  rangeStart.disabled = disabled;
  rangeEnd.disabled = disabled;
  byId("play-route").disabled = disabled || state.playbackRangeStart >= state.playbackRangeEnd;
  byId("reset-playback-range").disabled = disabled;
  byId("fit-map").disabled = !state.playbackTimes.length
    && ![...state.statusRows.values()].some(({ status }) => hasValidPosition(status.latest_location));
  setText("playback-hint", !state.playbackTimes.length
    ? "No positioned fixes in this history page. Try a different time window or bus."
    : state.playbackTimes.length === 1
      ? "One positioned fix is available. At least two times are needed to replay."
      : "Drag the start and end handles to choose a range. All selected buses replay together.");
  renderTimelineLabels();
  if (state.playbackTimes.length && !state.liveMode) renderPlaybackFrame(state.playbackIndex);
  else clearPlaybackFacts();
}

function renderPlaybackFrame(index) {
  const timeMs = state.playbackTimes[index];
  if (!Number.isFinite(timeMs)) return;
  state.playbackIndex = index;
  byId("route-progress").value = String(index);
  byId("route-progress").ariaValueText = formatDate(new Date(timeMs).toISOString());
  const positions = positionsForPlaybackTime(state.playbackTracks, timeMs);
  state.busMarkers.forEach((marker, terminalId) => {
    if (!positions.has(terminalId)) {
      state.map.removeLayer(marker);
      state.busMarkers.delete(terminalId);
      state.busMarkerElements.delete(terminalId);
    }
  });
  positions.forEach((point, terminalId) => {
    const position = [point.latitude, point.longitude];
    const existing = state.busMarkers.get(terminalId);
    if (existing) {
      existing.setLatLng(position);
      return;
    }
    const bus = document.createElement("span");
    bus.className = "bus-marker";
    bus.textContent = state.busLabels.get(terminalId) || "BUS";
    const marker = L.marker(position, {
      zIndexOffset: 1000,
      icon: L.divIcon({ className: "bus-marker-wrap", html: bus, iconSize: [38, 30], iconAnchor: [19, 15] }),
    }).addTo(state.map);
    state.busMarkers.set(terminalId, marker);
    state.busMarkerElements.set(terminalId, bus);
  });
  updateBusStates(pingNowMs());
  renderPlaybackFacts(positions, timeMs);
}

function renderPlaybackFacts(positions, timeMs) {
  const points = [...positions.entries()].sort(([first], [second]) => first.localeCompare(second));
  const labelled = (formatter) => points
    .map(([terminalId, point]) => `${state.busLabels.get(terminalId) || "Bus"} ${formatter(point)}`)
    .join(" · ");
  setText("playback-terminal", points.length
    ? points.map(([terminalId]) => `${state.busLabels.get(terminalId) || "Bus"} · ${terminalId}`).join(" · ")
    : "—");
  setText("playback-gps-time", formatDate(new Date(timeMs).toISOString()));
  setText("playback-received-time", labelled((point) => formatDate(point.received_at)) || "—");
  setText("playback-speed", labelled((point) => Number.isFinite(point.speed_kph)
    ? `${point.speed_kph.toFixed(1)} km/h`
    : "unavailable") || "—");
  setText("playback-direction", labelled((point) => Number.isFinite(point.direction_degrees)
    ? `${point.direction_degrees}°`
    : "unavailable") || "—");
  setText("playback-route", labelled((point) => point.route_number || "route unavailable") || "—");
  setText("playback-coordinates", labelled((point) =>
    `${point.latitude.toFixed(6)}, ${point.longitude.toFixed(6)}`) || "—");
}

function formatTimelineTick(timeMs, spanMs) {
  const options = spanMs >= 86400000
    ? { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }
    : { hour: "2-digit", minute: "2-digit", second: "2-digit" };
  return new Intl.DateTimeFormat("en-IN", {
    ...options, timeZone: DISPLAY_TIME_ZONE,
  }).format(new Date(timeMs)) + " IST";
}

function renderTimelineLabels() {
  const container = byId("playback-timeline-labels");
  container.replaceChildren();
  [["playback-start-label", "playback-range-start", state.playbackRangeStart],
    ["playback-end-label", "playback-range-end", state.playbackRangeEnd]].forEach(([labelId, controlId, index]) => {
    const timeMs = state.playbackTimes[index];
    const label = Number.isFinite(timeMs) ? formatDate(new Date(timeMs).toISOString()) : "No fixes";
    setText(labelId, label);
    byId(controlId).ariaValueText = label;
  });
  const ticks = timelineTickTimes(
    state.playbackTimes,
    state.playbackRangeStart,
    state.playbackRangeEnd,
  );
  if (!ticks.length) return;
  const startTime = state.playbackTimes[state.playbackRangeStart];
  const endTime = state.playbackTimes[state.playbackRangeEnd];
  const span = endTime - startTime;
  ticks.forEach((timeMs) => {
    const label = document.createElement("span");
    label.textContent = formatTimelineTick(timeMs, span);
    label.style.left = `${span ? ((timeMs - startTime) / span) * 100 : 0}%`;
    container.appendChild(label);
  });
}

function updatePlaybackRange(changed) {
  const startValue = Number(byId("playback-range-start").value);
  const endValue = Number(byId("playback-range-end").value);
  if (state.liveMode) setMapMode(false);
  stopPlayback();
  const maximumIndex = Math.max(0, state.playbackTimes.length - 1);
  const range = clampPlaybackRange(
    startValue,
    endValue,
    changed,
    maximumIndex,
  );
  state.playbackRangeStart = range.start;
  state.playbackRangeEnd = range.end;
  byId("playback-range-start").value = String(range.start);
  byId("playback-range-end").value = String(range.end);
  const progress = byId("route-progress");
  progress.min = String(range.start);
  progress.max = String(range.end);
  byId("play-route").disabled = range.start >= range.end;
  if (state.playbackIndex < range.start || state.playbackIndex > range.end) {
    renderPlaybackFrame(range.start);
  }
  renderTimelineLabels();
  fitPlaybackRange();
}

function clearPlaybackFacts() {
  ["playback-terminal", "playback-gps-time", "playback-received-time", "playback-speed", "playback-direction", "playback-route", "playback-coordinates"]
    .forEach((id) => setText(id, "—"));
}

function resetPlaybackRange() {
  byId("playback-range-start").value = "0";
  byId("playback-range-end").value = String(Math.max(0, state.playbackTimes.length - 1));
  updatePlaybackRange("end");
}

function stopPlayback() {
  if (state.playbackTimer) window.clearInterval(state.playbackTimer);
  state.playbackTimer = null;
  const button = byId("play-route");
  if (button) button.textContent = "▶ Play";
  updateRefreshStatus();
}

function togglePlayback() {
  if (state.liveMode) setMapMode(false);
  if (state.playbackTimer) {
    stopPlayback();
    return;
  }
  if (state.playbackIndex < state.playbackRangeStart
      || state.playbackIndex >= state.playbackRangeEnd) {
    renderPlaybackFrame(state.playbackRangeStart);
  }
  const frameCount = state.playbackRangeEnd - state.playbackRangeStart + 1;
  const interval = Math.max(100, Math.min(700, 30000 / frameCount));
  state.playbackTimer = window.setInterval(() => {
    if (state.playbackIndex >= state.playbackRangeEnd) {
      stopPlayback();
      return;
    }
    renderPlaybackFrame(state.playbackIndex + 1);
  }, interval);
  byId("play-route").textContent = "❚❚ Pause";
  updateRefreshStatus();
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
    appendCell(row, item.route_number || "Unavailable");
    appendCell(row, `${item.speed_kph.toFixed(1)} km/h`);
    appendCell(row, `${item.direction_degrees}°`);
    appendCell(row, `${item.altitude_m} m`);
    appendCell(row, [
      Number.isFinite(item.mileage_km) ? `${item.mileage_km.toFixed(1)} km` : null,
      Number.isFinite(item.recorder_speed_kph) ? `rec ${item.recorder_speed_kph.toFixed(1)} km/h` : null,
      Number.isFinite(item.satellite_count) ? `${item.satellite_count} sat` : null,
      Number.isFinite(item.signal_strength) ? `signal ${item.signal_strength}` : null,
      Number.isFinite(item.supply_voltage_v) ? `${item.supply_voltage_v.toFixed(1)} V${item.supply_voltage_inferred ? "*" : ""}` : null,
    ].filter(Boolean).join(" · ") || "Not reported");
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
  byId("from-filter").value = isoForInput(new Date(now.getTime() - 24 * 3600000));
  byId("range-filter").addEventListener("change", toggleCustomRange);
  byId("auto-refresh-toggle").checked = true;
  byId("auto-refresh-toggle").addEventListener("change", updateRefreshStatus);
  byId("fit-map").addEventListener("click", () => {
    state.viewportRevision += 1;
    state.liveAutoFit = true;
    fitPlaybackRange();
    updateMapMode();
  });
  byId("reset-playback-range").addEventListener("click", resetPlaybackRange);
  byId("details-link").addEventListener("click", () => { byId("telemetry-panel").open = true; });
  byId("warning-dots-toggle").addEventListener("change", toggleWarningDots);
  byId("play-route").addEventListener("click", togglePlayback);
  byId("live-mode").addEventListener("click", () => {
    setMapMode(true);
    loadDashboard();
  });
  byId("playback-mode").addEventListener("click", () => setMapMode(false));
  byId("bus-status-sort").addEventListener("change", () => {
    state.statusSort = byId("bus-status-sort").value;
    updatePingAges();
  });
  byId("bus-status-direction").addEventListener("change", () => {
    state.statusDescending = byId("bus-status-direction").value === "descending";
    updatePingAges();
  });
  byId("route-progress").addEventListener("input", (event) => {
    const index = Number(event.currentTarget.value);
    if (state.liveMode) setMapMode(false);
    stopPlayback();
    renderPlaybackFrame(index);
  });
  byId("playback-range-start").addEventListener("input", () => updatePlaybackRange("start"));
  byId("playback-range-end").addEventListener("input", () => updatePlaybackRange("end"));
  byId("map-panel").addEventListener("toggle", (event) => {
    if (event.currentTarget.open && state.map) {
      window.setTimeout(() => state.map.invalidateSize(), 0);
    }
  });
  byId("apply-filter").addEventListener("click", () => loadDashboard({ reset: true }));
  byId("refresh").addEventListener("click", loadDashboard);
  byId("open-log-viewer").addEventListener("click", openLogViewer);
  byId("close-log-viewer").addEventListener("click", () => byId("log-viewer").close());
  byId("refresh-logs").addEventListener("click", () => loadLogs({ reset: true }));
  byId("log-status-filter").addEventListener("change", () => loadLogs({ reset: true }));
  byId("log-limit-filter").addEventListener("change", () => loadLogs({ reset: true }));
  byId("older-logs").addEventListener("click", () => loadLogs());
  byId("log-viewer").addEventListener("click", (event) => {
    if (event.target === byId("log-viewer")) byId("log-viewer").close();
  });
  byId("terminal-filter").addEventListener("change", () => loadDashboard({ reset: true }));
  byId("select-all-terminals").addEventListener("click", () => setAllTerminals(true));
  byId("deselect-all-terminals").addEventListener("click", () => setAllTerminals(false));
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
  state.autoRefresh = window.setInterval(autoRefreshDashboard, REFRESH_INTERVAL_MS);
  window.setInterval(updatePingAges, 1000);
});
