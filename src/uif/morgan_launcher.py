"""Claim or reconcile a control-admitted Morgan dispatch; never runs issue effects."""
import argparse
import sys

from .handoff_store import Hold
from .morgan_claim_curl import launch_managed_claim


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dispatch_id", help="Stable dispatch ID from control admission")
    parser.add_argument(
        "--first-submission", action="store_true",
        help="Only for the admitted original launch; replacements are observe-only",
    )
    args = parser.parse_args()
    try:
        receipt = launch_managed_claim(args.dispatch_id, first=args.first_submission)
    except Hold as exc:
        print("Morgan claim held: " + str(exc), file=sys.stderr)
        return 1
    # The calling launcher can recover the full receipt through the typed API.
    # The CLI reports no scope, source, identity or protected receipt body.
    print("Morgan claim receipt verified: " + receipt.request_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
