"""Exact source-scoped zero-ID overlay using the existing guarded CAN lifecycle."""
import argparse
import ast
import io
import json
from pathlib import Path
import tarfile

try:
    from . import can_deploy, can_release, package_release, settings
except ImportError:
    import can_deploy
    import can_release
    import package_release
    import settings


def pin_sources(commit):
    """Refuse dirty executable dependencies; unrelated rotation work is not executed."""
    settings.unoptimized()
    assert settings.sha(commit, 40)
    data = package_release.git("-c", "core.autocrlf=false", "-c", "core.eol=lf",
                               "archive", "--format=tar", commit, "--",
                               "deploy/aws/dashboard", "jtt808_server", "jtt808_simulator", "tests")
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        for member in archive.getmembers():
            if not member.isfile():
                continue
            path = member.name
            required = path.endswith(".py") or (path.startswith("tests/") and path.endswith(".js"))
            required = required or path == can_release.PREFIX + "can.js"
            if required:
                assert (settings.REPO / path).read_bytes().replace(b"\r\n", b"\n") == archive.extractfile(member).read(), (
                    "Executable source differs from frozen commit: " + path)


def validate_frozen(root, spec, previous_spec, ancestor_spec, ancestry_specs):
    pin_sources(spec["commit"])
    chain = can_release.spec_chain(previous_spec, ancestor_spec, ancestry_specs)
    map_base = chain[-1]["baseline_commit"]
    paths = package_release.git("ls-tree", "-r", "--name-only", map_base, "--", "tests").decode().splitlines()
    expected = {path.removeprefix("tests/") for path in paths if path.endswith(".js")}
    actual = {path.relative_to(root / "base-tests").as_posix()
              for path in (root / "base-tests").rglob("*") if path.is_file()}
    assert actual == expected, "Inherited-map test membership differs"
    for path in expected:
        assert (root / "base-tests" / path).read_bytes() == can_deploy.git_blob(map_base, "tests/" + path)
    for name in ("remote_release.py", "can_release.py", "source_identity.py"):
        assert (root / "helpers" / name).read_bytes() == can_deploy.git_blob(
            spec["commit"], "deploy/aws/dashboard/" + name), "Frozen remote helper differs"
    for path, value in spec["served_files"].items():
        assert can_release.sha((root / "assets" / Path(path).name).read_bytes()) == value["sha256"]


