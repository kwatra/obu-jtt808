"""Strict private operator settings and repository-relative artifact locations."""
import argparse
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil

CODE = Path(__file__).resolve().parent
REPO = CODE.parents[2]
STATE = REPO / "deploy" / "aws" / ".state" / "dashboard"
REPOSITORY = "kwatra/obu-jtt808"
DEFAULT_SETTINGS = CODE / "local-settings.json"
ASSETS = ("jtt808_server/dashboard.py",) + tuple(
    "jtt808_server/dashboard_assets/" + name
    for name in ("dashboard.js", "dashboard.css", "index.html")
)
SERVED = tuple("jtt808_server/dashboard_assets/" + name for name in (
    "dashboard.js", "dashboard.css", "index.html", "leaflet.js", "leaflet.css"))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unoptimized():
    require(__debug__, "Safety assertions require ordinary Python; -O/PYTHONOPTIMIZE is forbidden")


def sha(value, length=64):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{" + str(length) + "}", value)


def canonical(ports):
    require(isinstance(ports, list), "Firewall must be an array")
    result = []
    for port in ports:
        require(isinstance(port, dict), "Invalid firewall rule")
        require(port.get("state", "open") == "open", "Firewall rule is not open")
        require(set(port) <= {"fromPort", "toPort", "protocol", "cidrs",
                             "ipv6Cidrs", "cidrListAliases", "state"}, "Unknown firewall rule fields")
        require(type(port.get("fromPort")) is int and type(port.get("toPort")) is int,
                "Invalid firewall ports")
        sources = {}
        for field in ("cidrs", "ipv6Cidrs", "cidrListAliases"):
            items = port.get(field, [])
            require(isinstance(items, list) and all(isinstance(x, str) for x in items),
                    "Invalid firewall sources")
            require(len(set(items)) == len(items), "Duplicate firewall source")
            sources[field] = sorted(items)
        result.append({"fromPort": port["fromPort"], "toPort": port["toPort"],
                       "protocol": port["protocol"], **sources})
    return sorted(result, key=lambda p: (p["protocol"], p["fromPort"], p["toPort"]))


def firewall(value, *, preserve_public_ingest=False):
    rules = canonical(value)
    require(len(rules) == 3 and {p["fromPort"] for p in rules} == {22, 443, 6807},
            "Pilot firewall must contain exactly TCP 22, 443 and 6807")
    for rule in rules:
        port = rule["fromPort"]
        require(rule["protocol"] == "tcp" and port == rule["toPort"] and not rule["ipv6Cidrs"],
                "Port ranges, non-TCP and IPv6 are not admitted")
        if port == 443:
            require(rule["cidrs"] == ["0.0.0.0/0"] and not rule["cidrListAliases"],
                    "Expected existing HTTPS firewall")
        elif port == 6807 and preserve_public_ingest and rule["cidrs"] == ["0.0.0.0/0"]:
            require(not rule["cidrListAliases"], "Unexpected firewall alias")
        else:
            require(bool(rule["cidrs"]), "SSH and ingest need explicit approved sources")
            for cidr in rule["cidrs"]:
                network = ipaddress.ip_network(cidr, strict=True)
                require(network.version == 4 and network.prefixlen == 32,
                        "Only approved IPv4 /32 sources are admitted")
            require(rule["cidrListAliases"] == (["lightsail-connect"] if port == 22 else []),
                    "Unexpected firewall alias")
    return rules


