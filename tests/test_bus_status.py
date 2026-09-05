from __future__ import annotations

from dataclasses import replace
from html.parser import HTMLParser
import json
from pathlib import Path
import shutil
import subprocess
import unittest

from jtt808_server.dashboard import DashboardQueries
from jtt808_server.protocol import build_frame, parse_frame
from tests.fixtures import TERMINAL_ID
from tests.test_dashboard import DashboardFixture, NOW, SECOND_TERMINAL_ID


class BusStatusQueryTests(DashboardFixture):
    def test_latest_ping_and_location_are_per_terminal_unpaged_and_read_only(self):
        self._record_location(
            NOW.replace(hour=9),
            "2026-08-27T09:00:05.000Z",
            serial=40,
            terminal_id=SECOND_TERMINAL_ID,
            latitude=13.1,
            longitude=77.7,
        )
        self._record_message(
            0x0002, b"", "2026-08-27T12:00:00.000Z", accepted=True
        )
        self._record_message(
            0x0102, b"do-not-expose", "2026-08-27T12:00:00.000Z",
            accepted=False, error_code="authentication_failed",
        )
        before = list(self.store.connection.iterdump())
        queries = DashboardQueries(self.database_path, self.config)
        result = queries.snapshot(
            {"from": ["2026-08-27T11:55:00Z"], "limit": ["1"], "before_id": ["2"]},
            self.metrics, self.readiness, now=NOW,
        )
        self.assertEqual(result["locations"], [])
        statuses = result["bus_status"]
        self.assertEqual(
            [item["terminal_id"] for item in statuses],
            sorted([TERMINAL_ID, SECOND_TERMINAL_ID]),
        )
        by_id = {item["terminal_id"]: item for item in statuses}
        self.assertEqual(by_id[TERMINAL_ID]["last_ping"], {
            "received_at": "2026-08-27T12:00:00.000Z",
            "message_id": "0x0102",
            "accepted": False,
            "error_code": "authentication_failed",
        })
        latest = by_id[TERMINAL_ID]["latest_location"]
        self.assertTrue(latest["flags"]["zero_coordinate"])
        self.assertEqual(latest["received_at"], "2026-08-27T11:59:30.000Z")
        second = by_id[SECOND_TERMINAL_ID]
        self.assertEqual(second["last_ping"]["received_at"], "2026-08-27T09:00:05.000Z")
        self.assertEqual(second["latest_location"]["latitude"], 13.1)
        self.assertTrue(second["latest_location"]["flags"]["stale"])
        selected = queries.snapshot(
            {"terminal_id": [SECOND_TERMINAL_ID]}, self.metrics, self.readiness, now=NOW
        )
        self.assertEqual(selected["bus_status"], [second])
        all_selected = queries.snapshot(
            {"terminal_id": [TERMINAL_ID, SECOND_TERMINAL_ID]},
            self.metrics, self.readiness, now=NOW,
        )
        self.assertEqual(all_selected["bus_status"], statuses)
        serialized = json.dumps(statuses)
        for forbidden in (
            "do-not-expose", "live-device-secret", "raw_hex", "parsed_json",
            "body_sha256", "peer_ip", "peer_port", "error_detail",
        ):
            self.assertNotIn(forbidden, serialized)
        self.assertEqual(list(self.store.connection.iterdump()), before)

    def test_no_location_and_clock_correction_do_not_change_ping_time(self):
        message = parse_frame(build_frame(0x0002, SECOND_TERMINAL_ID, 1, b""))
        self.store.record_message(
            message, {}, listener="plain", peer_ip="192.0.2.50", peer_port=1234,
            accepted=True, message_name="heartbeat",
        )
        queries = DashboardQueries(self.database_path, self.config)
        result = queries.snapshot(
            {"terminal_id": [SECOND_TERMINAL_ID]}, self.metrics, self.readiness, now=NOW
        )
        status = result["bus_status"][0]
        self.assertIsNone(status["latest_location"])
        self.assertEqual(status["last_ping"]["message_id"], "0x0002")
        self.assertTrue(status["last_ping"]["accepted"])

        corrected = DashboardQueries(
            self.database_path, replace(self.config, gps_utc_offsets={TERMINAL_ID: 330})
        ).snapshot({"terminal_id": [TERMINAL_ID]}, self.metrics, self.readiness, now=NOW)
        baseline = queries.snapshot(
            {"terminal_id": [TERMINAL_ID]}, self.metrics, self.readiness, now=NOW
        )
        self.assertEqual(
            corrected["bus_status"][0]["last_ping"], baseline["bus_status"][0]["last_ping"]
        )
        location = corrected["bus_status"][0]["latest_location"]
        self.assertEqual(location["gps_time"], "2026-08-27T06:29:30.000Z")
        self.assertTrue(location["gps_timezone_configured"])
        self.assertTrue(location["flags"]["stale"])


