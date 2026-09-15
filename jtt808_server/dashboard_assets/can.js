"use strict";

const canElement = id => document.getElementById(id);
const canNode = (tag, text, className = "") => {
  const node = document.createElement(tag);
  node.textContent = text;
  node.className = className;
  return node;
};
const canTime = value => value ? new Intl.DateTimeFormat("en-GB", {
  timeZone: "Asia/Kolkata", day: "2-digit", month: "short", year: "numeric",
  hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
}).format(new Date(value)) + " IST" : "none";
const canSeriesKey = (terminal, reading) => [terminal, reading.channel, reading.source_address,
  reading.destination_address, reading.pgn, reading.spn].join(":");
const canSVG = (tag, attributes, text) => {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, String(value));
  if (text !== undefined) node.textContent = text;
  return node;
};

class CANConsole {
  constructor() {
    this.snapshot = null;
    this.busy = false;
    this.pending = false;
    this.failed = false;
    this.generation = 0;
    this.before = null;
    this.bounds = null;
    this.selected = null;
    this.historyBefore = null;
    this.historyReadings = new Map();
    this.historyScanned = 0;
    this.historyPages = new Set();
    this.plotSeries = new Map();
    this.plotPoints = 0;
    this.plotTruncated = false;
    for (const id of ["can-terminal", "can-window", "can-outcome"]) {
      canElement(id).addEventListener("change", () => this.latest());
    }
    canElement("can-refresh").addEventListener("click", () => this.request());
    canElement("can-latest").addEventListener("click", () => this.latest());
    canElement("can-older").addEventListener("click", () => {
      if (!this.snapshot?.pagination.has_more || this.busy) return;
      canElement("can-auto").checked = false;
      this.before = this.snapshot.pagination.next_before_id;
      this.bounds = this.snapshot.filters;
      this.selected = null;
      canElement("can-reading-scope").value = "page";
      this.generation += 1;
      this.request();
    });
    canElement("can-auto").addEventListener("change", () => {
      if (canElement("can-auto").checked) this.latest();
    });
    canElement("can-id-filter").addEventListener("input", () => this.records());
    canElement("can-reading-scope").addEventListener("change", () => this.signals());
    canElement("can-plot-signal").addEventListener("change", () => this.plots());
    canElement("can-history-all").addEventListener("click", () => {
      canElement("can-window").value = "all";
      this.latest();
    });
    canElement("can-history-older").addEventListener("click", () => {
      if (this.busy || !this.snapshot?.history?.has_more) return;
      canElement("can-auto").checked = false;
      this.historyBefore = this.snapshot.history.next_before_id;
      this.bounds = this.snapshot.filters;
      canElement("can-reading-scope").value = "history";
      this.generation += 1;
      this.request();
    });
    this.timer = setInterval(() => {
      if (canElement("can-auto").checked && !document.hidden && this.before === null) this.latest();
      else if (!document.hidden && this.snapshot) this.signals();
    }, 10000);
    this.request();
  }

  latest() {
    this.before = null;
    this.bounds = null;
    this.selected = null;
    canElement("can-reading-scope").value = "history";
    this.historyBefore = null;
    this.generation += 1;
    this.request();
  }

  parameters() {
    const query = new URLSearchParams();
    query.set("signals", "1");
    query.set("history", "1");
    query.set("series", "1");
    if (this.historyBefore !== null) query.set("history_before_id", String(this.historyBefore));
    const terminal = canElement("can-terminal").value;
    if (terminal) query.set("terminal_id", terminal);
    query.set("outcome", canElement("can-outcome").value);
    if (this.bounds) {
      query.set("scope", this.bounds.scope);
      if (this.bounds.from) query.set("from", this.bounds.from);
      if (this.bounds.to) query.set("to", this.bounds.to);
    } else if (canElement("can-window").value === "all") {
      query.set("scope", "all");
    } else {
      query.set("hours", canElement("can-window").value);
    }
    if (this.before !== null) query.set("before_id", String(this.before));
    return query;
  }

