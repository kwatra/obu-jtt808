"use strict";

const HOUR = 3600000;
const DAY = 24 * HOUR;
const ACTIVITY_BIN = 600000;
const activityInk = count => count == null ? "transparent" : ["#a4adb5", "#467aab", "#26834a", "#8a60af", "#bc632c"][Math.min(count, 4)];
const activeMinimum = window => /^active[123]$/.test(window) ? Number(window.at(-1)) : null;
const UNKNOWN = "Unknown";
const stamp = value => typeof value === "string" && value.trim() ? Date.parse(value) : NaN;
const number = (value, unit = "", digits = 1) =>
  Number.isFinite(value) ? `${value.toLocaleString("en-IN", {maximumFractionDigits: digits})}${unit ? ` ${unit}` : ""}` : UNKNOWN;
const formatIST = value => {
  const ms = typeof value === "number" ? value : stamp(value);
  return Number.isFinite(ms) ? `${new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Kolkata", day: "2-digit", month: "short", year: "numeric",
    hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
  }).format(ms)} IST` : UNKNOWN;
};
const inputIST = ms => new Date(ms + 330 * 60000).toISOString().slice(0, -1).replace(/\.000$/, "");
function parseIST(value) {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d{1,3})?)?$/.test(value || "")) return NaN;
  const ms = Date.parse(`${value}+05:30`);
  const normalized = (value.length === 16 ? `${value}:00` : value)
    .replace(/\.(\d+)$/, (_, fraction) => `.${fraction.padEnd(3, "0")}`).replace(/\.000$/, "");
  return Number.isFinite(ms) && inputIST(ms) === normalized ? ms : NaN;
}
function reportWindowError(start, end) {
  if (!Number.isFinite(start) || !Number.isFinite(end)) return "Choose both From and To dates and times in IST.";
  if (start >= end) return "From must be earlier than To.";
  if (end - start > 31 * DAY) return "Choose 31 days or less, or browse All retained / paginated.";
  return "";
}
function contactLandmarks(buses, now) {
  return buses.map(bus => {
    const raw = bus.last_ping?.received_at;
    const parts = typeof raw === "string" && raw.match(/^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(\.\d{1,6})?(Z|[+-]\d{2}:\d{2})$/);
    const time = parts && Number.isFinite(parseIST(parts[1] + (parts[2] || "").slice(0, 4))) ? stamp(raw) : NaN;
    const reason = !raw ? "No contact timestamp" : !Number.isFinite(time) ? "Invalid contact timestamp"
      : !Number.isFinite(now) ? "Server time unavailable" : time > now ? "Future contact timestamp / not plotted" : "";
    return {terminal_id: bus.terminal_id, time: reason ? NaN : time, reason};
  });
}
function recentContact(ping, now) {
  const elapsed = now - stamp(ping?.received_at);
  return Number.isFinite(elapsed) && elapsed >= 0 && elapsed <= 60000;
}
function usableFix(location) {
  return Boolean(location?.positioned && !location.flags?.zero_coordinate && !location.flags?.unpositioned
    && Number.isFinite(location.latitude) && Math.abs(location.latitude) <= 90
    && Number.isFinite(location.longitude) && Math.abs(location.longitude) <= 180
    && (location.latitude !== 0 || location.longitude !== 0));
}
function ageText(timestamp, now) {
  const elapsed = now - stamp(timestamp);
  if (!Number.isFinite(elapsed)) return UNKNOWN;
  const seconds = Math.floor(Math.abs(elapsed) / 1000);
  const text = seconds < 60 ? `${seconds}s` : seconds < 3600 ? `${Math.floor(seconds / 60)}m ${seconds % 60}s`
    : seconds < 86400 ? `${Math.floor(seconds / 3600)}h ${Math.floor(seconds % 3600 / 60)}m`
      : `${Math.floor(seconds / 86400)}d ${Math.floor(seconds % 86400 / 3600)}h`;
  return elapsed < 0 ? `${text} ahead of server` : `${text} ago`;
}
function busOrder(a, b, key, direction, labels, now) {
  const value = bus => {
    if (key === "terminal") return bus.terminal_id;
    if (key === "bus") return Number(labels.get(bus.terminal_id)?.split(" ")[1]);
    if (key === "gps") return stamp(bus.latest_location?.gps_time);
    if (key === "contact") return Number(recentContact(bus.last_ping, now));
    return stamp(bus.last_ping?.received_at);
  };
  const x = value(a), y = value(b);
  const missingX = x == null || (typeof x === "number" && !Number.isFinite(x));
  const missingY = y == null || (typeof y === "number" && !Number.isFinite(y));
  if (missingX !== missingY) return missingX ? 1 : -1;
  const compared = missingX ? 0 : typeof x === "string" ? x.localeCompare(y) : x - y;
  return (direction === "asc" ? compared : -compared) || a.terminal_id.localeCompare(b.terminal_id);
}
function quality(location, now, thresholds = {}) {
  if (!location) return ["No location received"];
  const flags = {...location.flags};
  const age = (now - stamp(location.gps_time)) / 1000;
  if (Number.isFinite(age)) {
    flags.stale = age > (thresholds.stale_after_seconds ?? 300);
    flags.future_timestamp = age < -(thresholds.clock_skew_seconds ?? 300);
  }
  const meanings = {stale: "Stale GPS time", zero_coordinate: "Zero coordinates", unpositioned: "No position fix",
    clock_skewed: "Receive / GPS clock skew", future_timestamp: "Future GPS time", out_of_order: "Out of receive order"};
  return Object.entries(meanings).filter(([key]) => flags[key]).map(([, label]) => label);
}
const coordinates = point => point && Number.isFinite(point.latitude) && Number.isFinite(point.longitude)
  ? `${point.latitude.toFixed(6)}, ${point.longitude.toFixed(6)}` : UNKNOWN;
const routeText = point => point?.route_number != null ? `Route ${point.route_number} / from OBU` : "Route unavailable from OBU";
const speedText = point => `${number(point?.speed_kph, "km/h")} / ${point?.speed_source === "inferred" ? "inferred from fixes" : Number.isFinite(point?.speed_kph) ? "OBU reported" : "not reported"}`;
const truth = value => value == null ? UNKNOWN : value ? "Yes" : "No";
const speedInk = speed => !Number.isFinite(speed) || speed < 1 ? "#6c7782" : speed < 20 ? "#467aab" : speed < 40 ? "#087f77" : "#bb6233";
const referenceKinds = new Set(["upcoming", "outside-range", "latest-only"]);
const referenceText = kind => ({
  upcoming: "First report is after the replay clock",
  "outside-range": "Report is outside the selected replay range",
  "latest-only": "Latest report only / no usable fix in the selected replay history",
})[kind];

class HistoryTrack {
  constructor(snapshot, period = null) {
    this.segments = [];
    this.byBus = new Map();
    const from = stamp(period?.from), to = stamp(period?.to);
    const inPeriod = point => (!Number.isFinite(from) || stamp(point.gps_time) >= from)
      && (!Number.isFinite(to) || stamp(point.gps_time) <= to);
    const knownTimes = new Map();
    const observations = new Map();
    for (const point of snapshot.locations || []) {
      const key = JSON.stringify([point.terminal_id, point.gps_time, point.received_at]);
      if (!observations.has(key)) observations.set(key, point);
    }
    for (const trail of snapshot.trails || []) {
      const points = (trail.points || []).filter(point => inPeriod(point) && Number.isFinite(stamp(point.gps_time))
        && Number.isFinite(point.latitude) && Math.abs(point.latitude) <= 90
        && Number.isFinite(point.longitude) && Math.abs(point.longitude) <= 180
        && (point.latitude !== 0 || point.longitude !== 0))
        .map(point => ({
          ...observations.get(JSON.stringify([trail.terminal_id, point.gps_time, point.received_at])),
          positioned: true, ...point, terminal_id: trail.terminal_id, route_number: point.route_number ?? trail.route_number,
        }))
        .sort((a, b) => stamp(a.gps_time) - stamp(b.gps_time));
      if (!points.length) continue;
      this.segments.push({terminal_id: trail.terminal_id, points});
      if (!knownTimes.has(trail.terminal_id)) knownTimes.set(trail.terminal_id, new Set());
      points.forEach(point => knownTimes.get(trail.terminal_id).add(stamp(point.gps_time)));
    }
    // The API omits singleton segments. Keep their observations, never manufacture a connecting line.
    const singles = [...(snapshot.locations || [])].filter(point => usableFix(point) && inPeriod(point))
      .sort((a, b) => stamp(a.received_at) - stamp(b.received_at));
    for (const point of singles) {
      const ms = stamp(point.gps_time);
      if (!Number.isFinite(ms)) continue;
      if (!knownTimes.has(point.terminal_id)) knownTimes.set(point.terminal_id, new Set());
      if (knownTimes.get(point.terminal_id).has(ms)) continue;
      knownTimes.get(point.terminal_id).add(ms);
      this.segments.push({terminal_id: point.terminal_id, points: [{...point,
        speed_source: Number.isFinite(point.speed_kph) ? "obu" : "unavailable"}]});
    }
    for (const segment of this.segments) {
      if (!this.byBus.has(segment.terminal_id)) this.byBus.set(segment.terminal_id, []);
      this.byBus.get(segment.terminal_id).push(segment);
    }
    this.times = [...new Set(this.segments.flatMap(segment => segment.points.map(point => stamp(point.gps_time))))].sort((a, b) => a - b);
    this.start = 0;
    this.end = Math.max(0, this.times.length - 1);
    this.cursor = this.times[0] ?? 0;
  }
  setRange(start, end) {
    this.start = Math.max(0, Math.min(this.times.length - 1, Math.trunc(start))) || 0;
    this.end = Math.max(this.start, Math.min(this.times.length - 1, Math.trunc(end))) || 0;
    this.cursor = Math.max(this.times[this.start] ?? 0, Math.min(this.times[this.end] ?? 0, this.cursor));
  }
  pointsInRange() {
    if (!this.times.length) return [];
    return this.segments.flatMap(segment => segment.points).filter(point => {
      const ms = stamp(point.gps_time);
      return ms >= this.times[this.start] && ms <= this.times[this.end];
    });
  }
  referencePosition(terminal_id) {
    const points = (this.byBus.get(terminal_id) || []).flatMap(segment => segment.points)
      .sort((a, b) => stamp(a.gps_time) - stamp(b.gps_time));
    const lower = this.times[this.start], upper = this.times[this.end];
    const upcoming = points.find(point => stamp(point.gps_time) >= lower && stamp(point.gps_time) <= upper);
    const point = upcoming || points.filter(point => stamp(point.gps_time) < lower).at(-1) || points[0];
    return point ? {terminal_id, point, observation: point, kind: upcoming ? "upcoming" : "outside-range"} : null;
  }
  step(elapsed, skipGaps, gapMilliseconds) {
    const times = this.times.slice(this.start, this.end + 1);
    if (!times.length) return 0;
    const next = times.find(time => time > this.cursor);
    const previous = times.findLast(time => time <= this.cursor);
    if (skipGaps && next != null && previous != null && next - previous > gapMilliseconds) {
      const skipped = next - this.cursor;
      this.cursor = next;
      return skipped;
    }
    this.cursor = Math.min(times[times.length - 1], this.cursor + Math.max(0, elapsed));
    return 0;
  }
  positions(at) {
    if (!this.times.length) return [];
    const lower = this.times[this.start], upper = this.times[this.end];
    if (at < lower || at > upper) return [];
    const positions = [];
    for (const [terminal_id, segments] of this.byBus) {
      let best = null;
      for (const segment of segments) {
        for (let index = 0; index < segment.points.length; index += 1) {
          const point = segment.points[index], ms = stamp(point.gps_time);
          if (ms < lower || ms > at || (best && ms <= best.time)) continue;
          const next = segment.points[index + 1], nextMs = stamp(next?.gps_time);
          const interpolate = ms < at && nextMs > at && nextMs <= upper;
          const fraction = interpolate ? (at - ms) / (nextMs - ms) : 0;
          best = {terminal_id, time: ms, observation: point, kind: ms === at ? "observed" : interpolate ? "interpolated" : "held",
            point: interpolate ? {...point, latitude: point.latitude + (next.latitude - point.latitude) * fraction,
              longitude: point.longitude + (next.longitude - point.longitude) * fraction} : point};
        }
      }
      if (best) positions.push(best);
    }
    return positions;
  }
}

