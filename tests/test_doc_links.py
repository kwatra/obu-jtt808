"""Local-only checks for the promoted documentation link utility."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "check_doc_links.js"
NODE = shutil.which("node")


@unittest.skipUnless(NODE and shutil.which("git"), "Node.js and Git required")
class DocumentationLinkTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dashboard-doc-links-")
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.repo = self.base / "repository with spaces"
        self.repo.mkdir()
        initialized = subprocess.run(
            ["git", "init", "--quiet", str(self.repo)],
            capture_output=True, text=True, encoding="utf-8", timeout=20,
        )
        self.assertEqual(initialized.returncode, 0, initialized.stderr)

    def write(self, name, content):
        target = self.repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    def run_check(self):
        result = subprocess.run(
            [NODE, str(SCRIPT), "--root", str(self.repo)], cwd=self.base,
            capture_output=True, text=True, encoding="utf-8", timeout=20,
        )
        self.assertNotEqual(result.returncode, 2, result.stderr)
        return result.returncode, json.loads(result.stdout)

    def test_includes_new_docs_and_resolves_from_an_unrelated_working_directory(self):
        self.write("README.md", "# Home\n[Guide](<docs/new guide.md#hello-world>)\n[Root](.)\n")
        subprocess.run(["git", "-C", str(self.repo), "add", "README.md"], check=True, capture_output=True)
        self.write("docs/new guide.md", "# Hello `world`\n[Home](../README.md#home)\n")
        self.write(".gitignore", "ignored.md\n")
        self.write("ignored.md", "[Not scanned](missing.md)\n")
        code, result = self.run_check()
        self.assertEqual(code, 0, result)
        self.assertEqual(result["markdown_files"], 2)
        self.assertEqual(result["local_links_checked"], 3)

    def test_duplicate_heading_collisions_explicit_ids_and_fences(self):
        self.write("README.md", """# Same
# Same
# Same-1
<h2 id="explicit">Heading</h2>
[One](#same) [Two](#same-1) [Three](#same-1-1) [HTML](#explicit)
````markdown
```
[Not prose](missing.md)
```
````
~~~text
[Also not prose](missing.md)
~~~
`[Inline code](missing.md)`
""")
        code, result = self.run_check()
        self.assertEqual(code, 0, result)
        self.assertEqual(result["local_links_checked"], 4)

    def test_reports_missing_targets_anchors_and_repository_escape(self):
        self.write("README.md", "# Home\n[Missing](no.md) [Anchor](#no) [Escape](../outside.md)\n")
        (self.base / "outside.md").write_text("# Outside", encoding="utf-8")
        code, result = self.run_check()
        self.assertEqual(code, 1)
        self.assertEqual([item["reason"] for item in result["errors"]], [
            "missing local target", "missing heading/anchor", "target outside repository",
        ])

    def test_external_links_are_not_fetched_and_bad_encoding_is_reported(self):
        self.write("README.md", """# Home
[Web](https://invalid.example/#missing) [Relative web](//invalid.example/no)
[Email](mailto:operator@example.invalid) [Bad](broken%GG.md)
""")
        code, result = self.run_check()
        self.assertEqual(code, 1)
        self.assertEqual(result["local_links_checked"], 1)
        self.assertEqual(result["errors"][0]["reason"], "invalid percent-encoded link")

    def test_help_needs_neither_repository_nor_git_on_path(self):
        result = subprocess.run(
            [NODE, str(SCRIPT), "--help"], cwd=self.base,
            env={**os.environ, "PATH": ""}, capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("independently of the working directory", result.stdout)

    def test_invalid_options_fail_explicitly(self):
        result = subprocess.run(
            [NODE, str(SCRIPT), "--unknown"], cwd=self.base,
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("Expected --root", result.stderr)
