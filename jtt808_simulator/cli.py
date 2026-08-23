"""Command-line entry point for the OBU simulator."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys

from jtt808_server.observability import configure_logging

from .client import SimulatorError, run_simulator
from .config import load_simulator_config, with_endpoint_overrides


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run a finite or continuous JT/T 808 OBU client simulation"
    )
    parser.add_argument("--config", default="config/simulator.json", help="simulator JSON file")
    parser.add_argument("--host", help="override server.host")
    parser.add_argument("--port", type=int, help="override server.port")
    parser.add_argument("--transport", choices=("plain", "tls"), help="override server.transport")
    parser.add_argument(
        "--check-config",
        action="store_true",
        help="validate configuration and exit without connecting",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        config = load_simulator_config(args.config)
        config = with_endpoint_overrides(
            config, host=args.host, port=args.port, transport=args.transport
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"simulator configuration error: {exc}", file=sys.stderr)
        return 2
    configure_logging(config.log_level)
    if args.check_config:
        logging.getLogger("jtt808_simulator").info(
            "configuration valid",
            extra={"fields": {
                "host": config.endpoint.host,
                "port": config.endpoint.port,
                "transport": config.endpoint.transport,
                "terminal_id": config.terminal.terminal_id,
            }},
        )
        return 0
    try:
        result = asyncio.run(run_simulator(config))
    except KeyboardInterrupt:
        logging.getLogger("jtt808_simulator").info("simulator stopped")
        return 130
    except SimulatorError as exc:
        logging.getLogger("jtt808_simulator").error(str(exc))
        return 1
    print(json.dumps({"status": "complete", **result.as_dict()}, sort_keys=True))
    return 0