  valid(payload) {
    return payload && Number.isFinite(Date.parse(payload.generated_at))
      && payload.filters && Array.isArray(payload.terminals) && payload.terminals.length <= 100
      && payload.counts && ["received", "accepted", "rejected"].every(key => Number.isSafeInteger(payload.counts[key]))
      && payload.pagination && typeof payload.pagination.has_more === "boolean"
      && payload.history && Array.isArray(payload.history.readings) && payload.history.readings.length <= 84000
      && Number.isSafeInteger(payload.history.scanned_uploads) && payload.history.scanned_uploads >= 0
      && payload.history.scanned_uploads <= 500 && typeof payload.history.has_more === "boolean"
      && (payload.history.has_more ? Number.isSafeInteger(payload.history.next_before_id)
        && payload.history.next_before_id > 0 : payload.history.next_before_id === null)
      && payload.history.readings.every(item => item.upload && Number.isSafeInteger(item.upload.raw_frame_id)
        && typeof item.upload.terminal_id === "string" && Number.isFinite(Date.parse(item.upload.received_at))
        && typeof item.upload.accepted === "boolean" && this.validReading(item.reading))
      && Array.isArray(payload.history.series) && payload.history.series.length <= 84000
      && payload.history.series.reduce((total, group) => total + (Array.isArray(group.points) ? group.points.length : 84001), 0) <= 84000
      && payload.history.series.every(group => typeof group.terminal_id === "string"
        && /^(?:\d{12}|\d{20})$/.test(group.terminal_id) && this.validReading(group.reading)
        && Array.isArray(group.points) && group.points.every(point => Array.isArray(point) && point.length === 6
          && Number.isSafeInteger(point[0]) && point[0] > 0
          && Number.isSafeInteger(point[1]) && point[1] >= 0 && point[1] < 84
          && Number.isFinite(Date.parse(point[2])) && typeof point[5] === "boolean"
          && ["valid", "not_available", "error", "reserved"].includes(point[4])
          && (point[4] === "valid" ? Number.isFinite(point[3]) : point[3] === null)))
      && Array.isArray(payload.uploads) && payload.uploads.length <= 50
      && payload.uploads.every(upload => Number.isSafeInteger(upload.raw_frame_id)
        && Number.isFinite(Date.parse(upload.received_at))
        && typeof upload.accepted === "boolean"
        && Array.isArray(upload.readings) && upload.readings.length <= 1008
        && upload.readings.every(reading => this.validReading(reading))
        && (upload.decoded === null || (upload.decoded && Array.isArray(upload.decoded.items)
          && upload.decoded.items.length <= 84 && /^[0-9A-F]{10}$/.test(upload.decoded.receive_time_raw_hex)
          && upload.decoded.items.every(item => /^[0-9A-F]{8}$/.test(item.can_id_hex)
            && /^[0-9A-F]{16}$/.test(item.data_hex) && Array.isArray(item.warnings)))));
  }

  validReading(reading) {
    return reading && typeof reading.name === "string" && typeof reading.unit === "string"
          && typeof reading.category === "string" && typeof reading.reference === "string"
          && Number.isSafeInteger(reading.spn) && Number.isSafeInteger(reading.pgn)
          && Number.isSafeInteger(reading.source_address) && reading.source_address >= 0 && reading.source_address <= 255
          && (reading.destination_address === null || (Number.isSafeInteger(reading.destination_address)
            && reading.destination_address >= 0 && reading.destination_address <= 255))
          && reading.vehicle_mapping_verified === false
          && Number.isSafeInteger(reading.record_index) && reading.record_index >= 0 && reading.record_index < 84
          && [0, 1].includes(reading.channel) && /^[0-9A-F]{8}$/.test(reading.can_id_hex)
          && Number.isSafeInteger(reading.precision) && reading.precision >= 0 && reading.precision <= 9
          && ["valid", "not_available", "error", "reserved"].includes(reading.status)
          && (reading.status === "valid" ? Number.isFinite(reading.value) : reading.value === null);
  }

