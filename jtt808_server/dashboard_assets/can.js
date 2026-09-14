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
      this.generation += 1;
      this.request();
    });
    canElement("can-auto").addEventListener("change", () => {
      if (canElement("can-auto").checked) this.latest();
    });
    canElement("can-id-filter").addEventListener("input", () => this.records());
    this.timer = setInterval(() => {
      if (canElement("can-auto").checked && !document.hidden && this.before === null) this.request();
    }, 10000);
    this.request();
  }

  latest() {
    this.before = null;
    this.bounds = null;
    this.selected = null;
    this.generation += 1;
    this.request();
  }

  parameters() {
    const query = new URLSearchParams();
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
      && Array.isArray(payload.uploads) && payload.uploads.length <= 50
      && payload.uploads.every(upload => Number.isSafeInteger(upload.raw_frame_id)
        && Number.isFinite(Date.parse(upload.received_at))
        && typeof upload.accepted === "boolean"
        && (upload.decoded === null || (upload.decoded && Array.isArray(upload.decoded.items)
          && upload.decoded.items.length <= 84 && /^[0-9A-F]{10}$/.test(upload.decoded.receive_time_raw_hex)
          && upload.decoded.items.every(item => /^[0-9A-F]{8}$/.test(item.can_id_hex)
            && /^[0-9A-F]{16}$/.test(item.data_hex) && Array.isArray(item.warnings)))));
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
      this.snapshot = payload;
      this.failed = false;
      canElement("can-error").hidden = true;
      this.render();
    } catch (error) {
      if (generation !== this.generation) return;
      this.failed = true;
      canElement("can-error").hidden = false;
      canElement("can-error").textContent = (error.name === "AbortError"
        ? "CAN request timed out after 15 seconds." : error.message)
        + (this.snapshot ? " The previous snapshot is stale; it has not been replaced." : " No CAN snapshot is available.");
      canElement("can-sync").textContent = "Update failed";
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
        this.records();
      });
      list.append(button);
    }
    if (!data.uploads.length) list.append(canNode("p", "No CAN uploads match this selection.", "can-empty"));
    canElement("can-page").textContent = `${data.uploads.length} arrivals${this.before === null ? " / latest" : " / older"}`;
    this.records();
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
          interpretation.append(canNode("small", "Numeric signal decoding not enabled"));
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
