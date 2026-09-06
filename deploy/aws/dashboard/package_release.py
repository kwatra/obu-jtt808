"""Package a nonempty subset of the four admitted dashboard files from committed main."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tarfile

try:
    from . import settings
except ImportError:
    import settings

ROOT = settings.STATE
ASSETS = settings.ASSETS
RUNTIME_PATHS = ("jtt808_server", "jtt808_simulator", "config", "Dockerfile",
                 "compose.yaml", "pyproject.toml", ".env.example")


def git(*args):
    result = subprocess.run(["git", *args], cwd=settings.REPO, capture_output=True, timeout=60)
    if result.returncode:
        raise RuntimeError("Git package admission failed; diagnostic output suppressed")
    return result.stdout


def admitted_changes(base, commit):
    settings.require(settings.sha(base, 40) and settings.sha(commit, 40), "Full commit SHAs required")
    assert git("rev-parse", commit + "^{commit}").decode().strip() == commit
    git("merge-base", "--is-ancestor", base, commit)
    changes = git("diff", "--no-renames", "--name-status", "-z", base, commit,
                  "--", *RUNTIME_PATHS).decode().split("\0")
    pairs = list(zip(changes[0:-1:2], changes[1:-1:2]))
    assert all(status == "M" and path in ASSETS for status, path in pairs), (
        "Only modifications to the four dashboard files are admitted; no other runtime change")
    return sorted(path for _, path in pairs)


def readback(commit):
    value = json.loads((ROOT / ("main-readback-" + commit + ".json")).read_text(encoding="utf-8"))
    assert value["commit"] == value["main_start"] == value["main_end"] == commit
    assert value["reference_read"] == "main" and value["all_changed_files_byte_equal"]
    return value


def package(commit, base, config):
    settings.unoptimized()
    assert base == config["expectedPrevious"]["sourceCommit"], "Base differs from reviewed deployed source"
    changed = admitted_changes(base, commit)
    assert git("rev-parse", "origin/main").decode().strip() == commit, "Fetch/review committed main first"
    if not changed:
        print(json.dumps({"commit": commit, "runtime_changed_files": [],
                          "deployment_required": False, "reason": "No dashboard runtime change; do not roll out"}))
        return None
    proof = readback(commit)
    assert proof["base"] == base, "Read back all changes since the reviewed previous source"
    ROOT.mkdir(parents=True, exist_ok=True)
    archive = ROOT / ("assets-" + commit + ".tar.gz")
    path = ROOT / ("spec-" + commit + ".json")
    assert not archive.exists() and not path.exists(), "Package artifacts are immutable; inspect existing evidence"
    git("-c", "core.autocrlf=false", "-c", "core.eol=lf", "archive", "--format=tar.gz",
        "-o", str(archive), commit, "--", *changed)
    files = {}
    with tarfile.open(archive, "r:gz") as source:
        members = source.getmembers()
        assert all(member.isfile() or member.isdir() for member in members)
        regular = [member.name for member in members if member.isfile()]
        assert sorted(regular) == changed and len(regular) == len(set(regular))
        for name in changed:
            archived = source.extractfile(name).read()
            blob = git("show", commit + ":" + name)
            assert blob == git("show", "origin/main:" + name)
            assert b"\r" not in archived and archived == blob, "Archive must contain exact committed LF bytes"
            digest = hashlib.sha256(blob).hexdigest()
            assert proof["files"][name]["sha256"] == digest
            files[name] = {"sha256": digest, "bytes": len(blob),
                           "git_blob": git("rev-parse", commit + ":" + name).decode().strip()}
    spec = {"commit": commit, "archive_sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
            "archive_bytes": archive.stat().st_size, "files": files, "baseline_commit": base,
            "runtime_changed_files": changed, **settings.admission(config)}
    spec["baseline_backend_sha256_lf"] = {}
    for name in git("ls-tree", "-r", "--name-only", base, "--", "jtt808_server").decode().splitlines():
        if name.endswith(".py"):
            blob = git("show", base + ":" + name)
            if name not in changed:
                assert blob == git("show", commit + ":" + name)
            spec["baseline_backend_sha256_lf"][name] = hashlib.sha256(blob.replace(b"\r\n", b"\n")).hexdigest()
    spec["served_files"] = {}
    for name in settings.SERVED:
        blob = git("show", commit + ":" + name)
        spec["served_files"][name] = {"sha256": hashlib.sha256(blob).hexdigest(), "bytes": len(blob)}
    with path.open("x", encoding="utf-8") as handle:
        json.dump(spec, handle, indent=2)
    print(json.dumps({"archive": str(archive), "spec_path": str(path), "runtime_changed_files": changed}))
    return spec


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("commit")
    parser.add_argument("--base", required=True, help="Reviewed previous deployed source, not yesterday's main")
    settings.arguments(parser)
    args = parser.parse_args()
    package(args.commit, args.base, settings.load(args.settings))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(json.dumps({"failure": type(error).__name__, "message": "Local package admission failed; no network used"}))
        raise SystemExit(1)
