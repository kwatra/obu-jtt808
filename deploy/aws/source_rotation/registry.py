"""On-VM, add-only source admission from independently verified raw authentication.

The caller must hold its global lifecycle lock across each operation. This module
has no AWS, packet-capture, SSH or OBU control. The outer guardian must close its
temporary ingress even if this module fails. ``start`` creates a fresh encrypted
backup and an immutable high-water baseline; subsequent instances resume from
root-only state. A secondary maximum 15-minute admission cutoff starts on the
first scan, not during pre-opening backup. The guardian owns the actual approved
1–15-minute ingress window (five minutes by default) and its shorter rolling lease.

Only two distinct raw-row arrivals with matching configured credentials qualify.
Identical retransmissions count as arrivals, not independent cryptographic proofs:
JT/T 808 authentication is replayable, and public carrier NAT can be shared.
Unrestricted devices are skipped, never silently narrowed. Existing CIDRs and all
other JSON values are preserved. Successful reload does not prove physical ingest.
``stale_sources`` only plans firewall removals. Stale registry CIDRs remain as
restrictive anchors until a replacement or separately approved registry maintenance;
removing the corresponding AWS /32 closes that source without emptying the registry.
Registry-permitted sources can qualify again in a later run: the registry is not
the firewall baseline. Their admission records eligibility without rewriting or
reloading unchanged registry bytes, allowing the caller to restore their AWS /32.
"""

from __future__ import annotations

from collections import Counter
from contextlib import contextmanager, redirect_stdout
import copy
from datetime import datetime
from functools import wraps
import hashlib
import hmac
import io
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import secrets
import signal
import sqlite3
import stat
import subprocess
import time
import urllib.request

from jtt808_server import config as config_module
from jtt808_server import protocol as protocol_module
from jtt808_server.config import DeviceRegistry, ServerConfig
from jtt808_server.protocol import ProtocolError, parse_frame


REGISTRY = Path("/etc/obu-jtt808/devices.json")
DATABASE = Path("/var/lib/obu-jtt808/jtt808.sqlite3")
CURRENT = Path("/opt/obu-jtt808/current")
MAX_ROWS = 500
MAX_SOURCES = 50
MAX_PER_TERMINAL = 5
MAX_RAW = 4096
MAX_REGISTRY = 2 * 1024 * 1024
STATE_NAME = "registry-monitor.json"


class RegistryError(RuntimeError):
    """Sanitized failure: never include raw bytes, credentials or command output."""


def _require(condition, reason):
    if not condition:
        raise RegistryError(reason)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _read_bounded(path):
    with path.open("rb") as source:
        data = source.read(MAX_REGISTRY + 1)
    _require(len(data) <= MAX_REGISTRY, "file_too_large")
    return data


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result, "duplicate_json_key")
        result[key] = value
    return result


def _json(data):
    try:
        return json.loads(data, object_pairs_hook=_unique_object)
    except (ValueError, UnicodeError, TypeError):
        raise RegistryError("invalid_json") from None


def _metadata(path):
    value = path.stat()
    return {"mode": stat.S_IMODE(value.st_mode), "uid": value.st_uid, "gid": value.st_gid}


def _public_cidr(value):
    try:
        address = ipaddress.IPv4Address(value)
    except (ValueError, TypeError):
        raise RegistryError("not_public_ipv4") from None
    _require(address.is_global and not (
        address.is_multicast or address.is_reserved or address.is_loopback
        or address.is_unspecified or address.is_link_local
    ), "not_public_ipv4")
    return f"{address}/32"


def _bounded(seconds, rollback_reserve=0):
    def decorate(operation):
        @wraps(operation)
        def call(self, *args, **kwargs):
            previous = (getattr(self, "_operation_deadline", None),
                        getattr(self, "_rollback_reserve", 0))
            self._operation_deadline = time.monotonic() + seconds
            self._rollback_reserve = rollback_reserve
            try:
                return operation(self, *args, **kwargs)
            finally:
                self._operation_deadline, self._rollback_reserve = previous
        return call
    return decorate


