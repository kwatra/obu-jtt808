"""Offline firewall, expiry and signing checks; no AWS credentials or network."""
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from deploy.aws.source_rotation import contract, controller, signing
from deploy.aws.dashboard import settings


def firewall():
    return contract.restricted([
        {"fromPort": 22, "toPort": 22, "protocol": "tcp", "cidrs": ["192.0.2.1/32"],
         "cidrListAliases": ["lightsail-connect"]},
        {"fromPort": 443, "toPort": 443, "protocol": "tcp", "cidrs": ["0.0.0.0/0"]},
        {"fromPort": 6807, "toPort": 6807, "protocol": "tcp",
         "cidrs": ["8.8.8.8/32", "1.1.1.1/32"]},
    ])


def target():
    return {"account": "123456789012", "region": "ap-south-1", "instance": "synthetic-pilot",
            "instanceArn": "arn:aws:lightsail:ap-south-1:123456789012:Instance/12345678-1234-1234-1234-123456789012",
            "staticIpResource": "synthetic-pilot-ip", "ip": "192.0.2.55"}


class ContractTests(unittest.TestCase):
    def test_default_window_and_stale_age_are_five(self):
        with patch.object(controller, "load_config", return_value={}), patch.object(controller, "run") as run:
            controller.main([])
        self.assertEqual(run.call_args.args[1].window_minutes, 5)
        self.assertEqual(run.call_args.args[1].stale_days, 5)
        self.assertFalse(run.call_args.args[1].execute)
        self.assertEqual(contract.window_seconds(5), 300)

    def test_window_and_age_reject_invalid_values(self):
        for value in (0, -1, 16, True, 1.5, "5"):
            with self.subTest(window=value), self.assertRaises(ValueError):
                contract.window_seconds(value)
        for value in (0, -1, 3651, True, 1.5, "5"):
            with self.subTest(age=value), self.assertRaises(ValueError):
                contract.stale_days(value)
        self.assertEqual(contract.window_seconds(15), 900)
        self.assertEqual(contract.stale_days(7), 7)

    def test_discovery_changes_only_ingest_and_controller_ssh(self):
        original = firewall()
        snapshot = deepcopy(original)
        result = contract.discovery(original, "192.0.2.2")
        self.assertEqual(original, snapshot)
        self.assertEqual(result[0]["cidrs"], ["192.0.2.1/32", "192.0.2.2/32"])
        self.assertEqual(result[0]["cidrListAliases"], ["lightsail-connect"])
        self.assertEqual(result[1], original[1])
        self.assertEqual(result[2]["cidrs"], ["0.0.0.0/0"])

    def test_addition_preserves_existing_and_shared_addresses(self):
        candidates = [{"terminal_id": "000000000001", "cidr": "9.9.9.9/32"},
                      {"terminal_id": "000000000002", "cidr": "9.9.9.9/32"}]
        result = contract.admit_sources(firewall(), candidates)
        self.assertEqual(result[:2], firewall()[:2])
        self.assertEqual(result[2]["cidrs"], ["1.1.1.1/32", "8.8.8.8/32", "9.9.9.9/32"])
        self.assertEqual(contract.preserve_baseline(firewall(), result), result)

    def test_invalid_candidates_fail_closed(self):
        for cidr in ("0.0.0.0/0", "8.8.8.0/24", "127.0.0.1/32", "192.168.1.1/32",
                     "224.0.0.1/32", "2001:4860:4860::8888/128", "bad"):
            with self.subTest(cidr=cidr), self.assertRaises(ValueError):
                contract.admit_sources(firewall(), [{"terminal_id": "000000000001", "cidr": cidr}])

    def test_pruning_last_source_removes_rule_not_source_restriction(self):
        empty = contract.prune_sources(firewall(), ["1.1.1.1/32", "8.8.8.8/32"])
        self.assertEqual(empty, firewall()[:2])
        self.assertEqual(contract.ingest_sources(empty), [])
        self.assertEqual(contract.discovery(empty, "192.0.2.2")[2]["cidrs"], ["0.0.0.0/0"])
        readded = contract.admit_sources(empty, [{"terminal_id": "000000000001", "cidr": "9.9.9.9/32"}])
        self.assertEqual(readded[2]["cidrs"], ["9.9.9.9/32"])

    def test_unapproved_removal_and_unrelated_rule_changes_are_rejected(self):
        fewer = contract.prune_sources(firewall(), ["1.1.1.1/32"])
        with self.assertRaises(ValueError):
            contract.preserve_baseline(firewall(), fewer)
        self.assertEqual(contract.preserve_baseline(firewall(), fewer, ["1.1.1.1/32"]), fewer)
        for index in (0, 1):
            drift = firewall()
            drift[index]["cidrs"] = ["192.0.2.99/32"]
            with self.subTest(port=index), self.assertRaises(ValueError):
                contract.preserve_baseline(firewall(), drift)

    def test_private_empty_ingest_settings_reuse_strict_target_schema(self):
        example = json.loads((settings.CODE / "local-settings.example.json").read_text())
        example.update(target())
        example["profile"] = "synthetic-profile"
        example["reviewed"] = True
        example["knownHostsSha256"] = "b" * 64
        example["expectedPrevious"] = {
            "release": "/opt/obu-jtt808/releases/live-" + "a" * 40 + "-20260914T120000Z",
            "sourceCommit": "a" * 40, "manifestSha256": "c" * 64,
        }
        example["reviewedFirewall"] = firewall()[:2]
        with TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            path.write_text(json.dumps(example))
            result = controller.load_config(path)
        self.assertEqual(result["reviewedFirewall"], firewall()[:2])

    def test_mutation_flags_require_explicit_execution(self):
        with patch.object(controller, "load_config", return_value={}), patch.object(controller, "run") as run:
            with self.assertRaises(ValueError):
                controller.main(["--yes"])
            with self.assertRaises(ValueError):
                controller.main(["--recover", "a" * 32])
        run.assert_not_called()


