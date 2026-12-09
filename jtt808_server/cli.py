"""Command-line entry point."""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import asdict
import json
import logging
import signal

from .config import DeviceRegistry, ServerConfig
from .observability import configure_logging
from .service import JT808Service, TLSContextManager
from .storage import SQLiteStore


LOG = logging.getLogger("jtt808.cli")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Plain TCP and TLS transport listeners for JT/T 808 OBU traffic"
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check-config", action="store_true")
    group.add_argument("--migrate-only", action="store_true")
    group.add_argument("--print-effective-config", action="store_true")
    return parser


def _load_and_check(config: ServerConfig) -> DeviceRegistry:
    registry = DeviceRegistry() if config.disable_device_checks else DeviceRegistry.load(
        config.device_registry_path,
        allow_inline_secrets=config.allow_inline_secrets,
    )
    if config.tls.enabled:
        TLSContextManager(config.tls)
    return registry


async def _run(config: ServerConfig, registry: DeviceRegistry) -> int:
    service = JT808Service(config, registry=registry)
    await service.start()
    stopped = asyncio.Event()
    loop = asyncio.get_running_loop()

    def request_stop() -> None:
        stopped.set()

    for event_signal in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(event_signal, request_stop)
        except (NotImplementedError, RuntimeError):
            signal.signal(
                event_signal,
                lambda _signum, _frame: loop.call_soon_threadsafe(request_stop),
            )

    if hasattr(signal, "SIGHUP"):
        try:
            loop.add_signal_handler(signal.SIGHUP, service.reload)
        except (NotImplementedError, RuntimeError):
            pass

    try:
        await stopped.wait()
    finally:
        await service.stop()
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        config = ServerConfig.from_environment()
        configure_logging(config.log_level)
        if args.migrate_only:
            store = SQLiteStore(config.database_path)
            store.open()
            store.close()
            print(f"database schema ready: {config.database_path}")
            return 0
        registry = _load_and_check(config)
        if args.check_config:
            print(f"configuration valid; {len(registry)} enabled device record(s)")
            if config.disable_device_checks:
                print("WARNING: device admission and authentication checks are disabled")
            return 0
        if args.print_effective_config:
            effective = asdict(config)
            effective["configured_devices"] = len(registry)
            print(json.dumps(effective, indent=2, sort_keys=True))
            return 0
        return asyncio.run(_run(config, registry))
    except (OSError, ValueError, RuntimeError) as exc:
        LOG.error(
            "startup_failed",
            extra={"fields": {"event": "startup_failed", "error": str(exc)}},
        )
        return 2
