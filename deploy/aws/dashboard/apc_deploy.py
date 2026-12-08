"""Explicit six-file read-only APC overlay over a reviewed Vidya release."""
import json

try:
    from .source_identity_deploy import main
except ImportError:
    from source_identity_deploy import main


if __name__ == "__main__":
    try:
        main(apc=True)
    except Exception as error:
        print(json.dumps({"kind": "apc_release_failed", "category": type(error).__name__,
                          "message": str(error) if isinstance(error, AssertionError) else
                          "Check retained evidence; do not blindly retry cloud mutations"}), flush=True)
        raise SystemExit(1)
