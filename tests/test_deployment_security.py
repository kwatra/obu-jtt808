from __future__ import annotations

import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class DeploymentSecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.provisioner = (ROOT / "deploy/aws/provision.ps1").read_text(
            encoding="utf-8"
        )
        cls.installer = (ROOT / "deploy/aws/remote-install.sh").read_text(
            encoding="utf-8"
        )

    def test_dashboard_firewall_exposes_only_https_edge(self) -> None:
        self.assertIn("fromPort = 443", self.provisioner)
        self.assertIn('cidrs = @("0.0.0.0/0")', self.provisioner)
        self.assertIsNone(
            re.search(r"fromPort\s*=\s*(?:80|9110|9108)(?:\s|$)", self.provisioner)
        )

    def test_dashboard_stays_loopback_behind_authenticated_caddy(self) -> None:
        self.assertIn("JTT808_DASHBOARD_HOST=127.0.0.1", self.installer)
        self.assertIn("basic_auth {", self.installer)
        self.assertIn("reverse_proxy 127.0.0.1:9110", self.installer)
        self.assertIn("header_up -Authorization", self.installer)
        self.assertIn("auto_https disable_redirects", self.installer)
        self.assertIn("default_sni $dashboard_domain", self.installer)
        self.assertIn("profile shortlived", self.installer)
        self.assertIn("https://acme-v02.api.letsencrypt.org/directory", self.installer)

    def test_static_ip_is_the_dashboard_default_without_dns(self) -> None:
        self.assertIn("$DashboardDomain = $StaticIpAddress", self.provisioner)
        self.assertIn('\"$dashboard_domain\" == \"$static_ip\"', self.installer)

    def test_deployment_accepts_hash_file_not_plaintext_password(self) -> None:
        self.assertIn("DashboardPasswordHashPath", self.provisioner)
        self.assertNotIn("DashboardPassword =", self.provisioner)
        self.assertIn("Keep the dashboard password hash outside", self.provisioner)

    def test_existing_live_device_registry_is_preserved(self) -> None:
        self.assertIn(
            "if [[ ! -f /etc/obu-jtt808/devices.json ]]; then", self.installer
        )

    def test_approved_pilot_dashboard_always_configures_attributed_tiles(self) -> None:
        self.assertIn(
            "JTT808_DASHBOARD_TILE_URL=https://tile.openstreetmap.org/{z}/{x}/{y}.png",
            self.installer,
        )
        self.assertIn(
            "JTT808_DASHBOARD_TILE_ATTRIBUTION='© OpenStreetMap contributors'",
            self.installer,
        )
        self.assertIn(
            "JTT808_DASHBOARD_TILE_ATTRIBUTION_URL=https://www.openstreetmap.org/copyright",
            self.installer,
        )


if __name__ == "__main__":
    unittest.main()
