from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from jtt808_server.config import DeviceRegistry, ServerConfig


class ConfigTests(unittest.TestCase):
    def test_registry_resolves_secret_from_environment_and_source_cidr(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "devices.json"
            path.write_text(
                json.dumps(
                    {
                        "devices": {
                            "000000000001": {
                                "auth_code_env": "TEST_OBU_SECRET",
                                "source_cidrs": ["10.20.0.0/16"],
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            registry = DeviceRegistry.load(
                path, environment={"TEST_OBU_SECRET": "per-device-secret"}
            )
            record = registry.get("000000000001")
            self.assertEqual(record.authentication_code, b"per-device-secret")
            self.assertTrue(record.permits_source("10.20.4.5"))
            self.assertFalse(record.permits_source("10.21.4.5"))

    def test_inline_secrets_are_refused_by_default(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "devices.json"
            path.write_text(
                '{"devices":{"000000000001":{"auth_code":"unsafe"}}}',
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "inline auth_code"):
                DeviceRegistry.load(path)

    def test_tls_requires_certificate_key_and_ca_for_mtls(self):
        with self.assertRaisesRegex(ValueError, "certificate and key"):
            ServerConfig.from_environment(
                {
                    "JTT808_TLS_ENABLED": "true",
                    "JTT808_PLAIN_ENABLED": "true",
                }
            )
        with self.assertRaisesRegex(ValueError, "mTLS"):
            ServerConfig.from_environment(
                {
                    "JTT808_TLS_ENABLED": "true",
                    "JTT808_TLS_CERT_FILE": "server.crt",
                    "JTT808_TLS_KEY_FILE": "server.key",
                    "JTT808_TLS_CLIENT_AUTH": "required",
                }
            )


if __name__ == "__main__":
    unittest.main()
