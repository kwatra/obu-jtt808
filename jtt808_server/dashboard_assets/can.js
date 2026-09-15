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
    this.historyReadings.clear();
    this.historyScanned = 0;
    this.historyPages.clear();
    this.generation += 1;
    this.request();
  }

  parameters() {
    const query = new URLSearchParams();
    query.set("signals", "1");
    query.set("history", "1");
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
    this.records();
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
