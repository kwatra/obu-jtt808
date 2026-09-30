"""Explicit four-file Vidya DBC overlay with inherited source-identity safety checks."""
import json

try:
    from .source_identity_deploy import main
except ImportError:
    from source_identity_deploy import main


if __name__ == "__main__":
    try:
        main(vidya=True)
    except Exception as error:
        print(json.dumps({"kind": "vidya_release_failed", "category": type(error).__name__,
                          "message": str(error) if isinstance(error, AssertionError) else
                          "Check retained evidence; do not blindly retry cloud mutations"}), flush=True)
        raise SystemExit(1)