const element = (tag, className = "", text = null) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = String(text);
  return node;
};
const el = id => document.getElementById(id);
const put = (id, text) => { el(id).textContent = text; };
const badge = (text, tone = "") => element("span", `badge ${tone}`, text);
function facts(entries) {
  const list = element("dl", "detail-grid");
  for (const [name, value] of entries) {
    const item = element("div");
    item.append(element("dt", "", name), element("dd", "", value == null || value === "" ? UNKNOWN : value));
    list.append(item);
  }
  return list;
}
function detailBlock(title, content, note = "") {
  const section = element("section", "detail-section");
  section.append(element("h3", "", title));
  if (note) section.append(element("p", "", note));
  section.append(content);
  return section;
}
function disclosure(title, content) {
  const details = element("details", "detail-disclosure");
  details.append(element("summary", "", title));
  const body = element("div");
  body.append(content);
  details.append(body);
  return details;
}

class ActivityStrip {
  constructor(id, clock) {
    this.node = el(id);
    this.output = el(`${id}-detail`);
    this.clock = clock;
    const pointer = event => {
      const rect = this.node.getBoundingClientRect();
      if (rect.width) this.inspect(this.min + (event.clientX - rect.left) / rect.width * (this.max - this.min));
    };
    this.node.addEventListener("pointermove", pointer);
    this.node.addEventListener("pointerdown", pointer);
    this.node.addEventListener("keydown", event => {
      const delta = {ArrowLeft: -ACTIVITY_BIN, ArrowDown: -ACTIVITY_BIN,
        ArrowRight: ACTIVITY_BIN, ArrowUp: ACTIVITY_BIN, PageDown: -HOUR, PageUp: HOUR}[event.key];
      if (!delta && event.key !== "Home" && event.key !== "End") return;
      event.preventDefault();
      this.inspect(event.key === "Home" ? this.min : event.key === "End" ? this.max : this.time + delta);
    });
  }
  set(series, min, max) {
    if (this.series === series && this.min === min && this.max === max) return;
    this.series = series; this.min = min; this.max = max;
    this.bins = new Map((series?.bins || []).map(([time, count]) => [stamp(time), count]));
    const valid = Number.isFinite(min) && Number.isFinite(max) && min <= max;
    this.node.setAttribute("aria-disabled", String(!valid));
    this.node.setAttribute("aria-valuemin", String(min || 0));
    this.node.setAttribute("aria-valuemax", String(max || 0));
    const span = max - min || 1, pct = value => `${Math.max(0, Math.min(100, (value - min) / span * 100))}%`;
    const lower = stamp(series?.coverage_from), upper = stamp(series?.coverage_to);
    const stops = [];
    const region = (start, end, color) => {
      if (end > min && start < max && end > start) stops.push(`${color} ${pct(start)} ${pct(end)}`);
    };
    if (valid && series) {
      const start = Math.max(min, Number.isFinite(lower) ? lower : min), end = Math.min(max, upper);
      region(min, start, activityInk(null));
      let cursor = start;
      for (const [time, count] of this.bins) {
        if (time + ACTIVITY_BIN <= start || time >= end) continue;
        region(cursor, time, activityInk(0));
        region(Math.max(start, time), Math.min(end, time + ACTIVITY_BIN), activityInk(count));
        cursor = Math.min(end, time + ACTIVITY_BIN);
      }
      region(cursor, end, activityInk(0)); region(end, max, activityInk(null));
    }
    if (valid && min === max && this.countAt(min) != null) stops.push(`${activityInk(this.countAt(min))} 0% 100%`);
    const unknown = "repeating-linear-gradient(135deg,#fff 0px 4px,#d5dce1 4px 6px)";
    this.node.style.backgroundImage = stops.length ? `linear-gradient(to right, ${stops.join(",")}), ${unknown}` : unknown;
    this.inspect(valid ? min : NaN);
  }
  countAt(time) {
    const lower = stamp(this.series?.coverage_from), upper = stamp(this.series?.coverage_to);
    const available = this.series && Number.isFinite(time) && time <= upper && (!Number.isFinite(lower) || time >= lower);
    return available ? this.bins.get(Math.floor(time / ACTIVITY_BIN) * ACTIVITY_BIN) || 0 : null;
  }
  describe(time) {
    const bucket = Math.floor(time / ACTIVITY_BIN) * ACTIVITY_BIN;
    const count = this.countAt(time), upper = stamp(this.series?.coverage_to);
    return `${this.clock}: ${formatIST(bucket)} – ${formatIST(bucket + ACTIVITY_BIN)} [start, end) / ${
      count == null ? "activity unavailable (not zero)" : `${count} distinct selected ${count === 1 ? "bus" : "buses"} with moving reports`
    }${count != null && bucket + ACTIVITY_BIN > upper ? " / partial bucket at snapshot" : ""}`;
  }
  inspect(time) {
    this.time = Math.max(this.min, Math.min(this.max, time));
    const text = this.describe(this.time);
    this.node.title = text;
    this.node.setAttribute("aria-valuenow", String(Number.isFinite(this.time) ? this.time : 0));
    this.node.setAttribute("aria-valuetext", text);
    this.output.textContent = text;
  }
}

class CustomReportWindow {
  constructor(owner) {
    this.owner = owner;
    this.domain = null;
    this.contacts = [];
    this.activity = new ActivityStrip("report-activity", "Received");
    for (const id of ["history-from", "history-to"]) {
      el(id).addEventListener("input", () => this.syncDates());
      el(id).addEventListener("change", () => this.syncDates());
    }
    for (const [id, side] of [["report-range-start", "from"], ["report-range-end", "to"]]) {
      el(id).addEventListener("input", () => this.move(side, Number(el(id).value)));
      el(id).addEventListener("keydown", event => {
        const steps = {ArrowLeft: -60000, ArrowDown: -60000, ArrowRight: 60000, ArrowUp: 60000,
          PageDown: -HOUR, PageUp: HOUR};
        if (!this.domain || !(event.key in steps || event.key === "Home" || event.key === "End")) return;
        event.preventDefault();
        const value = event.key === "Home" ? this.domain.min : event.key === "End" ? this.domain.max
          : Number(el(id).value) + steps[event.key];
        this.move(side, value);
      });
    }
    if (typeof ResizeObserver !== "undefined") {
      this.resize = new ResizeObserver(() => { if (this.domain) this.renderLandmarks(); });
      this.resize.observe(el("report-range-marks"));
    }
  }
  open() {
    const owner = this.owner, now = owner.now();
    const end = Number.isFinite(now) ? Math.trunc(now) : Date.now();
    let from = end - DAY, to = end;
    if (owner.query.window === "custom") {
      from = parseIST(owner.query.from); to = parseIST(owner.query.to);
    } else if (owner.query.window !== "all") {
      const filters = !owner.wantHistory && owner.history?.filters;
      from = filters && Number.isFinite(stamp(filters.from)) ? stamp(filters.from)
        : end - (activeMinimum(owner.query.window) ? 24 : Number(owner.query.window)) * HOUR;
      to = filters && Number.isFinite(stamp(filters.to)) ? stamp(filters.to) : end;
    }
    const contactSnapshot = stamp(owner.data?.generated_at);
    this.contacts = contactLandmarks(owner.observedBuses(), contactSnapshot);
    this.activityData = owner.currentActivity()?.receive || null;
    const times = [from, to, end, stamp(this.activityData?.from), ...this.contacts.map(contact => contact.time)].filter(Number.isFinite);
    this.domain = {min: Math.min(...times), max: Math.max(...times)};
    el("history-from").value = inputIST(from);
    el("history-to").value = inputIST(to);
    put("report-range-asof", `Last contact received, not GPS / landmarks frozen at ${formatIST(contactSnapshot)}. Activity from history snapshot ${formatIST(owner.currentActivity()?.as_of || owner.history?.generated_at)}. Update history then reopen Custom to refresh activity. Unchecked buses are landmarks only.`);
    this.syncDates();
    this.renderLandmarks();
  }
  syncDates() {
    if (!this.domain || el("history-window").value !== "custom") return;
    const from = parseIST(el("history-from").value), to = parseIST(el("history-to").value);
    const values = [from, to].filter(Number.isFinite);
    const min = Math.min(this.domain.min, ...values), max = Math.max(this.domain.max, ...values);
    const expanded = min !== this.domain.min || max !== this.domain.max;
    this.domain = {min, max};
    for (const [id, time, label] of [["report-range-start", from, "Start"], ["report-range-end", to, "End"]]) {
      const input = el(id);
      input.min = String(min); input.max = String(max);
      input.disabled = !Number.isFinite(from) || !Number.isFinite(to);
      if (Number.isFinite(time)) input.value = String(time);
      input.setAttribute("aria-valuetext", `${label}: ${Number.isFinite(time) ? `${inputIST(time).replace("T", " ")} IST` : UNKNOWN}`);
    }
    const pct = time => `${100 * (time - min) / (max - min)}%`;
    const valid = Number.isFinite(from) && Number.isFinite(to) && from <= to;
    el("report-range-fill").hidden = !valid;
    if (valid) {
      el("report-range-fill").style.left = pct(from);
      el("report-range-fill").style.width = `${100 * (to - from) / (max - min)}%`;
    }
    put("report-range-first", formatIST(min)); put("report-range-last", formatIST(max));
    const error = reportWindowError(from, to);
    put("report-range-status", error || "Draft range / Apply or Fit to load. Landmark Start/End buttons copy the exact contact time.");
    el("report-range-status").classList.toggle("invalid", Boolean(error));
    this.activity.set(this.activityData, min, max);
    if (expanded) this.renderLandmarks();
  }
  move(side, value) {
    if (!this.domain) return;
    const other = parseIST(el(side === "from" ? "history-to" : "history-from").value);
    if (!Number.isFinite(value) || !Number.isFinite(other)) return;
    const bounded = Math.max(this.domain.min, Math.min(this.domain.max, Math.round(value)));
    // Only the moved handle changes. Equal bounds are visible and fail the existing validation.
    const time = side === "from" ? Math.min(bounded, other) : Math.max(bounded, other);
    el(side === "from" ? "history-from" : "history-to").value = inputIST(time);
    this.syncDates();
  }
  renderLandmarks() {
    if (!this.domain || el("history-window").value !== "custom") return;
    const {min, max} = this.domain, owner = this.owner;
    const width = el("report-range-marks").getBoundingClientRect().width || 260;
    const gap = (max - min) * 32 / width;
    const groups = [];
    for (const contact of this.contacts.filter(item => Number.isFinite(item.time)).sort((a, b) => a.time - b.time)) {
      const last = groups.at(-1);
      if (last && contact.time - last.at(-1).time < gap) last.push(contact);
      else groups.push([contact]);
    }
    const keys = new Map(), marks = [];
    groups.forEach((group, index) => {
      const key = String(index + 1);
      const mark = element("span", "contact-mark", key);
      const time = (group[0].time + group.at(-1).time) / 2;
      mark.style.left = `${100 * (time - min) / (max - min)}%`;
      mark.tabIndex = 0;
      mark.title = group.map(contact => `${owner.label(contact.terminal_id)}: ${inputIST(contact.time)} IST${owner.isSelected(contact.terminal_id) ? "" : " / unchecked"}`).join("\n");
      mark.setAttribute("aria-label", `Landmark ${key}: ${mark.title}`);
      mark.classList.toggle("is-unselected", group.every(contact => !owner.isSelected(contact.terminal_id)));
      group.forEach(contact => {
        keys.set(contact.terminal_id, key);
        const tick = element("span", "contact-tick");
        tick.style.left = `${100 * (contact.time - min) / (max - min)}%`;
        tick.title = `${owner.label(contact.terminal_id)}: ${inputIST(contact.time)} IST / last contact received`;
        tick.classList.toggle("is-unselected", !owner.isSelected(contact.terminal_id));
        marks.push(tick);
      });
      marks.push(mark);
    });
    el("report-range-marks").replaceChildren(...marks);
    const legend = this.contacts.map(contact => {
      const row = element("div", "contact-landmark");
      row.setAttribute("role", "listitem");
      row.dataset.contactTerminal = contact.terminal_id;
      const selected = owner.isSelected(contact.terminal_id);
      row.classList.toggle("is-unselected", !selected);
      const description = element("span", "landmark-description");
      description.append(element("strong", "", `${keys.get(contact.terminal_id) || "—"} / ${owner.label(contact.terminal_id)}${selected ? "" : " / unchecked"}`),
        element("small", "", contact.reason || `${inputIST(contact.time).replace("T", " ")} IST`));
      row.append(description);
      if (Number.isFinite(contact.time)) {
        for (const [side, text] of [["from", "Start"], ["to", "End"]]) {
          const button = element("button", "outline", text);
          button.type = "button";
          button.setAttribute("aria-label", `Set range ${text.toLowerCase()} to ${owner.label(contact.terminal_id)} last contact`);
          button.title = `${inputIST(contact.time)} IST / received, not GPS`;
          button.addEventListener("click", () => {
            el(side === "from" ? "history-from" : "history-to").value = inputIST(contact.time);
            this.syncDates();
          });
          row.append(button);
        }
      }
      return row;
    });
    el("report-range-legend").replaceChildren(...legend);
    if (!legend.length) el("report-range-legend").append(element("p", "micro", "No observed bus contacts in this snapshot."));
  }
}

