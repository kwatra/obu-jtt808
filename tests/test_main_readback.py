import base64
from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from deploy.aws.dashboard import verify_main


class MainReadbackTests(unittest.TestCase):
    def read_binary(self, directory, returned):
        expected = b"%PDF-synthetic-\xff"
        blob = hashlib.sha1(b"blob " + str(len(expected)).encode() + b"\0" + expected).hexdigest()
        commit = "2" * 40
        responses = [
            b"", commit.encode(), b"A\0docs/synthetic.pdf\0", expected,
            RuntimeError("gh binary transform failed"),
            json.dumps({"sha": blob, "size": len(expected)}).encode(),
            json.dumps({"sha": blob, "encoding": "base64", "size": len(returned),
                        "content": base64.b64encode(returned).decode()}).encode(),
            commit.encode(),
        ]
        with patch.object(verify_main, "output", side_effect=responses), \
                patch.object(verify_main.settings, "STATE", Path(directory)), \
                redirect_stdout(io.StringIO()) as evidence:
            result = verify_main.verify("1" * 40, commit)
        self.assertIn("main_raw_readback_unavailable", evidence.getvalue())
        return result

    def test_binary_cli_failure_requires_exact_blob_readback(self):
        with tempfile.TemporaryDirectory() as directory:
            result = self.read_binary(directory, b"%PDF-synthetic-\xff")
            self.assertTrue(result["all_changed_files_byte_equal"])
            self.assertEqual(result["files"]["docs/synthetic.pdf"]["bytes"], 16)
            self.assertTrue((Path(directory) / ("main-readback-" + "2" * 40 + ".json")).is_file())

    def test_binary_cli_failure_cannot_hide_a_different_blob(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(AssertionError, "byte mismatch"):
                self.read_binary(directory, b"%PDF-synthetic-X")
            self.assertEqual(list(Path(directory).iterdir()), [])