def validate(value, base):
    fields = {"schemaVersion", "reviewed", "profile", "region", "account", "instance",
              "staticIpResource", "instanceArn", "ip", "sshUser", "keyPath",
              "knownHostsPath", "knownHostsSha256", "browserPath",
              "expectedPrevious", "reviewedFirewall"}
    require(isinstance(value, dict) and fields <= set(value)
            and set(value) <= fields | {"preservePublicIngest"},
            "Settings keys do not match schema version 1")
    require(type(value.get("preservePublicIngest", False)) is bool,
            "Public ingest preservation must be an explicit boolean")
    require(type(value["schemaVersion"]) is int and value["schemaVersion"] == 1 and value["reviewed"] is True,
            "Private target settings must be explicitly reviewed; example is not authorization")
    for field in ("profile", "region", "instance", "staticIpResource", "sshUser"):
        require(isinstance(value[field], str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}", value[field]),
                "Invalid setting: " + field)
    require(isinstance(value["account"], str) and re.fullmatch(r"\d{12}", value["account"]) is not None,
            "Invalid account")
    prefix = f"arn:aws:lightsail:{value['region']}:{value['account']}:Instance/"
    require(isinstance(value["instanceArn"], str) and value["instanceArn"].startswith(prefix)
            and re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", value["instanceArn"][len(prefix):]),
            "Instance ARN must pin this account and Region")
    require(ipaddress.ip_address(value["ip"]).version == 4, "Target must be IPv4")
    require(sha(value["knownHostsSha256"]), "Known-hosts SHA-256 pin is required")
    previous = value["expectedPrevious"]
    require(isinstance(previous, dict) and set(previous) == {"release", "sourceCommit", "manifestSha256"},
            "Expected previous release/source/manifest pins are required")
    require(sha(previous["sourceCommit"], 40) and sha(previous["manifestSha256"]), "Invalid previous pins")
    require(re.fullmatch(r"/opt/obu-jtt808/releases/live-" + previous["sourceCommit"]
                         + r"-\d{8}T\d{6}Z", previous["release"]) is not None,
            "Previous release must match its source pin")
    result = dict(value)
    result["reviewedFirewall"] = firewall(
        value["reviewedFirewall"], preserve_public_ingest=value.get("preservePublicIngest", False))
    for field in ("keyPath", "knownHostsPath", "browserPath"):
        raw = value[field]
        require(isinstance(raw, str) and (bool(raw) or field == "browserPath"), "Invalid path: " + field)
        if raw:
            path = Path(os.path.expandvars(raw)).expanduser()
            result[field] = str((base / path).resolve() if not path.is_absolute() else path.resolve())
    for field in ("keyPath", "knownHostsPath"):
        require(not Path(result[field]).is_relative_to(REPO),
                "SSH private key and trust file must be supplied outside the repository")
    return result


def load(path=DEFAULT_SETTINGS):
    unoptimized()
    path = Path(path).resolve()
    try:
        return validate(json.loads(path.read_text(encoding="utf-8")), path.parent)
    except (OSError, json.JSONDecodeError, TypeError, KeyError) as error:
        raise ValueError("Cannot read valid private settings; contents are not emitted") from None


def settings_digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def admission(value):
    """Only these non-secret release pins cross the SSH boundary."""
    return {"expected_previous_release": value["expectedPrevious"]["release"],
            "expected_previous_source": value["expectedPrevious"]["sourceCommit"],
            "expected_previous_manifest": value["expectedPrevious"]["manifestSha256"]}


def window_path(window):
    require(isinstance(window, str) and re.fullmatch(r"[0-9a-f]{32}", window),
            "--window must be a fresh UUID hex (32 lowercase hex digits)")
    return STATE / "windows" / window


def arguments(parser, *, network=False, mutation=False, window=False):
    parser.add_argument("--settings", type=Path, default=DEFAULT_SETTINGS,
                        help="Private reviewed settings (relative paths resolve beside that file)")
    if network:
        parser.add_argument("--allow-network", action="store_true", help="Explicitly permit read-only network calls")
    if mutation:
        parser.add_argument("--authorize-change", action="store_true",
                            help="Operator has approved this exact target and bounded change/window")
    if window:
        parser.add_argument("--window", help="Unique 32-hex window; baseline is never overwritten")


def permissions(args, *, mutation=False):
    unoptimized()
    require(args.allow_network, "Explicit --allow-network required")
    if mutation:
        require(args.authorize_change, "Explicit --authorize-change required")


def browser(value=None):
    explicit = (value or {}).get("browserPath") or os.environ.get("JTT808_TEST_BROWSER")
    if explicit:
        require(Path(explicit).is_file(), "Configured Chromium executable is absent")
        return explicit
    candidates = [
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe",
        shutil.which("chromium"), shutil.which("google-chrome"),
    ]
    found = next((str(path) for path in candidates if path and Path(path).is_file()), None)
    require(found is not None, "Installed Chromium or JTT808_TEST_BROWSER/browserPath required; no installs performed")
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    arguments(parser)
    value = load(parser.parse_args().settings)
    print(json.dumps({"valid": True, "settings_sha256": settings_digest(value),
                      "network_performed": False}))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(json.dumps({"failure": type(error).__name__, "message": "Settings invalid; no contents emitted"}))
        raise SystemExit(1)