class SigningTests(unittest.TestCase):
    def test_signature_matches_independent_botocore_fixture(self):
        # Compared with botocore 1.43.93 SigV4Auth using only these synthetic inputs.
        credentials = {"AccessKeyId": "SYNTHETIC_ACCESS", "SecretAccessKey": "synthetic-secret-only"}
        result = signing.sign(credentials, "ap-south-1", "GetInstancePortStates",
                              {"instanceName": "synthetic-pilot"},
                              now=datetime(2026, 9, 14, 12, 0, 0, tzinfo=timezone.utc))
        self.assertEqual(result["headers"]["authorization"],
                         "AWS4-HMAC-SHA256 Credential=SYNTHETIC_ACCESS/20260914/ap-south-1/lightsail/aws4_request, "
                         "SignedHeaders=content-type;host;x-amz-date;x-amz-target, "
                         "Signature=288cc40ba8aa9ab0eabf0937efe46c30444bfcc96acbc36218141aa9bbe103de")
        self.assertNotIn(credentials["SecretAccessKey"], json.dumps(result))

    def test_session_token_is_signed_and_no_arbitrary_aws_operation(self):
        values = {"AccessKeyId": "SYNTHETIC", "SecretAccessKey": "synthetic",
                  "SessionToken": "synthetic-session-token"}
        result = signing.sign(values, "ap-south-1", "GetInstancePortStates", {"instanceName": "test"})
        self.assertIn("x-amz-security-token", result["headers"]["authorization"])
        self.assertEqual(result["headers"]["x-amz-security-token"], values["SessionToken"])
        with self.assertRaises(ValueError):
            signing.sign(values, "ap-south-1", "DeleteInstance", {"instanceName": "test"})


if __name__ == "__main__":
    unittest.main()
