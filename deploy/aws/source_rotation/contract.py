"""Shared firewall and lease validation, independent of AWS or host operations."""
from copy import deepcopy
import ipaddress
import re

LEASE_SECONDS = 120
RENEW_SECONDS = 20
MAX_SOURCES = 50


def require(condition, message):
    if not condition:
        raise ValueError(message)


def window_seconds(minutes):
    require(type(minutes) is int and 1 <= minutes <= 15, "Window must be 1 through 15 whole minutes")
    return minutes * 60


def canonical(ports):
    require(isinstance(ports, list), "Firewall must be a list")
    result = []
    for rule in ports:
        require(isinstance(rule, dict), "Invalid rule")
        require(set(rule) <= {"fromPort", "toPort", "protocol", "state",
                             "cidrs", "ipv6Cidrs", "cidrListAliases"}, "Unknown firewall fields")
        require(rule.get("state", "open") == "open", "Unexpected firewall state")
        require(type(rule.get("fromPort")) is int and type(rule.get("toPort")) is int,
                "Invalid port")
        item = {key: rule[key] for key in ("fromPort", "toPort", "protocol")}
        for key in ("cidrs", "ipv6Cidrs", "cidrListAliases"):
            values = rule.get(key, [])
            require(isinstance(values, list) and all(isinstance(value, str) for value in values),
                    "Invalid firewall sources")
            require(len(values) == len(set(values)), "Duplicate firewall sources")
            item[key] = sorted(values)
        result.append(item)
    return sorted(result, key=lambda rule: (rule["protocol"], rule["fromPort"], rule["toPort"]))


def restricted(ports):
    rules = canonical(ports)
    require(len(rules) in (2, 3) and {rule["fromPort"] for rule in rules} in ({22, 443}, {22, 443, 6807}),
            "Expected TCP22, TCP443 and optional restricted TCP6807")
    for rule in rules:
        port = rule["fromPort"]
        require(rule["protocol"] == "tcp" and rule["toPort"] == port and not rule["ipv6Cidrs"],
                "Port ranges, other protocols and IPv6 are not supported")
        require(rule["cidrListAliases"] == (["lightsail-connect"] if port == 22 else []),
                "Unexpected alias")
        require(bool(rule["cidrs"]), "Explicit source rules are required")
        if port == 443:
            require(rule["cidrs"] == ["0.0.0.0/0"], "Existing public HTTPS must be preserved")
        else:
            for value in rule["cidrs"]:
                network = ipaddress.ip_network(value, strict=True)
                require(network.version == 4 and network.prefixlen == 32, "Only IPv4 /32 rules are supported")
        require(len(rule["cidrs"]) <= MAX_SOURCES, "Source limit exceeded")
    return rules


def controller_ssh(baseline, controller):
    require(ipaddress.ip_address(controller).version == 4, "Controller must have IPv4")
    rules = restricted(baseline)
    ssh = next(rule for rule in rules if rule["fromPort"] == 22)
    ssh["cidrs"] = sorted(set(ssh["cidrs"]) | {controller + "/32"})
    return restricted(rules)


def discovery(final, controller):
    rules = controller_ssh(final, controller)
    if len(rules) == 2:
        rules.append(ingest_rule([]))
    rules[2]["cidrs"] = ["0.0.0.0/0"]
    return rules


def ingest_rule(cidrs):
    return {"fromPort": 6807, "toPort": 6807, "protocol": "tcp",
            "cidrs": cidrs, "ipv6Cidrs": [], "cidrListAliases": []}


def ingest_sources(ports):
    return next((rule["cidrs"] for rule in ports if rule["fromPort"] == 6807), [])


def admit_sources(final, candidates):
    rules = restricted(final)
    require(isinstance(candidates, list) and len(candidates) <= MAX_SOURCES, "Too many candidates")
    sources = set(ingest_sources(rules))
    for candidate in candidates:
        require(isinstance(candidate, dict) and set(candidate) == {"terminal_id", "cidr"},
                "Candidate must contain only terminal_id and cidr")
        require(isinstance(candidate["terminal_id"], str)
                and re.fullmatch(r"(?:[0-9]{12}|[0-9]{20})", candidate["terminal_id"]),
                "Invalid terminal identity")
        network = ipaddress.ip_network(candidate["cidr"], strict=True)
        require(network.version == 4 and network.prefixlen == 32
                and network.network_address.is_global and not network.network_address.is_multicast,
                "New source must be a public unicast IPv4 /32")
        sources.add(str(network))
    rules = rules[:2] + ([ingest_rule(sorted(sources))] if sources else [])
    return restricted(rules)


def preserve_baseline(baseline, final, pruned=()):
    baseline, final = restricted(baseline), restricted(final)
    require(baseline[:2] == final[:2], "SSH and HTTPS baseline changes are forbidden")
    require(set(ingest_sources(baseline)) - set(pruned) <= set(ingest_sources(final)),
            "Sources without verified stale evidence must not be removed")
    return final


def prune_sources(final, cidrs):
    rules = restricted(final)
    require(isinstance(cidrs, list) and all(isinstance(value, str) for value in cidrs), "Invalid prune list")
    existing = set(ingest_sources(rules))
    require(set(cidrs) <= existing, "Cannot prune a source outside the current whitelist")
    remaining = existing - set(cidrs)
    return restricted(rules[:2] + ([ingest_rule(sorted(remaining))] if remaining else []))


def stale_days(value):
    require(type(value) is int and 1 <= value <= 3650, "Stale age must be 1 through 3650 whole days")
    return value


def validate_target(target):
    fields = {"account", "region", "instance", "instanceArn", "ip", "staticIpResource"}
    require(isinstance(target, dict) and set(target) == fields, "Invalid target keys")
    require(re.fullmatch(r"[0-9]{12}", target["account"]), "Invalid account")
    for key in ("region", "instance", "staticIpResource"):
        require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}", target[key]), "Invalid target name")
    require(target["region"] == "ap-south-1", "This pilot tool supports only ap-south-1")
    prefix = f"arn:aws:lightsail:{target['region']}:{target['account']}:Instance/"
    require(target["instanceArn"].startswith(prefix)
            and re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
                             target["instanceArn"][len(prefix):]),
            "Instance ARN does not match target")
    require(ipaddress.ip_address(target["ip"]).version == 4, "Target must have IPv4")
    return deepcopy(target)
