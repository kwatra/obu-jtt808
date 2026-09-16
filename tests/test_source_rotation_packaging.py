"""Exercise the isolated VM payload rather than importing through the checkout."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]


class PackagingTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.payload = self.root / "payload"
        for name in ("__init__.py", "contract.py", "registry.py", "remote.py"):
            relative = Path("deploy") / "aws" / "source_rotation" / name
            destination = self.payload / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, destination)
        relative = Path("deploy") / "aws" / "dashboard" / "remote_release.py"
        (self.payload / relative).parent.mkdir(parents=True)
        shutil.copyfile(ROOT / relative, self.payload / relative)

    def test_isolated_payload_cli_does_not_require_application_at_import_time(self):
        result = subprocess.run(
            [sys.executable, "-I", str(self.payload / "deploy" / "aws" / "source_rotation" / "remote.py"), "--help"],
            capture_output=True, text=True, timeout=10, cwd=self.root,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("prepare", result.stdout)

    def runtime_probe(self, altered_manifest=False):
        release = self.root / "release"
        shutil.copytree(ROOT / "jtt808_server", release / "jtt808_server",
                        ignore=shutil.ignore_patterns("__pycache__"))
        manifest = release / ".live-dashboard-manifest.json"
        manifest.write_text(json.dumps({"source_commit": "a" * 40}), encoding="utf-8")
        previous = {"release": str(release.resolve()), "sourceCommit": "a" * 40,
                    "manifestSha256": hashlib.sha256(manifest.read_bytes()).hexdigest()}
        if altered_manifest:
            manifest.write_text(json.dumps({"source_commit": "b" * 40}), encoding="utf-8")
        script = (
            "import sys\nfrom pathlib import Path\n"
            f"sys.path.insert(0, {str(self.payload)!r})\n"
            "from deploy.aws.source_rotation import remote\n"
            f"remote.CURRENT = Path({str(release)!r})\n"
            f"worker_type = remote.registry_type({previous!r})\n"
            "print(worker_type.__name__)\n"
        )
        return subprocess.run([sys.executable, "-I", "-c", script], capture_output=True,
                              text=True, timeout=10, cwd=self.root)

    def test_worker_imports_application_from_verified_active_release(self):
        result = self.runtime_probe()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "RegistryMonitor")

    def test_changed_runtime_manifest_is_rejected_before_worker_import(self):
        result = self.runtime_probe(altered_manifest=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Live source/manifest drift", result.stderr)


if __name__ == "__main__":
    unittest.main()
