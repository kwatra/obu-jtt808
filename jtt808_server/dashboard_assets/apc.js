"use strict";

const field = id => document.getElementById(id);
const time = value => value ? new Intl.DateTimeFormat("en-IN", {
  timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "medium", hour12: false,
}).format(new Date(value)) : "Unavailable";
let snapshot = null;
let applied = new URLSearchParams();
let pending = false;

function render(payload) {
  const body = field("apc-rows");
  body.replaceChildren();
  for (const row of payload.rows) {
    const data = row.data;
    const tr = document.createElement("tr");
    const cells = [
      `${row.id} / ${row.valid ? "valid" : row.error_code}${row.raw_truncated ? " / bounded raw prefix" : ""}`,
      time(data.reported_at),
      [data.vehicle_number, data.imei, data.vendor_id].filter(Boolean).join(" / ") || "Unavailable",
      ...["front_in", "front_out", "back_in", "back_out"].map(key => data[key] ?? "Unavailable"),
      [data.route_number, data.stop_name, data.source_name, data.destination_name].filter(Boolean).join(" / ") || "Unavailable",
      row.valid ? `${data.gps_fix ? "Reported fix" : "Invalid fix"} / ${data.latitude}, ${data.longitude}` : "Unavailable",
    ];
    for (const value of cells) {
      const td = document.createElement("td");
      td.textContent = String(value);
      tr.append(td);
    }
    body.append(tr);
  }
  field("apc-status").textContent = !payload.available
    ? "No local APC import table. Initialize the local database, then run the documented APC import command."
    : `${payload.rows.length} snapshots shown. ${payload.has_more ? "More imports available." : "End of matching imports."}`;
  field("apc-older").disabled = !payload.has_more;
  field("apc-csv").disabled = payload.rows.length === 0;
}

async function load(query) {
  if (pending) return;
  pending = true;
  field("apc-error").hidden = true;
  field("apc-older").disabled = true;
  field("apc-csv").disabled = true;
  try {
    const response = await fetch(`/api/apc?${query}`, {signal: AbortSignal.timeout(15000)});
    if (!response.ok) throw new Error(`APC request failed (${response.status})`);
    const payload = await response.json();
    if (!Array.isArray(payload.rows) || payload.source !== "local_import_only") {
      throw new Error("APC response unavailable or incompatible");
    }
    render(payload);
    snapshot = payload;
  } catch (error) {
    field("apc-error").textContent = `${error.message}. Previous rows, if any, are retained and may be stale. Apply to retry.`;
    field("apc-error").hidden = false;
  } finally {
    pending = false;
  }
}

field("apc-filters").addEventListener("submit", event => {
  event.preventDefault();
  if (pending) return;
  const query = new URLSearchParams({limit: "100", outcome: field("apc-outcome").value});
  if (field("apc-imei").value.trim()) query.set("imei", field("apc-imei").value.trim());
  for (const key of ["from", "to"]) {
    const value = field(`apc-${key}`).value;
    if (value) query.set(key, new Date(`${value}+05:30`).toISOString());
  }
  applied = query;
  load(query);
});
field("apc-older").addEventListener("click", () => {
  if (!snapshot?.has_more) return;
  const query = new URLSearchParams(applied);
  query.set("before_id", String(snapshot.next_before_id));
  load(query);
});

function csvCell(value) {
  let text = String(value ?? "");
  // Spreadsheet formulas must not execute when operator-supplied text is opened.
  if (/^[=+\-@\t\r]/.test(text)) text = "'" + text;
  return `"${text.replaceAll('"', '""')}"`;
}
field("apc-csv").addEventListener("click", () => {
  if (!snapshot) return;
  const keys = ["reported_at", "vehicle_number", "imei", "vendor_id", "front_in",
    "front_out", "back_in", "back_out", "route_number", "stop_name", "source_name",
    "destination_name", "gps_fix", "latitude", "longitude"];
  const rows = [["import_id", "imported_at", "valid", "error_code", "count_semantics", ...keys],
    ...snapshot.rows.map(row => [row.id, row.imported_at, row.valid, row.error_code,
      snapshot.count_semantics, ...keys.map(key => row.data[key])])];
  const url = URL.createObjectURL(new Blob(["\uFEFF" + rows.map(row => row.map(csvCell).join(",")).join("\r\n")],
    {type: "text/csv;charset=utf-8"}));
  const link = document.createElement("a");
  link.href = url;
  link.download = "apc-cumulative-snapshots-page.csv";
  link.click();
  URL.revokeObjectURL(url);
});
load(applied);