  async request() {
    if (this.busy) { this.pending = true; return; }
    this.busy = true;
    const generation = this.generation;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 15000);
    canElement("can-workspace").setAttribute("aria-busy", "true");
    this.buttons();
    canElement("can-sync").textContent = "Reading retained CAN arrivals...";
    try {
      const response = await fetch("/api/can?" + this.parameters(), {signal: controller.signal, cache: "no-store"});
      if (!response.ok) throw new Error(`CAN request failed (HTTP ${response.status}).`);
      const payload = await response.json();
      if (!this.valid(payload)) throw new Error("Invalid CAN response; no new data displayed.");
      if (generation !== this.generation) return;
      if (this.historyBefore === null) {
        this.historyReadings.clear();
        this.historyScanned = 0;
        this.historyPages.clear();
        this.plotSeries.clear();
        this.plotPoints = 0;
        this.plotTruncated = false;
      }
      for (const group of payload.history.series) {
        const key = canSeriesKey(group.terminal_id, group.reading);
        let target = this.plotSeries.get(key);
        for (const point of group.points) {
          const pointKey = point[0] + ":" + point[1];
          if (target?.points.has(pointKey)) continue;
          if (this.plotPoints >= 50000) { this.plotTruncated = true; continue; }
          if (!target) {
            target = {terminal_id: group.terminal_id, reading: group.reading, points: new Map()};
            this.plotSeries.set(key, target);
          }
          target.points.set(pointKey, point);
          this.plotPoints += 1;
        }
      }
      for (const item of payload.history.readings) {
        const reading = item.reading;
        const key = [item.upload.terminal_id, reading.channel, reading.source_address,
          reading.destination_address, reading.pgn, reading.spn].join(":");
        if (!this.historyReadings.has(key)) this.historyReadings.set(key, item);
      }
      if (!this.historyPages.has(this.historyBefore)) {
        this.historyScanned += payload.history.scanned_uploads;
        this.historyPages.add(this.historyBefore);
      }
      this.snapshot = payload;
      this.failed = false;
      canElement("can-error").hidden = true;
      this.render();
      if (payload.history.has_more && this.historyPages.size < 10
          && canElement("can-reading-scope").value === "history") {
        this.historyBefore = payload.history.next_before_id;
        this.bounds = payload.filters;
        this.pending = true;
      }
    } catch (error) {
      if (generation !== this.generation) return;
      this.failed = true;
      canElement("can-error").hidden = false;
      canElement("can-error").textContent = (error.name === "AbortError"
        ? "CAN request timed out after 15 seconds." : error.message)
        + (this.snapshot ? " The previous snapshot is stale; it has not been replaced." : " No CAN snapshot is available.");
      canElement("can-sync").textContent = "Update failed";
      this.signals();
      this.plots();
    } finally {
      clearTimeout(timeout);
      this.busy = false;
      canElement("can-workspace").setAttribute("aria-busy", "false");
      this.buttons();
      if (this.pending) { this.pending = false; this.request(); }
    }
  }

  buttons() {
    canElement("can-refresh").disabled = this.busy;
    canElement("can-older").disabled = this.busy || !this.snapshot?.pagination.has_more;
    canElement("can-latest").disabled = this.busy || this.before === null;
    canElement("can-history-older").disabled = this.busy || !this.snapshot?.history?.has_more;
    canElement("can-history-all").disabled = this.busy;
  }

  bus(terminal) {
    const index = this.snapshot.terminals.findIndex(item => item.terminal_id === terminal);
    return index < 0 ? terminal : `Bus ${index + 1} / ${terminal}`;
  }

  render() {
    const data = this.snapshot;
    const selector = canElement("can-terminal"), selected = selector.value;
    selector.replaceChildren(new Option("All observed terminals", ""));
    for (const terminal of data.terminals) {
      selector.add(new Option(this.bus(terminal.terminal_id) + (terminal.upload_count ? "" : " / no CAN"), terminal.terminal_id));
    }
    if (selected && !data.terminals.some(item => item.terminal_id === selected)) {
      selector.add(new Option(selected + " / outside displayed inventory", selected));
    }
    selector.value = selected;
    canElement("can-preview").hidden = data.preview !== true;
    canElement("can-inventory-warning").hidden = !data.terminals_truncated;
    canElement("can-total").textContent = data.counts.received.toLocaleString("en-GB");
    canElement("can-accepted").textContent = data.counts.accepted.toLocaleString("en-GB");
    canElement("can-rejected").textContent = data.counts.rejected.toLocaleString("en-GB");
    canElement("can-sync").textContent = "Snapshot: " + canTime(data.generated_at);
    canElement("can-last-received").textContent = "Last CAN upload in this selection: " + canTime(data.counts.last_received_at);
    canElement("can-scope").textContent = data.filters.scope === "all" ? "All retained upload arrivals. Times shown in IST (UTC+05:30)."
      : `Server receipt window: ${canTime(data.filters.from)} to ${canTime(data.filters.to)}.`;
    const list = canElement("can-uploads");
    list.replaceChildren();
    if (data.uploads.length && (this.selected === null || (canElement("can-auto").checked && this.before === null))) {
      this.selected = data.uploads[0].raw_frame_id;
    }
    for (const upload of data.uploads) {
      const button = canNode("button", "", "can-upload");
      button.type = "button";
      button.dataset.rawId = String(upload.raw_frame_id);
      button.setAttribute("aria-pressed", String(upload.raw_frame_id === this.selected));
      button.append(canNode("strong", this.bus(upload.terminal_id)),
        canNode("span", canTime(upload.received_at), "micro"),
        canNode("span", `${upload.accepted ? "Accepted" : "Rejected / retained"} / `
          + (upload.decoded ? `${upload.decoded.item_count} CAN records` : "not decoded")),
        canNode("span", `Arrival #${upload.raw_frame_id} / serial ${upload.serial}`, "micro"));
      button.addEventListener("click", () => {
        this.selected = upload.raw_frame_id;
        canElement("can-auto").checked = false;
        for (const option of list.querySelectorAll("button")) option.setAttribute("aria-pressed", String(option === button));
        canElement("can-reading-scope").value = "selected";
        this.signals();
        this.records();
      });
      list.append(button);
    }
    if (!data.uploads.length) list.append(canNode("p", "No CAN uploads match this selection.", "can-empty"));
    canElement("can-page").textContent = `${data.uploads.length} arrivals${this.before === null ? " / latest" : " / older"}`;
    this.signals();
    this.plots();
    this.records();
  }

  plots() {
    const container = canElement("can-plots");
    container.replaceChildren();
    const filter = canElement("can-plot-signal"), chosen = filter.value;
    const names = new Map([...this.plotSeries.values()].map(group => [String(group.reading.spn), group.reading.name]));
    filter.replaceChildren(new Option("All decoded signals", ""));
    for (const [spn, name] of [...names].sort((a, b) => Number(a[0]) - Number(b[0]))) filter.add(new Option(name, spn));
    filter.value = names.has(chosen) ? chosen : "";
    canElement("can-plot-status").textContent = (this.failed ? "STALE / update failed. Previous plot retained. " : "")
      + `${this.plotPoints.toLocaleString("en-GB")} recorded signal samples / ${this.historyScanned.toLocaleString("en-GB")} uploads scanned. `
      + (this.plotTruncated ? "Plot limit: 50,000 samples. Narrow the terminal/time filter for full detail. "
        : this.snapshot?.history.has_more ? "Partial history; more records remain to scan. " : "End of this receipt-window selection. ")
      + "Plots use scanned history, independently of the raw-page/selected-upload cards.";
    const groups = [...this.plotSeries.values()].filter(group => !filter.value || String(group.reading.spn) === filter.value)
      .sort((a, b) => a.terminal_id.localeCompare(b.terminal_id) || a.reading.spn - b.reading.spn
        || a.reading.channel - b.reading.channel || a.reading.source_address - b.reading.source_address);
    for (const group of groups) container.append(this.plot(group));
    if (!groups.length) container.append(canNode("p",
      "No decoded signal samples in this selection. Search all recorded data or scan older records. Unmapped fields cannot be plotted as measurements.", "can-empty"));
  }

  plot(group) {
    const {reading} = group;
    const points = [...group.points.values()].sort((a, b) => Date.parse(a[2]) - Date.parse(b[2]) || a[0] - b[0] || a[1] - b[1]);
    const card = canNode("article", "", "can-plot");
    card.dataset.plotTerminal = group.terminal_id;
    card.dataset.spn = String(reading.spn);
    card.dataset.channel = String(reading.channel);
    card.dataset.source = String(reading.source_address);
    card.dataset.points = String(points.length);
    card.append(canNode("h3", reading.name),
      canNode("span", `${this.bus(group.terminal_id)} / CAN${reading.channel + 1} / source 0x${reading.source_address.toString(16).toUpperCase().padStart(2, "0")}`
        + (reading.destination_address === null ? "" : ` / destination ${reading.destination_address}`)
        + ` / SPN ${reading.spn}`, "micro"));
    let low = Infinity, high = -Infinity, numeric = 0, rejected = 0;
    for (const point of points) {
      if (point[4] === "valid") { low = Math.min(low, point[3]); high = Math.max(high, point[3]); numeric += 1; }
      if (!point[5]) rejected += 1;
    }
    card.dataset.numeric = String(numeric);
    const start = Date.parse(points[0][2]), end = Date.parse(points.at(-1)[2]);
    card.append(canNode("span", `${points.length} samples / ${numeric} numeric / ${points.length - numeric} unavailable or error / ${rejected} originally rejected`, "micro"));
    const detail = canNode("p", "", "can-plot-detail");
    detail.setAttribute("aria-live", "polite");
    const sliderLabel = canNode("label", "Inspect sample");
    const slider = document.createElement("input");
    slider.type = "range"; slider.min = "0"; slider.max = String(points.length - 1); slider.step = "1";
    slider.value = String(points.length - 1);
    slider.setAttribute("aria-label", `Inspect ${reading.name} samples for ${this.bus(group.terminal_id)}`);
    sliderLabel.append(slider);
    const svg = canSVG("svg", {viewBox: "0 0 720 250", class: "can-chart", role: "img",
      "aria-label": `${reading.name}, ${reading.unit}, ${canTime(points[0][2])} to ${canTime(points.at(-1)[2])}, unverified interpretation`});
    const x = timestamp => 90 + (end === start ? 0.5 : (timestamp - start) / (end - start)) * 610;
    if (!numeric) { low = 0; high = 1; }
    else if (low === high) { const padding = Math.max(Math.abs(low) * 0.05, 0.001); low -= padding; high += padding; }
    const y = value => 195 - (value - low) / (high - low) * 155;
    const format = value => new Intl.NumberFormat("en-GB", {maximumSignificantDigits: 6}).format(value);
    svg.append(canSVG("text", {x: 90, y: 18}, reading.unit + " / interpretation"));
    for (let tick = 0; tick <= 4; tick += 1) {
      const value = low + (high - low) * tick / 4, py = y(value);
      svg.append(canSVG("line", {x1: 90, x2: 700, y1: py, y2: py, class: "grid"}),
        canSVG("text", {x: 80, y: py + 4, "text-anchor": "end"}, numeric ? format(value) : "--"));
    }
    const timeLabel = value => new Intl.DateTimeFormat("en-GB", {timeZone: "Asia/Kolkata", day: "2-digit", month: "short",
      hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23"}).format(new Date(value));
    svg.append(canSVG("text", {x: 90, y: 220}, timeLabel(start)),
      canSVG("text", {x: 700, y: 220, "text-anchor": "end"}, timeLabel(end)),
      canSVG("text", {x: 395, y: 243, "text-anchor": "middle"}, "Server receipt time / IST"));
    let segment = [], previous = null;
    const flush = () => {
      if (segment.length > 1) svg.append(canSVG("polyline", {
        points: segment.map(point => `${x(Date.parse(point[2]))},${y(point[3])}`).join(" "),
        class: "series-line" + (segment[0][5] ? "" : " rejected"),
      }));
      else if (segment.length === 1) svg.append(canSVG("circle", {
        cx: x(Date.parse(segment[0][2])), cy: y(segment[0][3]), r: 3,
        class: "sample-dot" + (segment[0][5] ? "" : " rejected"),
      }));
      segment = [];
    };
    for (const point of points) {
      if (point[4] !== "valid") { flush(); previous = null; continue; }
      if (previous && (Date.parse(point[2]) - Date.parse(previous[2]) > 300000 || previous[5] !== point[5])) flush();
      segment.push(point); previous = point;
    }
    flush();
    if (!numeric) svg.append(canSVG("text", {x: 395, y: 115, "text-anchor": "middle"}, "No numeric readings / values are unavailable or outside range"));
    const cursor = canSVG("line", {x1: 90, x2: 90, y1: 35, y2: 198, class: "cursor"});
    const marker = canSVG("circle", {cx: 90, cy: 195, r: 4, class: "cursor-point"});
    svg.append(cursor, marker);
    const inspect = index => {
      const point = points[index], px = x(Date.parse(point[2]));
      cursor.setAttribute("x1", String(px)); cursor.setAttribute("x2", String(px));
      marker.setAttribute("cx", String(px));
      marker.setAttribute("cy", String(point[4] === "valid" ? y(point[3]) : 195));
      marker.setAttribute("visibility", point[4] === "valid" ? "visible" : "hidden");
      detail.textContent = `${canTime(point[2])} / ${point[4] === "valid" ? point[3] + " " + reading.unit : point[4]}`
        + ` / ${point[5] ? "accepted" : "rejected on receipt"} / arrival #${point[0]} / record ${point[1] + 1}`;
      slider.setAttribute("aria-valuetext", detail.textContent);
    };
    slider.addEventListener("input", () => inspect(Number(slider.value)));
    svg.addEventListener("pointermove", event => {
      const position = svg.createSVGPoint(); position.x = event.clientX; position.y = event.clientY;
      const matrix = svg.getScreenCTM();
      if (!matrix) return;
      const target = position.matrixTransform(matrix.inverse()).x;
      let nearest = 0, distance = Infinity;
      for (let index = 0; index < points.length; index += 1) {
        const current = Math.abs(x(Date.parse(points[index][2])) - target);
        if (current < distance) { nearest = index; distance = current; }
      }
      slider.value = String(nearest); inspect(nearest);
    });
    const scroll = canNode("div", "", "can-plot-scroll");
    scroll.setAttribute("tabindex", "0");
    scroll.setAttribute("aria-label", "Time-series plot; scroll horizontally if needed");
    scroll.append(svg); card.append(scroll, sliderLabel, detail); inspect(points.length - 1);
    return card;
  }

  signals() {
    const container = canElement("can-signals");
    container.replaceChildren();
    if (!this.snapshot) {
      container.append(canNode("p", "No parsed snapshot is available.", "can-empty"));
      return;
    }
    const selected = canElement("can-reading-scope").value === "selected";
    const historical = canElement("can-reading-scope").value === "history";
    const uploads = selected ? this.snapshot.uploads.filter(item => item.raw_frame_id === this.selected) : this.snapshot.uploads;
    canElement("can-signals-scope").textContent = selected
      ? "Selected upload only. Receipt times are not individual CAN sample times."
      : `${this.before === null ? "Latest loaded page" : "Older page / not live"}: ${uploads.length} uploads. `
        + "Last wire occurrence in the newest loaded upload for each bus, channel, source and SPN. Older readings are not carried forward across pages.";
    const buses = new Map();
    canElement("can-history-status").textContent = `${this.historyScanned} recorded uploads scanned`
      + (this.snapshot.history.has_more ? " / more history available" : " / reached end of this selection");
    if (historical) {
      canElement("can-signals-scope").textContent = "Latest recorded readings in the selected receipt window, including retained historical rejections. "
        + "Independent of the raw upload page. Values retain their original receipt time; they are not live measurements.";
      for (const [key, item] of this.historyReadings) {
        if (!buses.has(item.upload.terminal_id)) buses.set(item.upload.terminal_id, new Map());
        buses.get(item.upload.terminal_id).set(key, item);
      }
    }
    for (const upload of uploads) {
      if (!buses.has(upload.terminal_id)) buses.set(upload.terminal_id, new Map());
      if (historical) continue;
      if (!upload.decoded || !upload.decoded.item_count) continue;
      const bus = buses.get(upload.terminal_id);
      for (const reading of [...upload.readings].reverse()) {
        const key = [reading.channel, reading.source_address, reading.destination_address, reading.pgn, reading.spn].join(":");
        if (!bus.has(key)) bus.set(key, {reading, upload});
      }
    }
    for (const [terminal, readings] of buses) {
      const section = canNode("section", "", "can-signal-bus");
      section.dataset.terminal = terminal;
      section.append(canNode("h3", this.bus(terminal)));
      const grid = canNode("div", "", "can-signal-grid");
      const categories = new Set();
      const observations = [...readings.values()].sort((a, b) => a.reading.category.localeCompare(b.reading.category)
        || a.reading.spn - b.reading.spn || a.reading.channel - b.reading.channel
        || a.reading.source_address - b.reading.source_address);
      for (const {reading, upload} of observations) {
        categories.add(reading.category);
        const card = canNode("article", "", "can-signal-card");
        card.dataset.spn = String(reading.spn);
        card.dataset.canId = reading.can_id_hex;
        card.dataset.channel = String(reading.channel);
        card.dataset.rawId = String(upload.raw_frame_id);
        card.dataset.status = reading.status;
        const age = (Date.now() - Date.parse(upload.received_at)) / 1000;
        const stale = this.failed || age > 300 || age < -60;
        card.classList.toggle("stale", stale);
        card.classList.toggle("unavailable", reading.status !== "valid");
        card.append(canNode("span", reading.name, "can-signal-name"));
        const statuses = {not_available: "Not available", error: "Error indication", reserved: "Outside supported numeric range"};
        const value = canNode("span", reading.status === "valid"
          ? new Intl.NumberFormat("en-GB", {maximumFractionDigits: reading.precision}).format(reading.value)
          : statuses[reading.status], "can-signal-value");
        if (reading.status === "valid") value.append(canNode("small", reading.unit));
        card.append(value);
        if (stale) card.append(canNode("span", this.failed ? "STALE / update failed"
          : age < -60 ? "CHECK RECEIPT CLOCK" : "STALE / older than 5 minutes", "can-signal-status"));
        if (!upload.accepted) card.append(canNode("span", "RETAINED / REJECTED ON RECEIPT", "can-signal-status"));
        card.append(canNode("span", "Received " + canTime(upload.received_at), "micro"),
          canNode("span", `CAN${reading.channel + 1} / source 0x${reading.source_address.toString(16).toUpperCase().padStart(2, "0")}`
            + ` / SPN ${reading.spn} / 0x${reading.can_id_hex}`, "micro"),
          canNode("span", `Arrival #${upload.raw_frame_id} / record ${reading.record_index + 1}`, "micro"));
        card.title = reading.reference + " / vehicle mapping not verified";
        grid.append(card);
      }
      for (const [category, name] of [["soc", "Battery state of charge (SOC)"], ["rpm", "RPM"], ["temperature", "Temperature"]]) {
        if (categories.has(category)) continue;
        const card = canNode("article", "", "can-signal-card unavailable");
        card.dataset.category = category;
        card.append(canNode("span", name, "can-signal-name"),
          canNode("span", "Not decoded", "can-signal-value"),
          canNode("span", "No supported standard signal in these uploads. A vehicle-specific CAN dictionary is needed for unmapped messages.", "micro"));
        grid.append(card);
      }
      section.append(grid);
      container.append(section);
    }
    if (!buses.size) container.append(canNode("p", "No CAN uploads in this reading selection.", "can-empty"));
  }

  records() {
    const upload = this.snapshot?.uploads.find(item => item.raw_frame_id === this.selected);
    const tbody = canElement("can-records"), empty = canElement("can-record-empty");
    tbody.replaceChildren();
    canElement("can-outcome-note").hidden = !upload;
    canElement("can-clock").textContent = "";
    canElement("can-record-count").textContent = "";
    const filter = canElement("can-id-filter").value.trim().replace(/^0x/i, "").toUpperCase();
    const validFilter = /^[0-9A-F]{0,8}$/.test(filter);
    canElement("can-filter-error").hidden = validFilter;
    if (!upload) {
      canElement("can-selected").textContent = "No upload selected.";
      empty.hidden = false;
      empty.textContent = this.selected === null ? "No upload selected." : "The selected upload is outside this page. Select another arrival.";
      return;
    }
    canElement("can-selected").textContent = `${this.bus(upload.terminal_id)} / arrival #${upload.raw_frame_id} / ${canTime(upload.received_at)}`;
    const note = canElement("can-outcome-note");
    note.classList.toggle("warning", !upload.accepted || !upload.decoded);
    note.textContent = upload.accepted ? "Accepted on receipt. Acceptance confirms parsing and persistence, not the meaning of vehicle signals."
      : `Originally rejected (${upload.error_code || "unspecified"}). `
        + (upload.decoded ? "Structurally decoded for this read-only view; the original rejection is unchanged." : "Original rejection is unchanged.");
    if (!upload.decoded) {
      empty.hidden = false;
      empty.textContent = `This upload cannot be decoded: ${upload.decode_error || "unavailable"}.`;
      return;
    }
    canElement("can-clock").textContent = "Device-clock bytes: " + upload.decoded.receive_time_raw_hex.match(/../g).join(" ")
      + " / format unverified; not used as the receipt timeline.";
    const items = validFilter ? upload.decoded.items.filter(item => item.can_id_hex.includes(filter)) : [];
    canElement("can-record-count").textContent = `${items.length} of ${upload.decoded.item_count} records`;
    for (const item of items) {
      const row = document.createElement("tr");
      const id = canNode("td", "0x" + item.can_id_hex, "can-hex");
      id.append(canNode("small", "Wire: " + item.can_id_word_hex));
      const flags = canNode("td", `CAN${item.channel + 1} (channel bit ${item.channel}) / ${item.frame_format} / ${item.collection_method}`);
      if (item.warnings.length) flags.append(canNode("small", "Flag conflict: standard declared with >11-bit ID", "can-conflict"));
      const interpretation = canNode("td", "Unmapped / raw only");
      if (item.j1939) {
        interpretation.textContent = `PGN ${item.j1939.pgn} (0x${item.j1939.pgn_hex}) / candidate`;
        interpretation.append(canNode("small", item.j1939.name || "No verified signal mapping"));
        interpretation.append(canNode("small", `Source 0x${item.j1939.source_address.toString(16).toUpperCase().padStart(2, "0")}`
          + (item.j1939.destination_address === null ? " / broadcast group" : ` / destination 0x${item.j1939.destination_address.toString(16).toUpperCase().padStart(2, "0")}`)
          + ` / priority ${item.j1939.priority}`));
        if (item.j1939.name && !item.j1939.signals.length) {
          interpretation.append(canNode("small", "Numeric signal decoding not enabled in this raw metadata table; see parsed readings above"));
        }
        for (const signal of item.j1939.signals || []) {
          interpretation.append(canNode("small", `${signal.name}: ${signal.value === null ? signal.status : signal.value + " " + signal.unit} (candidate)`));
        }
      }
      row.append(canNode("td", String(item.index + 1)), id, flags,
        canNode("td", item.data_hex.match(/../g).join(" "), "can-hex"), interpretation);
      tbody.append(row);
    }
    empty.hidden = items.length > 0;
    empty.textContent = !validFilter ? "Invalid CAN ID filter."
      : upload.decoded.item_count ? "No CAN IDs in this upload match the filter." : "This upload contains zero CAN records.";
  }
}

const canConsole = new CANConsole();