class MapScene {
  constructor(owner) {
    this.owner = owner;
    this.map = L.map("map-canvas", {zoomControl: false, attributionControl: false, zoomAnimation: false,
      fadeAnimation: false, markerZoomAnimation: false}).setView([20, 78], 4, {animate: false});
    L.control.zoom({position: "topright"}).addTo(this.map);
    this.lines = L.layerGroup().addTo(this.map);
    this.warnings = L.layerGroup().addTo(this.map);
    this.markers = new Map();
    this.reference = null;
    this.referencePoints = [];
    this.internalMove = false;
    this.inspectionRevision = 0;
    this.tile = null;
    this.tileURL = "";
    this.map.on("movestart", () => {
      if (!this.internalMove) {
        this.inspectionRevision += 1;
        put("view-note", "Manual inspection / mode buttons restore range");
      }
    });
    let width = 0, height = 0;
    this.resize = new ResizeObserver(entries => {
      const size = entries[0].contentRect;
      if (size.width === width && size.height === height) return;
      width = size.width; height = size.height;
      this.internalMove = true;
      this.map.invalidateSize({pan: false});
      this.internalMove = false;
      if (this.reference) this.fit(this.referencePoints);
    });
    this.resize.observe(el("map-canvas"));
  }
  configure(config = {}) {
    const url = config.external_tiles_enabled ? config.tile_url : "";
    if (url !== this.tileURL) {
      if (this.tile) this.map.removeLayer(this.tile);
      this.tile = url ? L.tileLayer(url, {maxZoom: 19}).addTo(this.map) : null;
      this.tileURL = url;
    }
    put("basemap-note", url ? "External basemap enabled" : "Private geometry view / basemap off");
    el("tile-credit").hidden = !url;
    if (url) {
      el("tile-credit").textContent = config.tile_attribution;
      el("tile-credit").href = config.tile_attribution_url;
    }
  }
  fit(points, preserveView = false) {
    this.referencePoints = points;
    const active = this.owner.activeFitEnabled();
    el("fit-empty-notice").hidden = points.length > 0 || active;
    if (!points.length) {
      const center = this.map.getCenter();
      this.reference = {center: [center.lat, center.lng], zoom: this.map.getZoom()};
      put("view-note", active ? "No active buses / view unchanged" : "No tracks in selected period / view unchanged");
      return;
    }
    if (preserveView) {
      const bounds = L.latLngBounds(points.map(point => [point.latitude, point.longitude])).pad(0.05);
      const zoom = Math.min(16, this.map.getBoundsZoom(bounds));
      const midpoint = this.map.project(bounds.getNorthEast(), zoom).add(this.map.project(bounds.getSouthWest(), zoom)).divideBy(2);
      // Match a fresh Leaflet fit's rounded pixel origin, including odd-sized map containers.
      const halfSize = this.map.getSize().divideBy(2);
      const center = this.map.unproject(midpoint.subtract(halfSize).round().add(halfSize), zoom);
      this.reference = {center: [center.lat, center.lng], zoom};
      put("view-note", "Manual inspection retained / mode buttons restore new range");
      return;
    }
    this.internalMove = true;
    this.map.fitBounds(L.latLngBounds(points.map(point => [point.latitude, point.longitude])).pad(0.05), {maxZoom: 16, animate: false, reset: true});
    this.map.invalidateSize({pan: false});
    const center = this.map.getCenter();
    this.reference = {center: [center.lat, center.lng], zoom: this.map.getZoom()};
    this.internalMove = false;
    put("view-note", active ? "Following active buses / trailing 10 replay minutes" : "Selected report-window tracks");
  }
  restore() {
    if (!this.reference) return;
    if (!this.referencePoints.length) { this.fit([]); return; }
    this.internalMove = true;
    this.map.setView(this.reference.center, this.reference.zoom, {animate: false, reset: true});
    this.internalMove = false;
    put("view-note", "Selected report-window tracks");
  }
  drawHistory() {
    this.lines.clearLayers();
    this.warnings.clearLayers();
    const {replay, mode, history} = this.owner;
    if (!replay || mode !== "playback") return;
    for (const segment of replay.segments) {
      if (!this.owner.isSelected(segment.terminal_id)) continue;
      const points = segment.points.filter(point => stamp(point.gps_time) >= replay.times[replay.start] && stamp(point.gps_time) <= replay.times[replay.end]);
      for (let index = 1; index < points.length; index += 1) {
        L.polyline([[points[index - 1].latitude, points[index - 1].longitude], [points[index].latitude, points[index].longitude]],
          {weight: 4, opacity: .8, color: speedInk(points[index].speed_kph)}).addTo(this.lines);
      }
    }
    if (el("quality-markers").checked) {
      for (const point of (this.owner.replayData || history).locations || []) {
        if (!this.owner.isSelected(point.terminal_id)) continue;
        if (!usableFix(point) || stamp(point.gps_time) < replay.times[replay.start] || stamp(point.gps_time) > replay.times[replay.end]) continue;
        const warnings = quality(point, stamp(history.generated_at), history.thresholds);
        if (!warnings.length) continue;
        L.circleMarker([point.latitude, point.longitude], {radius: 5, color: "#936221", fillColor: "#ffe1a3", fillOpacity: 1, weight: 2})
          .bindPopup(() => {
            const popup = element("div");
            popup.append(this.owner.labelNode(point.terminal_id), document.createTextNode(` / ${formatIST(point.gps_time)} / ${warnings.join(", ")}`));
            return popup;
          }).addTo(this.warnings);
      }
    }
  }
  renderPositions() {
    const owner = this.owner;
    const statuses = owner.selectedBuses();
    const positions = owner.mode === "live"
      ? statuses.filter(bus => usableFix(bus.latest_location)).map(bus => ({terminal_id: bus.terminal_id, point: bus.latest_location, kind: "latest"}))
      : owner.playbackPositions();
    const visible = new Set(positions.map(position => position.terminal_id));
    for (const [id, entry] of this.markers) {
      if (!visible.has(id)) { this.map.removeLayer(entry.marker); this.markers.delete(id); }
    }
    for (const position of positions) {
      const {terminal_id, point, kind} = position;
      let entry = this.markers.get(terminal_id);
      if (!entry) {
        const label = element("span", "map-bus-label");
        const dot = element("i", "contact-dot"), name = element("span"), mode = element("small");
        label.append(dot, name, mode);
        const marker = L.marker([point.latitude, point.longitude], {icon: L.divIcon({html: label, className: "map-bus-icon", iconSize: [100, 32], iconAnchor: [50, 16]})}).addTo(this.map);
        marker.on("click", () => {
          const current = this.markers.get(terminal_id);
          if (owner.mode === "live") owner.openBus(terminal_id);
          else owner.openLocation(current.observation, referenceKinds.has(current.kind)
            ? `REFERENCE ONLY / ${referenceText(current.kind)} / NOT A POSITION AT THE REPLAY CLOCK`
            : "HISTORICAL REPLAY / SOURCE OBSERVATION, NOT INTERPOLATED POSITION");
        });
        entry = {marker, label, dot, name, mode};
        this.markers.set(terminal_id, entry);
      }
      entry.point = point;
      entry.kind = kind;
      entry.observation = position.observation || point;
      const previous = entry.marker.getLatLng();
      if (previous.lat !== point.latitude || previous.lng !== point.longitude) entry.marker.setLatLng([point.latitude, point.longitude]);
      entry.label.classList.toggle("held", kind === "held");
      entry.label.classList.toggle("reference", referenceKinds.has(kind));
      entry.dot.classList.toggle("recent", recentContact(statuses.find(bus => bus.terminal_id === terminal_id)?.last_ping, owner.now()));
      entry.name.textContent = owner.label(terminal_id);
      entry.mode.textContent = kind === "latest" ? "" : kind === "held" ? "held"
        : kind === "upcoming" ? "not yet" : kind === "outside-range" ? "outside range" : kind === "latest-only" ? "latest only" : "replay";
      const title = `${owner.label(terminal_id)}: ${kind === "latest" ? "latest reported fix" : referenceText(kind) || kind}; ${formatIST(point.gps_time)}. ${coordinates(point)}`;
      entry.label.title = title;
      entry.marker.getElement()?.setAttribute("aria-label", title);
    }
    owner.followActivePlayback(positions);
    const absent = statuses.length - positions.length;
    put("map-position-count", owner.mode === "live"
      ? `${positions.length} shown${absent ? ` / ${absent} without a usable latest fix` : ""}`
      : `${positions.length} of ${statuses.length} selected buses placed / ${positions.filter(position => referenceKinds.has(position.kind)).length} reference only${absent ? ` / ${absent} without a usable fix` : ""}`);
    el("map-empty").hidden = positions.length > 0;
    put("map-empty", owner.mode === "live"
      ? "No usable latest positions. Inspect a bus for missing or invalid report details; history may still contain fixes."
      : "No usable reported positions for the selected buses. Unplaced buses are listed below.");
    owner.renderReplayObservations(positions);
  }
}

