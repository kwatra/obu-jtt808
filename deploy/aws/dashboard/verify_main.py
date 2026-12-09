"""Read every published changed file back through GitHub's main reference."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import quote

try:
    from . import settings
except ImportError:
    import settings


def output(*args):
    result = subprocess.run(args, capture_output=True, timeout=60, cwd=settings.REPO)
    if result.returncode:
        raise RuntimeError(f"{args[0]} readback failed with exit code {result.returncode}")
    return result.stdout


def verify(base, commit):
    settings.unoptimized()
    assert all(re.fullmatch(r"[0-9a-f]{40}", value) for value in (base, commit))
    output("git", "merge-base", "--is-ancestor", base, commit)
    endpoint = "repos/" + settings.REPOSITORY
    def head():
        return output("gh", "api", endpoint + "/git/ref/heads/main", "--jq", ".object.sha").decode().strip()
    main_start = head()
    assert main_start == commit, "Remote main does not name the expected published commit"
    files = {}
    changes = output("git", "diff", "--no-renames", "--name-status", "-z", base, commit).decode().split("\0")
    pairs = list(zip(changes[0:-1:2], changes[1:-1:2]))
    assert all(status in {"A", "M"} for status, _ in pairs), "Renames/deletions are not admitted"
    for status, path in pairs:
        assert status in {"A", "M"}, "Unexpected destructive change in approved release"
        expected = output("git", "show", commit + ":" + path)
        try:
            actual = output("gh", "api", "-H", "Accept: application/vnd.github.raw+json",
                            endpoint + "/contents/" + quote(path, safe="/") + "?ref=main")
        except RuntimeError:
            print(json.dumps({"kind": "main_raw_readback_unavailable", "path": path,
                              "required_alternative": "byte_verified_git_blob"}), flush=True)
            actual = None
        if actual != expected:
            # Windows gh can re-encode binary responses or fail while decoding them.
            metadata = json.loads(output("gh", "api", endpoint + "/contents/" + quote(path, safe="/") + "?ref=main"))
            expected_blob = hashlib.sha1(b"blob " + str(len(expected)).encode() + b"\0" + expected).hexdigest()
            assert metadata["sha"] == expected_blob, "Published main blob differs: " + path
            blob = json.loads(output("gh", "api", endpoint + "/git/blobs/" + expected_blob))
            assert blob["sha"] == expected_blob and blob["encoding"] == "base64"
            actual = base64.b64decode("".join(blob["content"].split()), validate=True)
            assert len(actual) == blob["size"] == metadata["size"]
        assert actual == expected, "Published main file byte mismatch: " + path
        files[path] = {"sha256": hashlib.sha256(actual).hexdigest(), "bytes": len(actual)}
    main_end = head()
    assert files and main_end == commit, "Main changed during file readback"
    result = {"commit": commit, "base": base, "reference_read": "main",
              "main_start": main_start, "main_end": main_end,
              "all_changed_files_byte_equal": True, "files": files}
    settings.STATE.mkdir(parents=True, exist_ok=True)
    destination = settings.STATE / ("main-readback-" + commit + ".json")
    pending = destination.with_suffix(".pending")
    pending.write_text(json.dumps(result, indent=2), encoding="utf-8")
    pending.replace(destination)
    print(json.dumps(result, indent=2))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base")
    parser.add_argument("commit")
    parser.add_argument("--allow-network", action="store_true", help="Permit read-only GitHub main readback")
    args = parser.parse_args()
    settings.permissions(args)
    verify(args.base, args.commit)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(json.dumps({"failure": type(error).__name__, "message": "Main readback failed; no credentials emitted"}))
        raise SystemExit(1)