def identity_test_count(commit):
    source = can_deploy.git_blob(commit, "tests/test_source_bus_identity.py")
    definitions = [node for node in ast.parse(source).body
                   if isinstance(node, ast.ClassDef) and node.name == "SourceBusIdentityTests"]
    assert len(definitions) == 1
    names = [node.name for node in definitions[0].body
             if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_")]
    assert len(names) == len(set(names)) >= 11, "Frozen source-bus identity coverage is missing"
    return len(names)


def run_identity_tests(commit):
    pin_sources(commit)
    count = identity_test_count(commit)
    script = (
        "import json,unittest\n"
        "suite=unittest.defaultTestLoader.loadTestsFromName("
        "'tests.test_source_bus_identity.SourceBusIdentityTests')\n"
        "result=unittest.TextTestRunner(verbosity=1).run(suite)\n"
        "assert result.wasSuccessful() and result.testsRun==" + str(count) + " and not result.skipped\n"
        "print(json.dumps({'tests_run':result.testsRun,'failures':0,'skipped':0}))\n"
    )
    output = can_deploy.deploy.command(["python", "-c", script], timeout=120)
    result = json.loads(output)
    assert result == {"tests_run": count, "failures": 0, "skipped": 0}
    return result


DECODER_CASES = (
    "tests.test_protocol.ProtocolTests",
    "tests.test_can_protocol.CANProtocolTests",
    "tests.test_chemito_apc_protocol.ChemitoAPCProtocolTests",
    "tests.test_chemito_apc_decoder.ChemitoAPCDecoderTests",
    "tests.test_apc_deployment.APCDecoderServiceTests",
    "tests.test_chemito_apc_acceptance.ChemitoAPCAcceptanceTests",
)


def decoder_test_count(commit):
    count = 0
    for case in DECODER_CASES:
        module, name = case.rsplit(".", 1)
        source = can_deploy.git_blob(commit, module.replace(".", "/") + ".py")
        definitions = [node for node in ast.parse(source).body
                       if isinstance(node, ast.ClassDef) and node.name == name]
        assert len(definitions) == 1, "Frozen decoder test class is missing: " + case
        count += sum(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                     and node.name.startswith("test_") for node in definitions[0].body)
    assert count >= 26, "Frozen decoder regression coverage is missing"
    return count


def run_decoder_tests(commit):
    pin_sources(commit)
    for name in ("chemito-apc-0b19-synthetic.hex", "chemito-apc-0b19-synthetic.expected.json"):
        path = "tests/data/" + name
        assert (settings.REPO / path).read_bytes().replace(b"\r\n", b"\n") == can_deploy.git_blob(commit, path)
    count = decoder_test_count(commit)
    script = (
        "import json,unittest\n"
        "suite=unittest.defaultTestLoader.loadTestsFromNames(" + repr(DECODER_CASES) + ")\n"
        "result=unittest.TextTestRunner(verbosity=1).run(suite)\n"
        "assert result.wasSuccessful() and result.testsRun==" + str(count) + " and not result.skipped\n"
        "print(json.dumps({'tests_run':result.testsRun,'failures':0,'skipped':0}))\n"
    )
    result = json.loads(can_deploy.deploy.command(["python", "-c", script], timeout=120))
    assert result == {"tests_run": count, "failures": 0, "skipped": 0}
    return result


def run_source_ip_tests(commit):
    pin_sources(commit)
    script = can_deploy.git_blob(commit, "deploy/aws/dashboard/can_release.py")
    assert script == (settings.CODE / "can_release.py").read_bytes().replace(b"\r\n", b"\n")
    result = json.loads(can_deploy.deploy.command(
        ["python", "-B", "-c", can_release.SOURCE_IP_CHECK, str(settings.REPO)], timeout=30))
    assert result["roaming_source_verified"] is True
    assert result["enabled_identity_and_authentication_required"] is True
    return result


def main(*, vidya=False, apc=False):
    assert not (vidya and apc)
    parser = argparse.ArgumentParser(description=(
        "Exact APC snapshot overlay over Vidya, with an explicit optional binary-body decoder." if apc else __doc__))
    parser.add_argument("commit", help="Full frozen source SHA, not a branch")
    parser.add_argument("--base", required=True, help="Freshly inspected composite chart source")
    parser.add_argument("--feature-base", required=True, help="Reviewed runtime-equivalent feature base")
    parser.add_argument("--previous-can-spec", required=True, type=Path)
    parser.add_argument("--ancestor-can-spec", action="append", type=Path, default=[])
    parser.add_argument("--initial-can-spec", type=Path)
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--local-only-prepare", action="store_true")
    if apc:
        parser.add_argument("--binary-decoder", action="store_true",
                            help="Review and admit the exact seven-file decoder-only APC variant")
        parser.add_argument("--accept-binary", action="store_true",
                            help="Review and admit the exact eight-file authenticated APC acceptance variant")
        parser.add_argument("--source-ip-independent", action="store_true",
                            help="Review the service-only source-IP policy successor over APC acceptance")
        parser.add_argument("--runtime-source",
                            help="Reviewed published ancestor supplying only the source-IP runtime payload")
        parser.add_argument("--reuse-browser-evidence", type=Path,
                            help="Prepare using hash-matched passing source-IP browser evidence")
        parser.add_argument("--skip-browser-checks", action="store_true",
                            help="Skip deployment browser reruns; requires frozen matching browser evidence")
        parser.add_argument("--allow-quiet-fleet", action="store_true",
                            help="Explicit acceptance-profile deployment approval without active known devices")
    parser.add_argument("--watchdog-run")
    lifecycle = parser.add_mutually_exclusive_group()
    lifecycle.add_argument("--stage-only", action="store_true",
                           help="Back up and stage, then close this window without activation")
    lifecycle.add_argument("--staged-work",
                           help="Activate this same source's fresh, unchanged staged work under a new guard")
    settings.arguments(parser, network=True, mutation=True, window=True)
    args = parser.parse_args()
    settings.unoptimized()
    if apc:
        assert not args.accept_binary or args.binary_decoder, "Acceptance requires --binary-decoder"
        assert not args.allow_quiet_fleet or args.accept_binary, "Quiet approval requires --accept-binary"
        assert not args.source_ip_independent or args.accept_binary, "Source-IP policy requires --accept-binary"
        assert not (args.runtime_source or args.reuse_browser_evidence or args.skip_browser_checks) or args.source_ip_independent
        assert not args.reuse_browser_evidence or args.prepare
        assert not args.skip_browser_checks or not args.prepare
    assert not args.prepare or not (args.stage_only or args.staged_work)
    if not args.prepare:
        settings.permissions(args, mutation=True)
        assert args.window and args.watchdog_run and not args.local_only_prepare
    can_deploy.deploy.configure(settings.load(args.settings), args.window,
                               network=args.allow_network, mutations=args.authorize_change)
    can_deploy.deploy.SSH += ["-o", "HostKeyAlgorithms=ssh-ed25519"]
    inputs = {
        "source_identity": True,
        "previous_spec": json.loads(args.previous_can_spec.read_text(encoding="utf-8")),
        "ancestor_spec": json.loads(args.initial_can_spec.read_text(encoding="utf-8"))
                         if args.initial_can_spec else None,
        "ancestry_specs": [json.loads(path.read_text(encoding="utf-8")) for path in args.ancestor_can_spec],
    }
    if vidya:
        inputs["vidya"] = True
    if apc:
        inputs["apc"] = True
        if args.binary_decoder:
            inputs["binary_decoder"] = True
        if args.accept_binary:
            inputs["accept_binary"] = True
        if args.source_ip_independent:
            inputs["source_ip_independent"] = True
        if args.runtime_source:
            inputs["runtime_source"] = args.runtime_source
    if args.prepare:
        can_deploy.prepare(args.commit, args.base, args.feature_base,
                           published=not args.local_only_prepare,
                           **({"reuse_browser_evidence": args.reuse_browser_evidence}
                              if apc and args.reuse_browser_evidence else {}), **inputs)
    else:
        can_deploy.execute(args.commit, args.base, args.feature_base, args.watchdog_run,
                           stage_only=args.stage_only, staged_work=args.staged_work,
                           **({"allow_quiet_fleet": True} if apc and args.allow_quiet_fleet else {}),
                           **({"skip_browser_checks": True} if apc and args.skip_browser_checks else {}), **inputs)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(json.dumps({"kind": "source_identity_release_failed", "category": type(error).__name__,
                          "message": str(error) if isinstance(error, AssertionError) else
                          "Check retained evidence; do not blindly retry cloud mutations"}), flush=True)
        raise SystemExit(1)