class BusStatusAssetTests(unittest.TestCase):
    def test_bus_card_follows_map_and_is_expanded_without_opening_other_cards(self):
        class Tags(HTMLParser):
            def __init__(self):
                super().__init__()
                self.tags = []

            def handle_starttag(self, tag, attrs):
                self.tags.append((tag, dict(attrs)))

        assets = Path(__file__).parents[1] / "jtt808_server" / "dashboard_assets"
        parser = Tags()
        parser.feed((assets / "index.html").read_text(encoding="utf-8"))
        disclosures = [attrs for tag, attrs in parser.tags if tag == "details"]
        self.assertEqual(
            [attrs.get("id") for attrs in disclosures if "open" in attrs],
            ["map-panel", "bus-status-panel"],
        )
        map_index = next(i for i, attrs in enumerate(disclosures) if attrs.get("id") == "map-panel")
        self.assertEqual(disclosures[map_index + 1]["id"], "bus-status-panel")
        self.assertEqual(len(disclosures), 10)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for dashboard JavaScript tests")
    def test_bus_table_labels_age_timer_missing_data_warnings_and_safe_text(self):
        javascript = Path(__file__).parents[1] / "jtt808_server" / "dashboard_assets" / "dashboard.js"
        script = r"""
const fs = require("fs");
const vm = require("vm");
const assert = require("assert/strict");
class Element {
  constructor() {
    this.children = [];
    this.textContent = "";
    this.classList = {toggle: (_name, hidden) => { this.hidden = hidden; }};
  }
  appendChild(child) { this.children.push(child); return child; }
  replaceChildren() { this.children = []; }
}
const elements = new Map();
const get = id => {
  if (!elements.has(id)) elements.set(id, new Element());
  return elements.get(id);
};
let elapsed = 0;
const context = {
  console, Date, Intl,
  performance: {now: () => elapsed},
  document: {getElementById: get, createElement: () => new Element(), addEventListener() {}},
};
vm.createContext(context);
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), context);
const run = source => vm.runInContext(source, context);
const now = Date.parse("2026-08-27T12:00:00Z");
context.now = now;
assert.equal(run('formatPingAge("2026-08-27T11:54:04Z", now)'), "5m56s ago");
assert.equal(run('formatPingAge("2026-08-27T12:00:00Z", now)'), "0s ago");
assert.equal(run('formatPingAge("2026-08-27T11:00:00Z", now)'), "1h0m0s ago");
assert.equal(run('formatPingAge("2026-08-26T10:57:56Z", now)'), "1d1h2m4s ago");
assert.equal(run('formatPingAge("2026-08-27T12:00:30Z", now)'), "in 30s (clock ahead)");
assert.equal(run('formatPingAge(null, now)'), "Unknown age");
assert.equal(run('formatPingAge("invalid", now)'), "Unknown age");
run(`
  const terminals = ["000000000003", "000000000001", "000000000002"];
  const statuses = [
    {terminal_id: "000000000003", last_ping: null, latest_location: null},
    {terminal_id: "000000000002",
     last_ping: {received_at: "2026-08-27T11:54:04Z", message_id: "0x0002", accepted: true},
     latest_location: {latitude: 13.1, longitude: 77.7, gps_time: "2026-08-27T10:00:00Z",
       received_at: "2026-08-27T10:00:01Z", positioned: true, acc_on: true, speed_kph: 24,
       flags: {stale: true, clock_skewed: true}, alarm: 0}},
  ];
  renderBusStatus(statuses, terminals, "2026-08-27T12:00:00Z");
`);
let rows = get("bus-status-rows").children;
assert.equal(rows.length, 2);
assert.equal(rows[0].children[0].textContent, "Bus 2");
assert.equal(rows[0].children[1].textContent, "000000000002");
assert.equal(rows[1].children[0].textContent, "Bus 3");
const time = rows[0].children[2].children[0];
assert.equal(time.dateTime, "2026-08-27T11:54:04Z");
assert.ok(time.textContent.includes("IST (5m56s ago)"));
elapsed = 2000;
run("updatePingAges()");
assert.ok(time.textContent.includes("(5m58s ago)"));
assert.equal(rows[0].children[3].textContent, "13.100000, 77.700000");
assert.ok(rows[0].children[4].textContent.includes("IST"));
assert.ok(rows[0].children[5].textContent.includes("0x0002: accepted"));
assert.ok(rows[0].children[5].textContent.includes("24.0 km/h (reported)"));
assert.ok(rows[0].children[5].textContent.includes("GPS warnings: Stale, Skew"));
assert.equal(rows[1].children[2].textContent, "No ping received");
assert.equal(rows[1].children[3].textContent, "No location received");
assert.equal(get("bus-status-count").textContent, "2 buses");
run(`
  statuses[1].last_ping.accepted = false;
  statuses[1].last_ping.error_code = "<img src=x onerror=alert(1)>";
  statuses[1].latest_location.positioned = false;
  statuses[1].latest_location.flags = {zero_coordinate: true, unpositioned: true};
  renderBusStatus([statuses[1]], terminals, "2026-08-27T12:00:05Z");
`);
rows = get("bus-status-rows").children;
assert.equal(rows[0].children[0].textContent, "Bus 2");
assert.equal(rows[0].children[3].textContent, "No valid fix in latest report");
assert.ok(rows[0].children[5].textContent.includes("rejected"));
assert.ok(rows[0].children[5].textContent.includes("<img src=x onerror=alert(1)>"));
assert.equal(rows[0].children[5].children.length, 0);
assert.equal(get("bus-status-count").textContent, "1 bus");
run('renderBusStatus([], [], "2026-08-27T12:00:05Z")');
assert.equal(get("bus-status-rows").children.length, 0);
assert.equal(get("empty-bus-status").hidden, false);
assert.equal(run("state.pingTimes.length"), 0);
run("updatePingAges()");
"""
        completed = subprocess.run(
            ["node", "-e", script, str(javascript)],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
