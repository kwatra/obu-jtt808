"""Run the real read-only dashboard against disposable synthetic data on loopback."""

from __future__ import annotations

import argparse
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import math
from pathlib import Path
import tempfile
import time

from jtt808_server.config import DashboardConfig
from jtt808_server.dashboard import DashboardQueries, DashboardServer
from jtt808_server.observability import Metrics
from jtt808_server.protocol import build_frame, parse_frame, parse_message_body
from jtt808_server.storage import SQLiteStore
from jtt808_simulator.client import build_location_body, build_registration_body
from jtt808_simulator.config import SimulatorConfig, TerminalConfig, TrafficConfig


class PreviewQueries(DashboardQueries):
    def snapshot(self, *args, **kwargs):
        payload = super().snapshot(*args, **kwargs)
        payload["preview"] = True
        return payload


def preview_config(port: int, *, map_tiles: bool = False) -> DashboardConfig:
    return DashboardConfig(
        enabled=True, host="127.0.0.1", port=port,
        tile_url="https://tile.openstreetmap.org/{z}/{x}/{y}.png" if map_tiles else "",
        tile_attribution="(c) OpenStreetMap contributors" if map_tiles else "",
        tile_attribution_url="https://www.openstreetmap.org/copyright" if map_tiles else "",
    )


def seed_preview(store: SQLiteStore, now: datetime) -> None:
    for bus in range(1, 5):
        config = SimulatorConfig(
            terminal=TerminalConfig(
                terminal_id=f"{bus:012d}", model="LOCAL-DEMO",
                hardware_id=f"DEMO{bus}", plate=f"DEMO BUS {bus}",
            ),
        )
        record(
            store, config, 0x0100, build_registration_body(config),
            now - timedelta(hours=23), 1, "registration",
        )
        if bus == 4:
            record(
                store, config, 0x0002, b"", now - timedelta(minutes=12),
                2, "heartbeat", accepted=False,
            )
            continue
        for index in range(95):
            end = now - timedelta(seconds=15 if bus < 3 else 2700)
            # Two separate reporting periods exercise genuine time-gap segmentation.
            gps = end - timedelta(seconds=(94 - index) * 30 + (600 if index < 45 else 0))
            angle = index * 0.055 + bus * 0.8
            traffic = replace(
                config.traffic,
                latitude=12.9716 + bus * 0.012 + math.sin(angle) * 0.01,
                longitude=77.5946 + bus * 0.008 + math.cos(angle) * 0.017,
                latitude_step=0, longitude_step=0,
                speed_kph=(0, 12, 28, 45)[(index // 8 + bus) % 4],
                direction_degrees=int(math.degrees(angle)) % 360,
                satellite_count=9 + bus, mileage_km=100 + index * 0.25,
            )
            sample = replace(config, traffic=traffic)
            record(
                store, sample, 0x0200, build_location_body(sample, gps, 0),
                gps + timedelta(seconds=4), index + 10, "location_report",
            )
        record(store, config, 0x0002, b"", end + timedelta(seconds=5), 110, "heartbeat")


def record(
    store: SQLiteStore, config: SimulatorConfig, message_id: int, body: bytes,
    received: datetime, serial: int, name: str, *, accepted: bool = True,
) -> None:
    message = parse_frame(build_frame(message_id, config.terminal.terminal_id, serial, body))
    result = store.record_message(
        message, parse_message_body(message),
        listener="plain", peer_ip="192.0.2.1", peer_port=41000,
        accepted=accepted, message_name=name,
        error_code=None if accepted else "authentication_required",
    )
    timestamp = received.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    store.connection.execute(
        "UPDATE raw_frames SET received_at=? WHERE id=?", (timestamp, result.raw_frame_id)
    )
    if message_id == 0x0200:
        store.connection.execute(
            "UPDATE locations SET first_received_at=? WHERE raw_frame_id=?",
            (timestamp, result.raw_frame_id),
        )
    store.connection.commit()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=9111)
    parser.add_argument(
        "--map-tiles", action="store_true",
        help="Load OpenStreetMap tiles in the browser for the synthetic preview.",
    )
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    with tempfile.TemporaryDirectory(prefix="jtt808-ui-preview-") as temporary:
        store = SQLiteStore(str(Path(temporary) / "synthetic.sqlite3"))
        store.open()
        server = None
        try:
            seed_preview(store, datetime.now(timezone.utc))
            metrics = Metrics()
            metrics.set_gauge("configured_devices", 4)
            metrics.set_gauge("active_connections", 2)
            metrics.increment("connections_total", 8, listener="plain")
            dashboard_config = preview_config(args.port, map_tiles=args.map_tiles)
            server = DashboardServer(
                dashboard_config, store.path, metrics,
                lambda: (True, {"database": "open", "listeners": ["synthetic preview"]}),
            )
            server.queries = PreviewQueries(store.path, dashboard_config)
            server.start()
            print(f"Synthetic dashboard preview: http://127.0.0.1:{server.port}/", flush=True)
            print("Loopback only; no OBU listener or AWS connection. Ctrl+C stops.", flush=True)
            print(
                "OpenStreetMap tiles enabled: the provider receives your browser IP and displayed map area."
                if args.map_tiles else "External map tiles disabled.",
                flush=True,
            )
            serial = 200
            while True:
                time.sleep(10)
                now = datetime.now(timezone.utc)
                for bus in (1, 2):
                    config = SimulatorConfig(
                        terminal=TerminalConfig(terminal_id=f"{bus:012d}"),
                        traffic=TrafficConfig(
                            latitude=12.98 + bus * 0.012,
                            longitude=77.61 + bus * 0.008,
                            latitude_step=0, longitude_step=0,
                            speed_kph=0,
                        ),
                    )
                    record(store, config, 0x0200, build_location_body(config, now, 0),
                           now, serial % 65536, "location_report")
                serial += 1
        except KeyboardInterrupt:
            print("\nStopping synthetic preview.", flush=True)
        finally:
            if server is not None:
                server.stop()
            store.close()


if __name__ == "__main__":
    main()
