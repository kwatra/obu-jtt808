"""Structured logging, Prometheus metrics, and health endpoints."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import threading
from typing import Any, Callable


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        document: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        fields = getattr(record, "fields", None)
        if isinstance(fields, dict):
            document.update(fields)
        if record.exc_info:
            document["exception"] = self.formatException(record.exc_info)
        return json.dumps(document, separators=(",", ":"), sort_keys=True)


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)


class Metrics:
    def __init__(self):
        self._lock = threading.Lock()
        self._counters: Counter[tuple[str, tuple[tuple[str, str], ...]]] = Counter()
        self._gauges: dict[tuple[str, tuple[tuple[str, str], ...]], float] = {}

    @staticmethod
    def _key(name: str, labels: dict[str, Any]) -> tuple[str, tuple[tuple[str, str], ...]]:
        return name, tuple(sorted((key, str(value)) for key, value in labels.items()))

    def increment(self, name: str, amount: int = 1, **labels: Any) -> None:
        with self._lock:
            self._counters[self._key(name, labels)] += amount

    def set_gauge(self, name: str, value: float, **labels: Any) -> None:
        with self._lock:
            self._gauges[self._key(name, labels)] = value

    def render_prometheus(self) -> str:
        lines: list[str] = []
        with self._lock:
            counters = list(self._counters.items())
            gauges = list(self._gauges.items())
        for (name, labels), value in sorted(counters):
            lines.append(f"# TYPE jtt808_{name} counter")
            lines.append(f"jtt808_{name}{_labels(labels)} {value}")
        for (name, labels), value in sorted(gauges):
            lines.append(f"# TYPE jtt808_{name} gauge")
            lines.append(f"jtt808_{name}{_labels(labels)} {value:g}")
        return "\n".join(lines) + "\n"

    def snapshot(self) -> dict[str, list[dict[str, Any]]]:
        """Return a JSON-safe point-in-time copy without exposing internals."""
        with self._lock:
            counters = list(self._counters.items())
            gauges = list(self._gauges.items())

        def serialize(
            values: list[tuple[tuple[str, tuple[tuple[str, str], ...]], float]]
        ) -> list[dict[str, Any]]:
            return [
                {"name": name, "labels": dict(labels), "value": value}
                for (name, labels), value in sorted(values)
            ]

        return {"counters": serialize(counters), "gauges": serialize(gauges)}


def _labels(labels: tuple[tuple[str, str], ...]) -> str:
    if not labels:
        return ""
    encoded = ",".join(
        f'{key}="{value.replace(chr(92), chr(92) * 2).replace(chr(34), chr(92) + chr(34))}"'
        for key, value in labels
    )
    return "{" + encoded + "}"


class HealthServer:
    def __init__(
        self,
        host: str,
        port: int,
        metrics: Metrics,
        readiness: Callable[[], tuple[bool, dict[str, Any]]],
    ):
        self.host = host
        self.port = port
        self.metrics = metrics
        self.readiness = readiness
        self.server: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        metrics = self.metrics
        readiness = self.readiness

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 - stdlib callback name
                if self.path == "/healthz":
                    self._send(200, b'{"status":"alive"}\n', "application/json")
                elif self.path == "/readyz":
                    ready, detail = readiness()
                    payload = json.dumps(
                        {"status": "ready" if ready else "not_ready", **detail},
                        separators=(",", ":"),
                        sort_keys=True,
                    ).encode("utf-8") + b"\n"
                    self._send(200 if ready else 503, payload, "application/json")
                elif self.path == "/metrics":
                    self._send(
                        200,
                        metrics.render_prometheus().encode("utf-8"),
                        "text/plain; version=0.0.4",
                    )
                else:
                    self._send(404, b"not found\n", "text/plain")

            def _send(self, status: int, payload: bytes, content_type: str) -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, _format: str, *_args: Any) -> None:
                return

        self.server = ThreadingHTTPServer((self.host, self.port), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(
            target=self.server.serve_forever, name="jtt808-health", daemon=True
        )
        self.thread.start()

    def stop(self) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
        if self.thread is not None:
            self.thread.join(timeout=5)
            self.thread = None