class OperatorConsole {
  constructor() {
    this.data = null;
    this.history = null;
    this.replayData = null;
    this.replay = null;
    this.scene = null;
    this.labels = new Map();
    this.selection = new Set();
    this.noneSelected = false;
    this.replayScope = "window";
    this.mode = "live";
    this.query = {window: "active3", from: "", to: ""};
    this.activity = null;
    this.activitySelection = "";
    this.wantActivity = true;
    this.cursors = [null];
    this.page = 0;
    this.displayPage = 0;
    this.pageWindow = null;
    this.busy = false;
    this.revision = 0;
    this.pending = false;
    this.wantHistory = true;
    this.historyInspectionRevision = 0;
    this.clock = null;
    this.failed = false;
    this.cards = new Map();
    this.cardControls = new Map();
    this.cardAnimations = new Map();
    this.animation = null;
    this.activeFitCursor = null;
    this.activeFitAt = -Infinity;
    this.report = null;
    this.events = {revision: 0, busy: false, pending: false, cursors: [null], page: 0, data: null};
  }
  label(id) { return this.labels.get(id) || id || "Unidentified terminal"; }
  labelNode(id) {
    const node = element("span", "", this.label(id));
    node.dataset.terminalLabel = id;
    return node;
  }
  now() { return this.clock ? this.clock.server + performance.now() - this.clock.monotonic : NaN; }
  isSelected(id) { return !this.noneSelected && (!this.selection.size || this.selection.has(id)); }
  selectionText() { return this.noneSelected ? "No buses selected" : this.selection.size ? `${this.selection.size} selected terminals` : "All observed terminals"; }
  selectionKey() { return this.noneSelected ? "none" : [...this.selection].sort().join(","); }
  currentActivity() { return this.activitySelection === this.selectionKey() ? this.activity : null; }
  emptySnapshot(snapshot) {
    return {...snapshot, bus_status: [], locations: [], trails: [], device_details: [], message_breakdown: [],
      latest_observed_location: null, latest_valid_location: null,
      counts: Object.fromEntries(Object.entries(snapshot.counts || {}).map(([key, value]) =>
        [key, Array.isArray(value) ? [] : typeof value === "number" ? 0 : null])),
      device_activity: Object.fromEntries(Object.keys(snapshot.device_activity || {}).map(key => [key, null])),
      pagination: {has_more: false, next_before_id: null, page_count: 0},
      ...(snapshot.activity ? {activity: {...snapshot.activity,
        receive: {...snapshot.activity.receive, bins: []}, playback: {...snapshot.activity.playback, bins: []},
        resolved: activeMinimum(this.query.window) ? {minimum_buses: activeMinimum(this.query.window), matched: false} : null}} : {}),
      playback: {scope: this.replayScope, locations: [], trails: [], buses: []}};
  }
  observedBuses() { return this.data?.observed_buses || this.data?.bus_status || []; }
  selectedBuses() { return this.observedBuses().filter(bus => this.isSelected(bus.terminal_id)); }
  playbackPositions() {
    const observed = new Map((this.replay?.positions(this.replay.cursor) || []).map(position => [position.terminal_id, position]));
    return this.selectedBuses().map(bus => {
      if (observed.has(bus.terminal_id)) return observed.get(bus.terminal_id);
      const reference = this.replay?.referencePosition(bus.terminal_id);
      if (reference) return reference;
      // Reference-only positions belong to the frozen history snapshot, not a later contact poll.
      const point = this.history?.bus_status?.find(item => item.terminal_id === bus.terminal_id)?.latest_location;
      return usableFix(point) ? {terminal_id: bus.terminal_id, point, observation: point, kind: "latest-only"} : null;
    }).filter(Boolean);
  }
  rangePoints() {
    const points = [...(this.replay?.pointsInRange() || [])];
    const trimmed = this.replay && (this.replay.start > 0 || this.replay.end < this.replay.times.length - 1);
    for (const point of this.history?.locations || []) {
      const gps = stamp(point.gps_time);
      if (!trimmed || (gps >= this.replay.times[this.replay.start] && gps <= this.replay.times[this.replay.end])) points.push(point);
    }
    const filter = this.history?.filters || {};
    const from = stamp(filter.from), to = stamp(filter.to);
    const unique = new Map();
    for (const point of points) {
      if (!this.isSelected(point.terminal_id) || !usableFix(point) || !Number.isFinite(stamp(point.gps_time))) continue;
      const received = stamp(point.received_at);
      if (filter.scope !== "all" && ((Number.isFinite(from) && !(received >= from))
        || (Number.isFinite(to) && !(received <= to)))) continue;
      unique.set(JSON.stringify([point.terminal_id, point.gps_time, point.received_at, point.latitude, point.longitude]), point);
    }
    return [...unique.values()];
  }
  activeFitEnabled() { return this.mode === "playback" && el("fit-active-only").checked; }
  activeRangePoints(positions = this.playbackPositions()) {
    const at = this.replay?.cursor, snapshotTime = stamp(this.history?.generated_at);
    if (!Number.isFinite(at) || !Number.isFinite(snapshotTime) || this.history?.filters?.scope === "empty") return [];
    const lower = Math.max(at - ACTIVITY_BIN, this.replay.times[this.replay.start]);
    const key = point => JSON.stringify([point.terminal_id, point.gps_time, point.received_at]);
    const eligible = this.rangePoints().filter(point => stamp(point.gps_time) <= snapshotTime
      && stamp(point.received_at) <= snapshotTime);
    const observations = new Set(eligible.map(key));
    const active = new Set(eligible.filter(point => {
      const time = stamp(point.gps_time);
      return time >= lower && time <= at
        && point.speed_source !== "inferred" && Number.isFinite(point.speed_kph) && point.speed_kph > 0;
    }).map(point => point.terminal_id));
    return positions.filter(position => active.has(position.terminal_id) && !referenceKinds.has(position.kind)
      && observations.has(key(position.observation || position.point))).map(position => position.point);
  }
  followActivePlayback(positions) {
    if (!this.activeFitEnabled() || !this.replay || this.activeFitCursor === this.replay.cursor) return;
    // Cap camera work at five updates per second, but always fit the final replay instant.
    if (performance.now() - this.activeFitAt < 200 && this.replay.cursor !== this.replay.times[this.replay.end]) return;
    this.fitRange(false, positions);
  }
  start() {
    this.scene = new MapScene(this);
    this.customWindow = new CustomReportWindow(this);
    this.playbackActivity = new ActivityStrip("replay-activity", "Corrected GPS");
    window.matchMedia?.("(prefers-reduced-motion: reduce)").addEventListener("change", event => {
      if (event.matches) this.stopCardMotion();
    });
    const today = Date.now();
    el("history-from").value = inputIST(today - DAY);
    el("history-to").value = inputIST(today);
    const click = (id, callback) => el(id).addEventListener("click", callback);
    click("sync-now", () => this.request());
    click("retry-request", () => this.request({history: this.wantHistory}));
    el("auto-sync").addEventListener("change", () => this.syncStatus());
    el("history-window").addEventListener("change", () => {
      const custom = el("history-window").value === "custom";
      el("custom-window").hidden = !custom;
      if (custom) this.customWindow.open();
      else this.applyHistory();
    });
    el("replay-window").addEventListener("change", () => {
      this.replayScope = el("replay-window").value;
      this.request({history: true});
    });
    el("history-form").addEventListener("submit", event => { event.preventDefault(); this.applyHistory(); });
    click("history-reload", () => { this.cursors = [null]; this.page = 0; this.pageWindow = null; this.request({history: true}); });
    click("history-older", () => {
      if (!this.history?.pagination.has_more || this.busy) return;
      this.pageWindow = this.history.filters;
      this.cursors = [...this.cursors.slice(0, this.page + 1), this.history.pagination.next_before_id];
      this.page += 1; this.request({history: true, activity: false});
    });
    click("history-newer", () => { if (this.page && !this.busy) { this.page -= 1; this.request({history: true, activity: false}); } });
    click("mode-live", () => this.chooseMode("live"));
    click("mode-playback", () => this.chooseMode("playback"));
    click("fit-view", () => {
      const period = el("history-window").value;
      if (period !== this.query.window || (period === "custom"
        && (el("history-from").value !== this.query.from || el("history-to").value !== this.query.to))) {
        this.applyHistory();
      } else if (this.wantHistory) {
        this.request({history: true});
      } else {
        this.fitRange();
      }
    });
    el("fit-active-only").addEventListener("change", () => this.fitRange());
    click("replay-play", () => this.togglePlay());
    click("replay-reset", () => {
      if (!this.replay) return;
      this.pause(); this.replay.setRange(0, this.replay.times.length - 1); this.rangeChanged();
    });
    el("replay-cursor").addEventListener("input", () => {
      this.pause(); this.replay.cursor = Number(el("replay-cursor").value); this.chooseMode("playback"); this.renderTimeline();
    });
    el("replay-cursor").addEventListener("keydown", event => {
      const keys = ["ArrowLeft", "ArrowRight", "ArrowDown", "ArrowUp", "Home", "End", "PageUp", "PageDown"];
      if (!keys.includes(event.key) || !this.replay?.times.length) return;
      event.preventDefault();
      this.pause();
      const times = this.replay.times.slice(this.replay.start, this.replay.end + 1);
      const ahead = ["ArrowRight", "ArrowUp", "PageUp"].includes(event.key);
      const candidates = times.filter(time => ahead ? time > this.replay.cursor : time < this.replay.cursor);
      this.replay.cursor = event.key === "Home" ? times[0] : event.key === "End" ? times[times.length - 1]
        : ahead ? candidates[0] ?? times[times.length - 1] : candidates[candidates.length - 1] ?? times[0];
      this.chooseMode("playback"); this.renderTimeline();
    });
    for (const [id, isStart] of [["replay-start", true], ["replay-end", false]]) {
      el(id).addEventListener("input", () => {
        if (!this.replay) return;
        this.pause();
        const value = Number(el(id).value);
        this.replay.setRange(isStart ? value : Math.min(value, this.replay.start),
          isStart ? Math.max(value, this.replay.end) : value);
        this.rangeChanged();
      });
    }
    el("quality-markers").addEventListener("change", () => this.scene.drawHistory());
    for (const id of ["fleet-sort", "fleet-order"]) el(id).addEventListener("change", () => this.renderFleet());
    click("selection-all", () => this.applySelection(new Set(), true));
    click("selection-none", () => this.applySelection(new Set()));
    click("diagnostics-open", () => { this.renderDiagnostics(); el("diagnostics-dialog").showModal(); });
    click("logs-open", () => { el("events-dialog").showModal(); this.loadEvents(true); });
    click("events-refresh", () => this.loadEvents(true));
    click("events-older", () => {
      if (this.events.busy || !this.events.data?.pagination.has_older) return;
      this.events.cursors = [...this.events.cursors.slice(0, this.events.page + 1), this.events.data.pagination.next_before_id];
      this.events.page += 1; this.loadEvents();
    });
    click("events-newer", () => { if (!this.events.busy && this.events.page) { this.events.page -= 1; this.loadEvents(); } });
    for (const id of ["event-status", "event-limit"]) el(id).addEventListener("change", () => this.loadEvents(true));
    document.querySelectorAll("[data-close]").forEach(button => button.addEventListener("click", () => el(button.dataset.close).close()));
    el("report-dialog").addEventListener("close", () => { this.report = null; });
    window.setInterval(() => { if (el("auto-sync").checked) this.request(); }, 30000);
    window.setInterval(() => { if (this.data) { this.renderFleet(); this.scene.renderPositions(); } }, 1000);
    this.request({history: true});
  }
  parameters() {
    const params = new URLSearchParams();
    [...this.selection].sort().forEach(id => params.append("terminal_id", id));
    if (this.noneSelected) params.set("selection", "none");
    if (this.pageWindow?.scope === "empty") params.set("scope", "empty");
    else if (activeMinimum(this.query.window) && !this.pageWindow) {
      params.set("active_min", String(activeMinimum(this.query.window))); params.set("activity", "1");
    } else if (this.query.window === "all") params.set("scope", "all");
    else {
      const end = this.pageWindow ? stamp(this.pageWindow.to) : this.query.window === "custom" ? parseIST(this.query.to) : Number.isFinite(this.now()) ? this.now() : Date.now();
      const start = this.pageWindow ? stamp(this.pageWindow.from) : this.query.window === "custom" ? parseIST(this.query.from) : end - Number(this.query.window) * HOUR;
      const error = reportWindowError(start, end);
      if (error) throw new Error(error);
      params.set("from", new Date(start).toISOString()); params.set("to", new Date(end).toISOString());
    }
    // Let the server choose its configured safe page size rather than assuming a 500-row ceiling.
    if (this.cursors[this.page]) params.set("before_id", String(this.cursors[this.page]));
    return params;
  }
  applyHistory() {
    const previous = this.query;
    const previousPageWindow = this.pageWindow;
    this.pageWindow = null;
    this.query = {window: el("history-window").value, from: el("history-from").value, to: el("history-to").value};
    try { this.parameters(); }
    catch (error) { this.query = previous; this.pageWindow = previousPageWindow; this.showError(error.message); return; }
    this.replayScope = "window";
    el("replay-window").value = "window";
    this.cursors = [null]; this.page = 0;
    this.request({history: true});
  }
  request({history = false, activity = history} = {}) {
    if (history) {
      this.revision += 1; this.wantHistory = true; this.pending = true; this.pause();
      this.wantActivity = this.wantActivity || activity;
      this.historyInspectionRevision = this.scene.inspectionRevision;
    }
    if (this.busy) return this.flight;
    this.busy = true;
    this.flight = this.drain();
    return this.flight;
  }
  async drain() {
    do {
      this.pending = false;
      const revision = this.revision;
      const inspectionRevision = this.wantHistory ? this.historyInspectionRevision : this.scene.inspectionRevision;
      this.syncStatus();
      try {
        const params = this.parameters();
        params.set("fleet", "all");
        const includeActivity = this.wantActivity || !this.history;
        if (includeActivity) params.set("activity", "1");
        const includePlayback = (this.wantHistory || !this.history) && !this.noneSelected;
        if (includePlayback) params.set("playback", this.replayScope);
        if (this.noneSelected) params.set("limit", "1");
        const response = await fetch(`/api/dashboard?${params}`, {credentials: "same-origin",
          headers: {Accept: "application/json"}, signal: AbortSignal.timeout(15000)});
        if (revision !== this.revision) continue;
        const snapshot = await response.json();
        if (revision !== this.revision) continue;
        if (!response.ok) throw new Error(snapshot.error || `Dashboard unavailable (HTTP ${response.status}).`);
        if (!Array.isArray(snapshot.observed_buses)) throw new Error("Complete observed-bus inventory is missing from the server response.");
        if (includeActivity && (snapshot.activity?.bucket_seconds !== 600
          || !Array.isArray(snapshot.activity.receive?.bins) || !Array.isArray(snapshot.activity.playback?.bins)
          || (params.has("active_min") && !snapshot.activity.resolved))) {
          throw new Error("Ten-minute activity is missing from the server response. No fallback period was loaded.");
        }
        if (includePlayback && (!Array.isArray(snapshot.playback?.locations)
          || !Array.isArray(snapshot.playback?.trails) || !Array.isArray(snapshot.playback?.buses))) {
          throw new Error("Per-bus playback history is missing from the server response.");
        }
        this.accept(snapshot, this.wantHistory || !this.history, inspectionRevision !== this.scene.inspectionRevision);
        this.wantHistory = false;
        this.wantActivity = false;
        this.failed = false;
        el("request-error").hidden = true;
      } catch (error) {
        if (revision === this.revision) {
          this.failed = true;
          this.showError(`Could not update the dashboard. ${error.message} Previously loaded data is retained; it is not a fresh snapshot.`);
        }
      }
    } while (this.pending);
    this.busy = false;
    this.syncStatus();
    this.pageButtons();
  }
  showError(message) { put("request-error-text", message); el("request-error").hidden = false; }
  syncStatus() {
    put("sync-status", this.busy ? "Fetching a read-only snapshot..." : this.failed ? "Update failed / previous snapshot retained"
      : !el("auto-sync").checked ? "Auto-update paused / ages still tick"
        : this.mode === "playback" ? "Contact updates every 30s / replay stays fixed" : "Contact updates every 30s / not a push stream");
    el("sync-now").disabled = this.busy;
    if (this.failed) put("service-state", "Service status unconfirmed");
    this.pageButtons();
  }
  accept(snapshot, replaceHistory, preserveView = false) {
    if (this.noneSelected) snapshot = this.emptySnapshot(snapshot);
    this.data = snapshot;
    this.clock = {server: stamp(snapshot.generated_at), monotonic: performance.now()};
    const ids = [...new Set((snapshot.terminals || []).map(item => item.terminal_id))].sort();
    this.labels = new Map(ids.map((id, index) => [id, `Bus ${index + 1}`]));
    document.querySelectorAll("[data-terminal-label]").forEach(node => {
      node.textContent = this.label(node.dataset.terminalLabel);
    });
    document.querySelectorAll("[data-report-terminal]").forEach(node => {
      node.setAttribute("aria-label", `Inspect ${this.label(node.dataset.reportTerminal)} report at ${formatIST(node.dataset.reportTime)}`);
    });
    el("preview-notice").hidden = snapshot.preview !== true;
    if (snapshot.preview) el("preview-notice").lastElementChild.textContent = snapshot.map?.external_tiles_enabled
      ? "Sample terminals only. No physical bus or AWS connection. External basemap requests are enabled."
      : "Sample terminals only. No physical bus, AWS connection, or external map tiles.";
    put("service-state", snapshot.server?.ready ? "Service ready" : "Service not ready");
    put("snapshot-time", `Snapshot ${formatIST(snapshot.generated_at)}`);
    this.scene.configure(snapshot.map);
    if (replaceHistory) {
      if (snapshot.activity) {
        this.activity = {...snapshot.activity,
          resolved: snapshot.activity.resolved || (activeMinimum(this.query.window) ? this.currentActivity()?.resolved : null)};
        this.activitySelection = this.selectionKey();
      }
      if (activeMinimum(this.query.window)) this.pageWindow = snapshot.filters;
      this.history = snapshot;
      this.replayData = snapshot.playback || snapshot;
      this.displayPage = this.page;
      this.replay = new HistoryTrack(this.replayData, this.replayData.scope === "window" ? snapshot.filters : null);
      put("replay-gap-note", "");
      this.renderHistory();
      this.renderTimeline();
      this.fitRange(preserveView);
      this.scene.drawHistory();
    }
    this.renderFleet();
    this.customWindow?.renderLandmarks();
    this.scene.renderPositions();
  }
  renderFleet() {
    const buses = this.selectedBuses(), now = this.now();
    const order = [...this.observedBuses()].sort((a, b) =>
      Number(this.isSelected(b.terminal_id)) - Number(this.isSelected(a.terminal_id))
      || busOrder(a, b, el("fleet-sort").value, el("fleet-order").value, this.labels, now));
    const list = el("fleet-list");
    const before = new Map([...this.cards].map(([id, card]) => [id, card.getBoundingClientRect()]));
    const focused = list.contains(document.activeElement) ? document.activeElement : null;
    const scrollTop = list.scrollTop;
    put("known-count", number(this.data.terminals?.length, "", 0));
    put("selected-summary", this.noneSelected ? "No buses selected" : this.selection.size ? `${buses.length} in this workspace` : "All observed identities");
    put("recent-count", number(buses.filter(bus => recentContact(bus.last_ping, now)).length, "", 0));
    put("no-fix-count", number(buses.filter(bus => !usableFix(bus.latest_location)).length, "", 0));
    const summary = `${buses.length} of ${order.length} selected / selected buses first`;
    if (el("selection-summary").textContent !== summary) put("selection-summary", summary);
    const ids = new Set(order.map(bus => bus.terminal_id));
    for (const [id, card] of this.cards) if (!ids.has(id)) {
      this.cardAnimations.get(id)?.cancel(); this.cardAnimations.delete(id);
      card.remove(); this.cards.delete(id); this.cardControls.delete(id);
    }
    if (!order.length) {
      list.replaceChildren(element("div", "empty", "No retained terminal activity. This does not establish a physical bus's state."));
      return;
    }
    el("fleet-list").querySelectorAll(".empty").forEach(node => node.remove());
    for (const bus of order) {
      let card = this.cards.get(bus.terminal_id);
      if (!card) {
        card = element("article", "bus-card"); card.dataset.bus = bus.terminal_id; card.setAttribute("role", "listitem");
        const label = element("label", "bus-select-label"), checkbox = element("input", "bus-select"), state = element("span");
        checkbox.type = "checkbox"; checkbox.value = bus.terminal_id;
        checkbox.addEventListener("change", () => this.selectBus(bus.terminal_id, checkbox.checked));
        label.append(checkbox, state);
        const report = element("button", "bus-report"); report.type = "button";
        report.addEventListener("click", () => this.openBus(bus.terminal_id));
        card.append(label, report);
        this.cards.set(bus.terminal_id, card);
        this.cardControls.set(bus.terminal_id, {checkbox, state, report});
      }
      const {checkbox, state, report} = this.cardControls.get(bus.terminal_id);
      const selected = this.isSelected(bus.terminal_id);
      checkbox.checked = selected; checkbox.setAttribute("aria-label", `Include ${this.label(bus.terminal_id)} in maps, reports and events`);
      state.textContent = selected ? "Selected" : "Not selected";
      card.classList.toggle("is-unselected", !selected);
      const recent = recentContact(bus.last_ping, now);
      const head = element("span", "bus-card-head"), name = element("span", "bus-name");
      name.append(element("i", `contact-dot ${recent ? "recent" : ""}`), element("span", "", this.label(bus.terminal_id)));
      head.append(name, element("span", `contact-state ${recent ? "recent" : ""}`, recent ? "Recent contact" : "No recent contact"));
      const contact = element("span", "bus-contact");
      contact.append(element("span", "", "Last retained ping"), element("strong", "", ageText(bus.last_ping?.received_at, now)));
      contact.title = formatIST(bus.last_ping?.received_at);
      const fix = element("span", "fix-line"), point = bus.latest_location;
      if (!usableFix(point)) fix.append(badge(point ? "Latest report has no usable fix" : "No location received", "warn"));
      else {
        const warnings = quality(point, now, this.data.thresholds);
        fix.append(badge(warnings.length ? warnings[0] : "Usable reported fix", warnings.length ? "warn" : "good"),
          element("span", "", `GPS ${ageText(point.gps_time, now)}`));
      }
      if (bus.last_ping?.accepted === false) fix.append(badge("Last ping rejected", "bad"));
      report.replaceChildren(head, element("span", "terminal-id", bus.terminal_id), contact, fix);
      if (usableFix(point)) report.append(element("span", "fix-coordinate", coordinates(point)));
      report.append(element("span", "bus-detail-link", "Inspect report and device details"));
      report.setAttribute("aria-label", `${this.label(bus.terminal_id)} / ${recent ? "recent contact" : "no recent contact"} / ${usableFix(point) ? "usable latest fix" : "no usable latest fix"}. Inspect report.`);
      card.setAttribute("aria-label", `${this.label(bus.terminal_id)} / ${selected ? "selected" : "not selected"}`);
    }
    const reordered = order.some((bus, index) => list.children[index] !== this.cards.get(bus.terminal_id));
    if (!reordered) return;
    // FLIP starts at each card's current painted position, even during an interrupted slide.
    this.stopCardMotion();
    order.forEach((bus, index) => {
      const card = this.cards.get(bus.terminal_id);
      card.style.zIndex = "";
      if (list.children[index] !== card) list.insertBefore(card, list.children[index] || null);
    });
    list.scrollTop = scrollTop;
    if (focused && document.activeElement !== focused) focused.focus({preventScroll: true});
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
    const after = new Map([...this.cards].map(([id, card]) => [id, card.getBoundingClientRect()]));
    this.cards.forEach((card, id) => {
      const first = before.get(id), last = after.get(id);
      if (!first || typeof card.animate !== "function") return;
      const x = first.left - last.left, y = first.top - last.top;
      if (Math.abs(x) < .5 && Math.abs(y) < .5) return;
      card.style.zIndex = "1";
      const animation = card.animate([{transform: `translate(${x}px, ${y}px)`}, {transform: "translate(0, 0)"}],
        {duration: 320, easing: "cubic-bezier(.2,.8,.2,1)"});
      this.cardAnimations.set(id, animation);
      animation.onfinish = () => {
        if (this.cardAnimations.get(id) !== animation) return;
        this.cardAnimations.delete(id); card.style.zIndex = "";
      };
    });
  }
  stopCardMotion() {
    this.cardAnimations.forEach(animation => animation.cancel());
    this.cardAnimations.clear();
    this.cards.forEach(card => { card.style.zIndex = ""; });
  }
  fitRange(preserveView = false, positions) {
    if (!this.scene) return;
    const active = this.activeFitEnabled();
    const points = active ? this.activeRangePoints(positions) : this.rangePoints();
    this.scene.fit(points, preserveView);
    this.activeFitCursor = active ? this.replay?.cursor : null;
    this.activeFitAt = performance.now();
    el("active-fit-note").hidden = !active;
    const note = `${points.length ? `Following ${points.length} active ${points.length === 1 ? "bus" : "buses"}.`
      : "No active buses in the trailing window. View unchanged."} Active means a usable OBU moving report in the previous 10 replay minutes, including this instant. Loaded history only; partial routes can miss activity. Uncheck to fit the whole selected range.`;
    if (el("active-fit-note").textContent !== note) put("active-fit-note", note);
    this.describeMode();
  }
  describeMode() {
    put("mode-explanation", this.mode === "live"
      ? "Live markers use each bus's latest accepted report, not the history cursor. A usable fix may still be stale."
      : (this.activeFitEnabled()
        ? "The camera follows current replay positions of buses with loaded moving reports in the previous 10 GPS minutes. Other selected buses remain available for inspection and may be off-screen. "
        : "Zoom fits tracks received in the selected report window; older replay positions may be off-screen. ")
      + "Blue-grey dashed labels are reference only, not positions at the replay clock; brown labels hold observations across gaps. Lines: grey <1, blue <20, teal <40, orange 40+ km/h (reported/inferred speed, not current motion).");
  }
  chooseMode(mode) {
    const wasActive = this.activeFitEnabled();
    if (mode === "live") this.pause();
    this.mode = mode;
    el("mode-live").setAttribute("aria-pressed", String(mode === "live"));
    el("mode-playback").setAttribute("aria-pressed", String(mode === "playback"));
    el("fit-active-control").hidden = mode !== "playback";
    el("active-fit-note").hidden = !this.activeFitEnabled();
    put("map-heading", mode === "live" ? "Latest reported positions" : "Replay the reported trail");
    put("map-mode-label", mode === "live" ? "LATEST ACCEPTED REPORTS" : "HISTORICAL PLAYBACK");
    this.describeMode();
    if (wasActive || this.activeFitEnabled()) this.fitRange();
    else this.scene.restore();
    this.scene.drawHistory();
    this.scene.renderPositions();
    this.syncStatus();
  }
  rangeChanged() {
    this.chooseMode("playback");
    this.renderTimeline();
    this.fitRange();
    this.scene.drawHistory();
    this.scene.renderPositions();
  }
  renderTimeline() {
    const track = this.replay;
    if (!track) return;
    const start = track.times[track.start], end = track.times[track.end];
    const enabled = track.times.length > 1 && start < end;
    for (const [id, value] of [["replay-start", track.start], ["replay-end", track.end]]) {
      const input = el(id); input.max = String(Math.max(0, track.times.length - 1)); input.value = String(value); input.disabled = track.times.length < 2;
      input.setAttribute("aria-valuetext", formatIST(track.times[value]));
    }
    const cursor = el("replay-cursor");
    cursor.min = String(start ?? 0); cursor.max = String(end ?? 0); cursor.value = String(track.cursor); cursor.disabled = !enabled;
    cursor.setAttribute("aria-valuetext", formatIST(track.cursor || NaN));
    this.playbackActivity?.set(this.currentActivity()?.playback || null, start, end);
    if (this.playbackActivity && track.times.length) {
      cursor.setAttribute("aria-valuetext", `${formatIST(track.cursor)} / ${this.playbackActivity.describe(track.cursor)}`);
    }
    el("replay-play").disabled = !enabled;
    el("replay-reset").disabled = track.times.length < 2;
    put("range-first", Number.isFinite(start) ? formatIST(start) : "No fixes");
    put("range-last", Number.isFinite(end) ? formatIST(end) : "No fixes");
    put("range-start-time", Number.isFinite(start) ? formatIST(start) : "No fixes");
    put("range-end-time", Number.isFinite(end) ? formatIST(end) : "No fixes");
    put("replay-time", track.times.length ? formatIST(track.cursor) : "No fixes");
    put("replay-summary", !track.times.length ? this.noneSelected ? "No buses selected." : "No positioned fixes in the selected replay history."
      : track.times.length === 1 ? "One GPS instant / observation only, no animation."
        : `${this.selectedBuses().length} selected buses / ${[...track.byBus.keys()].filter(id => this.isSelected(id)).length} with loaded history / ${track.pointsInRange().filter(point => this.isSelected(point.terminal_id)).length} actual fixes in the selected range`);
  }
  renderReplayObservations(positions) {
    el("replay-observations").hidden = this.mode !== "playback";
    if (this.mode !== "playback") return;
    const cards = positions.map(position => {
      const item = element("div", "replay-observation");
      item.dataset.bus = position.terminal_id;
      item.append(element("strong", "", `${this.label(position.terminal_id)} / ${referenceKinds.has(position.kind) ? `REFERENCE ONLY - ${referenceText(position.kind)}` : position.kind === "held" ? "HELD - reporting gap or end of track" : position.kind}`),
        element("p", "", `${coordinates(position.point)} / ${speedText(position.point)}`),
        element("p", "", `Observation ${formatIST(position.point.gps_time)} / received ${formatIST(position.point.received_at)}`),
        element("p", "", `${routeText(position.point)} / direction ${number(position.point.direction_degrees, "deg", 0)}`));
      return item;
    });
    const placed = new Set(positions.map(position => position.terminal_id));
    for (const bus of this.selectedBuses()) {
      if (placed.has(bus.terminal_id)) continue;
      const item = element("div", "replay-observation");
      item.dataset.bus = bus.terminal_id;
      item.append(element("strong", "", `${this.label(bus.terminal_id)} / UNPLACED`),
        element("p", "", "No usable reported coordinates in this snapshot. No map position has been invented."));
      cards.push(item);
    }
    el("replay-observations").replaceChildren(...cards);
  }
  pause() {
    if (this.animation != null) cancelAnimationFrame(this.animation);
    this.animation = null;
    if (typeof document !== "undefined") put("replay-play", "Play");
  }
  togglePlay() {
    if (this.animation != null) { this.pause(); return; }
    if (!this.replay || this.replay.times.length < 2 || this.replay.start === this.replay.end) return;
    this.chooseMode("playback");
    if (this.replay.cursor >= this.replay.times[this.replay.end]) {
      this.replay.cursor = this.replay.times[this.replay.start];
      if (this.activeFitEnabled()) this.fitRange();
    }
    let previous = performance.now();
    put("replay-play", "Pause");
    const advance = now => {
      const delta = Math.max(0, now - previous);
      previous = now;
      const skipped = this.replay.step(delta * Number(el("replay-rate").value), el("replay-skip-gaps").checked,
        (this.history?.thresholds?.route_gap_seconds ?? 300) * 1000);
      if (skipped) put("replay-gap-note", `Skipped ${number(skipped / 60000, "minutes")} with no reports from any selected bus. The clock moved to the next actual observation.`);
      this.renderTimeline(); this.scene.renderPositions();
      if (this.replay.cursor >= this.replay.times[this.replay.end]) this.pause();
      else this.animation = requestAnimationFrame(advance);
    };
    this.animation = requestAnimationFrame(advance);
  }
  renderHistory() {
    const data = this.history, filter = data.filters || {};
    const sameSelection = this.noneSelected || JSON.stringify([...this.selection].sort()) === JSON.stringify([...(filter.terminal_ids || [])].sort());
    const counts = sameSelection ? data.counts || {} : {};
    const resolved = this.currentActivity()?.resolved;
    put("activity-period-note", resolved ? !resolved.matched
      ? `No matching active period: at least ${resolved.minimum_buses} selected buses with moving reports per ten-minute receive bucket. Live remains independent.`
      : `Latest consecutive receive-time buckets with at least ${resolved.minimum_buses} selected buses. ${resolved.clamped ? "Run exceeds 31 days: showing only the final 31-day segment. " : ""}${resolved.partial_last_bucket ? "Final bucket is still partial at the snapshot. " : ""}Inclusive report end excludes the next bucket.`
      : "Activity counts selected buses with actual moving reports, not contact or inferred travel.");
    if (this.currentActivity()?.receive.truncated || this.currentActivity()?.playback.truncated) {
      el("activity-period-note").textContent += " Activity output truncated: older uncovered time is unavailable, not zero. Latest-period search still inspected all retained movement.";
    }
    put("history-scope", `${this.selectionText()} / ${filter.scope === "empty" ? "No matching active period"
      : filter.scope === "all" ? "All retained receive time"
      : `${formatIST(filter.from)} to ${formatIST(filter.to)}`} / ${sameSelection ? "counts cover the full window, not just this page" : "selection changed / counts awaiting refresh"}.`);
    el("window-counts").replaceChildren(...[["received", "Frames received"], ["accepted", "Frames accepted"], ["rejected", "Frames rejected"],
      ["locations", "Distinct location reports"], ["duplicates", "Duplicate arrivals"], ["timestamp_conflicts", "Timestamp conflicts"]].map(([key, label]) => {
      const item = element("div"); item.append(element("strong", "", number(counts[key], "", 0)), element("span", "", label)); return item;
    }));
    const rows = (data.locations || []).filter(point => this.isSelected(point.terminal_id));
    const replay = data.playback;
    put("map-history-scope", this.noneSelected ? "No buses selected."
      : replay ? `Replay: ${replay.scope === "all" ? "all retained time / explicit override" : "report time window"} / ${replay.locations.filter(point => this.isSelected(point.terminal_id)).length} reports loaded separately per bus / newest ${replay.per_bus_limit} maximum per bus${replay.buses.some(bus => this.isSelected(bus.terminal_id) && bus.has_more) ? " / partial history" : ""}. ${replay.scope === "window" && filter.scope !== "all" ? "Playback GPS time stays inside the selected period. " : ""}Report-table pagination does not restrict replay.`
        : `Replay / viewport: ${rows.length} of ${number(counts.locations, "", 0)} retained reports in this window${data.pagination?.has_more || this.page ? " / partial history" : ""}. Live reports are independent.`);
    put("history-page-note", `${rows.length} of ${number(counts.locations, "", 0)} reports / ${data.pagination?.has_more ? "more pages available" : "end of this result"} / not a complete trip`);
    put("history-frozen-note", `Snapshot ${formatIST(data.generated_at)}. Report rows use this bounded page; replay uses separate per-bus history. Contact updates do not replace either.`);
    const rowNodes = rows.map((point, index) => {
      const row = element("div", "report-row");
      for (const [label, value] of [["Bus", this.label(point.terminal_id)], ["GPS / IST", formatIST(point.gps_time)],
        ["Coordinates", coordinates(point)], ["Speed", number(point.speed_kph, "km/h")],
        ["Quality", quality(point, stamp(data.generated_at), data.thresholds).join(", ") || "No flagged issue at snapshot"]]) {
        const cell = element("div"); cell.append(element("small", "", label), label === "Bus" ? this.labelNode(point.terminal_id) : element("span", "", value)); row.append(cell);
      }
      const button = element("button", "outline compact", "Inspect"); button.type = "button"; button.dataset.report = String(index);
      button.dataset.reportTerminal = point.terminal_id; button.dataset.reportTime = point.gps_time;
      button.setAttribute("aria-label", `Inspect ${this.label(point.terminal_id)} report at ${formatIST(point.gps_time)}`);
      button.addEventListener("click", () => this.openLocation(point, "HISTORICAL LOCATION REPORT"));
      row.append(button); return row;
    });
    el("history-records").replaceChildren(...(rows.length ? rowNodes : [element("div", "empty", "No accepted location reports in this receive-time window/page. Current contact remains independent.")]));
    this.pageButtons();
  }
  pageButtons() {
    el("history-older").disabled = this.busy || this.failed || !this.history?.pagination?.has_more;
    el("history-newer").disabled = this.busy || this.failed || this.page === 0;
    put("page-number", `Page ${this.displayPage + 1}`);
  }
  selectBus(id, selected) {
    const checked = new Set(this.selectedBuses().map(bus => bus.terminal_id));
    if (selected) checked.add(id); else checked.delete(id);
    this.applySelection(checked);
  }
  applySelection(checked, all = false) {
    this.noneSelected = !checked.size && !all;
    this.selection = all || (checked.size && checked.size === this.data?.terminals?.length)
      ? new Set() : checked;
    this.cursors = [null]; this.page = 0; this.pageWindow = null;
    if (this.customWindow?.domain) {
      this.customWindow.activityData = null;
      this.customWindow.syncDates();
    }
    if (this.data) {
      if (this.noneSelected) this.accept(this.emptySnapshot(this.data), true);
      this.renderFleet();
      this.customWindow?.renderLandmarks();
      if (this.history) this.renderHistory();
      this.renderTimeline();
      this.scene.drawHistory();
      this.scene.renderPositions();
      this.fitRange();
    }
    if (el("events-dialog").open) this.loadEvents(true);
    this.request({history: true});
  }
  openBus(id) {
    this.report = {kind: "current", id};
    this.renderCurrentReport(id);
    if (!el("report-dialog").open) el("report-dialog").showModal();
  }
  renderCurrentReport(id) {
    const bus = this.observedBuses().find(item => item.terminal_id === id);
    put("report-context", "CURRENT ACTIVITY / SNAPSHOT AT OPENING");
    el("report-title").replaceChildren(this.labelNode(id), document.createTextNode(" / latest report"));
    const container = el("report-content");
    container.replaceChildren(element("p", "terminal-id", id));
    container.append(element("p", "micro", `Snapshot ${formatIST(this.data?.generated_at)} / independent of history. Close and reopen to inspect a newer snapshot.`));
    if (!bus) { container.append(element("p", "empty", "This terminal is outside the current selection.")); return; }
    container.append(detailBlock("Last retained ping", facts([
      ["Received / IST", formatIST(bus.last_ping?.received_at)], ["Age at inspection", ageText(bus.last_ping?.received_at, this.now())],
      ["Message ID", bus.last_ping?.message_id], ["Accepted", truth(bus.last_ping?.accepted)], ["Rejection code", bus.last_ping?.error_code ?? "None reported"],
    ]), "A ping may be rejected. It proves neither authentication nor a connected socket."));
    container.append(this.locationDetails(bus.latest_location, this.now(), this.data.thresholds));
    const device = this.data.device_details?.find(item => item.terminal_id === id);
    if (!device && !this.isSelected(id)) container.append(element("p", "micro", "Select this bus to load device and registration details."));
    const terminal = this.data.terminals?.find(item => item.terminal_id === id);
    container.append(disclosure("Device identity and retained-frame totals", this.deviceDetails(device, terminal)));
    container.append(element("p", "report-caution", "Body-clock interpretation is not a firmware timezone read-back. Supply voltage and vendor counters are not verified health indicators."));
  }
  openLocation(point, context, now = stamp(this.history?.generated_at), thresholds = this.history?.thresholds) {
    this.report = {kind: "history", point};
    put("report-context", context);
    el("report-title").replaceChildren(this.labelNode(point.terminal_id), document.createTextNode(" / report evidence"));
    el("report-content").replaceChildren(element("p", "terminal-id", point.terminal_id),
      this.locationDetails(point, now, thresholds));
    if (!el("report-dialog").open) el("report-dialog").showModal();
  }
  locationDetails(point, now, thresholds) {
    const body = element("div");
    if (!point) { body.append(element("div", "empty", "No accepted location report has been received. No position or motion is assumed.")); return body; }
    const usable = usableFix(point), overview = element("div", `report-overview ${usable ? "" : "no-fix"}`);
    overview.append(element("strong", "", usable ? coordinates(point) : "No usable fix in this report"),
      element("p", "", `GPS/body time ${formatIST(point.gps_time)}`),
      element("p", "", `Received ${formatIST(point.received_at)}`));
    if (!usable) overview.append(element("p", "", `Reported coordinates: ${coordinates(point)}. An older valid report is not substituted.`));
    const warnings = quality(point, now, thresholds), list = element("div", "quality-list");
    warnings.forEach(text => list.append(badge(text, "warn")));
    if (!warnings.length) list.append(badge("No flagged issue at this snapshot", "good"));
    overview.append(list); body.append(overview);
    body.append(detailBlock("Reported motion and position", facts([
      ["Speed", speedText(point)], ["Recorder speed", number(point.recorder_speed_kph, "km/h")],
      ["Heading", number(point.direction_degrees, "deg", 0)], ["Altitude", number(point.altitude_m, "m", 0)],
      ["Mileage", number(point.mileage_km, "km")], ["ACC / ignition flag", point.acc_on == null ? UNKNOWN : point.acc_on ? "Reported on" : "Reported off"],
      ["Positioned flag", truth(point.positioned)], ["Route", routeText(point)], ["Route source", point.route_source ?? (point.route_number != null ? "OBU" : "Unavailable")],
    ]), "Values describe this report only. Zero speed is not proof that a bus is currently parked."));
    body.append(detailBlock("Time and reception quality", facts([
      ["GPS age at snapshot / inspection", ageText(point.gps_time, now)],
      ["API GPS age at snapshot", number(point.gps_age_seconds, "s", 3)],
      ["Receive minus GPS time", number(point.receive_delay_seconds, "s", 3)],
      ["Body-clock UTC offset", number(point.gps_utc_offset_minutes, "minutes", 0)],
      ["Clock interpretation", point.gps_timezone_configured ? "Configured dashboard-only correction / not independent firmware verification" : "Legacy UTC assumption / unverified clock basis"],
      ["Satellites", number(point.satellite_count, "", 0)], ["Wireless signal", number(point.signal_strength, "raw units", 0)],
      ["Supply voltage", `${number(point.supply_voltage_v, "V")} / unverified Chemito 0x42 divided by 10 inference`],
      ["API voltage inference flag", truth(point.supply_voltage_inferred)],
    ]), "IST is the display timezone, not proof of the OBU's wire-clock timezone. No signal percentage or battery-health score is inferred."));
    body.append(disclosure("Protocol flags and extension inventory", facts([
      ["Alarm word", `${point.alarm_hex ?? UNKNOWN} / decimal ${number(point.alarm, "", 0)}`],
      ["Active alarm bit positions", Array.isArray(point.alarm_active_bits) ? point.alarm_active_bits.join(", ") || "None" : UNKNOWN],
      ["Status word", `${point.status_hex ?? UNKNOWN} / decimal ${number(point.status, "", 0)}`],
      ["Active status bit positions", Array.isArray(point.status_active_bits) ? point.status_active_bits.join(", ") || "None" : UNKNOWN],
      ["Extended vehicle signal bits", number(point.extended_vehicle_signals, "", 0)],
      ["All API quality flags", point.flags ? Object.entries(point.flags).map(([key, value]) => `${key}: ${truth(value)}`).join("\n") : UNKNOWN],
      ["Location extensions / no payload values", (point.location_extensions || []).map(item => `${item.id} / ${item.name} / ${item.bytes} bytes`).join("\n") || "None supplied"],
    ])));
    return body;
  }
  deviceDetails(device, terminal) {
    const body = element("div"), reg = device?.registration;
    body.append(facts([
      ["Terminal", device?.terminal_id ?? terminal?.terminal_id], ["Retained accepted frames / all time", number(terminal?.accepted_frames, "", 0)],
      ["Retained rejected frames / all time", number(terminal?.rejected_frames, "", 0)], ["Last retained frame", formatIST(terminal?.last_received_at)],
    ]));
    body.append(detailBlock("Registration", reg ? facts([
      ["Manufacturer", reg.manufacturer], ["Model", reg.terminal_model], ["Hardware ID", reg.terminal_hardware_id],
      ["Plate", reg.plate], ["Plate colour code", reg.plate_colour], ["Province code", reg.province], ["City code", reg.city],
      ["Registration received", formatIST(reg.received_at)],
    ]) : element("p", "", "No accepted registration fields available.")));
    const vendor = device?.vendor_status, window = device?.time_window;
    body.append(detailBlock("Vendor fields / meanings unverified", facts([
      ["Vendor ES integer", vendor?.es], ["ES received", formatIST(vendor?.received_at)], ["ES meaning unverified flag", truth(vendor?.meaning_unverified)],
      ["Vendor window start / as supplied", window?.window_start], ["Vendor window end / as supplied", window?.window_end],
      ["Vendor counters / meaning unverified", window?.counters?.join(", ")],
      ["Window received", formatIST(window?.received_at)], ["Window meaning unverified flag", truth(window?.meaning_unverified)],
      ["Unknown location extensions", device?.unknown_location_extensions?.map(item => `${item.id}: ${item.bytes} bytes`).join("\n") || "None supplied"],
    ]), "Vendor window strings retain the API representation; the location clock correction does not apply to them. No route or CAN meaning is assigned to undecoded bytes."));
    return body;
  }
  renderDiagnostics() {
    const out = el("diagnostics-content");
    if (!this.data) { out.replaceChildren(element("p", "empty", "No snapshot available yet.")); return; }
    const current = this.data, history = this.history, counts = history?.counts || {}, connection = current.connections || {}, activity = current.device_activity || {};
    out.replaceChildren(detailBlock("Service / latest snapshot", facts([
      ["Snapshot generated", formatIST(current.generated_at)], ["Ready", truth(current.server?.ready)], ["Database", current.server?.database],
      ["Listeners", current.server?.listeners?.join(", ") || "None reported"], ["Configured devices", number(current.server?.configured_devices, "", 0)],
    ])));
    out.prepend(element("p", "micro", "Diagnostics are frozen at opening so disclosures remain stable. Close and reopen for the latest fetched snapshot."));
    out.append(detailBlock("Connections / current process only", facts([
      ["Active now", number(connection.active, "", 0)], ["Opened since start", number(connection.opened_since_start, "", 0)],
      ["Rejected since start", number(connection.rejected_since_start, "", 0)], ["Closed since start", number(connection.closed_since_start, "", 0)],
      ["API scope", connection.scope],
    ]), "These totals are not filtered to the history window or selected buses. They reset with the server process."));
    out.append(detailBlock("Selected terminals / latest persisted activity", facts([
      ["Last frame", formatIST(activity.last_frame_at)], ["Last accepted frame", formatIST(activity.last_accepted_at)],
      ["Last successful authentication", formatIST(activity.last_authentication_at)], ["Last accepted heartbeat", formatIST(activity.last_heartbeat_at)],
      ["Last accepted location message", formatIST(activity.last_location_at)],
    ]), "All retained time, independent of the history filter. These are aggregate latest timestamps, not per-bus connection state."));
    out.append(detailBlock("History-window message outcomes", facts([
      ["Received", number(counts.received, "", 0)], ["Accepted", number(counts.accepted, "", 0)], ["Rejected", number(counts.rejected, "", 0)],
      ["Authentication attempts", number(counts.auth_attempts, "", 0)], ["Authentication successes", number(counts.auth_successes, "", 0)],
      ["Authentication failures", number(counts.auth_failures, "", 0)], ["Heartbeats accepted", number(counts.heartbeats, "", 0)],
      ["Registrations accepted", number(counts.registrations, "", 0)], ["Distinct locations", number(counts.locations, "", 0)],
      ["Duplicate arrivals", number(counts.duplicates, "", 0)], ["Timestamp conflicts", number(counts.timestamp_conflicts, "", 0)],
      ["Last received in window", formatIST(counts.last_received_at)],
      ["Rejection reasons / top API entries", counts.rejection_reasons?.map(item => `${item.reason}: ${item.count}`).join("\n") || "None"],
    ]), el("history-scope").textContent));
    const messages = element("div");
    for (const item of history?.message_breakdown || []) {
      const row = element("div", "message-row"), identity = element("div", "", `${item.message_id} / ${item.name}`);
      identity.append(element("small", "", `Latest ${formatIST(item.latest_received_at)}`));
      row.append(identity, element("div", "", `${item.received} received / ${item.accepted} accepted / ${item.rejected} rejected`)); messages.append(row);
    }
    if (!messages.children.length) messages.append(element("p", "", "No messages in this window."));
    out.append(disclosure("Message inventory / full selected receive window", messages));
    const aggregate = element("div");
    for (const [key, label] of [["latest_observed_location", "Latest accepted observation across selection"], ["latest_valid_location", "Latest valid observation across selection / may be older"]]) {
      const point = current[key], block = element("div", "detail-section");
      block.append(element("h3", "", label));
      const summary = element("p");
      if (point) summary.append(this.labelNode(point.terminal_id), document.createTextNode(` / ${formatIST(point.gps_time)} / ${coordinates(point)}`));
      else summary.textContent = "No observation";
      block.append(summary);
      if (point) { const button = element("button", "outline", "Inspect aggregate observation"); button.type = "button"; button.addEventListener("click", () => this.openLocation(point, label.toUpperCase(), this.now(), current.thresholds)); block.append(button); }
      aggregate.append(block);
    }
    out.append(disclosure("Aggregate latest observations / not fleet-wide GPS health", aggregate));
    out.append(disclosure("Interpretation thresholds and page metadata", facts([
      ["Stale GPS threshold", number(current.thresholds?.stale_after_seconds, "s", 0)],
      ["Clock-skew threshold", number(current.thresholds?.clock_skew_seconds, "s", 0)],
      ["Route reporting-gap threshold", number(current.thresholds?.route_gap_seconds, "s", 0)],
      ["History page rows / limit", `${history?.pagination?.page_count ?? UNKNOWN} / ${history?.filters?.limit ?? UNKNOWN}`],
      ["Older cursor", history?.pagination?.next_before_id ?? "None"], ["Receive cursor used", history?.filters?.before_id ?? "Newest page"],
    ])));
  }
  loadEvents(reset = false) {
    if (reset) {
      this.events.cursors = [null]; this.events.page = 0; this.events.revision += 1; this.events.pending = true;
    }
    if (this.events.busy) return this.events.flight;
    this.events.busy = true;
    this.events.flight = this.drainEvents();
    return this.events.flight;
  }
  async drainEvents() {
    do {
      this.events.pending = false;
      const revision = this.events.revision;
      const params = new URLSearchParams({status: el("event-status").value, limit: el("event-limit").value});
      [...this.selection].sort().forEach(id => params.append("terminal_id", id));
      if (this.events.cursors[this.events.page]) params.set("before_id", this.events.cursors[this.events.page]);
      el("events-newer").disabled = true; el("events-older").disabled = true;
      put("events-page", "Loading sanitized events...");
      try {
        let payload;
        if (this.noneSelected) payload = {entries: [], pagination: {has_older: false, next_before_id: null}};
        else {
          const response = await fetch(`/api/logs?${params}`, {credentials: "same-origin", headers: {Accept: "application/json"}, signal: AbortSignal.timeout(15000)});
          payload = await response.json();
          if (!response.ok) throw new Error(payload.error || `Event request failed (HTTP ${response.status}).`);
        }
        if (revision !== this.events.revision) continue;
        this.events.data = payload;
        el("events-error").hidden = true;
        put("events-lines", payload.entries.length ? payload.entries.map(item => JSON.stringify(item)).join("\n") : "No retained events match these filters.");
        put("events-scope", `${this.selectionText()} / all retained time. The history time window does NOT filter this viewer.`);
        put("events-page", `Page ${this.events.page + 1} / ${payload.entries.length} safe envelopes / original UTC-qualified timestamps`);
        put("events-redaction", `Fields withheld by API: ${(payload.redacted_fields || []).join(", ")}. No raw protocol bytes or authentication material are shown.`);
      } catch (error) {
        if (revision === this.events.revision) {
          put("events-error", `${error.message} Use Load newest to retry. Previous events, if shown, belong to the previous successful page.`);
          el("events-error").hidden = false;
          put("events-page", "Event request failed");
        }
      }
    } while (this.events.pending);
    this.events.busy = false;
    el("events-newer").disabled = this.events.page === 0 || !el("events-error").hidden;
    el("events-older").disabled = !this.events.data?.pagination?.has_older || !el("events-error").hidden;
  }
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = {stamp, formatIST, inputIST, parseIST, recentContact, usableFix, busOrder, HistoryTrack};
}
const operatorConsole = typeof document === "undefined" ? null : new OperatorConsole();
if (operatorConsole) document.addEventListener("DOMContentLoaded", () => operatorConsole.start());