class RegistryMonitor:
    """Resume-safe monitor; override OS adapter methods only in synthetic tests.

    ``window_seconds`` may be 1..900; its default is only a secondary 15-minute
    safety cap, not the guardian's five-minute default ingress window.
    The first scan arms that secondary deadline; resuming never renews it.
    Scan waits share an eight-second budget. Admission waits share 18 seconds,
    reserving six for rollback; constructor process inspection allows two seconds.
    These bound managed waits, not uninterruptible kernel/filesystem failures.
    No bootstrap flag is necessary: construction reads runtime identity/config,
    and ``start()`` alone creates backup/state. Calling start again is an error.
    """

    def __init__(self, work: Path, helper, *, scope: list[str] | None = None,
                 window_seconds: int = 900, allow_unknown_terminals: bool = False):
        _require(type(allow_unknown_terminals) is bool
                 and (not allow_unknown_terminals or scope is None), "invalid_test_policy")
        self.allow_unknown_terminals = allow_unknown_terminals
        _require(type(window_seconds) is int and 1 <= window_seconds <= 900,
                 "invalid_window")
        _require(scope is None or (
            isinstance(scope, list) and len(scope) <= MAX_SOURCES
            and all(isinstance(item, str) and re.fullmatch(r"(?:[0-9]{12}|[0-9]{20})", item)
                    for item in scope)
            and len(set(scope)) == len(scope)), "invalid_scope")
        self.work = Path(work)
        self.helper = helper
        self.scope = sorted(scope) if scope is not None else None
        self.window_seconds = window_seconds
        self.registry_path = REGISTRY
        self.database_path = DATABASE
        self.state_path = self.work / STATE_NAME
        self.runtime = self._runtime()
        self.environment = self.runtime["environment"]
        try:
            self.config = ServerConfig.from_environment(self.environment)
        except (ValueError, TypeError, OSError):
            raise RegistryError("invalid_process_configuration") from None
        _require(self.config.device_registry_path == str(REGISTRY)
                 and self.config.database_path == str(DATABASE), "unexpected_data_paths")
        _require(self.config.plain.enabled and self.config.plain.port == 6807
                 and not self.config.tls.enabled, "plain_only_required")
        _require(self.config.require_authentication, "authentication_required")
        _require(self.config.metrics.enabled and self.config.metrics.host == "127.0.0.1"
                 and self.config.metrics.port == 9108, "loopback_metrics_required")
        self._check_paths()

    def _runtime(self):
        import pwd

        _require(os.geteuid() == 0, "root_required")
        try:
            unit = subprocess.run(
                ["systemctl", "show", "obu-jtt808", "--property=MainPID,User,Group,ActiveState"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=self._timeout(2), check=True,
            ).stdout.decode("utf-8")
            fields = dict(line.split("=", 1) for line in unit.splitlines() if "=" in line)
            _require(fields.get("ActiveState") == "active"
                     and fields.get("User") == fields.get("Group") == "obu-jtt808",
                     "unexpected_service_identity")
            pid = int(fields["MainPID"])
            _require(pid > 1, "service_not_running")
            proc = Path("/proc") / str(pid)
            account = pwd.getpwnam("obu-jtt808")
            status = dict(line.split(":", 1) for line in (proc / "status").read_text().splitlines()
                          if ":" in line)
            _require([int(v) for v in status["Uid"].split()] == [account.pw_uid] * 4
                     and [int(v) for v in status["Gid"].split()] == [account.pw_gid] * 4,
                     "unexpected_process_identity")
            _require(CURRENT.is_symlink(), "active_release_not_symlink")
            release = CURRENT.resolve(strict=True)
            _require(release.parent == CURRENT.parent / "releases"
                     and (proc / "cwd").resolve(strict=True) == release,
                     "unexpected_running_release")
            _require(all(Path(module.__file__).resolve() == release / "jtt808_server" / name
                         for module, name in ((config_module, "config.py"),
                                              (protocol_module, "protocol.py"))),
                     "parser_not_from_running_release")
            executable = (proc / "exe").resolve(strict=True)
            command = (proc / "cmdline").read_bytes().rstrip(b"\0").split(b"\0")
            _require(command == [b"/usr/bin/python3", b"-m", b"jtt808_server"]
                     and executable == Path("/usr/bin/python3").resolve(strict=True),
                     "unexpected_service_command")
            raw_environment = (proc / "environ").read_bytes()
            _require(len(raw_environment) <= MAX_REGISTRY, "environment_too_large")
            environment = dict(item.decode("utf-8").split("=", 1)
                               for item in raw_environment.split(b"\0") if item)
            start_ticks = (proc / "stat").read_text().rsplit(")", 1)[1].split()[19]
            return {
                "pid": pid, "start_ticks": start_ticks,
                "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
                "uid": account.pw_uid, "gid": account.pw_gid,
                "groups": sorted(int(value) for value in status["Groups"].split()),
                "release": str(release), "executable": str(executable),
                "environment": environment,
            }
        except RegistryError:
            raise
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            raise RegistryError("process_identity_unavailable") from None

    def _check_paths(self):
        _require(self.work.is_absolute() and self.work.is_dir()
                 and self.work.resolve() == self.work,
                 "private_work_directory_required")
        _require(_metadata(self.work)["uid"] == 0
                 and _metadata(self.work)["mode"] == 0o700, "private_work_directory_required")
        for path in (self.registry_path, self.database_path):
            _require(path.is_file() and not path.is_symlink(), "unexpected_data_file")
        _require(self.registry_path.stat().st_uid == 0
                 and not self.registry_path.stat().st_mode & 0o022, "registry_not_protected")
        _require(Path(self.helper.DB) == DATABASE and Path(self.helper.CURRENT) == CURRENT,
                 "unexpected_backup_helper_paths")

    @staticmethod
    def _private_file(path):
        _require(path.is_file() and not path.is_symlink()
                 and _metadata(path)["uid"] == 0 and _metadata(path)["mode"] == 0o600,
                 "state_file_not_private")

    def _identity(self):
        return {key: value for key, value in self.runtime.items() if key != "environment"}

    def _environment_digest(self):
        return _sha(json.dumps(self.environment, sort_keys=True).encode("utf-8"))

    def _check_runtime(self):
        _require(self._runtime() == self.runtime, "running_process_changed")

    def _timeout(self, maximum):
        deadline = getattr(self, "_operation_deadline", None)
        if deadline is None:
            return maximum
        remaining = deadline - getattr(self, "_rollback_reserve", 0) - time.monotonic()
        _require(remaining > 0, "operation_time_budget_exhausted")
        return min(maximum, remaining)

    def _registry_at(self, path):
        # DeviceRegistry resolves auth_code_file relative to the service cwd.
        previous = Path.cwd()
        try:
            os.chdir(self.runtime["release"])
            return DeviceRegistry.load(
                path, allow_inline_secrets=self.config.allow_inline_secrets,
                environment=self.environment,
            )
        finally:
            os.chdir(previous)

    def _read_registry(self):
        try:
            _require(self.registry_path.stat().st_size <= MAX_REGISTRY, "registry_too_large")
            original = _read_bounded(self.registry_path)
            data = _json(original)
            _require(isinstance(data, dict) and isinstance(data.get("devices"), dict),
                     "invalid_registry")
            _require(len(data["devices"]) <= 500, "too_many_registry_devices")
            registry = self._registry_at(self.registry_path)
            _require(_read_bounded(self.registry_path) == original, "registry_changed_during_read")
            for item in data["devices"].values():
                _require("source_cidrs" not in item or (
                    isinstance(item["source_cidrs"], list)
                    and all(isinstance(cidr, str) for cidr in item["source_cidrs"])),
                    "invalid_source_list")
            return original, data, registry
        except RegistryError:
            raise
        except (OSError, ValueError, TypeError, AttributeError):
            raise RegistryError("registry_load_failed") from None

    @contextmanager
    def _connection(self):
        try:
            connection = sqlite3.connect(self.database_path.resolve().as_uri() + "?mode=ro",
                                         uri=True, timeout=self._timeout(1))
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only=ON")
            connection.execute("PRAGMA temp_store=MEMORY")
            connection.execute("PRAGMA cache_size=-2048")
            deadline = time.monotonic() + self._timeout(5)
            connection.set_progress_handler(
                lambda: int(time.monotonic() >= deadline), 1000)
            try:
                yield connection
            finally:
                connection.close()
        except sqlite3.Error:
            raise RegistryError("database_read_failed") from None

    def _save(self, state):
        self.helper.save(self.state_path, state)
        self._sync_directory(self.work)

    def _load(self):
        _require(self.state_path.is_file() and not self.state_path.is_symlink(),
                 "monitor_not_started")
        self._private_file(self.state_path)
        state = _json(_read_bounded(self.state_path))
        _require(state.get("version") == 1 and state["identity"] == self._identity()
                 and state["environment_digest"] == self._environment_digest(),
                 "monitor_identity_changed")
        _require(self.scope is None or self.scope == state["scope"], "scope_changed")
        _require(self.allow_unknown_terminals == state.get("allow_unknown_terminals", False),
                 "test_policy_changed")
        self._check_runtime()
        if state.get("transaction"):
            state = self._recover(state)
        _require(_sha(_read_bounded(self.registry_path)) == state["registry_sha256"]
                 and _metadata(self.registry_path) == state["registry_metadata"],
                 "registry_compare_and_swap_failed")
        rollback = self.work / "registry-rollback.json"
        if rollback.exists():
            self._private_file(rollback)
            _require(_sha(_read_bounded(rollback)) == state.get("last_registry_before_sha256"),
                     "unexpected_rollback_artifact")
            rollback.unlink()
            self._sync_directory(self.work)
        return state

    def _within_window(self, state):
        wall, monotonic = time.time(), time.monotonic()
        _require(state["expires_at"] is not None
                 and state["scan_started_at"] - 5 <= wall < state["expires_at"]
                 and state["scan_started_monotonic"] <= monotonic < state["deadline_monotonic"],
                 "discovery_window_expired_or_clock_changed")

    def _arm_scan(self, state):
        if state["expires_at"] is not None:
            return
        wall, monotonic = time.time(), time.monotonic()
        _require(state["backup_completed_at"] - 5 <= wall < state["backup_completed_at"] + 900
                 and state["backup_completed_monotonic"] <= monotonic
                 < state["backup_completed_monotonic"] + 900, "backup_too_old_or_clock_changed")
        state.update(scan_started_at=wall, scan_started_monotonic=monotonic,
                     expires_at=wall + state["window_seconds"],
                     deadline_monotonic=monotonic + state["window_seconds"])
        self._save(state)

    @staticmethod
    def _schema(connection):
        rows = [tuple(row) for row in connection.execute(
            "SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name")]
        return _sha(json.dumps(rows).encode())

    def start(self):
        """Create a fresh baseline/verified backup before any admission."""
        _require(not self.state_path.exists()
                 and not (self.work / "backup-verification.json").exists(),
                 "monitor_already_started")
        self._check_runtime()
        original, data, registry = self._read_registry()
        enabled = sorted(key for key in data["devices"] if registry.get(key) is not None)
        scope = enabled if self.scope is None else self.scope
        _require(all(key in enabled for key in scope), "scope_not_enabled_configured")
        _require(len(scope) <= MAX_SOURCES, "scope_limit_exceeded")
        self._health()
        with self._connection() as connection:
            connection.execute("BEGIN")
            highwater = connection.execute("SELECT COALESCE(MAX(id),0) FROM raw_frames").fetchone()[0]
            schema = self._schema(connection)
            active = [key for key in enabled if connection.execute(
                "SELECT 1 FROM raw_frames WHERE terminal_id=? AND accepted=1 AND id<=? "
                "AND julianday(received_at)>=julianday('now','-180 seconds') LIMIT 1",
                (key, highwater)).fetchone()]
        started_at, started_monotonic = time.time(), time.monotonic()
        protected = self.helper.protected_snapshot()
        self.helper.save(self.work / "active-terminals.json", active)
        self.helper.save(self.work / "approved-terminals.json", enabled)
        self.helper.save(self.work / "protected-before.json", protected)
        try:
            with redirect_stdout(io.StringIO()):
                backup = self.helper.backup(self.work, {"registry_records": len(data["devices"])})
            _require(backup.get("sqlite_integrity") == "ok" and all(backup.get(key) is True for key in (
                "decrypt_byte_match", "config_decrypt_byte_match", "registry_archive_inspected",
                "root_only_key_and_directory_verified")), "backup_not_verified")
            _require(all(re.fullmatch(r"[0-9a-f]{64}", backup["ciphertext_sha256"][key])
                         for key in ("database", "protected")), "backup_not_verified")
        except RegistryError:
            raise
        except Exception:
            raise RegistryError("backup_failed") from None
        self._check_runtime()
        _require(self.helper.protected_snapshot() == protected
                 and _read_bounded(self.registry_path) == original, "backup_baseline_changed")
        state = {
            "version": 1, "identity": self._identity(), "scope": scope,
            "environment_digest": self._environment_digest(),
            "registry_sha256": _sha(original), "registry_metadata": _metadata(self.registry_path),
            "raw_start": highwater, "scanned_through": highwater, "schema_sha256": schema,
            "started_at": started_at, "expires_at": None, "window_seconds": self.window_seconds,
            "started_monotonic": started_monotonic,
            "scan_started_at": None, "scan_started_monotonic": None, "deadline_monotonic": None,
            "backup_completed_at": time.time(), "backup_completed_monotonic": time.monotonic(),
            "enabled_count": len(enabled), "evidence": [], "admitted": [], "rejected": {},
            "churn": False, "reloads": 0,
            "backup_ciphertext": backup["ciphertext_sha256"],
            "allow_unknown_terminals": self.allow_unknown_terminals,
            "initial_terminal_ids": sorted(data["devices"]),
            "test_records": {}, "test_secrets": {}, "test_admitted": [],
        }
        self._save(state)
        return {
            "registry_sha256": state["registry_sha256"], "raw_start": highwater,
            "highwater": highwater, "enabled_count": len(enabled), "scope_count": len(scope),
            "expires_at": state["expires_at"], "window_seconds": self.window_seconds,
            "backup_verified": True,
            "unrestricted_skipped": sum(not registry.get(key).source_networks for key in scope),
        }

    @staticmethod
    def _rows(connection, where, parameters, limit):
        # Bound blobs/text inside SQLite, before transferring rows into Python.
        return connection.execute(
            "SELECT id, substr(terminal_id,1,21) AS terminal_id, message_id, "
            "substr(peer_ip,1,46) AS peer_ip, substr(listener,1,16) AS listener, "
            "substr(error_code,1,64) AS error_code, length(raw) AS raw_length, "
            "substr(raw,1,?) AS raw FROM raw_frames WHERE " + where + " ORDER BY id LIMIT ?",
            (MAX_RAW, *parameters, limit))

    def _qualify(self, row, registry, scope, state=None):
        _require(row["raw_length"] <= MAX_RAW, "oversized")
        _require(row["listener"] == "plain", "not_plain")
        try:
            message = parse_frame(bytes(row["raw"]))
        except (ProtocolError, ValueError, TypeError):
            raise RegistryError("malformed_frame") from None
        header = message.header
        _require(header.terminal_id == row["terminal_id"]
                 and header.message_id == row["message_id"], "stored_header_mismatch")
        _require(not header.encryption, "encryption_unsupported")
        _require(not header.subpackaged, "subpackaging_unsupported")
        _require(row["error_code"] != "connection_identity_changed", "connection_identity_changed")
        if state is not None and self._test_identity(header.terminal_id, state):
            _require(not state.get("test_access_revoked"), "test_window_closed")
            _require(header.message_id == 0x0100, "test_registration_required")
            try:
                protocol_module.parse_registration(message.body, header.versioned)
            except ProtocolError:
                raise RegistryError("malformed_registration") from None
            return header.terminal_id, _public_cidr(row["peer_ip"])
        _require(header.message_id == 0x0102, "not_authentication")
        record = registry.get(header.terminal_id)
        _require(record is not None, "unknown_or_disabled")
        _require(header.terminal_id in scope, "outside_scope")
        _require(record.source_networks, "unrestricted_skipped")
        _require(record.authentication_code != b"123456", "default_authentication_skipped")
        _require(hmac.compare_digest(record.authentication_code, message.body),
                 "authentication_mismatch")
        cidr = _public_cidr(row["peer_ip"])
        return header.terminal_id, cidr

    def _test_identity(self, terminal, state):
        return (self.allow_unknown_terminals
                and terminal not in state["initial_terminal_ids"])

    @_bounded(8)
    def scan(self):
        """Read at most 500 new raw arrivals; return sanitized qualifying sources."""
        state = self._load()
        self._arm_scan(state)
        self._within_window(state)
        _, _, registry = self._read_registry()
        evidence = {(item["terminal_id"], item["cidr"]): item for item in state["evidence"]}
        rejected = Counter()
        scanned = 0
        with self._connection() as connection:
            _require(self._schema(connection) == state["schema_sha256"], "database_schema_changed")
            maximum = connection.execute("SELECT COALESCE(MAX(id),0) FROM raw_frames").fetchone()[0]
            _require(maximum >= state["scanned_through"], "database_highwater_regressed")
            for row in self._rows(connection, "id>? AND id<=?",
                                  (state["scanned_through"], maximum), MAX_ROWS):
                self._timeout(1)
                state["scanned_through"] = row["id"]
                scanned += 1
                try:
                    key = self._qualify(row, registry, state["scope"], state)
                    is_test = self._test_identity(key[0], state)
                    if any((item["terminal_id"], item["cidr"]) == key
                           for item in state["admitted"] + state.get("test_admitted", [])):
                        rejected["already_admitted"] += 1
                        continue
                    if key not in evidence:
                        terminal_count = sum(terminal == key[0] for terminal, _ in evidence)
                        _require(len(evidence) < MAX_SOURCES and terminal_count < MAX_PER_TERMINAL,
                                 "new_source_churn")
                        evidence[key] = {
                            "terminal_id": key[0], "cidr": key[1], "matches": 0, "evidence_ids": [],
                        }
                    item = evidence[key]
                    if is_test:
                        digest = _sha(parse_frame(bytes(row["raw"])).body)
                        if item.get("registration_digest") != digest:
                            item.update(matches=0, evidence_ids=[], registration_digest=digest)
                    item["matches"] = min(item["matches"] + 1, 1000000000)
                    if len(item["evidence_ids"]) < 2:
                        item["evidence_ids"].append(row["id"])
                except RegistryError as error:
                    rejected[str(error)] += 1
                    if str(error) == "new_source_churn":
                        state["churn"] = True
        state["evidence"] = list(evidence.values())
        state["rejected"] = dict(Counter(state["rejected"]) + rejected)
        self._save(state)
        admitted = {(item["terminal_id"], item["cidr"])
                    for item in state["admitted"] + state.get("test_admitted", [])}
        result = {
            "candidates": [{key: item[key] for key in ("terminal_id", "cidr", "matches")}
                           for pair, item in evidence.items()
                           if item["matches"] >= 2 and pair not in admitted
                           and not self._test_identity(pair[0], state)],
            "scanned_through": state["scanned_through"], "highwater": maximum,
            "scanned": scanned, "has_more": state["scanned_through"] < maximum,
            "rejected": dict(rejected), "rejected_total": state["rejected"],
            "new_source_churn": state["churn"], "expires_at": state["expires_at"],
        }
        if self.allow_unknown_terminals:
            result["test_candidates"] = [
                {key: item[key] for key in ("terminal_id", "cidr", "matches")}
                for pair, item in evidence.items()
                if item["matches"] >= 2 and pair not in admitted
                and self._test_identity(pair[0], state)]
        return result

    def _health(self):
        try:
            # Never inherit an HTTP proxy for a management-plane loopback read.
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open("http://127.0.0.1:9108/readyz", timeout=self._timeout(1)) as response:
                ready = _json(response.read(4097))
            _require(ready == {"status": "ready", "database": "open", "listeners": ["plain"]},
                     "service_not_ready_plain")
            with opener.open("http://127.0.0.1:9108/metrics", timeout=self._timeout(1)) as response:
                body = response.read(1024 * 1024 + 1)
            _require(len(body) <= 1024 * 1024, "metrics_too_large")
            text = body.decode("utf-8")
            match = re.search(r"^jtt808_reloads_total ([0-9.eE+-]+)$", text, re.MULTILINE)
            reloads = float(match[1]) if match else 0.0
            _require(math.isfinite(reloads) and reloads >= 0, "invalid_reload_metric")
            return {"ready": True, "reloads": reloads}
        except RegistryError:
            raise
        except (OSError, ValueError):
            raise RegistryError("health_read_failed") from None

    def _validate_candidate(self, path):
        environment = dict(self.environment)
        environment["JTT808_DEVICE_REGISTRY"] = str(path)
        try:
            result = subprocess.run(
                [self.runtime["executable"], "-m", "jtt808_server", "--check-config"],
                cwd=self.runtime["release"], env=environment,
                user=self.runtime["uid"], group=self.runtime["gid"],
                extra_groups=self.runtime["groups"], stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=self._timeout(4),
            )
            _require(result.returncode == 0, "candidate_validation_failed")
        except RegistryError:
            raise
        except (OSError, ValueError, subprocess.SubprocessError):
            raise RegistryError("candidate_validation_failed") from None

    def _reload(self):
        deadline = time.monotonic() + self._timeout(5)
        self._check_runtime()
        before = self._health()["reloads"]
        try:
            os.kill(self.runtime["pid"], signal.SIGHUP)
        except OSError:
            raise RegistryError("reload_signal_failed") from None
        while time.monotonic() < deadline:
            self._timeout(1)
            self._check_runtime()
            try:
                health = self._health()
                if health["reloads"] > before:
                    return health["reloads"]
            except RegistryError:
                pass
            time.sleep(0.1)
        raise RegistryError("reload_not_verified")

    @staticmethod
    def _sync_directory(path):
        descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    @staticmethod
    def _write_file(path, content, metadata):
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(descriptor, "wb") as output:
                output.write(content)
                output.flush()
                os.fchown(output.fileno(), metadata["uid"], metadata["gid"])
                os.fchmod(output.fileno(), metadata["mode"])
                os.fsync(output.fileno())
        except BaseException:
            path.unlink(missing_ok=True)
            raise

    def _replace(self, path):
        os.replace(path, self.registry_path)
        self._sync_directory(self.registry_path.parent)

    @_bounded(18, rollback_reserve=6)
    def admit(self, candidates: list[dict]):
        """Validate caller nominations against private evidence; activate or roll back."""
        state = self._load()
        self._within_window(state)
        _require(self._protected_preserved(state), "protected_configuration_changed")
        _require(isinstance(candidates, list) and len(candidates) <= MAX_SOURCES,
                 "invalid_candidates")
        original, data, registry = self._read_registry()
        _require(_sha(original) == state["registry_sha256"], "registry_compare_and_swap_failed")
        known = {(item["terminal_id"], item["cidr"]): item for item in state["evidence"]}
        admitted = {(item["terminal_id"], item["cidr"]) for item in state["admitted"]}
        nominated = set()
        registry_changed = False
        for candidate in candidates:
            _require(isinstance(candidate, dict), "invalid_candidates")
            terminal, cidr = candidate.get("terminal_id"), candidate.get("cidr")
            _require(isinstance(terminal, str) and isinstance(cidr, str)
                     and cidr.endswith("/32") and _public_cidr(cidr[:-3]) == cidr,
                     "invalid_candidates")
            pair = terminal, cidr
            _require(pair in known and known[pair]["matches"] >= 2, "unverified_nomination")
            if pair not in admitted:
                nominated.add(pair)
        _require(len(admitted | nominated) <= MAX_SOURCES, "source_limit_exceeded")
        with self._connection() as connection:
            _require(self._schema(connection) == state["schema_sha256"], "database_schema_changed")
            for pair in sorted(nominated):
                self._timeout(1)
                ids = known[pair]["evidence_ids"]
                _require(len(ids) == len(set(ids)) == 2
                         and all(state["raw_start"] < value <= state["scanned_through"] for value in ids),
                         "unverified_nomination")
                rows = list(self._rows(connection, "id IN (?,?)", ids, 2))
                _require(len(rows) == 2 and all(
                    self._qualify(row, registry, state["scope"]) == pair for row in rows),
                    "evidence_no_longer_matches")
                record = registry.get(pair[0])
                _require(record.source_networks, "unrestricted_skipped")
                if not record.permits_source(pair[1][:-3]):
                    data["devices"][pair[0]]["source_cidrs"].append(pair[1])
                    registry_changed = True
        if not nominated:
            return {"admitted": [], "registry_sha256": state["registry_sha256"],
                    "reload_count": state["reloads"], "pid": self.runtime["pid"],
                    "pid_unchanged": True, "registry_changed": False}
        additions = [{"terminal_id": terminal, "cidr": cidr}
                     for terminal, cidr in sorted(nominated)]
        if not registry_changed:
            self._check_runtime()
            self._health()
            self._within_window(state)
            _require(_read_bounded(self.registry_path) == original
                     and _metadata(self.registry_path) == state["registry_metadata"]
                     and self._protected_preserved(state), "registry_compare_and_swap_failed")
            state["admitted"].extend(additions)
            self._save(state)
            return {"admitted": additions, "registry_sha256": state["registry_sha256"],
                    "reload_count": state["reloads"], "pid": self.runtime["pid"],
                    "pid_unchanged": True, "registry_changed": False}
        return self._activate_registry(state, data, original, additions)

    def _activate_registry(self, state, data, original, additions, *, updates=None, within_window=True):
        candidate_bytes = (json.dumps(data, ensure_ascii=True, indent=2) + "\n").encode("utf-8")
        _require(len(candidate_bytes) <= MAX_REGISTRY, "registry_too_large")
        candidate_path = self.registry_path.with_name(".devices.source-rotation.candidate")
        rollback_path = self.work / "registry-rollback.json"
        _require(not candidate_path.exists() and not rollback_path.exists(), "activation_artifact_exists")
        original_state = copy.deepcopy(state)
        written = False
        try:
            self._write_file(candidate_path, candidate_bytes, state["registry_metadata"])
            self._validate_candidate(candidate_path)
            self._check_runtime()
            if within_window:
                self._within_window(state)
            _require(_read_bounded(self.registry_path) == original
                     and _metadata(self.registry_path) == state["registry_metadata"],
                     "registry_compare_and_swap_failed")
            self._write_file(rollback_path, original, {"mode": 0o600, "uid": 0, "gid": 0})
            state["transaction"] = {"candidate_sha256": _sha(candidate_bytes)}
            written = True
            self._save(state)
            self._replace(candidate_path)
            reload_metric = self._reload()
            _require(_read_bounded(self.registry_path) == candidate_bytes
                     and _metadata(self.registry_path) == state["registry_metadata"],
                     "activated_registry_changed")
            state["registry_sha256"] = _sha(candidate_bytes)
            state["last_registry_before_sha256"] = _sha(original)
            state["admitted"].extend(additions)
            if updates:
                state.update(updates)
            state["reloads"] += 1
            state.pop("transaction")
            self._save(state)
            rollback_path.unlink()
            self._sync_directory(self.work)
            return {"admitted": additions, "registry_sha256": state["registry_sha256"],
                    "reload_count": state["reloads"], "reload_metric": reload_metric,
                    "pid": self.runtime["pid"], "pid_unchanged": True, "registry_changed": True}
        except Exception:
            if written:
                self._rollback_reserve = 0
                try:
                    _require(_sha(_read_bounded(self.registry_path)) in {
                        _sha(original), _sha(candidate_bytes)}, "rollback_external_registry_drift")
                    candidate_path.unlink(missing_ok=True)
                    self._write_file(candidate_path, original, state["registry_metadata"])
                    self._replace(candidate_path)
                    self._reload()
                    _require(_read_bounded(self.registry_path) == original, "rollback_bytes_mismatch")
                    self._save(original_state)
                    rollback_path.unlink(missing_ok=True)
                except Exception:
                    raise RegistryError("activation_failed_rollback_unverified") from None
                raise RegistryError("activation_failed_rolled_back") from None
            rollback_path.unlink(missing_ok=True)
            raise RegistryError("admission_pre_activation_failed") from None
        finally:
            candidate_path.unlink(missing_ok=True)

    def _test_secret_path(self, terminal):
        _require(re.fullmatch(r"(?:[0-9]{12}|[0-9]{20})", terminal) is not None,
                 "invalid_test_terminal")
        return self.registry_path.with_name(f".{self.work.name}-{terminal}.test-secret")

    def _test_record(self, state, terminal):
        path = self._test_secret_path(terminal)
        expected = state["test_secrets"].get(terminal)
        if not path.exists():
            token = secrets.token_hex(16).encode("ascii")
            expected = {"sha256": _sha(token), "uid": 0, "gid": self.runtime["gid"], "mode": 0o640}
            state["test_secrets"][terminal] = expected
            self._save(state)
            self._write_file(path, token, expected)
        _require(expected is not None and not path.is_symlink()
                 and {"sha256": _sha(_read_bounded(path)), **_metadata(path)} == expected,
                 "test_secret_changed")
        return {
            "enabled": True, "auth_code_file": str(path), "source_cidrs": [],
            "description": "TEMPORARY TEST identity; not an approved physical bus",
        }

    @_bounded(18, rollback_reserve=6)
    def admit_tests(self, candidates):
        """Temporarily enroll registrations, never learn or replace a supplied token."""
        _require(self.allow_unknown_terminals, "test_enrollment_not_authorized")
        state = self._load()
        self._within_window(state)
        _require(not state.get("test_access_revoked"), "test_window_closed")
        _require(self._protected_preserved(state), "protected_configuration_changed")
        _require(isinstance(candidates, list) and len(candidates) <= 8, "invalid_candidates")
        original, data, registry = self._read_registry()
        known = {(row["terminal_id"], row["cidr"]): row for row in state["evidence"]}
        admitted = {(row["terminal_id"], row["cidr"]) for row in state["test_admitted"]}
        nominated = set()
        for candidate in candidates:
            _require(isinstance(candidate, dict), "invalid_candidates")
            terminal, cidr = candidate.get("terminal_id"), candidate.get("cidr")
            _require(isinstance(terminal, str) and isinstance(cidr, str)
                     and cidr.endswith("/32") and _public_cidr(cidr[:-3]) == cidr,
                     "invalid_candidates")
            pair = terminal, cidr
            _require(self._test_identity(terminal, state) and pair in known
                     and known[pair]["matches"] >= 2, "unverified_test_nomination")
            if pair not in admitted:
                nominated.add(pair)
        _require(len(admitted | nominated) + len(state["admitted"]) <= MAX_SOURCES,
                 "source_limit_exceeded")
        with self._connection() as connection:
            _require(self._schema(connection) == state["schema_sha256"], "database_schema_changed")
            for pair in sorted(nominated):
                ids = known[pair]["evidence_ids"]
                _require(len(ids) == len(set(ids)) == 2 and all(
                    state["raw_start"] < value <= state["scanned_through"] for value in ids),
                    "unverified_test_nomination")
                rows = list(self._rows(connection, "id IN (?,?)", ids, 2))
                _require(len(rows) == 2 and all(
                    self._qualify(row, registry, state["scope"], state) == pair
                    and _sha(parse_frame(bytes(row["raw"])).body) == known[pair]["registration_digest"]
                    for row in rows), "test_evidence_no_longer_matches")
        if not nominated:
            return {"test_admitted": [], "identity_verified": False}
        records = copy.deepcopy(state["test_records"])
        for terminal, cidr in sorted(nominated):
            if terminal in records:
                _require(data["devices"].get(terminal) == records[terminal], "test_record_changed")
            else:
                _require(terminal not in data["devices"], "test_identity_already_configured")
                records[terminal] = self._test_record(state, terminal)
            records[terminal]["source_cidrs"] = sorted(set(records[terminal]["source_cidrs"] + [cidr]))
            data["devices"][terminal] = records[terminal]
        additions = [{"terminal_id": terminal, "cidr": cidr} for terminal, cidr in sorted(nominated)]
        result = self._activate_registry(
            state, data, original, [],
            updates={"test_records": records, "test_admitted": state["test_admitted"] + additions})
        return {**result, "test_admitted": additions, "identity_verified": False, "temporary": True}

    @_bounded(18, rollback_reserve=6)
    def revoke_tests(self):
        """Revoke only this run's exact new records, retaining authenticated known-source additions."""
        _require(self.allow_unknown_terminals, "test_enrollment_not_authorized")
        state = self._load()
        _require(self._protected_preserved(state), "protected_configuration_changed")
        original, data, _ = self._read_registry()
        for terminal, expected in state["test_records"].items():
            _require(data["devices"].get(terminal) == expected, "test_record_changed")
            del data["devices"][terminal]
        if state["test_records"]:
            self._activate_registry(state, data, original, [], within_window=False,
                                    updates={"test_records": {}, "test_access_revoked": True})
        for terminal, expected in state["test_secrets"].items():
            path = self._test_secret_path(terminal)
            if path.exists():
                _require(not path.is_symlink()
                         and {"sha256": _sha(_read_bounded(path)), **_metadata(path)} == expected,
                         "test_secret_changed")
                path.unlink()
        self._sync_directory(self.registry_path.parent)
        state.update(test_secrets={}, test_access_revoked=True)
        self._save(state)
        return {"revoked": True, "terminal_ids": sorted({row["terminal_id"] for row in state["test_admitted"]}),
                "registry_sha256": state["registry_sha256"]}

    def _recover(self, state):
        """A process died after durable intent: restore/reload before resuming."""
        rollback = self.work / "registry-rollback.json"
        candidate = self.registry_path.with_name(".devices.source-rotation.candidate")
        self._rollback_reserve = 0
        try:
            self._private_file(rollback)
            original = _read_bounded(rollback)
            _require(_sha(original) == state["registry_sha256"], "rollback_bytes_changed")
            _require(_sha(_read_bounded(self.registry_path)) in {
                state["registry_sha256"], state["transaction"]["candidate_sha256"]},
                "rollback_external_registry_drift")
            candidate.unlink(missing_ok=True)
            self._write_file(candidate, original, state["registry_metadata"])
            self._replace(candidate)
            self._reload()
            _require(_read_bounded(self.registry_path) == original, "rollback_bytes_mismatch")
            state.pop("transaction")
            self._save(state)
            rollback.unlink()
        except Exception:
            raise RegistryError("interrupted_activation_rollback_unverified") from None
        finally:
            candidate.unlink(missing_ok=True)
        # Fail this tick explicitly; only a later call may continue discovery.
        raise RegistryError("interrupted_activation_rolled_back")

    @_bounded(8)
    def stale_sources(self, cidrs: list[str], stale_days: int = 5):
        """Plan firewall-only removals using ALL enabled identities, never scope.

        Only the latest timezone-qualified, positive, nonfuture accepted receive
        timestamp establishes age. Any invalid accepted timestamp makes age unknown.
        A shared source with recent accepted traffic stays. Current-run admissions
        stay even if only older accepted traffic exists for that source.

        This does not remove registry anchors: an empty source_cidrs list permits
        every source. The caller owns signed firewall mutation and deadline checks.
        """
        _require(type(stale_days) is int and stale_days > 0, "invalid_stale_days")
        _require(isinstance(cidrs, list) and len(cidrs) <= MAX_SOURCES
                 and all(isinstance(cidr, str) and cidr.endswith("/32")
                         and _public_cidr(cidr[:-3]) == cidr for cidr in cidrs),
                 "invalid_stale_sources")
        state = self._load()
        _, data, registry = self._read_registry()
        enabled = sorted(terminal for terminal in data["devices"]
                         if registry.get(terminal) is not None)
        sources = sorted(set(cidrs))
        current_run = {item["cidr"] for item in state["admitted"]}
        latest = {cidr[:-3]: None for cidr in sources}
        now = time.time()
        _require(math.isfinite(now) and now > 0, "invalid_observation_clock")
        ignored = 0
        uncertain = set()
        if latest and enabled:
            source_parameters = ",".join("?" for _ in latest)
            terminal_parameters = ",".join("?" for _ in enabled)
            with self._connection() as connection:
                _require(self._schema(connection) == state["schema_sha256"], "database_schema_changed")
                rows = connection.execute(
                    "SELECT peer_ip, substr(received_at,1,65) FROM raw_frames "
                    "WHERE accepted=1 AND valid=1 "
                    f"AND peer_ip IN ({source_parameters}) "
                    f"AND terminal_id IN ({terminal_parameters})",
                    (*latest, *enabled),
                )
                # Stream metadata only: no raw bodies and no per-arrival state.
                for row in rows:
                    self._timeout(1)
                    try:
                        value = row[1]
                        _require(isinstance(value, str) and len(value) <= 64,
                                 "invalid_receive_timestamp")
                        timestamp = datetime.fromisoformat(value)
                        _require(timestamp.tzinfo is not None and timestamp.utcoffset() is not None,
                                 "invalid_receive_timestamp")
                        seconds = timestamp.timestamp()
                        _require(math.isfinite(seconds) and 0 < seconds <= now,
                                 "invalid_receive_timestamp")
                    except (RegistryError, ValueError, TypeError, OverflowError, OSError):
                        ignored += 1
                        uncertain.add(row[0])
                        continue
                    if latest[row[0]] is None or seconds > latest[row[0]]:
                        latest[row[0]] = seconds
        prunable, unknown, recent, protected = [], [], [], []
        for cidr in sources:
            received = latest[cidr[:-3]]
            if cidr in current_run:
                protected.append(cidr)
            elif received is None or cidr[:-3] in uncertain:
                unknown.append(cidr)
            elif now - received > stale_days * 86400:
                prunable.append(cidr)
            else:
                recent.append(cidr)
        return {
            "prunable": prunable, "retained_unknown_age": unknown,
            "retained_recent": recent, "retained_current_run": protected,
            "stale_days": stale_days, "enabled_count": len(enabled),
            "ignored_receive_timestamps": ignored, "registry_anchors_preserved": True,
        }

    @_bounded(18)
    def summary(self):
        """Return acceptance counts, readiness and backup-prefix preservation evidence."""
        state = self._load()
        protected_preserved = self._protected_preserved(state)
        sources = []
        test_sources = []
        with self._connection() as connection:
            schema_preserved = self._schema(connection) == state["schema_sha256"]
            arrivals = connection.execute("SELECT COUNT(*) FROM raw_frames WHERE id>?",
                                          (state["raw_start"],)).fetchone()[0]
            for item in state["admitted"]:
                counts = connection.execute(
                    "SELECT COUNT(*), COALESCE(SUM(accepted=1 AND message_id=258),0), "
                    "COALESCE(SUM(accepted=1 AND message_id=512),0) FROM raw_frames "
                    "WHERE id>? AND terminal_id=? AND peer_ip=? AND listener='plain'",
                    (state["raw_start"], item["terminal_id"], item["cidr"][:-3])).fetchone()
                sources.append({
                    **item, "raw_arrivals": counts[0], "accepted_authentications": counts[1],
                    "accepted_locations": counts[2],
                    "ingest": "observed" if counts[1] and counts[2] else "unverified",
                })
            for item in state.get("test_admitted", []):
                counts = connection.execute(
                    "SELECT COUNT(*), COALESCE(SUM(accepted=1 AND message_id=256),0), "
                    "COALESCE(SUM(accepted=1 AND message_id=258),0), "
                    "COALESCE(SUM(accepted=1 AND message_id=512),0) FROM raw_frames "
                    "WHERE id>? AND terminal_id=? AND peer_ip=? AND listener='plain'",
                    (state["raw_start"], item["terminal_id"], item["cidr"][:-3])).fetchone()
                test_sources.append({**item, "raw_arrivals": counts[0], "accepted_registrations": counts[1],
                                     "accepted_authentications": counts[2], "accepted_locations": counts[3],
                                     "identity_verified": False})
        prefix_preserved = self._verify_backup_prefix(state)
        health = self._health()
        self._check_runtime()
        return {
            "sources": sources, "raw_start": state["raw_start"],
            "test_sources": test_sources, "test_access_revoked": state.get("test_access_revoked", False),
            "scanned_through": state["scanned_through"], "post_start_raw_arrivals": arrivals,
            "registry_sha256": state["registry_sha256"], "ready": health["ready"],
            "pid": self.runtime["pid"], "pid_unchanged": True,
            "protected_preserved": protected_preserved, "schema_preserved": schema_preserved,
            "old_rows_preserved": prefix_preserved, "database_access": "read_only",
            "new_source_churn": state["churn"], "rejected": state["rejected"],
            "ingest": "observed" if sources and all(item["ingest"] == "observed" for item in sources)
            else "unverified",
        }

    def _protected_preserved(self, state):
        path = self.work / "protected-before.json"
        self._private_file(path)
        expected = _json(_read_bounded(path))
        expected[str(self.registry_path)] = {
            "sha256": state["registry_sha256"], **state["registry_metadata"],
        }
        for terminal, metadata in state.get("test_secrets", {}).items():
            path = self._test_secret_path(terminal)
            if path.exists():
                expected[str(path)] = metadata
            elif terminal in state.get("test_records", {}):
                return False
        return self.helper.protected_snapshot() == expected

    def _verify_backup_prefix(self, state):
        encrypted = self.work / "application.sqlite3.enc"
        verified = self.work / "registry-prefix-verification.sqlite3"
        _require(not verified.exists(), "verification_artifact_exists")
        try:
            _require(self.helper.digest(encrypted) == state["backup_ciphertext"]["database"],
                     "backup_ciphertext_changed")
            self._decrypt_backup(encrypted, verified)
            with self._connection() as connection:
                return bool(self.helper.verify_prefix(connection, verified))
        except Exception:
            raise RegistryError("backup_prefix_verification_failed") from None
        finally:
            verified.unlink(missing_ok=True)

    def _decrypt_backup(self, encrypted, verified):
        key = self.work / "backup.key"
        self._private_file(key)
        self._private_file(encrypted)
        subprocess.run(
            ["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-iter", "200000",
             "-md", "sha256", "-pass", f"file:{key}", "-in", str(encrypted), "-out", str(verified)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=self._timeout(8), check=True,
        )
        verified.chmod(0o600)
